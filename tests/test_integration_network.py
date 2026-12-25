"""End-to-end integration test against the live Al Kamel portal.

Marked ``network`` (skipped in the default CI run) and additionally self-skips
when the portal is unreachable, so it is safe to run anywhere; it is exercised
on demand via the ``integration`` GitHub Actions workflow.
"""

from __future__ import annotations

import os

import pytest

import endurancepy as ep
from endurancepy.exceptions import SessionNotAvailableError

_SEASON = "08_2018-2019"
pytestmark = pytest.mark.skipif(
    os.environ.get("ENDURANCEPY_NETWORK") != "1",
    reason="Set ENDURANCEPY_NETWORK=1 to run public-network checks",
)


@pytest.fixture(autouse=True)
def _public_wec_portal(tmp_path_factory: pytest.TempPathFactory) -> None:
    # Share downloads across checks, using the same access checks as the API.
    cache = tmp_path_factory.getbasetemp() / "wec"
    cache.mkdir(exist_ok=True)
    ep.Cache.enable_cache(cache)
    try:
        ep.list_seasons("WEC")
    except SessionNotAvailableError as exc:
        pytest.skip(f"Public WEC discovery unavailable: {exc}")


@pytest.mark.network
def test_load_wec_spa_2019_via_discovery() -> None:
    # Both 2018 and 2019 have a Spa race in this manifest.
    event = ep.get_event(2019, "WEC", 7, season=_SEASON)
    session = event.get_race()
    session.load(weather=False)

    assert session.results.iloc[0]["CarNumber"] == "8"
    assert session.results.iloc[0]["Laps"] == 133
    laps = session.laps
    assert laps["LapNumber"].eq(laps.groupby("CarNumber").cumcount() + 1).all()
    assert not laps.duplicated(["LapNumber", "Position"]).any()
    assert (
        laps.groupby("CarNumber")["Time"].diff().dropna().dt.total_seconds().gt(0).all()
    )
    assert len(session.results) > 0
    assert session.results.iloc[0]["Position"] == 1
    assert set(session.laps["Class"].dropna().unique())  # multi-class data present


@pytest.mark.network
def test_event_schedule_via_discovery() -> None:
    schedule = ep.get_event_schedule(2019, "WEC", season=_SEASON)
    # a full WEC superseason has many events, not just the last one
    assert len(schedule) > 5
    # This superseason visits Spa and Le Mans twice. The year selects the race.
    assert schedule.get_event_by_name("Spa")["RoundNumber"] == 7
    le_mans = schedule.get_event_by_name("Le Mans")
    assert "LE MANS" in le_mans["EventName"].upper()
    assert le_mans["RoundNumber"] == 8
    # the event's sessions and dates are fetched on demand from its own page
    sessions = le_mans.get_sessions()
    assert len(sessions) > 1
    assert sessions["Session"].str.lower().str.contains("race").any()
    assert sessions["StartTime"].notna().all()  # each session has a start time
    dates = le_mans.get_dates()
    assert dates is not None
    start, end = dates  # the weekend's date span (dates only)
    assert start.year == 2019 and end >= start


@pytest.mark.network
@pytest.mark.parametrize("year", [2018, 2019])
def test_repeated_le_mans_loads_the_requested_year(year: int) -> None:
    event = ep.get_event(year, "WEC", "Le Mans", season=_SEASON)
    by_event = event.get_race()
    by_event.load(laps=False, weather=False)
    by_name = ep.get_session(year, "WEC", "Le Mans", "Race")
    by_name.load(laps=False, weather=False, season=_SEASON)
    assert event["EventDate"].year == year
    assert by_event.results.iloc[0]["CarNumber"] == "8"
    assert by_name.results["Laps"].tolist() == by_event.results["Laps"].tolist()
    assert by_name.results.iloc[0]["Laps"] == {2018: 388, 2019: 385}[year]


@pytest.mark.network
def test_usual_event_names() -> None:
    assert "AMERICAS" in ep.get_event(2025, "WEC", "COTA")["EventName"]


@pytest.mark.network
def test_list_and_resolve_seasons() -> None:
    seasons = ep.list_seasons("WEC")
    assert _SEASON in seasons
    # season id resolved automatically from the year (no explicit season=)
    schedule = ep.get_event_schedule(2024, "WEC")
    assert schedule.season == "13_2024"
    assert len(schedule) > 0
