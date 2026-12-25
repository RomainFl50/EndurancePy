"""Tests for per-driver day/night pace and best/worst stints (offline, synthetic)."""

from __future__ import annotations

import warnings
from typing import Any

import numpy as np
import pandas as pd
import pytest

import endurancepy as ep
import reference
from endurancepy.core import Laps, Session


def _make_laps(
    car: str,
    driver: str,
    seconds: list[float],
    *,
    hours: list[float] | float = 14.0,
    stint: list[float] | float = 1.0,
    track_status: list[str | None] | str | None = "GF",
    pit_in_laps: set[int] | None = None,
    pit_out_laps: set[int] | None = None,
    start_lap: int = 1,
    cls: str = "HYPERCAR",
) -> pd.DataFrame:
    """Build synthetic laps for one car/driver with explicit timing and flags."""
    n = len(seconds)
    lap_nums = np.arange(float(start_lap), float(start_lap + n))
    times = pd.to_timedelta(seconds, unit="s")
    elapsed = times.to_series().cumsum().to_numpy()
    pit_in = pd.Series(pd.NaT, index=range(n), dtype="timedelta64[ns]")
    pit_out = pd.Series(pd.NaT, index=range(n), dtype="timedelta64[ns]")
    if pit_in_laps:
        for i, lap in enumerate(lap_nums):
            if int(lap) in pit_in_laps:
                pit_in.iloc[i] = elapsed[i]
    if pit_out_laps:
        for i, lap in enumerate(lap_nums):
            if int(lap) in pit_out_laps:
                pit_out.iloc[i] = elapsed[i] - times[i]
    return pd.DataFrame(
        {
            "CarNumber": car,
            "Driver": driver,
            "Class": cls,
            "Stint": stint,
            "LapNumber": lap_nums,
            "LapTime": times,
            "Time": elapsed,
            "Hour": hours,
            "TrackStatus": track_status,
            "PitInTime": pit_in,
            "PitOutTime": pit_out,
        }
    )


def _row(table: pd.DataFrame, car: str, driver: str) -> pd.Series:
    match = table[(table["CarNumber"] == car) & (table["Driver"] == driver)]
    assert len(match) == 1
    return match.iloc[0]


# ---------------------------------------------------------------------------
# day_night_pace: normal, wrapping, boundaries, missing periods, agreement
# ---------------------------------------------------------------------------


def test_day_night_pace_basic_and_wrap_around_midnight() -> None:
    # Driver A: opening lap (excluded by green_only=True), 3 day laps, 3 night laps
    # crossing midnight (22.0, 23.5, 1.5). Faster at night by 1.0s.
    # Driver B: day laps only -> night columns must be missing, never 0.
    # Driver C: night laps only -> day columns must be missing, never 0.
    laps = pd.concat(
        [
            _make_laps(
                "7",
                "Driver A",
                [130.0, 202.0, 203.0, 204.0, 201.0, 202.0, 203.0],
                hours=[16.0, 17.0, 18.0, 19.9, 22.0, 23.5, 1.5],
            ),
            _make_laps(
                "7",
                "Driver B",
                [205.0, 206.0, 207.0],
                hours=[12.0, 13.0, 14.0],
                start_lap=8,
                stint=2.0,
            ),
            _make_laps(
                "8",
                "Driver C",
                [250.0, 200.0, 201.0, 202.0],
                hours=[21.0, 22.0, 0.5, 5.9],
            ),
        ],
        ignore_index=True,
    )

    table = ep.day_night_pace(laps)
    assert list(table.columns) == [
        "CarNumber",
        "Driver",
        "Class",
        "DayLaps",
        "DayMedianLap",
        "NightLaps",
        "NightMedianLap",
        "NightDelta",
    ]
    assert len(table) == 3

    a = _row(table, "7", "Driver A")
    assert a["Class"] == "HYPERCAR"
    assert a["DayLaps"] == 3
    assert a["DayMedianLap"] == pd.Timedelta(seconds=203.0)
    assert a["NightLaps"] == 3
    assert a["NightMedianLap"] == pd.Timedelta(seconds=202.0)
    assert a["NightDelta"] == pd.Timedelta(seconds=-1.0)

    b = _row(table, "7", "Driver B")
    # Note: lap 8 starts after lap 7 (same car, GF), so all 3 laps are fully green.
    assert b["DayLaps"] == 3
    assert b["DayMedianLap"] == pd.Timedelta(seconds=206.0)
    assert pd.isna(b["NightLaps"])
    assert pd.isna(b["NightMedianLap"])
    assert pd.isna(b["NightDelta"])

    c = _row(table, "8", "Driver C")
    assert pd.isna(c["DayLaps"])
    assert pd.isna(c["DayMedianLap"])
    assert c["NightLaps"] == 3  # lap 1 excluded
    assert c["NightMedianLap"] == pd.Timedelta(seconds=201.0)
    assert pd.isna(c["NightDelta"])


