"""Qualifying order from synthetic results, by class, stage and race."""

from __future__ import annotations

import logging
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.alkamel.qualifying import mark_published, names_class, parse_label
from endurancepy.exceptions import SessionNotAvailableError

#: Car, class, best lap in seconds (None without a time).
Car = tuple[str, str, float | None]


def table(*cars: Car, **columns: Any) -> pd.DataFrame:
    """Results in the given order, positions included."""
    frame = pd.DataFrame(cars, columns=["CarNumber", "Class", "BestLapTime"])
    frame["BestLapTime"] = pd.to_timedelta(frame["BestLapTime"], unit="s")
    return frame.assign(
        Position=pd.array(range(1, len(frame) + 1), dtype="Int64"), **columns
    )


def without_position(frame: pd.DataFrame, car: str) -> pd.DataFrame:
    """The source leaves the position of an excluded car empty."""
    return frame.assign(Position=frame["Position"].mask(frame["CarNumber"].eq(car)))


def places(order: pd.DataFrame, name: str | None = None) -> dict[str, int | None]:
    rows = order if name is None else order[order["Class"] == name]
    column = rows["QualifyingPositionInClass"]
    return {
        car: None if pd.isna(place) else int(place)
        for car, place in zip(rows["CarNumber"], column, strict=True)
    }


QUALIFYING = table(("1", "HC", 90), ("2", "HC", 91), ("3", "HC", 92), ("4", "HC", 93))
HYPERPOLE = table(("2", "HC", 89), ("1", "HC", 89.5))


# --- Session names, all seen in the archives ---------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Qualifying", (0, None, None, False, "")),
        ("Qualifying Practice", (0, None, None, False, "")),
        ("Qualifying LMGT3", (0, None, None, False, "lmgt3")),
        ("Qualifying Practice - LMP2 Pro-Am", (0, None, None, False, "lmp2 pro am")),
        ("Qualifying Session - GT3", (0, None, None, False, "gt3")),
        ("Qualifying LMP2-LMGT3", (0, None, None, False, "lmp2 lmgt3")),
        ("Qualifying Practice Session 3", (0, 3, None, False, "")),
        ("Qualifying Session 2", (0, 2, None, False, "")),
        ("Hyperpole", (1, None, None, False, "")),
        ("Hyperpole HYPERCAR", (1, None, None, False, "hypercar")),
        ("Hyperpole 2 LMP2-LMGT3", (2, None, None, False, "lmp2 lmgt3")),
        ("Qualifying GT3 - Race 2", (0, None, 2, False, "gt3")),
        ("Qualifying - after Hyperpole", (0, None, None, True, "")),
        ("Qualifying Results", (0, None, None, True, "")),
        ("Qualifying 2nd Best Lap", (0, None, None, True, "")),
    ],
)
def test_session_names(name: str, expected: tuple[Any, ...]) -> None:
    label = parse_label(name)
    assert label is not None
    assert (
        label.stage,
        label.number,
        label.race,
        label.published,
        label.classes,
    ) == expected


@pytest.mark.parametrize("name", ["Race", "Free Practice 3 - HYPERCAR", "Warm Up"])
def test_other_sessions_are_not_qualifying(name: str) -> None:
    assert parse_label(name) is None


def published(*names: str) -> list[bool]:
    labels = [label for label in map(parse_label, names) if label is not None]
    assert len(labels) == len(names)
    return [label.published for label in mark_published(labels)]


def test_a_bare_qualifying_is_published_only_next_to_its_parts() -> None:
    assert published("Qualifying LMGT3", "Qualifying") == [False, True]
    assert published("Qualifying 1", "Qualifying") == [False, True]
    assert published("Qualifying", "Hyperpole") == [False, False]


def test_a_session_name_covers_whole_classes_only() -> None:
    label = parse_label("Qualifying Practice - LMP2 Pro-Am")
    assert label is not None
    known = ["LMP2", "LMP2 Pro/Am"]
    assert names_class(label, "LMP2 Pro/Am", known)
    assert not names_class(label, "LMP2", known)


