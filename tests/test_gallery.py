"""The gallery of the site: its code runs, on an invented race, without a network."""

from __future__ import annotations

import ast
import datetime as dt
import inspect
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
import invented_race
from endurancepy import plotting, reporting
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


def _calls(code: str) -> set[str]:
    """The functions of ``plotting`` that the code calls, comments left out."""
    return {
        node.func.attr
        for node in ast.walk(ast.parse(code))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "plotting"
    }


def test_every_chart_of_the_package_is_shown() -> None:
    assert _calls("# plotting.plot_gap(session)\nplotting.plot_pace(session)") == {
        "plot_pace"
    }
    shown = {name for code in CHARTS.values() for name in _calls(code)}
    public = {
        name
        for name in plotting.__all__
        if name.startswith(("plot_", "add_"))
        and inspect.isfunction(getattr(plotting, name))
    }
    assert len(public) >= 13
    assert public - shown == set()


def test_the_data_is_invented(gallery: Any) -> None:
    data = gallery.invented_data()
    session = data["session"]
    assert "invented" in session.event
    names = {*session.laps["Driver"], *session.laps["Team"]}
    for table in (session.results, *data["rounds"]):
        names |= {*table["TeamName"], *table["Manufacturer"]}
        names |= {name for crew in table["Crew"] for name in crew.split("; ")}
    assert len(names) > 50 and names <= FICTIONAL


def test_code_cannot_change_the_race_of_the_next_one(gallery: Any) -> None:
    before = gallery.invented_data()
    gallery.run(
        "session.laps['Class'] = 'X'\n"
        "session.results.loc[:, 'TeamName'] = 'X'\n"
        "rounds[0].loc[:, 'Manufacturer'] = 'X'\n"
        "rounds.clear()"
    )
    after = gallery.invented_data()
    pd.testing.assert_frame_equal(after["session"].laps, before["session"].laps)
    pd.testing.assert_frame_equal(after["session"].results, before["session"].results)
    for new, old in zip(after["rounds"], before["rounds"], strict=True):
        pd.testing.assert_frame_equal(new, old)


def test_the_season_code_prepares_the_rounds_of_the_chart(
    gallery: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the reader copies for a real season gives what the chart needs."""
    [code] = [
        block
        for block in re.findall(r"```python\n(.*?)```", GALLERY, re.DOTALL)
        if "get_season" in block
    ]
    session = gallery.invented_data()["session"]
    tables = [
        session.results.assign(RoundNumber=number, EventName=f"Lake {number}")
        for number in (1, 2, 4)
    ]
    season = SimpleNamespace(
        load=lambda laps: None, results=lambda: pd.concat(tables, ignore_index=True)
    )
    monkeypatch.setattr("endurancepy.get_season", lambda year, series: season)
    title = "Manufacturers' title in the Hypercar class"
    names = gallery.run(f"{code}\n{CHARTS[title]}")
    assert [set(table["Class"]) for table in names["rounds"]] == [{"HYPERCAR"}] * 3
    assert len(names["fig"].data) == len(set(names["rounds"][0]["Manufacturer"]))
    assert len(names["fig"].data[0].x) == 3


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


def _on(day: dt.date, monkeypatch: pytest.MonkeyPatch) -> None:
    """Write the reports as if today was ``day``."""
    today = type("Day", (dt.date,), {"today": classmethod(lambda cls: day)})
    monkeypatch.setattr(reporting._page, "dt", SimpleNamespace(date=today))


def test_the_example_report_does_not_depend_on_the_day(
    gallery: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    [(name, code)] = REPORTS
    pages = []
    for day in (dt.date(2027, 1, 2), dt.date(2031, 11, 30)):
        _on(day, monkeypatch)
        plain = ep.report(
            gallery.invented_data()["session"], tmp_path / f"{day.year}.html"
        )
        assert str(day.year) in Page(plain.read_text(encoding="utf-8")).text
        folder = tmp_path / str(day.year)
        folder.mkdir()
        gallery.write_report(code, folder / name)
        pages.append((folder / name).read_bytes())
    assert pages[0] == pages[1]


def test_the_example_report(gallery: Any, tmp_path: Path) -> None:
    [(name, code)] = REPORTS
    assert code.strip() == f'ep.report(session, "{name}")'
    before = Path.cwd()
    gallery.write_report(code, tmp_path / name)
    assert Path.cwd() == before

    page = Page((tmp_path / name).read_text(encoding="utf-8"))
    assert page.sections == ALL
    # Who opens it alone reads that it is invented, in the title and twice at the top.
    title = page.source.split("<title>")[1].split("</title>")[0]
    assert "invented race" in title and "invented race" in page.headings[0][1]
    assert "Invented Endurance Championship 2021, Invented Race" in page.header
    assert "WEC" not in title + page.text
    assert "World Endurance Championship" not in title + page.text
    footer = page.text.split("Laps led, LMGT3")[1]
    assert "The timing data of this report is fictional" in footer
    assert "All teams, drivers and results are invented." in footer
    assert "timing data by Al Kamel" not in page.text
    # The notices are those of any report.
    for notice in (reporting._page.DATA_NOTICE, reporting._page.UNOFFICIAL):
        assert notice in page.header and notice in footer
    policy = next(attrs["content"] for _, attrs in page.tags if "content" in attrs)
    assert policy and "default-src 'none'" in policy
    scripts = [a for tag, a in page.tags if tag == "script" and "nonce" in a]
    assert len(scripts) == 2 and all(f"'nonce-{a['nonce']}'" in policy for a in scripts)


def test_the_names_in_the_example_report_are_invented(
    gallery: Any, tmp_path: Path
) -> None:
    [(name, code)] = REPORTS
    gallery.write_report(code, tmp_path / name)
    page = Page((tmp_path / name).read_text(encoding="utf-8"))
    session = gallery.invented_data()["session"]
    results = session.results.set_index("CarNumber")
    cars = 0
    for klass in ("HYPERCAR", "LMGT3"):
        for row in page.table(f"Results, {klass}")[1:]:
            car = results.loc[row[1]]
            crew = car["Crew"].split("; ")
            assert row[2] == f"{car['TeamName']} · {car['Vehicle']} {', '.join(crew)}"
            assert {car["TeamName"], car["Manufacturer"], *crew} <= FICTIONAL
            cars += 1
        assert {row[1] for row in page.table(f"Drivers, {klass}")[1:]} <= FICTIONAL
    assert cars == len(results) == 18


@pytest.mark.parametrize(
    "expected",
    [
        "FIA World Endurance Championship",
        "(WEC)",
        "Source: timing data by Al Kamel Systems",
    ],
)
def test_a_report_that_changed_stops_the_build(
    gallery: Any, tmp_path: Path, expected: str
) -> None:
    path = ep.report(gallery.invented_data()["session"], tmp_path / "race.html")
    page = path.read_text(encoding="utf-8")
    assert gallery._as_example(page)
    with pytest.raises(ValueError, match="Found 0 times"):
        gallery._as_example(page.replace(expected, "Something else"))


def test_the_assets_of_the_page_stay_on_the_site() -> None:
    style = (DOCS / "_static/gallery.css").read_text(encoding="utf-8")
    assert "url(" not in style and "@import" not in style
    assets = re.findall(
        r'add_(?:js|css)_file\(\s*"([^"]+)"',
        (DOCS / "_ext/gallery.py").read_text(encoding="utf-8"),
    )
    assert len(assets) == 3 and not [name for name in assets if "/" in name]
