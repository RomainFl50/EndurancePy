"""Pit-stop cost: estimates, references, neutralisations and incomplete visits."""

from __future__ import annotations

import logging
import statistics
import warnings
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

import endurancepy as ep
import reference
from endurancepy.alkamel.analysis import read_analysis
from test_strategy_robustness import HOSTILE, RACE

FIXTURE = Path(__file__).parent / "fixtures" / "analysis_sample.csv"

COLUMNS = {
    "CarNumber": "string",
    "Lap": "Int64",
    "Stint": "Int64",
    "Class": "string",
    "PitTime": "timedelta64[ns]",
    "InLapTime": "timedelta64[ns]",
    "OutLapTime": "timedelta64[ns]",
    "Reference": "timedelta64[ns]",
    "ReferenceLaps": "Int64",
    "ReferenceScope": "string",
    "Cost": "timedelta64[ns]",
    "Neutralised": "boolean",
}


def _car(
    seconds: Iterable[float | None],
    *,
    stops: Iterable[int] = (),
    flags: dict[int, str | None] | None = None,
    car: str = "7",
) -> pd.DataFrame:
    """One car from lap 1; ``stops`` are in-laps, ``flags`` override the green."""
    times = list(seconds)
    stops, flags = set(stops), flags or {}
    laps = range(1, len(times) + 1)
    end = pd.to_timedelta([100.0 * lap for lap in laps], unit="s").to_series()
    end.index = pd.RangeIndex(len(times))
    return pd.DataFrame(
        {
            "CarNumber": car,
            "Class": "LMP2",
            "LapNumber": [float(lap) for lap in laps],
            "Stint": [1.0 + sum(stop < lap for stop in stops) for lap in laps],
            "LapTime": pd.to_timedelta(times, unit="s"),
            "Time": end,
            "PitInTime": end.where([lap in stops for lap in laps]),
            "PitOutTime": end.where([lap - 1 in stops for lap in laps]),
            "PitTime": pd.Series(pd.Timedelta(seconds=60), index=end.index).where(
                [lap in stops for lap in laps]
            ),
            "TrackStatus": pd.Series(
                [flags.get(lap, "GF") for lap in laps], dtype="string"
            ),
        }
    )


def _one(laps: pd.DataFrame, **options: Any) -> pd.Series:
    (row,) = (row for _, row in ep.pit_stop_cost(laps, **options).iterrows())
    return row


def _seconds(value: Any) -> float:
    return float(value.total_seconds())


#: Opening lap, laps at 100 s, in-lap 7 (110 s), out-lap 8 (150 s), laps at 102 s.
NORMAL = [130.0, *[100.0] * 5, 110.0, 150.0, *[102.0] * 5]


def test_cost_is_in_lap_plus_out_lap_minus_two_reference_laps() -> None:
    stop = _one(_car(NORMAL, stops=[7]))
    assert (stop["CarNumber"], stop["Lap"], stop["Stint"]) == ("7", 7, 1)
    assert stop["Class"] == "LMP2"
    assert _seconds(stop["PitTime"]) == 60
    assert _seconds(stop["InLapTime"]) == 110
    assert _seconds(stop["OutLapTime"]) == 150
    # five laps before and five after: the median of both sides
    assert _seconds(stop["Reference"]) == 101
    assert stop["ReferenceLaps"] == 10
    assert stop["ReferenceScope"] == "near"
    assert _seconds(stop["Cost"]) == pytest.approx(110 + 150 - 2 * 101)
    assert stop["Neutralised"] is np.False_ or stop["Neutralised"] is False


def test_reference_follows_the_conditions_near_the_stop() -> None:
    # Dry at 100 s, then a wet part at 120 s: each stop has its own reference.
    dry = [130.0, *[100.0] * 6, 110.0, 150.0, *[100.0] * 6]
    wet = [*[120.0] * 6, 130.0, 170.0, *[120.0] * 6]
    costs = ep.pit_stop_cost(_car(dry + wet, stops=[8, 22]))
    assert costs["Reference"].dt.total_seconds().tolist() == [100, 120]
    assert costs["Cost"].dt.total_seconds().tolist() == [60, 60]


