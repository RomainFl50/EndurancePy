"""Retries and rejected bodies, over real HTTP exchanges with a local server."""

from __future__ import annotations

import datetime as dt
import http.server
import json
import threading
import traceback
from collections.abc import Iterator
from dataclasses import dataclass, field
from email.utils import format_datetime
from pathlib import Path
from typing import Any

import pytest
import requests

import endurancepy as ep
from endurancepy import core
from endurancepy.alkamel import client, manifests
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
        self.manifest: bytes | None = None
        self.hits = 0
        self.paths: list[str] = []
        portal = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path == "/manifest" and portal.manifest is not None:
                    reply = _Reply(body=portal.manifest)
                else:
                    reply = portal.replies[min(portal.hits, len(portal.replies) - 1)]
                    portal.hits += 1
                portal.paths.append(self.path)
                self.send_response(reply.status, f"Sorry {self.path}")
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
    when = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=20)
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


# -- nothing private is shown --------------------------------------------------
_SECRET = "S3CR3T"
_PRIVATE = f"?token={_SECRET}&next=/a?b={_SECRET}#{_SECRET}"


def _all_that_is_shown(
    caplog: pytest.LogCaptureFixture, exc: BaseException | None = None
) -> str:
    """The message, the traceback with its causes, and the logs of the package."""
    trace = "".join(traceback.format_exception(exc)) if exc else ""
    logs = "".join(r.getMessage() for r in caplog.records if r.name == "endurancepy")
    return f"{exc} {exc!r} {trace} {logs}"