def test_day_night_pace_hour_boundaries_and_non_wrapping_window() -> None:
    # Half-open [night_start, night_end): hour == night_start is night,
    # hour == night_end is day.
    laps = _make_laps(
        "7",
        "Driver A",
        [150.0, 100.0, 102.0, 104.0, 106.0],
        hours=[19.0, 20.0, 5.999, 6.0, 19.999],
    )
    table = ep.day_night_pace(laps, night_start=20.0, night_end=6.0)
    row = table.iloc[0]
    assert row["NightLaps"] == 2
    assert row["NightMedianLap"] == pd.Timedelta(seconds=101.0)
    assert row["DayLaps"] == 2
    assert row["DayMedianLap"] == pd.Timedelta(seconds=105.0)
    assert row["NightDelta"] == pd.Timedelta(seconds=-4.0)

    # Non-wrapping night window: [1.0, 5.0)
    laps2 = _make_laps(
        "7",
        "Driver A",
        [150.0, 100.0, 102.0, 104.0, 106.0],
        hours=[0.5, 1.0, 4.5, 5.0, 23.0],
    )
    t2 = ep.day_night_pace(laps2, night_start=1.0, night_end=5.0)
    r2 = t2.iloc[0]
    assert r2["NightLaps"] == 2
    assert r2["NightMedianLap"] == pd.Timedelta(seconds=101.0)
    assert r2["DayLaps"] == 2
    assert r2["DayMedianLap"] == pd.Timedelta(seconds=105.0)

    # End at 24.0 means [20.0, 24.0)
    laps3 = _make_laps(
        "7",
        "Driver A",
        [150.0, 100.0, 102.0, 104.0],
        hours=[19.0, 20.0, 23.5, 0.5],
    )
    t3 = ep.day_night_pace(laps3, night_start=20.0, night_end=24.0)
    r3 = t3.iloc[0]
    assert r3["NightLaps"] == 2
    assert r3["DayLaps"] == 1

    # Equal endpoints -> empty night window (all laps are day).
    t4 = ep.day_night_pace(laps3, night_start=20.0, night_end=20.0)
    assert t4.iloc[0]["DayLaps"] == 3
    assert pd.isna(t4.iloc[0]["NightLaps"])

    # (0.0, 24.0) -> full 24h night window (all laps are night).
    t5 = ep.day_night_pace(laps3, night_start=0.0, night_end=24.0)
    assert pd.isna(t5.iloc[0]["DayLaps"])
    assert t5.iloc[0]["NightLaps"] == 3