def test_window_sets_how_far_reference_laps_are_taken() -> None:
    laps = _car([130.0, 90.0, 90.0, 90.0, 100.0, 100.0, 110.0, 150.0, 100.0], stops=[7])
    assert _seconds(_one(laps, window=2)["Reference"]) == 100
    assert _one(laps, window=2)["ReferenceLaps"] == 3
    assert _seconds(_one(laps, window=5)["Reference"]) == 95


def test_window_zero_uses_the_whole_race() -> None:
    stop = _one(_car(NORMAL, stops=[7]), window=0)
    assert stop["ReferenceScope"] == "race"
    assert stop["ReferenceLaps"] == 10


@pytest.mark.parametrize("window", [-1, 2.5, "5", None, True])
def test_invalid_window(window: Any) -> None:
    with pytest.raises(ValueError, match="window"):
        ep.pit_stop_cost(_car(NORMAL, stops=[7]), window=window)


def test_falls_back_to_the_race_when_too_few_laps_are_near() -> None:
    # A neutralisation around the stop leaves no green lap within five laps.
    seconds = [130.0, *[100.0] * 6, *[180.0] * 6, 190.0, 230.0, *[180.0] * 6, 100.0]
    flags = dict.fromkeys(range(8, 22), "FCY")
    stop = _one(_car(seconds, stops=[14], flags=flags))
    assert stop["ReferenceScope"] == "race"
    assert _seconds(stop["Reference"]) == 100
    assert stop["ReferenceLaps"] == 6  # lap 22 started under yellow
    assert bool(stop["Neutralised"])


def test_no_estimate_without_enough_representative_laps() -> None:
    stop = _one(_car([130.0, 100.0, 100.0, 110.0, 150.0], stops=[4]))
    assert _seconds(stop["InLapTime"]) == 110
    assert pd.isna(stop["Cost"])
    assert pd.isna(stop["Reference"])
    assert pd.isna(stop["ReferenceLaps"])
    assert pd.isna(stop["ReferenceScope"])


def test_reference_leaves_out_pit_laps_opening_lap_and_neutralised_laps() -> None:
    #          1    2-4          5(in) 6(out) 7    8     9(restart) 10-12
    seconds = [80.0, *[100.0] * 3, 110, 150, 100.0, 170, 130, *[100.0] * 3]
    stop = _one(_car(seconds, stops=[5], flags={8: "SC"}), window=20)
    assert stop["ReferenceLaps"] == 7
    assert _seconds(stop["Reference"]) == 100


def test_reference_is_the_car_own_pace() -> None:
    other = _car([80.0] * 13, car="8")
    laps = pd.concat([other, _car(NORMAL, stops=[7])])
    assert _seconds(_one(laps)["Reference"]) == 101


@pytest.mark.parametrize("lap", [6, 7, 8])
@pytest.mark.parametrize("flag", ["FCY", "SC", "SF", "CODE60", "RF", "fcy"])
def test_neutralised_at_any_line_crossing_of_the_visit(lap: int, flag: str) -> None:
    assert _one(_car(NORMAL, stops=[7], flags={lap: flag}))["Neutralised"] == True  # noqa: E712


@pytest.mark.parametrize("lap", [5, 9])
def test_not_neutralised_outside_the_visit(lap: int) -> None:
    stop = _one(_car(NORMAL, stops=[7], flags={lap: "FCY"}))
    assert stop["Neutralised"] == False  # noqa: E712


def _crossing(seconds: float, flag: str) -> pd.DataFrame:
    """Another car seen once at the line, ``seconds`` into the session."""
    lap = _car([100.0], flags={1: flag}, car="8")
    return lap.assign(Time=pd.Timedelta(seconds=seconds))


# Car 7 starts its in-lap at 700 - 110 = 590 s and ends its out-lap at 800 s.
@pytest.mark.parametrize(
    ("seconds", "expected"), [(589, False), (590, True), (750, True), (801, False)]
)
def test_neutralisation_recorded_by_another_car(seconds: int, expected: bool) -> None:
    laps = pd.concat([_car(NORMAL, stops=[7]), _crossing(seconds, "FCY")])
    assert _one(laps)["Neutralised"] == expected


