"""The sections of a report. Each one is empty when the race has no data for it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pandas as pd

from endurancepy._types import is_unclassified
from endurancepy.core import Laps, _best_lap_times
from endurancepy.drivers import day_night_pace
from endurancepy.pit_cost import pit_stop_cost
from endurancepy.reporting import _charts, _page
from endurancepy.reporting._classes import RaceClass
from endurancepy.reporting._crossings import lost_at_the_end, with_known_leaders
from endurancepy.reporting._page import DASH, Row
from endurancepy.reporting._race import NIGHT, Race
from endurancepy.strategy import (
    _PACE_COLUMNS,
    _is_clean,
    _typed_laps,
    driver_summary,
    lead_changes,
    pit_stops,
)
from endurancepy.utils import format_laptime, format_timedelta

#: Drivers with fewer clean laps have no representative median.
_MIN_LAPS = 10
_TOP_DRIVERS = 10

#: The laps behind every pace figure of the report.
_CLEAN = (
    "Clean laps have no pit entry or exit and start and end under green; the opening "
    "lap is left out."
)
_NO_FLAGS = (
    " Here the source has no flags, so slow laps under a neutralisation are among them."
)
_BANDS = (
    " Coloured bands: neutralisations, by the flag shown as the first car of the chart "
    "completes each lap. So a short neutralisation between two of its crossings has no "
    "band, while the top of the page counts those that any car saw."
)
_NIGHT = "Night: {:02.0f}:00 to {:02.0f}:00 local time".format(*NIGHT)


def _text(value: Any) -> str:
    return DASH if pd.isna(value) or not str(value).strip() else str(value)


def _crew(value: Any) -> str:
    return "" if pd.isna(value) else str(value).replace("; ", ", ")


def _where(klass: RaceClass) -> str:
    return klass.name if klass.known else klass.name.lower()


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _bands(race: Race) -> str:
    """What the bands of a chart mean, for those that the race can have."""
    night = f" {_NIGHT}, whatever the daylight." if race.has_night else ""
    return ("" if race.flag_gap else _BANDS) + night


def _by_class(
    race: Race,
    name: str,
    title: str,
    intro: str,
    build: Callable[[RaceClass, int], str],
    whole: str = "",
) -> str:
    """A section with one block per class, or nothing if there is no data at all.

    ``whole`` is the part about all the classes, above the blocks.
    """
    bodies = [build(klass, n) for n, klass in enumerate(race.classes, 1)]
    if not whole and not any(bodies):
        return ""
    parts, blocks = {}, []
    for n, (klass, body) in enumerate(zip(race.classes, bodies, strict=True), 1):
        anchor = f"{name}-class-{n}"
        parts[anchor] = klass.name
        body = body or _page.paragraph("No data for this class.")
        blocks.append(_page.block(anchor, klass.name, klass.color, body))
    return _page.section(name, title, intro, whole + "".join(blocks), parts)


# --- results ----------------------------------------------------------------
def results(race: Race) -> str:
    title = "Results" if race.published else "Estimated order"
    if not race.published:
        intro = "Estimated from the laps, by distance then time."
    elif race.running:
        intro = "The latest published classification. The race may not be over."
    elif race.early:
        intro = "The published classification, which is not the final one."
    else:
        intro = "The published classification. Cars that are not classified come last."
    return _by_class(
        race,
        "results",
        title,
        intro,
        lambda klass, _: _results_table(race, klass, title),
    )


def _results_table(race: Race, klass: RaceClass, title: str) -> str:
    rows = klass.results
    if rows.empty:
        return ""
    places, first = klass.places, klass.first
    # With a doubt about the first car, only the published places are certain.
    place = "Overall" if klass.doubt else "Pos."
    headers = [place, "Car", "Team and crew", "Laps", "Gap", "Best lap"]
    if race.published:
        headers.append("Status")

    lines = []
    ranked = rows.assign(_place=places, _out=is_unclassified(rows["Status"]))
    if not race.published and first is not None:
        # Across a stoppage of the session clock, the times give no gap.
        lost = rows["CarNumber"].map(lost_at_the_end(race.laps))
        level = lost.eq(lost[first.name])
        ranked["Time"] = ranked["Time"].where(level)
    for _, car in ranked.sort_values(["_out", "_place"], kind="stable").iterrows():
        cells: list[str | tuple[str, str]] = [
            _text(car["_place"]),
            _text(car["CarNumber"]),
            (_team(car), _crew(car["Crew"])),
            _text(car["Laps"]),
            _gap(car, first),
            format_laptime(car["BestLapTime"]) or DASH,
        ]
        if race.published:
            cells.append(_text(car["Status"]))
        lines.append(Row(cells, muted=bool(car["_out"])))
    return _page.table(
        f"{title}, {_where(klass)}",
        headers,
        lines,
        numeric=(place, "Laps", "Gap", "Best lap"),
        row_header="Car",
        kind="wide titled",
    )


def _team(car: Any) -> str:
    """The team and its car, as far as they are known."""
    model = car["Vehicle"] if pd.notna(car["Vehicle"]) else car["Manufacturer"]
    known = [str(v) for v in (car["TeamName"], model) if pd.notna(v)]
    return " · ".join(known) or DASH


def _gap(car: Any, first: Any) -> str:
    """Gap of a classified car to the first one, in laps or in time."""
    if first is None or pd.isna(car["_place"]) or car["_place"] == 1:
        return DASH
    if pd.isna(car["Laps"]) or pd.isna(first["Laps"]):
        return DASH
    laps = int(first["Laps"] - car["Laps"])
    if laps:
        return f"+{_plural(laps, 'lap')}" if laps > 0 else DASH
    gap = car["Time"] - first["Time"]
    return f"+{format_timedelta(gap)}" if gap >= pd.Timedelta(0) else DASH


# --- charts -----------------------------------------------------------------
def _class_charts(
    laps: Laps, name: str, caption: str, draw: _charts.ClassChart, alone: str = ""
) -> Callable[[RaceClass, int], str]:
    """What builds the chart of each class. ``alone`` is said of a single car."""

    def build(klass: RaceClass, number: int) -> str:
        if klass.laps.empty:
            return ""
        if alone and klass.laps["CarNumber"].nunique() == 1:
            return _page.paragraph(alone)
        fig = draw(_charts.of_class(laps, klass), klass)
        return _charts.html(fig, f"{name}-{number}", caption)

    return build


def story(race: Race) -> str:
    if race.laps["Time"].isna().all():
        return ""
    laps = _charts.chart_laps(race)
    whole = ""
    if len(race.classes) > 1:
        fig, far = _charts.overview(laps, race)
        whole = _charts.html(
            fig, "story-all", "All classes: time gained or lost on one constant pace"
        )
        if far:
            whole += _page.paragraph(_far_text(far))
    intro = (
        "A rising line gains time, a falling line loses it. The level line is an "
        "imaginary car. In a class, it drives every lap in the median time of the "
        "cars: half of them were faster on that lap, half slower. Its pace is adjusted "
        "to start and finish level with the first car. With all the classes, it "
        "repeats the median lap of the whole field. The first five cars of a class "
        "are drawn: choose another one in the legend to add it."
    )
    if race.flag_gap:
        intro += " Neutralisations unknown: slow laps can be due to one."
    intro += _bands(race)
    return _by_class(
        race,
        "story",
        "Race story",
        intro,
        _class_charts(
            laps,
            "story",
            "Time against the median pace of the class",
            _charts.trace,
            alone="A single car: there is no pace of the class to compare it with.",
        ),
        whole,
    )


def _far_text(cars: list[str]) -> str:
    one = len(cars) == 1
    return (
        f"{'Car' if one else 'Cars'} {', '.join(cars)} {'is' if one else 'are'} far "
        f"behind and {'leaves' if one else 'leave'} the frame, so that the others can "
        "be told apart. The button of the chart shows every car."
    )


def gaps(race: Race) -> str:
    laps = _charts.chart_laps(race)
    return _by_class(
        race,
        "gaps",
        "Gaps",
        "Time behind the first car to complete each lap. That car can change, for "
        "instance when the leader stops." + _bands(race),
        _class_charts(
            laps,
            "gaps",
            "Gap to the leader, lap by lap",
            _charts.gaps,
            alone="A single car: there is no gap to show.",
        ),
    )


def strategy(race: Race) -> str:
    laps = _charts.chart_laps(race)
    return _by_class(
        race,
        "strategy",
        "Strategy",
        "One bar per stint, in finishing order. A triangle marks a driver change. "
        "Point at a bar or tap it for its drivers and the stop that ended it.",
        _class_charts(laps, "strategy", "Stints of every car", _charts.strategy),
    )


# --- stops ------------------------------------------------------------------
def stops(race: Race) -> str:
    visits = pit_stops(race.laps)
    if visits.empty:
        return ""
    costs = pit_stop_cost(race.laps)

    def build(klass: RaceClass, _: int) -> str:
        cars = _cars(klass)
        if not cars:
            return ""
        own = visits[visits["CarNumber"].isin(cars)]
        return _stop_cost(race, costs[costs["CarNumber"].isin(cars)]) + _stops_table(
            klass, cars, own
        )

    return _by_class(
        race,
        "stops",
        "Pit stops",
        "Every visit to the pits counts, penalties and repairs included. The time of "
        "the last one is often unknown for a car that retired. The cost of a stop is "
        "estimated: its in-lap and out-lap, minus two normal laps of the car.",
        build,
    )


def _cars(klass: RaceClass) -> dict[str, str]:
    """Car -> team, for the cars that have laps, in finishing order."""
    laps = klass.laps.drop_duplicates("CarNumber")
    teams = dict(zip(laps["CarNumber"], laps["Team"].map(_text), strict=True))
    order = [car for car in klass.results["CarNumber"].dropna() if car in teams]
    return {car: teams[car] for car in dict.fromkeys([*order, *teams])}


def _stop_cost(race: Race, costs: pd.DataFrame) -> str:
    green = costs.loc[costs["Neutralised"].eq(False).fillna(False), "Cost"].dropna()
    if len(green):
        return _page.figure_of(
            format_timedelta(green.median(), millis=False),
            f"median cost of a green-flag stop (from {_plural(len(green), 'stop')})",
        )
    reason = race.flag_gap or "no complete one"
    return _page.paragraph(f"Cost of a stop under green unknown: {reason}.")


def _stops_table(klass: RaceClass, cars: dict[str, str], visits: pd.DataFrame) -> str:
    rows = []
    for car, team in cars.items():
        times = visits.loc[visits["CarNumber"] == car, "PitTime"]
        rows.append(Row([car, team, str(len(times)), _time_in_pits(times)]))
    return _page.table(
        f"Pit stops, {_where(klass)}",
        ["Car", "Team", "Stops", "Time in the pits"],
        rows,
        numeric=("Stops", "Time in the pits"),
        row_header="Car",
        kind="titled",
    )


def _time_in_pits(times: pd.Series) -> str:
    known = times.dropna()
    if times.empty:
        return DASH
    if known.empty:
        return "duration unknown"
    total = format_timedelta(known.sum(), millis=False)
    missing = len(times) - len(known)
    return f"{total} + {missing} unknown" if missing else total


# --- pace -------------------------------------------------------------------
def pace(race: Race) -> str:
    if race.laps["LapTime"].isna().all():
        return ""
    clean = _clean_laps(race.laps)
    drivers = _drivers(race.laps, clean)
    in_class = any(c.known for c in race.classes)
    led = lead_changes(
        with_known_leaders(race.laps, in_class=in_class), in_class=in_class
    )

    def build(klass: RaceClass, _: int) -> str:
        cars = _cars(klass)
        own = drivers[drivers["CarNumber"].isin(cars)].head(_TOP_DRIVERS)
        return _drivers_table(klass, own) + _led_table(
            klass, cars, led[led["Leader"].isin(cars)]
        )

    return _by_class(
        race,
        "pace",
        "Pace",
        _CLEAN + (_NO_FLAGS if race.laps["TrackStatus"].isna().all() else ""),
        build,
        _class_pace(race, clean) + _fastest_laps(race),
    )


def _clean_laps(laps: Laps) -> pd.Index:
    """The laps behind the medians of ``driver_summary``, as labels of ``laps``."""
    typed = _typed_laps(laps, required=("CarNumber",), optional=_PACE_COLUMNS)
    assert typed is not None  # a session always has its columns
    return laps.index[typed.index[_is_clean(typed) & typed["_FullyGreen"]]]


def _class_pace(race: Race, clean: pd.Index) -> str:
    laps = _charts.chart_laps(race)
    quick = [
        laps.loc[klass.laps.index.intersection(clean)].pick_quicklaps()
        for klass in race.classes
    ]
    return _charts.html(
        _charts.pace(pd.concat(quick), race),
        "pace-all",
        "Clean laps within 107% of the best one of their class",
    )


def _fastest_laps(race: Race) -> str:
    rows = []
    for klass in race.classes:
        lap = klass.laps.pick_fastest()
        if lap is not None:
            rows.append(
                Row(
                    [
                        klass.name,
                        format_laptime(lap["LapTime"]),
                        _text(lap["Driver"]),
                        _text(lap["CarNumber"]),
                        str(int(lap["LapNumber"])),
                    ]
                )
            )
    if not rows:
        return ""
    return _page.table(
        "Fastest lap of each class" if len(race.classes) > 1 else "Fastest lap",
        ["Class", "Lap time", "Driver", "Car", "On lap"],
        rows,
        numeric=("Lap time", "Car", "On lap"),
        row_header="Class",
    )


def _drivers(laps: Laps, clean: pd.Index) -> pd.DataFrame:
    """Drivers with enough clean laps, by median, with day and night if both exist.

    ``Official`` is the best lap among those that the officials marked, if any.
    """
    keys = ["CarNumber", "Driver"]
    counted = laps.loc[clean].groupby(keys).size().rename("_clean").reset_index()
    table = driver_summary(laps).merge(counted, on=keys)
    table = table[table["_clean"] >= _MIN_LAPS]
    best = laps[keys].assign(Official=_best_lap_times(laps))
    if laps["IsPersonalBest"].isna().all():
        best["Official"] = pd.NaT
    best = best.dropna().groupby(keys)["Official"].min().reset_index()
    table = table.merge(best, on=keys, how="left")
    split = day_night_pace(laps, night_start=NIGHT[0], night_end=NIGHT[1])
    if split["DayMedianLap"].notna().any() and split["NightMedianLap"].notna().any():
        table = table.merge(split[[*keys, "DayMedianLap", "NightMedianLap"]], on=keys)
    return table.sort_values(["MedianLap", *keys], kind="stable")


def _drivers_table(klass: RaceClass, drivers: pd.DataFrame) -> str:
    if klass.laps["Driver"].isna().all():
        return _page.paragraph(
            "Driver data unavailable: the source does not name the drivers."
        )
    if drivers.empty:
        return _page.paragraph(f"No driver has {_MIN_LAPS} clean laps in this class.")
    times = {"Median lap": "MedianLap", "Best official lap": "Official"}
    note = "Best official lap: the one that the officials marked, for whoever set it."
    if "NightMedianLap" in drivers:
        times |= {"Day median": "DayMedianLap", "Night median": "NightMedianLap"}
        note += f" {_NIGHT}."
    rows = [
        Row(
            [
                str(rank),
                _text(driver["Driver"]),
                _text(driver["CarNumber"]),
                str(driver["_clean"]),
                *(format_laptime(driver[column]) or DASH for column in times.values()),
            ]
        )
        for rank, (_, driver) in enumerate(drivers.iterrows(), 1)
    ]
    return _page.table(
        f"Drivers, {_where(klass)}: lowest median laps, "
        f"with {_MIN_LAPS} clean laps or more",
        ["Rank", "Driver", "Car", "Clean laps", *times],
        rows,
        numeric=("Rank", "Car", "Clean laps", *times),
        row_header="Driver",
    ) + _page.paragraph(note)


def _share(part: float) -> str:
    return "< 1%" if part < 0.01 else f"{100 * part:.0f}%"


def _led_table(klass: RaceClass, cars: dict[str, str], led: pd.DataFrame) -> str:
    if led.empty:
        return ""
    laps = led.groupby("Leader", sort=False)["Laps"].sum()
    laps = laps.sort_values(ascending=False, kind="stable")
    rows = [
        Row([car, cars[car], str(count), _share(count / laps.sum())])
        for car, count in laps.items()
    ]
    return _page.table(
        f"Laps led, {_where(klass)}",
        ["Car", "Team", "Laps led", "Share"],
        rows,
        numeric=("Laps led", "Share"),
        row_header="Car",
    )
