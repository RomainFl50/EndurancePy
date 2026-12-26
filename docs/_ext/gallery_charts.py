"""Run the code of the gallery page on an invented race. Nothing here needs Sphinx.

The race comes from ``tests/invented_race.py``: no team, driver or result is real.
"""

from __future__ import annotations

import os
import pickle
import re
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Any

import endurancepy as ep
from endurancepy import plotting
from endurancepy.reporting import _charts

if TYPE_CHECKING:
    import plotly.graph_objects as go

_TESTS = Path(__file__).parents[2] / "tests"

#: Class -> (cars, lap time in seconds, laps between two stops).
FIELD = {"HYPERCAR": (10, 100.0, 33), "LMGT3": (8, 112.0, 30)}
#: The race of the page. Who opens its report alone reads twice that it is invented.
EVENT, NAME = "Lac d'Ambre (invented race)", "Invented Race"
#: The seed of each race of the invented season. The race of the page is the first one.
SEASON = (7, 3, 24, 5, 15)

#: What a report says of any race, and what is true of this one: pattern -> text. Each
#: pattern is found exactly once, or the build stops.
_CORRECTIONS = {
    # The championship is as invented as the race.
    r'(?<=<p class="overline">)FIA World Endurance Championship(?= )': (
        "Invented Endurance Championship"
    ),
    r"(?<= )\(WEC\) (?=– Race report</title>)": "",
    # The source. No date either: the page must not change with the day of the build.
    r"<p>Source: timing data by Al Kamel Systems\. (Made with EndurancePy \S+)"
    r" on \d+ [A-Z][a-z]+ \d{4}\.</p>": (
        r"<p>The timing data of this report is fictional and was generated for this "
        r"example. All teams, drivers and results are invented. \1.</p>"
    ),
}


def invented_data() -> dict[str, Any]:
    """What the code of the page can use, besides its own variables.

    The races are new objects each time: a piece of code cannot change the next one.
    """
    races = pickle.loads(_pickled_races())
    return {
        "ep": ep,
        "plotting": plotting,
        "session": races[0],
        "rounds": [race.results.pick_classes("HYPERCAR") for race in races],
    }


@lru_cache(maxsize=1)
def _pickled_races() -> bytes:
    """The loaded races. Reading them back is much faster than parsing them again."""
    if str(_TESTS) not in sys.path:
        sys.path.append(str(_TESTS))
    from invented_race import load, race_files

    with ep.Cache.disabled():  # an invented race has no place in the user's cache
        races = [
            load(
                race_files(hours=6, start_hour=16, field=FIELD, seed=seed),
                event=EVENT,
                name=NAME,
            )
            for seed in SEASON
        ]
    return pickle.dumps(races)


def run(code: str) -> dict[str, Any]:
    """The variables after ``code``, which starts from the invented data only."""
    names = invented_data()
    exec(compile(code, "gallery.md", "exec"), names)
    return names


def draw(code: str) -> go.Figure:
    """The figure that ``code`` leaves in ``fig``."""
    fig = run(code).get("fig")
    if fig is None or not fig.data:
        raise ValueError(f"This code draws no chart in `fig`:\n{code}")
    return fig


def chart_html(code: str, name: str, caption: str) -> str:
    """The chart of ``code``, with the page layout that the report uses."""
    fig = draw(code)
    # Put the labels of the bands above the lines, as the report does.
    for label in fig.layout.annotations:
        label.update(yanchor="bottom", yshift=-(label.yshift or 0))
        if label.text == "Chequered":  # the last lap: a phone would cut it
            label.update(xanchor="right", yshift=16)
    return _charts.html(fig, name, caption)


def write_report(code: str, target: Path) -> None:
    """Run ``code``, which writes a report named like ``target``, and publish it."""
    with tempfile.TemporaryDirectory() as folder:
        with _working_in(folder):
            run(code)
        page = (Path(folder) / target.name).read_text(encoding="utf-8")
    target.write_text(_as_example(page), encoding="utf-8", newline="\n")


def _as_example(page: str) -> str:
    """The report of the invented race: it says so, and is the same at each build."""
    for pattern, text in _CORRECTIONS.items():
        page, found = re.subn(pattern, text, page)
        if found != 1:
            raise ValueError(f"Found {found} times in the example report: {pattern}")
    # Each report has a random nonce.
    [nonce] = set(re.findall(r'<script nonce="([^"]+)"', page))
    fixed = page.replace(nonce, "")
    return page.replace(nonce, sha256(fixed.encode()).hexdigest()[:22])


@contextmanager
def _working_in(folder: str) -> Iterator[None]:
    before = os.getcwd()
    os.chdir(folder)
    try:
        yield
    finally:
        os.chdir(before)
