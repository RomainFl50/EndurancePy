"""The schedule, the event and the session must designate the same weekend."""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.exceptions import SessionNotAvailableError

_LAPS = Path(__file__).parent / "fixtures" / "analysis_sample.csv"
_SUPERSEASON = "08_2018-2019"
_2025 = "14_2025"


def _race(season: str, event: str, start: str) -> str:
    return f"Results/{season}/{event}/267_FIA WEC/{start}_Race/23_Analysis_Race.CSV"


@pytest.fixture
def downloads(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    calls: list[str] = []

    def download(url: str) -> bytes:
        calls.append(url)
        return _LAPS.read_bytes()

    monkeypatch.setattr("endurancepy.alkamel.client.download", download)
    ep.Cache.enable_cache(tmp_path)
    return calls


@pytest.fixture
def superseason(mock_manifests: Any) -> None:
    mock_manifests(
        [
            _race(_SUPERSEASON, "01_SPA FRANCORCHAMPS", "201805051330"),
            _race(_SUPERSEASON, "02_LE MANS", "201806161500"),
            _race(_SUPERSEASON, "03_SILVERSTONE", "201808191200"),
            _race(_SUPERSEASON, "07_SPA FRANCORCHAMPS", "201905041330"),
            _race(_SUPERSEASON, "08_LE MANS", "201906151500"),
        ]
    )


@pytest.fixture
def season_2025(mock_manifests: Any) -> None:
    mock_manifests(
        [
            _race(_2025, "01_LOSAIL INTERNATIONAL CIRCUIT", "202502281400"),
            _race(_2025, "02_IMOLA", "202504201300"),
            _race(_2025, "06_CIRCUIT OF THE AMERICAS", "202509071300"),
        ],
        seasons=(_2025,),
    )


@pytest.mark.parametrize(
    ("name", "expected"),
    [("COTA", 6), ("Austin", 6), ("Qatar 1812km", 1), ("imola", 2), ("6", 6)],
)
def test_get_event_understands_usual_names(
    season_2025: None, name: str, expected: int
) -> None:
    assert ep.get_event(2025, "WEC", name)["RoundNumber"] == expected


def test_get_event_never_guesses(season_2025: None) -> None:
    with pytest.raises(SessionNotAvailableError, match="02_IMOLA"):
        ep.get_event(2025, "WEC", "Monza")


@pytest.mark.parametrize(("year", "folder"), [(2018, "02"), (2019, "08")])
def test_repeated_event_follows_the_year(
    superseason: None, downloads: list[str], year: int, folder: str
) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        event = ep.get_event(year, "WEC", "Le Mans", season=_SUPERSEASON)
        assert event["EventFolder"] == f"{folder}_LE MANS"
        assert event["EventDate"].year == year
        event.get_race().load()
        ep.get_session(year, "WEC", "Le Mans", "Race").load(season=_SUPERSEASON)
    assert len(downloads) == 2
    assert all(f"/{folder}_LE" in url for url in downloads)


def test_repeated_event_of_another_year_warns(superseason: None) -> None:
    schedule = ep.get_event_schedule(2020, "WEC", season=_SUPERSEASON)
    with pytest.warns(UserWarning, match="several events named 'LE MANS'"):
        assert schedule.get_event_by_name("Le Mans")["RoundNumber"] == 8
    assert schedule.get_event_by_name("02_LE MANS")["RoundNumber"] == 2


def test_schedule_built_without_dates_still_resolves(superseason: None) -> None:
    schedule = ep.get_event_schedule(2018, "WEC").drop(columns="EventDate")
    assert schedule.get_event_by_name("Silverstone")["RoundNumber"] == 3


def test_event_dates_are_typed(superseason: None, mock_manifests: Any) -> None:
    dates = ep.get_event_schedule(2018, "WEC")["EventDate"]
    assert dates.iloc[0] == pd.Timestamp("2018-05-05")
    mock_manifests([])
    empty = ep.get_event_schedule(2018, "WEC")
    assert empty["EventDate"].dtype == dates.dtype == "datetime64[ns]"
