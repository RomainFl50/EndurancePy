"""The race report: what it says, what it admits not to know, and how it is saved."""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy import reporting
from endurancepy.core import Session
from endurancepy.exceptions import DataNotLoadedError
from invented_race import SMALL_FIELD, Files, load, race_files, without_column

pytest.importorskip("plotly.graph_objects")

ALL = ["results", "story", "gaps", "strategy", "stops", "pace"]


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

    def table(self, caption: str) -> list[list[str]]:
        return next(rows for name, rows in self.tables.items() if caption in name)


@pytest.fixture(scope="module")
def files() -> Files:
    return race_files(hours=1.5, start_hour=19, field=SMALL_FIELD, seed=4)


@pytest.fixture(scope="module")
def full(files: Files, tmp_path_factory: pytest.TempPathFactory) -> Page:
    path = ep.report(load(files), tmp_path_factory.mktemp("report") / "race.html")
    return Page(path.read_text(encoding="utf-8"))


@pytest.fixture
def write(tmp_path: Path) -> Any:
    def make(session: Session, **options: Any) -> Page:
        path = ep.report(session, tmp_path / "race.html", **options)
        return Page(path.read_text(encoding="utf-8"))

    return make


def _classification(*rows: str) -> bytes:
    header = (
        "POSITION;NUMBER;TEAM;DRIVER_1;VEHICLE;CLASS;STATUS;LAPS;TOTAL_TIME;FL_TIME;"
    )
    return "\n".join([header, *rows]).encode()


# --- a complete race --------------------------------------------------------
def test_a_full_report_has_every_section_in_order(full: Page) -> None:
    assert full.sections == ALL
    levels = [level for level, _ in full.headings]
    assert levels[0] == 1 and levels.count(1) == 1
    assert all(b - a <= 1 for a, b in zip(levels, levels[1:], strict=False))
    links = {a["href"] for tag, a in full.tags if tag == "a" and a.get("href")}
    ids = [a["id"] for _, a in full.tags if a.get("id")]
    assert len(ids) == len(set(ids))
    assert {f"#{name}" for name in ALL} <= links
    assert {link[1:] for link in links if link and link.startswith("#")} <= set(ids)


def test_the_header_sums_up_the_race(full: Page, files: Files) -> None:
    results = load(files).results
    assert full.headings[0][1] == "Lac d'Ambre"
    for expected in ("World Endurance Championship", "12 June 2021", "1 h 3", "19:00"):
        assert expected in full.text
    assert "13 cars" in full.text and "7 HYPERCAR" in full.text
    assert "Safety car" in full.text and "Full course yellow" in full.text
    assert re.search(r"Air \d+ to \d+ °C", full.text)
    winners = results[results["PositionInClass"] == 1]
    header = full.text.split("Contents")[0]
    for crew in winners["Crew"]:
        assert crew.replace("; ", ", ") in header


def test_the_results_show_gaps_and_retirements(full: Page, files: Files) -> None:
    results = load(files).results.pick_classes("HYPERCAR")
    header, *rows = full.table("Results, HYPERCAR")
    assert header == [
        "Pos.",
        "Car",
        "Team and crew",
        "Laps",
        "Gap",
        "Best lap",
        "Status",
    ]
    assert len(rows) == len(results)
    assert rows[0][0] == "1" and rows[0][4] == "–" and rows[0][6] == "Classified"
    assert re.fullmatch(r"\+[\d:]+\.\d{3}|\+\d+ laps?", rows[1][4])
    out = [row for row in rows if row[6] == "Retired"]
    assert out and all(row[0] == "–" and row[4] == "–" for row in out)
    assert rows[-1][6] == "Retired"
    assert rows[0][5] == ep.format_laptime(results["BestLapTime"].iloc[0])


def test_the_charts_are_those_of_the_package(full: Page) -> None:
    charts = full.charts
    assert len(charts) == 1 + 2 + 2 + 2 + 1  # overview, story, gaps, strategy, pace
    trace = charts["story-1-data"]
    shown = [t for t in trace["data"] if t["visible"] is True]
    assert len(shown) == 5 and len({t["line"]["color"] for t in shown}) == 5
    labels = {a.get("text") for a in trace["layout"]["annotations"]}
    assert {"Safety car", "FCY", "Night"} <= labels


