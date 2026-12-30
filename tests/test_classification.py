"""Tests for the Al Kamel race Classification CSV parser (verified format)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy._types import RESULTS_COLUMNS
from endurancepy.alkamel.classification import read_classification
from endurancepy.cache import Cache
from endurancepy.core import SessionResults

FIXTURE = Path(__file__).parent / "fixtures" / "classification_race_sample.csv"
LAPS_FIXTURE = Path(__file__).parent / "fixtures" / "analysis_sample.csv"


@pytest.fixture
def results() -> SessionResults:
    return read_classification(FIXTURE)


def _car(results: SessionResults, number: str) -> pd.Series:
    row = results[results["CarNumber"] == number]
    assert len(row) == 1
    return row.iloc[0]


def test_is_session_results(results: SessionResults) -> None:
    assert isinstance(results, SessionResults)
    assert len(results) == 4
    assert list(results.columns) == list(RESULTS_COLUMNS)


def test_positions_and_status(results: SessionResults) -> None:
    assert _car(results, "8")["Position"] == 1
    assert _car(results, "8")["Status"] == "Classified"
    assert _car(results, "8")["Laps"] == 140


def test_total_time_apostrophe_format(results: SessionResults) -> None:
    assert _car(results, "8")["Time"] == pd.Timedelta(
        hours=5, minutes=58, seconds=12.345
    )


def test_best_lap_time(results: SessionResults) -> None:
    assert _car(results, "8")["BestLapTime"] == pd.Timedelta(minutes=1, seconds=52.345)


def test_crew_and_manufacturer(results: SessionResults) -> None:
    assert _car(results, "8")["Crew"] == "Ada ALDERSEY; Bruno BRANDVIK; Clara CASTELLAN"
    assert _car(results, "8")["Manufacturer"] == "Toyota"
    assert _car(results, "8")["TeamName"] == "Halcyon Racing"


def test_in_class_positions(results: SessionResults) -> None:
    assert _car(results, "8")["PositionInClass"] == 1
    assert _car(results, "7")["PositionInClass"] == 2
    assert _car(results, "17")["PositionInClass"] == 3
    assert _car(results, "91")["PositionInClass"] == 1  # only LMGTE Pro car


@pytest.mark.parametrize("storage", ["python", "pyarrow"])
def test_missing_class_has_no_rank(storage: str) -> None:
    with pd.option_context("mode.string_storage", storage):
        unknown = read_classification(b"POS;NUMBER;TEAM\n1;7;A\n2;8;B\n")
        mixed = read_classification(
            b"POS;NUMBER;CLASS;STATUS\n"
            b"1;7;GT;Classified\n2;8;;Classified\n"
            b"3;9;GT;Classified\n3;10;GT;Classified\n"
            b"5;11;GT;Retired\n6;12;GT;Classified\n"
        )
    assert unknown["Position"].tolist() == [1, 2]
    assert unknown[["PositionInClass", "ClassifiedPositionInClass"]].isna().all().all()
    assert mixed["Position"].tolist() == [1, 2, 3, 3, 5, 6]
    assert mixed["PositionInClass"].tolist() == [1, pd.NA, 2, 2, pd.NA, 4]
    assert mixed["ClassifiedPositionInClass"].tolist() == [
        "1",
        pd.NA,
        "2",
        "2",
        pd.NA,
        "4",
    ]


def test_session_load_results_source(tmp_path: Path) -> None:
    Cache.enable_cache(tmp_path)
    session = ep.get_session(2019, "WEC", "Spa", "Race")
    session.load(source=LAPS_FIXTURE, results_source=FIXTURE)
    # results come from the classification file (car 8 leads), not the laps
    assert session.results.iloc[0]["CarNumber"] == "8"
    assert len(session.laps) == 11  # laps still loaded


@pytest.mark.parametrize("status", ["DQ", "EXC", "dsq"])
def test_a_disqualified_car_has_no_place_in_its_class(status: str) -> None:
    csv = f"POSITION;NUMBER;CLASS;STATUS;\n1;1;GT;{status};\n2;2;GT;Classified;\n"
    results = read_classification(csv.encode())
    assert results["Position"].tolist() == [1, 2]
    assert pd.isna(_car(results, "1")["PositionInClass"])
    assert _car(results, "2")["PositionInClass"] == 1
