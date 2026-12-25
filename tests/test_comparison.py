"""Manufacturer pace from synthetic races."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.core import Laps


def _car(number: int, make: str, *seconds: float, klass: str = "H") -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Class": klass,
            "Manufacturer": make,
            "CarNumber": str(number),
            "LapNumber": range(1, len(seconds) + 2),
            "LapTime": pd.to_timedelta([50, *seconds], unit="s"),
            "TrackStatus": "GF",
        }
    )


def test_car_medians_gaps_and_independent_classes() -> None:
    laps = pd.concat(
        [
            _car(1, "B", 96, 99, 100, 101, 105),
            _car(2, "B", 104),
            _car(3, "A", 99.999, 100.001),
            _car(4, "A", 130, klass="GT"),
        ]
    ).sample(frac=1, random_state=5)
    before = laps.copy()
    result = ep.manufacturer_pace({"Spa": laps})
    pd.testing.assert_frame_equal(laps, before)
    assert result.Round.tolist() == ["Spa"] * 3
    assert result.Class.tolist() == ["GT", "H", "H"]
    assert result.Manufacturer.tolist() == ["A", "A", "B"]
    assert result.Cars.tolist() == [1, 1, 2]
    assert result.Laps.tolist() == [1, 2, 6]
    assert result.MedianLap.tolist() == list(pd.to_timedelta([130, 100, 102], "s"))
    assert result.BestLap.tolist() == list(pd.to_timedelta([130, 99.999, 96], "s"))
    assert result.GapToFastest.tolist() == list(pd.to_timedelta([0, 0, 2], "s"))
    assert result.GapPct.tolist() == pytest.approx([0, 0, 2])
    assert str(result.GapPct.dtype) == "float64"
    assert str(result.GapToFastest.dtype) == "timedelta64[ns]"
    summary = ep.manufacturer_pace(laps, by_round=False)
    assert summary.Class.tolist() == ["GT", "H", "H"]
    assert summary.FastestRounds.tolist() == [1, 1, 0]


def test_summary_weights_rounds_equally_and_counts_ties() -> None:
    rounds = {
        "Z": pd.concat([_car(1, "A", 100), _car(2, "B", 101)]),
        "A": Laps(pd.concat([_car(1, "A", 204, 204, 204), _car(2, "B", 200)])),
        "T": pd.concat([_car(1, "A", 95), _car(3, "C", 95)]),
    }
    result = ep.manufacturer_pace(rounds)
    assert result.Round.tolist() == ["Z", "Z", "A", "A", "T", "T"]
    assert result.GapPct.tolist() == pytest.approx([0, 1, 0, 2, 0, 0])
    summary = ep.manufacturer_pace(rounds, by_round=False)
    assert summary.Manufacturer.tolist() == ["C", "B", "A"]
    assert summary.Rounds.tolist() == [1, 2, 3]
    assert summary.FastestRounds.tolist() == [1, 1, 2]
    assert summary.MeanGapPct.tolist() == pytest.approx([0, 0.5, 2 / 3])


def test_three_car_median() -> None:
    laps = pd.concat([_car(1, "A", 100), _car(2, "A", 101), _car(3, "A", 110)])
    row = ep.manufacturer_pace(laps).iloc[0]
    assert row.Cars == 3
    assert row.MedianLap == pd.Timedelta("101s")


def test_consistent_labels_within_and_across_rounds() -> None:
    races = {
        "Silverstone": pd.concat(
            [
                _car(1, "ENSO", 100, klass="LMP2"),
                _car(2, " Énso ", 104, klass="lmp2"),
                _car(3, "Other", 100, klass=" LMP2 "),
            ]
        ),
        "Spa": _car(1, "Enso", 105, klass="Lmp2"),
    }
    rounds = ep.manufacturer_pace(races, classes="LMP2")
    assert rounds.Class.tolist() == ["Lmp2"] * 3
    assert rounds.Manufacturer.tolist() == ["Other", "Enso", "Enso"]
    assert rounds.Cars.tolist() == [1, 2, 1]
    assert rounds.GapPct.tolist() == pytest.approx([0, 2, 0])
    summary = ep.manufacturer_pace(races, by_round=False)
    assert summary.Class.tolist() == ["Lmp2", "Lmp2"]
    assert summary.Manufacturer.tolist() == ["Other", "Enso"]
    # Spa has just one manufacturer, so its zero gap halves the mean.
    assert summary.Rounds.tolist() == [1, 2]
    assert summary.FastestRounds.tolist() == [1, 1]
    assert summary.MeanGapPct.tolist() == pytest.approx([0, 1])


@pytest.mark.parametrize("names", [pd.Index(["A", "B"]), np.array(["A", "B"])])
def test_round_name_arrays(names: Any) -> None:
    laps = _car(1, "A", 100)
    rounds = ep.manufacturer_pace([laps, laps], round_names=names)
    assert rounds.Round.tolist() == ["A", "B"]


def test_fastest_percentage_per_car_and_class_filter() -> None:
    laps = pd.concat(
        [
            _car(1, "A", 109, 91, 93),
            _car(2, "A", 120, 121),
            _car(3, "B", 80, klass="GT"),
        ]
    )
    row = ep.manufacturer_pace(laps, classes="h", top_pct=50).iloc[0]
    # Round up half of three to two laps, half of two to one.
    assert (row.Cars, row.Laps) == (2, 3)
    assert row.MedianLap == pd.Timedelta(seconds=106)
    assert row.BestLap == pd.Timedelta(seconds=91)
    assert ep.manufacturer_pace(laps, classes=["GT"]).Class.tolist() == ["GT"]
    assert ep.manufacturer_pace(laps, classes=["other"]).empty


def test_green_boundaries_and_pit_laps() -> None:
    laps = _car(1, "A", 120, 110, 93, 92, 91, 90, 89)
    laps.loc[1, "TrackStatus"] = "FCY"
    laps.loc[4, "PitInTime"] = pd.Timedelta("1h")
    laps.loc[5, "PitOutTime"] = pd.Timedelta("2h")
    laps = laps.drop(index=6)  # lap 8 has no recorded start
    row = ep.manufacturer_pace(laps).iloc[0]
    assert row.Laps == 1
    assert row.MedianLap == pd.Timedelta("93s")
    row = ep.manufacturer_pace(laps, green_only=False).iloc[0]
    assert row.Laps == 4
    assert row.MedianLap == pd.Timedelta("101.5s")


def test_no_green_and_all_pit_fallback_per_car(
    caplog: pytest.LogCaptureFixture,
) -> None:
    pit = _car(1, "A", 120).assign(PitInTime=pd.Timedelta("1h"))
    laps = pd.concat([pit, _car(2, "A", 100)]).assign(TrackStatus="SF")
    assert ep.manufacturer_pace(laps).empty
    assert "R1 skipped: no eligible laps" in caplog.text
    row = ep.manufacturer_pace(laps, green_only=False).iloc[0]
    assert (row.Cars, row.Laps) == (2, 2)
    assert row.MedianLap == pd.Timedelta("110s")


def test_previous_crossing_checked_before_metadata_and_time_filters() -> None:
    laps = _car(1, "A", 98, 97, 96)
    laps.loc[0, "Manufacturer"] = pd.NA
    laps.loc[0, "LapTime"] = pd.NaT
    laps.loc[2, "TrackStatus"] = pd.NA
    row = ep.manufacturer_pace(laps).iloc[0]
    assert row.Laps == 1
    assert row.BestLap == pd.Timedelta("98s")


def test_flagless_round_and_missing_values(caplog: pytest.LogCaptureFixture) -> None:
    laps = _car(1, "A", 92, 0, -1, 91, 90, 89, 88).assign(IsAccurate=False)
    laps.loc[4, "Manufacturer"] = pd.NA
    laps.loc[5, "Class"] = " "
    laps.loc[6, "Manufacturer"] = ""
    laps.loc[7, "LapTime"] = pd.NaT
    races = [laps.assign(TrackStatus=pd.NA), laps.drop(columns="TrackStatus")]
    result = ep.manufacturer_pace(races, round_names=["old", "older"])
    assert result.Round.tolist() == ["old", "older"]
    assert result.Laps.tolist() == [1, 1]
    assert result.MedianLap.tolist() == [pd.Timedelta("92s")] * 2
    assert "No track status" in caplog.text


def test_season_uses_loaded_races_only(
    mock_manifests: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ep.Cache.enable_cache(tmp_path)
    mock_manifests(
        [
            f"Results/13_2024/{event}/267_FIA WEC/202405041330_{name}/23_Analysis.CSV"
            for event, name in [("01_TEST", "Practice"), ("02_SPA", "Race")]
        ],
        seasons=("13_2024",),
    )
    sample = Path(__file__).parent / "fixtures" / "analysis_sample.csv"
    monkeypatch.setattr(
        "endurancepy.alkamel.client.download", lambda url: sample.read_bytes()
    )
    season = ep.get_season(2024, "WEC")
    assert ep.manufacturer_pace(season).empty
    unloaded = ep.get_session(2024, "WEC", "Spa", "Race")
    assert ep.manufacturer_pace(unloaded).empty
    season.load(sessions=("Race", "Practice"))
    result = ep.manufacturer_pace(season)
    assert result.Round.unique().tolist() == ["R2"]
    pd.testing.assert_frame_equal(
        result, ep.manufacturer_pace([unloaded, season.races()[2]])
    )


@pytest.mark.parametrize("by_round", [False, True])
def test_typed_empty_and_missing_columns(by_round: bool) -> None:
    laps = _car(1, "A", 90)
    expected = ep.manufacturer_pace(laps, by_round=by_round).iloc[:0]
    for source in [
        [],
        {},
        pd.DataFrame(),
        *[
            laps.drop(columns=c)
            for c in ["CarNumber", "Manufacturer", "Class", "LapTime", "LapNumber"]
        ],
    ]:
        pd.testing.assert_frame_equal(
            ep.manufacturer_pace(source, by_round=by_round), expected
        )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"top_pct": value}
        for value in [
            0,
            -1,
            101,
            True,
            "20",
            float("nan"),
            float("inf"),
            np.timedelta64(5, "s"),
        ]
    ]
    + [
        {"round_names": []},
        {"round_names": ["a", "b"]},
        {"round_names": "a"},
        {"round_names": b"a"},
        {"round_names": [""]},
        {"round_names": 1},
        {"green_only": 1},
        {"by_round": None},
        {"classes": 3},
        {"classes": [None]},
    ],
)
def test_invalid_arguments(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=next(iter(kwargs))):
        ep.manufacturer_pace([pd.DataFrame()], **kwargs)


def test_ambiguous_round_labels() -> None:
    with pytest.raises(ValueError, match="round_names"):
        ep.manufacturer_pace([pd.DataFrame()] * 2, round_names=["A", "A"])
    with pytest.raises(ValueError, match="round_names"):
        ep.manufacturer_pace({"A": pd.DataFrame()}, round_names=["B"])


@pytest.mark.parametrize("source", ["Spa", [42], {"A": "Spa"}])
def test_invalid_source(source: Any) -> None:
    with pytest.raises(ValueError, match="source"):
        ep.manufacturer_pace(source)
