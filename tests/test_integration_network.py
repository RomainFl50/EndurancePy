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
    assert schedule.get_event_by_name("Spa")["EventName"]
    # This superseason has two Le Mans races. The name alone selects 2018.
    le_mans = schedule.get_event_by_round(8)
    assert "LE MANS" in le_mans["EventName"].upper()
    assert le_mans["EventName"]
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
def test_list_and_resolve_seasons() -> None:
    seasons = ep.list_seasons("WEC")
    assert _SEASON in seasons
    # season id resolved automatically from the year (no explicit season=)
    schedule = ep.get_event_schedule(2024, "WEC")
    assert schedule.season == "13_2024"
    assert len(schedule) > 0
