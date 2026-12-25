"""Hostile input and regressions for the strategy tables (synthetic laps)."""

from __future__ import annotations

import logging
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

import endurancepy as ep
import reference
from endurancepy.alkamel.analysis import read_analysis

TABLES: dict[str, Callable[[Any], pd.DataFrame]] = {
    "pit_stops": ep.pit_stops,
    "undercuts": ep.undercuts,
    "stint_summary": ep.stint_summary,
    "stint_summary_all": lambda laps: ep.stint_summary(laps, green_only=False),
    "driver_summary": ep.driver_summary,
    "driver_summary_all": lambda laps: ep.driver_summary(laps, green_only=False),
    "lead_changes": ep.lead_changes,
    "lead_changes_class": lambda laps: ep.lead_changes(laps, in_class=True),
    "battles": ep.battles,
    "battles_overall": lambda laps: ep.battles(laps, in_class=False),
    "track_intervals": ep.track_intervals,
    "time_lost": ep.time_lost,
    "driver_pace": lambda laps: ep.driver_pace([laps]),
    "day_night_pace": ep.day_night_pace,
    "best_worst_stints": ep.best_worst_stints,
}

RACE = reference.synthetic_race(1, cars=6, laps=30)


def _all_missing(laps: pd.DataFrame, name: str) -> pd.DataFrame:
    kind = str(laps[name].dtype)
    if "timedelta" in kind:
        empty = pd.Series(pd.NaT, index=laps.index, dtype="timedelta64[ns]")
    else:
        empty = pd.Series(
            np.nan if kind == "float64" else None,
            index=laps.index,
            dtype="float64" if kind == "float64" else object,
        )
    return laps.assign(**{name: empty})


HOSTILE: dict[str, pd.DataFrame] = {
    "no columns": pd.DataFrame(),
    "no rows": RACE.iloc[:0],
    "one lap": RACE[RACE["LapNumber"] == 1],
    "duplicated": pd.concat([RACE, RACE]),
    "integer cars": RACE.assign(CarNumber=RACE["CarNumber"].astype(int)),
    "nullable integers": RACE.astype(
        dict.fromkeys(("LapNumber", "Stint", "Position", "PositionInClass"), "Int64")
    ),
    "some laps unnumbered": RACE.assign(
        LapNumber=RACE["LapNumber"].astype("Int64").where(np.arange(len(RACE)) % 7 > 0)
    ),
    "microseconds": RACE.astype(
        dict.fromkeys(("LapTime", "Time", "PitInTime", "PitTime"), "timedelta64[us]")
    ),
    **{f"without {name}": RACE.drop(columns=name) for name in RACE},
    **{f"empty {name}": _all_missing(RACE, name) for name in RACE},
}


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize("case", HOSTILE)
def test_typed_table_whatever_the_input(case: str, table: str) -> None:
    laps = HOSTILE[case]
    before = laps.copy(deep=True)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        result = TABLES[table](laps)
    pd.testing.assert_series_equal(result.dtypes, TABLES[table](RACE).dtypes)
    assert list(result.index) == list(range(len(result)))
    pd.testing.assert_frame_equal(laps, before)  # the input is never modified


@pytest.mark.parametrize("case", HOSTILE)
def test_fuel_corrected_stays_aligned(case: str) -> None:
    laps = HOSTILE[case]
    corrected = ep.fuel_corrected(laps, rate=0.05)
    assert corrected.dtype == "timedelta64[ns]"
    assert corrected.index.equals(laps.index)


