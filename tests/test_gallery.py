"""The gallery of the site: its code runs, on an invented race, without a network."""

from __future__ import annotations

import inspect
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest

import invented_race
from endurancepy import plotting
from endurancepy.reporting._page import DATA_NOTICE
from report_page import ALL, Page

DOCS = Path(__file__).parents[1] / "docs"
GALLERY = (DOCS / "gallery.md").read_text(encoding="utf-8")
#: Title of each chart -> the code that the page shows and runs.
CHARTS = dict(
    re.findall(r"^```\{chart\} ([^\n]+)\n(.*?)^```", GALLERY, re.M | re.DOTALL)
)
REPORTS = re.findall(
    r"^```\{example-report\} ([^\n]+)\n(.*?)^```", GALLERY, re.M | re.DOTALL
)
#: The names of the drivers and teams that the race generator can give.
FICTIONAL = {
    *invented_race._TEAMS,
    *invented_race._MAKES,
    *(
        f"{first} {last.upper()}"
        for first in invented_race._FIRST
        for last in invented_race._LAST
    ),
}


@pytest.fixture(scope="module")
def gallery() -> Any:
    pytest.importorskip("plotly")
    sys.path.insert(0, str(DOCS / "_ext"))
    try:
        import gallery_charts
    finally:
        sys.path.remove(str(DOCS / "_ext"))
    return gallery_charts


def test_the_page_is_published() -> None:
    conf = (DOCS / "conf.py").read_text(encoding="utf-8")
    assert '"gallery.md"' in conf.split("include_patterns")[1].split("]")[0]
    index = (DOCS / "index.md").read_text(encoding="utf-8")
    assert "](gallery.md)" in index
    assert re.search(r"```\{toctree\}[^`]*^gallery$", index, re.M)


def test_the_page_says_first_that_everything_is_invented() -> None:
    first = GALLERY.split("\n\n")[1]
    assert first.startswith("> **Everything on this page is invented:**")
    assert GALLERY.index("example-report") > GALLERY.index(first)


def test_every_chart_of_the_package_is_shown() -> None:
    code = "\n".join(CHARTS.values())
    public = {
        name
        for name in plotting.__all__
        if name.startswith(("plot_", "add_"))
        and inspect.isfunction(getattr(plotting, name))
    }
    assert len(public) >= 13
    assert {name for name in public if f"plotting.{name}(" not in code} == set()


def test_the_data_is_invented(gallery: Any) -> None:
    for race in gallery.invented_data()["races"]:
        assert "invented" in race.event
        names = {*race.laps["Driver"], *race.laps["Team"], *race.laps["Manufacturer"]}
        assert names <= FICTIONAL


@pytest.mark.parametrize("title", CHARTS)
def test_a_chart_is_drawn_by_the_code_of_the_page(gallery: Any, title: str) -> None:
    assert all(len(line) <= 88 for line in CHARTS[title].splitlines())
    page = Page(gallery.chart_html(CHARTS[title], "chart-1", title))
    assert title in page.text
    figure = page.charts["chart-1-data"]
    assert len(json.dumps(figure["data"])) > 200
    # Plotly is loaded once by the page, never by a chart.
    scripts = [attrs for tag, attrs in page.tags if tag == "script"]
    assert [attrs.get("type") for attrs in scripts] == ["application/json"]
    assert "http" not in page.source and "src=" not in page.source


def test_code_without_a_chart_stops_the_build(gallery: Any) -> None:
    with pytest.raises(ValueError, match="no chart"):
        gallery.draw("hypercars = session.laps")


def test_the_example_report(gallery: Any, tmp_path: Path) -> None:
    [(name, code)] = REPORTS
    assert code.strip() == f'ep.report(session, "{name}")'
    before = Path.cwd()
    first, second = tmp_path / name, tmp_path / "again" / name
    second.parent.mkdir()
    gallery.write_report(code, first)
    gallery.write_report(code, second)
    assert first.read_bytes() == second.read_bytes()  # the same build, the same site
    assert Path.cwd() == before

    page = Page(first.read_text(encoding="utf-8"))
    assert page.sections == ALL
    # Who opens it alone reads that it is invented, in the title and twice at the top.
    assert "invented race" in page.source.split("<title>")[1].split("</title>")[0]
    assert "invented race" in page.headings[0][1]
    assert "Invented Race" in page.header
    assert page.text.count(DATA_NOTICE) == 2  # part of any report
    policy = next(attrs["content"] for _, attrs in page.tags if "content" in attrs)
    assert policy and "default-src 'none'" in policy
    scripts = [a for tag, a in page.tags if tag == "script" and "nonce" in a]
    assert len(scripts) == 2 and all(f"'nonce-{a['nonce']}'" in policy for a in scripts)


def test_the_assets_of_the_page_stay_on_the_site() -> None:
    style = (DOCS / "_static/gallery.css").read_text(encoding="utf-8")
    assert "url(" not in style and "@import" not in style
    assets = re.findall(
        r'add_(?:js|css)_file\(\s*"([^"]+)"',
        (DOCS / "_ext/gallery.py").read_text(encoding="utf-8"),
    )
    assert len(assets) == 3 and not [name for name in assets if "/" in name]
