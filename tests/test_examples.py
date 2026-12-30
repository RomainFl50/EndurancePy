"""Run the (network-style) examples offline by faking the download layer.

The examples use the real ``Session.load(season=...)`` workflow; here the HTTP
download is monkeypatched to return synthetic fixtures, so the examples are
exercised in CI without network access and without bundling Al Kamel data.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.cache import Cache
from endurancepy.core import Laps, Session

_EXAMPLES = Path(__file__).parents[1] / "examples"
_FIXTURES = Path(__file__).parent / "fixtures"
_ANALYSIS = (_FIXTURES / "analysis_sample.csv").read_bytes()
_WEATHER = (_FIXTURES / "weather_sample.csv").read_bytes()

# A synthetic season index listing the Spa race's Analysis and Weather files.
_BASE = "Results/08_2018-2019/07_SPA FRANCORCHAMPS/267_FIA WEC/201905041330_Race/Hour 6"
_PATHS = [
    f"{_BASE}/{name}"
    for name in ("23_Analysis_Race_Hour 6.CSV", "26_Weather_Race_Hour 6.CSV")
]


def _fake_download(url: str) -> bytes:
    if "Analysis" in url:
        return _ANALYSIS
    if "Weather" in url:
        return _WEATHER
    raise AssertionError(f"unexpected download: {url}")


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _EXAMPLES / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mock_manifests: Any
) -> Session:
    mock_manifests(_PATHS)
    monkeypatch.setattr("endurancepy.alkamel.client.download", _fake_download)
    Cache.enable_cache(tmp_path)
    loaded = ep.get_session(2019, "WEC", "Spa", "Race")
    loaded.load(season="08_2018-2019")
    return loaded


@pytest.mark.parametrize(
    "name",
    [
        "quickstart",
        "lap_analysis",
        "schedule_example",
        "standings_example",
        "plot_pace_by_class",
        "plot_lap_evolution",
        "plot_strategy",
        "plot_race_trace",
        "quickstart.ipynb",
        "test_plan_0_4_0.ipynb",
    ],
)
def test_example_files_stay_private(
    name: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mock_manifests: Any,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home = tmp_path / "private home"
    project = home / "EndurancePy"
    project.mkdir(parents=True)
    monkeypatch.chdir(project)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv("ENDURANCEPY_CACHE", raising=False)
    monkeypatch.setattr(ep, "set_log_level", lambda *args: None)
    monkeypatch.setattr("endurancepy.alkamel.client.download", _fake_download)
    events = [
        "01_SILVERSTONE",
        "02_FUJI",
        "03_SHANGHAI",
        "04_LE MANS",
        "07_SPA FRANCORCHAMPS",
    ]
    paths = [
        path.replace("07_SPA FRANCORCHAMPS", event)
        for path in _PATHS
        for event in events
    ]
    mock_manifests(paths)

    if name.endswith(".ipynb"):
        cells = json.loads((_EXAMPLES / name).read_text(encoding="utf8"))["cells"]
        setup = next(c for c in cells if c["cell_type"] == "code")
        exec("".join(setup["source"]), {})
        ep.get_session(2019, "WEC", "Spa", "Race").load(season="08_2018-2019")
    else:
        if name == "schedule_example":
            mock_manifests(
                [p.replace("08_2018-2019", "09_2019-2020") for p in paths],
                seasons=("09_2019-2020",),
            )
        if name.startswith("plot_"):
            pytest.importorskip(
                "plotly"
                if name in ("plot_strategy", "plot_race_trace")
                else "matplotlib"
            )
        script = _load(name)
        script.main()
        if name.startswith("plot_"):
            first = Path(capsys.readouterr().out.strip().removeprefix("Saved "))
            assert first.parent.parent == home / ".endurancepy" / "examples"
            assert first.stat().st_size > 0
            first.write_bytes(b"keep me")
            script.main()
            second = Path(capsys.readouterr().out.strip().removeprefix("Saved "))
            assert second.parent.parent == first.parent.parent
            assert second.stat().st_size > 0
            assert second != first and first.read_bytes() == b"keep me"

    assert not list(project.iterdir())
    assert list((home / ".cache" / "endurancepy").rglob("*.parquet"))


@pytest.mark.parametrize("configured", [False, True])
def test_quickstart_respects_private_cache(
    configured: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mock_manifests: Any,
) -> None:
    project = tmp_path / "checkout"
    project.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(ep, "set_log_level", lambda *args: None)
    monkeypatch.setattr("endurancepy.alkamel.client.download", _fake_download)
    mock_manifests(_PATHS)
    env_cache = tmp_path / "environment cache"
    monkeypatch.setenv("ENDURANCEPY_CACHE", str(env_cache))
    expected = env_cache
    if configured:
        expected = tmp_path / "notebook cache"
        expected.mkdir()
        Cache.enable_cache(expected)

    _load("quickstart").main()
    assert list(expected.rglob("*.parquet"))
    assert not list(project.iterdir())
    assert not (tmp_path / ".cache" / "endurancepy").exists()
    if configured:
        assert not env_cache.exists()


def test_notebooks_are_clean() -> None:
    notebooks = list(_EXAMPLES.glob("*.ipynb"))
    assert notebooks
    for path in notebooks:
        cells = json.loads(path.read_text(encoding="utf8"))["cells"]
        introduction = "".join(cells[0]["source"])
        assert "Jupyter" in introduction and "Git" in introduction, path
        for cell in cells:
            if cell["cell_type"] == "code":
                assert cell["outputs"] == [] and cell["execution_count"] is None, path


def test_examples_import() -> None:
    # Importing exercises top-level code of every example (incl. network-only ones)
    for name in ("quickstart", "schedule_example", "lap_analysis"):
        _load(name)


def test_quickstart(session: Session, capsys: pytest.CaptureFixture[str]) -> None:
    _load("quickstart").summarise(session)
    assert "Fastest lap" in capsys.readouterr().out


def test_lap_analysis(session: Session, capsys: pytest.CaptureFixture[str]) -> None:
    laps = _load("lap_analysis").analyse(session)
    assert len(laps) == 11
    out = capsys.readouterr().out
    assert "Stints" in out and "Classification" in out


def test_standings_example(
    session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    standings = _load("standings_example").compute([session.results, session.results])
    assert len(standings) == 3
    assert "Overall standings" in capsys.readouterr().out


def test_plot_pace_by_class(session: Session, tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    output = _load("plot_pace_by_class").plot(session, str(tmp_path / "pace.png"))
    assert output == tmp_path / "pace.png"
    assert output.exists() and output.stat().st_size > 0


def test_plot_pace_by_class_without_track_status(
    session: Session, tmp_path: Path
) -> None:
    # Older seasons have no per-lap flag column; the plot must still render
    # (fall back to all non-pit laps) instead of coming out empty.
    pytest.importorskip("matplotlib")
    session.laps["TrackStatus"] = pd.NA
    output = _load("plot_pace_by_class").plot(session, tmp_path / "pace_noflag.png")
    assert output.exists() and output.stat().st_size > 0


def test_plot_lap_evolution(session: Session, tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    output = _load("plot_lap_evolution").plot(session, tmp_path / "evo.png")
    assert output == tmp_path / "evo.png"
    assert output.exists() and output.stat().st_size > 0


def test_plot_strategy(session: Session, tmp_path: Path) -> None:
    pytest.importorskip("plotly")
    output = _load("plot_strategy").plot(session, tmp_path / "strategy.html")
    assert output == tmp_path / "strategy.html"
    assert output.exists() and output.stat().st_size > 0


def test_plot_race_trace(session: Session, tmp_path: Path) -> None:
    pytest.importorskip("plotly")
    output = _load("plot_race_trace").plot(session, tmp_path / "trace.html")
    assert output == tmp_path / "trace.html"
    assert output.exists() and output.stat().st_size > 0


def test_season_example(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mock_manifests: Any
) -> None:
    project = tmp_path / "checkout"
    project.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("ENDURANCEPY_CACHE", raising=False)
    paths = [
        f"Results/13_2024/{event}/267_FIA WEC/202406011200_{label}/Classification.CSV"
        for event, pole in [
            ("01_LOSAIL", "Hyperpole LMGT3"),
            ("02_LE MANS", "Hyperpole"),
        ]
        for label in ("Race", pole)
    ]
    mock_manifests(paths, seasons=("13_2024",))

    def download(url: str) -> bytes:
        guest = "LE%20MANS" in url or "LE MANS" in url
        numbers = ["9", "2", "1"] if guest else ["1", "2"]
        rows = [f"{i};{num};LMGT3;Classified;1" for i, num in enumerate(numbers, 1)]
        return ("POSITION;NUMBER;CLASS;STATUS;LAPS\n" + "\n".join(rows)).encode()

    monkeypatch.setattr("endurancepy.alkamel.client.download", download)
    table = _load("season_example").lmgt3()
    assert table.CarNumber.tolist() == ["2", "1"]
    assert table.Points.tolist() == [78, 75]
    assert not list(project.iterdir())


@pytest.mark.parametrize(
    "flags, selected, message",
    [
        (["SC", "FCY", None, "GF", None], [], "no green"),
        (["SC", "FCY", None, None, None], [], "no green"),
        ([None, " ", None, None, None], [100, 107, 108, 104], "unknown"),
        ([None, None, None, None, "GF"], [104], "green"),
        (["GF", "GF", "GF", "GF", None], [100, 107, 108], "green"),
        (["GF", None, "SC", "GF", "FCY"], [100], "green"),
    ],
)
@pytest.mark.parametrize(
    "example", ["quickstart", "plot_pace_by_class", "plot_lap_evolution"]
)
def test_example_pace_selection(
    example, flags, selected, message, monkeypatch, capsys, tmp_path
):
    # The fourth lap is a pit lap. Only the last lap belongs to the rival.
    laps = Laps(
        {
            "CarNumber": ["007"] * 4 + ["7"],
            "Class": ["HYPERCAR"] * 5,
            "Stint": [1] * 5,
            "LapNumber": [1, 2, 3, 4, 1],
            "LapTime": pd.to_timedelta([100, 107, 108, 90, 104], unit="s"),
            "TrackStatus": pd.array(flags, dtype="string"),
            "PitInTime": [pd.NaT] * 3 + [pd.Timedelta(seconds=90), pd.NaT],
            "PitOutTime": [pd.NaT] * 5,
        }
    )
    session = SimpleNamespace(laps=laps, cars=["007", "7"])
    if example == "quickstart":
        notebook = json.loads(
            (_EXAMPLES / "quickstart.ipynb").read_text(encoding="utf8")
        )
        cell = next(
            c
            for c in notebook["cells"]
            if c["id"] == "938c804e27f84196a10c8828c723f798"
        )
        scope = {"ep": ep, "session": session, "laps": laps}
        exec("".join(cell["source"]), scope)
        expected = [t for t in selected if t != 104]
        assert scope["car"]["LapTime"].dt.total_seconds().tolist() == expected
        if not expected or message == "unknown":
            assert (
                message if expected else "no green"
            ) in capsys.readouterr().out.lower()
        return

    pytest.importorskip("matplotlib")
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure

    figures = []
    boxes = []
    original = Axes.boxplot

    def capture(self, data, **kwargs):
        boxes.extend(value for group in data for value in group)
        return original(self, data, **kwargs)

    monkeypatch.setattr(Axes, "boxplot", capture)
    monkeypatch.setattr(Figure, "savefig", lambda self, *a, **kw: figures.append(self))
    _load(example).plot(session, tmp_path / "plot.png")
    axis = figures[0].axes[0]
    if example == "plot_pace_by_class":
        assert boxes == [t for t in selected if t != 108]
    else:
        assert [t for line in axis.lines for t in line.get_ydata()] == selected
    subtitles = {
        "green": "Green at the line",
        "no green": "No green flag recorded for non-pit laps",
        "unknown": "Flags unknown, showing non-pit laps",
    }
    assert axis.get_title().splitlines()[-1] == subtitles[message]
