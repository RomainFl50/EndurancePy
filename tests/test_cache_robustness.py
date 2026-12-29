"""The cache under damage, locks, hostile keys and unusable directories."""

from __future__ import annotations

import builtins
import http.server
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import requests

import endurancepy as ep
from endurancepy import cache as cache_module
from endurancepy.cache import PARSER_VERSION, Cache

_FRAME = pd.DataFrame({"a": [1, 2, 3]})
_FIXTURE = Path(__file__).parent / "fixtures" / "analysis_sample.csv"


@pytest.fixture(autouse=True)
def cache_dir(tmp_path: Path) -> Iterator[Path]:
    directory = tmp_path / "cache"
    directory.mkdir()
    Cache.enable_cache(directory)
    yield directory
    Cache._close_http_session()


@pytest.fixture
def url() -> Iterator[str]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()
    server.server_close()


# -- parsed data ------------------------------------------------------------
@pytest.mark.parametrize("version", [1, 7])  # 7 still had the empty columns
def test_tables_of_an_older_parser_are_not_reused(
    version: int, cache_dir: Path, monkeypatch: pytest.MonkeyPatch, publish: Any
) -> None:
    publish(_FIXTURE)
    assert PARSER_VERSION >= 8
    session = ep.get_session(2024, "WEC", "Le Mans", "Race")
    with monkeypatch.context() as older:
        older.setattr(cache_module, "PARSER_VERSION", version)
        session.load()
        assert Cache.load_dataframe(session._cache_key()) is not None
    assert list((cache_dir / "parsed").iterdir()) == [
        cache_dir / "parsed" / f"v{version}"
    ]

    assert Cache.load_dataframe(session._cache_key()) is None
    monkeypatch.setattr(
        "endurancepy.events._resolve_season",
        lambda *args: pytest.fail("reached discovery"),
    )
    with pytest.raises(pytest.fail.Exception, match="reached discovery"):
        ep.get_session(2024, "WEC", "Le Mans", "Race").load()


