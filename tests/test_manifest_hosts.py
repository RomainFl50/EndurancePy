"""Hosts and unusable documents in public manifests (synthetic)."""

from __future__ import annotations

from typing import Any

import pytest

from endurancepy.alkamel import client, manifests
from endurancepy.exceptions import SessionNotAvailableError

_ORIGIN = "https://files.example.test"
_RACE = "wec/results/15_2026/08_MONZA/689_FIA WEC/202611081100_Race"


@pytest.mark.parametrize(
    "path",
    [
        "https://evil.test/data.json",
        "//evil.test/data.json",
        "https://169.254.169.254/latest",
        "https://files.example.test.evil.test/x",
        "https://alkamelcloud.com.evil.test/x",
    ],
)
def test_other_hosts_are_refused(path: str) -> None:
    with pytest.raises(SessionNotAvailableError, match="unexpected host"):
        manifests.public_url(path, _ORIGIN)


def test_gallery_and_al_kamel_hosts_are_accepted() -> None:
    assert manifests.public_url("a b.CSV", _ORIGIN) == f"{_ORIGIN}/a%20b.CSV"
    for url in (f"{_ORIGIN}/x.CSV", "https://files.alkamelcloud.com/x.CSV"):
        assert manifests.public_url(url, _ORIGIN) == url


def _install(monkeypatch: pytest.MonkeyPatch, urls: list[Any]) -> None:
    replies: dict[str, dict[str, Any]] = {
        manifests.SETTINGS_URL: {
            "requiresAuth": False,
            "sections": {"results": {"dataAccess": "free"}},
            "galleriesUrl": f"{_ORIGIN}/results.json",
        },
        f"{_ORIGIN}/results.json": {
            "type": "seasons_index",
            "seasons": [{"id": "15_2026", "manifestUrl": "season.json"}],
        },
        f"{_ORIGIN}/season.json": {
            "folders": [{"children": [{"url": u} for u in urls]}]
        },
    }
    monkeypatch.setattr(client, "download_json", lambda url, payload=None: replies[url])


def test_unusable_documents_do_not_hide_the_season(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    good = f"{_RACE}/23_Analysis_Race.CSV"
    bad = [
        f"https://evil.test/{good}",
        f"http://files.example.test/{good}",
        "https://[bad/x.CSV",
    ]
    _install(monkeypatch, [*bad, {"not": "a string"}, good, f"{good}?v=2#x", "x.pdf"])
    records = manifests.result_files("fiawec.alkamelcloud.com", "15_2026")
    assert {r.filename for r in records} == {"23_Analysis_Race.CSV"}
    assert all((r.download_url or "").startswith(_ORIGIN) for r in records)
    assert sum("Ignoring document" in m for m in caplog.messages) == len(bad)


def test_missing_season_lists_the_available_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, [])
    with pytest.raises(SessionNotAvailableError, match="Available: 15_2026"):
        manifests.result_files("fiawec.alkamelcloud.com", "14_2025")
