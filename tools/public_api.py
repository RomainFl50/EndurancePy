"""Write docs/api/guaranteed.md, the list of what a release keeps, from the code.

    python tools/public_api.py

``tests/test_public_api.py`` fails when the list and the code differ, so that no
change of the public API goes unnoticed. The rules are in docs/stability.md.
"""

from __future__ import annotations

import argparse
import dataclasses
import inspect
import json
import re
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import pandas as pd

import endurancepy as ep
from endurancepy import (
    _cli,
    cache,
    core,
    events,
    exceptions,
    exports,
    plotting,
    reporting,
)
from endurancepy.standings import POINTS_SYSTEMS

ROOT = Path(__file__).parents[1]
PAGE = ROOT / "docs/api/guaranteed.md"
BASELINE = ROOT / "tests/fixtures/released_api.json"
#: The words that an argument accepts. ``tests/test_public_api.py`` tries each of them.
VALUES = {
    "Laps.pick_track_status(how=)": ("equals", "contains", "excludes", "any", "none"),
    "Laps.pick_box_laps(which=)": ("both", "in", "out"),
    "entry_metadata(level=)": ("car", "driver"),
    "export(format=)": ("csv", "parquet"),
    "season_form(by=)": ("CarNumber", "Crew", "Manufacturer"),
    "plot_pace(kind=)": ("box", "violin"),
    "plot_driver_comparison(kind=)": ("box", "violin"),
    "plot_standings_evolution(metric=)": ("points", "position"),
    "setup_mpl(theme=)": ("light", "dark"),
    "format_time_axis(axis=)": ("y", "x"),
}

_INTRO = """\
# Guaranteed API

<!-- Written by tools/public_api.py: do not edit. -->

The guarantees introduced in 0.9.0 apply to subsequent 0.x releases,
1.0.0 and every 1.x release. The
[stability page](../stability.md) gives the rules and what is not covered. This list is
written from the code, and a test fails when the two differ.
"""


def _parameters(obj: Any, method: bool) -> list[inspect.Parameter]:
    signature = inspect.signature(obj)
    parameters = list(signature.parameters.values())[1 if method else 0 :]
    # A dataclass builds some defaults for each object: show what it builds.
    built = {
        field.name: field.default_factory()
        for field in (dataclasses.fields(obj) if dataclasses.is_dataclass(obj) else ())
        if field.default_factory is not dataclasses.MISSING
    }
    return [
        parameter.replace(
            annotation=inspect.Parameter.empty,
            default=built.get(parameter.name, parameter.default),
        )
        for parameter in parameters
    ]


def _result(obj: Any) -> str:
    if inspect.isgeneratorfunction(inspect.unwrap(obj)):
        return " -> context manager"
    result = inspect.signature(obj).return_annotation
    if result is inspect.Signature.empty or dataclasses.is_dataclass(obj):
        return ""
    return f" -> {result}"


def _signature(name: str, obj: Any, *, method: bool = False) -> str:
    """``name(arguments) -> result``, without the types of the arguments."""
    signature = inspect.signature(obj)
    bare = _parameters(obj, method)
    text = str(
        signature.replace(parameters=bare, return_annotation=inspect.Signature.empty)
    )
    return name + text + _result(obj)


def _hidden() -> dict[str, set[str]]:
    """Members that the API reference leaves out, by class: they are not promised."""
    text = "\n".join(
        page.read_text(encoding="utf-8") for page in sorted(PAGE.parent.glob("*.md"))
    )
    found = re.findall(
        r"autoclass:: endurancepy\.(\S+)\n(?:   :.*\n)*?   :exclude-members: (.+)", text
    )
    return {name.split(".")[-1]: set(re.split(r",\s*", rest)) for name, rest in found}


def _attributes(cls: type) -> list[str]:
    """Public attributes: fields, those set at creation, and kept by pandas."""
    if dataclasses.is_dataclass(cls):
        return [field.name for field in dataclasses.fields(cls)]
    created = vars(cls).get("__init__")
    source = inspect.getsource(created) if created else ""
    names = re.findall(r"self\.([a-z]\w*)\b[^=\n]*=", source)
    names += [n for n in vars(cls).get("_metadata", ()) if n[0] != "_" and n != "name"]
    return list(dict.fromkeys(names))


def _member(label: str, member: Any) -> str:
    if isinstance(member, classmethod):
        return _signature(label, member.__func__, method=True) + "  # on the class"
    if isinstance(member, staticmethod):
        return _signature(label, member.__func__) + "  # static"
    if inspect.isfunction(member):
        return _signature(label, member, method=True)
    # A property, a member of an enumeration, or a constant.
    return f"{label} = {member!r}" if isinstance(member, int | float | str) else label


