"""Qualifying order of an event, discovered in a synthetic archive."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import unquote

import pytest

import endurancepy as ep
from endurancepy.exceptions import SessionNotAvailableError

_HEADER = "POS;NUMBER;LAP;TIME;LAPS;TEAM;CLASS;VEHICLE"
Archive = Callable[[dict[str, str | None]], ep.Event]


def csv(*cars: str) -> str:
    """Cars written as ``number class time``; ``-`` stands for no time.

    A leading ``x`` leaves the position empty, as the source does for exclusions.
    """
    lines = [_HEADER]
    for position, car in enumerate(cars, 1):
        number, name, time = car.lstrip("x").split()
        place = "" if car.startswith("x") else position
        time = "" if time == "-" else time
        lines.append(f"{place};{number};1;{time};5;Team;{name};Make Model")
    return "\n".join(lines)


@pytest.fixture
def archive(mock_manifests: Any, monkeypatch: pytest.MonkeyPatch) -> Archive:
    """Publish sessions named by their folder; None has laps but no results."""

    def publish(sessions: dict[str, str | None]) -> ep.Event:
        paths, contents = [], {}
        for folder, content in sessions.items():
            kind = "23_Analysis" if content is None else "03_Classification"
            series, _, name = folder.rpartition("/")
            path = (
                f"Results/13_2024/01_IMOLA/{series or '1_FIA WEC'}/{name}/{kind}_X.CSV"
            )
            paths.append(path)
            contents[path] = content

        def download(url: str) -> bytes:
            path = next(p for p in paths if unquote(url).endswith(p))
            content = contents[path]
            assert content is not None, "the laps must not be downloaded by default"
            return content.encode()

        mock_manifests(paths, seasons=("13_2024",))
        monkeypatch.setattr("endurancepy.alkamel.client.download", download)
        return ep.get_event(2024, "WEC", "Imola")

    return publish


def cars(order: ep.QualifyingOrder, name: str) -> list[str]:
    rows = order[(order.Class == name) & order.QualifyingPositionInClass.notna()]
    assert rows.QualifyingPositionInClass.tolist() == list(range(1, len(rows) + 1))
    return rows.CarNumber.tolist()


RACE = {"202404211300_Race": csv("1 HC 1:30.0")}
SPLIT = {
    "202404201445_Qualifying GT": csv("8 GT 1:41.0", "9 GT 1:42.0", "7 GT 1:43.0"),
    "202404201505_Hyperpole GT": csv("9 GT 1:40.0", "8 GT -"),
    "202404201525_Qualifying HC": csv("1 HC 1:30.0", "2 HC 1:31.0", "3 HC 1:32.0"),
    "202404201545_Hyperpole HC": csv("2 HC 1:29.0", "1 HC 1:29.5"),
}
PUBLISHED = {
    "202404201600_Qualifying": "POSITION;NUMBER;STATUS;TIME;CLASS\n"
    "1;2;Classified;1:29.0;HC\n2;1;Classified;1:29.5;HC\n3;3;Classified;1:32.0;HC\n"
    "4;9;Classified;1:40.0;GT\n5;8;Classified;;GT\n6;7;Classified;1:43.0;GT\n"
}


def test_event_with_split_classes_and_hyperpole(archive: Archive) -> None:
    order = ep.qualifying_order(archive({**SPLIT, **RACE}))
    assert cars(order, "HC") == ["2", "1", "3"]
    assert cars(order, "GT") == ["9", "8", "7"]
    assert order.QualifyingPosition.isna().all()
    assert not order.issues
    assert all(session.used for session in order.sessions)
    assert order.TeamName.eq("Team").all() and order.Manufacturer.eq("Make").all()


def test_published_order_adds_the_overall_positions(archive: Archive) -> None:
    order = ep.qualifying_order(archive({**SPLIT, **PUBLISHED, **RACE}))
    assert order.QualifyingPosition.tolist() == [1, 2, 3, 4, 5, 6]
    assert order.CarNumber.tolist() == ["2", "1", "3", "9", "8", "7"]
    assert order.Session.tolist()[:3] == ["Hyperpole HC"] * 2 + ["Qualifying HC"]
    assert not order.issues
    published = order.sessions[-1]
    assert published.published and published.stage is None and not published.used


def test_published_order_corrects_the_sessions(archive: Archive) -> None:
    corrected = PUBLISHED["202404201600_Qualifying"].replace(
        "1;2;Classified;1:29.0;HC\n2;1;Classified;1:29.5;HC",
        "1;1;Classified;1:29.5;HC\n6;2;Disqualified;1:29.0;HC",
    )
    event = archive({**SPLIT, "202404201600_Qualifying": corrected})
    order = ep.qualifying_order(event)
    assert cars(order, "HC") == ["1", "3"]
    assert order.set_index("CarNumber").Status["2"] == "Disqualified"
    assert order.issues == (
        "HC: 'Qualifying' corrects the order of the sessions, and is used.",
    )


def test_published_order_names_the_exclusion(archive: Archive) -> None:
    sessions = {
        "202404201525_Qualifying HC": csv("1 HC 1:30.0", "x2 HC 1:29.0"),
        "202404201600_Qualifying": "POSITION;NUMBER;STATUS;TIME;CLASS\n"
        "1;1;Classified;1:30.0;HC\n2;2;Disqualified;1:29.0;HC\n",
    }
    order = ep.qualifying_order(archive(sessions))
    assert order.CarNumber.tolist() == ["1", "2"]
    assert order.Status.tolist()[1] == "Disqualified"
    assert not order.issues


HC_SESSION = {"202404201525_Qualifying HC": csv("1 HC 1:30.0", "2 HC 1:31.0", "3 HC -")}


def test_cars_without_a_time_only_in_the_published_order(archive: Archive) -> None:
    final = (
        "POSITION;NUMBER;STATUS;TIME;CLASS\n1;1;Classified;1:30.0;HC\n"
        "2;2;Classified;1:31.0;HC\n3;4;Classified;;HC\n4;3;Classified;;HC\n"
        "5;5;Disqualified;;HC\n"
    )
    order = ep.qualifying_order(
        archive({**HC_SESSION, "202404201600_Qualifying": final})
    )
    assert cars(order, "HC") == ["1", "2", "4", "3"]
    assert order.CarNumber.tolist() == ["1", "2", "4", "3", "5"]
    assert order.set_index("CarNumber").Session["4"] == "Qualifying"
    assert not order.issues


def test_published_order_without_times_keeps_rows_and_exclusions(
    archive: Archive,
) -> None:
    # A class whose only timed car is disqualified in the published order must
    # not keep its session pole, and published-only untimed cars are preserved.
    sessions = {
        "202404201525_Qualifying HC": csv("1 HC 1:30.0"),
        "202404201600_Qualifying": (
            "POSITION;NUMBER;STATUS;TIME;CLASS\n"
            "1;1;Disqualified;;HC\n"
            "2;2;Classified;;HC\n"
        ),
    }
    order = ep.qualifying_order(archive(sessions))
    assert order.CarNumber.tolist() == ["2", "1"]
    assert order.QualifyingPositionInClass.isna().all()
    assert order.QualifyingPosition.isna().all()
    assert order.set_index("CarNumber").Status["1"] == "Disqualified"
    assert order.issues == (
        "HC: 'Qualifying' corrects the order of the sessions, and is used.",
    )
    standings = ep.compute_standings(
        [order.assign(Position=None, PositionInClass=None)],
        points="wec_2024",
        per_class=True,
    )
    assert standings.Points.eq(0).all()

    # When neither the session nor the published order has any times, published-only
    # cars and exclusions are still preserved.
    untimed = {
        "202404201525_Qualifying HC": csv("1 HC -"),
        "202404201600_Qualifying": (
            "POSITION;NUMBER;STATUS;TIME;CLASS\n"
            "1;1;Classified;;HC\n"
            "2;2;Disqualified;;HC\n"
        ),
    }
    untimed_order = ep.qualifying_order(archive(untimed))
    assert untimed_order.CarNumber.tolist() == ["1", "2"]
    assert untimed_order.QualifyingPositionInClass.isna().all()
    assert untimed_order.set_index("CarNumber").Status["2"] == "Disqualified"


@pytest.mark.parametrize("corrected", [False, True])
def test_cars_absent_from_the_published_order(
    archive: Archive, corrected: bool
) -> None:
    first, second = ("2", "1") if corrected else ("1", "2")
    final = (
        f"POSITION;NUMBER;STATUS;TIME;CLASS\n1;{first};Classified;1:30.0;HC\n"
        f"2;{second};Classified;1:31.0;HC\n"
    )
    order = ep.qualifying_order(
        archive({**HC_SESSION, "202404201600_Qualifying": final})
    )
    assert cars(order, "HC") == [first, second]
    assert order.CarNumber.tolist() == [first, second, "3"]
    assert order.issues[-1] == "HC: 'Qualifying' does not list the cars 3."


def test_class_absent_from_the_published_order(archive: Archive) -> None:
    final = (
        "POSITION;NUMBER;STATUS;TIME;CLASS\n1;2;Classified;1:28.0;HC\n"
        "2;1;Classified;1:28.5;HC\n3;3;Classified;1:32.0;HC\n"
    )
    alone = ep.qualifying_order(archive(SPLIT))
    order = ep.qualifying_order(archive({**SPLIT, "202404201600_Qualifying": final}))
    # The sessions of the class still decide, and the gap is reported.
    assert cars(order, "GT") == cars(alone, "GT") != []
    text = (
        "GT: 'Qualifying' does not list this class. The order of its sessions is used."
    )
    assert text in order.issues
    assert not [issue for issue in order.issues if issue.startswith("HC: 'Qual")]


def test_header_only_hyperpole(archive: Archive) -> None:
    empty = {**SPLIT, "202404201505_Hyperpole GT": csv()}
    order = ep.qualifying_order(archive(empty))
    assert cars(order, "GT") == [] and cars(order, "HC") == ["2", "1", "3"]
    assert "Hyperpole GT: the session is empty." in order.issues
    replaced = ep.qualifying_order(archive({**empty, **PUBLISHED}))
    assert cars(replaced, "GT") == ["9", "8", "7"]


def test_published_order_replaces_a_missing_session(archive: Archive) -> None:
    sessions = {**SPLIT, **PUBLISHED, "202404201505_Hyperpole GT": None}
    order = ep.qualifying_order(archive(sessions))
    assert cars(order, "GT") == ["9", "8", "7"]
    assert order[order.Class == "GT"].Session.eq("Qualifying").all()
    assert "Hyperpole GT: no classification was published." in order.issues
    assert order.sessions[-1].note == "replaces missing sessions"


def test_missing_hyperpole_leaves_the_class_without_positions(archive: Archive) -> None:
    order = ep.qualifying_order(archive({**SPLIT, "202404201505_Hyperpole GT": None}))
    assert cars(order, "HC") == ["2", "1", "3"]
    assert cars(order, "GT") == []
    assert order[order.Class == "GT"].CarNumber.tolist() == ["8", "9", "7"]
    assert "GT: positions unknown without the results of 'Hyperpole GT'." in (
        order.issues
    )
    assert not order.sessions[1].used


def test_missing_class_is_reported(archive: Archive) -> None:
    sessions = {
        "202404201445_Qualifying GT": None,
        "202404201525_Qualifying HC": SPLIT["202404201525_Qualifying HC"],
    }
    order = ep.qualifying_order(archive(sessions))
    assert order.issues == ("Qualifying GT: no classification was published.",)
    assert order.Class.unique().tolist() == ["HC"]


def test_damaged_session_is_reported(archive: Archive) -> None:
    twice = csv("8 GT 1:41.0", "8 GT 1:42.0")
    order = ep.qualifying_order(archive({**SPLIT, "202404201445_Qualifying GT": twice}))
    assert any("Qualifying GT: not usable" in issue for issue in order.issues)
    assert cars(order, "GT") == ["9", "8"]


def test_event_without_usable_qualifying(archive: Archive) -> None:
    with pytest.raises(SessionNotAvailableError, match="Available sessions.*Race"):
        ep.qualifying_order(archive(RACE))
    event = archive({"202404201445_Qualifying": None, **RACE})
    with pytest.raises(SessionNotAvailableError, match="no classification was"):
        ep.qualifying_order(event)


def test_laps_are_used_only_on_request(
    archive: Archive, monkeypatch: pytest.MonkeyPatch
) -> None:
    laps = "NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;CLASS;DRIVER_NAME\n" + "\n".join(
        f"{car};1;{time};{time};HC;A" for car, time in (("1", "1:31.0"), ("2", "1:30"))
    )
    event = archive({"202404201445_Qualifying": None, **RACE})
    monkeypatch.setattr(
        "endurancepy.alkamel.client.download", lambda url: laps.encode()
    )
    order = ep.qualifying_order(event, laps=True)
    assert cars(order, "HC") == ["2", "1"]
    assert "estimated from the laps" in order.issues[0]


# --- Double-headers ------------------------------------------------------------

RACES = {
    "202312021400_Race 1": csv("1 HC 1:30.0"),
    "202312031400_Race 2": csv("1 HC 1:30.0"),
}
FIRST, SECOND = csv("1 HC 1:30.0", "2 HC 1:31.0"), csv("2 HC 1:32.0", "1 HC 1:33.0")


@pytest.mark.parametrize(
    "sessions",
    [
        {  # Asian Le Mans Series 2022 and 2026-2027
            "202312020950_Qualifying HC - Race 1": FIRST,
            "202312021000_Qualifying HC - Race 2": SECOND,
        },
        {  # Asian Le Mans Series 2023 to 2025-2026
            "202312020950_Qualifying HC": FIRST,
            "202312021100_Qualifying": FIRST,
            "202312021115_Qualifying 2nd Best Lap": SECOND,
        },
        {  # Road to Le Mans
            "202312020950_Qualifying Session 1": FIRST,
            "202312021000_Qualifying Session 2": SECOND,
        },
        {  # A qualifying session before each race
            "202312020950_Qualifying": FIRST,
            "202312030950_Qualifying": SECOND,
        },
    ],
)
def test_double_header(archive: Archive, sessions: dict[str, str]) -> None:
    event = archive({**sessions, **RACES})
    with pytest.raises(SessionNotAvailableError, match="several races") as error:
        ep.qualifying_order(event)
    assert "1 ('202312021400_Race 1'), 2 ('202312031400_Race 2')" in str(error.value)
    first = ep.qualifying_order(event, race=1)
    assert cars(first, "HC") == ["1", "2"] and not first.issues
    for race in (2, "2", "Race 2", "202312031400_Race 2"):
        order = ep.qualifying_order(event, race=race)
        assert cars(order, "HC") == ["2", "1"] and not order.issues
    with pytest.raises(SessionNotAvailableError, match="does not exist"):
        ep.qualifying_order(event, race=3)


def test_two_rounds_in_one_folder(archive: Archive) -> None:
    """ELMS held its last two rounds of 2023 in one event, with equal names."""
    event = archive(
        {
            "509_FIA WEC A/202310201130_Qualifying": FIRST,
            "509_FIA WEC A/202310201400_Race": FIRST,
            "510_FIA WEC B/202310211900_Qualifying": SECOND,
            "510_FIA WEC B/202310221300_Race": FIRST,
        }
    )
    assert cars(ep.qualifying_order(event, race=1), "HC") == ["1", "2"]
    assert cars(ep.qualifying_order(event, race=2), "HC") == ["2", "1"]
    with pytest.raises(SessionNotAvailableError, match="'Race' is ambiguous"):
        ep.qualifying_order(event, race="Race")


def test_sessions_that_no_race_claims_are_not_guessed(archive: Archive) -> None:
    event = archive({"202312020950_Qualifying": FIRST, **RACES})
    with pytest.raises(SessionNotAvailableError, match="Nothing says which race"):
        ep.qualifying_order(event, race=1)
    only_first = archive({"202312020950_Qualifying Race 1": FIRST, **RACES})
    with pytest.raises(SessionNotAvailableError, match="no qualifying.*race 2"):
        ep.qualifying_order(only_first, race=2)


def test_single_race_accepts_its_own_number(archive: Archive) -> None:
    event = archive({**SPLIT, **RACE})
    assert len(ep.qualifying_order(event, race=1)) == 6
    assert len(ep.qualifying_order(event, race="Race")) == 6
    with pytest.raises(SessionNotAvailableError, match="1 .'202404211300_Race'"):
        ep.qualifying_order(event, race=2)
