"""Defects found by an independent review of the hardening work."""

from __future__ import annotations

import io
import itertools
import sqlite3
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import requests
from urllib3 import HTTPResponse

import endurancepy as ep
from endurancepy import plotting
from endurancepy.alkamel import client, discovery
from endurancepy.alkamel.analysis import read_analysis
from endurancepy.cache import Cache

_DATABASE = "endurancepy_http_cache.sqlite"
_URL = "https://files.example.test/file.json"


@pytest.fixture
def cache_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "cache"
    directory.mkdir()
    Cache.enable_cache(directory)
    return directory


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Statuses still to answer; every request takes the first one."""
    statuses: list[int] = []

    def send(
        self: Any, request: requests.PreparedRequest, **kwargs: Any
    ) -> requests.Response:
        response = requests.Response()
        response.status_code = statuses.pop(0)
        response.raw = HTTPResponse(io.BytesIO(b"{}"), preload_content=False)
        response.request = request
        response.url = str(request.url)
        return response

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    return statuses


# -- 1: recovery only touches the database that failed ------------------------
@pytest.mark.parametrize("deep_clear", [True, False])
def test_only_the_database_is_deleted(cache_dir: Path, deep_clear: bool) -> None:
    kept = [cache_dir / f"endurancepy_http_cache{s}" for s in (".backup", "2.sqlite")]
    for file in kept:
        file.write_bytes(b"keep")
    (cache_dir / _DATABASE).write_bytes(b"broken" * 500)
    (cache_dir / f"{_DATABASE}-journal").write_bytes(b"old")
    if deep_clear:
        Cache.clear_cache(deep=True)
        assert not (cache_dir / _DATABASE).exists()
    else:
        Cache.requests_session()
    assert not (cache_dir / f"{_DATABASE}-journal").exists()
    assert [file.read_bytes() for file in kept] == [b"keep", b"keep"]


def _fail_with(error: sqlite3.Error) -> Any:
    def fail(*args: object, **kwargs: object) -> None:
        raise error

    return fail


_MALFORMED = sqlite3.DatabaseError("database disk image is malformed")


def test_recovery_acts_on_the_session_that_failed(
    cache_dir: Path, tmp_path: Path, sent: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    old = Cache.requests_session()
    other = tmp_path / "other"
    other.mkdir()
    Cache.enable_cache(other)
    current = Cache.requests_session()
    monkeypatch.setattr(old.cache, "get_response", _fail_with(_MALFORMED))  # type: ignore[attr-defined]
    sent.append(200)
    assert old.get(_URL).status_code == 200
    assert (other / _DATABASE).is_file()
    assert Cache.requests_session() is current
    assert not (cache_dir / _DATABASE).exists()


def test_recovery_spares_the_session_that_replaced_it(
    cache_dir: Path, sent: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    old = Cache.requests_session()
    Cache.enable_cache(cache_dir)
    current = Cache.requests_session()
    monkeypatch.setattr(old.cache, "get_response", _fail_with(_MALFORMED))  # type: ignore[attr-defined]
    sent.append(200)
    old.get(_URL)
    assert (cache_dir / _DATABASE).is_file()
    assert Cache.requests_session() is current


# -- 2: a failed cache write never repeats the request ------------------------
@pytest.mark.parametrize("payload", [None, {"url": "mock"}])
@pytest.mark.parametrize("method", ["get_response", "save_response"])
def test_storage_failure_sends_once(
    cache_dir: Path,
    sent: list[int],
    monkeypatch: pytest.MonkeyPatch,
    payload: dict[str, str] | None,
    method: str,
) -> None:
    session = Cache.requests_session()
    locked = _fail_with(sqlite3.OperationalError("database is locked"))
    monkeypatch.setattr(session.cache, method, locked)  # type: ignore[attr-defined]
    sent.extend([200, 503, 200, 503])
    assert client.download_json(_URL, payload=payload) == {}
    assert sent == [503, 200, 503]


# -- 6 and 12: parsed entries -------------------------------------------------
def test_reader_keeps_an_entry_repaired_meanwhile(
    cache_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = Cache.save_metadata("r", {"a": 1})
    assert path is not None
    path.write_text("{")
    read = Path.read_text

    def repaired_meanwhile(self: Path, *args: Any, **kwargs: Any) -> str:
        text = read(self, *args, **kwargs)
        Cache.save_metadata("r", {"repaired": True})
        return text

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", repaired_meanwhile)
        assert Cache.load_metadata("r") is None
    assert Cache.load_metadata("r") == {"repaired": True}


def test_similar_keys_are_distinct_entries(cache_dir: Path) -> None:
    keys = ["TEST", "test", "a//b", "a/b", "/a/b", "A/b", "x" * 300, "X" * 300]
    for key in keys:
        Cache.save_metadata(key, {"key": key})
    assert [Cache.load_metadata(key) for key in keys] == [{"key": k} for k in keys]


# -- 7: offline mode applies to sessions obtained earlier ---------------------
@pytest.mark.parametrize("cached", [True, False])
def test_offline_mode_covers_a_retained_session(
    cache_dir: Path, sent: list[int], cached: bool
) -> None:
    if not cached:
        Cache.set_disabled()
    session = Cache.requests_session()
    sent.extend([200, 200])
    session.get(_URL)
    Cache.offline_mode(True)
    if cached:
        assert session.get(_URL).status_code == 200  # from the cache
        assert session.get(f"{_URL}?other").status_code == 504
    else:
        with pytest.raises(requests.ConnectionError, match="Offline"):
            session.get(_URL)
    assert len(sent) == 1
    Cache.offline_mode(False)
    session.get(f"{_URL}?other")
    assert not sent


# -- 4: a lap is green only if the lap before it is known to be ---------------
def _one_car() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "CarNumber": "1",
            "Driver": ["A", None, "A", "A", "A", "A"],
            "Class": "X",
            "Stint": 1.0,
            "LapNumber": [1.0, 2, 3, 4, 5, 6],
            "LapTime": pd.to_timedelta([101, 200, 170, 100, 101, 103], unit="s"),
            "TrackStatus": ["GF", "FCY", "GF", "GF", "GF", "GF"],
        }
    )


@pytest.mark.parametrize("dropped", [[], [2], [1, 2], [1]])
def test_green_only_does_not_depend_on_a_prior_filter(dropped: list[int]) -> None:
    laps = _one_car()
    laps = laps[~laps["LapNumber"].isin(dropped)]
    stint = ep.stint_summary(laps, green_only=True).iloc[0]
    assert stint["Degradation"] == pytest.approx(1.5)
    assert stint["BestLap"] == pd.Timedelta(seconds=100)
    driver = ep.driver_summary(laps, green_only=True).iloc[0]
    assert driver["Consistency"] == pytest.approx(np.std([100, 101, 103], ddof=1))


def test_green_only_uses_laps_without_a_driver_as_evidence() -> None:
    laps = _one_car().assign(TrackStatus="GF")
    driver = ep.driver_summary(laps, green_only=True).iloc[0]
    assert driver["MedianLap"] == pd.Timedelta(seconds=102)  # laps 3 to 6


# -- 5: the leader's own flag decides -----------------------------------------
def _multiclass(leader_flags: list[str | None]) -> pd.DataFrame:
    """One leader, and three slower cars that saw green at the same time."""
    rows = []
    for car in range(4):
        for lap, flag in enumerate(leader_flags, 1):
            rows.append(
                {
                    "CarNumber": str(car),
                    "LapNumber": float(lap),
                    "LapTime": pd.Timedelta(seconds=100 + car),
                    "Time": pd.Timedelta(seconds=(100 + car) * lap),
                    "TrackStatus": flag if car == 0 else "GF",
                }
            )
    return pd.DataFrame(rows).sample(frac=1, random_state=1)


def test_short_neutralisations_of_the_leader_are_shown() -> None:
    go = pytest.importorskip("plotly.graph_objects")
    laps = _multiclass(["GF", "FCY", "GF", "GF", "SF", "SF", None])
    layout = plotting.add_track_status(go.Figure(), laps).layout
    assert [(s.x0, s.x1) for s in layout.shapes] == [(1.5, 2.5), (4.5, 6.5)]
    assert [a.text for a in layout.annotations] == ["FCY", "Slow zone"]


# -- 8 and 9: charts ----------------------------------------------------------
def test_single_lap_stints_stay_visible_in_a_large_field() -> None:
    pytest.importorskip("plotly")
    rows = [
        {"CarNumber": str(car), "LapNumber": float(lap), "Stint": float(stint)}
        for car in range(60)
        for lap, stint in enumerate([1, 1, 2, 3, 3], 1)
    ]
    laps = pd.DataFrame(rows).assign(LapTime=pd.Timedelta(seconds=100))
    fig = plotting.plot_stint_pace(laps)
    assert len(fig.data) == 60
    for trace in fig.data:
        assert trace.mode == "lines+markers"
        shown = [x for x, size in zip(trace.x, trace.marker.size, strict=True) if size]
        assert shown == [1.0]  # the only lap of stint 2


def test_pit_stop_without_a_lap_number_is_skipped() -> None:
    pytest.importorskip("plotly")
    laps = read_analysis(
        b"NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;CROSSING_FINISH_LINE_IN_PIT;PIT_TIME\n"
        b"1;1;2:00;2:00;B;\n1;2;3:00;5:00;;1:00\n1;;2:00;7:00;B;\n"
    )
    (trace,) = plotting.plot_pit_stops(laps).data
    assert list(trace.x) == [1]
    assert list(trace.customdata) == ["1:00.000"]


def test_stint_lap_counts_untimed_laps() -> None:
    pytest.importorskip("plotly")
    laps = read_analysis(
        b"NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED\n1;1;;2:00\n1;2;2:00;4:00\n1;3;2:00;6:00\n"
    )
    assert list(plotting.plot_stint_pace(laps).data[0].x) == [2, 3]


# -- 10, 11 and 13 ------------------------------------------------------------
@pytest.mark.parametrize(
    "second",
    [
        1,
        1.0,
        np.int64(1),
        np.float32(1),
        "1s",
        pd.Timedelta("1s"),
        np.timedelta64(1, "s"),
    ],
)
def test_bare_numbers_are_seconds(second: Any) -> None:
    laps = pd.DataFrame(
        [
            {"CarNumber": c, "LapNumber": n, "Class": "X", "Time": n * 100 + gap}
            for (c, gap), n in itertools.product((("1", 0.0), ("2", 0.9)), range(1, 5))
        ]
    )
    laps["Time"] = pd.to_timedelta(laps["Time"], unit="s")
    laps["LapTime"] = pd.to_timedelta([100, 100, 100, 101.5] * 2, unit="s")
    assert len(ep.battles(laps, within=second)) == 1
    lost = ep.time_lost(laps, threshold=second)["TimeLost"]
    assert (lost == pd.Timedelta(seconds=1.5)).all()


def test_championship_folder_is_chosen_for_each_event() -> None:
    page = "".join(
        f'"Results/06_2016/{event}/201606181500_{session}/23_Analysis.CSV"'
        for event, session in (
            ("01_SILVERSTONE/124_FIA WEC", "Race"),
            ("01_SILVERSTONE/125_24 Heures du Mans", "Parade"),
            ("03_LE MANS/126_24 Heures du Mans", "Race"),
        )
    )
    records = discovery.index_page(page)
    events = discovery.build_events(records, series_keyword="WEC")
    assert [(e.round, e.sessions) for e in events] == [(1, ("Race",)), (3, ("Race",))]
    files = discovery.resolve_session_files(
        records, event="Le Mans", session="Race", series_keyword="WEC"
    )
    assert files["analysis"].series == "126_24 Heures du Mans"


def test_season_scores_the_differently_named_championship(
    mock_manifests: Any, monkeypatch: pytest.MonkeyPatch, cache_dir: Path
) -> None:
    fixture = Path(__file__).parent / "fixtures" / "classification_race_sample.csv"
    monkeypatch.setattr(client, "download", lambda url: fixture.read_bytes())
    path = "Results/06_2016/{}/201606181500_Race/05_Classification.CSV"
    mock_manifests(
        [
            path.format("01_SILVERSTONE/124_FIA WEC"),
            path.format("03_LE MANS/126_24 Heures du Mans"),
        ],
        seasons=("06_2016",),
    )
    season = ep.get_season(2016, "WEC")
    season.load(laps=False)
    assert list(season.races()) == [1, 3]


def test_zero_lap_time_is_not_a_pace_reference() -> None:
    laps = pd.DataFrame(
        {
            "Class": "X",
            "CarNumber": ["1", "2"],
            "Driver": ["A", "B"],
            "LapTime": pd.to_timedelta([0, 105], unit="s"),
        }
    )
    table = ep.driver_pace(laps, min_laps=1)
    assert table["Driver"].tolist() == ["B"]
    assert table["MeanGapPercent"].tolist() == [0.0]
    assert ep.driver_pace(laps.iloc[:1], min_laps=1).empty