def test_day_night_pace_green_only_and_agreement_with_driver_summary() -> None:
    # Driver A: all day, includes opening lap, pit in/out, FCY + restart lap.
    # Driver B: all night, includes SC + restart lap.
    # Driver C: only pit laps (tests green_only=False fallback).
    laps = pd.concat(
        [
            _make_laps(
                "7",
                "Driver A",
                [130.0, 100.0, 102.0, 160.0, 170.0, 104.0, 180.0, 140.0, 106.0],
                hours=[14.0] * 9,
                track_status=["GF", "GF", "GF", "GF", "GF", "GF", "FCY", "GF", "GF"],
                pit_in_laps={4},
                pit_out_laps={5},
            ),
            _make_laps(
                "8",
                "Driver B",
                [135.0, 101.0, 190.0, 145.0, 103.0, 105.0],
                hours=[23.0] * 6,
                track_status=["GF", "GF", "SC", "GF", "GF", "GF"],
            ),
            _make_laps(
                "9",
                "Driver C",
                [160.0, 170.0],
                hours=[15.0, 15.5],
                pit_in_laps={1},
                pit_out_laps={2},
            ),
        ],
        ignore_index=True,
    )

    for green_only in (True, False):
        dn = ep.day_night_pace(laps, green_only=green_only)
        ds = ep.driver_summary(laps, green_only=green_only)

        # Exact same driver rows and order as driver_summary
        assert dn[["CarNumber", "Driver", "Class"]].equals(
            ds[["CarNumber", "Driver", "Class"]]
        )

        # Single-period drivers must match driver_summary's MedianLap identically.
        assert (
            _row(dn, "7", "Driver A")["DayMedianLap"]
            == _row(ds, "7", "Driver A")["MedianLap"]
        )
        assert (
            _row(dn, "8", "Driver B")["NightMedianLap"]
            == _row(ds, "8", "Driver B")["MedianLap"]
        )
        if green_only:
            assert pd.isna(_row(dn, "9", "Driver C")["DayMedianLap"])
            assert pd.isna(_row(dn, "9", "Driver C")["DayLaps"])
            assert pd.isna(_row(ds, "9", "Driver C")["MedianLap"])
        else:
            assert (
                _row(dn, "9", "Driver C")["DayMedianLap"]
                == _row(ds, "9", "Driver C")["MedianLap"]
            )
            assert _row(dn, "9", "Driver C")["DayLaps"] == 2

    # Verify exact counted laps under green_only=True for Driver A:
    # lap 1 opening, 4 pit-in, 5 pit-out, 7 FCY, 8 restart -> laps 2, 3, 6, 9 count.
    dn_green = ep.day_night_pace(laps, green_only=True)
    a_green = _row(dn_green, "7", "Driver A")
    assert a_green["DayLaps"] == 4
    assert a_green["DayMedianLap"] == pd.Timedelta(seconds=103.0)


def test_day_night_pace_only_neutralised_night_laps_stays_missing() -> None:
    # Driver drives clean green laps by day, and only SC laps at night ->
    # NightLaps and NightMedianLap must be missing (not 0) with green_only=True.
    laps = _make_laps(
        "7",
        "Driver A",
        [130.0, 100.0, 102.0, 104.0, 200.0, 200.0],
        hours=[18.0, 18.5, 19.0, 19.5, 21.0, 21.5],
        track_status=["GF", "GF", "GF", "GF", "SC", "SC"],
    )
    row = ep.day_night_pace(laps, green_only=True).iloc[0]
    assert row["DayLaps"] == 3
    assert row["DayMedianLap"] == pd.Timedelta(seconds=102.0)
    assert pd.isna(row["NightLaps"])
    assert pd.isna(row["NightMedianLap"])
    assert pd.isna(row["NightDelta"])


def test_day_night_pace_without_recorded_flags_drops_opening_lap_only() -> None:
    laps = _make_laps(
        "7",
        "Driver A",
        [130.0, 100.0, 102.0, 99.0, 101.0],
        hours=[15.0, 16.0, 17.0, 22.0, 23.0],
        track_status=None,
    )
    row = ep.day_night_pace(laps, green_only=True).iloc[0]
    assert row["DayLaps"] == 2
    assert row["DayMedianLap"] == pd.Timedelta(seconds=101.0)
    assert row["NightLaps"] == 2
    assert row["NightMedianLap"] == pd.Timedelta(seconds=100.0)
    assert row["NightDelta"] == pd.Timedelta(seconds=-1.0)


def test_day_night_pace_accepts_session_and_laps() -> None:
    laps = Laps(
        _make_laps(
            "7",
            "Driver A",
            [130.0, 100.0, 102.0, 101.0, 103.0],
            hours=[15.0, 16.0, 17.0, 22.0, 23.0],
        )
    )
    session = Session(2024, "WEC", "Le Mans", "Race")
    session._laps = laps
    pd.testing.assert_frame_equal(ep.day_night_pace(session), ep.day_night_pace(laps))