def test_laps_keep_their_dtypes(publish: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    publish(_FIXTURE)
    session = ep.get_session(2024, "WEC", "Le Mans", "Race")
    session.load()
    monkeypatch.delattr("endurancepy.core.Session._load_via_discovery")
    again = ep.get_session(2024, "WEC", "Le Mans", "Race")
    again.load()
    pd.testing.assert_frame_equal(pd.DataFrame(again.laps), pd.DataFrame(session.laps))


@pytest.mark.parametrize("size", [0, 50, -20])
def test_damaged_table_is_replaced(size: int) -> None:
    path = Cache.save_dataframe("k", _FRAME)
    assert path is not None
    path.write_bytes(path.read_bytes()[:size])
    assert Cache.load_dataframe("k") is None
    Cache.save_dataframe("k", _FRAME)
    assert Cache.load_dataframe("k") is not None


def test_damaged_metadata_is_ignored() -> None:
    path = Cache.save_metadata("k", {"a": 1})
    assert path is not None
    path.write_text('{"a":')
    assert Cache.load_metadata("k") is None


def test_interrupted_write_keeps_the_previous_table(
    cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Cache.save_dataframe("k", _FRAME)

    def disk_full(self: pd.DataFrame, path: Path) -> None:
        path.write_bytes(b"PAR1 partial")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", disk_full)
    assert Cache.save_dataframe("k", _FRAME * 2) is None
    loaded = Cache.load_dataframe("k")
    assert loaded is not None
    pd.testing.assert_frame_equal(loaded, _FRAME)
    assert not list(cache_dir.rglob("*.tmp"))


def test_busy_file_is_waited_for_but_never_deleted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = Cache.save_dataframe("k", _FRAME)
    assert path is not None
    monkeypatch.setattr(cache_module.time, "sleep", lambda seconds: None)
    read, failures = pd.read_parquet, [PermissionError("in use")] * 2

    def busy_twice(target: Path) -> pd.DataFrame:
        if failures:
            raise failures.pop()
        return read(target)

    monkeypatch.setattr(pd, "read_parquet", busy_twice)
    assert Cache.load_dataframe("k") is not None
    failures.extend([PermissionError("in use")] * 100)
    assert Cache.load_dataframe("k") is None
    assert path.exists()


def test_arrow_threads_get_no_python_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """Arrow's threads may outlive the read and abort an exiting interpreter."""
    path = Cache.save_dataframe("k", _FRAME)
    opened: list[str] = []

    def spy(file: object, *args: object, **kwargs: object) -> object:
        opened.append(str(file))
        return real_open(file, *args, **kwargs)  # type: ignore[call-overload]

    real_open = builtins.open
    monkeypatch.setattr(builtins, "open", spy)
    loaded = Cache.load_dataframe("k")
    assert loaded is not None
    pd.testing.assert_frame_equal(loaded, _FRAME)
    assert str(path) not in opened


@pytest.mark.parametrize(
    "key",
    [
        "../../../escape",
        "WEC\\..\\..\\..\\escape",
        "C:/Windows/escape",
        "WEC/2024/Rolex: 24?/laps",
        "WEC/2024/NUL/laps",
        "con",
        "trailing./dot ",
        "São Paulo/Qualifying*",
        "x" * 500,
    ],
)
def test_any_key_stays_in_the_cache(cache_dir: Path, key: str) -> None:
    path = Cache.save_dataframe(key, _FRAME)
    assert path is not None and path.is_file()
    root = (cache_dir / "parsed" / f"v{PARSER_VERSION}").resolve()
    assert path.resolve().is_relative_to(root)
    assert Cache.load_dataframe(key) is not None


def test_keys_do_not_collide() -> None:
    for key in ("a:b", "a%3Ab", "a?b", "a", "a.", "x" * 200 + "1", "x" * 200 + "2"):
        Cache.save_metadata(key, {"key": key})
    for key in ("a:b", "a%3Ab", "a?b", "a", "a.", "x" * 200 + "1", "x" * 200 + "2"):
        assert Cache.load_metadata(key) == {"key": key}


def test_empty_key_is_an_error() -> None:
    with pytest.raises(ValueError, match="Empty cache key"):
        Cache.save_metadata("/", {})


def test_disabled_cache_is_not_written(cache_dir: Path) -> None:
    with Cache.disabled():
        assert Cache.save_dataframe("k", _FRAME) is None
        assert Cache.save_metadata("k", {}) is None
    assert not list(cache_dir.iterdir())


def test_unusable_directory_does_not_prevent_loading(tmp_path: Path, url: str) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    Cache._cache_dir = blocker / "cache"
    session = ep.get_session(2024, "WEC", "Le Mans", "Race")
    session.load(source=_FIXTURE)
    assert len(session.laps) == 11
    assert Cache.requests_session().get(url).content == b"ok"


def test_reading_does_not_create_the_directory(tmp_path: Path) -> None:
    Cache._cache_dir = tmp_path / "later"
    assert Cache.load_dataframe("k") is None
    assert not Cache._cache_dir.exists()


# -- HTTP cache -------------------------------------------------------------
def _database(cache_dir: Path) -> Path:
    return cache_dir / "endurancepy_http_cache.sqlite"


def test_clear_deep_with_an_open_database(cache_dir: Path, url: str) -> None:
    Cache.requests_session().get(url)
    assert _database(cache_dir).is_file()
    Cache.clear_cache(deep=True)
    assert not _database(cache_dir).exists()
    assert Cache.requests_session().get(url).content == b"ok"


def test_changing_directory_releases_the_old_one(
    cache_dir: Path, tmp_path: Path, url: str
) -> None:
    Cache.requests_session().get(url)
    other = tmp_path / "other"
    other.mkdir()
    Cache.enable_cache(other)
    _database(cache_dir).unlink()  # fails on Windows while the file is open


def test_corrupt_database_is_rebuilt(cache_dir: Path, url: str) -> None:
    _database(cache_dir).write_bytes(b"not a database" * 1000)
    assert Cache.requests_session().get(url).content == b"ok"
    assert Cache.requests_session().get(url).from_cache  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("error", "rebuilt"),
    [
        (sqlite3.OperationalError("database is locked"), False),
        (sqlite3.ProgrammingError("Cannot operate on a closed database."), False),
        (sqlite3.DatabaseError("database disk image is malformed"), True),
    ],
)
def test_database_failing_during_a_request(
    cache_dir: Path,
    url: str,
    monkeypatch: pytest.MonkeyPatch,
    error: sqlite3.Error,
    rebuilt: bool,
) -> None:
    session = Cache.requests_session()
    session.get(url)

    def fail(*args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(session.cache, "get_response", fail)  # type: ignore[attr-defined]
    assert session.get(url).content == b"ok"
    assert _database(cache_dir).exists() is not rebuilt

    monkeypatch.setattr(session.cache, "get_response", fail)  # type: ignore[attr-defined]
    Cache.offline_mode(True)
    with pytest.raises(requests.ConnectionError, match="Offline"):
        session.get(url)


def test_deleted_database_is_recreated(cache_dir: Path, url: str) -> None:
    session = Cache.requests_session()
    session.get(url)
    session.close()
    _database(cache_dir).unlink()
    cache_dir.rmdir()
    Cache.requests_session().get(url)
    assert Cache.requests_session().get(url).from_cache  # type: ignore[attr-defined]


_WORKER = """
import sys
import pandas as pd
from endurancepy.cache import Cache
Cache.enable_cache(sys.argv[1])
frame = pd.DataFrame({"worker": [int(sys.argv[3])] * 5000})
for i in range(8):
    assert Cache.requests_session().get(sys.argv[2] + str(i)).content == b"ok"
    assert Cache.save_dataframe("shared", frame) is not None
    table = Cache.load_dataframe("shared")
    assert table is not None and len(table) == 5000
    assert table["worker"].nunique() == 1
"""


def test_two_processes_share_a_cache(cache_dir: Path, url: str) -> None:
    workers = [
        subprocess.Popen(
            [sys.executable, "-c", _WORKER, str(cache_dir), url, str(n)],
            stderr=subprocess.PIPE,
            text=True,
        )
        for n in range(2)
    ]
    for worker in workers:
        _, errors = worker.communicate(timeout=60)
        assert worker.returncode == 0, errors
