"""The HTML of a report: every text that comes in is escaped here."""

from __future__ import annotations

import datetime as dt
import secrets
from collections.abc import Iterable, Sequence
from html import escape
from typing import NamedTuple

from endurancepy.reporting._assets import SCRIPT, STYLE

DATA_NOTICE = (
    "Timing data belongs to Al Kamel Systems, which warns against redistribution "
    "without its consent. This report is for personal and research use only: do not "
    "redistribute it without that consent."
)
UNOFFICIAL = (
    "EndurancePy is an unofficial project, not affiliated with, endorsed by or "
    "associated with Al Kamel Systems, the FIA, the ACO, IMSA or any championship. "
    "Names and data remain the property of their owners."
)
#: What stands for a value that does not exist, such as the gap of the leader.
DASH = "–"

_MONTHS = (
    "January February March April May June July August September October November "
    "December"
).split()


class Row(NamedTuple):
    """Cells of a table; a pair is a text and a smaller one below it."""

    cells: Sequence[str | tuple[str, str]]
    #: Written in grey, for a car that is not classified.
    muted: bool = False


def day(date: dt.date) -> str:
    """A date in English, whatever the language of the computer."""
    return f"{date.day} {_MONTHS[date.month - 1]} {date.year}"


def paragraph(text: str, kind: str = "note") -> str:
    return f'<p class="{kind}">{escape(text)}</p>\n'


def figure_of(value: str, text: str) -> str:
    """One figure that sums up a class."""
    return f'<p class="key"><strong>{escape(value)}</strong> {escape(text)}</p>\n'


def bullets(items: Iterable[str]) -> str:
    return "<ul>" + "".join(f"<li>{escape(item)}</li>" for item in items) + "</ul>\n"


def table(
    caption: str,
    headers: Sequence[str],
    rows: Iterable[Row],
    *,
    numeric: Iterable[str] = (),
    row_header: str,
    kind: str = "",
) -> str:
    """A table that scrolls in its own area. ``numeric`` columns are aligned right.

    ``row_header`` is the column that names each row for a screen reader. ``kind`` is
    ``wide`` for the whole width, and ``titled`` when the heading above the table says
    what the caption does: only a screen reader then gets it.
    """
    right = [' class="n"' if name in set(numeric) else "" for name in headers]
    head = "".join(
        f'<th scope="col"{align}>{escape(name)}</th>'
        for name, align in zip(headers, right, strict=True)
    )
    named = list(headers).index(row_header)
    lines = []
    for row in rows:
        cells = []
        for index, (cell, align) in enumerate(zip(row.cells, right, strict=True)):
            text = (
                escape(cell)
                if isinstance(cell, str)
                else f"{escape(cell[0])}<small> {escape(cell[1])}</small>"
            )
            tag, scope = ("th", ' scope="row"') if index == named else ("td", "")
            cells.append(f"<{tag}{scope}{align}>{text}</{tag}>")
        muted = ' class="out"' if row.muted else ""
        lines.append(f"<tr{muted}>{''.join(cells)}</tr>\n")
    label = escape(caption)
    return (
        f'<div class="scroll {kind}" tabindex="0" role="region" aria-label="{label}">'
        f"<table><caption><span>{label}</span></caption>\n<thead><tr>{head}</tr></thead>\n"
        f"<tbody>\n{''.join(lines)}</tbody></table></div>\n"
    )


def chart(name: str, caption: str, figure: str, height: int) -> str:
    """A chart drawn when it comes into view. ``figure`` is its JSON."""
    # In a script element, only these characters could end it or open a comment.
    safe = figure.replace("&", "\\u0026").replace("<", "\\u003c")
    safe = safe.replace(">", "\\u003e")
    return (
        f'<figure><figcaption>{escape(caption)}</figcaption>\n<div class="chart" '
        f'id="{name}" style="min-height:{height}px"><p>This chart needs JavaScript.'
        f'</p></div>\n<script type="application/json" id="{name}-data">{safe}'
        "</script></figure>\n"
    )


def block(anchor: str, title: str, color: str, body: str) -> str:
    """A part of a section, under the name and the colour of its class."""
    return (
        f'<section class="class" id="{anchor}" style="--class:{color}">'
        f"<h3>{escape(title)}</h3>\n{body}</section>\n"
    )


def section(
    name: str, title: str, intro: str, body: str, parts: dict[str, str] | None = None
) -> str:
    """A section, with links to its ``parts`` (anchor -> name) if it has several."""
    links = ""
    if parts and len(parts) > 1:
        items = "".join(
            f'<a href="#{anchor}">{escape(text)}</a>' for anchor, text in parts.items()
        )
        links = f'<nav class="parts" aria-label="{escape(title)}">{items}</nav>\n'
    return (
        f'<section id="{name}"><h2>{escape(title)}</h2>\n'
        f"{paragraph(intro, 'intro')}{links}{body}</section>\n"
    )


def facts(items: dict[str, str]) -> str:
    rows = "".join(
        f"<div><dt>{escape(name)}</dt><dd>{escape(text)}</dd></div>\n"
        for name, text in items.items()
    )
    return f"<dl>\n{rows}</dl>\n"


def winner(klass: str, color: str, car: str, team: str, crew: str) -> str:
    return (
        f'<li style="--class:{color}"><span class="label">Winner, {escape(klass)}'
        f'</span><strong class="car">{escape(car)}</strong><span class="who">'
        f"<b>{escape(team)}</b> {escape(crew)}</span></li>\n"
    )


def no_winner(klass: str, color: str, reason: str) -> str:
    return (
        f'<li style="--class:{color}"><span class="label">{escape(klass)}</span>'
        f'<span class="who">No winner named: {escape(reason)}</span></li>\n'
    )


def document(
    *,
    title: str,
    overline: str,
    heading: str,
    header: str,
    contents: dict[str, str],
    body: str,
    version: str,
    plotlyjs: str | None,
) -> str:
    """The whole page. ``header`` and ``body`` are HTML, the rest is text.

    The policy forbids any request, and only runs the scripts that carry the nonce
    of this page: an event handler hidden in a name would not run either.
    """
    nonce = secrets.token_urlsafe(16)
    policy = (
        f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; "
        "img-src data: blob:; base-uri 'none'; form-action 'none'"
    )
    scripts = ""
    if plotlyjs is not None:
        scripts = (
            f'<script nonce="{nonce}" id="plotly">{plotlyjs}</script>\n'
            f'<script nonce="{nonce}">{SCRIPT}</script>\n'
        )
    items = "".join(
        f'<li><a href="#{anchor}">{escape(text)}</a></li>'
        for anchor, text in contents.items()
    )
    made = f"Made with EndurancePy {version} on {day(dt.date.today())}."
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="EndurancePy {escape(version)}">
<title>{escape(title)}</title>
<style>{STYLE}</style>
</head>
<body>
<header>
<p class="notice">{escape(DATA_NOTICE)} {escape(UNOFFICIAL)}</p>
<p class="overline">{escape(overline)}</p>
<h1>{escape(heading)}</h1>
{header}</header>
<nav class="contents" aria-label="Contents"><span>Contents</span>
<ul>{items}</ul></nav>
<main>
{body}</main>
<footer>
<p>Source: timing data by Al Kamel Systems. {escape(made)}</p>
<p>{escape(DATA_NOTICE)}</p>
<p>{escape(UNOFFICIAL)}</p>
</footer>
{scripts}</body>
</html>
"""
