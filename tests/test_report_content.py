"""What the report explains: flags, night, drivers, colours and the shape of charts."""

from __future__ import annotations

import datetime as dt
from base64 import b64decode
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.plotting import CLASS_COLORS
from invented_race import SMALL_FIELD, Files, load, race_files, small_race
from invented_race import without_column as without
from report_page import Page, read

pytest.importorskip("plotly.graph_objects")

GF, FF = "GF", "FF"


@pytest.fixture(scope="module")
def files() -> Files:
    return race_files(hours=1.5, start_hour=19, field=SMALL_FIELD, seed=4)


@pytest.fixture(scope="module")
def full(files: Files, tmp_path_factory: pytest.TempPathFactory) -> Page:
    return read(load(files), tmp_path_factory.mktemp("report"))


@pytest.fixture
def write(tmp_path: Path) -> Any:
    return lambda session, **options: read(session, tmp_path, **options)


def _fact(page: Page, name: str, following: str) -> str:
    return page.header.split(f" {name} ")[1].split(f" {following} ")[0]


# --- flags ------------------------------------------------------------------
def _flagged(*flags: str) -> Files:
    laps = [(100.0 * n, flag) for n, flag in enumerate(flags, 1)]
    return small_race({"1": laps, "2": [(s + 1, flag) for s, flag in laps]})


@pytest.mark.parametrize(
    ("flags", "lost", "expected"),
    [
        (
            [GF, "SF", GF, "FCY", "FCY", GF, FF],
            (),
            # Each from the first crossing under the flag to the next green one.
            "Safety car × 1 (2 min), Full course yellow × 1 (3 min). Durations "
            "estimated from the crossings of the line",
        ),
        ([GF, GF, FF], (), "None recorded"),
        (["", GF, FF], (), "None recorded, but 2 laps have no flag"),
        (
            [GF, "???", FF],
            (),
            "None recorded. Unknown flag codes: ???",
        ),
        (
            ["???", "???"],
            (),
            "Neutralisations unknown: the flag codes of the source are not known (???)",
        ),
        (["", ""], (), "Neutralisations unknown: the source has no flags"),
        (
            [GF, "SF", FF],
            ("ELAPSED",),
            "Safety car × 1 (2 min). Durations estimated from the crossings of the "
            "line",
        ),
        (
            [GF, "SF", FF],
            ("ELAPSED", "LAP_TIME"),
            "Safety car: recorded, but the source has no elapsed times, so their "
            "number and duration are unknown",
        ),
        ([GF, GF, FF], ("ELAPSED",), "None recorded"),
    ],
)
def test_neutralisations_are_told_apart_from_what_is_unknown(
    write: Any, flags: list[str], lost: tuple[str, ...], expected: str
) -> None:
    race = _flagged(*flags)
    source = without(race.analysis, *lost)
    session = load(race, source=source, results_source=None, weather_source=None)
    assert _fact(write(session), "Neutralisations", "Weather") == expected


def test_no_laps_is_not_a_lack_of_flags(files: Files, write: Any) -> None:
    page = write(load(files, source=None))
    expected = "Neutralisations unknown: there are no laps"
    assert _fact(page, "Neutralisations", "Weather") == expected


def test_a_band_missing_from_a_class_is_explained(full: Page) -> None:
    assert "a short neutralisation between two of its crossings has no band" in (
        full.text
    )


# --- night ------------------------------------------------------------------
def test_the_hours_of_the_night_are_given(files: Files, full: Page, write: Any) -> None:
    night = "Night: 20:00 to 06:00 local time"
    assert (
        full.text.count(night) == 4
    )  # two kinds of charts, and two classes of drivers
    assert "whatever the daylight" in full.text
    day = race_files(hours=1.5, start_hour=10, field=SMALL_FIELD, seed=4)
    assert "Night" not in write(load(day)).text


# --- drivers ----------------------------------------------------------------
def test_the_best_lap_of_a_driver_is_official(files: Files, write: Any) -> None:
    session = load(files)
    page = write(session, sections="pace")
    header, *rows = page.table("Drivers, HYPERCAR")
    assert header[:6] == [
        *("Rank", "Driver", "Car", "Clean laps", "Median lap", "Best official lap")
    ]
    laps = session.laps
    marked = laps[laps["IsPersonalBest"].fillna(False).astype(bool)]
    official = {(lap.Driver, lap.CarNumber): lap.LapTime for lap in marked.itertuples()}
    expected = {key: ep.format_laptime(time) for key, time in official.items()}
    assert [row[5] for row in rows] == [
        expected.get((row[1], row[2]), "–") for row in rows
    ]
    assert {"–"} < {row[5] for row in rows}
    summary = ep.driver_summary(session)
    clean = {(r.Driver, r.CarNumber): r.Laps for r in summary.itertuples()}
    assert all(10 <= int(row[3]) < clean[row[1], row[2]] for row in rows)