# --- Stages ------------------------------------------------------------------


def test_single_session_gives_class_and_overall_positions() -> None:
    result = table(("1", "HC", 90), ("5", "GT", 100), ("2", "HC", 101))
    order = ep.qualifying_order(result.assign(TeamName="Team", Crew="A; B"))
    assert isinstance(order, ep.QualifyingOrder)
    assert places(order) == {"1": 1, "2": 2, "5": 1}
    overall = dict(zip(order.CarNumber, order.QualifyingPosition, strict=True))
    assert overall == {"1": 1, "5": 2, "2": 3}
    assert order.TeamName.eq("Team").all() and order.Crew.eq("A; B").all()
    assert order.Manufacturer.isna().all()
    assert order.issues == ()
    assert str(order.QualifyingPositionInClass.dtype) == "Int64"
    assert str(order.BestLapTime.dtype) == "timedelta64[ns]"


def test_hyperpole_first_then_the_eliminated_cars() -> None:
    order = ep.qualifying_order({"Hyperpole": HYPERPOLE, "Qualifying": QUALIFYING})
    assert places(order) == {"2": 1, "1": 2, "3": 3, "4": 4}
    assert order.Session.tolist() == ["Hyperpole"] * 2 + ["Qualifying"] * 2
    assert order.BestLapTime.dt.total_seconds().tolist() == [89, 89.5, 92, 93]
    assert order.QualifyingPosition.tolist() == [1, 2, 3, 4]
    assert not order.issues


def test_class_split_sessions_do_not_invent_an_overall_order() -> None:
    order = ep.qualifying_order(
        {
            "Qualifying GT": table(("8", "GT", 101), ("9", "GT", 102)),
            "Hyperpole GT": table(("9", "GT", 100)),
            "Qualifying HC": QUALIFYING,
            "Hyperpole HC": HYPERPOLE,
        }
    )
    assert places(order, "HC") == {"2": 1, "1": 2, "3": 3, "4": 4}
    assert places(order, "GT") == {"9": 1, "8": 2}
    assert order.Class.tolist() == ["HC"] * 4 + ["GT"] * 2
    assert order.QualifyingPosition.isna().all()
    assert not order.issues


def test_two_hyperpole_stages() -> None:
    order = ep.qualifying_order(
        {
            "Qualifying HYPERCAR": QUALIFYING,
            "Hyperpole 1 HYPERCAR": table(
                ("3", "HC", 88), ("1", "HC", 88.5), ("2", "HC", 89)
            ),
            # Slower than in the first stage: the later stage still counts.
            "Hyperpole 2 HYPERCAR": table(("1", "HC", 95), ("3", "HC", 96)),
        }
    )
    assert places(order) == {"1": 1, "3": 2, "2": 3, "4": 4}
    assert order.Session.tolist() == [
        "Hyperpole 2 HYPERCAR",
        "Hyperpole 2 HYPERCAR",
        "Hyperpole 1 HYPERCAR",
        "Qualifying HYPERCAR",
    ]
    assert [s.stage for s in order.sessions] == [0, 1, 2]


def test_car_without_a_time_in_hyperpole_stays_ahead_of_the_eliminated() -> None:
    hyperpole = table(("2", "HC", 89), ("1", "HC", None))
    order = ep.qualifying_order({"Qualifying": QUALIFYING, "Hyperpole": hyperpole})
    assert places(order) == {"2": 1, "1": 2, "3": 3, "4": 4}
    assert pd.isna(order.BestLapTime[1])
    # The source can also leave its position empty.
    again = ep.qualifying_order(
        {"Qualifying": QUALIFYING, "Hyperpole": without_position(hyperpole, "1")}
    )
    assert places(again) == places(order)


