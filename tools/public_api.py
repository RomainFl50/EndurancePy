"""Write docs/api/guaranteed.md, the list of what a release keeps, from the code.

    python tools/public_api.py

``tests/test_public_api.py`` fails when the list and the code differ, so that no
change of the public API goes unnoticed. The rules are in docs/stability.md.
"""

from __future__ import annotations

import argparse
import dataclasses
import inspect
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

Everything on this page keeps working until the next major version. The
[stability page](../stability.md) gives the rules and what is not covered. This list is
written from the code, and a test fails when the two differ.
"""


def _signature(name: str, obj: Any, *, method: bool = False) -> str:
    """``name(arguments) -> result``, without the types of the arguments."""
    signature = inspect.signature(obj)
    parameters = list(signature.parameters.values())[1 if method else 0 :]
    # A dataclass builds some defaults for each object: show what it builds.
    built = {
        field.name: field.default_factory()
        for field in (dataclasses.fields(obj) if dataclasses.is_dataclass(obj) else ())
        if field.default_factory is not dataclasses.MISSING
    }
    bare = [
        parameter.replace(
            annotation=inspect.Parameter.empty,
            default=built.get(parameter.name, parameter.default),
        )
        for parameter in parameters
    ]
    text = str(
        signature.replace(parameters=bare, return_annotation=inspect.Signature.empty)
    )
    result = signature.return_annotation
    if inspect.isgeneratorfunction(inspect.unwrap(obj)):  # used with ``with``
        text += " -> context manager"
    elif result is not inspect.Signature.empty and not built:
        text += f" -> {result}"
    return name + text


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
    return "\n".join(["```python", *lines, "```"])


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


def _tables() -> list[str]:
    tables: dict[str, Mapping[str, str]] = {
        **exports._SCHEMAS,
        "EventSchedule": events._SCHEDULE_DTYPES,
        "Event.get_sessions": events._SESSION_DTYPES,
        "Standings": _standings_columns(),
    }
    notes = {
        "Standings": "\n\nThe first column has the name given to `by`. It and `Class` "
        "keep the type that they have in the results. `Class`, the rounds `R1`, `R2`… "
        "and `Dropped` are only there when the options ask for them."
    }
    return [
        f"### {name}\n\n"
        + ",\n".join(f"`{column}` {dtype}" for column, dtype in columns.items())
        + "."
        + notes.get(name, "")
        for name, columns in tables.items()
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
    PAGE.write_text(render(), encoding="utf-8", newline="\n")
    print(PAGE)
