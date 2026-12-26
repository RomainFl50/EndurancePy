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
from endurancepy._cli import _filename, main
from endurancepy.alkamel import client
from endurancepy.core import Session
from endurancepy.exceptions import DataNotLoadedError, ParsingError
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
            f"Results/{season}/{event}/267_FIA WEC/"
            f"{season[-4:]}06011200_{label}/{kind}.CSV"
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
    assert "Loading" in streams.err and "01_Lac d'Été" in streams.err
    assert "13_2024" in streams.err and "2024-06-01" in streams.err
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
        "--season",
        "08_2018-2019",
        "--cache",
        str(tmp_path),
        "-o",
        path.name,
        "--session",
        "Race 2",
        "--overwrite",
        "--sections",
        "results, story",
        "--sections",
        "pace",
    ]
    assert main(args) == 0
    assert capsys.readouterr().out.splitlines()[0] == str(path)
    assert Page(path.read_text(encoding="utf-8")).sections == [
        "results",
        "story",
        "pace",
    ]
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
        (["report", "abc", "WEC", "Col"], "YEAR"),
        (["report", "10000", "WEC", "Col"], "YEAR"),
        (["report", "2024", "WEC", " "], "EVENT"),
        (["report", "2024", "XYZ", "Col"], "Unknown series"),
        ([*RACE, "Race 2"], "Race 2"),
        ([*RACE, "--session", "Practice"], "--session"),
        ([*RACE, "--season", "08_2018-2019"], "2024"),
        ([*RACE, "--sections", "results,,pace"], "sections"),
        *[
            ([*RACE, flag, ""], flag)
            for flag in ("-o", "--cache", "--session", "--season", "--sections")
        ],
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
    if args:
        assert "usage: endurancepy report " in streams.err
        assert "IMSA" not in streams.err and "report()" not in streams.err


def failure(args, capsys, message):
    assert main(args) == 1
    streams = capsys.readouterr()
    assert not streams.out and message in streams.err
    assert "Traceback" not in streams.err
    return streams.err


def test_refusals_before_download(capsys, monkeypatch):
    Path("old.html").write_bytes(b"keep")
    failure([*RACE, "-o", "old.html"], capsys, "--overwrite")
    assert Path("old.html").read_bytes() == b"keep"
    failure([*RACE, "-o", "missing/a.html"], capsys, "Output folder")
    Path("folder.html").mkdir()
    failure([*RACE, "-o", "folder.html", "--overwrite"], capsys, "directory")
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


@pytest.mark.parametrize(
    "cause, message",
    [
        (requests.Timeout(), "Check your connection"),
        (requests.ConnectionError(), "Check your connection"),
        (requests.exceptions.SSLError("bad certificate"), "bad certificate"),
        (requests.RequestException("protocol problem"), "protocol problem"),
    ],
)
def test_network_failure(archive, monkeypatch, capsys, cause, message):
    monkeypatch.setattr(client, "MAX_ATTEMPTS", 1)
    monkeypatch.setattr(requests.Session, "request", Mock(side_effect=cause))
    monkeypatch.setattr(client, "download", DOWNLOAD)
    error = failure(RACE, capsys, message)
    if message != "Check your connection":
        assert "Check your connection" not in error


def test_write_and_interrupt(archive, monkeypatch, capsys):
    monkeypatch.setattr(
        Path, "write_bytes", Mock(side_effect=PermissionError("denied"))
    )
    failure(RACE, capsys, "Cannot write")
    monkeypatch.setattr(Session, "load", Mock(side_effect=KeyboardInterrupt))
    failure(RACE, capsys, "Interrupted")


@pytest.mark.parametrize("error", [ValueError("bug"), DataNotLoadedError("bug")])
def test_unexpected_error_is_visible(archive, monkeypatch, error):
    monkeypatch.setattr(reporting, "_build", Mock(side_effect=error))
    with pytest.raises(type(error), match="bug"):
        main(RACE)


def test_unexpected_load_error_is_visible(archive, monkeypatch):
    monkeypatch.setattr(Session, "load", Mock(side_effect=ValueError("bug")))
    with pytest.raises(ValueError, match="bug"):
        main(RACE)


