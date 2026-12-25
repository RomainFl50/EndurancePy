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
from endurancepy.results import from_laps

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
    laps = _multiclass(["GF", "FCY", "GF", "GF", "SF", "SC", None])
    layout = plotting.add_track_status(go.Figure(), laps).layout
    assert [(s.x0, s.x1) for s in layout.shapes] == [(1.5, 2.5), (4.5, 6.5)]
    assert [a.text for a in layout.annotations] == ["FCY", "Safety car"]
    assert [s.fillcolor for s in layout.shapes] == ["#F1C40F", "#E67E22"]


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


# =============================================================================
# Second review
# =============================================================================
def _imsa_round(*rows: tuple[str, int, int]) -> pd.DataFrame:
    frame = pd.DataFrame(
        rows, columns=["Driver", "PositionInClass", "QualifyingPositionInClass"]
    )
    return frame.assign(Class="GTP")


def test_imsa_ties_compare_finishes_then_who_was_first() -> None:
    # 2024 GTP drivers after Indianapolis: 706 points each, Campbell 16th.
    campbell, herta = "Matt Campbell", "Colton Herta"
    rounds = [
        _imsa_round((campbell, 1, 3), (herta, 3, 5)),
        _imsa_round((campbell, 3, 5), (herta, 1, 3)),
    ]
    table = ep.compute_standings(
        rounds, points="imsa_2024", by="Driver", per_class=True
    )
    assert table["Driver"].tolist() == [campbell, herta]
    assert table["Points"].nunique() == 1

    seconds = [
        _imsa_round(("A", 3, 9), ("B", 2, 9)),
        _imsa_round(("A", 4, 9), ("B", 5, 9)),
    ]
    table = ep.compute_standings(
        seconds, points="imsa_2024", by="Driver", per_class=True
    )
    assert table["Driver"].tolist() == ["B", "A"] and table["Points"].nunique() == 1


def test_manufacturers_can_count_their_best_car_only() -> None:
    race = pd.DataFrame(
        {
            "Manufacturer": ["Toyota", "Ferrari", "Ferrari", "Porsche"],
            "Position": [1, 2, 3, 4],
            "GridPosition": [2, 3, 1, 4],
        }
    )
    by_car = ep.compute_standings([race], points="wec_2024", by="Manufacturer")
    assert by_car["Points"].tolist() == [34, 25, 12]  # Ferrari: 18 + 15 + pole
    title = ep.compute_standings(
        [race, race], points="wec_2024", by="Manufacturer", best_only=True
    )
    assert title["Manufacturer"].tolist() == ["Toyota", "Ferrari", "Porsche"]
    assert title["Points"].tolist() == [50, 38, 24]  # Ferrari: 18 + pole
    assert title["Events"].tolist() == [2, 2, 2]


def test_best_only_counts_each_bonus_of_an_entrant_once() -> None:
    race = pd.DataFrame(
        {
            "Manufacturer": ["A", "A", "A", "B", "B", None],
            "Class": ["P", "P", "P", "P", "GT", "GT"],
            "PositionInClass": [1, 3, 4, 2, 1, 2],
            "Status": ["Classified", "Classified", "Retired", "Classified", *[""] * 2],
            "QualifyingPositionInClass": [3, 2, 1, 4, 2, 1],
            "BestLapTime": pd.to_timedelta([99, 90, 95, 91, 100, 101], unit="s"),
        }
    )

    def points(scheme: ep.PointsScheme) -> dict[tuple[str, str], float]:
        table = ep.compute_standings(
            [race], points=scheme, by="Manufacturer", per_class=True, best_only=True
        )
        return table.set_index(["Class", "Manufacturer"])["Points"].to_dict()

    # The pole of the retired car and the fastest lap of the third both count. A
    # bonus stays in its class, and an entry without a manufacturer earns nothing.
    assert points(ep.PointsScheme([25, 18], pole_bonus=1, fastest_lap_bonus=2)) == {
        ("P", "A"): 28,
        ("P", "B"): 18,
        ("GT", "B"): 27,
    }
    # Qualifying points: the best car of each, not the sum.
    scheme = ep.PointsScheme([100, 80, 60, 40], qualifying_fraction=0.1)
    assert points(scheme) == {("P", "A"): 110, ("P", "B"): 84, ("GT", "B"): 108}


@pytest.mark.parametrize("per_class", [False, True])
def test_best_only_skips_a_round_without_any_entrant(per_class: bool) -> None:
    race = pd.DataFrame(
        {"Manufacturer": ["A"], "Class": ["P"], "Position": [1], "PositionInClass": [1]}
    )
    table = ep.compute_standings(
        [race.assign(Manufacturer=None), race],
        points="wec_2024",
        by="Manufacturer",
        per_class=per_class,
        best_only=True,
    )
    assert table["Points"].tolist() == [25] and table["Events"].tolist() == [1]


