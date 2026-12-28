"""Shared test fixtures."""

from __future__ import annotations

import os
from collections.abc import Iterator
from itertools import count
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
import requests

from endurancepy.cache import CACHE_ENV_VAR, Cache

# Figures are only drawn in memory: never open a window, nor need a display.
os.environ.setdefault("MPLBACKEND", "Agg")


@pytest.fixture
def mock_manifests(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Install an anonymous JSON portal made exclusively from synthetic paths."""

    def install(paths: list[str], seasons: tuple[str, ...] = ("08_2018-2019",)) -> None:
        def fake_json(url: str, *, payload: object = None) -> dict[str, Any]:
            if payload is not None:
                return {
                    "requiresAuth": False,
                    "sections": {"results": {"dataAccess": "free"}},
                    "galleriesUrl": "https://example.test/results.json",
                }
            if url == "https://example.test/results.json":
                return {
                    "type": "seasons_index",
                    "seasons": [{"id": s, "manifestUrl": f"{s}.json"} for s in seasons],
                }
            assert url in {f"https://example.test/{s}.json" for s in seasons}
            return {"folders": [{"children": [{"url": p} for p in paths]}]}

        monkeypatch.setattr("endurancepy.alkamel.client.download_json", fake_json)

    return install


@pytest.fixture
def publish(mock_manifests: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Put the given files in an invented archive, as those of one session."""

    def install(
        analysis: bytes | Path,
        classification: bytes | Path | None = None,
        weather: bytes | Path | None = None,
        *,
        season: str = "13_2024",
        event: str = "04_LE MANS",
        session: str = "202406151500_Race",
    ) -> None:
        names = ("23_Analysis.CSV", "05_Classification.CSV", "26_Weather.CSV")
        given = zip(names, (analysis, classification, weather), strict=True)
        files = {
            name: file if isinstance(file, bytes) else file.read_bytes()
            for name, file in given
            if file is not None
        }
        folder = f"Results/{season}/{event}/267_FIA WEC/{session}"
        mock_manifests([f"{folder}/{name}" for name in files], seasons=(season,))
        monkeypatch.setattr(
            "endurancepy.alkamel.client.download",
            lambda url: files[url.rsplit("/", 1)[1]],
        )

    return install


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail instead of silently testing against the live portal."""
    if os.environ.get("ENDURANCEPY_NETWORK") == "1":
        return
    send = requests.adapters.HTTPAdapter.send

    def guarded(
        self: Any, request: requests.PreparedRequest, *args: Any, **kwargs: Any
    ) -> requests.Response:
        if urlsplit(str(request.url)).hostname not in ("127.0.0.1", "localhost"):
            pytest.fail(f"Offline test reached the network: {request.url}")
        return send(self, request, *args, **kwargs)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", guarded)


_cache_number = count()


@pytest.fixture(scope="session", autouse=True)
def _temporary_cache(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Keep the suite out of the user's cache, also in the fixtures of a module."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(CACHE_ENV_VAR, str(tmp_path_factory.getbasetemp() / "cache"))
        yield


@pytest.fixture(autouse=True)
def _reset_cache_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[None]:
    """Reset the global ``Cache`` state around every test, with an empty cache."""
    folder = tmp_path_factory.getbasetemp() / f"cache-{next(_cache_number)}"
    monkeypatch.setenv(CACHE_ENV_VAR, str(folder))
    saved = (
        Cache._cache_dir,
        Cache._enabled,
        Cache._offline,
        Cache._http_session,
    )
    Cache._cache_dir = None
    Cache._enabled = True
    Cache._offline = False
    Cache._http_session = None
    try:
        yield
    finally:
        (
            Cache._cache_dir,
            Cache._enabled,
            Cache._offline,
            Cache._http_session,
        ) = saved
