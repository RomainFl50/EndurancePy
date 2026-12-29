"""Who won, when the report can tell, and why it does not say otherwise.

An ordinary finished race always has its winners. When the data leaves a doubt, no
winner is named and the page gives the reason.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.core import Session
from invented_race import Files, load, small_race, without_column
from report_page import ALL, read

pytest.importorskip("plotly.graph_objects")

GF, FF, RF = "GF", "FF", "RF"
#: Car 1 leads after the first lap, car 2 at the flag.
PASSED = {"1": [(100, GF), (220, FF)], "2": [(105, GF), (205, FF)]}


@pytest.fixture
def write(tmp_path: Path) -> Any:
    return lambda session, **options: read(session, tmp_path, **options)


def _load(race: Files, **options: Any) -> Session:
    return load(race, weather_source=None, **options)


def _results(*order: str) -> Session:
    """A session that only has a classification."""
    return _load(small_race({}, order=list(order)), source=None)


# --- a classification that is not the last one ------------------------------
def test_an_ordinary_race_has_its_winner(write: Any) -> None:
    order = ["1;2;GT;Classified;2;205", "2;1;GT;Classified;2;220"]
    page = write(_load(small_race(PASSED, order=order)))
    assert "Winner, GT 2" in page.header and "No winner" not in page.header
    assert page.notes == ["Left out for lack of data: Pit stops."]


def test_an_earlier_snapshot_is_not_the_result(write: Any) -> None:
    order = ["1;1;GT;Classified;1;100", "2;2;GT;Classified;1;105"]
    page = write(_load(small_race(PASSED, order=order)))
    assert "Winner" not in page.header
    assert "raced on after the lap and time" in page.header
    assert page.table("Estimated order, GT")[1][1] == "2"


def test_a_snapshot_of_one_class_only_doubts_that_class(write: Any) -> None:
    cars = {
        **{str(n): [(90 + n, GF), (190 + n, FF)] for n in range(10, 15)},
        **PASSED,
    }
    order = [f"{n - 9};{n};LMP;Classified;2;{190 + n}" for n in range(10, 15)]
    order += ["6;1;GT;Classified;1;100", "7;2;GT;Classified;1;105"]
    classes = {str(n): "LMP" for n in range(10, 15)}
    page = write(_load(small_race(cars, classes=classes, order=order)))
    assert "Winner, LMP 10" in page.header and "Winner, GT" not in page.header
    assert "raced on after the lap and time" in page.header


@pytest.mark.parametrize(
    "order",
    [
        ["1;1;GT;Classified;2;220", "2;2;GT;Classified;2;235"],  # 30 s for car 2
        ["1;1;GT;Classified;2;220", "2;2;GT;Classified;1;205"],  # a lap for car 2
    ],
)
def test_a_penalty_is_not_a_snapshot(write: Any, order: list[str]) -> None:
    page = write(_load(small_race(PASSED, order=order)))
    assert "Winner, GT 1" in page.header


def test_a_result_counted_back_is_not_a_snapshot(write: Any) -> None:
    cars = {
        "1": [(100, GF), (200, GF), (420, RF)],
        "2": [(105, GF), (207, GF), (410, RF)],
    }
    order = ["1;1;GT;Classified;2;200", "2;2;GT;Classified;2;207"]
    page = write(_load(small_race(cars, order=order)))
    assert "Winner, GT 1" in page.header


def test_a_lap_after_the_flag_does_not_count(write: Any) -> None:
    cars = {car: [*laps, (400, FF)] for car, laps in PASSED.items()}
    order = ["1;2;GT;Classified;2;205", "2;1;GT;Classified;2;220"]
    assert "Winner, GT 2" in write(_load(small_race(cars, order=order))).header


# --- the first place itself -------------------------------------------------
@pytest.mark.parametrize(
    ("order", "reason", "places"),
    [
        (
            ["1;;;Classified;11;600", "2;4;;Classified;10;615"],
            "the car in first place has no number",
            [["1", "–"], ["2", "4"]],
        ),
        (
            ["2;4;;Classified;10;615", "3;5;;Classified;10;616"],
            "a place ahead is missing from the classification",
            [["2", "4"], ["3", "5"]],
        ),
        (
            ["1;4;;Classified;10;615", "1;5;;Classified;10;615"],
            "several cars share the first place",
            [["1", "4"], ["1", "5"]],
        ),
        (
            ["1;4;;Retired;10;615"],
            "no car is classified",
            [["–", "4"]],
        ),
    ],
)
def test_second_place_is_not_promoted(
    write: Any, order: list[str], reason: str, places: list[list[str]]
) -> None:
    page = write(_results(*order))
    assert "Winner" not in page.header and reason in page.header
    header, *rows = page.table("Results, overall")
    assert header[0] == "Overall"
    assert [row[:2] for row in rows] == places
    assert {row[4] for row in rows} == {"–"}  # no gap to an unknown leader
    assert f"Cars {len(places)} car" in page.header  # one without a number is a car


def test_a_place_missing_ahead_of_a_class_leaves_a_doubt(write: Any) -> None:
    page = write(
        _results(
            "1;7;LMP;Classified;12;600",
            "3;20;GT;Classified;10;615",
            "4;21;GT;Classified;10;616",
        )
    )
    assert "Winner, LMP 7" in page.header and "Winner, GT" not in page.header
    assert "a place ahead is missing" in page.header
    header, first, _ = page.table("Results, GT")
    assert header[0] == "Overall" and first[:2] == ["3", "20"]


def test_a_tie_with_a_car_of_unknown_class_has_no_winner(write: Any) -> None:
    page = write(_results("1;1;GT;Classified;9;600", "1;2;;Classified;9;600"))
    assert "Winner" not in page.header
    assert "a car ahead or level has no known class" in page.header


def test_a_class_written_in_two_ways_is_one_class(write: Any) -> None:
    page = write(_results("1;1;GT;Classified;9;600", "2;2;gt;Classified;9;605"))
    assert page.header.count("Winner") == 1 and "Winner, GT 1" in page.header
    assert page.table("Results, GT")[2][:2] == ["2", "2"]


@pytest.mark.parametrize("status", ["DQ", "EXC", "exc", "DSQ", "Disqualified"])
def test_a_disqualified_car_does_not_win(write: Any, status: str) -> None:
    page = write(_results(f"1;1;GT;{status};9;600", "2;2;GT;Classified;9;605"))
    assert "Winner, GT 2" in page.header
    assert page.table("Results, GT")[-1][:2] == ["–", "1"]


def test_a_doubt_does_not_need_a_name(write: Any) -> None:
    page = write(_results("1;1;GT;Classified;0;600", "2;2;GT;Classified;9;605"))
    assert "the car in first place has no laps" in page.header


# --- a race that may not be over --------------------------------------------
@pytest.mark.parametrize("blank", [(), ("HOUR",)])
def test_a_recent_race_without_a_flag_has_no_winner(
    write: Any, blank: tuple[str, ...]
) -> None:
    order = ["1;2;GT;Classified;2;205", "2;1;GT;Classified;2;220"]
    race = small_race(PASSED, order=order)
    today = f"{dt.date.today():%Y-%m-%d}"
    source = without_column(race.analysis, *blank)
    running = source.replace(b";FF;", b";GF;")
    page = write(_load(race, source=running, date=today))
    assert "may not be over" in page.header and "Winner" not in page.header
    if blank:
        assert "start time unknown" in page.header

    page = write(_load(race, source=source, date=today))
    assert "can still be corrected" in page.header and "Winner, GT 2" in page.header
    page = write(_load(race, source=running, date="2021-06-12"))
    assert "Winner, GT 2" in page.header


def test_recent_results_without_laps_have_no_winner(write: Any) -> None:
    session = _results("1;1;GT;Classified;9;600")
    assert "Winner, GT 1" in write(session).header
    session._start_hint = pd.Timestamp.now().normalize()  # as given by the archive
    page = write(session)
    assert "may not be over" in page.header and "Winner" not in page.header


# --- names of the session ---------------------------------------------------
@pytest.mark.parametrize(
    "name",
    ["Race", "Race 2", "R", "Race2", "Road to Le Mans Race 1", "Race (Final)"],
)
def test_the_names_of_a_race(write: Any, name: str) -> None:
    order = ["1;1;GT;Classified;9;600"]
    session = _load(small_race({}, order=order), source=None, name=name)
    assert "Winner, GT 1" in write(session).header


@pytest.mark.parametrize(
    "name",
    [
        *("Race 1 Hour 1", "Race (Provisional)", "Race 1 Unofficial"),
        *("Race after 3 hours", "Race Hour 5"),
    ],
)
def test_an_early_name_has_no_winner(write: Any, name: str) -> None:
    order = ["1;1;GT;Classified;9;600"]
    page = write(_load(small_race({}, order=order), source=None, name=name))
    assert "Winner" not in page.header
    assert "The name of the session says that it is not the final result" in page.header


@pytest.mark.parametrize(
    "name",
    [
        *(
            "Pre-Race",
            "Race 1 & Race 2",
            "Race 1 & 2",
            "Races",
            "Race Day",
            "Race Grid",
        ),
        *("Race 1 Qualifying", "Pre-Race Warm Up", "FP1", "Hyperpole LMGT3", ""),
    ],
)
def test_other_names_are_refused(tmp_path: Path, name: str) -> None:
    session = _load(small_race({}, order=["1;1;GT;Classified;9;600"]), source=None)
    session.name = name
    with pytest.raises(ValueError, match="only covers races.*'Race 1'"):
        ep.report(session, tmp_path / "race.html")


# --- a class known to one file only -----------------------------------------
@pytest.fixture
def two_classes() -> Files:
    laps = {
        "7": [(90, GF), (180, GF), (270, FF)],
        "8": [(91, GF), (182, GF), (273, FF)],
        "20": [(110, GF), (221, GF), (330, FF)],
        "21": [(111, GF), (220, GF), (331, FF)],
    }
    order = [
        *("1;7;LMP;Classified;3;270", "2;8;LMP;Classified;3;273"),
        *("3;20;GT;Classified;3;330", "4;21;GT;Classified;3;331"),
    ]
    return small_race(laps, classes={"7": "LMP", "8": "LMP"}, order=order)


@pytest.mark.parametrize("blank", ["analysis", "classification"])
def test_a_class_is_taken_from_the_file_that_has_it(
    write: Any, two_classes: Files, blank: str
) -> None:
    whole = write(_load(two_classes))
    race = two_classes._replace(
        **{blank: without_column(getattr(two_classes, blank), "CLASS")}
    )
    page = write(_load(race))
    assert page.sections == whole.sections and "stops" not in page.sections
    assert page.header == whole.header and "Winner, GT 20" in page.header
    assert page.tables == whole.tables
    assert page.charts == whole.charts
    assert [row[0] for row in page.table("Laps led, GT")[1:]] == ["20", "21"]


def test_a_car_in_two_classes_is_kept_apart(write: Any, two_classes: Files) -> None:
    source = two_classes.analysis.replace(b";GT;Driver 21;", b";LMP;Driver 21;")
    page = write(_load(two_classes, source=source))
    assert "Winner, LMP 7" in page.header and "Winner, GT 20" in page.header
    assert "several classes for car 21" in page.header
    assert [row[1] for row in page.table("Results, GT")[1:]] == ["20", "21"]


def test_the_session_keeps_its_own_classes(write: Any, two_classes: Files) -> None:
    header, first, *rest = two_classes.analysis.decode().split("\n")
    cells = first.split(";")
    cells[header.split(";").index("CLASS")] = ""
    source = "\n".join([header, ";".join(cells), *rest]).encode()
    session = _load(two_classes, source=source)
    before = session.laps.copy()
    write(session)
    assert before["Class"].isna().sum() == 1
    pd.testing.assert_frame_equal(session.laps, before)


def test_no_class_anywhere_is_still_one_field(write: Any, two_classes: Files) -> None:
    race = two_classes._replace(
        analysis=without_column(two_classes.analysis, "CLASS"),
        classification=without_column(two_classes.classification, "CLASS"),
    )
    page = write(_load(race))
    assert "Winner, overall 7" in page.header and page.sections == [
        name for name in ALL if name != "stops"
    ]