@pytest.mark.parametrize("status", [None, "Disqualified"])
def test_excluded_car_is_last_without_a_position(status: str | None) -> None:
    hyperpole = table(("2", "HC", 89), ("1", "HC", 89.5), ("3", "HC", 90))
    if status is None:  # a time but no position
        hyperpole = without_position(hyperpole, "2")
    else:
        hyperpole["Status"] = [status, None, None]
    order = ep.qualifying_order({"Qualifying": QUALIFYING, "Hyperpole": hyperpole})
    assert places(order) == {"1": 1, "3": 2, "4": 3, "2": None}
    assert order.Status.tolist()[-1] == (status or "Not classified")
    assert order.Status[:3].isna().all()
    assert pd.isna(order.QualifyingPosition.iloc[-1])


def test_numbered_sessions_of_one_race_keep_the_best_time() -> None:
    order = ep.qualifying_order(
        {
            "Qualifying Practice 1": table(("1", "P1", 100), ("2", "P1", 101)),
            "Qualifying Practice 2": table(("2", "P1", 99), ("1", "P1", None)),
            "Qualifying Practice 3": table(("3", "P1", 105), ("2", "P1", 106)),
        }
    )
    assert places(order) == {"2": 1, "1": 2, "3": 3}
    assert order.Session.tolist() == [
        "Qualifying Practice 2",
        "Qualifying Practice 1",
        "Qualifying Practice 3",
    ]
    assert "best time of" in order.sessions[0].note
    assert not order.issues


# --- Missing and ambiguous results -------------------------------------------


def test_class_without_hyperpole_is_reported(caplog: Any) -> None:
    with caplog.at_level(logging.WARNING, logger="endurancepy"):
        order = ep.qualifying_order(
            {
                "Qualifying GT": table(("8", "GT", 101)),
                "Qualifying HC": QUALIFYING,
                "Hyperpole HC": HYPERPOLE,
            }
        )
    assert order.issues == ("GT: no results for Hyperpole 1.",)
    assert "GT: no results for Hyperpole 1." in caplog.text
    assert places(order, "GT") == {"8": 1}


def test_hyperpole_without_qualifying_is_reported() -> None:
    order = ep.qualifying_order({"Hyperpole 2": HYPERPOLE})
    assert places(order) == {"2": 1, "1": 2}
    assert len(order.issues) == 2
    assert "no qualifying session" in order.issues[0]
    assert "no results for Hyperpole 1" in order.issues[1]


@pytest.mark.parametrize("named", [True, False])
def test_empty_hyperpole_does_not_give_the_pole_to_qualifying(named: bool) -> None:
    empty = HYPERPOLE.iloc[:0]
    order = ep.qualifying_order(
        {"Qualifying": QUALIFYING, "Hyperpole": empty} if named else [QUALIFYING, empty]
    )
    assert places(order) == {"1": None, "2": None, "3": None, "4": None}
    assert order.QualifyingPosition.isna().all()
    name = "Hyperpole" if named else "Result 2"
    assert order.issues == (
        f"{name}: the session is empty.",
        f"HC: positions unknown without the results of {name!r}.",
    )
    standings = ep.compute_standings([order], points="wec_2024", per_class=True)
    assert standings.Points.eq(0).all()
    if not named:
        return
    skipped = order.sessions[1]
    assert (skipped.name, skipped.used, skipped.cars) == ("Hyperpole", False, 0)


def test_empty_first_hyperpole_keeps_the_places_of_the_second() -> None:
    sessions = {
        "Qualifying": QUALIFYING,
        "Hyperpole 1": HYPERPOLE.iloc[:0],
        "Hyperpole 2": HYPERPOLE,
    }
    order = ep.qualifying_order(sessions)
    assert places(order) == {"2": 1, "1": 2, "3": None, "4": None}
    assert "HC: positions unknown without the results of 'Hyperpole 1'." in (
        order.issues
    )


def test_empty_hyperpole_concerns_only_its_class() -> None:
    order = ep.qualifying_order(
        {
            "Qualifying": pd.concat([QUALIFYING, table(("8", "GT", 101))]),
            "Hyperpole HC": HYPERPOLE.iloc[:0],
            "Hyperpole GT": table(("8", "GT", 100)),
        }
    )
    assert places(order, "GT") == {"8": 1}
    assert set(places(order, "HC").values()) == {None}


