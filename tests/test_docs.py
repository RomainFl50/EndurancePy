"""The API reference of the documentation site covers the whole public API."""

from __future__ import annotations

import inspect
import re
from pathlib import Path

import endurancepy as ep
from endurancepy import core, exceptions, plotting

PAGES = (Path(__file__).parents[1] / "docs/api").glob("*.md")
DOCUMENTED = {
    name
    for page in PAGES
    for name in re.findall(
        r"^\.\. [\w:]+:: (endurancepy\.\S+)", page.read_text(encoding="utf-8"), re.M
    )
}


def test_the_api_reference_is_complete() -> None:
    errors = [name for name, _ in inspect.getmembers(exceptions, inspect.isclass)]
    public = {
        f"{module.__name__}.{name}"
        for module, names in (
            (ep, ep.__all__),
            (plotting, plotting.__all__),
            (core, core.__all__),
            (exceptions, errors),
        )
        for name in names
    }
    assert public - DOCUMENTED == set()
