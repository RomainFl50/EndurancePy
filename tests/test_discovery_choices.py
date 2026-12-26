"""Which event, session and file discovery picks, and what it says otherwise."""

from __future__ import annotations

import datetime as dt
import warnings

import pytest

from endurancepy.alkamel.discovery import (
    EventInfo,
    ResultFile,
    build_events,
    fetch_event_sessions,
    find_event,
    index_page,
    parse_events,
    resolve_session_files,
)
from endurancepy.exceptions import SessionNotAvailableError


def _records(*paths: str) -> list[ResultFile]:
    return index_page("".join(f'<a href="Results/{p}">x</a>' for p in paths))


def _filenames(
    records: list[ResultFile], session: str, **kwargs: str
) -> dict[str, str]:
    options = {"event": records[0].event, "series_keyword": "WEC", **kwargs}
    files = resolve_session_files(records, session=session, **options)
    return {kind: record.filename for kind, record in files.items()}


_IMOLA = "14_2025/02_IMOLA/589_FIA WEC"
_WEEKEND = _records(
    f"{_IMOLA}/202504181115_Free Practice 1/23_Analysis_Free Practice 1.CSV",
    f"{_IMOLA}/202504181600_Free Practice 2/23_Analysis_Free Practice 2.CSV",
    f"{_IMOLA}/202504191450_Hyperpole LMGT3/23_Analysis_Hyperpole LMGT3.CSV",
    f"{_IMOLA}/202504191530_Hyperpole HYPERCAR/23_Analysis_Hyperpole HYPERCAR.CSV",
    f"{_IMOLA}/202504201300_Race/Hour 6/23_Analysis_Race_Hour 6.CSV",
)


def test_abbreviation_selects_the_right_practice() -> None:
    assert _filenames(_WEEKEND, "FP2") == {
        "analysis": "23_Analysis_Free Practice 2.CSV"
    }


def test_folder_name_ending_with_a_space() -> None:  # ELMS 2015 official test
    records = _records(f"{_IMOLA}/202504201300_Day 2 /23_Analysis_Day 2 .CSV")
    for query in ("202504201300_Day 2 ", "202504201300_Day 2", "Day 2"):
        assert _filenames(records, query) == {"analysis": "23_Analysis_Day 2 .CSV"}


def test_unknown_session_lists_the_available_ones() -> None:
    with pytest.raises(SessionNotAvailableError) as error:
        _filenames(_WEEKEND, "Qualifying")
    assert "No session matches 'Qualifying'" in str(error.value)
    assert "'Free Practice 1', 'Free Practice 2', 'Hyperpole LMGT3'" in str(error.value)


def test_ambiguous_session_lists_only_the_candidates() -> None:
    with pytest.raises(SessionNotAvailableError) as error:
        _filenames(_WEEKEND, "Hyperpole")
    assert "ambiguous" in str(error.value)
    assert "'Hyperpole LMGT3', 'Hyperpole HYPERCAR'" in str(error.value)
    assert "Race" not in str(error.value)


def test_sessions_of_the_same_name_are_chosen_by_folder() -> None:
    root = "20_2025/00_OFFICIAL TEST/583_European Le Mans Series"
    records = _records(
        f"{root}/202503310900_Morning Session/23_Analysis_Morning Session.CSV",
        f"{root}/202504010900_Morning Session/23_Analysis_Morning Session.CSV",
    )
    with pytest.raises(
        SessionNotAvailableError, match="'202504010900_Morning Session'"
    ):
        _filenames(records, "Morning Session", series_keyword="European Le Mans")
    files = resolve_session_files(
        records,
        event="Official Test",
        session="202504010900_Morning Session",
        series_keyword="European Le Mans",
    )
    assert files["analysis"].session == "202504010900_Morning Session"