def test_session_without_any_time_does_not_decide() -> None:
    idle = table(("4", "HC", None), ("3", "HC", None))
    order = ep.qualifying_order({"Qualifying": QUALIFYING, "Hyperpole": idle})
    assert set(places(order).values()) == {None}
    assert order.issues == (
        "HC: no car set a time in 'Hyperpole'.",
        "HC: positions unknown without the results of 'Hyperpole'.",
    )
    alone = ep.qualifying_order(idle)
    assert places(alone) == {"4": None, "3": None}
    assert alone.QualifyingPosition.isna().all()


@pytest.mark.parametrize("source", [[], {}, QUALIFYING.iloc[:0]])
def test_nothing_gives_a_typed_empty_table(source: Any) -> None:
    order = ep.qualifying_order(source)
    assert order.empty
    assert "No qualifying results." in order.issues
    assert str(order.QualifyingPosition.dtype) == "Int64"
    assert str(order.CarNumber.dtype) == "string"


def test_missing_classes_are_reported() -> None:
    order = ep.qualifying_order(QUALIFYING.assign(Class=pd.NA))
    assert order.empty and "does not give the classes" in order.issues[0]
    partial = QUALIFYING.assign(Class=["HC", pd.NA, "HC", "HC"])
    order = ep.qualifying_order(partial)
    assert places(order) == {"1": 1, "3": 2, "4": 3}
    assert "cars without a class: 2" in order.issues[0]


def test_ambiguous_or_foreign_results_are_refused() -> None:
    with pytest.raises(ValueError, match="same stage") as error:
        ep.qualifying_order({"Hyperpole": HYPERPOLE, "Hyperpole HC": HYPERPOLE})
    assert "'Hyperpole', 'Hyperpole HC'" in str(error.value)
    with pytest.raises(ValueError, match="'Race' is not a qualifying"):
        ep.qualifying_order({"Race": QUALIFYING})
    with pytest.raises(ValueError, match="missing the columns"):
        ep.qualifying_order(QUALIFYING.drop(columns="Class"))
    with pytest.raises(ValueError, match=r"several times the cars \['1'\]"):
        ep.qualifying_order(pd.concat([QUALIFYING, QUALIFYING.iloc[:1]]))
    with pytest.raises(TypeError, match="got int"):
        ep.qualifying_order([3])  # type: ignore[list-item]
    with pytest.raises(ValueError, match="race= needs"):
        ep.qualifying_order(QUALIFYING, race=1)


# --- Loaded inputs -----------------------------------------------------------


def session(name: str, result: pd.DataFrame) -> ep.core.Session:
    loaded = ep.get_session(2024, "WEC", "Imola", name)
    loaded._results = ep.core.SessionResults(result, session=loaded)
    return loaded


def test_loaded_sessions_and_their_results_are_sorted_by_name() -> None:
    sessions = [session("HP", HYPERPOLE), session("Q", QUALIFYING)]
    for source in (sessions, [loaded.results for loaded in sessions]):
        order = ep.qualifying_order(source)
        assert places(order) == {"2": 1, "1": 2, "3": 3, "4": 4}
    assert places(ep.qualifying_order(sessions[1])) == places(QUALIFYING_ORDER)
    with pytest.raises(ValueError, match="Some results have a session name"):
        ep.qualifying_order([sessions[0], QUALIFYING])


QUALIFYING_ORDER = ep.qualifying_order(QUALIFYING)


def test_unnamed_results_are_stages_in_the_given_order() -> None:
    gt = table(("8", "GT", 101), ("9", "GT", 102))
    order = ep.qualifying_order([gt, QUALIFYING, HYPERPOLE, gt.iloc[1:]])
    assert places(order, "HC") == {"2": 1, "1": 2, "3": 3, "4": 4}
    assert places(order, "GT") == {"9": 1, "8": 2}
    assert not order.issues