def test_the_bands_of_a_class_are_counted_in_its_own_laps(
    full: Page, files: Files
) -> None:
    laps = load(files).laps.pick_classes("LMGT3")
    yellow = laps[laps["TrackStatus"].isin(["SF", "FCY"])]["LapNumber"]
    for name in ("story-2-data", "gaps-2-data"):
        shapes = full.charts[name]["layout"]["shapes"]
        bands = [s for s in shapes if s["fillcolor"] in ("#E67E22", "#F1C40F")]
        assert min(s["x0"] for s in bands) >= yellow.min() - 0.5
        assert max(s["x1"] for s in bands) <= laps["LapNumber"].max() + 0.5


def test_the_stops_are_counted_per_car(full: Page, files: Files) -> None:
    session = load(files)
    stops = ep.pit_stops(session)
    header, *rows = full.table("Pit stops, LMGT3")
    assert header == ["Car", "Team", "Stops", "Time in the pits"]
    for car, _, count, time in rows:
        own = stops[stops["CarNumber"] == car]
        assert int(count) == len(own)
        if own["PitTime"].notna().all():
            assert time == ep.format_timedelta(own["PitTime"].sum(), millis=False)
    cost = ep.pit_stop_cost(session)
    green = cost[cost["Class"].eq("LMGT3") & cost["Neutralised"].eq(False)]["Cost"]
    median = ep.format_timedelta(green.median(), millis=False)
    assert f"{median} median cost of a green-flag stop" in full.text


def test_the_pace_tables_use_the_public_figures(full: Page, files: Files) -> None:
    session = load(files)
    header, *rows = full.table("Drivers, HYPERCAR")
    assert header[:4] == ["Rank", "Driver", "Car", "Laps"]
    assert {"Day median", "Night median"} <= set(header)  # 19:00 to 20:30
    assert 1 < len(rows) <= 10
    medians = [row[header.index("Median lap")] for row in rows]
    assert medians == sorted(medians)
    summary = ep.driver_summary(session).set_index(["CarNumber", "Driver"])
    for row in rows:
        median = summary.loc[(row[2], row[1]), "MedianLap"]
        assert row[header.index("Median lap")] == ep.format_laptime(median)

    led = ep.lead_changes(session, in_class=True)
    led = led[led["Class"] == "HYPERCAR"].groupby("Leader")["Laps"].sum()
    _, *leaders = full.table("Laps led, HYPERCAR")
    assert {row[0]: int(row[2]) for row in leaders} == led.to_dict()

    fastest = session.laps.pick_classes("LMGT3").pick_fastest()
    assert fastest is not None
    row = next(r for r in full.table("Fastest lap of each class") if r[0] == "LMGT3")
    assert row[1:4] == [
        ep.format_laptime(fastest["LapTime"]),
        fastest["Driver"],
        fastest["CarNumber"],
    ]


def test_the_notice_and_the_source_are_at_both_ends(full: Page) -> None:
    notice = "Timing data belongs to Al Kamel Systems"
    assert full.text.count(notice) == 2
    assert full.text.index(notice) < full.text.index("Contents")
    assert full.text.rindex(notice) > full.text.index("Laps led")
    assert full.text.count("not affiliated with") == 2
    assert f"EndurancePy {ep.__version__}" in full.text
    today = dt.date.today()
    assert f"{today.day} " in full.text and str(today.year) in full.text


def test_the_page_needs_no_network(full: Page) -> None:
    for tag, attrs in full.tags:
        assert not {"src", "srcset", "data"} & attrs.keys(), tag
        assert tag not in ("link", "img", "iframe", "object", "base")
    assert "url(" not in full.data["style"] and "@import" not in full.data["style"]
    policy = next(
        a["content"]
        for tag, a in full.tags
        if a.get("http-equiv") == "Content-Security-Policy"
    )
    assert policy and "default-src 'none'" in policy and "http" not in policy
    scripts = [a for tag, a in full.tags if tag == "script" and "type" not in a]
    assert all(f"'nonce-{a['nonce']}'" in policy for a in scripts)
    assert full.source.count("plotly.js v") == 1