@pytest.mark.parametrize(
    ("keyword", "folder"),
    [
        ("Le Mans Cup", "603_Road to Le Mans"),
        ("Le Mans Cup", "229_ROAD TO LE MANS"),
        ("European Le Mans", "77_ELMS"),
        ("WEC", "126_24 Heures du Mans"),
    ],
)
def test_championship_folder_under_another_name(keyword: str, folder: str) -> None:
    records = _records(
        f"09_2025/03_LE MANS/{folder}/202506121000_Race 1/23_Analysis_Race 1.CSV",
        "09_2025/03_LE MANS/604_Porsche Cup/202506121100_Race 1/23_Analysis_Race 1.CSV",
    )
    files = resolve_session_files(
        records, event="Le Mans", session="Race 1", series_keyword=keyword
    )
    assert files["analysis"].series == folder


def test_fallback_folder_is_ignored_when_the_championship_is_there() -> None:
    root = "20_2025/03_IMOLA"
    records = _records(
        f"{root}/608_ELMS Collective Test Day/202507030900_Morning Test/23_Analysis_Morning Test.CSV",
        f"{root}/607_European Le Mans Series/202507061200_Race/23_Analysis_Race.CSV",
    )
    with pytest.raises(SessionNotAvailableError, match="Available sessions: 'Race'"):
        _filenames(records, "Morning Test", series_keyword="European Le Mans")


def test_missing_championship_lists_the_series_of_the_event() -> None:
    with pytest.raises(SessionNotAvailableError, match="589_FIA WEC"):
        _filenames(_WEEKEND, "Race", series_keyword="IMSA")


def test_final_file_beside_the_hourly_folders() -> None:
    # Sebring 2022: hourly folders stop at 6, the final Hour 8 file is outside.
    root = "11_2022/01_SEBRING/402_FIA WEC/202203181200_Race"
    records = _records(
        f"{root}/06_Hour 6/03_Classification_Race_Hour 6.CSV",
        f"{root}/03_Classification_Race_Hour 8.CSV",
    )
    assert _filenames(records, "Race") == {
        "classification": "03_Classification_Race_Hour 8.CSV"
    }


@pytest.mark.parametrize(
    ("other", "expected"),
    [
        ("23_AnalysisEnduranceWithSections_Race.CSV", "23_Analysis_Race.CSV"),
        ("25_FlagsAnalysisWithRCMessages_Race.CSV", "23_Analysis_Race.CSV"),
        ("23_AnalysisTopSpeed_Race.CSV", "23_Analysis_Race.CSV"),
        ("04_Classification2ndFL_Race.CSV", "03_Classification_Race.CSV"),
        ("05_ClassificationByCategory_Race.CSV", "03_Classification_Race.CSV"),
        ("03_Classification_Race_Provisional.CSV", "03_Classification_Race.CSV"),
        ("03_Classification_Race.CSV", "03_Classification_Race_Final.CSV"),
    ],
)
@pytest.mark.parametrize("reverse", [False, True])
def test_plain_final_report_wins_in_any_order(
    other: str, expected: str, reverse: bool
) -> None:
    names = [other, expected]
    records = _records(
        *(
            f"{_IMOLA}/202504201300_Race/{n}"
            for n in (names[::-1] if reverse else names)
        )
    )
    assert list(_filenames(records, "Race").values()) == [expected]


def test_file_kinds_of_other_seasons_and_portals() -> None:
    root = "05_2015/03_LE MANS/86_FIA WEC/201506131500_Race"
    records = _records(
        f"{root}/23_Analysis_Race.CSV",
        f"{root}/26_Meteo_Race.CSV",
        f"{root}/25_FlagsAnalysisWithRCMessages_Race.CSV",
    )
    assert _filenames(records, "Race") == {
        "analysis": "23_Analysis_Race.CSV",
        "weather": "26_Meteo_Race.CSV",
    }
    imsa = _records(
        "24_2024/02_Daytona%20International%20Speedway/"
        "01_IMSA%20WeatherTech%20SportsCar%20Championship/202401271340_Race/"
        "24_Hour%2024/23_Time%20Cards_Race.CSV"
    )
    assert (imsa[0].kind, imsa[0].hour) == ("analysis", 24)


# -- events -----------------------------------------------------------------
def _event(folder: str, year: int = 2025) -> EventInfo:
    number, name = folder.split("_", 1)
    return EventInfo(int(number), name, dt.datetime(year, 6, 1), (), folder)


