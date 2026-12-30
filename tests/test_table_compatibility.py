"""Check API outputs before any export or conversion of their columns."""

from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
import invented_race
from endurancepy import events, exports
from endurancepy.alkamel import discovery


def _check_table(kind: str, table: pd.DataFrame, *, empty: bool) -> None:
    assert table.empty == empty, kind
    assert table.columns.is_unique, kind
    schema = {
        **exports._SCHEMAS,
        "EventSchedule": events._SCHEDULE_DTYPES,
        "Event.get_sessions": events._SESSION_DTYPES,
    }[kind]
    missing = schema.keys() - set(table.columns)
    assert not missing, (kind, missing)
    for column, expected in schema.items():
        actual = table[column].dtype
        if expected == "string":
            # Both Python and Arrow storage support nullable text.
            assert isinstance(actual, pd.StringDtype), (kind, column, actual)
            assert actual.na_value is pd.NA, (kind, column)
        else:
            assert actual == pd.api.types.pandas_dtype(expected), (kind, column)


def test_calendar_and_sessions(mock_manifests: Any, monkeypatch: pytest.MonkeyPatch):
    mock_manifests(
        [
            "Results/08_2018-2019/01_LAC AMBRE/001_FIA WEC/201905041330_Race/"
            "Hour 6/23_Analysis_Race_Hour 6.CSV"
        ]
    )
    schedule = ep.get_event_schedule(2019, "WEC", season="08_2018-2019")
    _check_table("EventSchedule", schedule, empty=False)
    event = schedule.get_event_by_round(1)
    _check_table("Event.get_sessions", event.get_sessions(), empty=False)
    monkeypatch.setattr(discovery, "fetch_event_sessions", lambda *a, **kw: [])
    _check_table("Event.get_sessions", event.get_sessions(), empty=True)


@pytest.fixture(scope="module")
def files() -> invented_race.Files:
    return invented_race.race_files(hours=1, field=invented_race.SMALL_FIELD)


@pytest.mark.parametrize("name", ["Race", "Qualifying"])
@pytest.mark.parametrize("klass", ["LMGT3", "Absent"])
def test_filtered_laps_and_derived_results(files, name, klass):
    # Exercise the fallback classification without an official results file.
    session = invented_race.load(files, name=name, results_source=None)
    empty = klass == "Absent"
    _check_table("laps", session.laps.pick_classes(klass), empty=empty)
    _check_table("results", session.results.pick_classes(klass), empty=empty)


def test_header_only_session(files, mock_manifests: Any):
    # test_exports covers populated tables. Here the readers themselves return
    # zero rows, so downstream APIs must also handle an empty loaded session.
    headers = invented_race.Files(*(data.splitlines()[0] for data in files))
    session = invented_race.load(headers)
    mock_manifests([])
    season = ep.get_season(2019, "WEC", season="08_2018-2019")
    season.load()
    _check_table("EventSchedule", season.schedule, empty=True)
    tables = {
        "laps": session.laps,
        "results": session.results,
        "weather": session.weather_data,
        "track_status": session.track_status,
        "pit_stops": ep.pit_stops(session),
        "stint_summary": ep.stint_summary(session),
        "driver_summary": ep.driver_summary(session),
        "lead_changes": ep.lead_changes(session),
        "battles": ep.battles(session),
        "time_lost": ep.time_lost(session),
        "track_intervals": ep.track_intervals(session),
        "pit_stop_cost": ep.pit_stop_cost(session),
        "undercuts": ep.undercuts(session),
        "day_night_pace": ep.day_night_pace(session),
        "best_worst_stints": ep.best_worst_stints(session),
        "manufacturer_pace": ep.manufacturer_pace(session),
        "driver_pace": ep.driver_pace([session]),
        "manufacturer_summary": ep.manufacturer_pace(session, by_round=False),
        "qualifying_order": ep.qualifying_order({"Qualifying": session.results}),
        "entry_cars": ep.entry_metadata(session),
        "entry_drivers": ep.entry_metadata(session, level="driver"),
        "season_results": season.results(),
        "season_form": ep.season_form(season),
        "season_form_crew": ep.season_form(season, by="Crew"),
        "season_form_manufacturer": ep.season_form(season, by="Manufacturer"),
        "qualifying_vs_race": ep.qualifying_vs_race(season),
    }
    assert tables.keys() == exports._SCHEMAS.keys()
    for kind, table in tables.items():
        _check_table(kind, table, empty=True)