def test_other_cars_do_not_make_an_unknown_visit_green() -> None:
    laps = pd.concat([_car(NORMAL[:7], stops=[7]), _crossing(750, "GF")])
    assert pd.isna(_one(laps)["Neutralised"])


def test_reference_leaves_out_laps_neutralised_in_between() -> None:
    # Lap 4 lasts from 300 to 400 s, and was slow for a yellow only car 8 recorded.
    seconds = [130.0, 100.0, 100.0, 180.0, 100.0, 100.0, 110.0, 150.0]
    laps = _car(seconds, stops=[7])
    assert _one(laps)["ReferenceLaps"] == 5
    yellow = pd.concat([laps, _crossing(350, "FCY")])
    assert _one(yellow)["ReferenceLaps"] == 4
    assert _seconds(_one(yellow)["Reference"]) == 100


def test_chequered_flag_is_not_a_neutralisation() -> None:
    stop = _one(_car(NORMAL[:8], stops=[7], flags={8: "FF"}))
    assert stop["Neutralised"] == False  # noqa: E712
    assert _seconds(stop["Cost"]) == 60


def test_without_flags_neutralised_is_missing_not_false() -> None:
    laps = _car(NORMAL, stops=[7])
    empty = laps.assign(TrackStatus=pd.Series(pd.NA, index=laps.index, dtype="string"))
    for source in (empty, laps.drop(columns="TrackStatus")):
        stop = _one(source)
        assert pd.isna(stop["Neutralised"])
        assert _seconds(stop["Cost"]) == 58  # the estimate itself is still possible


def test_partly_known_flags() -> None:
    unknown = _one(_car(NORMAL, stops=[7], flags={8: None}))
    assert pd.isna(unknown["Neutralised"])
    known = _one(_car(NORMAL, stops=[7], flags={8: None, 7: "SC"}))
    assert known["Neutralised"] == True  # noqa: E712
    odd_code = _one(_car(NORMAL, stops=[7], flags={7: "??"}))
    assert pd.isna(odd_code["Neutralised"])


def test_retirement_in_the_pits_has_no_estimate() -> None:
    stop = _one(_car(NORMAL[:7], stops=[7]))
    assert _seconds(stop["InLapTime"]) == 110
    assert pd.isna(stop["OutLapTime"])
    assert pd.isna(stop["Cost"])
    assert pd.isna(stop["Neutralised"])  # the end of the visit is unknown


def test_missing_out_lap_is_not_replaced_by_the_following_one() -> None:
    laps = _car(NORMAL, stops=[7])
    stop = _one(laps[laps["LapNumber"] != 8])
    assert pd.isna(stop["OutLapTime"])
    assert pd.isna(stop["Cost"])


@pytest.mark.parametrize("lap", [7, 8])
def test_missing_lap_time_has_no_estimate(lap: int) -> None:
    seconds = [None if i == lap else s for i, s in enumerate(NORMAL, start=1)]
    assert pd.isna(_one(_car(seconds, stops=[7]))["Cost"])


def test_in_lap_on_the_opening_lap_has_no_estimate() -> None:
    stop = _one(_car([110.0, 150.0, *[100.0] * 6], stops=[1]))
    assert stop["Lap"] == 1
    assert pd.isna(stop["Cost"])


def test_consecutive_in_laps_have_no_estimate() -> None:
    seconds = [130.0, *[100.0] * 5, 110.0, 160.0, 150.0, *[100.0] * 5]
    laps = _car(seconds, stops=[7, 8])
    for source in (laps, laps.drop(columns="PitOutTime")):
        costs = ep.pit_stop_cost(source)
        assert costs["Lap"].tolist() == [7, 8]
        assert costs["Cost"].isna().all()


def test_in_lap_that_started_in_the_pits_has_no_estimate() -> None:
    laps = _car(NORMAL, stops=[7])
    laps.loc[laps["LapNumber"] == 7, "PitOutTime"] = pd.Timedelta(seconds=600)
    assert pd.isna(_one(laps)["Cost"])