def test_round_number_is_exact() -> None:
    events = [_event("00_OFFICIAL TEST"), _event("01_SPA"), _event("10_FUJI")]
    assert find_event(events, "0").name == "OFFICIAL TEST"
    assert find_event(events, "1").name == "SPA"
    with pytest.raises(SessionNotAvailableError, match="'01_SPA', '10_FUJI'"):
        find_event(events, "9")


def test_unknown_event_lists_the_season() -> None:
    with pytest.raises(SessionNotAvailableError, match="'01_LOSAIL', '02_IMOLA'"):
        find_event([_event("01_LOSAIL"), _event("02_IMOLA")], "Monza")


def test_different_events_at_one_circuit_are_ambiguous() -> None:
    events = [_event("05_BAHRAIN 6 HOURS"), _event("06_BAHRAIN 8 HOURS")]
    with pytest.raises(SessionNotAvailableError, match="ambiguous"):
        find_event(events, "Bahrain")


def test_event_visited_twice_in_a_season() -> None:
    first, last = _event("01_SPA", 2018), _event("07_SPA", 2019)
    with pytest.warns(UserWarning, match="'01_SPA', '07_SPA'"):
        assert find_event([first, last], "Spa") == last
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert find_event([first, last], "Spa", year=2018) == first
        assert find_event([first, last], "Spa", year=2019) == last
        assert find_event([first, last], "01_spa") == first
        assert find_event([first, last], "1") == first


def test_a_folder_name_is_exact_and_the_other_names_are_not() -> None:
    events = [_event("01_SPA FRANCORCHAMPS"), _event("02_LE MANS")]
    for query in (
        "02_SPA FRANCORCHAMPS",
        "03_LE MANS",
        "02_LE",
        "2_LE MANS",
        "002_LE MANS",
    ):
        with pytest.raises(SessionNotAvailableError, match="'01_SPA FRANCO.*02_LE M"):
            find_event(events, query)
    for query in ("02_le mans", " 02_LE MANS ", "2", "02", "Le Mans", "LeMans"):
        assert find_event(events, query) == events[1]


def test_every_folder_finds_itself() -> None:
    for record in _WEEKEND:
        found = resolve_session_files(
            _WEEKEND, event="02_IMOLA", session=record.session, series_keyword="WEC"
        )
        assert found["analysis"] == record
    assert find_event(build_events(_WEEKEND), "02_IMOLA").event_folder == "02_IMOLA"


def test_sessions_of_road_to_le_mans(monkeypatch: pytest.MonkeyPatch) -> None:
    records = _records(
        "09_2025/03_LE MANS/603_Road to Le Mans/202506121000_Race 1/23_Analysis_Race 1.CSV"
    )
    monkeypatch.setattr(
        "endurancepy.alkamel.discovery.fetch_index", lambda *a, **k: records
    )
    sessions = fetch_event_sessions(
        "host", "09_2025", "03_LE MANS", series_keyword="Le Mans Cup"
    )
    assert [s.name for s in sessions] == ["Race 1"]


# -- legacy HTML menu (IMSA) ------------------------------------------------
_IMSA_MENU = (
    '<select name="season"><option value="24_2024">2024</option></select>'
    '<select name="evvent" onchange="changeEvent()">'
    '<option Value="01_ROAR Before the 24">ROAR</option>'
    '<option Value="02_Daytona International Speedway" SELECTED>Daytona</option>'
    '<option Value="11_Driver\'s Cup &amp; Friends">Cup</option>'
    "</select>"
    '<a href="Results/24_2024/24_Daytona%20International%20Speedway/'
    '01_IMSA%20WeatherTech/202411150900_Session%201/03_Results_Session%201.PDF">x</a>'
)


def test_parse_events_reads_the_mixed_case_menu() -> None:
    events = parse_events(_IMSA_MENU)
    assert [(e.round, e.name) for e in events] == [
        (1, "ROAR Before the 24"),
        (2, "Daytona International Speedway"),
        (11, "Driver's Cup & Friends"),
    ]


def test_parse_events_falls_back_to_the_tokens() -> None:
    page = '<select name="evvent"></select><a href="x/07_LE MANS/267_FIA WEC/">x</a>'
    assert [e.event_folder for e in parse_events(page)] == ["07_LE MANS"]
