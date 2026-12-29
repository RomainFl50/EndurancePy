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
from endurancepy import _cli, core, events, exceptions, exports, plotting, reporting
from endurancepy.standings import POINTS_SYSTEMS

ROOT = Path(__file__).parents[1]
PAGE = ROOT / "docs/api/guaranteed.md"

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
    bare = []
    for parameter in parameters:
        if type(parameter.default).__name__ == "_HAS_DEFAULT_FACTORY_CLASS":
            parameter = parameter.replace(default=...)
        bare.append(parameter.replace(annotation=inspect.Parameter.empty))
    text = str(
        signature.replace(parameters=bare, return_annotation=inspect.Signature.empty)
    ).replace("Ellipsis", "...")
    result = signature.return_annotation
    if result is not inspect.Signature.empty and not dataclasses.is_dataclass(obj):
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
    names = (
        [field.name for field in dataclasses.fields(cls)]
        if (dataclasses.is_dataclass(cls))
        else []
    )
    if "__init__" in vars(cls) and not names:
        names += re.findall(
            r"self\.([a-z]\w*)\b[^=\n]*=", inspect.getsource(cls.__init__)
        )
    names += [n for n in vars(cls).get("_metadata", ()) if n[0] != "_" and n != "name"]
    return list(dict.fromkeys(names))


def _members(cls: type, hidden: set[str]) -> list[str]:
    """One line per public attribute, property and method of our own."""
    lines = [f"{cls.__name__}.{name}" for name in _attributes(cls)]
    for name, member in vars(cls).items():
        if name.startswith("_") or name in hidden or f"{cls.__name__}.{name}" in lines:
            continue
        label = f"{cls.__name__}.{name}"
        if isinstance(member, classmethod):
            lines.append(_signature(label, member.__func__, method=True))
        elif inspect.isfunction(member):
            lines.append(_signature(label, member, method=True))
        else:  # a property, or a member of an enumeration
            lines.append(label)
    return lines


def _code(lines: Iterable[str]) -> str:
    return "\n".join(["```python", *lines, "```"])


def _functions(module: Any) -> list[str]:
    names = (
        name for name in module.__all__ if inspect.isroutine(getattr(module, name))
    )
    return [_signature(name, getattr(module, name)) for name in names]


def _objects() -> list[str]:
    hidden = _hidden()
    classes = [
        *(getattr(core, name) for name in core.__all__),
        *(getattr(ep, n) for n in ep.__all__ if inspect.isclass(getattr(ep, n))),
    ]
    parts = []
    for cls in classes:
        bases = [b.__name__ for b in cls.__bases__ if b.__module__.startswith("pandas")]
        kind = f", a pandas `{bases[0]}`" if bases else ""
        lines = _members(cls, hidden.get(cls.__name__, set()))
        if cls is ep.PointsScheme:  # the only one that users create
            lines.insert(0, _signature(cls.__name__, cls))
        place = "endurancepy.core" if cls.__name__ in core.__all__ else "endurancepy"
        parts.append(f"### {cls.__name__}\n\nIn `{place}`{kind}.")
        parts += [_code(lines)] if lines else []
    return parts


def _standings_columns() -> Mapping[str, str]:
    result = pd.DataFrame(
        {"CarNumber": ["1"], "Class": ["A"], "Position": [1], "PositionInClass": [1]}
    )
    scheme = ep.PointsScheme((25,), drop=1)
    table = ep.compute_standings([result, result], points=scheme, per_class=True)
    kinds = {"i": "int64", "f": "float64"}
    return {name: kinds.get(table[name].dtype.kind, "text") for name in table}


def _tables() -> list[str]:
    tables: dict[str, Mapping[str, str]] = {
        **exports._SCHEMAS,
        "EventSchedule": events._SCHEDULE_DTYPES,
        "Event.get_sessions": events._SESSION_DTYPES,
        "Standings": _standings_columns(),
    }
    notes = {
        "Standings": "\n\nThe first column has the name given to `by`. `Class`, the "
        "rounds `R1`, `R2`… and `Dropped` are only there when the options ask for them."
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
    values = {
        module: [
            n for n in module.__all__ if isinstance(getattr(module, n), dict | str)
        ]
        for module in (ep, plotting)
    }
    scales = [*ep.POINTS_PRESETS, *POINTS_SYSTEMS]
    return [
        *(
            f"- `{module.__name__}`: {_names(found)}."
            for module, found in values.items()
        ),
        f"- Names for the `points` arguments: {_names(scales)}.",
        f"- Sections of `report`: {_names(reporting._SECTIONS)}.",
    ]


def _exceptions() -> list[str]:
    classes = [
        cls
        for _, cls in inspect.getmembers(exceptions, inspect.isclass)
        if cls.__module__ == exceptions.__name__
    ]
    return [f"{cls.__name__}({cls.__bases__[0].__name__})" for cls in classes]


def _command() -> list[str]:
    main, race = _cli._parser()
    lines = []
    for parser in (main, race):
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                continue
            value = f" {action.metavar}" if action.metavar and action.nargs != 0 else ""
            default = action.default
            shown = f" (default: {default})" if isinstance(default, str) else ""
            if default == argparse.SUPPRESS:
                shown = ""
            names = ", ".join(action.option_strings)
            lines.append(f"- `{parser.prog} {(names + value).strip()}`{shown}")
    return lines


def _extras() -> str:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return _names(n for n in project["project"]["optional-dependencies"] if n != "dev")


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
        "## Command",
        "\n".join(_command()),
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
