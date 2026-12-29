"""The maintainers' measure of a 24-hour race, on a small invented one."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

import endurancepy as ep
from invented_race import SMALL_FIELD, race_files

_TOOL = Path(__file__).parents[1] / "tools" / "check_performance.py"


@pytest.fixture
def tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_performance", _TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("_cache_dir", "_offline", "_http_session"):
        monkeypatch.setattr(ep.Cache, name, getattr(ep.Cache, name))
    return tmp_path


def test_a_race_is_measured(tool: ModuleType, cache: Path, publish: Any) -> None:
    pytest.importorskip("plotly")
    publish(*race_files(field=SMALL_FIELD, hours=2.0))
    figures = tool.measure(cache)
    assert figures.keys() == tool.LIMITS.keys()
    assert all(value > 0 for value in figures.values())
    assert 20 < figures["memory (MB)"] < 5000
    assert 1 < figures["report size (MB)"] < 10
    assert not list(cache.glob("*.html"))


@pytest.mark.parametrize("name", [None, "load (s)", "memory (MB)"])
def test_the_highest_figure_counts(
    tool: ModuleType,
    cache: Path,
    publish: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str | None,
) -> None:
    publish(*race_files(field=SMALL_FIELD, hours=2.0))
    low = dict.fromkeys(tool.LIMITS, 1.0)
    runs = iter([low, {**low, **({name: 1000.0} if name else {})}, low])
    monkeypatch.setattr(tool, "_new_process", lambda folder: next(runs))
    assert tool.main([str(cache)]) == (1 if name else 0)
    assert capsys.readouterr().out.count("TOO HIGH") == (1 if name else 0)


def test_a_folder_of_the_repository_is_refused(tool: ModuleType) -> None:
    with pytest.raises(SystemExit, match="Git"):
        tool.main([str(Path(__file__).parent / "somewhere")])
