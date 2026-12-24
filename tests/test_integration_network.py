"""End-to-end integration test against the live Al Kamel portal.

Marked ``network`` (skipped in the default CI run) and additionally self-skips
when the portal is unreachable, so it is safe to run anywhere; it is exercised
on demand via the ``integration`` GitHub Actions workflow.
"""

from __future__ import annotations

import os
import urllib.request
from pathlib import Path

import pytest

import endurancepy as ep

_SEASON = "08_2018-2019"
_SEASON_URL = "https://files.alkamelcloud.com/wec/manifests/results_08_2018-2019.json"
pytestmark = pytest.mark.skipif(
    os.environ.get("ENDURANCEPY_NETWORK") != "1",
    reason="Set ENDURANCEPY_NETWORK=1 to run public-network checks",
)


def _portal_reachable() -> bool:
    request = urllib.request.Request(
        _SEASON_URL, headers={"User-Agent": "EndurancePy integration test"}
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status == 200
    except Exception:
        return False


@pytest.mark.network
def test_load_wec_spa_2019_via_discovery(tmp_path: Path) -> None:
    if not _portal_reachable():
        pytest.skip("Al Kamel portal not reachable from this environment")

    ep.Cache.enable_cache(str(tmp_path))
    session = ep.get_session(2019, "WEC", "Spa", "Race")
    session.load(season=_SEASON)

    assert len(session.laps) > 100
    assert len(session.results) > 0
    assert session.results.iloc[0]["Position"] == 1
    assert set(session.laps["Class"].dropna().unique())  # multi-class data present


@pytest.mark.network
def test_event_schedule_via_discovery() -> None:
    if not _portal_reachable():
        pytest.skip("Al Kamel portal not reachable from this environment")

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
    if not _portal_reachable():
        pytest.skip("Al Kamel portal not reachable from this environment")

    seasons = ep.list_seasons("WEC")
    assert _SEASON in seasons
    # season id resolved automatically from the year (no explicit season=)
    schedule = ep.get_event_schedule(2024, "WEC")
    assert schedule.season == "13_2024"
    assert len(schedule) > 0
