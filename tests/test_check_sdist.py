"""``tools/check_sdist.py``: nothing internal in the archive that goes to PyPI."""

from __future__ import annotations

import importlib.util
import io
import sys
import tarfile
from pathlib import Path
from types import ModuleType

import pytest

_FILES = (
    "PKG-INFO",
    "LICENSE",
    "README.md",
    "CHANGELOG.md",
    "pyproject.toml",
    ".gitignore",
    "src/endurancepy/__init__.py",
    "src/endurancepy/py.typed",
    "src/endurancepy/alkamel/client.py",
)


@pytest.fixture(scope="module")
def tool() -> ModuleType:
    path = Path(__file__).parents[1] / "tools" / "check_sdist.py"
    spec = importlib.util.spec_from_file_location("check_sdist", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _archive(folder: Path, *files: str, name: str = "endurancepy-1.0.tar.gz") -> Path:
    path = folder / name
    with tarfile.open(path, "w:gz") as archive:
        for file in files:
            info = tarfile.TarInfo(f"endurancepy-1.0/{file}")
            info.size = 4
            archive.addfile(info, io.BytesIO(b"text"))
    return path


def test_the_package_alone_is_accepted(
    tool: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _archive(tmp_path, *_FILES)
    assert tool.problems(tmp_path) == []
    monkeypatch.setattr(sys, "argv", ["check_sdist.py", str(tmp_path)])
    assert tool.main() == 0


@pytest.mark.parametrize(
    "file",
    [
        "CLAUDE.md",
        "docs/analyse_fastf1.md",
        "tests/test_exports.py",
        ".claude/agents/race-analyst.md",
        "src/endurancepy/CLAUDE.md",
        "src/endurancepy/laps.csv",
        "src/other.py",
    ],
)
def test_any_other_file_is_refused(
    tool: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    file: str,
) -> None:
    _archive(tmp_path, *_FILES, file)
    monkeypatch.setattr(sys, "argv", ["check_sdist.py", str(tmp_path)])
    assert tool.main() == 1
    assert capsys.readouterr().err == f"unexpected file: {file}\n"


def test_a_missing_file_is_refused(tool: ModuleType, tmp_path: Path) -> None:
    _archive(tmp_path, *(name for name in _FILES if "typed" not in name))
    assert tool.problems(tmp_path) == ["missing file: src/endurancepy/py.typed"]


def test_one_archive_is_expected(tool: ModuleType, tmp_path: Path) -> None:
    assert "found 0" in tool.problems(tmp_path)[0]
    for name in ("a.tar.gz", "b.tar.gz"):
        _archive(tmp_path, *_FILES, name=name)
    assert "found 2" in tool.problems(tmp_path)[0]


@pytest.mark.parametrize("cut", [4, 100])
def test_a_damaged_archive_is_refused(
    tool: ModuleType, tmp_path: Path, cut: int
) -> None:
    path = _archive(tmp_path, *_FILES)
    path.write_bytes(path.read_bytes()[:-cut])
    assert "damaged archive" in tool.problems(tmp_path)[0]


def test_usage(tool: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["check_sdist.py"])
    assert tool.main() == 2