def test_day_night_pace_validation() -> None:
    empty = pd.DataFrame()
    for bad in (
        -0.1,
        -5,
        24.1,
        25,
        float("nan"),
        float("inf"),
        float("-inf"),
        True,
        False,
    ):
        with pytest.raises(ValueError, match="night_start"):
            ep.day_night_pace(empty, night_start=bad)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="night_end"):
            ep.day_night_pace(empty, night_end=bad)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# best_worst_stints: normal, filtering, single stint, ties, agreement
# ---------------------------------------------------------------------------


def test_best_worst_stints_basic_and_min_laps_filtering() -> None:
    # Driver A on car 7:
    # - Stint 1 (laps 1-6): lap 1 opening, lap 6 pit-in
    #   -> 4 counted laps [104, 105, 106, 107], median 105.5
    # - Stint 2 (laps 7-10): lap 7 pit-out, lap 10 pit-in
    #   -> 2 counted laps [95, 96], excluded (< min_laps=3)
    # - Stint 3 (laps 11-16): lap 11 pit-out, lap 16 pit-in
    #   -> 4 counted laps [100, 101, 102, 103], median 101.5 (best)
    # - Stint 4 (laps 17-22): lap 17 pit-out, lap 22 pit-in
    #   -> 4 counted laps [108, 109, 110, 111], median 109.5 (worst)
    laps = pd.concat(
        [
            _make_laps(
                "7",
                "Driver A",
                [130.0, 104.0, 105.0, 106.0, 107.0, 150.0],
                stint=1.0,
                start_lap=1,
                pit_in_laps={6},
            ),
            _make_laps(
                "7",
                "Driver A",
                [160.0, 95.0, 96.0, 150.0],
                stint=2.0,
                start_lap=7,
                pit_out_laps={7},
                pit_in_laps={10},
            ),
            _make_laps(
                "7",
                "Driver A",
                [160.0, 100.0, 101.0, 102.0, 103.0, 150.0],
                stint=3.0,
                start_lap=11,
                pit_out_laps={11},
                pit_in_laps={16},
            ),
            _make_laps(
                "7",
                "Driver A",
                [160.0, 108.0, 109.0, 110.0, 111.0, 150.0],
                stint=4.0,
                start_lap=17,
                pit_out_laps={17},
                pit_in_laps={22},
            ),
        ],
        ignore_index=True,
    )

    table = ep.best_worst_stints(laps, min_laps=3)
    assert list(table.columns) == [
        "CarNumber",
        "Driver",
        "Class",
        "Stints",
        "BestStint",
        "BestStartLap",
        "BestEndLap",
        "BestLaps",
        "BestMedianLap",
        "WorstStint",
        "WorstStartLap",
        "WorstEndLap",
        "WorstLaps",
        "WorstMedianLap",
    ]
    row = _row(table, "7", "Driver A")
    assert row["Class"] == "HYPERCAR"
    assert row["Stints"] == 3  # Stint 2 excluded (< 3 counted laps)
    assert row["BestStint"] == 3
    assert (row["BestStartLap"], row["BestEndLap"], row["BestLaps"]) == (11, 16, 4)
    assert row["BestMedianLap"] == pd.Timedelta(seconds=101.5)
    assert row["WorstStint"] == 4
    assert (row["WorstStartLap"], row["WorstEndLap"], row["WorstLaps"]) == (17, 22, 4)
    assert row["WorstMedianLap"] == pd.Timedelta(seconds=109.5)

    # Lowering min_laps=2 makes Stint 2 (median 95.5s) eligible and the new best!
    relaxed = ep.best_worst_stints(laps, min_laps=2).iloc[0]
    assert relaxed["Stints"] == 4
    assert relaxed["BestStint"] == 2
    assert relaxed["BestLaps"] == 2
    assert relaxed["BestMedianLap"] == pd.Timedelta(seconds=95.5)

    # Raising min_laps=5 leaves no eligible stints -> typed empty DataFrame.
    none_eligible = ep.best_worst_stints(laps, min_laps=5)
    assert none_eligible.empty
    pd.testing.assert_series_equal(none_eligible.dtypes, table.dtypes)


