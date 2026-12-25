"""Regressions for season driver pace (synthetic laps)."""

from __future__ import annotations

import logging
from typing import Any

import pandas as pd
import pytest

from endurancepy.pace import driver_pace


def _laps(car: str, driver: str, seconds: float, **columns: Any) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "CarNumber": car,
            "Driver": driver,
            "Class": "LMGT3",
            "LapNumber": range(2, 22),
            "LapTime": pd.to_timedelta([seconds] * 20, unit="s"),
            **columns,
        }
    )


def test_race_without_recorded_flags_still_counts(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # before flags were published, the parser cannot mark any lap as accurate
    race = pd.concat([_laps("1", "Ann", 100.0), _laps("2", "Bob", 101.0)])
    with caplog.at_level(logging.WARNING, logger="endurancepy"):
        table = driver_pace([race.assign(IsAccurate=False, TrackStatus=None)])
    assert table["MeanGapPercent"].tolist() == pytest.approx([0.0, 1.0])
    assert "No track status" in caplog.text
    # with flags recorded, no accurate lap means no pace
    assert driver_pace([race.assign(IsAccurate=False, TrackStatus="SC")]).empty


@pytest.mark.parametrize(
    ("early", "late"),
    [
        ("Jose Maria LOPEZ", "José María LÓPEZ"),
        ("Paul Loup CHATIN", "Paul-Loup CHATIN"),
        ("Marco SORENSEN", "Marco SØRENSEN"),
        ("Will Stevens", "STEVENS Will"),
    ],
)
def test_one_driver_whatever_the_spelling(early: str, late: str) -> None:
    races = [_laps("1", name, 100.0) for name in (early, late)]
    table = driver_pace(races, categories={early: "G"})
    assert table["Driver"].tolist() == [late]
    assert table["Races"].tolist() == [2]
    assert table["Category"].tolist() == ["G"]


def test_similar_names_stay_apart() -> None:
    race = pd.concat([_laps("1", "Driver 1", 100.0), _laps("2", "Driver 2", 101.0)])
    assert len(driver_pace([race])) == 2


@pytest.mark.parametrize(
    ("listed", "other"),
    [("Nicky O'Brien", "Nicky D'Angelo"), ("木村", "佐藤"), ("-", "?"), ("", "木村")],
)
def test_category_is_not_given_to_somebody_else(listed: str, other: str) -> None:
    table = driver_pace([_laps("1", other, 100.0)], categories={listed: "B"})
    assert table["Category"].tolist() == [""]


def test_driver_of_two_cars_counts_once_with_all_laps() -> None:
    race = pd.concat(
        [
            _laps("1", "Ann", 100.0),
            _laps("2", "Bob", 101.0),
            _laps("3", "Bob", 103.0),
        ]
    )
    for order in (race, race.iloc[::-1]):
        bob = driver_pace([order]).set_index("Driver").loc["Bob"]
        assert bob["MeanGapPercent"] == pytest.approx(2.0)
        assert (bob["Races"], bob["Laps"]) == (1, 40)


def test_single_source_is_one_race() -> None:
    race = _laps("1", "Ann", 100.0)
    pd.testing.assert_frame_equal(driver_pace(race), driver_pace([race]))


def test_unusable_race_is_skipped_with_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    race = _laps("1", "Ann", 100.0)
    with caplog.at_level(logging.WARNING, logger="endurancepy"):
        table = driver_pace([race.drop(columns="Class"), pd.DataFrame(), race])
    assert table["Races"].tolist() == [1]
    assert "no Class column" in caplog.text


@pytest.mark.parametrize("fraction", [-0.1, 20])
def test_top_fraction_is_validated(fraction: float) -> None:
    with pytest.raises(ValueError, match="between 0 and 1"):
        driver_pace([], top_fraction=fraction)
