"""Synthetic season manifests, including gaps and unloaded sessions."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import endurancepy as ep
from endurancepy.exceptions import SessionNotAvailableError

_FIXTURES = Path(__file__).parent / "fixtures"
_BASE = "Results/13_2024/{event}/267_FIA WEC/202405041330_{session}"
_PATHS = [
    _BASE.format(event=event, session=session) + "/01_Classification.CSV"
    for event, session in (
        ("01_LOSAIL", "Race"),
        ("02_TEST", "Free Practice"),
        ("03_LE MANS", "Race"),
        ("03_LE MANS", "Qualifying"),
    )
]


def test_empty_season_and_explicit_id(mock_manifests: Any) -> None:
    mock_manifests([])
    season = ep.get_season(2019, ep.Series.WEC, season="08_2018-2019")
    assert isinstance(season, ep.Season)
    assert season.year == 2019 and season.series is ep.Series.WEC
    assert season.schedule.season == "08_2018-2019"
    season.load()
    assert season.races() == {}
    results = season.results()
    assert results.empty
    assert str(results.RoundNumber.dtype) == "Int64"
    assert str(results.EventName.dtype) == "string"
    assert str(results.BestLapTime.dtype) == "timedelta64[ns]"
    assert season.standings(points="wec_2024").empty


def test_season_skips_missing_races_and_never_scores_practice(
    mock_manifests: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_manifests(_PATHS, seasons=("13_2024",))
    calls = []

    def download(url: str) -> bytes:
        calls.append(url)
        assert "Practice" not in url
        return (_FIXTURES / "classification_race_sample.csv").read_bytes()

    monkeypatch.setattr("endurancepy.alkamel.client.download", download)
    season = ep.get_season(2024, "wec")
    assert not calls
    assert season.races() == {}
    season.load(sessions=("Race", "Qualifying"), laps=False)
    season.load(laps=False)
    assert len(calls) == 3
    assert list(season.races()) == [1, 3]
    assert season.results("qualifying").RoundNumber.unique().tolist() == [3]
    assert season.results().RoundNumber.unique().tolist() == [1, 3]
    assert season.results().EventName.unique().tolist() == ["LOSAIL", "LE MANS"]
    assert "EventName" not in season.races()[1].results
    row = season.standings(points="wec_2024", per_class=True).iloc[0]
    assert (row.R1, row.R3, row.Points) == (38, 50, 88)
    assert "R2" not in row


def test_retry_failure_and_analysis_only(
    mock_manifests: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ep.Cache.enable_cache(tmp_path)
    mock_manifests(
        [_PATHS[0], _PATHS[2].replace("Classification", "Analysis")],
        seasons=("13_2024",),
    )
    failed = False

    def download(url: str) -> bytes:
        nonlocal failed
        if "Analysis" in url:
            return (_FIXTURES / "analysis_sample.csv").read_bytes()
        if not failed:
            failed = True
            raise SessionNotAvailableError("unavailable")
        return (_FIXTURES / "classification_race_sample.csv").read_bytes()

    monkeypatch.setattr("endurancepy.alkamel.client.download", download)
    season = ep.get_season(2024, "WEC")
    season.load()
    assert list(season.races()) == [3]
    assert len(season.races()[3].laps) == 11
    season.load()
    assert list(season.races()) == [1, 3]
    assert season.results().RoundNumber.unique().tolist() == [1, 3]