def test_a_driver_has_no_best_lap_without_the_markers(files: Files, write: Any) -> None:
    source = without(files.analysis, "LAP_IMPROVEMENT")
    _, *rows = write(load(files, source=source)).table("Drivers, HYPERCAR")
    assert rows and {row[5] for row in rows} == {"–"}


def test_missing_driver_names_are_said_to_be_missing(files: Files, write: Any) -> None:
    source = without(files.analysis, "DRIVER_NAME")
    page = write(load(files, source=source), sections="pace")
    assert "Driver data unavailable: the source does not name the drivers" in page.text
    assert "No driver has" not in page.text


# --- charts -----------------------------------------------------------------
def _values(values: Any) -> list[float]:
    """The points of a trace, which recent versions of Plotly write as base64."""
    if isinstance(values, dict):
        return np.frombuffer(b64decode(values["bdata"]), values["dtype"]).tolist()
    return list(values)


def _pack(count: int = 6, laps: int = 20) -> dict[str, list[tuple[float, str]]]:
    return {
        str(car): [((100 + car / 10) * n, GF) for n in range(1, laps)]
        + [((100 + car / 10) * laps, FF)]
        for car in range(1, count + 1)
    }


def test_a_car_far_behind_does_not_squash_the_others(write: Any) -> None:
    cars = _pack()
    cars["9"] = [(100.0, GF), (60000.0, GF), (60100.0, FF)]
    race = small_race(cars, classes={"6": "LMP2", "9": "LMP2"})
    page = write(load(race, results_source=None, weather_source=None))
    chart = page.charts["story-all-data"]
    low, high = chart["layout"]["yaxis"]["range"]
    assert -60 < low < -4 and 4 < high < 60
    assert "Car 9 is far behind and leaves the frame" in page.text
    far = next(trace for trace in chart["data"] if trace["name"] == "9")
    assert min(_values(far["y"])) < -50000  # still there, for who zooms out


def test_an_ordinary_field_is_drawn_whole(full: Page) -> None:
    assert "range" not in full.charts["story-all-data"]["layout"]["yaxis"]
    assert "leaves the frame" not in full.text


def test_unknown_classes_have_their_own_colours(write: Any) -> None:
    classes = {str(n): f"C{n}" for n in range(1, 7)} | {"7": "HYPERCAR"}
    race = small_race(_pack(7), classes=classes)
    session = load(race, results_source=None, weather_source=None)
    page = write(session)
    entries = {
        trace["name"]: trace["line"]["color"]
        for trace in page.charts["story-all-data"]["data"]
        if trace.get("showlegend") is not False
    }
    assert set(entries) == set(classes.values()) and len(set(entries.values())) == 7
    assert entries["HYPERCAR"] == CLASS_COLORS["HYPERCAR"]
    assert "#777777" not in entries.values()
    for name, color in entries.items():
        assert f'style="--class:{color}"><h3>{name}</h3>' in page.source
    assert write(session).source.count("--class:#777777") == 0


def test_the_labels_of_the_bands_are_above_the_lines(full: Page) -> None:
    for name in ("story-all", "gaps-1", "gaps-2"):
        layout = full.charts[f"{name}-data"]["layout"]
        labels = [
            a for a in layout["annotations"] if a["text"] in ("Safety car", "FCY")
        ]
        assert labels and all(a["yanchor"] == "bottom" for a in labels)
        highest = max(a.get("yshift", 0) for a in labels)
        assert 0 < highest <= layout["margin"]["t"] - 20


def test_the_charts_are_explained_in_plain_words(full: Page) -> None:
    assert "Coloured bands" in full.text and "median" in full.text
    assert full.text.count("Coloured bands") == 2


def test_the_day_is_known_without_the_time_of_day(files: Files, write: Any) -> None:
    source = without(files.analysis, "HOUR")
    page = write(load(files, source=source, date=dt.date(2021, 6, 12)))
    assert "12 June 2021, start time unknown" in page.header
    assert pd.isna(load(files, source=source).start)