_ELMS = "Results/08_2013/02_IMOLA/18_European Le Mans Series/201305181600_Race"


def _elms_2013(*files: str) -> dict[str, discovery.ResultFile]:
    page = "".join(f'"{_ELMS}/{file}"' for file in files)
    return discovery.resolve_session_files(
        discovery.index_page(page), event="Imola", session="Race"
    )


def test_complete_file_wins_over_hourly_ones() -> None:
    files = _elms_2013(
        "01_Hour 1/05_Classification_Race_Hour 1.CSV",
        "02_Hour 2/05_Classification_Race_Hour 2.CSV",
        "03_Race/05_Classification_Race_Race.CSV",
        "03_Race/23_Analysis_Race.CSV",
    )
    assert files["classification"].filename == "05_Classification_Race_Race.CSV"


@pytest.mark.parametrize("folder", ["03_Race/23_Analysis_Race", "3/23_Analysis_Hour 3"])
def test_intermediate_classification_is_never_final(
    folder: str, caplog: pytest.LogCaptureFixture
) -> None:
    files = _elms_2013("02_Hour 2/05_Classification_Race_Hour 2.CSV", f"{folder}.CSV")
    assert list(files) == ["analysis"]
    assert "intermediate classification" in caplog.text


def test_length_of_a_race_with_a_complete_file_is_unknown(mock_manifests: Any) -> None:
    files = ("02_Hour 2/05_Classification_Hour 2.CSV", "03_Race/23_Analysis_Race.CSV")
    mock_manifests([f"{_ELMS}/{file}" for file in files], seasons=("08_2013",))
    sessions = ep.get_event(2013, "ELMS", "Imola").get_sessions()
    assert sessions["Duration"].isna().all()


_MARKED = b"""NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;LAP_IMPROVEMENT
1;1;1:41;1:41;2
1;2;1:40;3:21;0
2;1;1:39;1:39;0
2;2;1:38;3:17;0
"""


def test_car_without_a_valid_lap_has_no_best_lap() -> None:
    laps = read_analysis(_MARKED)
    session = ep.get_session(2022, "ASLMS", "Yas Marina", "Qualifying GT")
    results = from_laps(laps, session=session).set_index("CarNumber")
    assert results["Position"].tolist() == [1, pd.NA]
    assert results.loc["1", "BestLapTime"] == pd.Timedelta(seconds=101)
    assert pd.isna(results.loc["2", "BestLapTime"])

    fastest = laps.pick_fastest()
    assert fastest is not None and fastest["LapTime"] == pd.Timedelta(seconds=101)
    assert laps.pick_cars("2").pick_fastest() is None
    raw = laps.pick_cars("2").pick_fastest(only_by_time=True)
    assert raw is not None and raw["LapTime"] == pd.Timedelta(seconds=98)


def test_fastest_laps_chart_leaves_out_cars_without_one() -> None:
    pytest.importorskip("plotly")
    fig = plotting.plot_fastest_laps(read_analysis(_MARKED))
    assert [car for trace in fig.data for car in trace.y] == ["1"]


@pytest.mark.parametrize("blank", [True, False])
def test_source_without_markers_uses_raw_times(blank: bool) -> None:
    lines = _MARKED.decode().splitlines()
    if blank:
        lines[1:] = [line[:-1] for line in lines[1:]]
    else:
        lines = [line.rsplit(";", 1)[0] for line in lines]
    laps = read_analysis("\n".join(lines).encode())
    assert laps["IsPersonalBest"].isna().all()
    fastest = laps.pick_cars("2").pick_fastest()
    assert fastest is not None and fastest["LapTime"] == pd.Timedelta(seconds=98)
    assert from_laps(laps).set_index("CarNumber").loc[
        "2", "BestLapTime"
    ] == pd.Timedelta(seconds=98)


def test_analysis_with_a_header_only() -> None:
    laps = read_analysis(b"NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED\n")
    assert laps.empty and laps["IsAccurate"].dtype == "boolean"


def test_blank_crossing_column_is_treated_as_absent() -> None:
    laps = read_analysis(
        b"NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;CROSSING_FINISH_LINE_IN_PIT;PIT_TIME\n"
        b"1;1;2:00;2:00;;0:30\n1;2;2:00;4:00;;\n1;3;3:00;7:00;;1:00\n1;4;2:00;9:00;;\n"
    )
    stops = ep.pit_stops(laps)
    assert stops["Lap"].tolist() == [2]
    assert stops["PitTime"].tolist() == [pd.Timedelta(minutes=1)]
    assert laps["Stint"].tolist() == [1, 1, 2, 2]