@pytest.mark.parametrize("table", TABLES)
def test_row_order_does_not_matter(table: str) -> None:
    ordered = RACE.sort_values(["CarNumber", "LapNumber"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(TABLES[table](RACE), TABLES[table](ordered))


def _laps(car: str, seconds: list[float], **columns: Any) -> pd.DataFrame:
    """One car's consecutive clean laps from lap 1."""
    times = pd.to_timedelta(seconds, unit="s")
    return pd.DataFrame(
        {
            "CarNumber": car,
            "Driver": f"Driver {car}",
            "Class": "LMP2",
            "Stint": 1.0,
            "LapNumber": np.arange(1.0, len(seconds) + 1),
            "LapTime": times,
            "Time": times.to_series().cumsum().to_numpy(),
            "TrackStatus": "GF",
            **columns,
        }
    )


def test_old_cache_without_pit_time_still_lists_stops() -> None:
    # laps cached by 0.3.0 have no PitTime column
    laps = RACE.drop(columns="PitTime")
    stops = ep.pit_stops(laps)
    assert len(stops) == RACE["PitInTime"].notna().sum() > 0
    assert stops["PitTime"].isna().all()


def test_dead_heat_has_one_leader_per_lap() -> None:
    laps = pd.concat([_laps("7", [100.0] * 3), _laps("8", [100.0] * 3)])
    leads = ep.lead_changes(laps.assign(Position=1.0))
    assert len(leads) == 1
    assert leads.loc[0, "Laps"] == 3


def test_battle_through_dead_heats_is_not_broken() -> None:
    laps = pd.concat([_laps(car, [100.0] * 5) for car in ("10", "9", "007")])
    fights = ep.battles(laps)
    assert fights[["CarA", "CarB", "Laps"]].to_numpy().tolist() == [
        ["007", "9", 5],
        ["9", "10", 5],
    ]


def test_a_car_never_battles_itself(caplog: pytest.LogCaptureFixture) -> None:
    laps = _laps("7", [100.0] * 5)
    with caplog.at_level(logging.WARNING, logger="endurancepy"):
        assert ep.battles(pd.concat([laps, laps])).empty
    assert "one session at a time" in caplog.text


def test_missing_lap_ends_a_battle() -> None:
    laps = pd.concat([_laps("7", [100.0] * 7), _laps("8", [100.1] * 7)])
    fights = ep.battles(laps[laps["LapNumber"] != 4])
    assert fights[["FromLap", "ToLap"]].to_numpy().tolist() == [[1, 3], [5, 7]]


def test_bare_numbers_are_seconds() -> None:
    laps = pd.concat([_laps("7", [100.0, 103.0, 100.0]), _laps("8", [100.2] * 3)])
    pd.testing.assert_frame_equal(
        ep.battles(laps, within=3), ep.battles(laps, within="3s")
    )
    assert not ep.battles(laps, within=3).empty
    pd.testing.assert_frame_equal(
        ep.time_lost(laps, threshold=2.5), ep.time_lost(laps, threshold="2.5s")
    )


def test_car_changing_class_takes_the_latest() -> None:
    laps = _laps("7", [100.0] * 4, Class=["LMP2", "LMP2", "LMP3", None])
    shuffled = laps.iloc[[2, 3, 0, 1]]
    for table in (ep.stint_summary, ep.driver_summary, ep.time_lost):
        assert table(shuffled)["Class"].tolist() == ["LMP3"]


# A stint that slows by 0.1 s/lap, neutralised on laps 4-5. Lap 6 restarts under
# yellow but crosses the line under green, as the timing data reports it.
_NEUTRALISED: dict[str, Any] = {
    "seconds": [130.0, 100.1, 100.2, 200.0, 200.0, 150.0, 100.6, 100.7, 100.8],
    "TrackStatus": ["GF", "GF", "GF", "FCY", "FCY", "GF", "GF", "GF", "GF"],
}


def test_neutralised_laps_are_left_out_by_default() -> None:
    laps = _laps("7", **_NEUTRALISED)
    everything = ep.stint_summary(laps, green_only=False)
    assert everything.loc[0, "Degradation"] < -2
    stint = ep.stint_summary(laps).loc[0]
    assert stint["Degradation"] == pytest.approx(0.1)
    assert stint["MedianLap"] == pd.Timedelta(seconds=100.6)
    assert (stint["Laps"], stint["StartLap"], stint["EndLap"]) == (9, 1, 9)
    driver = ep.driver_summary(laps).loc[0]
    everything = ep.driver_summary(laps, green_only=False)
    assert driver["Consistency"] < 0.5 < everything.loc[0, "Consistency"]
    assert driver["TimeInCar"] == laps["LapTime"].sum()


def test_time_lost_leaves_out_the_opening_lap_and_restarts() -> None:
    lost = ep.time_lost(_laps("7", **_NEUTRALISED)).loc[0]
    # laps 2, 3, 7, 8, 9: 100.1, 100.2, 100.6, 100.7, 100.8
    assert lost["Laps"] == 5
    assert lost["Reference"] == pd.Timedelta(seconds=100.6)
    assert lost["TimeLost"].total_seconds() == pytest.approx(0.3)


def test_time_lost_without_a_green_lap_has_no_row() -> None:
    assert ep.time_lost(_laps("7", [200.0] * 4, TrackStatus="SC")).empty


def test_time_lost_without_recorded_flags_drops_the_opening_lap() -> None:
    lost = ep.time_lost(_laps("7", [130.0, 100.0, 101.0, 100.0], TrackStatus=None))
    assert lost.loc[0, "Laps"] == 3
    assert lost.loc[0, "TimeLost"] == pd.Timedelta(seconds=1)


def test_green_only_without_a_green_lap_is_missing() -> None:
    stint = ep.stint_summary(
        _laps("7", [200.0] * 4, TrackStatus="SC"), green_only=True
    ).loc[0]
    assert stint["Laps"] == 4
    assert stint[["BestLap", "MedianLap", "Degradation"]].isna().all()


def test_green_only_without_recorded_flags_drops_the_opening_lap() -> None:
    laps = _laps("7", [130.0, 100.0, 100.1, 100.2], TrackStatus=None)
    stint = ep.stint_summary(laps, green_only=True).loc[0]
    assert stint["Degradation"] == pytest.approx(0.1)


def test_in_and_out_laps_never_reach_the_pace_figures() -> None:
    # one visit: PitInTime and PitTime on the in-lap (4), PitOutTime on the
    # out-lap (5), and a new stint from the out-lap on
    laps = _laps("7", [100.0, 100.1, 100.2, 107.0, 165.0, 100.0, 100.1, 100.2])
    visit = pd.Timedelta(seconds=60)
    laps["Stint"] = [1.0] * 4 + [2.0] * 4
    laps["PitInTime"] = laps["Time"].where(laps["LapNumber"] == 4)
    laps["PitTime"] = laps["PitInTime"].where(laps["PitInTime"].isna(), visit)
    laps["PitOutTime"] = laps["Time"].shift().where(laps["LapNumber"] == 5)

    stops = ep.pit_stops(laps)
    assert stops[["Lap", "Stint"]].to_numpy().tolist() == [[4, 1]]
    assert stops["PitTime"].tolist() == [visit]
    for green_only in (False, True):
        stints = ep.stint_summary(laps, green_only=green_only)
        assert stints["Laps"].tolist() == [4, 4]
        assert stints["Degradation"].tolist() == pytest.approx([0.1, 0.1])
        driver = ep.driver_summary(laps, green_only=green_only).loc[0]
        assert driver["Consistency"] < 0.1
        assert driver["TimeInCar"] == laps["LapTime"].sum()  # the stop included
    assert ep.time_lost(laps).loc[0, "Laps"] == 5  # nor the opening lap


def test_first_outing_is_neither_a_stop_nor_a_pace_lap() -> None:
    # a car starting from the pits has a pit-out with no stop before it
    laps = _laps("7", [180.0, 100.0, 100.1, 100.2], PitInTime=pd.NaT, PitTime=pd.NaT)
    laps["PitOutTime"] = laps["LapTime"].where(laps["LapNumber"] == 1)
    assert ep.pit_stops(laps).empty
    stint = ep.stint_summary(laps).loc[0]
    assert (stint["Stint"], stint["Laps"]) == (1, 4)
    assert stint["Degradation"] == pytest.approx(0.1)
    assert stint["MedianLap"] == pd.Timedelta(seconds=100.1)


def test_pit_stops_with_nothing_but_pit_in_times() -> None:
    laps = pd.DataFrame({"PitInTime": [pd.Timedelta(seconds=100)]})
    stops = ep.pit_stops(laps)  # a stop of no known car cannot be listed
    assert stops.empty
    pd.testing.assert_series_equal(stops.dtypes, ep.pit_stops(RACE).dtypes)
    # with the car known the stop is listed, whatever else is missing
    stops = ep.pit_stops(laps.assign(CarNumber="7"))
    assert stops["CarNumber"].tolist() == ["7"]
    assert stops.drop(columns="CarNumber").isna().all(axis=None)


def test_pit_stops_when_no_stop_has_a_pit_time() -> None:
    laps = read_analysis(Path(__file__).parent / "fixtures" / "analysis_sample.csv")
    laps.loc[laps["PitInTime"].notna(), "PitTime"] = pd.NaT
    stops = ep.pit_stops(laps)
    assert len(stops) == 1
    assert stops["PitTime"].isna().all()
    assert stops["PitTime"].dtype == "timedelta64[ns]"
