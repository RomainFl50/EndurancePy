"""The published list of the guaranteed API is the one of the code."""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

import endurancepy as ep
from endurancepy import _cli, exceptions, exports, plotting, reporting
from endurancepy.core import Laps

ROOT = Path(__file__).parents[1]


@pytest.fixture(scope="module")
def tool() -> ModuleType:
    path = ROOT / "tools" / "public_api.py"
    spec = importlib.util.spec_from_file_location("public_api", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_published_list_is_up_to_date(tool: ModuleType) -> None:
    """A failure means that the public API has changed.

    A removal, a rename or another default breaks the code of the users: read
    docs/stability.md first. If the change is intended, write the list again with
    ``python tools/public_api.py`` and add it to the changelog.
    """
    assert tool.PAGE.read_text(encoding="utf-8") == tool.render()


def _with_option(parser: Any = _cli._parser) -> Any:
    main, race = parser()
    race.add_argument("--invented")
    return main, race


def _pit_stops(source: Any, *, settle: int = 3) -> None: ...


@pytest.mark.parametrize(
    ("target", "name", "value"),
    [
        (ep, "pit_stops", _pit_stops),
        (ep, "__all__", ep.__all__[1:]),
        (ep, "POINTS_PRESETS", {}),
        (plotting, "__all__", plotting.__all__[1:]),
        (Laps, "pick_cars", lambda self, cars: self),
        (Laps, "pick_invented", lambda self: self),
        (ep.Season, "races", property(lambda self: {})),
        (exceptions, "ParsingError", ValueError),
        (exports, "_SCHEMAS", {**exports._SCHEMAS, "laps": {"Time": "string"}}),
        (reporting, "_SECTIONS", {"results": "Results"}),
        (_cli, "_parser", _with_option),
    ],
)
def test_a_change_of_the_api_changes_the_list(
    tool: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    target: Any,
    name: str,
    value: Any,
) -> None:
    before = tool.render()
    monkeypatch.setattr(target, name, value, raising=False)
    assert tool.render() != before


def test_the_storage_methods_of_the_cache_are_not_promised(tool: ModuleType) -> None:
    text = tool.render()
    assert "Cache.enable_cache(cache_dir)" in text
    for name in ("requests_session", "save_dataframe", "forget_response"):
        assert hasattr(ep.Cache, name)
        assert name not in text


def test_every_guaranteed_table_is_in_the_list(tool: ModuleType) -> None:
    text = tool.render()
    for kind in exports._SCHEMAS:
        assert f"\n### {kind}\n" in text


def test_the_command_is_parsed_as_before() -> None:
    parser, race = _cli._parser()
    assert isinstance(parser, argparse.ArgumentParser)
    assert race.prog == "endurancepy report"


def test_the_removed_names_are_gone() -> None:
    assert importlib.util.find_spec("endurancepy.alkamel.timecards") is None
    session = ep.get_session(2025, "WEC", "Spa", "Race")
    with pytest.raises(TypeError, match="messages"):
        session.load(messages=False)  # type: ignore[call-arg]
