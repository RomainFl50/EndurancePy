"""The race report command, with the same synthetic archive as the examples."""

from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

import endurancepy as ep
from endurancepy import reporting
from endurancepy._cli import main
from endurancepy.alkamel import client
from endurancepy.core import Session
from endurancepy.reporting._page import DATA_NOTICE, UNOFFICIAL
from report_page import Page

RACE = ["report", "2024", "wec", "Lac d'Été"]
CSV = (Path(__file__).parent / "fixtures/analysis_sample.csv").read_bytes()
DOWNLOAD = client.download


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ENDURANCEPY_CACHE", str(tmp_path / "default"))
    for name in ("download_json", "download"):
        monkeypatch.setattr(client, name, Mock(side_effect=AssertionError(name)))


@pytest.fixture
def archive(mock_manifests, monkeypatch):
    pytest.importorskip("plotly.graph_objects")
    mock_manifests(
        [
            f"Results/{season}/{event}/267_FIA WEC/202406011200_{label}/{kind}.CSV"
            for season, event, label, kind in [
                ("13_2024", "01_Lac d'Été", "Race", "Analysis"),
                ("13_2024", "02_Lac Vert", "Race 1", "Analysis"),
                ("13_2024", "02_Lac Vert", "Race 2", "Analysis"),
                ("13_2024", "03_Col", "Practice", "Analysis"),
                ("13_2024", "04_Port", "Race", "Notes"),
                ("08_2018-2019", "01_Lac d'Été", "Race 2", "Analysis"),
            ]
        ],
        seasons=("13_2024", "08_2018-2019"),
    )
    monkeypatch.setattr(client, "download", lambda url: CSV)


def test_default_report(archive, tmp_path, capsys):
    assert main(RACE) == 0
    path = tmp_path / "2024-WEC-Lac-d-Été-Race.html"
    streams = capsys.readouterr()
    assert streams.out.splitlines() == [str(path), f"{DATA_NOTICE} {UNOFFICIAL}"]
    assert "Loading" in streams.err
    assert "Plotly.newPlot" in path.read_text(encoding="utf-8")
    assert list((tmp_path / "default").rglob("*.parquet"))


def test_explicit_options(archive, tmp_path, capsys):
    path = tmp_path / "résumé.htm"
    path.touch()
    args = [
        "report",
        "2019",
        "WEC",
        "Lac d'Été",
        "Race 2",
        "--season",
        "08_2018-2019",
        "--cache",
        str(tmp_path),
        "-o",
        path.name,
        "--overwrite",
        "--sections",
        "results",
        "pace",
    ]
    assert main(args) == 0
    assert capsys.readouterr().out.splitlines()[0] == str(path)
    assert Page(path.read_text(encoding="utf-8")).sections == ["results", "pace"]
    assert ep.Cache.get_cache_info()[0] == tmp_path


def test_default_stays_in_current_folder(archive, tmp_path, capsys):
    assert main([*RACE[:3], "../Lac:d?Été*\\"]) == 0
    assert Path(capsys.readouterr().out.splitlines()[0]) == (
        tmp_path / "2024-WEC-Lac-d-Été-Race.html"
    )


@pytest.mark.parametrize(
    "args, message",
    [
        ([], "report"),
        (["report", "abc", "WEC", "Col"], "invalid int"),
        (["report", "2024", "XYZ", "Col"], "Unknown series"),
        ([*RACE, "Practice"], "only covers races"),
        ([*RACE, "--sections", "speed"], "results, story, gaps, strategy, stops, pace"),
        ([*RACE, "--output", "file.csv"], ".html"),
    ],
)
def test_usage_before_download(args, message, capsys):
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 2
    streams = capsys.readouterr()
    assert not streams.out and message in streams.err


def failure(args, capsys, message):
    assert main(args) == 1
    streams = capsys.readouterr()
    assert not streams.out and message in streams.err
    assert "Traceback" not in streams.err


def test_refusals_before_download(capsys, monkeypatch):
    Path("old.html").write_bytes(b"keep")
    failure([*RACE, "-o", "old.html"], capsys, "--overwrite")
    assert Path("old.html").read_bytes() == b"keep"
    failure([*RACE, "-o", "missing/a.html"], capsys, "Output folder")
    failure([*RACE, "--cache", "missing"], capsys, "Cache directory")
    failure(["report", "2024", "imsa", "Col"], capsys, "report(session")
    monkeypatch.setitem(sys.modules, "plotly.graph_objects", None)
    failure(RACE, capsys, 'pip install "endurancepy[interactive]"')


@pytest.mark.parametrize(
    "event, message",
    [
        ("Moon", "No event matches 'Moon'. Available events: \"01_Lac d'Été\""),
        (
            "Lac",
            "Event 'Lac' is ambiguous. Choose one of: \"01_Lac d'Été\", '02_Lac Vert'",
        ),
        ("Vert", "Session 'Race' is ambiguous. Choose one of: 'Race 1', 'Race 2'"),
        ("Col", "Race unavailable: No matching result files"),
        ("Port", "Race unavailable: no laps or classification"),
    ],
)
def test_discovery_errors(archive, event, message, capsys):
    failure([*RACE[:3], event], capsys, message)
    assert not list(Path.cwd().glob("*.html"))


def test_network_failure(archive, monkeypatch, capsys):
    monkeypatch.setattr(client, "MAX_ATTEMPTS", 1)
    monkeypatch.setattr(requests.Session, "request", Mock(side_effect=requests.Timeout))
    monkeypatch.setattr(client, "download", DOWNLOAD)
    failure(RACE, capsys, "connection")


def test_write_and_interrupt(archive, monkeypatch, capsys):
    monkeypatch.setattr(
        Path, "write_bytes", Mock(side_effect=PermissionError("denied"))
    )
    failure(RACE, capsys, "Cannot write")
    monkeypatch.setattr(Session, "load", Mock(side_effect=KeyboardInterrupt))
    failure(RACE, capsys, "Interrupted")


def test_unexpected_error_is_visible(archive, monkeypatch):
    monkeypatch.setattr(reporting, "_build", Mock(side_effect=ValueError("bug")))
    with pytest.raises(ValueError, match="bug"):
        main(RACE)


@pytest.mark.parametrize("encoding", ["cp1252", "cp850"])
def test_legacy_console(archive, monkeypatch, encoding):
    out, err = (io.TextIOWrapper(io.BytesIO(), encoding=encoding) for _ in range(2))
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    assert main([*RACE, "-o", "été雪.html"]) == 0
    assert main([*RACE[:3], "été雪", "-o", "été雪.html"]) == 1
    for stream in (out, err):
        stream.seek(0)
        assert "été" in stream.read()
    assert Path("été雪.html").is_file()


def test_module_entry_point():
    run = subprocess.run(
        [sys.executable, "-m", "endurancepy", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert run.stdout.strip() == f"endurancepy {ep.__version__}"