def test_io_errors_are_attributed_to_the_right_step(archive, monkeypatch, capsys):
    monkeypatch.setattr(Session, "load", Mock(side_effect=OSError("read failed")))
    assert "Cannot write" not in failure(RACE, capsys, "Cannot load")
    denied = Mock(side_effect=PermissionError("access denied"))
    monkeypatch.setattr(ep.Cache, "enable_cache", denied)
    failure([*RACE, "--cache", "unreadable"], capsys, "Cannot use cache")
    monkeypatch.setattr(Path, "is_dir", denied)
    failure(RACE, capsys, "Cannot check output")


@pytest.mark.parametrize(
    "csv, message",
    [
        (b"NUMBER;LAP_NUMBER\n1;\x00", "NUL"),
        (b"NUMBER\n1;2", "Extra CSV field"),
        (b'NUMBER\n"1', "Invalid CSV"),
        (b"NUMBER;LAP_NUMBER;TEAM\n1;1;A\n1;1;B", "Conflicting duplicate"),
    ],
)
def test_malformed_data(archive, monkeypatch, capsys, csv, message):
    monkeypatch.setattr(client, "download", lambda url: csv)
    failure(RACE, capsys, message)
    with pytest.raises(ValueError) as error:
        ep.read_analysis(csv)
    assert isinstance(error.value, ParsingError)


def test_unusable_laps(archive, monkeypatch, capsys):
    monkeypatch.setattr(client, "download", lambda url: b"NUMBER;LAP_NUMBER\n1;0")
    assert "<Session" not in failure(RACE, capsys, "no usable")


def test_output_name():
    assert _filename(2024, ep.Series.WEC, "E\u0301té दिल्ली", "Race").name == (
        "2024-WEC-Été-दिल्ली-Race.html"
    )
    long = "雪" * 100
    assert _filename(2024, ep.Series.WEC, long, long).stem == (
        f"2024-WEC-{'雪' * 26}-{'雪' * 26}"
    )


def test_round_and_options_before_positionals(archive, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    args = ["report", "--sections", "results", "2024", "WEC", "1"]
    assert main([*args, "-o", "~/round.html"]) == 0
    page = Page((tmp_path / "round.html").read_text(encoding="utf-8"))
    assert page.headings[0][1] == "Round 1"
    assert page.sections == ["results"]


def test_superseason_and_cache(archive, mock_manifests, capsys, monkeypatch):
    mock_manifests(
        ["Results/09_2019-2020/01_Blue Lake/01_WEC/202009151200_Race/Analysis.CSV"],
        seasons=("09_2019-2020",),
    )
    err = failure(["report", "2020", "WEC", "Blue"], capsys, "use 2019")
    assert "09_2019-2020" in err and "--season" in err
    args = ["report", "2019", "WEC", "Blue", "--sections", "results"]
    for _ in range(2):
        assert main([*args, "-o", "blue.html", "--overwrite"]) == 0
        err = capsys.readouterr().err
        assert all(word in err for word in ("Blue Lake", "09_2019-2020", "2020-09-15"))
        html = Path("blue.html").read_text(encoding="utf-8")
        assert "2020 (WEC)" in html and "World Endurance Championship 2020" in html
        monkeypatch.setattr(client, "download_json", Mock(side_effect=AssertionError))


def test_repeated_event_warning(archive, mock_manifests, capsys):
    mock_manifests(
        [
            f"Results/13_2024/0{i}_Lake/01_WEC/20240{i}151200_Race/Analysis.CSV"
            for i in (1, 2)
        ],
        seasons=("13_2024",),
    )
    assert main(["report", "2024", "WEC", "Lake", "--sections", "results"]) == 0
    err = capsys.readouterr().err
    assert "Using the last one" in err and ".py:" not in err
    assert "02_Lake" in err and "2024-02-15" in err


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
    failed = subprocess.run(
        [sys.executable, "-m", "endurancepy", "report", "2024", "IMSA", "Col"],
        capture_output=True,
        text=True,
    )
    assert failed.returncode == 1 and "automatic discovery" in failed.stderr