@pytest.mark.parametrize(
    "reply",
    [
        _Reply(404),
        _Reply(503),
        _Reply(302, headers={"Location": f"/login?token={_SECRET}"}),
        _Reply(body=_HTML),
        _Reply(body=b""),
        _Reply(truncated=True),
    ],
    ids=["refused", "transient", "redirect", "web page", "empty", "truncated"],
)
@pytest.mark.parametrize("read", [client.download, client.download_json])
def test_a_failed_request_hides_the_query(
    portal: _Portal, reply: _Reply, read: Any, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG", logger="endurancepy")
    portal.replies = [reply]
    with pytest.raises(SessionNotAvailableError) as error:
        read(portal.url + _PRIVATE)
    shown = _all_that_is_shown(caplog, error.value)
    assert _SECRET not in shown
    assert reply.status == 302 or portal.url in shown  # the rest is still there


def test_invalid_json_and_offline_mode_hide_the_query(
    portal: _Portal, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG", logger="endurancepy")
    portal.replies = [_Reply(body=b"[]")]
    with pytest.raises(SessionNotAvailableError) as error:
        client.download_json(portal.url + _PRIVATE)
    assert _SECRET not in _all_that_is_shown(caplog, error.value)
    Cache.offline_mode(True)
    with pytest.raises(SessionNotAvailableError, match="Offline mode") as error:
        client.download(portal.url + _PRIVATE)
    assert _SECRET not in _all_that_is_shown(caplog, error.value)


def test_the_cause_keeps_the_response(portal: _Portal) -> None:
    portal.replies = [_Reply(404)]
    with pytest.raises(SessionNotAvailableError) as error:
        client.download(portal.url)
    cause = error.value.__cause__
    assert isinstance(cause, requests.HTTPError)
    assert cause.response.status_code == 404


def test_a_successful_download_logs_no_query(
    portal: _Portal, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG", logger="endurancepy")
    assert client.download(portal.url + _PRIVATE) == _CSV
    shown = _all_that_is_shown(caplog)
    assert portal.url in shown and _SECRET not in shown


def test_an_unreachable_server_hides_the_query(
    portal: _Portal, caplog: pytest.LogCaptureFixture
) -> None:
    portal.server.shutdown()
    portal.server.server_close()
    with pytest.raises(SessionNotAvailableError) as error:
        client.download(portal.url + _PRIVATE)
    shown = _all_that_is_shown(caplog, error.value)
    assert _SECRET not in shown and "trying again" in shown
    cause = error.value.__cause__
    assert cause and isinstance(cause.__cause__, requests.ConnectionError)


@pytest.mark.parametrize(
    "url",
    [
        f"https://user:{_SECRET}@example.test/file.csv",
        f"https://{_SECRET}@example.test/file.csv",
        f"https://user:/{_SECRET}@example.test/file.csv",
        f"https://user:12#{_SECRET}@example.test/file.csv",
        f"https://user:{_SECRET}\u2100@example.test/file.csv",
        f"https://[{_SECRET}/file.csv",
        f"https://example.test:{_SECRET}/file.csv",
        f"ftp://user:{_SECRET}@example.test/file.csv",
        f"HTTPS://user:{_SECRET}@example.test/file.csv",
        f" https://user:{_SECRET}@example.test/file.csv",
        f"https:/example.test/file.csv?token={_SECRET}",
        f"https:example.test/file.csv?token={_SECRET}",
        f"h\tttps://example.test/file.csv?token={_SECRET}",
        f"\x01https://example.test/file.csv?token={_SECRET}",
        f"\u00a0https://example.test/file.csv?token={_SECRET}",
        f"\ufeffhttps://example.test/file.csv?token={_SECRET}",
        f"\u200b https://example.test/file.csv?token={_SECRET}",
        f'"https://example.test/file.csv?token={_SECRET}"',
        f"<https://example.test/file.csv?token={_SECRET}>",
        f"https ://example.test/file.csv?token={_SECRET}",
        f"https\u200b://example.test/file.csv?token={_SECRET}",
        f"https://example.test/file.csv?q=a {_SECRET}#b {_SECRET}",
    ],
)
def test_an_invalid_address_is_not_repeated(
    url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def unreachable(_: Any, request: requests.PreparedRequest, **__: Any) -> None:
        raise requests.ConnectionError(f"No route to {request.url} or {url}")

    # Two of these addresses are valid, for a server named "user".
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", unreachable)
    monkeypatch.setattr(client, "BACKOFF_SECONDS", 0.0)
    caplog.set_level("DEBUG", logger="endurancepy")
    session = ep.get_session(2024, "WEC", "Spa", "Race")
    sources = [url, Path(url)]  # the second is a likely mistake
    for read in (
        client.download,
        *[lambda _, s=s: session.load(source=s) for s in sources],
    ):
        with pytest.raises((SessionNotAvailableError, OSError)) as error:
            read(url)
        assert _SECRET not in _all_that_is_shown(caplog, error.value)


def test_an_ignored_document_is_named_without_its_private_parts(
    caplog: pytest.LogCaptureFixture,
) -> None:
    nodes = [
        {"url": f"https://user:{_SECRET}@example.test/a.csv?token={_SECRET}"},
        {"url": f"http://example.test/folder/b.csv?token={_SECRET}"},
        {"url": f"https://user:{_SECRET}\u2100@example.test/c.csv"},
        {"url": "folder/d.csv"},
    ]
    found = list(manifests.document_urls(nodes, "https://example.test", ".csv"))
    assert found == ["https://example.test/folder/d.csv"]
    shown = _all_that_is_shown(caplog)
    assert _SECRET not in shown and "folder/b.csv" in shown


@pytest.mark.parametrize(
    "name",
    [
        "C://races/laps.csv",
        "race:1.csv",
        "https:results.csv",
        "HTTP: Race #1.csv",
        "HTTPS: Results/2024.csv",
        "./https:/laps.csv",
        r"\\server\share\laps.csv",
    ],
)
def test_a_file_is_read_whatever_its_name(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "read_bytes", lambda _: b"local")
    assert core.Session._read_source(name) == b"local"
    assert core.Session._read_source(Path(name)) == b"local"


@pytest.mark.parametrize(
    "text",
    [
        f"https//example.test/file.csv?token={_SECRET}",
        f"https//example.test/file.csv#{_SECRET}",
        f"example.test/file.csv?token={_SECRET}",
        f"//example.test/file.csv?a=b&token={_SECRET}",
        f"user:{_SECRET}@example.test/file.csv",
        f"u:{_SECRET}@example.test/file.csv",
        f"{_SECRET}@example.test/file.csv",
        f"example.test/file.csv?{_SECRET}",
        f"user:{_SECRET}@example.test/",
        f"user:{_SECRET}@example.test",
        f"file.csv?{_SECRET}",
        f"example.test/file.csv#access_token={_SECRET}",
    ],
)
def test_an_address_without_its_start_is_not_repeated(text: str) -> None:
    with pytest.raises(OSError) as error:
        core.Session._read_source(text)
    assert _SECRET not in "".join(traceback.format_exception(error.value))


@pytest.mark.parametrize("name", ["laps #1.csv", "http/laps.csv", "a@b.csv", "a?b.csv"])
def test_a_missing_file_is_named(tmp_path: Path, name: str) -> None:
    with pytest.raises(OSError) as error:
        core.Session._read_source(tmp_path / name)
    assert Path(name).name in str(error.value)


def test_query_in_an_existing_directory_is_ambiguous(tmp_path: Path) -> None:
    # Even a single-letter key can carry a private value.
    path = tmp_path / "a?b=c.csv"
    with pytest.raises(OSError) as error:
        core.Session._read_source(path)
    assert "b=c.csv" not in str(error.value)
    assert "b=c.csv" not in str(error.value.filename)


def test_the_whole_address_is_still_requested(portal: _Portal) -> None:
    client.download(portal.url + f"?token={_SECRET}")
    assert portal.paths == [f"/file?token={_SECRET}"]


def _manifest(files: list[str]) -> bytes:
    children = [{"url": path} for path in files]
    return json.dumps({"folders": [{"children": children}]}).encode()


def _serve_manifest(
    portal: _Portal,
    mock_manifests: Any,
    monkeypatch: pytest.MonkeyPatch,
    season_id: str,
) -> None:
    # Keep settings and the season index synthetic, but cache the changing
    # season manifest over HTTP just like the classification itself.
    download_json = client.download_json
    mock_manifests([], seasons=(season_id,))
    settings = client.download_json

    def local_json(url: str, **kwargs: Any) -> dict[str, Any]:
        if url.endswith(f"/{season_id}.json"):
            return download_json(portal.url.replace("/file", "/manifest"))
        return settings(url, **kwargs)

    monkeypatch.setattr(client, "download_json", local_json)


@pytest.mark.parametrize("estimated", [False, True])
def test_revised_classification_in_usage_guide(
    portal: _Portal,
    mock_manifests: Any,
    monkeypatch: pytest.MonkeyPatch,
    estimated: bool,
) -> None:
    """Replace a classification at its original URL, keeping the old snapshot."""
    season_id = "08_2018-2019"
    base = f"Results/{season_id}/04_LE MANS/267_FIA WEC/201906151500_Race"
    paths = [
        f"{base}/23_Analysis_Race.CSV",
        base.replace("04_LE MANS", "02_LE MANS").replace("20190615", "20180616")
        + "/23_Analysis_Race.CSV",
        base.replace("04_LE MANS", "05_TEST") + "/23_Analysis_Race.CSV",
    ]
    classification = f"{base}/05_Classification_Race.CSV"
    _serve_manifest(portal, mock_manifests, monkeypatch, season_id)
    local_json = client.download_json
    initial_manifest = _manifest(paths if estimated else [*paths, classification])
    portal.manifest = initial_manifest
    laps = (Path(__file__).parent / "fixtures" / "analysis_sample.csv").read_bytes()
    download = client.download

    def local_file(url: str) -> bytes:
        assert season_id in url
        if "Analysis" in url:
            return laps
        assert "Classification" in url
        return download(portal.url)

    monkeypatch.setattr(client, "download", local_file)
    header = b"POSITION;NUMBER;CLASS;STATUS;LAPS\n"
    portal.replies = [
        _Reply(body=header + b"1;8;LMP1;Classified;5\n2;7;LMP1;Classified;5\n"),
        _Reply(body=header + b"1;7;LMP1;Classified;5\n2;8;LMP1;Classified;5\n"),
    ]
    if estimated:
        portal.replies.pop(0)
    guide = (Path(__file__).parents[1] / "docs" / "usage.md").read_text(encoding="utf8")
    before, during = guide.split("### A race in progress", 1)
    initial = before.rsplit("```python\n", 1)[1].split("```", 1)[0]
    section = during.split("### Local files", 1)[0]
    refresh, calendar, offline = [
        block.split("```", 1)[0] for block in section.split("```python\n")[1:]
    ]
    scope = {"ep": ep}
    exec(initial, scope)
    assert scope["weekend"]["RoundNumber"] == 4
    original = scope["session"]
    season = ep.get_season(2018, "WEC", season=season_id)
    season.load(laps=False)
    if estimated:
        assert original.results["Status"].isna().all()
        assert not season.races()
        portal.manifest = _manifest([*paths, classification])
    else:
        assert season.races()[4].results.iloc[0]["CarNumber"] == "8"
    initial_hits = 0 if estimated else 1
    assert portal.hits == initial_hits

    exec(refresh, scope)
    exec(calendar, scope)
    assert portal.hits == initial_hits + 2
    assert scope["fresh"].results.iloc[0]["CarNumber"] == "7"
    assert scope["updated"].races()[4].results.iloc[0]["CarNumber"] == "7"
    # Round 3 has no files at all, so the archive cannot flag it as missing.
    assert scope["missing"] == [2, 5]

    monkeypatch.setattr(
        client, "download_json", lambda *a, **kw: pytest.fail("discovery")
    )
    monkeypatch.setattr(client, "download", lambda *a, **kw: pytest.fail("download"))
    exec(offline, scope)
    assert not Cache.is_offline()
    for session in (original, scope["saved"]):
        if estimated:
            assert session.results["Status"].isna().all()
        else:
            assert session.results.iloc[0]["CarNumber"] == "8"
    Cache.offline_mode(True)
    saved_manifest = local_json(f"https://example.test/{season_id}.json")
    assert saved_manifest == json.loads(initial_manifest)
    if estimated:
        with pytest.raises(SessionNotAvailableError, match="Offline mode"):
            download(portal.url)
    else:
        assert season.races()[4].results.iloc[0]["CarNumber"] == "8"
        assert download(portal.url) == portal.replies[0].body
    assert portal.hits == initial_hits + 2


@pytest.mark.parametrize("numbered", [False, True])
def test_second_start_published_after_first_was_cached(
    portal: _Portal,
    mock_manifests: Any,
    monkeypatch: pytest.MonkeyPatch,
    numbered: bool,
) -> None:
    """Follow the double-header instructions with an out-of-date manifest."""
    season = "08_2018-2019"
    _serve_manifest(portal, mock_manifests, monkeypatch, season)
    names = ["Race 1", "Race 2"] if numbered else ["Race", "Race"]
    folders = [f"201906{day}1500_{name}" for day, name in enumerate(names, 15)]
    paths = [
        f"Results/{season}/04_TEST/267_FIA WEC/{folder}/23_Analysis_Race.CSV"
        for folder in folders
    ]
    portal.manifest = _manifest(paths[:1])
    sample = (Path(__file__).parent / "fixtures" / "analysis_sample.csv").read_bytes()
    header, *rows = sample.splitlines()
    complete = False

    def laps(url: str) -> bytes:
        car = b"7;" if "20190615" in url else b"8;"
        selected = [row for row in rows if row.startswith(car)]
        return b"\n".join([header, *(selected if complete else selected[:1])])

    monkeypatch.setattr(client, "download", laps)
    weekend = ep.get_event(2019, "WEC", 4, season=season)
    original = weekend.get_session(names[0])
    original.load()
    assert original.cars == ["7"]
    assert len(original.laps) == 1

    complete = True
    portal.manifest = _manifest(paths)
    assert weekend.get_sessions()["Session"].tolist() == names[:1]
    with Cache.disabled():
        assert weekend.get_sessions()["Session"].tolist() == names
        if not numbered:
            with pytest.raises(SessionNotAvailableError, match="ambiguous") as error:
                weekend.get_race().load()
            assert all(folder in str(error.value) for folder in folders)
        keys = names if numbered else folders
        for key, car in zip(keys, ["7", "8"], strict=True):
            fresh = weekend.get_session(key)
            fresh.load()
            assert fresh.cars == [car]
            assert len(fresh.laps) > 1

        portal.manifest = _manifest(paths[:1])
        with pytest.raises(SessionNotAvailableError):
            weekend.get_session(keys[1]).load()
        portal.manifest = _manifest(paths)

    Cache.offline_mode(True)
    assert weekend.get_sessions()["Session"].tolist() == names[:1]
    monkeypatch.setattr(client, "download", lambda url: pytest.fail("download"))
    saved = weekend.get_session(names[0])
    saved.load()
    assert saved.cars == original.cars == ["7"]
    assert len(saved.laps) == len(original.laps) == 1
