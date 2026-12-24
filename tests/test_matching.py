"""Names typed by users against the event and session names of real seasons."""

from __future__ import annotations

import pytest

from endurancepy.alkamel.matching import match_event, match_session

_WEC_2025 = [
    "LOSAIL",
    "IMOLA",
    "SPA FRANCORCHAMPS",
    "LE MANS",
    "SAO PAULO",
    "CIRCUIT OF THE AMERICAS",
    "FUJI SPEEDWAY",
    "BAHRAIN INTERNATIONAL CIRCUIT",
]
_ELMS_2025 = [
    "OFFICIAL TEST - BARCELONA-CATALUNYA",
    "BARCELONA-CATALUNYA",
    "PAUL RICARD",
    "IMOLA",
    "SPA FRANCORCHAMPS",
    "SILVERSTONE",
    "AUTODROMO DO ALGARVE",
]
_WEC_SESSIONS = [
    "Free Practice 1",
    "Free Practice 2",
    "Free Practice 3",
    "Qualifying LMGT3",
    "Hyperpole LMGT3",
    "Qualifying HYPERCAR",
    "Hyperpole HYPERCAR",
    "Qualifying",
    "Race",
]


def _events(query: str, names: list[str]) -> list[str]:
    return [names[i] for i in match_event(query, names)]


def _sessions(query: str, names: list[str]) -> list[str]:
    return [names[i] for i in match_session(query, names)]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("Le Mans", "LE MANS"),
        ("LeMans", "LE MANS"),
        ("24 Hours of Le Mans", "LE MANS"),
        ("24 Heures du Mans", "LE MANS"),
        ("Lone Star Le Mans", "CIRCUIT OF THE AMERICAS"),
        ("COTA", "CIRCUIT OF THE AMERICAS"),
        ("Austin", "CIRCUIT OF THE AMERICAS"),
        ("Qatar 1812km", "LOSAIL"),
        ("Lusail", "LOSAIL"),
        ("spa", "SPA FRANCORCHAMPS"),
        ("TotalEnergies 6 Hours of Spa-Francorchamps", "SPA FRANCORCHAMPS"),
        ("TotalEnergies 6 Hours of Spa", "SPA FRANCORCHAMPS"),
        ("São Paulo", "SAO PAULO"),
        ("Rolex 6 Hours of São Paulo", "SAO PAULO"),
        ("Interlagos", "SAO PAULO"),
        ("6 Hours of Fuji", "FUJI SPEEDWAY"),
        ("Bahrein", "BAHRAIN INTERNATIONAL CIRCUIT"),
        ("Bapco Energies 8 Hours of Bahrain", "BAHRAIN INTERNATIONAL CIRCUIT"),
        ("Imloa", "IMOLA"),
    ],
)
def test_wec_events(query: str, expected: str) -> None:
    assert _events(query, _WEC_2025) == [expected]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("Barcelona", "BARCELONA-CATALUNYA"),
        ("4 Hours of Barcelona", "BARCELONA-CATALUNYA"),
        ("Official Test", "OFFICIAL TEST - BARCELONA-CATALUNYA"),
        ("4 Hours of Portimão", "AUTODROMO DO ALGARVE"),
        ("Le Castellet", "PAUL RICARD"),
        ("Silverstne", "SILVERSTONE"),
        ("Le Mans Cup Spa", "SPA FRANCORCHAMPS"),
    ],
)
def test_elms_events(query: str, expected: str) -> None:
    assert _events(query, _ELMS_2025) == [expected]


@pytest.mark.parametrize(
    "query",
    ["Monza", "6 Hours of Monza", "Silverstone", "Nürburgring", "Le Mans Cup", "", "?"],
)
def test_events_absent_from_the_season_match_nothing(query: str) -> None:
    assert _events(query, _WEC_2025) == []


def test_two_races_at_one_circuit() -> None:
    names = [
        "BAHRAIN INTERNATIONAL CIRCUIT 6 HOURS",
        "BAHRAIN INTERNATIONAL CIRCUIT 8 HOURS",
    ]
    assert _events("Bahrain", names) == names
    assert _events("8 Hours of Bahrain", names) == [names[1]]
    paul_ricard = ["PAUL RICARD", "PAUL RICARD 240"]
    assert _events("Paul Ricard", paul_ricard) == ["PAUL RICARD"]
    assert _events("Paul Ricard 240", paul_ricard) == ["PAUL RICARD 240"]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("FP1", "Free Practice 1"),
        ("fp2", "Free Practice 2"),
        ("FP 3", "Free Practice 3"),
        ("Practice 2", "Free Practice 2"),
        ("P3", "Free Practice 3"),
        ("Q", "Qualifying"),
        ("Quali", "Qualifying"),
        ("Qualifying", "Qualifying"),
        ("Qualifing", "Qualifying"),
        ("Qualifying Hypercar", "Qualifying HYPERCAR"),
        ("Hyperpole LMGT3", "Hyperpole LMGT3"),
        ("HP Hypercar", "Hyperpole HYPERCAR"),
        ("R", "Race"),
        ("race", "Race"),
    ],
)
def test_sessions(query: str, expected: str) -> None:
    assert _sessions(query, _WEC_SESSIONS) == [expected]


@pytest.mark.parametrize("query", ["FP4", "Warm Up", "Race 2", "Hyperpole LMP2", ""])
def test_missing_sessions_match_nothing(query: str) -> None:
    assert _sessions(query, _WEC_SESSIONS) == []


def test_ambiguous_sessions_are_all_reported() -> None:
    assert _sessions("Hyperpole", _WEC_SESSIONS) == [
        "Hyperpole LMGT3",
        "Hyperpole HYPERCAR",
    ]
    assert len(_sessions("FP", _WEC_SESSIONS)) == 3
    assert _sessions("Race", ["Race 1", "Warm Up", "Race 2"]) == ["Race 1", "Race 2"]


def test_numbers_are_never_prefixes_or_typos() -> None:
    assert _sessions("Race 1", ["Race 10", "Race 11"]) == []


def test_qualifying_variants() -> None:
    le_mans_2024 = ["Qualifying Practice", "Qualifying - after Hyperpole", "Hyperpole"]
    assert _sessions("Qualifying", le_mans_2024) == ["Qualifying Practice"]
    elms = [
        "Qualifying Practice - LMP2 Pro-Am",
        "Qualifying Practice - LMP2",
        "Qualifying",
    ]
    assert _sessions("Qualifying LMP2", elms) == ["Qualifying Practice - LMP2"]
    cup = ["Qualifying Practice - GT3", "Qualifying Practice - LMP3"]
    assert _sessions("Q", [*cup, "Qualifying Results"]) == ["Qualifying Results"]
    assert _sessions("Q2", ["Qualifying Session 1", "Qualifying Session 2"]) == [
        "Qualifying Session 2"
    ]


def test_race_weekend_session_beats_the_test_day_one() -> None:
    names = ["Free Practice 1 Test Day", "Free Practice 1"]
    assert _sessions("FP1", names) == ["Free Practice 1"]
    assert _sessions("FP1 Test Day", names) == ["Free Practice 1 Test Day"]
