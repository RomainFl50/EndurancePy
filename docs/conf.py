"""Sphinx configuration of the documentation site.

Build it with::

    python -m sphinx -W --keep-going -b html docs docs/_build/html
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path, PurePosixPath

from sphinx.application import Sphinx

import endurancepy

DOCS = Path(__file__).parent
ROOT = DOCS.parent
GITHUB = "https://github.com/RomainFl50/EndurancePy"

project = "EndurancePy"
author = "Romain Flambard and the EndurancePy contributors"
copyright = f"2026 {author}"
version = release = endurancepy.__version__

sys.path.insert(0, str(DOCS / "_ext"))
extensions = ["myst_parser", "sphinx.ext.autodoc", "sphinx.ext.napoleon", "gallery"]

# The published pages. Everything else in docs/ is internal and stays off the site.
include_patterns = [
    "index.md",
    "usage.md",
    "gallery.md",
    "plotting.md",
    "qualifying.md",
    "standings.md",
    "exports.md",
    "report.md",
    "coverage.md",
    "stability.md",
    "migration.md",
    "api/*.md",
    "release_notes.md",
]
exclude_patterns = ["_build"]
templates_path = ["_templates"]

myst_heading_anchors = 3

# Docstrings write column names in single backquotes.
default_role = "code"
autodoc_member_order = "bysource"
# Only our own methods: no inherited pandas members.
autodoc_default_options = {"members": True, "show-inheritance": True}

html_theme = "furo"
html_static_path = ["_static"]
html_title = f"EndurancePy {release}"
html_baseurl = "https://romainfl50.github.io/EndurancePy/"
html_copy_source = False
html_show_sourcelink = False

_LINK = re.compile(r"\]\(([^)\s#:]+)(#[^)\s]*)?\)")


def _rewrite_links(app: Sphinx, page: str, base: Path, text: str) -> str:
    """Keep the links that work on GitHub working on the site.

    ``base`` is the folder of the file that holds ``text``. A link to a published
    page is made relative to ``page``. Any other file of the repository is linked on
    GitHub: Sphinx would otherwise copy it into the site.
    """

    def replace(match: re.Match[str]) -> str:
        target = Path(os.path.normpath(base / match[1]))
        anchor = match[2] or ""
        if not target.exists() or not target.is_relative_to(ROOT):
            return match[0]  # left as it is: the strict build reports it
        if app.project.path2doc(target) in app.project.docnames:
            path = os.path.relpath(target, (DOCS / page).parent)
            return f"]({PurePosixPath(Path(path))}{anchor})"
        kind = "tree" if target.is_dir() else "blob"
        path = target.relative_to(ROOT).as_posix()
        return f"]({GITHUB}/{kind}/main/{path}{anchor})"

    return _LINK.sub(replace, text)


def _source_read(app: Sphinx, docname: str, content: list[str]) -> None:
    content[0] = _rewrite_links(app, docname, (DOCS / docname).parent, content[0])


def _include_read(app: Sphinx, path: Path, docname: str, content: list[str]) -> None:
    content[0] = _rewrite_links(app, docname, (DOCS / path).parent, content[0])


def _public_bases(
    app: Sphinx, name: str, obj: type, options: object, bases: list[type]
) -> None:
    """Show the pandas base of a class, not our private mixins."""
    bases[:] = [base for base in bases if not base.__name__.startswith("_")]


def setup(app: Sphinx) -> None:
    app.connect("autodoc-process-bases", _public_bases)
    app.connect("source-read", _source_read)
    app.connect("include-read", _include_read)