def test_repeated_laps_have_no_estimate(caplog: pytest.LogCaptureFixture) -> None:
    laps = _car(NORMAL, stops=[7])
    with caplog.at_level(logging.WARNING, logger="endurancepy"):
        costs = ep.pit_stop_cost(pd.concat([laps, laps]))
    assert len(costs) == 2
    assert costs["Cost"].isna().all()
    assert "share their car and lap number" in caplog.text


def test_same_visits_in_the_same_order_as_pit_stops() -> None:
    stops, costs = ep.pit_stops(RACE), ep.pit_stop_cost(RACE)
    shared = ["CarNumber", "Lap", "Stint", "Class", "PitTime"]
    pd.testing.assert_frame_equal(costs[shared], stops[shared])


def test_parsed_file() -> None:
    laps = read_analysis(FIXTURE)
    costs = ep.pit_stop_cost(laps)
    assert len(costs) == len(ep.pit_stops(laps)) == 1
    assert costs["Cost"].isna().all()  # far too short for a reference


def test_accepts_a_session_like_object() -> None:
    class Loaded:
        laps = _car(NORMAL, stops=[7])

    assert len(ep.pit_stop_cost(Loaded())) == 1  # type: ignore[arg-type]


@pytest.mark.parametrize("case", HOSTILE)
def test_typed_table_whatever_the_input(case: str) -> None:
    laps = HOSTILE[case]
    before = laps.copy(deep=True)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        costs = ep.pit_stop_cost(laps)
    assert costs.dtypes.astype(str).to_dict() == COLUMNS
    assert list(costs) == list(COLUMNS)
    assert list(costs.index) == list(range(len(costs)))
    assert len(costs) == len(ep.pit_stops(laps))
    pd.testing.assert_frame_equal(laps, before)  # the input is never modified


def _expected(frame: pd.DataFrame, window: int) -> dict[tuple[str, int], Any]:
    """The definition of the docstring, in plain loops."""
    rows = {(r["CarNumber"], int(r["LapNumber"])): r for r in reference._rows(frame)}
    green = reference._fully_green(frame)
    yellow = [r["Time"] for r in rows.values() if r["TrackStatus"] == "FCY"]
    out: dict[tuple[str, int], Any] = {}
    for (car, lap), row in rows.items():
        if row["PitInTime"] is None:
            continue
        after = rows.get((car, lap + 1))
        pool = {
            number: r["LapTime"]
            for (other, number), r in rows.items()
            if other == car
            and reference._clean([r])
            and green(r)
            and not any(r["Time"] - r["LapTime"] <= at <= r["Time"] for at in yellow)
        }
        near = [
            seconds
            for number, seconds in pool.items()
            if lap - window <= number < lap or lap + 1 < number <= lap + 1 + window
        ]
        used = near if len(near) >= 3 else list(pool.values())
        complete = (
            lap > 1
            and row["LapTime"] is not None
            and row["PitOutTime"] is None
            and after is not None
            and after["LapTime"] is not None
            and after["PitInTime"] is None
        )
        if not complete or after is None or len(used) < 3:
            out[car, lap] = None
        else:
            both = row["LapTime"] + after["LapTime"]
            out[car, lap] = both - 2 * statistics.median(used)
    return out


@pytest.mark.parametrize("window", [0, 2, 5])
@pytest.mark.parametrize("seed", range(4))
def test_matches_a_naive_recomputation(seed: int, window: int) -> None:
    race = reference.synthetic_race(seed)
    costs = ep.pit_stop_cost(race, window=window)
    found = {
        (car, int(lap)): None if pd.isna(cost) else _seconds(cost)
        for car, lap, cost in zip(
            costs["CarNumber"], costs["Lap"], costs["Cost"], strict=True
        )
    }
    expected = _expected(race, window)
    assert found.keys() == expected.keys()
    assert any(value is not None for value in expected.values())
    for visit, value in expected.items():
        assert found[visit] == (value if value is None else pytest.approx(value))