def test_best_worst_stints_single_eligible_stint_leaves_worst_missing() -> None:
    # Stint 1 has 4 counted laps; Stint 2 has only 1 counted lap -> 1 eligible stint.
    laps = pd.concat(
        [
            _make_laps(
                "7",
                "Driver A",
                [130.0, 100.0, 101.0, 102.0, 103.0, 150.0],
                stint=1.0,
                start_lap=1,
                pit_in_laps={6},
            ),
            _make_laps(
                "7",
                "Driver A",
                [160.0, 99.0, 150.0],
                stint=2.0,
                start_lap=7,
                pit_out_laps={7},
                pit_in_laps={9},
            ),
        ],
        ignore_index=True,
    )
    table = ep.best_worst_stints(laps, min_laps=3)
    assert len(table) == 1
    row = table.iloc[0]
    assert row["Stints"] == 1
    assert row["BestStint"] == 1
    assert (row["BestStartLap"], row["BestEndLap"], row["BestLaps"]) == (1, 6, 4)
    assert row["BestMedianLap"] == pd.Timedelta(seconds=101.5)
    for col in (
        "WorstStint",
        "WorstStartLap",
        "WorstEndLap",
        "WorstLaps",
        "WorstMedianLap",
    ):
        assert pd.isna(row[col]), f"{col} should be missing for a single eligible stint"


def test_best_worst_stints_ties_pick_distinct_stints_deterministically() -> None:
    # Two eligible stints with identical median pace -> earliest is best,
    # latest is worst.
    laps = pd.concat(
        [
            _make_laps(
                "7", "Driver A", [130.0, 100.0, 101.0, 102.0], stint=1.0, start_lap=1
            ),
            _make_laps("7", "Driver A", [100.0, 101.0, 102.0], stint=2.0, start_lap=5),
        ],
        ignore_index=True,
    )
    row = ep.best_worst_stints(laps, min_laps=3).iloc[0]
    assert row["Stints"] == 2
    assert row["BestStint"] == 1
    assert row["WorstStint"] == 2
    assert row["BestMedianLap"] == row["WorstMedianLap"] == pd.Timedelta(seconds=101.0)


def test_best_worst_stints_agrees_with_stint_summary() -> None:
    # Multi-car, multi-driver race with FCY, pits and multiple stints.
    race = reference.synthetic_race(1, cars=6, laps=40)
    for green_only in (True, False):
        bw = ep.best_worst_stints(race, min_laps=3, green_only=green_only)
        ss = ep.stint_summary(race, green_only=green_only)
        assert not bw.empty
        for _, row in bw.iterrows():
            car = row["CarNumber"]
            best = ss[(ss["CarNumber"] == car) & (ss["Stint"] == row["BestStint"])]
            assert len(best) == 1
            best_row = best.iloc[0]
            # For single-driver stints, median and lap span must match stint_summary.
            if best_row["Driver"] == row["Driver"]:
                assert row["BestMedianLap"] == best_row["MedianLap"]
                assert row["BestStartLap"] == best_row["StartLap"]
                assert row["BestEndLap"] == best_row["EndLap"]
            if pd.notna(row["WorstStint"]):
                worst = ss[
                    (ss["CarNumber"] == car) & (ss["Stint"] == row["WorstStint"])
                ]
                assert len(worst) == 1
                worst_row = worst.iloc[0]
                if worst_row["Driver"] == row["Driver"]:
                    assert row["WorstMedianLap"] == worst_row["MedianLap"]
                    assert row["WorstStartLap"] == worst_row["StartLap"]
                    assert row["WorstEndLap"] == worst_row["EndLap"]
                assert row["BestMedianLap"] <= row["WorstMedianLap"]