def test_positions_can_come_from_the_class_or_the_times() -> None:
    by_class = QUALIFYING.rename(columns={"Position": "PositionInClass"})
    assert places(ep.qualifying_order(by_class.iloc[::-1])) == places(QUALIFYING_ORDER)
    times = QUALIFYING.drop(columns="Position").iloc[::-1]
    assert places(ep.qualifying_order(times)) == places(QUALIFYING_ORDER)
    bare = QUALIFYING.drop(columns="BestLapTime")
    assert places(ep.qualifying_order(bare)) == places(QUALIFYING_ORDER)


def test_overall_positions_are_not_made_from_class_positions() -> None:
    result = table(("1", "HC", 90), ("2", "HC", 91), ("8", "GT", 100), ("9", "GT", 101))
    by_class = result.drop(columns="Position").assign(PositionInClass=[1, 2, 1, 2])
    for source in (by_class, result.drop(columns="Position")):
        order = ep.qualifying_order(source)
        assert places(order) == {"1": 1, "2": 2, "8": 1, "9": 2}
        assert order.QualifyingPosition.isna().all()
    assert ep.qualifying_order(result).QualifyingPosition.tolist() == [1, 2, 3, 4]
    # The name says that other classes qualified elsewhere.
    alone = ep.qualifying_order({"Qualifying HC": QUALIFYING})
    assert alone.QualifyingPosition.isna().all()


@pytest.mark.parametrize("name", [1, None, " "])
def test_mapping_keys_must_be_session_names(name: Any) -> None:
    with pytest.raises(ValueError, match="keys must be session names"):
        ep.qualifying_order({name: QUALIFYING})


def test_loaded_results_of_two_races() -> None:
    results = {
        "Qualifying GT - Race 1": table(("8", "GT", 101), ("9", "GT", 102)),
        "Qualifying GT - Race 2": table(("9", "GT", 101), ("8", "GT", 102)),
    }
    with pytest.raises(SessionNotAvailableError, match="1 .'Race 1'., 2 .'Race 2'."):
        ep.qualifying_order(results)
    assert places(ep.qualifying_order(results, race=2)) == {"9": 1, "8": 2}
    numbered = {
        "Qualifying Session 1": results["Qualifying GT - Race 1"],
        "Qualifying Session 2": results["Qualifying GT - Race 2"],
    }
    assert places(ep.qualifying_order(numbered, race="Race 2")) == {"9": 1, "8": 2}
    assert places(ep.qualifying_order({"Qualifying": QUALIFYING}, race=1))


def test_order_keeps_its_report_and_leaves_the_inputs_alone() -> None:
    before = QUALIFYING.copy(deep=True)
    order = ep.qualifying_order({"Hyperpole": HYPERPOLE, "Qualifying": QUALIFYING})
    top = order[order.QualifyingPositionInClass <= 2]
    assert isinstance(top, ep.QualifyingOrder)
    assert top.sessions == order.sessions
    assert pd.DataFrame(order.sessions).name.tolist() == ["Hyperpole", "Qualifying"]
    pd.testing.assert_frame_equal(QUALIFYING, before)


# --- Standings ---------------------------------------------------------------


def test_order_feeds_the_standings() -> None:
    order = ep.qualifying_order({"Qualifying": QUALIFYING, "Hyperpole": HYPERPOLE})
    race = table(("1", "HC", 95), ("2", "HC", 96), ("5", "HC", 97)).assign(
        PositionInClass=[1, 2, 3]
    )
    columns = ["CarNumber", "QualifyingPositionInClass"]
    scored = race.merge(order[columns], on="CarNumber", how="left")
    standings = ep.compute_standings([scored], points="wec_2024", per_class=True)
    points = dict(zip(standings.CarNumber, standings.Points, strict=True))
    assert points == {"1": 25, "2": 18 + 1, "5": 15}
    poles = ep.compute_standings([order], points="wec_2024", per_class=True)
    assert poles.set_index("CarNumber").Points.to_dict() == {
        "2": 1,
        "1": 0,
        "3": 0,
        "4": 0,
    }
    imsa = ep.compute_standings([order], points="imsa_2024")
    assert imsa.set_index("CarNumber").Points.to_dict() == pytest.approx(
        {"2": 35, "1": 32, "3": 30, "4": 28}
    )