def _members(name: str, cls: type, hidden: set[str]) -> list[str]:
    """One line per public attribute, property and method of our own."""
    attributes = [n for n in _attributes(cls) if n not in hidden]
    return [f"{name}.{attribute}" for attribute in attributes] + [
        _member(f"{name}.{member}", value)
        for member, value in vars(cls).items()
        if not member.startswith("_") and member not in hidden | set(attributes)
    ]


def _code(lines: Iterable[str]) -> str:
    return "\n".join(["```text", *lines, "```"])


def _functions(module: Any) -> list[str]:
    names = (
        name for name in module.__all__ if inspect.isroutine(getattr(module, name))
    )
    return [_signature(name, getattr(module, name)) for name in names]


def _objects() -> list[str]:
    hidden = _hidden()
    parts = []
    for module in (core, ep):
        for name in module.__all__:
            cls = getattr(module, name)
            if not inspect.isclass(cls):
                continue
            bases = [
                b.__name__ for b in cls.__bases__ if b.__module__.startswith("pandas")
            ]
            kind = f", a pandas `{bases[0]}`" if bases else ""
            lines = _members(name, cls, hidden.get(name, set()))
            if cls is ep.PointsScheme:  # the only one that users create
                lines.insert(0, _signature(name, cls))
            parts.append(f"### {name}\n\nIn `{module.__name__}`{kind}.")
            parts += [_code(lines)] if lines else []
    return parts


def _standings_columns() -> Mapping[str, str]:
    result = pd.DataFrame(
        {"CarNumber": ["1"], "Class": ["A"], "Position": [1], "PositionInClass": [1]}
    )
    scheme = ep.PointsScheme((25,), drop=1)
    table = ep.compute_standings([result, result], points=scheme, per_class=True)
    given = {"CarNumber": "as in the results", "Class": "as in the results"}
    return {name: given.get(name, str(table[name].dtype)) for name in table}


def _schemas() -> dict[str, Mapping[str, str]]:
    return {
        **exports._SCHEMAS,
        "EventSchedule": events._SCHEDULE_DTYPES,
        "Event.get_sessions": events._SESSION_DTYPES,
        "Standings": _standings_columns(),
    }


def _tables() -> list[str]:
    notes = {
        "Standings": "\n\nThe first column has the name given to `by`. It and `Class` "
        "keep the type that they have in the results. Conflicting types for a "
        "column across populated rounds give `object`. Empty rounds supply types "
        "only if all rounds are empty. `Class`, the rounds `R1`, `R2`… "
        "and `Dropped` are only there when the options ask for them."
    }
    return [
        f"### {name}\n\n"
        + ",\n".join(f"`{column}` {dtype}" for column, dtype in columns.items())
        + "."
        + notes.get(name, "")
        for name, columns in _schemas().items()
    ]


def _names(values: Iterable[str]) -> str:
    return ", ".join(f"`{value}`" for value in values)


def _constants() -> list[str]:
    def listed(module: Any) -> str:
        return _names(
            name
            for name in module.__all__
            if not inspect.isroutine(getattr(module, name))
            and not inspect.isclass(getattr(module, name))
        )

    return [
        f"- `endurancepy`: {listed(ep)}.",
        f"- `endurancepy.plotting`: {listed(plotting)}.",
        f"- Names for `points`: {_names([*ep.POINTS_PRESETS, *POINTS_SYSTEMS])}.",
        f"- Names for `report(sections=)`: {_names(reporting._SECTIONS)}.",
        *(f"- `{argument}`: {_names(values)}." for argument, values in VALUES.items()),
        f"- Environment variable of the cache folder: `{cache.CACHE_ENV_VAR}`.",
    ]


def _exceptions() -> list[str]:
    return [
        f"{name}({', '.join(base.__name__ for base in cls.__bases__)})"
        for name, cls in inspect.getmembers(exceptions, inspect.isclass)
    ]


def _option(program: str, action: argparse.Action) -> str:
    """One argument of the command, and what is particular about it."""
    value = "" if action.nargs == 0 else f" {action.metavar or action.dest.upper()}"
    notes = ["required" if action.required else "optional"]
    if isinstance(action, argparse._AppendAction):  # "extend" is one too
        notes.append("repeatable")
    if action.nargs:
        notes.append(f"number of values {action.nargs}")
    if action.choices is not None:
        notes.append(f"one of {', '.join(map(str, action.choices))}")
    if action.default not in (None, False, argparse.SUPPRESS):
        notes.append(f"default {action.default}")
    names = ", ".join(action.option_strings)
    return f"- `{program} {(names + value).strip()}`: {', '.join(notes)}"