def test_best_worst_stints_green_only_false_includes_neutralised_laps() -> None:
    # Stint 1: clean green laps [100, 101, 102].
    # Stint 2: 3 FCY laps [200, 200, 200] -> excluded when green_only=True,
    # becomes the worst stint when green_only=False.
    laps = pd.concat(
        [
            _make_laps(
                "7", "Driver A", [130.0, 100.0, 101.0, 102.0], stint=1.0, start_lap=1
            ),
            _make_laps(
                "7",
                "Driver A",
                [200.0, 200.0, 200.0],
                stint=2.0,
                start_lap=5,
                track_status="FCY",
            ),
        ],
        ignore_index=True,
    )
    green = ep.best_worst_stints(laps, min_laps=3, green_only=True).iloc[0]
    assert green["Stints"] == 1
    assert green["BestStint"] == 1
    assert pd.isna(green["WorstStint"])

    all_laps = ep.best_worst_stints(laps, min_laps=3, green_only=False).iloc[0]
    assert all_laps["Stints"] == 2
    assert all_laps["BestStint"] == 1
    assert all_laps["WorstStint"] == 2
    assert all_laps["WorstMedianLap"] == pd.Timedelta(seconds=200.0)


def test_best_worst_stints_validation() -> None:
    empty = pd.DataFrame()
    for bad in (0, -1, -10, 1.5, float("nan"), True, False):
        with pytest.raises(ValueError, match="min_laps"):
            ep.best_worst_stints(empty, min_laps=bad)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Robustness: hostile inputs, immutability, row-order invariance
# ---------------------------------------------------------------------------


RACE = reference.synthetic_race(1, cars=6, laps=30).copy()
RACE["Hour"] = (19.5 + RACE["Time"].dt.total_seconds() / 3600.0) % 24.0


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
    "infinite hours": RACE.assign(Hour=np.inf),
    **{f"without {name}": RACE.drop(columns=name) for name in RACE},
    **{f"empty {name}": _all_missing(RACE, name) for name in RACE},
}

DRIVER_TABLES: dict[str, Any] = {
    "day_night_pace": ep.day_night_pace,
    "day_night_pace_all": lambda df: ep.day_night_pace(df, green_only=False),
    "best_worst_stints": ep.best_worst_stints,
    "best_worst_stints_all": lambda df: ep.best_worst_stints(df, green_only=False),
}


@pytest.mark.parametrize("table", DRIVER_TABLES)
@pytest.mark.parametrize("case", HOSTILE)
def test_typed_table_whatever_the_input(case: str, table: str) -> None:
    laps = HOSTILE[case]
    before = laps.copy(deep=True)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        result = DRIVER_TABLES[table](laps)
    pd.testing.assert_series_equal(result.dtypes, DRIVER_TABLES[table](RACE).dtypes)
    assert list(result.index) == list(range(len(result)))
    pd.testing.assert_frame_equal(laps, before)


@pytest.mark.parametrize("table", DRIVER_TABLES)
def test_row_order_does_not_matter(table: str) -> None:
    ordered = RACE.sort_values(["CarNumber", "LapNumber"]).reset_index(drop=True)
    shuffled = ordered.sample(frac=1.0, random_state=42).reset_index(drop=True)
    pd.testing.assert_frame_equal(
        DRIVER_TABLES[table](shuffled), DRIVER_TABLES[table](ordered)
    )


def test_day_night_pace_all_day_or_all_night_matches_driver_summary_exactly() -> None:
    race = reference.synthetic_race(1, cars=6, laps=40).copy()
    race["Hour"] = (19.5 + race["Time"].dt.total_seconds() / 3600.0) % 24.0
    for green_only in (True, False):
        ds = ep.driver_summary(race, green_only=green_only)
        all_day = ep.day_night_pace(
            race, night_start=20.0, night_end=20.0, green_only=green_only
        )
        all_night = ep.day_night_pace(
            race, night_start=0.0, night_end=24.0, green_only=green_only
        )
        pd.testing.assert_series_equal(
            all_day["DayMedianLap"], ds["MedianLap"], check_names=False
        )
        assert all_day["NightLaps"].isna().all()
        assert all_day["NightMedianLap"].isna().all()
        assert all_day["NightDelta"].isna().all()

        pd.testing.assert_series_equal(
            all_night["NightMedianLap"], ds["MedianLap"], check_names=False
        )
        assert all_night["DayLaps"].isna().all()
        assert all_night["DayMedianLap"].isna().all()
        assert all_night["NightDelta"].isna().all()


