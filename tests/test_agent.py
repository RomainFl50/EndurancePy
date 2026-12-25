"""The race-analyst agent only names functions and arguments that exist."""

from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path
from typing import Any

import pytest

import endurancepy as ep
from endurancepy import plotting
from endurancepy.core import Laps, Session, SessionResults

ROOT = Path(__file__).parents[1]
TEXT = (ROOT / ".claude/agents/race-analyst.md").read_text(encoding="utf-8")

# What each variable of the agent's snippets stands for.
OBJECTS: dict[str, Any] = {
    "ep": ep,
    "session": Session,
    "laps": Laps,
    "season": ep.Season,
}
BLOCKS = re.findall(r"```python\n(.*?)```", TEXT, re.DOTALL)
SPANS = re.findall(r"`([^`\n]+)`", re.sub(r"```.*?```", "", TEXT, flags=re.DOTALL))


def _resolve(node: ast.expr) -> Any:
    """Object behind a dotted name, or None when its root is not ours."""
    if isinstance(node, ast.Name):
        return OBJECTS.get(node.id)
    if isinstance(node, ast.Attribute):
        owner = _resolve(node.value)
        if owner is None or isinstance(owner, property):
            return None
        assert hasattr(owner, node.attr), f"{ast.unparse(node)} does not exist"
        return inspect.getattr_static(owner, node.attr)
    return None


def _check(code: str) -> int:
    """Check the names and calls of a snippet; return how many names were ours."""
    found = 0
    for node in ast.walk(ast.parse(code)):
        if isinstance(node, ast.Attribute):
            found += _resolve(node) is not None
        if isinstance(node, ast.Call):
            target = _resolve(node.func)
            if inspect.isfunction(target):
                # A method found on its class still expects `self`.
                assert isinstance(node.func, ast.Attribute)
                owner = _resolve(node.func.value)
                args = [None] * (len(node.args) + inspect.isclass(owner))
                kwargs = {k.arg: None for k in node.keywords if k.arg}
                try:
                    inspect.signature(target).bind(*args, **kwargs)
                except TypeError as error:
                    pytest.fail(f"{ast.unparse(node)}: {error}")
    return found


def _is_python(code: str) -> bool:
    try:
        ast.parse(code)
    except SyntaxError:
        return False
    return True


def test_the_code_blocks_match_the_api() -> None:
    assert BLOCKS
    assert all(_check(block) for block in BLOCKS)


def test_the_inline_code_matches_the_api() -> None:
    assert sum(_check(span) for span in SPANS if _is_python(span)) > 20


def test_the_names_written_without_their_object_exist() -> None:
    names = {name for span in SPANS for name in re.findall(r"\bpick_\w+", span)}
    assert names
    assert [n for n in names if not hasattr(Laps, n)] == []
    assert hasattr(SessionResults, "pick_classes")
    assert hasattr(ep.QualifyingOrder(), "issues")
    # Named alone in the advice on reading the data.
    bare = {"pit_stop_cost", "undercuts", "track_intervals"}
    assert bare <= set(SPANS)
    assert bare <= set(ep.__all__)
    assert any(name.startswith("plot_") for name in plotting.__all__)


def test_the_points_presets_exist() -> None:
    presets = re.findall(r'points="(\w+)"', TEXT)
    assert presets
    assert set(presets) <= set(ep.POINTS_PRESETS)


def test_the_documents_exist() -> None:
    documents = {span for span in SPANS if span.startswith("docs/")}
    assert documents
    assert [d for d in documents if not (ROOT / d).is_file()] == []


@pytest.mark.parametrize(
    "code", ["ep.pit_stop(session)", "season.load(lap=False)", "session.lap"]
)
def test_an_outdated_name_is_detected(code: str) -> None:
    with pytest.raises((AssertionError, pytest.fail.Exception)):
        _check(code)
