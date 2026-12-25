"""Pit-stop cost: estimates, references, neutralisations and incomplete visits."""

from __future__ import annotations

import logging
import math
import random
import statistics
import warnings
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

import endurancepy as ep
import reference
from endurancepy.alkamel.analysis import read_analysis
from endurancepy.track_status import FLAG_STATUS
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
    car: str | None = "7",
    stoppage: dict[int, float] | None = None,
) -> pd.DataFrame:
    """One car from lap 1; ``stops`` are in-laps, ``flags`` override the green.

    The clock advances by each lap time, or by 100 s for an unknown one. It does not
    run during a ``stoppage``, which only the lap time contains, as at Spa 2024.
    """
    times = list(seconds)
    stops, flags, stoppage = set(stops), flags or {}, stoppage or {}
    laps = range(1, len(times) + 1)
    clock = pd.Series([100.0 if t is None else t for t in times]).cumsum()
    lap_times = [
        None if t is None else t + stoppage.get(lap, 0)
        for lap, t in zip(laps, times, strict=True)
    ]
    end = pd.to_timedelta(clock, unit="s")
    pitted = pd.Series([lap in stops for lap in laps])
    left = pd.Series([lap - 1 in stops for lap in laps])
    return pd.DataFrame(
        {
            "CarNumber": pd.Series([car] * len(times), dtype="string"),
            "Class": "LMP2",
            "LapNumber": [float(lap) for lap in laps],
            "Stint": [1.0 + sum(stop < lap for stop in stops) for lap in laps],
            "LapTime": pd.to_timedelta(lap_times, unit="s"),
            "Time": end,
            "PitInTime": end.where(pitted),
            "PitOutTime": end.shift().where(left),
            "PitTime": pd.Series(pd.Timedelta(seconds=60), index=end.index).where(
                pitted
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
#: The in-lap lasts from 630 to 740 s on the clock, the out-lap until 890 s.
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
    assert stop["Neutralised"] == False  # noqa: E712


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


@pytest.mark.parametrize(
    "window",
    [-1, 2.5, "5", None, True, np.timedelta64(5, "s"), np.timedelta64(5)],
)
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
    laps = _car(NORMAL, stops=[7], flags={lap: flag})
    # Without the clock only the car's own flags are left.
    for source in (laps, laps.drop(columns="Time")):
        assert _one(source)["Neutralised"] == True  # noqa: E712


@pytest.mark.parametrize("lap", [5, 9])
def test_not_neutralised_outside_the_visit(lap: int) -> None:
    stop = _one(_car(NORMAL, stops=[7], flags={lap: "FCY"}))
    assert stop["Neutralised"] == False  # noqa: E712


def _crossing(seconds: float, flag: str, car: str | None = "8") -> pd.DataFrame:
    """Another car seen once at the line, ``seconds`` into the session."""
    lap = _car([100.0], flags={1: flag}, car=car)
    return lap.assign(Time=pd.Timedelta(seconds=seconds))


@pytest.mark.parametrize("car", ["8", None])  # a row without a car has a flag too
@pytest.mark.parametrize(
    ("seconds", "expected"), [(629, False), (630, True), (890, True), (891, False)]
)
def test_neutralisation_recorded_by_another_car(
    seconds: int, expected: bool, car: str | None
) -> None:
    laps = pd.concat([_car(NORMAL, stops=[7]), _crossing(seconds, "FCY", car)])
    assert _one(laps)["Neutralised"] == expected


def _blank(laps: pd.DataFrame, lap: int, *names: str) -> pd.DataFrame:
    """The same laps with some values of one lap missing."""
    row = laps["LapNumber"] == lap
    return laps.assign(**{name: laps[name].mask(row) for name in names})


@pytest.mark.parametrize("seconds", [650, 880])
@pytest.mark.parametrize(
    ("lap", "names"),
    [
        (7, ("LapTime",)),
        (6, ("Time",)),
        (7, ("Time",)),
        (8, ("LapTime",)),
        (8, ("Time",)),
    ],
)
def test_neutralisation_is_found_despite_a_missing_time(
    lap: int, names: tuple[str, ...], seconds: int
) -> None:
    laps = _blank(_car(NORMAL, stops=[7]), lap, *names)
    yellow = pd.concat([laps, _crossing(seconds, "FCY")])
    assert _one(yellow)["Neutralised"] == True  # noqa: E712
    assert _one(laps)["Neutralised"] == False  # noqa: E712


@pytest.mark.parametrize("seconds", [650, 740])
def test_retirement_in_the_pits_during_a_neutralisation(seconds: int) -> None:
    retired = _car(NORMAL[:7], stops=[7])
    laps = pd.concat([retired, _crossing(seconds, "FCY")])
    assert _one(laps)["Neutralised"] == True  # noqa: E712
    # PitInTime is the same crossing as the missing Time.
    assert _one(_blank(laps, 7, "Time"))["Neutralised"] == True  # noqa: E712
    later = pd.concat([retired, _crossing(900, "FCY")])
    assert pd.isna(_one(later)["Neutralised"])


def test_only_the_known_lap_is_searched() -> None:
    # Neither the start of the in-lap nor the lap before is known.
    laps = _blank(_car(NORMAL, stops=[7]), 7, "LapTime")
    laps = laps[laps["LapNumber"] != 6]
    assert pd.isna(_one(pd.concat([laps, _crossing(650, "FCY")]))["Neutralised"])
    assert _one(pd.concat([laps, _crossing(800, "FCY")]))["Neutralised"] == True  # noqa: E712


def test_in_lap_starts_a_lap_time_before_its_end_when_the_lap_before_is_absent() -> (
    None
):
    laps = _car(NORMAL, stops=[7])
    laps = laps[laps["LapNumber"] != 6]
    assert _one(pd.concat([laps, _crossing(631, "FCY")]))["Neutralised"] == True  # noqa: E712
    assert pd.isna(_one(pd.concat([laps, _crossing(629, "FCY")]))["Neutralised"])


def test_other_cars_do_not_make_an_unknown_visit_green() -> None:
    laps = pd.concat([_car(NORMAL[:7], stops=[7]), _crossing(700, "GF")])
    assert pd.isna(_one(laps)["Neutralised"])


@pytest.mark.parametrize("car", ["8", None])
def test_reference_leaves_out_laps_neutralised_in_between(car: str | None) -> None:
    # Lap 4 lasts from 330 to 510 s, and was slow for a yellow only car 8 recorded.
    seconds = [130.0, 100.0, 100.0, 180.0, 100.0, 100.0, 110.0, 150.0]
    laps = _car(seconds, stops=[7])
    assert _one(laps)["ReferenceLaps"] == 5
    yellow = pd.concat([laps, _crossing(400, "FCY", car)])
    assert _one(yellow)["ReferenceLaps"] == 4
    assert _seconds(_one(yellow)["Reference"]) == 100


@pytest.mark.parametrize("green", [" GF ", "gf", "GF "])
def test_flags_are_read_whatever_their_spacing(green: str) -> None:
    laps = _car(NORMAL, stops=[7])
    pd.testing.assert_frame_equal(
        ep.pit_stop_cost(laps.assign(TrackStatus=green)), ep.pit_stop_cost(laps)
    )


def test_blank_flags_are_no_flags() -> None:
    laps = _car(NORMAL, stops=[7])
    pd.testing.assert_frame_equal(
        ep.pit_stop_cost(laps.assign(TrackStatus="  ")),
        ep.pit_stop_cost(laps.drop(columns="TrackStatus")),
    )


@pytest.mark.parametrize("label", ["SlowZone", "SafetyCar"])
def test_sf_is_a_neutralisation_under_either_label(
    label: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(FLAG_STATUS, "SF", label)
    stop = _one(_car(NORMAL, stops=[7], flags={7: "SF"}))
    assert stop["Neutralised"] == True  # noqa: E712
    assert _seconds(stop["Cost"]) == 58


# --- stopped races ----------------------------------------------------------
def _assert_no_estimate(stop: pd.Series) -> None:
    assert stop[["Cost", "Reference", "ReferenceLaps", "ReferenceScope"]].isna().all()


@pytest.mark.parametrize("lap", [7, 8])
@pytest.mark.parametrize("flagged", [True, False])
def test_stoppage_seen_on_the_clock_has_no_estimate(lap: int, flagged: bool) -> None:
    laps = _car(NORMAL, stops=[7], stoppage={lap: 7000}, flags={lap: "SF"})
    if not flagged:
        laps = laps.drop(columns="TrackStatus")
    stop = _one(laps)
    _assert_no_estimate(stop)
    assert _seconds(stop["InLapTime"]) == 110 + 7000 * (lap == 7)
    assert _seconds(stop["OutLapTime"]) == 150 + 7000 * (lap == 8)
    assert pd.isna(stop["Neutralised"]) if not flagged else stop["Neutralised"]


@pytest.mark.parametrize("lap", [6, 7, 8])
@pytest.mark.parametrize("flag", ["RF", "RED", " rf "])
def test_red_flag_of_the_car_has_no_estimate(lap: int, flag: str) -> None:
    laps = _car(NORMAL, stops=[7], flags={lap: flag})
    for source in (laps, laps.drop(columns="Time")):
        stop = _one(source)
        _assert_no_estimate(stop)
        assert stop["Neutralised"] == True  # noqa: E712


def test_red_flag_recorded_by_another_car_has_no_estimate() -> None:
    laps = _car(NORMAL, stops=[7])
    _assert_no_estimate(_one(pd.concat([laps, _crossing(700, "RF")])))
    assert _seconds(_one(pd.concat([laps, _crossing(600, "RF")]))["Cost"]) == 56
    assert _seconds(_one(pd.concat([laps, _crossing(700, "SC")]))["Cost"]) == 58


def _held_clock(flag: str) -> pd.DataFrame:
    """Two cars whose clock was held for 7000 s: car 7 on lap 4, car 8 on lap 8.

    Car 8 ends lap 7 at 700 s, before the stoppage. Car 7 stops after it, from 630 to
    890 s on the held clock, so the two only look simultaneous (as at Spa 2024).
    """
    stopped = _car(NORMAL, stops=[7], stoppage={4: 7000}, flags={4: "SF"})
    other = _car([100.0] * 8, stoppage={8: 7000}, flags={7: flag}, car="8")
    return pd.concat([stopped, other])


@pytest.mark.parametrize("flag", ["RF", "FCY"])
def test_flags_are_compared_on_the_clock_of_each_car(flag: str) -> None:
    before = _one(_held_clock(flag))
    assert before["Neutralised"] == False  # noqa: E712
    assert _seconds(before["Cost"]) == 110 + 150 - 2 * 102  # laps 4 and 5 are out
    # The same crossing at 700 s, now after the stoppage, is during the visit.
    other = _car([100.0] * 8, stoppage={3: 7000}, flags={7: flag}, car="8")
    laps = pd.concat([_held_clock("GF").query("CarNumber == '7'"), other])
    assert _one(laps)["Neutralised"] == True  # noqa: E712


@pytest.mark.parametrize("glitch", [0, 2, 7000])
def test_mismatch_of_another_car_does_not_hide_a_red_flag(glitch: float) -> None:
    other = _car([130.0, 100.0], stoppage={2: glitch}, car="9")
    laps = [_car(NORMAL, stops=[7]), other, _crossing(700, "RF")]
    _assert_no_estimate(_one(pd.concat(laps)))


def test_stopped_out_lap_with_a_missing_time_has_no_estimate() -> None:
    # The next lap shows that the clock was held; the red flag comes from car 8.
    laps = _blank(_car(NORMAL, stops=[7], stoppage={8: 7000}), 8, "Time")
    other = _car([130.0, 100.0], stoppage={2: 7000}, car="9")
    _assert_no_estimate(_one(pd.concat([laps, other, _crossing(800, "RF")])))


@pytest.mark.parametrize(
    ("stops", "names"),
    [([7], ("Time",)), ([7], ("Time", "LapTime")), ([], ("Time",))],
)
def test_flag_of_a_crossing_without_a_time(
    stops: list[int], names: tuple[str, ...]
) -> None:
    other = _car([90.0, *[100.0] * 5, 110.0], stops=stops, flags={7: "RF"}, car="8")
    laps = pd.concat([_car(NORMAL, stops=[7]), _blank(other, 7, *names)])
    stop = ep.pit_stop_cost(laps).set_index("CarNumber").loc["7"]
    assert stop["Neutralised"] == True  # noqa: E712
    _assert_no_estimate(stop)


@pytest.mark.parametrize("name", ["Time", "LapTime"])
def test_reference_lap_with_a_missing_time_is_checked(name: str) -> None:
    laps = pd.concat([_car(NORMAL, stops=[7]), _crossing(400, "FCY")])
    assert _one(laps)["ReferenceLaps"] == 9
    assert _one(_blank(laps, 4, name))["ReferenceLaps"] == 9


def test_small_clock_differences_do_not_add_up() -> None:
    drift = dict.fromkeys(range(2, 7), 0.9)
    laps = pd.concat([_car(NORMAL, stops=[7], stoppage=drift), _crossing(631, "FCY")])
    assert _one(laps)["Neutralised"] == True  # noqa: E712


def test_long_repair_without_a_stoppage_keeps_its_estimate() -> None:
    seconds = [*NORMAL[:7], 12_000.0, *NORMAL[8:]]
    assert _seconds(_one(_car(seconds, stops=[7]))["Cost"]) == 110 + 12_000 - 202


def test_small_clock_differences_are_not_a_stoppage() -> None:
    assert _seconds(_one(_car(NORMAL, stops=[7], stoppage={7: 0.9}))["Cost"]) == (
        pytest.approx(58.9)
    )
    _assert_no_estimate(_one(_car(NORMAL, stops=[7], stoppage={7: 1.1})))


def test_stopped_lap_is_no_reference_and_does_not_hide_other_laps() -> None:
    laps = _car(NORMAL, stops=[7], stoppage={10: 7000})
    # Its lap time reaches back over the whole race: the clock does not.
    yellow = pd.concat([laps, _crossing(200, "FCY")])
    stop = _one(yellow)
    assert stop["Neutralised"] == False  # noqa: E712
    assert stop["ReferenceLaps"] == 8  # laps 2 (yellow) and 10 (stoppage) are out
    assert _seconds(stop["Reference"]) == 101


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


#: Stops on laps 7 and 11, so each out-lap is close to the other stop.
TWO_STOPS = [130.0, *[100.0] * 5, 110, 150, 100, 100, 110, 150, *[100.0] * 4]


@pytest.mark.parametrize("missing", ["column", "value"])
def test_out_laps_are_known_from_the_in_laps(missing: str) -> None:
    laps = _car(TWO_STOPS, stops=[7, 11])
    if missing == "column":
        unknown = laps.drop(columns="PitOutTime")
    else:
        unknown = laps.assign(PitOutTime=pd.NaT)
    costs = ep.pit_stop_cost(unknown)
    assert costs["Reference"].dt.total_seconds().tolist() == [100, 100]
    assert costs["ReferenceLaps"].tolist() == [8, 7]  # neither lap 8 nor lap 12
    assert costs["Cost"].dt.total_seconds().tolist() == [60, 60]
    pd.testing.assert_frame_equal(costs, ep.pit_stop_cost(laps))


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


def test_repeated_laps_are_no_reference() -> None:
    # Lap 3 comes three times with other times, lap 2 and 4 once: not enough.
    laps = _car([130.0, 100.0, 90.0, 100.0, 110.0, 150.0], stops=[5])
    third = laps[laps["LapNumber"] == 3]
    assert _one(laps)["ReferenceLaps"] == 3
    _assert_no_estimate(_one(pd.concat([laps, third, third])))
    longer = _car(NORMAL, stops=[7])
    again = longer[longer["LapNumber"] == 3].assign(LapTime=pd.Timedelta(seconds=1))
    assert _one(pd.concat([longer, again]))["ReferenceLaps"] == 9


def test_repeated_lap_does_not_date_the_next_one() -> None:
    laps = _car(NORMAL, stops=[7])
    again = laps[laps["LapNumber"] == 6].assign(Time=pd.Timedelta(seconds=580))
    stop = _one(pd.concat([laps, again]))  # not a clock held for 50 s on lap 7
    assert stop["ReferenceLaps"] == 9
    assert _seconds(stop["Cost"]) == 110 + 150 - 2 * 102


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


def _troubled_race(seed: int) -> pd.DataFrame:
    """The synthetic race with more of what real files contain."""
    rng = random.Random(seed)
    race = reference.synthetic_race(seed).reset_index(drop=True)
    rows = race.index.to_list()
    flags = {4: "SF", 27: "RF", 35: " gf "}
    race["TrackStatus"] = [
        flags.get(int(lap), flag)
        for lap, flag in zip(race["LapNumber"], race["TrackStatus"], strict=True)
    ]
    race.loc[rng.sample(rows, 4), "TrackStatus"] = None
    if seed % 2:  # stopped for an hour during lap 28, off the session clock
        race.loc[race["LapNumber"] == 28, "LapTime"] += pd.Timedelta(hours=1)
    race.loc[rng.sample(rows, 2), "LapTime"] += pd.Timedelta(seconds=2)  # glitches
    for name in ("Time", "PitOutTime", "CarNumber"):
        race.loc[rng.sample(rows, 4), name] = None
    repeated = race.loc[rng.sample(rows, 3)]
    return pd.concat([race, repeated.assign(LapTime=pd.Timedelta(seconds=80))])


def _records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """Plain rows, durations in seconds and missing values as None."""
    return [
        {
            key: None
            if pd.isna(value)
            else value.total_seconds()
            if isinstance(value, pd.Timedelta)
            else value
            for key, value in row.items()
        }
        for row in frame.to_dict("records")
    ]


class _Naive:
    """The definitions of the docstring, in plain loops over the rows."""

    def __init__(self, frame: pd.DataFrame, window: int) -> None:
        self.rows = _records(frame)
        for row in self.rows:
            row["Flag"] = (row["TrackStatus"] or "").strip().upper() or None
        self.window = window
        for car in {row["CarNumber"] for row in self.rows}:
            self.set_clock([row for row in self.rows if row["CarNumber"] == car])

    def lap(self, car: str, number: float) -> dict[str, Any]:
        """The lap if it is there exactly once, else an empty one."""
        found = [
            row
            for row in self.rows
            if row["CarNumber"] == car and row["LapNumber"] == number
        ]
        return found[0] if len(found) == 1 else dict.fromkeys(self.rows[0])

    def set_clock(self, laps: list[dict[str, Any]]) -> None:
        """Start and end of the laps of a car, on a clock that is never held."""
        lost, clock = 0.0, None
        for row in sorted(laps, key=lambda row: row["LapNumber"] or math.inf):
            car, number, seconds = row["CarNumber"], row["LapNumber"], row["LapTime"]
            now = row["PitInTime"] if row["Time"] is None else row["Time"]
            previous = {} if None in (car, number) else self.lap(car, number - 1)
            known = previous.get("LapNumber") and row is self.lap(car, number)
            clock = previous["Clock"] if known else None
            if now is None and clock is not None and seconds is not None:
                now = clock + seconds
            gap = 0.0
            if None not in (now, clock, seconds):
                gap = seconds - (now - clock)
            if gap > 1:
                lost += gap
            row["Clock"], row["Stopped"] = now, abs(gap) > 1
            row["End"] = None if now is None else now + lost
            row["Start"] = previous["End"] if known else None
            if row["Start"] is None and None not in (now, seconds):
                row["Start"] = row["End"] - seconds

    def seen(self, flags: set[str], begin: float | None, end: float | None) -> bool:
        if begin is None or end is None:
            return False
        return any(
            row["Flag"] in flags
            and row["End"] is not None
            and begin - 1e-6 <= row["End"] <= end + 1e-6
            for row in self.rows
        )

    def is_out_lap(self, row: dict[str, Any]) -> bool:
        return row["PitOutTime"] is not None or any(
            other["CarNumber"] == row["CarNumber"]
            and other["LapNumber"] == row["LapNumber"] - 1
            and other["PitInTime"] is not None
            for other in self.rows
        )

    def pool(self, car: str) -> dict[float, float]:
        """Lap times of the representative laps of a car, by lap number."""
        return {
            row["LapNumber"]: row["LapTime"]
            for row in self.rows
            if row["CarNumber"] == car
            and row["LapNumber"] > 1
            and row is self.lap(car, row["LapNumber"])
            and row["LapTime"] is not None
            and row["PitInTime"] is None
            and not self.is_out_lap(row)
            and row["Flag"] == "GF"
            and any(
                other["CarNumber"] == car
                and other["LapNumber"] == row["LapNumber"] - 1
                and other["Flag"] == "GF"
                for other in self.rows
            )
            and not self.seen({"FCY", "SF", "RF"}, row["Start"], row["End"])
            and not row["Stopped"]
        }

    def visit(self, row: dict[str, Any]) -> dict[str, Any]:
        car, lap = row["CarNumber"], row["LapNumber"]
        before, after = self.lap(car, lap - 1), self.lap(car, lap + 1)
        flags = [before["Flag"], row["Flag"], after["Flag"]]

        def recorded(codes: set[str]) -> bool:
            return self.seen(codes, row["Start"], row["End"]) or self.seen(
                codes, row["End"], after["End"]
            )

        neutralised = None if None in flags else False
        slow = {"FCY", "SF", "RF"}
        if slow & set(flags) or recorded(slow):
            neutralised = True
        red = "RF" in flags or recorded({"RF"})
        out = {
            "Neutralised": neutralised,
            "Cost": None,
            "Reference": None,
            "ReferenceLaps": None,
            "ReferenceScope": None,
        }
        pool = self.pool(car)
        near = [
            seconds
            for number, seconds in pool.items()
            if lap - self.window <= number < lap
            or lap + 1 < number <= lap + 1 + self.window
        ]
        used = near if len(near) >= 3 else list(pool.values())
        complete = (
            lap > 1
            and row is self.lap(car, lap)
            and row["LapTime"] is not None
            and not self.is_out_lap(row)
            and after["LapTime"] is not None
            and after["PitInTime"] is None
            and not red
            and not row["Stopped"]
            and not after["Stopped"]
        )
        if not complete or len(used) < 3:
            return out
        middle_lap = statistics.median(used)
        return {
            **out,
            "Cost": row["LapTime"] + after["LapTime"] - 2 * middle_lap,
            "Reference": middle_lap,
            "ReferenceLaps": len(used),
            "ReferenceScope": "near" if len(near) >= 3 else "race",
        }


@pytest.mark.parametrize("window", [0, 2, 5])
@pytest.mark.parametrize("make", [reference.synthetic_race, _troubled_race])
@pytest.mark.parametrize("seed", range(4))
def test_matches_a_naive_recomputation(
    seed: int, make: Callable[[int], pd.DataFrame], window: int
) -> None:
    race = make(seed)
    naive = _Naive(race, window)
    expected = [
        {"CarNumber": row["CarNumber"], "Lap": row["LapNumber"], **naive.visit(row)}
        for row in naive.rows
        if row["PitInTime"] is not None and row["CarNumber"] is not None
    ]
    found = _records(ep.pit_stop_cost(race, window=window))

    def ordered(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(rows, key=lambda row: (row["CarNumber"], row["Lap"]))

    assert len(found) == len(expected)
    for got, want in zip(ordered(found), ordered(expected), strict=True):
        assert {key: got[key] for key in want} == pytest.approx(want)
    for name in ("Cost", "Neutralised"):
        assert any(row[name] is not None for row in expected)


def test_naive_recomputation_meets_every_outcome() -> None:
    """The comparison above is only worth what its races contain."""
    costs = pd.concat([ep.pit_stop_cost(_troubled_race(seed)) for seed in range(4)])
    assert set(costs["Neutralised"].astype(object).map(str)) == {
        *("True", "False", "<NA>")
    }
    assert {"near", "race"} <= set(costs["ReferenceScope"].dropna())
    assert costs["Cost"].isna().any()
