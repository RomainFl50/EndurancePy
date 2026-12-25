"""The API reference of the documentation site covers the whole public API."""

from __future__ import annotations

import inspect
import re
import subprocess
import sys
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


def test_the_names_used_in_the_guides_exist_after_a_plain_import() -> None:
    root = Path(__file__).parents[1]
    guides = [root / "README.md", *(root / "docs").glob("*.md")]
    names = {
        name
        for guide in guides
        for block in re.findall(
            r"```python\n(.*?)```", guide.read_text(encoding="utf-8"), re.DOTALL
        )
        for name in re.findall(r"\bep\.(\w+)", block)
    }
    # Another test may have imported a submodule: only a new interpreter tells.
    code = (
        "import sys, endurancepy as ep;"
        "print([n for n in sys.argv[1:] if not hasattr(ep, n)])"
    )
    run = subprocess.run(
        [sys.executable, "-c", code, *sorted(names)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert run.stdout.strip() == "[]"
