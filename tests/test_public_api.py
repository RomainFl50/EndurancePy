"""The published list of the guaranteed API is the one of the code."""

from __future__ import annotations

import argparse
import dataclasses
import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy import _cli, cache, core, exceptions, exports, plotting, reporting
from endurancepy.core import Laps, Session
from invented_race import load, small_race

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


def _check_release(tool: ModuleType) -> None:
    """Regenerating the current reference must not erase a previous guarantee."""
    release = json.loads(tool.BASELINE.read_text(encoding="utf-8"))
    current = tool.contract()
    missing = set(release["guarantees"]) - set(current["guarantees"])
    assert not missing, sorted(missing)
    for name, old in release["calls"].items():
        assert name in current["calls"], name
        new = current["calls"][name]
        assert [p for p in new if p in old] == old, name
        for param in new:
            if param not in old:
                assert "=" in param or param.startswith("VAR_"), (name, param)


def test_compatible_with_last_release(tool: ModuleType) -> None:
    _check_release(tool)


def test_optional_extension(tool: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    def report(session, path, *, sections=None, cars=None, overwrite=False) -> Path: ...

    monkeypatch.setattr(ep, "report", report)
    monkeypatch.setitem(exports._SCHEMAS["laps"], "Extra", "string")
    _check_release(tool)


def test_changed_column_breaks_release(
    tool: ModuleType, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setitem(exports._SCHEMAS["laps"], "Time", "string")
    with pytest.raises(AssertionError, match="laps.Time"):
        _check_release(tool)


def test_removed_export_breaks_release(
    tool: ModuleType, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(ep, "__all__", [n for n in ep.__all__ if n != "report"])
    with pytest.raises(AssertionError, match="report"):
        _check_release(tool)


@pytest.mark.parametrize(
    "replacement",
    [
        lambda path, session, *, sections=None, overwrite=False: None,
        lambda session, path, *, sections=None, overwrite=True: None,
        lambda session, path, *, sections=None, overwrite=False, cars: None,
        lambda session, cars, path, *, sections=None, overwrite=False: None,
        lambda session, path, *, overwrite=False: None,
    ],
)
def test_breaking_signature(tool, monkeypatch, replacement) -> None:
    monkeypatch.setitem(replacement.__annotations__, "return", "Path")
    monkeypatch.setattr(ep, "report", replacement)
    with pytest.raises(AssertionError, match="report"):
        _check_release(tool)


def test_changed_return_type(tool, monkeypatch) -> None:
    def report(session, path, *, sections=None, overwrite=False) -> str: ...

    monkeypatch.setattr(ep, "report", report)
    with pytest.raises(AssertionError, match="report"):
        _check_release(tool)


_PARSER = _cli._parser


def _command(option: str | None = None, **changes: Any) -> Any:
    """The parser of the command with a new option, or with a changed one."""

    def parser() -> tuple[argparse.ArgumentParser, argparse.ArgumentParser]:
        main, race = _PARSER()
        if option is None:
            race.add_argument("--invented")
        for action in race._actions:
            if option in (action.dest, *action.option_strings):
                vars(action).update(changes)
        return main, race

    return parser


@dataclasses.dataclass(frozen=True)
class _OtherDefault(ep.PointsScheme):
    round_multipliers: Any = dataclasses.field(default_factory=lambda: {"Spa": 2})


class _OtherError(exceptions.EndurancePyError, ValueError):
    pass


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
        (exceptions, "ParsingError", _OtherError),
        (Laps, "QUICKLAP_THRESHOLD", 2.0),
        (Laps, "pick_invented", staticmethod(lambda laps: laps)),
        (ep.Cache, "enable_cache", vars(ep.Cache)["enable_cache"].__func__),
        (ep.PointsScheme, "__dataclass_fields__", _OtherDefault.__dataclass_fields__),
        (cache, "CACHE_ENV_VAR", "OTHER"),
        (exports, "_SCHEMAS", {**exports._SCHEMAS, "laps": {"Time": "string"}}),
        (reporting, "_SECTIONS", {"results": "Results"}),
        (_cli, "_parser", _command()),
        (_cli, "_parser", _command("--overwrite", nargs=None)),
        (_cli, "_parser", _command("--overwrite", default=True)),
        (_cli, "_parser", _command("--output", required=True)),
        (_cli, "_parser", _command("--session", choices=["Race"])),
        (_cli, "_parser", _command("event", nargs="?")),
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


@pytest.mark.parametrize("value", [ep.Season, ep.pit_stops, 42, (1, 2)])
def test_every_exported_name_is_in_the_list(
    tool: ModuleType, monkeypatch: pytest.MonkeyPatch, value: Any
) -> None:
    monkeypatch.setattr(ep, "INVENTED", value, raising=False)
    monkeypatch.setattr(ep, "__all__", [*ep.__all__, "INVENTED"])
    text = tool.render()
    for module in (ep, core, plotting):
        for name in module.__all__:
            assert re.search(rf"(^|### |`){name}\b", text, re.M), name


@pytest.fixture(scope="module")
def race() -> Session:
    crossings = {
        car: [(lap * pace, "GF") for lap in range(1, 9)]
        for car, pace in (("1", 100.0), ("2", 101.0))
    }
    order = ["1;1;GT;Classified;8;800", "2;2;GT;Classified;8;808"]
    return load(small_race(crossings, order=order), weather_source=None)


def _use(argument: str, value: str, race: Session, folder: Path) -> Any:
    """Call the function with this value of the argument."""
    call, option = argument.rstrip("=)").split("(")
    chosen = {option: value}
    if call == "Laps.pick_track_status":
        return race.laps.pick_track_status("GF", **chosen)
    if call == "Laps.pick_box_laps":
        return race.laps.pick_box_laps(**chosen)
    if call == "entry_metadata":
        return ep.entry_metadata(race, **chosen)
    if call == "export":
        return ep.export(race, folder / "race", **chosen)
    if call == "season_form":
        return ep.season_form([race], round_names=["Test"], **chosen)
    if call in ("setup_mpl", "format_time_axis"):
        pyplot = pytest.importorskip("matplotlib.pyplot")
        with pyplot.rc_context():
            if call == "setup_mpl":
                return plotting.setup_mpl(**chosen)
            figure, axes = pyplot.subplots()
            plotting.format_time_axis(axes, **chosen)
            return pyplot.close(figure)
    pytest.importorskip("plotly")
    if call == "plot_standings_evolution":
        return plotting.plot_standings_evolution([race.results], **chosen)
    if call == "plot_driver_comparison":
        return plotting.plot_driver_comparison(race, "1", **chosen)
    assert call == "plot_pace", f"add a call for {argument}"
    return plotting.plot_pace(race, **chosen)


def test_the_listed_values_are_accepted_and_no_other(
    tool: ModuleType, race: Session, tmp_path: Path
) -> None:
    for argument, values in tool.VALUES.items():
        for number, value in enumerate(values):
            _use(argument, value, race, tmp_path / f"{number}")
        with pytest.raises(ValueError):
            _use(argument, "invented", race, tmp_path / "other")


def test_dropped_is_a_number_without_any_score() -> None:
    scheme = ep.PointsScheme((25,), drop=1)
    empty = pd.DataFrame({"CarNumber": [], "Position": []})
    table = ep.compute_standings([empty], points=scheme)
    assert table.dtypes[["R1", "Dropped"]].tolist() == ["float64", "float64"]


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
    assert "Generated" not in exports.LAPS_COLUMNS
    assert importlib.util.find_spec("endurancepy.alkamel.timecards") is None
    session = ep.get_session(2025, "WEC", "Spa", "Race")
    with pytest.raises(TypeError, match="messages"):
        session.load(messages=False)  # type: ignore[call-arg]
