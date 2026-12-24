"""Retries and rejected bodies, over real HTTP exchanges with a local server."""

from __future__ import annotations

import datetime as dt
import http.server
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from email.utils import format_datetime
from pathlib import Path

import pytest

from endurancepy.alkamel import client
from endurancepy.cache import Cache
from endurancepy.exceptions import SessionNotAvailableError

_CSV = b"A;B\n1;2\n"
_HTML = b"\xef\xbb\xbf\n<!DOCTYPE html><html>application shell</html>"


@dataclass
class _Reply:
    status: int = 200
    body: bytes = _CSV
    headers: dict[str, str] = field(default_factory=dict)
    truncated: bool = False


class _Portal:
    """Serve ``replies`` in order, repeating the last one."""

    def __init__(self) -> None:
        self.replies = [_Reply()]
        self.hits = 0
        portal = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                reply = portal.replies[min(portal.hits, len(portal.replies) - 1)]
                portal.hits += 1
                self.send_response(reply.status)
                for name, value in reply.headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(reply.body)))
                self.end_headers()
                size = len(reply.body) // 2 if reply.truncated else len(reply.body)
                self.wfile.write(reply.body[:size])

            def log_message(self, *args: object) -> None:
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/file"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def portal(tmp_path: Path) -> Iterator[_Portal]:
    Cache.enable_cache(tmp_path)
    portal = _Portal()
    yield portal
    portal.server.shutdown()
    portal.server.server_close()
    Cache._close_http_session()


@pytest.fixture(autouse=True)
def delays(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    recorded: list[float] = []
    monkeypatch.setattr(client.time, "sleep", recorded.append)
    return recorded


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_transient_statuses_are_tried_again(
    portal: _Portal, delays: list[float], status: int
) -> None:
    portal.replies = [_Reply(status), _Reply(status), _Reply()]
    assert client.download(portal.url) == _CSV
    assert (portal.hits, delays) == (3, [1.0, 2.0])


def test_attempts_are_bounded(portal: _Portal) -> None:
    portal.replies = [_Reply(503)]
    with pytest.raises(SessionNotAvailableError, match="attempt 3 of 3"):
        client.download(portal.url)
    assert portal.hits == 3


@pytest.mark.parametrize("status", [301, 401, 403, 404, 501])
def test_other_statuses_stop_at_once(portal: _Portal, status: int) -> None:
    portal.replies = [_Reply(status, headers={"Location": "/login"})]
    with pytest.raises(SessionNotAvailableError):
        client.download(portal.url)
    assert portal.hits == 1


def test_retry_after_in_seconds(portal: _Portal, delays: list[float]) -> None:
    portal.replies = [_Reply(429, headers={"Retry-After": "7"}), _Reply()]
    assert client.download(portal.url) == _CSV
    assert delays == [7.0]


def test_retry_after_as_a_date(portal: _Portal, delays: list[float]) -> None:
    when = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=20)
    header = {"Retry-After": format_datetime(when, usegmt=True)}
    portal.replies = [_Reply(503, headers=header), _Reply()]
    assert client.download(portal.url) == _CSV
    assert len(delays) == 1 and 15 < delays[0] <= 20


def test_invalid_retry_after_is_ignored(portal: _Portal, delays: list[float]) -> None:
    portal.replies = [_Reply(503, headers={"Retry-After": "soon"}), _Reply()]
    client.download(portal.url)
    assert delays == [1.0]


def test_long_retry_after_is_reported_not_waited(
    portal: _Portal, delays: list[float]
) -> None:
    portal.replies = [_Reply(429, headers={"Retry-After": "3600"})]
    with pytest.raises(SessionNotAvailableError, match="wait 3600 s"):
        client.download(portal.url)
    assert (portal.hits, delays) == (1, [])


def test_truncated_body_is_never_returned(portal: _Portal) -> None:
    portal.replies = [_Reply(truncated=True), _Reply()]
    assert client.download(portal.url) == _CSV
    assert portal.hits == 2


def test_unreachable_server(portal: _Portal, delays: list[float]) -> None:
    portal.server.shutdown()
    portal.server.server_close()
    with pytest.raises(SessionNotAvailableError, match="attempt 3 of 3"):
        client.download(portal.url)
    assert len(delays) == 2


@pytest.mark.parametrize(
    ("body", "message"),
    [(_HTML, "a web page"), (b"", "an empty file"), (b"\r\n", "empty")],
)
def test_unusable_body_is_refused_and_not_cached(
    portal: _Portal, body: bytes, message: str
) -> None:
    portal.replies = [_Reply(body=body), _Reply()]
    with pytest.raises(SessionNotAvailableError, match=message):
        client.download(portal.url)
    assert client.download(portal.url) == _CSV  # not stuck for 12 hours


def test_invalid_json_is_not_cached(portal: _Portal) -> None:
    portal.replies = [_Reply(body=b'{"a": '), _Reply(body=b'{"a": 1}')]
    with pytest.raises(SessionNotAvailableError, match="invalid JSON"):
        client.download_json(portal.url)
    assert client.download_json(portal.url) == {"a": 1}
    assert client.download_json(portal.url) == {"a": 1}
    assert portal.hits == 2


@pytest.mark.parametrize("body", [_HTML, b'{"a": '])
def test_bad_response_cached_by_an_older_version_is_replaced(
    portal: _Portal, body: bytes
) -> None:
    portal.replies = [_Reply(body=body), _Reply(body=b'{"a": 1}')]
    client._send(portal.url, None)  # stored without any check, as before
    assert client.download_json(portal.url) == {"a": 1}


def test_offline_mode_serves_the_cache_only(
    portal: _Portal, delays: list[float]
) -> None:
    client.download(portal.url)
    Cache.offline_mode(True)
    assert client.download(portal.url) == _CSV
    with pytest.raises(SessionNotAvailableError, match="Offline mode"):
        client.download(portal.url + "?other")
    with Cache.disabled(), pytest.raises(SessionNotAvailableError, match="Offline"):
        client.download(portal.url)
    assert (portal.hits, delays) == (1, [])
