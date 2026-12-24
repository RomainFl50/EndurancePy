"""Regression tests for the pandas subclasses and lap selectors."""

from __future__ import annotations

import pickle
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.core import CarResult, Lap, Laps, SessionResults
from endurancepy.results import from_laps

FIXTURE = Path(__file__).parent / "fixtures" / "analysis_sample.csv"


@pytest.fixture
def laps() -> Laps:
    return ep.read_analysis(FIXTURE, session=ep.get_session(2024, "WEC", "Spa", "Race"))


@pytest.mark.parametrize("kind", ["laps", "results", "schedule"])
def test_frame_and_row_metadata(kind: str, laps: Laps) -> None:
    table: Any
    row_type: type
    key = "CarNumber"
    if kind == "schedule":
        table = ep.EventSchedule(
            {"RoundNumber": [1, 2], "EventName": ["Spa", "Fuji"]},
            year=2018,
            series=ep.Series.WEC,
            season="08_2018-2019",
        )
        key, row_type = "RoundNumber", ep.Event
    elif kind == "results":
        table, row_type = from_laps(laps, session=laps.session), CarResult
    else:
        table, row_type = laps, Lap

    for result in (
        table.iloc[:1],
        table.copy(),
        pd.concat([table.iloc[:1], table.iloc[1:]]),
        table.merge(pd.DataFrame({key: table[key].unique()}), on=key),
        table.groupby(key).first(),
        table.groupby(key).agg({table.columns[-1]: "first"}),
    ):
        assert type(result) is type(table)
        for field in table._metadata:
            assert getattr(result, field) == getattr(table, field)

    row = table.iloc[1]
    for result in (row, row.copy(), row.iloc[:1], pd.concat([row, row])):
        assert isinstance(result, row_type)
        assert result.name == row.name
        for field in table._metadata:
            assert getattr(result, field) == getattr(table, field)

    for original in (table, row):
        restored = pickle.loads(pickle.dumps(original))
        assert type(restored) is type(original)
        if original is row:
            assert restored.name == row.name
        if kind == "schedule":
            assert (restored.year, restored.series, restored.season) == (
                2018,
                ep.Series.WEC,
                "08_2018-2019",
            )
        else:
            assert restored.session.event == "Spa"


def test_concat_across_sessions_has_no_single_session(laps: Laps) -> None:
    other = laps.copy()
    other.session = ep.get_session(2024, "WEC", "Fuji", "Race")
    assert pd.concat([laps, other]).session is None


def test_fastest_with_duplicate_labels_returns_first_fastest(laps: Laps) -> None:
    laps.index = [1] * len(laps)
    fastest = laps.pick_fastest()
    assert isinstance(fastest, Lap)
    assert fastest.session is laps.session
    assert fastest.LapTime == pd.Timedelta(seconds=94.5)
    laps["LapTime"] = pd.Series(pd.NaT, index=laps.index, dtype="timedelta64[ns]")
    assert laps.pick_fastest(only_by_time=True) is None
    assert laps.pick_quicklaps().empty


def test_flag_codes_not_individual_letters(laps: Laps) -> None:
    assert len(laps.pick_track_status("FCY", "any")) == 1
    assert len(laps.pick_track_status("FCY", "none")) == 10
    laps.loc[0, "TrackStatus"] = "SC/FCY"
    assert len(laps.pick_track_status("SC,FCY", "any")) == 2
    assert len(laps.pick_track_status("SC", "contains")) == 1
    assert len(laps.pick_track_status("SC", "excludes")) == 10
    assert laps.pick_track_status("SC").empty


def test_empty_filters_preserve_schema(laps: Laps) -> None:
    empty = laps.pick_cars(999)
    for result in (
        empty.pick_accurate(),
        empty.pick_box_laps(),
        empty.pick_wo_box(),
        empty.pick_quicklaps(),
        empty.pick_classes("GT"),
        empty.pick_laps(1),
        empty.pick_drivers("Nobody"),
        empty.pick_manufacturers("Unknown"),
        empty.pick_teams("Unknown"),
        empty.pick_cars("7"),
        empty.pick_stints("1"),
        *(
            empty.pick_track_status("SC", how)
            for how in ("equals", "any", "none", "contains", "excludes")
        ),
    ):
        assert isinstance(result, Laps)
        assert result.session is laps.session
        pd.testing.assert_frame_equal(result, empty)
    assert empty.pick_fastest() is None


def test_filters_keep_exact_numbers_and_match_unicode_names(laps: Laps) -> None:
    laps.loc[0, ["CarNumber", "Driver", "Class"]] = ["007", "René MARTIN", "Élite"]
    assert laps.pick_cars(7).index.tolist() == [1, 2, 3]
    assert laps.pick_cars("007").index.tolist() == [0]
    assert laps.pick_drivers(" rene martin ").index.tolist() == [0]
    assert laps.pick_drivers(1).equals(laps.pick_drivers("1"))
    assert laps.pick_classes("ELITE").index.tolist() == [0]
    results = SessionResults({"Class": ["Élite", pd.NA]})
    assert len(results.pick_classes("elite")) == 1
    assert len(laps.pick_teams("af CORSE")) == 4
    assert len(laps.pick_manufacturers("ferrari")) == 4


@pytest.mark.parametrize(
    ("selector", "bad"),
    [
        ("pick_laps", 1.7),
        ("pick_cars", b"\x07"),
        ("pick_drivers", b"\x01"),
        ("pick_classes", b"GT"),
        ("pick_manufacturers", b"Ford"),
        ("pick_teams", b"Team"),
        ("pick_stints", True),
        ("pick_laps", pd.NaT),
        ("pick_track_status", 1),
        ("pick_fastest", "False"),
        ("pick_quicklaps", float("nan")),
        ("pick_quicklaps", -1),
        ("pick_box_laps", "invalid"),
    ],
)
def test_invalid_filters(laps: Laps, selector: str, bad: Any) -> None:
    with pytest.raises((ValueError, TypeError)):
        getattr(laps, selector)(bad)