# --- names are data ---------------------------------------------------------
def test_names_from_the_data_are_escaped(files: Files, write: Any) -> None:
    evil = "</script><img src=x onerror=alert(1)>\"'&"

    def spoil(csv: bytes, *names: str) -> bytes:
        for name in names:
            csv = csv.replace(name.encode(), evil.encode())
        return csv

    laps = load(files).laps
    driver, team = str(laps["Driver"].iloc[0]), str(laps["Team"].iloc[0])
    page = write(
        load(
            files,
            event=evil,
            source=spoil(files.analysis, driver, team, "LMGT3"),
            results_source=spoil(files.classification, driver, team, "LMGT3"),
        )
    )
    assert "img" not in {tag for tag, _ in page.tags}
    assert evil in page.text  # shown as it is written
    assert page.headings[0][1] == evil
    raw = page.source.replace(page.data["script"], "")
    assert "<img" not in raw
    charts = json.dumps(page.charts, ensure_ascii=False)
    # Plotly reads some HTML in its texts: what it gets is escaped once more.
    assert "&lt;/script&gt;&lt;img src=x" in charts and "<img" not in charts
    assert page.sections == ALL


# --- what is missing --------------------------------------------------------
def test_without_a_classification_no_winner_is_announced(
    files: Files, write: Any
) -> None:
    page = write(load(files, results_source=None))
    assert "Order estimated from the laps" in page.text
    assert "Winner" not in page.text
    header, first, *_ = page.table("Estimated order, HYPERCAR")
    assert "Status" not in header and first[0] == "1"
    assert page.sections == ALL


@pytest.mark.parametrize("rows", [(), (";;;;;;;;;;",)])
def test_an_empty_classification_is_not_a_result(
    files: Files, write: Any, rows: tuple[str, ...]
) -> None:
    page = write(load(files, results_source=_classification(*rows)))
    assert "Order estimated from the laps" in page.text
    assert "Winner" not in page.text


def test_a_class_without_a_classified_car_has_no_winner(write: Any) -> None:
    session = load(
        Files(b"", b"", b""),
        source=None,
        weather_source=None,
        results_source=_classification(
            "1;7;Osprey;A A;Aurelia X;HYPERCAR;Classified;50;1:00:00.000;1:10.000;",
            "2;8;Vega;B B;Borealis Y;HYPERCAR;Classified;49;1:00:09.000;1:11.000;",
            "3;83;Kestrel;C C;Drakon Z;LMGT3;Retired;12;0:20:00.000;1:20.000;",
        ),
    )
    page = write(session)
    header = page.text.split("Contents")[0]
    assert header.count("Winner") == 1 and "do not name a winner" in header
    assert page.table("Results, HYPERCAR")[2][4] == "+1 lap"


def test_a_classification_alone_gives_the_header_and_the_results(
    files: Files, write: Any
) -> None:
    page = write(load(files, source=None))
    assert page.sections == ["results"]
    assert page.charts == {} and "script" not in page.data
    assert (
        "Left out for lack of data: Race story, Gaps, Strategy, Pit stops, Pace."
        in page.text
    )
    assert "Neutralisations unknown" in page.text


def test_unknown_flags_are_not_a_quiet_race(files: Files, write: Any) -> None:
    source = without_column(files.analysis, "FLAG_AT_FL")
    page = write(load(files, source=source))
    assert "Neutralisations unknown" in page.text
    assert "median cost of a green-flag stop" not in page.text
    assert "the source has no flags" in page.text


def test_a_race_without_neutralisation_says_so(files: Files, write: Any) -> None:
    source = re.sub(rb";(SF|FCY);", b";GF;", files.analysis)
    page = write(load(files, source=source))
    assert "None recorded" in page.text
    assert "Neutralisations unknown" not in page.text


def test_stops_without_a_duration_are_counted(files: Files, write: Any) -> None:
    source = without_column(files.analysis, "PIT_TIME")
    page = write(load(files, source=source))
    _, *rows = page.table("Pit stops, HYPERCAR")
    assert int(rows[0][2]) > 0
    assert {row[3] for row in rows if row[2] != "0"} == {"duration unknown"}


