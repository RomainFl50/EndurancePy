"""The maintainers' measure of a 24-hour race, on a small invented one."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

import endurancepy as ep
from endurancepy.alkamel import client
from endurancepy.exceptions import SessionNotAvailableError
from invented_race import SMALL_FIELD, race_files

_TOOL = Path(__file__).parents[1] / "tools" / "check_performance.py"
_FILES = race_files(field=SMALL_FIELD, hours=2.0)


@pytest.fixture
def tool(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_performance", _TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "LAPS", len(ep.read_analysis(_FILES.analysis)))
    return module


def test_a_race_is_read_again_from_its_downloads(
    tool: ModuleType, tmp_path: Path, publish: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("plotly")
    publish(*_FILES)
    given, asked = client.download, []

    def download(url: str) -> bytes:
        asked.append((url, ep.Cache.is_offline()))
        return given(url)

    monkeypatch.setattr(client, "download", download)
    first = tool.measure(tmp_path)
    second = tool.measure(tmp_path)  # the parsed tables of the first are not used
    assert len(asked) == 6
    assert all(offline for _, offline in asked)
    for figures in (first, second):
        assert figures.keys() == tool.LIMITS.keys()
        assert figures["load (s)"] > 0 and figures["report (s)"] > 0
        assert 20 < figures["memory (MB)"] < 5000
        assert 1 < figures["report size (MB)"] < 10


@pytest.mark.parametrize("missing", ["laps", "classification"])
def test_an_incomplete_race_is_refused(
    tool: ModuleType, tmp_path: Path, publish: Any, missing: str
) -> None:
    if missing == "laps":
        tool.LAPS += 1
        publish(*_FILES)
    else:
        publish(_FILES.analysis)
    with pytest.raises(SessionNotAvailableError, match="not complete"):
        tool.measure(tmp_path)


def test_a_new_process_does_not_download(tool: ModuleType, tmp_path: Path) -> None:
    with pytest.raises(subprocess.CalledProcessError):
        tool._new_process(tmp_path)


def test_the_figures_of_a_new_process_are_its_last_line(
    tool: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def run(command: list[str], **options: Any) -> Any:
        assert command[1:] == [str(_TOOL), "--once", str(tmp_path)]
        return subprocess.CompletedProcess(command, 0, 'a note\n{"load (s)": 2.5}\n')

    monkeypatch.setattr(subprocess, "run", run)
    assert tool._new_process(tmp_path) == {"load (s)": 2.5}


@pytest.mark.parametrize("name", [None, "load (s)", "memory (MB)"])
def test_the_highest_figure_counts(
    tool: ModuleType,
    publish: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str | None,
) -> None:
    publish(*_FILES)
    low = dict.fromkeys(tool.LIMITS, 1.0)
    runs = iter([low, {**low, **({name: 1000.0} if name else {})}, low])
    folders = []

    def measured(folder: Path) -> dict[str, float]:
        folders.append(folder)
        return next(runs)

    monkeypatch.setattr(tool, "_new_process", measured)
    assert tool.main([]) == (1 if name else 0)
    assert capsys.readouterr().out.count("TOO HIGH") == (1 if name else 0)
    assert len(folders) == 3 and not folders[0].exists()