def _command(parser: argparse.ArgumentParser) -> list[str]:
    lines = []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for child in action.choices.values():
                lines += _command(child)
        else:
            lines.append(_option(parser.prog, action))
    return lines


def _project() -> dict[str, Any]:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    return tomllib.loads(text)["project"]


def _extras() -> str:
    return _names(name for name in _project()["optional-dependencies"] if name != "dev")


def contract() -> dict[str, Any]:
    """Machine-readable promises, independent of the wording of the API page."""
    calls = {}
    guarantees = set()

    def record(label: str, obj: Any, method: bool = False) -> None:
        args = []
        for i, p in enumerate(_parameters(obj, method)):
            # A new optional parameter must not displace a positional argument.
            index = str(i) if p.kind <= p.VAR_POSITIONAL else ""
            args.append(f"{p.kind.name}{index} {p}")
        calls[label + _result(obj)] = args

    hidden = _hidden()
    for module in (ep, core, plotting):
        for name in module.__all__:
            obj = getattr(module, name)
            label = f"{module.__name__}.{name}"
            if inspect.isroutine(obj):
                record(label, obj)
            elif inspect.isclass(obj):
                guarantees.add(f"class {label}")
                for base in obj.__bases__:
                    if base.__module__.startswith("pandas"):
                        guarantees.add(f"{label} inherits {base.__name__}")
                if obj is ep.PointsScheme:
                    record(label, obj)
                excluded = hidden.get(name, set())
                for attr in _attributes(obj):
                    if attr not in excluded:
                        guarantees.add(f"{label}.{attr}")
                for attr, member in vars(obj).items():
                    if attr.startswith("_") or attr in excluded:
                        continue
                    key = f"{label}.{attr}"
                    if isinstance(member, (classmethod, staticmethod)):
                        record(f"{type(member).__name__} {key}", getattr(obj, attr))
                    elif inspect.isfunction(member):
                        record(key, member, method=True)
                    else:
                        guarantees.add(_member(key, member))
            else:
                guarantees.add(f"constant {label}")
    for name, cls in inspect.getmembers(exceptions, inspect.isclass):
        for base in cls.__mro__[1:]:
            guarantees.add(f"error {name} inherits {base.__name__}")
    for table, columns in _schemas().items():
        guarantees.update(f"{table}.{k}: {v}" for k, v in columns.items())
    project = _project()
    values = {
        **VALUES,
        "points": [*ep.POINTS_PRESETS, *POINTS_SYSTEMS],
        "report(sections=)": reporting._SECTIONS,
        "command": project["scripts"],
        "extra": project["optional-dependencies"].keys() - {"dev"},
        "cache": [cache.CACHE_ENV_VAR],
    }
    for key, items in values.items():
        guarantees.update(f"{key}: {value}" for value in items)
    return {"version": ep.__version__, "calls": calls, "guarantees": sorted(guarantees)}


def render() -> str:
    """The whole page."""
    parts = [
        _INTRO.rstrip(),
        "## Functions\n\nIn `endurancepy`.",
        _code(_functions(ep)),
        "## Charts\n\nIn `endurancepy.plotting`.",
        _code(_functions(plotting)),
        "## Objects\n\nTheir own members. Those that are a pandas object also have the "
        "pandas methods.",
        *_objects(),
        "## Errors\n\nIn `endurancepy.exceptions`.",
        _code(_exceptions()),
        "## Names and values",
        "\n".join(_constants()),
        f"## Command\n\n{_names(_project()['scripts'])}, or `python -m endurancepy`.",
        "\n".join(_command(_cli._parser()[0])),
        "The exit code is `0` for success, `1` if there is no report and `2` for "
        "incorrect usage.",
        f"## Extras\n\n{_extras()}.",
        "## Columns\n\nA title is the `kind` of the table in "
        "[`export`](../exports.md#supported-tables), or the object that holds it.",
        *_tables(),
    ]
    return "\n\n".join(parts) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, help="write a new release reference")
    destination = parser.parse_args().snapshot
    if destination:
        with destination.open("x", encoding="utf-8", newline="\n") as out:
            json.dump(contract(), out, indent=2, ensure_ascii=False)
            out.write("\n")
    else:
        PAGE.write_text(render(), encoding="utf-8", newline="\n")
        print(PAGE)