def test_a_partly_known_duration_is_not_a_total(files: Files, write: Any) -> None:
    session = load(files)
    laps = session.laps
    stops = laps.index[laps["CarNumber"].eq("007") & laps["PitInTime"].notna()]
    assert len(stops) > 1
    laps.loc[stops[0], "PitTime"] = pd.NaT
    row = next(r for r in write(session).table("Pit stops, HYPERCAR") if r[0] == "007")
    assert row[3].endswith("+ 1 unknown")


def test_without_classes_the_race_is_one_field(files: Files, write: Any) -> None:
    page = write(
        load(
            files,
            source=without_column(files.analysis, "CLASS"),
            results_source=without_column(files.classification, "CLASS"),
        )
    )
    assert "Classes unknown" in page.text
    assert len(page.table("Results, overall")) == 14
    assert page.sections == ALL
    assert len(page.charts) == 4  # no overview: it would be the same
    assert page.text.split("Contents")[0].count("Winner") == 1


def test_a_car_without_a_class_is_set_apart(files: Files, write: Any) -> None:
    def forget(csv: bytes) -> bytes:
        rows = csv.decode().split("\n")
        number = rows[0].split(";").index("NUMBER")
        return "\n".join(
            row.replace("LMGT3", "") if row.split(";")[number] == "19" else row
            for row in rows
        ).encode()

    winner = load(files).results.pick_classes("LMGT3")["CarNumber"].iloc[0]
    assert winner == "19"
    page = write(
        load(
            files,
            source=forget(files.analysis),
            results_source=forget(files.classification),
        )
    )
    row = page.table("Results, class unknown")[1]
    assert row[:2] == ["–", "19"] and row[4] == "–"
    header = page.text.split("Contents")[0]
    # It was the first LMGT3, so the next one is not announced in its place.
    assert "Winner, HYPERCAR" in header and header.count("Winner") == 1
    assert "do not name a winner" in header
    assert "A single car: there is no gap to show." in page.text


