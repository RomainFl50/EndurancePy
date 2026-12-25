"""The analysis tables against an independent naive recomputation."""

from __future__ import annotations

import itertools
import math

import pandas as pd
import pytest

import endurancepy as ep
import reference

SEEDS = range(8)


@pytest.fixture(params=SEEDS, ids=lambda seed: f"race{seed}")
def race(request: pytest.FixtureRequest) -> pd.DataFrame:
    return reference.synthetic_race(request.param)


@pytest.mark.parametrize("settle", [1, 2, 5])
def test_pit_stops(race: pd.DataFrame, settle: int) -> None:
    table = ep.pit_stops(race, settle=settle)
    assert reference.mismatches(table, reference.pit_stops(race, settle)) == []


def test_stint_summary(race: pd.DataFrame) -> None:
    expected = reference.stint_summary(race)
    assert reference.mismatches(ep.stint_summary(race), expected) == []


def test_stint_summary_with_neutralised_laps(race: pd.DataFrame) -> None:
    table = ep.stint_summary(race, green_only=False)
    expected = reference.stint_summary(race, green_only=False)
    assert reference.mismatches(table, expected) == []


def test_driver_summary(race: pd.DataFrame) -> None:
    expected = reference.driver_summary(race)
    assert reference.mismatches(ep.driver_summary(race), expected) == []


def test_driver_summary_with_neutralised_laps(race: pd.DataFrame) -> None:
    table = ep.driver_summary(race, green_only=False)
    expected = reference.driver_summary(race, green_only=False)
    assert reference.mismatches(table, expected) == []


@pytest.mark.parametrize("in_class", [False, True])
def test_lead_changes(race: pd.DataFrame, in_class: bool) -> None:
    table = ep.lead_changes(race, in_class=in_class)
    assert reference.mismatches(table, reference.lead_changes(race, in_class)) == []


@pytest.mark.parametrize(
    ("within", "min_laps", "in_class"),
    list(itertools.product([0.3, 1.0, 5.0], [1, 3], [False, True])),
)
def test_battles(
    race: pd.DataFrame, within: float, min_laps: int, in_class: bool
) -> None:
    table = ep.battles(race, within=f"{within}s", min_laps=min_laps, in_class=in_class)
    expected = reference.battles(race, within, min_laps, in_class)
    assert reference.mismatches(table, expected) == []


@pytest.mark.parametrize("threshold", [0.0, 0.15, 30.0])
def test_time_lost(race: pd.DataFrame, threshold: float) -> None:
    table = ep.time_lost(race, threshold=f"{threshold}s")
    assert reference.mismatches(table, reference.time_lost(race, threshold)) == []


def test_fuel_corrected(race: pd.DataFrame) -> None:
    corrected = ep.fuel_corrected(race, rate=0.05)
    assert corrected.index.equals(race.index)
    for got, want in zip(corrected, reference.fuel_corrected(race, 0.05), strict=True):
        assert (
            pd.isna(got)
            if want is None
            else math.isclose(got.total_seconds(), want, abs_tol=1e-6)
        )


@pytest.mark.parametrize("min_laps", [3, 10])
def test_driver_pace_over_a_season(min_laps: int) -> None:
    races = [reference.synthetic_race(seed) for seed in SEEDS]
    table = ep.driver_pace(races, min_laps=min_laps)
    expected = reference.driver_pace(races, min_laps=min_laps)
    assert len(table) == len(expected) > 0
    for row in table.itertuples():
        gap, count, laps = expected[(row.Class, row.Driver)]
        assert row.MeanGapPercent == pytest.approx(gap, abs=1e-6)
        assert (row.Races, row.Laps) == (count, laps)