def test_day_night_pace_modulo_hours_matches_add_day_night() -> None:
    # Hours outside [0, 24) wrap modulo 24, matching plotting.add_day_night.
    laps = _make_laps(
        "7",
        "Driver A",
        [130.0, 100.0, 102.0, 110.0, 112.0],
        hours=[
            14.0,
            25.0,
            -1.0,
            34.0,
            38.0,
        ],  # 25->1 (night), -1->23 (night), 34->10 (day), 38->14 (day)
    )
    row = ep.day_night_pace(laps).iloc[0]
    assert row["NightLaps"] == 2
    assert row["NightMedianLap"] == pd.Timedelta(seconds=101.0)
    assert row["DayLaps"] == 2
    assert row["DayMedianLap"] == pd.Timedelta(seconds=111.0)
    assert row["NightDelta"] == pd.Timedelta(seconds=-10.0)


def test_best_worst_stints_shared_stint_and_missing_lap_numbers() -> None:
    # Driver B only appears on the pit-in lap of Stint 1 -> excluded, does not
    # pollute Driver A's Stint 1.
    a_stint1 = _make_laps(
        "7", "Driver A", [130.0, 100.0, 101.0, 102.0], stint=1.0, start_lap=1
    )
    b_inlap = _make_laps(
        "7", "Driver B", [160.0], stint=1.0, start_lap=5, pit_in_laps={5}
    )
    a_stint2 = _make_laps(
        "7",
        "Driver A",
        [165.0, 105.0, 106.0, 107.0],
        stint=2.0,
        start_lap=6,
        pit_out_laps={6},
    )
    laps = pd.concat([a_stint1, b_inlap, a_stint2], ignore_index=True)
    bw = ep.best_worst_stints(laps, min_laps=3)
    assert list(bw["Driver"]) == ["Driver A"]
    row = bw.iloc[0]
    assert row["BestStint"] == 1
    assert (row["BestStartLap"], row["BestEndLap"], row["BestLaps"]) == (1, 4, 3)
    assert row["BestMedianLap"] == pd.Timedelta(seconds=101.0)
    assert row["WorstStint"] == 2
    assert (row["WorstStartLap"], row["WorstEndLap"], row["WorstLaps"]) == (6, 9, 3)
    assert row["WorstMedianLap"] == pd.Timedelta(seconds=106.0)

    # Session wrapper works identically to Laps.
    session = Session(2024, "WEC", "Le Mans", "Race")
    session._laps = Laps(laps)
    pd.testing.assert_frame_equal(ep.best_worst_stints(session, min_laps=3), bw)

    # Missing LapNumber on the best stint must stay <NA>
    # (never borrow the worst stint's span).
    no_lapnum = laps.copy()
    no_lapnum.loc[no_lapnum["Stint"] == 1.0, "LapNumber"] = np.nan
    bw_nan = ep.best_worst_stints(no_lapnum, min_laps=3, green_only=False).iloc[0]
    assert bw_nan["BestStint"] == 1
    assert pd.isna(bw_nan["BestStartLap"])
    assert pd.isna(bw_nan["BestEndLap"])
    assert bw_nan["WorstStint"] == 2
    assert (bw_nan["WorstStartLap"], bw_nan["WorstEndLap"]) == (6, 9)


def test_car_changing_class_takes_the_latest() -> None:
    laps = _make_laps(
        "7",
        "Driver A",
        [130.0, 100.0, 101.0, 102.0],
        hours=[14.0, 15.0, 22.0, 23.0],
        cls="LMP2",
    )
    laps["Class"] = ["LMP2", "LMP2", "LMP3", None]
    shuffled = laps.iloc[[2, 3, 0, 1]]
    assert ep.day_night_pace(shuffled)["Class"].tolist() == ["LMP3"]
    assert ep.best_worst_stints(shuffled, min_laps=3)["Class"].tolist() == ["LMP3"]