def test_the_top_ten_drivers_are_kept(
    files: Files, write: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("endurancepy.reporting._sections._MIN_LAPS", 1)
    page = write(load(files), sections="pace")
    assert len(page.table("Drivers, HYPERCAR")) == 11
    monkeypatch.setattr("endurancepy.reporting._sections._MIN_LAPS", 999)
    page = write(load(files), sections="pace", overwrite=True)
    assert "No driver has 999 clean laps" in page.text


def test_a_numbered_race_of_a_local_imsa_file(files: Files, write: Any) -> None:
    session = load(files, series="IMSA", name="Race 2")
    session.event = 3
    page = write(session, sections="results")
    assert page.headings[0][1] == "Round 3"
    assert "IMSA SportsCar Championship 2021, Race 2" in page.text
    assert "°C" not in page.text  # the unit of these files is not known


def test_no_weather_and_laps_only(files: Files, write: Any) -> None:
    page = write(load(files, weather_source=None, date=None))
    assert "Weather unknown" in page.text
    assert "2021, day unknown" in page.text


def test_a_section_without_data_is_named(files: Files, write: Any) -> None:
    source = without_column(files.analysis, "CROSSING_FINISH_LINE_IN_PIT", "PIT_TIME")
    page = write(load(files, source=source))
    assert "stops" not in page.sections
    assert "Left out for lack of data: Pit stops." in page.text


def test_nothing_usable_is_an_error_and_leaves_no_file(
    files: Files, tmp_path: Path
) -> None:
    path = tmp_path / "new" / "race.html"
    with pytest.raises(DataNotLoadedError, match="load"):
        ep.report(ep.get_session(2021, "WEC", "Lac d'Ambre", "Race"), path)
    header = files.analysis.split(b"\n")[0]
    empty = load(files, source=header, results_source=_classification())
    with pytest.raises(ValueError, match="no usable laps or classification"):
        ep.report(empty, path)
    with pytest.raises(ValueError, match="no data for: pace"):
        ep.report(load(files, source=None), path, sections=["pace"])
    assert not path.parent.exists()


# --- a race that may not be over --------------------------------------------
def _started(files: Files, start: dt.datetime, *, finished: bool) -> Session:
    source = files.analysis if finished else files.analysis.replace(b";FF;", b";GF;")
    hour = f"{start:%Y-%m-%d} 19:00"
    return load(files, source=source, date=hour)


def test_a_race_that_may_be_running_has_no_winner(files: Files, write: Any) -> None:
    yesterday = dt.datetime.now() - dt.timedelta(days=1)
    page = write(_started(files, yesterday, finished=False))
    assert "may not be over" in page.text and "Winner" not in page.text
    page = write(_started(files, yesterday, finished=True), overwrite=True)
    assert "can still be corrected" in page.text and "Winner" in page.text
    month = dt.datetime.now() - dt.timedelta(days=30)
    page = write(_started(files, month, finished=False), overwrite=True)
    assert "may not be over" not in page.text and "Winner" in page.text


def test_a_classification_that_stops_before_the_laps_is_ignored(
    files: Files, write: Any
) -> None:
    early = race_files(hours=0.8, start_hour=19, field=SMALL_FIELD, seed=4)
    page = write(load(files, results_source=early.classification))
    assert "stops before the laps" in page.text
    assert "Order estimated from the laps" in page.text and "Winner" not in page.text

    page = write(load(files, source=early.analysis), overwrite=True)
    assert "laps stop before the classification" in page.text
    assert "Winner" in page.text


# --- arguments --------------------------------------------------------------
def test_sections_are_chosen_by_name(files: Files, write: Any) -> None:
    assert write(load(files), sections=["pace", "results"]).sections == [
        "results",
        "pace",
    ]
    page = write(load(files), sections="stops", overwrite=True)
    assert page.sections == ["stops"] and "Left out" not in page.text


@pytest.mark.parametrize("sections", [[], ["pace", "laps"], [3], 3])
def test_unknown_sections_are_refused(files: Files, write: Any, sections: Any) -> None:
    with pytest.raises(ValueError, match="results, story, gaps, strategy, stops, pace"):
        write(load(files), sections=sections)


@pytest.mark.parametrize("name", ["Race", "Race 1", "race 2", "R", "Race2"])
def test_races_are_accepted(files: Files, write: Any, name: str) -> None:
    assert write(load(files, name=name), sections="results").sections == ["results"]


@pytest.mark.parametrize(
    "name",
    ["FP1", "Qualifying", "Hyperpole LMGT3", "Race 1 Qualifying", "Pre-Race Warm Up"],
)
def test_other_sessions_are_refused(files: Files, write: Any, name: str) -> None:
    with pytest.raises(ValueError, match="only covers races"):
        write(load(files, name=name))


def test_other_arguments_are_checked(files: Files, tmp_path: Path) -> None:
    session = load(files)
    with pytest.raises(TypeError, match="Session"):
        ep.report(session.laps, tmp_path / "race.html")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="overwrite"):
        ep.report(session, tmp_path / "race.html", overwrite=1)  # type: ignore
    with pytest.raises(ValueError, match=r"\.html"):
        ep.report(session, tmp_path / "race.pdf")


def test_an_existing_file_is_kept_unless_asked(
    files: Files, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "deep" / "race.html"
    assert ep.report(load(files), str(path), sections="results") == path
    before = path.read_bytes()
    with monkeypatch.context() as patch:
        # Refused before any computation.
        patch.setattr(reporting, "_build", lambda *_: pytest.fail("computed"))
        with pytest.raises(FileExistsError):
            ep.report(load(files), path)

    def interrupted(*_: Any, **__: Any) -> None:
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_bytes", interrupted)
        with pytest.raises(OSError, match="disk full"):
            ep.report(load(files), path, overwrite=True)
    assert path.read_bytes() == before
    assert [p.name for p in path.parent.iterdir()] == ["race.html"]
    ep.report(load(files), path, sections="stops", overwrite=True)
    assert path.read_bytes() != before


def test_the_session_is_left_as_it_was(files: Files, write: Any) -> None:
    session = load(files, results_source=None)
    laps = session.laps.copy()
    write(session)
    pd.testing.assert_frame_equal(pd.DataFrame(session.laps), pd.DataFrame(laps))
    assert session._results is None and session.laps.session is session


def test_plotly_is_asked_for_before_the_work(
    files: Files, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "plotly.graph_objects", None)
    monkeypatch.setattr(reporting, "_build", lambda *_: pytest.fail("computed"))
    with pytest.raises(ImportError, match=r'pip install "endurancepy\[interactive\]"'):
        ep.report(load(files), tmp_path / "race.html")
