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
    driver: str | list[str | None],
    seconds: list[float],
    *,
    hours: list[Any] | float = 14.0,
    stint: list[float] | float = 1.0,
    track_status: list[str | None] | str | None = "GF",
    pit_in_laps: set[int] | None = None,
    pit_out_laps: set[int] | None = None,
    start_lap: int = 1,
    cls: str = "HYPERCAR",
) -> pd.DataFrame:
    """Build synthetic laps for one car with explicit timing, hours and flags."""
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
# day_night_pace: defaults, wrapping, boundaries, missing Hour, agreement
# ---------------------------------------------------------------------------


def test_day_night_pace_default_window_and_wrap_around_midnight() -> None:
    # Default window is [20.0, 6.0):
    # - Driver A: opening lap (excluded), 3 day laps (17, 18, 19.99),
    #   3 night laps wrapping midnight (20.0, 23.5, 1.5). Faster at night by 1.0s.
    # - Driver B: day laps only -> night columns missing, never 0.
    # - Driver C: night laps only -> day columns missing, never 0.
    laps = pd.concat(
        [
            _make_laps(
                "7",
                "Driver A",
                [130.0, 202.0, 203.0, 204.0, 201.0, 202.0, 203.0],
                hours=[16.0, 17.0, 18.0, 19.99, 20.0, 23.5, 1.5],
            ),
            _make_laps(
                "7",
                "Driver B",
                [205.0, 206.0, 207.0],
                hours=[6.0, 13.0, 14.0],
                start_lap=8,
                stint=2.0,
            ),
            _make_laps(
                "8",
                "Driver C",
                [250.0, 200.0, 201.0, 202.0],
                hours=[21.0, 22.0, 0.5, 5.99],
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
    assert list(zip(table["CarNumber"], table["Driver"], strict=True)) == [
        ("7", "Driver A"),
        ("7", "Driver B"),
        ("8", "Driver C"),
    ]

    a = _row(table, "7", "Driver A")
    assert a["Class"] == "HYPERCAR"
    assert a["DayLaps"] == 3
    assert a["DayMedianLap"] == pd.Timedelta(seconds=203.0)
    assert a["NightLaps"] == 3
    assert a["NightMedianLap"] == pd.Timedelta(seconds=202.0)
    assert a["NightDelta"] == pd.Timedelta(seconds=-1.0)

    b = _row(table, "7", "Driver B")
    assert b["DayLaps"] == 3
    assert b["DayMedianLap"] == pd.Timedelta(seconds=206.0)
    assert pd.isna(b["NightLaps"])
    assert pd.isna(b["NightMedianLap"])
    assert pd.isna(b["NightDelta"])

    c = _row(table, "8", "Driver C")
    assert pd.isna(c["DayLaps"])
    assert pd.isna(c["DayMedianLap"])
    assert c["NightLaps"] == 3
    assert c["NightMedianLap"] == pd.Timedelta(seconds=201.0)
    assert pd.isna(c["NightDelta"])


def test_day_night_pace_hour_boundaries_and_add_day_night_convention() -> None:
    # Half-open [night_start % 24, night_end % 24):
    # hour == night_start is night, hour == night_end is day.
    laps = _make_laps(
        "7",
        "Driver A",
        [150.0, 100.0, 102.0, 104.0, 106.0],
        hours=[19.0, 20.0, 5.999, 6.0, 19.999],
    )
    row = ep.day_night_pace(laps, night_start=20.0, night_end=6.0).iloc[0]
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
    r2 = ep.day_night_pace(laps2, night_start=1.0, night_end=5.0).iloc[0]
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
    r3 = ep.day_night_pace(laps3, night_start=20.0, night_end=24.0).iloc[0]
    assert r3["NightLaps"] == 2
    assert r3["DayLaps"] == 1

    # Fractional start and end bounds, including exact equality:
    # wrapping [20.5, 5.5): 20.49 is day, 20.5 is night, 5.49 is night, 5.5 is day.
    frac_wrap = _make_laps(
        "7",
        "Driver A",
        [150.0, 100.0, 102.0, 110.0, 114.0],
        hours=[19.0, 20.5, 5.49, 5.5, 20.49],
    )
    rf = ep.day_night_pace(frac_wrap, night_start=20.5, night_end=5.5).iloc[0]
    assert rf["NightLaps"] == 2
    assert rf["NightMedianLap"] == pd.Timedelta(seconds=101.0)
    assert rf["DayLaps"] == 2
    assert rf["DayMedianLap"] == pd.Timedelta(seconds=112.0)
    assert rf["NightDelta"] == pd.Timedelta(seconds=-11.0)

    # Non-wrapping fractional window [1.5, 4.5):
    # 1.49 day, 1.5 night, 4.49 night, 4.5 day.
    frac_nowrap = _make_laps(
        "7",
        "Driver A",
        [150.0, 100.0, 102.0, 110.0, 114.0],
        hours=[12.0, 1.5, 4.49, 4.5, 1.49],
    )
    rfn = ep.day_night_pace(frac_nowrap, night_start=1.5, night_end=4.5).iloc[0]
    assert rfn["NightLaps"] == 2
    assert rfn["NightMedianLap"] == pd.Timedelta(seconds=101.0)
    assert rfn["DayLaps"] == 2
    assert rfn["DayMedianLap"] == pd.Timedelta(seconds=112.0)
    assert rfn["NightDelta"] == pd.Timedelta(seconds=-11.0)

    # Equal modulo-24 endpoints ((20, 20) and (0, 24)) -> empty night window,
    # matching plotting.add_day_night which shades nothing in both cases.
    for ns, ne in ((20.0, 20.0), (0.0, 24.0), (24.0, 0.0)):
        r_empty = ep.day_night_pace(laps3, night_start=ns, night_end=ne).iloc[0]
        assert r_empty["DayLaps"] == 3
        assert r_empty["DayMedianLap"] == pd.Timedelta(seconds=102.0)
        assert pd.isna(r_empty["NightLaps"])
        assert pd.isna(r_empty["NightMedianLap"])
        assert pd.isna(r_empty["NightDelta"])


def test_day_night_pace_missing_hour_does_not_promote_pit_lap_to_pace() -> None:
    # Driver A has clean laps (130, 100, 100 s) without Hour and an in-lap (160 s)
    # with Hour=14.0. With green_only=False, clean-lap selection happens on ALL
    # laps (matching driver_summary -> 100 s), so the in-lap must NOT become pace.
    # Driver B has valid Hour on clean laps; Driver C has no Hour at all and keeps
    # a row with missing values because the session has valid Hour data.
    laps = pd.concat(
        [
            _make_laps(
                "7",
                "Driver A",
                [130.0, 100.0, 100.0, 160.0],
                hours=[np.nan, np.nan, np.nan, 14.0],
                pit_in_laps={4},
            ),
            _make_laps(
                "8",
                "Driver B",
                [130.0, 102.0, 104.0],
                hours=[14.0, 14.5, 15.0],
            ),
            _make_laps(
                "9",
                "Driver C",
                [130.0, 105.0, 107.0],
                hours=[np.nan, np.nan, np.nan],
            ),
        ],
        ignore_index=True,
    )

    ds = ep.driver_summary(laps, green_only=False)
    assert _row(ds, "7", "Driver A")["MedianLap"] == pd.Timedelta(seconds=100.0)

    dn = ep.day_night_pace(laps, green_only=False)
    assert list(zip(dn["CarNumber"], dn["Driver"], strict=True)) == [
        ("7", "Driver A"),
        ("8", "Driver B"),
        ("9", "Driver C"),
    ]
    a = _row(dn, "7", "Driver A")
    assert pd.isna(a["DayLaps"])
    assert pd.isna(a["DayMedianLap"])
    assert pd.isna(a["NightLaps"])
    assert pd.isna(a["NightMedianLap"])

    b = _row(dn, "8", "Driver B")
    assert b["DayLaps"] == 3
    assert b["DayMedianLap"] == pd.Timedelta(seconds=104.0)

    c = _row(dn, "9", "Driver C")
    assert pd.isna(c["DayLaps"])
    assert pd.isna(c["DayMedianLap"])
    assert pd.isna(c["NightLaps"])
    assert pd.isna(c["NightMedianLap"])

    # When NO lap in the input has a finite Hour, the table is typed and empty.
    no_hour = laps.assign(Hour=np.nan)
    empty = ep.day_night_pace(no_hour, green_only=False)
    assert empty.empty
    pd.testing.assert_series_equal(empty.dtypes, dn.dtypes)


def test_day_night_pace_object_hour_with_pd_na_does_not_raise_or_mutate() -> None:
    laps = _make_laps(
        "7",
        "Driver A",
        [130.0, 100.0, 102.0, 104.0],
        hours=14.0,
    )
    laps["Hour"] = pd.Series([pd.NA, 15.0, 22.0, pd.NA], dtype=object)
    before = laps.copy(deep=True)

    table = ep.day_night_pace(laps, green_only=True)
    pd.testing.assert_frame_equal(laps, before)
    row = _row(table, "7", "Driver A")
    assert row["DayLaps"] == 1
    assert row["DayMedianLap"] == pd.Timedelta(seconds=100.0)
    assert row["NightLaps"] == 1
    assert row["NightMedianLap"] == pd.Timedelta(seconds=102.0)
    assert row["NightDelta"] == pd.Timedelta(seconds=2.0)


@pytest.mark.parametrize("nat_dtype", ["datetime64[ns]", "timedelta64[ns]"])
def test_day_night_pace_all_nat_hour_returns_typed_empty_table(nat_dtype: str) -> None:
    laps = _make_laps("7", "Driver A", [130.0, 100.0], hours=14.0)
    laps["Hour"] = pd.Series([pd.NaT, pd.NaT], dtype=nat_dtype)
    before = laps.copy(deep=True)

    result = ep.day_night_pace(laps)
    assert result.empty
    pd.testing.assert_series_equal(result.dtypes, ep.day_night_pace(BASE_RACE).dtypes)
    pd.testing.assert_frame_equal(laps, before)


def test_day_night_pace_keeps_driver_row_when_only_anonymous_lap_has_hour() -> None:
    # Driver=[None, "A"] and Hour=[15.0, nan]: driver_summary returns "A", and
    # the session has a finite Hour, so day_night_pace must keep "A" with missing
    # day/night values rather than dropping it.
    laps = _make_laps(
        "7",
        [None, "A"],
        [130.0, 100.0],
        hours=[15.0, np.nan],
    )
    ds = ep.driver_summary(laps)
    assert list(ds["Driver"]) == ["A"]

    dn = ep.day_night_pace(laps)
    assert list(zip(dn["CarNumber"], dn["Driver"], strict=True)) == [("7", "A")]
    row = dn.iloc[0]
    assert pd.isna(row["DayLaps"])
    assert pd.isna(row["DayMedianLap"])
    assert pd.isna(row["NightLaps"])
    assert pd.isna(row["NightMedianLap"])
    assert pd.isna(row["NightDelta"])


def test_day_night_pace_green_only_and_agreement_with_driver_summary() -> None:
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

        pd.testing.assert_frame_equal(
            dn[["CarNumber", "Driver", "Class"]],
            ds[["CarNumber", "Driver", "Class"]],
        )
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

    dn_green = ep.day_night_pace(laps, green_only=True)
    a_green = _row(dn_green, "7", "Driver A")
    assert a_green["DayLaps"] == 4
    assert a_green["DayMedianLap"] == pd.Timedelta(seconds=103.0)


def test_day_night_pace_full_race_agrees_with_driver_summary() -> None:
    race = reference.synthetic_race(1, cars=6, laps=40).copy()
    day_race = race.assign(
        Hour=(10.0 + race["Time"].dt.total_seconds() / 3600.0) % 24.0
    )
    night_race = race.assign(
        Hour=(21.0 + race["Time"].dt.total_seconds() / 3600.0) % 24.0
    )

    for green_only in (True, False):
        ds = ep.driver_summary(day_race, green_only=green_only)
        assert len(ds) == 13  # complete expected set of drivers in synthetic_race

        dn_day = ep.day_night_pace(day_race, green_only=green_only)
        pd.testing.assert_frame_equal(
            dn_day[["CarNumber", "Driver", "Class"]],
            ds[["CarNumber", "Driver", "Class"]],
        )
        pd.testing.assert_series_equal(
            dn_day["DayMedianLap"], ds["MedianLap"], check_names=False
        )
        assert dn_day["NightLaps"].isna().all()
        assert dn_day["NightMedianLap"].isna().all()
        assert dn_day["NightDelta"].isna().all()

        dn_night = ep.day_night_pace(night_race, green_only=green_only)
        pd.testing.assert_frame_equal(
            dn_night[["CarNumber", "Driver", "Class"]],
            ds[["CarNumber", "Driver", "Class"]],
        )
        pd.testing.assert_series_equal(
            dn_night["NightMedianLap"], ds["MedianLap"], check_names=False
        )
        assert dn_night["DayLaps"].isna().all()
        assert dn_night["DayMedianLap"].isna().all()
        assert dn_night["NightDelta"].isna().all()


def test_day_night_pace_only_neutralised_night_laps_stays_missing() -> None:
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


def test_day_night_pace_modulo_hours_matches_add_day_night() -> None:
    laps = _make_laps(
        "7",
        "Driver A",
        [130.0, 100.0, 102.0, 110.0, 112.0],
        hours=[14.0, 25.0, -1.0, 34.0, 38.0],
    )
    row = ep.day_night_pace(laps).iloc[0]
    assert row["NightLaps"] == 2
    assert row["NightMedianLap"] == pd.Timedelta(seconds=101.0)
    assert row["DayLaps"] == 2
    assert row["DayMedianLap"] == pd.Timedelta(seconds=111.0)
    assert row["NightDelta"] == pd.Timedelta(seconds=-10.0)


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
    bad_hours: list[Any] = [
        -0.1,
        -5,
        24.1,
        25,
        10**400,
        -(10**400),
        float("nan"),
        float("inf"),
        float("-inf"),
        True,
        False,
        np.timedelta64(5, "s"),
        pd.Timedelta(seconds=5),
        "20",
    ]
    for bad in bad_hours:
        with pytest.raises(ValueError, match="night_start"):
            ep.day_night_pace(empty, night_start=bad)
        with pytest.raises(ValueError, match="night_end"):
            ep.day_night_pace(empty, night_end=bad)

    for bad_flag in (1, 0, "true", None, np.timedelta64(1, "s")):
        with pytest.raises(ValueError, match="green_only"):
            ep.day_night_pace(empty, green_only=bad_flag)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# best_worst_stints: default min_laps=5, filtering, single stint, ties, shared
# ---------------------------------------------------------------------------


def test_best_worst_stints_default_min_laps_is_five() -> None:
    # Stint 1: 4 counted laps (median 90s) -> excluded by default min_laps=5.
    # Stint 2: 5 counted laps (median 102s) -> eligible (best).
    # Stint 3: 5 counted laps (median 108s) -> eligible (worst).
    laps = pd.concat(
        [
            _make_laps(
                "7",
                "Driver A",
                [130.0, 89.0, 90.0, 90.0, 91.0, 150.0],
                stint=1.0,
                start_lap=1,
                pit_in_laps={6},
            ),
            _make_laps(
                "7",
                "Driver A",
                [160.0, 100.0, 101.0, 102.0, 103.0, 104.0, 150.0],
                stint=2.0,
                start_lap=7,
                pit_out_laps={7},
                pit_in_laps={13},
            ),
            _make_laps(
                "7",
                "Driver A",
                [160.0, 106.0, 107.0, 108.0, 109.0, 110.0, 150.0],
                stint=3.0,
                start_lap=14,
                pit_out_laps={14},
                pit_in_laps={20},
            ),
        ],
        ignore_index=True,
    )

    default = ep.best_worst_stints(laps)
    assert list(default.columns) == [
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
    row = _row(default, "7", "Driver A")
    assert row["Class"] == "HYPERCAR"
    assert row["Stints"] == 2
    assert row["BestStint"] == 2
    assert (row["BestStartLap"], row["BestEndLap"], row["BestLaps"]) == (7, 13, 5)
    assert row["BestMedianLap"] == pd.Timedelta(seconds=102.0)
    assert row["WorstStint"] == 3
    assert (row["WorstStartLap"], row["WorstEndLap"], row["WorstLaps"]) == (14, 20, 5)
    assert row["WorstMedianLap"] == pd.Timedelta(seconds=108.0)

    # With min_laps=4, Stint 1 (median 90s) becomes eligible and is the new best.
    relaxed = ep.best_worst_stints(laps, min_laps=4).iloc[0]
    assert relaxed["Stints"] == 3
    assert relaxed["BestStint"] == 1
    assert relaxed["BestLaps"] == 4
    assert relaxed["BestMedianLap"] == pd.Timedelta(seconds=90.0)

    # Raising min_laps=6 leaves no eligible stints -> typed empty DataFrame.
    none_eligible = ep.best_worst_stints(laps, min_laps=6)
    assert none_eligible.empty
    pd.testing.assert_series_equal(none_eligible.dtypes, default.dtypes)


def test_best_worst_stints_single_eligible_stint_leaves_worst_missing() -> None:
    laps = pd.concat(
        [
            _make_laps(
                "7",
                "Driver A",
                [130.0, 100.0, 101.0, 102.0, 103.0, 104.0, 150.0],
                stint=1.0,
                start_lap=1,
                pit_in_laps={7},
            ),
            _make_laps(
                "7",
                "Driver A",
                [160.0, 99.0, 150.0],
                stint=2.0,
                start_lap=8,
                pit_out_laps={8},
                pit_in_laps={10},
            ),
        ],
        ignore_index=True,
    )
    table = ep.best_worst_stints(laps)
    assert len(table) == 1
    row = table.iloc[0]
    assert row["Stints"] == 1
    assert row["BestStint"] == 1
    assert (row["BestStartLap"], row["BestEndLap"], row["BestLaps"]) == (1, 7, 5)
    assert row["BestMedianLap"] == pd.Timedelta(seconds=102.0)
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
                "7",
                "Driver A",
                [130.0, 100.0, 101.0, 102.0],
                stint=1.0,
                start_lap=1,
            ),
            _make_laps(
                "7",
                "Driver A",
                [100.0, 101.0, 102.0],
                stint=2.0,
                start_lap=5,
            ),
        ],
        ignore_index=True,
    )
    row = ep.best_worst_stints(laps, min_laps=3).iloc[0]
    assert row["Stints"] == 2
    assert row["BestStint"] == 1
    assert row["WorstStint"] == 2
    assert row["BestMedianLap"] == row["WorstMedianLap"] == pd.Timedelta(seconds=101.0)


def test_best_worst_stints_shared_stint_fallback_decided_per_car_stint() -> None:
    # Stint 1 has clean laps by Driver A and a single pit-in lap tagged to Driver B.
    # With green_only=False and min_laps=1, fallback to pit laps is decided per
    # (CarNumber, Stint) — matching stint_summary — so Driver B must NOT get a
    # stint from the in-lap alone.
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

    ss = ep.stint_summary(laps, green_only=False)
    assert ss.loc[ss["Stint"] == 1, "MedianLap"].iloc[0] == pd.Timedelta(seconds=101.5)

    for green_only in (True, False):
        bw = ep.best_worst_stints(laps, min_laps=1, green_only=green_only)
        assert list(bw["Driver"]) == ["Driver A"]
        row = bw.iloc[0]
        assert row["BestStint"] == 1
        assert row["WorstStint"] == 2
        expected_stint1 = ss.loc[ss["Stint"] == 1, "MedianLap"].iloc[0]
        if not green_only:
            assert row["BestMedianLap"] == expected_stint1

    # Even when clean laps of the stint have missing Driver, the stint still has
    # clean laps so Driver B's pit-in lap must not fall back to pace.
    unnamed_clean = a_stint1.assign(Driver=pd.NA)
    laps_unnamed = pd.concat([unnamed_clean, b_inlap], ignore_index=True)
    assert ep.best_worst_stints(laps_unnamed, min_laps=1, green_only=False).empty


def test_best_worst_stints_fallback_is_scoped_per_car_and_stint() -> None:
    # Two-car case that distinguishes (CarNumber, Stint) fallback from:
    # - grouping by CarNumber alone (car 7 has clean stint 1)
    # - grouping by Stint alone (car 8 has clean stint 2)
    # - no fallback at all (car 7 stint 2 is pit-only)
    car7_stint1 = _make_laps(
        "7",
        "Driver A",
        [130.0, 100.0, 101.0, 150.0],
        stint=1.0,
        start_lap=1,
        pit_in_laps={4},
    )
    car7_stint2 = _make_laps(
        "7",
        "Driver A",
        [160.0],
        stint=2.0,
        start_lap=5,
        pit_out_laps={5},
        pit_in_laps={5},
    )
    car8_stint1 = _make_laps(
        "8",
        "Driver B",
        [132.0, 102.0, 103.0, 152.0],
        stint=1.0,
        start_lap=1,
        pit_in_laps={4},
    )
    car8_stint2 = _make_laps(
        "8",
        "Driver B",
        [155.0, 104.0, 105.0],
        stint=2.0,
        start_lap=5,
        pit_out_laps={5},
    )
    laps = pd.concat(
        [car7_stint1, car7_stint2, car8_stint1, car8_stint2], ignore_index=True
    )

    bw = ep.best_worst_stints(laps, min_laps=1, green_only=False)
    car7 = _row(bw, "7", "Driver A")
    assert car7["Stints"] == 2
    assert car7["BestStint"] == 1
    assert car7["WorstStint"] == 2
    assert car7["WorstLaps"] == 1
    assert car7["WorstMedianLap"] == pd.Timedelta(seconds=160.0)


def test_best_worst_stints_agrees_completely_with_stint_summary() -> None:
    race = reference.synthetic_race(1, cars=6, laps=40)
    # Add a single-driver all-SC stint so stints without green pace are also exercised.
    no_pace_stint = _make_laps(
        "99",
        "Driver Z",
        [210.0, 215.0, 220.0],
        stint=1.0,
        start_lap=1,
        track_status="SC",
    )
    race = pd.concat([race, no_pace_stint], ignore_index=True)

    for green_only in (True, False):
        ss = ep.stint_summary(race, green_only=green_only)

        # Independently compute counted pace laps per (CarNumber, Stint), matching
        # stint_summary, then group by (CarNumber, Driver, Stint).
        clean = (
            race["LapTime"].notna()
            & race["PitInTime"].isna()
            & race["PitOutTime"].isna()
        )
        if green_only:
            green = race["TrackStatus"].str.upper().eq("GF").fillna(False)
            green_keys = set(
                zip(
                    race.loc[green, "CarNumber"],
                    race.loc[green, "LapNumber"].astype(int),
                    strict=True,
                )
            )
            fully_green = pd.Series(
                [
                    int(ln) != 1
                    and (car, int(ln)) in green_keys
                    and (car, int(ln) - 1) in green_keys
                    for car, ln in zip(
                        race["CarNumber"], race["LapNumber"], strict=True
                    )
                ],
                index=race.index,
            )
            used = clean & fully_green
        else:
            has_clean = clean.groupby([race["CarNumber"], race["Stint"]]).transform(
                "any"
            )
            used = clean | (~has_clean & race["LapTime"].notna())

        spans = race.groupby(["CarNumber", "Driver", "Stint"]).agg(
            StartLap=("LapNumber", "min"),
            EndLap=("LapNumber", "max"),
        )
        klass = race.groupby(["CarNumber", "Driver"])["Class"].last()
        stint_stats = (
            race[used]
            .groupby(["CarNumber", "Driver", "Stint"])
            .agg(CountedLaps=("LapTime", "size"), MedianLap=("LapTime", "median"))
            .join(spans)
            .reset_index()
        )

        # Check complete key-set equality for single-driver stints with counted laps,
        # and verify stints without pace separately.
        single_driver_stints = ss[~ss["Driver"].str.contains(";")]
        ss_with_pace = single_driver_stints[single_driver_stints["MedianLap"].notna()]
        ss_without_pace = single_driver_stints[single_driver_stints["MedianLap"].isna()]
        if green_only:
            assert ("99", "Driver Z", 1) in set(
                zip(
                    ss_without_pace["CarNumber"],
                    ss_without_pace["Driver"],
                    ss_without_pace["Stint"],
                    strict=True,
                )
            )

        single_car_stints = set(
            zip(
                single_driver_stints["CarNumber"],
                single_driver_stints["Stint"],
                strict=True,
            )
        )
        stats_single = stint_stats[
            [
                (c, int(s)) in single_car_stints
                for c, s in zip(
                    stint_stats["CarNumber"], stint_stats["Stint"], strict=True
                )
            ]
        ]

        expected_pace_keys = set(
            zip(
                ss_with_pace["CarNumber"],
                ss_with_pace["Driver"],
                ss_with_pace["Stint"].astype(int),
                strict=True,
            )
        )
        actual_pace_keys = set(
            zip(
                stats_single["CarNumber"],
                stats_single["Driver"],
                stats_single["Stint"].astype(int),
                strict=True,
            )
        )
        assert actual_pace_keys == expected_pace_keys

        without_pace_keys = set(
            zip(
                ss_without_pace["CarNumber"],
                ss_without_pace["Driver"],
                ss_without_pace["Stint"].astype(int),
                strict=True,
            )
        )
        assert actual_pace_keys.isdisjoint(without_pace_keys)

        merged = ss_with_pace.merge(
            stats_single,
            on=["CarNumber", "Driver", "Stint"],
            how="outer",
            validate="one_to_one",
        )
        assert len(merged) == len(ss_with_pace)
        pd.testing.assert_series_equal(
            merged["MedianLap_x"], merged["MedianLap_y"], check_names=False
        )
        pd.testing.assert_series_equal(
            merged["StartLap_x"],
            merged["StartLap_y"].astype("Int64"),
            check_names=False,
        )
        pd.testing.assert_series_equal(
            merged["EndLap_x"],
            merged["EndLap_y"].astype("Int64"),
            check_names=False,
        )

        eligible = stint_stats[stint_stats["CountedLaps"] >= 5]
        expected_rows: list[dict[str, Any]] = []
        for (car, driver), grp in eligible.groupby(["CarNumber", "Driver"], sort=True):
            ordered = grp.sort_values(["MedianLap", "Stint"], kind="stable")
            best = ordered.iloc[0]
            worst = ordered.iloc[-1] if len(ordered) >= 2 else None
            expected_rows.append(
                {
                    "CarNumber": car,
                    "Driver": driver,
                    "Class": klass.loc[(car, driver)],
                    "Stints": len(ordered),
                    "BestStint": best["Stint"],
                    "BestStartLap": best["StartLap"],
                    "BestEndLap": best["EndLap"],
                    "BestLaps": best["CountedLaps"],
                    "BestMedianLap": best["MedianLap"],
                    "WorstStint": worst["Stint"] if worst is not None else pd.NA,
                    "WorstStartLap": worst["StartLap"] if worst is not None else pd.NA,
                    "WorstEndLap": worst["EndLap"] if worst is not None else pd.NA,
                    "WorstLaps": worst["CountedLaps"] if worst is not None else pd.NA,
                    "WorstMedianLap": (
                        worst["MedianLap"] if worst is not None else pd.NaT
                    ),
                }
            )

        bw = ep.best_worst_stints(race, green_only=green_only)
        expected = pd.DataFrame(expected_rows).astype(bw.dtypes.to_dict())
        assert not bw.empty
        assert len(bw) == len(expected)
        pd.testing.assert_frame_equal(bw, expected)
        if green_only:
            assert "99" not in set(bw["CarNumber"])


def test_best_worst_stints_green_only_false_includes_neutralised_laps() -> None:
    laps = pd.concat(
        [
            _make_laps(
                "7",
                "Driver A",
                [130.0, 100.0, 101.0, 102.0, 103.0, 104.0],
                stint=1.0,
                start_lap=1,
            ),
            _make_laps(
                "7",
                "Driver A",
                [200.0] * 5,
                stint=2.0,
                start_lap=7,
                track_status="FCY",
            ),
        ],
        ignore_index=True,
    )
    green = ep.best_worst_stints(laps, green_only=True).iloc[0]
    assert green["Stints"] == 1
    assert green["BestStint"] == 1
    assert pd.isna(green["WorstStint"])

    all_laps = ep.best_worst_stints(laps, green_only=False).iloc[0]
    assert all_laps["Stints"] == 2
    assert all_laps["BestStint"] == 1
    assert all_laps["WorstStint"] == 2
    assert all_laps["WorstMedianLap"] == pd.Timedelta(seconds=200.0)


def test_best_worst_stints_accepts_session_and_keeps_missing_lap_numbers_na() -> None:
    laps = pd.concat(
        [
            _make_laps(
                "7", "Driver A", [130.0, 100.0, 101.0, 102.0], stint=1.0, start_lap=1
            ),
            _make_laps("7", "Driver A", [105.0, 106.0, 107.0], stint=2.0, start_lap=5),
        ],
        ignore_index=True,
    )
    session = Session(2024, "WEC", "Le Mans", "Race")
    session._laps = Laps(laps)
    bw = ep.best_worst_stints(laps, min_laps=3)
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
    assert (bw_nan["WorstStartLap"], bw_nan["WorstEndLap"]) == (5, 7)


def test_best_worst_stints_validation() -> None:
    empty = pd.DataFrame()
    bad_min_laps: list[Any] = [
        0,
        -1,
        -10,
        1.5,
        float("nan"),
        True,
        False,
        np.timedelta64(5, "s"),
        pd.Timedelta(seconds=5),
        "5",
    ]
    for bad in bad_min_laps:
        with pytest.raises(ValueError, match="min_laps"):
            ep.best_worst_stints(empty, min_laps=bad)

    for bad_flag in (1, 0, "true", None, np.timedelta64(1, "s")):
        with pytest.raises(ValueError, match="green_only"):
            ep.best_worst_stints(empty, green_only=bad_flag)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Focused input robustness & invariance (checking actual values, not just dtypes)
# ---------------------------------------------------------------------------


BASE_RACE = reference.synthetic_race(1, cars=6, laps=40).copy()
BASE_RACE["Hour"] = (19.5 + BASE_RACE["Time"].dt.total_seconds() / 3600.0) % 24.0


@pytest.mark.parametrize(
    "transform",
    [
        pytest.param(
            lambda df: df.sample(frac=1.0, random_state=42).reset_index(drop=True),
            id="shuffled",
        ),
        pytest.param(
            lambda df: df.assign(CarNumber=df["CarNumber"].astype(int)),
            id="integer-cars",
        ),
        pytest.param(
            lambda df: df.astype({"LapNumber": "Int64", "Stint": "Int64"}),
            id="nullable-ints",
        ),
        pytest.param(
            lambda df: df.astype(
                dict.fromkeys(("LapTime", "PitInTime", "PitOutTime"), "timedelta64[us]")
            ),
            id="microseconds",
        ),
    ],
)
def test_format_and_order_variants_match_base_race_values(
    transform: Any,
) -> None:
    variant = transform(BASE_RACE)
    before = variant.copy(deep=True)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        pd.testing.assert_frame_equal(
            ep.day_night_pace(variant), ep.day_night_pace(BASE_RACE)
        )
        pd.testing.assert_frame_equal(
            ep.best_worst_stints(variant), ep.best_worst_stints(BASE_RACE)
        )
    pd.testing.assert_frame_equal(variant, before)


@pytest.mark.parametrize(
    ("fn", "empty_case"),
    [
        (ep.day_night_pace, pd.DataFrame()),
        (ep.day_night_pace, BASE_RACE.iloc[:0]),
        (ep.day_night_pace, BASE_RACE.drop(columns="Hour")),
        (ep.day_night_pace, BASE_RACE.assign(Hour=np.inf)),
        (ep.day_night_pace, BASE_RACE.drop(columns="Driver")),
        (ep.best_worst_stints, pd.DataFrame()),
        (ep.best_worst_stints, BASE_RACE.iloc[:0]),
        (ep.best_worst_stints, BASE_RACE[BASE_RACE["LapNumber"] == 1]),
        (ep.best_worst_stints, BASE_RACE.drop(columns="Stint")),
        (ep.best_worst_stints, BASE_RACE.drop(columns="Driver")),
        (ep.best_worst_stints, BASE_RACE.assign(LapTime=pd.NaT)),
    ],
)
def test_missing_required_inputs_return_typed_empty_table(
    fn: Any, empty_case: pd.DataFrame
) -> None:
    before = empty_case.copy(deep=True)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        result = fn(empty_case)
    assert result.empty
    pd.testing.assert_series_equal(result.dtypes, fn(BASE_RACE).dtypes)
    pd.testing.assert_frame_equal(empty_case, before)


def test_car_changing_class_takes_the_latest() -> None:
    laps = _make_laps(
        "7",
        "Driver A",
        [130.0, 100.0, 101.0, 102.0, 103.0, 104.0],
        hours=[14.0, 15.0, 16.0, 22.0, 23.0, 0.5],
        cls="LMP2",
    )
    laps["Class"] = ["LMP2", "LMP2", "LMP2", "LMP3", "LMP3", None]
    shuffled = laps.iloc[[4, 5, 0, 2, 1, 3]]
    assert ep.day_night_pace(shuffled)["Class"].tolist() == ["LMP3"]
    assert ep.best_worst_stints(shuffled)["Class"].tolist() == ["LMP3"]
