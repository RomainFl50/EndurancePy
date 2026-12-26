"""Read a report the way its reader does: text, tables and structure."""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import endurancepy as ep
from endurancepy.core import Session

#: The sections of a report, in order.
ALL = ["results", "story", "gaps", "strategy", "stops", "pace"]


def read(session: Session, folder: Path, **options: Any) -> Page:
    path = ep.report(session, folder / "race.html", overwrite=True, **options)
    return Page(path.read_text(encoding="utf-8"))


class Page(HTMLParser):
    """Text, tables and structure of a report."""

    def __init__(self, source: str) -> None:
        super().__init__()
        self.source = source
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.headings: list[tuple[int, str]] = []
        self.tables: dict[str, list[list[str]]] = {}
        self.data: dict[str, str] = {}
        self._words: list[str] = []
        self._open: list[str] = []
        self._rows: list[list[str]] = []
        self._id = ""
        self.feed(source)
        self.text = " ".join(" ".join(self._words).split())

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        self.tags.append((tag, dict(attrs)))
        if tag in ("script", "style"):
            self._id = dict(attrs).get("id") or tag
        if tag not in ("meta", "br", "img", "link", "col"):
            self._open.append(tag)
        if re.fullmatch("h[1-6]", tag):
            self.headings.append((int(tag[1]), ""))
        if tag == "table":
            self._rows = []
        if tag == "tr":
            self._rows.append([])
        if tag in ("td", "th"):
            self._rows[-1].append("")

    def handle_endtag(self, tag: str) -> None:
        assert self._open.pop() == tag, f"unbalanced {tag}"

    def handle_data(self, data: str) -> None:
        if self._open and self._open[-1] in ("script", "style"):
            self.data[self._id] = self.data.get(self._id, "") + data
            return
        self._words.append(data)
        if self.headings and any(re.fullmatch("h[1-6]", t) for t in self._open):
            level, text = self.headings[-1]
            self.headings[-1] = (level, text + data)
        if "caption" in self._open:
            self.tables[data] = self._rows
        elif {"td", "th"} & set(self._open):
            self._rows[-1][-1] += data

    @property
    def sections(self) -> list[str]:
        ids = [a.get("id") for tag, a in self.tags if tag == "section"]
        return [i for i in ids if i in ALL]

    @property
    def charts(self) -> dict[str, Any]:
        return {k: json.loads(v) for k, v in self.data.items() if k.endswith("-data")}

    @property
    def header(self) -> str:
        """The text above the contents, with the winners and the facts."""
        return self.text.split(" Contents ")[0]

    @property
    def notes(self) -> list[str]:
        """What the reader is told to read with care."""
        box = re.search(r'<div class="care">.*?</div>', self.source, re.S)
        return re.findall("<li>(.*?)</li>", box[0]) if box else []

    def table(self, caption: str) -> list[list[str]]:
        return next(rows for name, rows in self.tables.items() if caption in name)
