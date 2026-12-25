"""Strategy charts: stints and pit stops."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from endurancepy.plotting._common import (
    _car_axis_height,
    _car_sort_key,
    _clean_car_series,
    _clean_class_series,
    _format_seconds_list,
    _has_columns,
    _import_go,
    _is_flag,
    _laps_frame,
    _prep,
    _to_timedelta_series,
)
from endurancepy.plotting._highlight import (
    _blank,
    _checked_highlight,
    _choose,
)
from endurancepy.plotting.colors import (
    DEFAULT_COLOR,
    get_class_color,
)

if TYPE_CHECKING:
    import plotly.graph_objects as go


#: Height in pixels of a car's row that leaves room for text inside the bars.
_LABELLED_ROW = 28

#: Legend entry of the cars that ``highlight`` leaves in grey.
_OTHER_CARS = "Other cars"

#: No-break spaces that keep a label clear of the driver-change carets around it.
_CARET_GAP = "\u00a0\u00a0"


def _stint_stops(frame: pd.DataFrame) -> dict[tuple[str, int], tuple[str, str]]:
    """``(car, stint)`` -> label and hover line of the stop that ended it."""
    if "PitInTime" not in frame.columns:
        return {}
    # A blank text is not a time in the pits, so it is not a stop either.
    in_lap = _to_timedelta_series(frame["PitInTime"]).notna()
    stops = frame[in_lap].sort_values("_lap", kind="stable")
    if "PitTime" in stops.columns:
        durations = _to_timedelta_series(stops["PitTime"])
        seconds = durations.dt.total_seconds().to_numpy(dtype="float64")
    else:
        seconds = np.full(len(stops), np.nan)

    found: dict[tuple[str, int], tuple[str, str]] = {}
    for car, stint, lap, short, exact in zip(
        stops["_car"],
        stops["_stint"],
        stops["_lap"],
        _format_seconds_list(seconds, millis=False),
        _format_seconds_list(seconds),
        strict=True,
    ):
        # One stop ends a stint, but a hand-made table can hold several.
        label, hover = found.get((car, stint), ("", ""))
        found[car, stint] = (
            " + ".join(filter(None, (label, short))),
            f"{hover}<br>Pit stop on lap {lap}: {exact or 'N/A'}",
        )
    return found


def plot_strategy(
    source: Any,
    *,
    title: str = "Race strategy",
    show_driver_changes: bool = True,
    show_stop_durations: bool = False,
    highlight: bool | int | str | Iterable[str | int] = False,
) -> go.Figure:
    """Stint / strategy chart: one bar per stint, per car, coloured by class.

    Parameters
    ----------
    source:
        A loaded :class:`~endurancepy.core.Session` or a
        :class:`~endurancepy.core.Laps` table.
    title:
        Figure title.
    show_driver_changes:
        Mark each driver change (a stint that starts with a different driver) with
        a caret at the stint's first lap.
    show_stop_durations:
        Write the time in the pits (``PitTime``) at the end of the stint that the
        stop closes. Labels too wide for their bar are hidden until you zoom in.
    highlight:
        Give a few cars their own colour, the same as in :func:`plot_race_trace`,
        where the argument is described. From the seventh car on, the colours come
        back with a pattern; from the 25th, both do. The others stay visible, in
        grey, and the rows are in finishing order. A highlighted car that has laps
        but no stint is named on the chart. A ``source`` without any lap gives an
        empty figure.

    Each car gets a horizontal bar per stint along the lap axis; the gaps/borders
    between a car's bars mark its pit stops. Bars are coloured by class (one
    legend entry per class, click to toggle) and the hover shows the stint's
    driver(s), lap range and the stop that ended it (``N/A`` when its duration is
    unknown). Returns a :class:`plotly.graph_objects.Figure`.

    Raises ``ValueError`` if ``show_stop_durations`` is not a boolean, or for a
    ``highlight`` that :func:`plot_race_trace` would refuse.
    """
    go = _import_go()
    if not _is_flag(show_stop_durations):
        raise ValueError(
            f"show_stop_durations must be True or False, not {show_stop_durations!r}"
        )
    wanted = _checked_highlight(highlight)
    chosen = _choose(wanted, source, _prep(source)) if wanted else None
    frame = _laps_frame(source)
    if frame.empty or not _has_columns(frame, "CarNumber", "LapNumber", "Stint"):
        return _blank(go.Figure(layout={"title": title}), chosen)

    frame = frame.dropna(subset=["CarNumber", "LapNumber", "Stint"])
    if frame.empty:
        return _blank(go.Figure(layout={"title": title}), chosen)

    frame = frame.copy()
    frame["_car"] = _clean_car_series(frame["CarNumber"])
    frame["_klass"] = _clean_class_series(frame)
    frame["_stint"] = frame["Stint"].astype(int)
    frame["_lap"] = frame["LapNumber"].astype(int)
    frame["_drv"] = (
        frame["Driver"].astype("object").where(frame["Driver"].notna(), "").astype(str)
        if "Driver" in frame.columns
        else ""
    )

    # Collapse to one row per (car, stint): lap span, lap count, class.
    stints = (
        frame.groupby(["_car", "_stint"], sort=True)
        .agg(
            first=("_lap", "min"),
            last=("_lap", "max"),
            laps=("_lap", "size"),
            klass=("_klass", "last"),
        )
        .reset_index()
    )

    # Fast driver deduplication per (car, stint), avoiding slow groupby lambdas.
    drv_rows = frame.loc[
        frame["_drv"] != "", ["_car", "_stint", "_drv"]
    ].drop_duplicates()
    if drv_rows.empty:
        stints["drivers"] = ""
    else:
        drv_map = (
            drv_rows.groupby(["_car", "_stint"], sort=False)["_drv"]
            .agg("; ".join)
            .to_dict()
        )
        stints["drivers"] = [
            drv_map.get((c, s), "")
            for c, s in zip(stints["_car"], stints["_stint"], strict=True)
        ]

    stops = _stint_stops(frame)
    ended = [
        stops.get(key, ("", ""))
        for key in zip(stints["_car"], stints["_stint"], strict=True)
    ]
    stints["label"] = [label for label, _ in ended]
    stints["hover"] = [hover for _, hover in ended]

    # Order the car axis by class, then numeric car number (top-down).
    car_class = stints.groupby("_car")["klass"].last()
    cars = sorted(car_class.index, key=lambda c: (str(car_class[c]), _car_sort_key(c)))
    stints["name"] = stints["klass"].astype(str)
    names = sorted(stints["name"].unique())
    if chosen:
        cars = [car for car in chosen.order if car in car_class.index]
        own = stints["_car"].isin(chosen.cars)
        stints["name"] = stints["_car"].where(own, _OTHER_CARS)
        present = set(stints["name"])
        names = [n for n in (*chosen.cars, _OTHER_CARS) if n in present]

    klass = "%{customdata[6]}" if chosen else "%{fullData.name}"
    traces: list[dict[str, Any]] = []
    for name in names:
        rows = stints[stints["name"] == name]
        look = chosen.look(name) if chosen else None
        if look:
            color = look[0]
        else:
            color = DEFAULT_COLOR if chosen else get_class_color(name)
        first = rows["first"].to_numpy(dtype=np.int32)
        last = rows["last"].to_numpy(dtype=np.int32)
        customdata = list(
            zip(
                rows["_stint"].tolist(),
                rows["drivers"].tolist(),
                rows["laps"].astype(int).tolist(),
                first.tolist(),
                last.tolist(),
                rows["hover"].tolist(),
                # The name of the trace is no longer the class.
                *([rows["klass"].tolist()] if chosen else []),
                strict=True,
            )
        )
        traces.append(
            {
                "type": "bar",
                "y": rows["_car"].tolist(),
                "x": (last - first + 1).tolist(),  # bar length in laps
                "base": first.tolist(),  # first lap of the stint
                "orientation": "h",
                "name": name,
                "legendgroup": name,
                "marker": {
                    "color": color,
                    "line": {"color": "rgba(255,255,255,0.55)", "width": 0.75},
                },
                "customdata": customdata,
                "hovertemplate": (
                    f"Car %{{y}} · {klass}<br>"
                    "Stint %{customdata[0]} — laps %{customdata[3]}–%{customdata[4]} "
                    "(%{customdata[2]})<br>"
                    "%{customdata[1]}%{customdata[5]}<extra></extra>"
                ),
            }
        )
        if look:
            traces[-1]["marker"]["pattern"] = {"shape": look[2]}
        if show_stop_durations:
            traces[-1] |= {
                "text": [
                    text and f"{_CARET_GAP}{text}{_CARET_GAP}" for text in rows["label"]
                ],
                "textposition": "inside",
                "insidetextanchor": "end",
                "textangle": 0,
            }

    lap_title = "Lap number"
    if show_driver_changes:
        ordered = stints.sort_values(["_car", "_stint"])
        previous = ordered.groupby("_car")["drivers"].shift()
        changes = ordered[
            (ordered["_stint"] > 1)
            & previous.notna()
            & (previous != "")
            & (ordered["drivers"] != "")
            & (ordered["drivers"] != previous)
        ]
        # With ``highlight``, the marks are shown and hidden with their bars.
        groups = (
            [changes]
            if chosen is None
            else [changes[changes["name"] == n] for n in names]
        )
        for marked in groups:
            if marked.empty:
                continue
            traces.append(
                {
                    "type": "scatter",
                    "x": marked["first"].to_numpy(dtype=np.int32),
                    "y": marked["_car"].tolist(),
                    "mode": "markers",
                    "name": "Driver change",
                    "marker": {
                        "symbol": "triangle-down",
                        "color": "#111111",
                        "size": 9,
                        "line": {"color": "#FFFFFF", "width": 1.2},
                    },
                    "customdata": marked["drivers"].tolist(),
                    "hovertemplate": (
                        "Car %{y} → %{customdata} (lap %{x})<extra></extra>"
                    ),
                }
            )
            if chosen:
                group = marked["name"].iloc[0]
                traces[-1] |= {"legendgroup": group, "showlegend": False}
                lap_title = "Lap number (▼ driver change)"

    fig = go.Figure(data=traces)
    fig.update_layout(
        title=title,
        barmode="overlay",
        xaxis_title=lap_title,
        yaxis_title="Car",
        legend_title=chosen.legend if chosen else "Class",
        height=_car_axis_height(len(cars)),
    )
    if show_stop_durations:
        # Plotly fits the text to the bar, so the default bars are too thin for it.
        fig.update_layout(
            uniformtext={"mode": "hide", "minsize": 8},
            bargap=0.1,
            height=_car_axis_height(len(cars), row=_LABELLED_ROW),
        )
    fig.update_xaxes(rangemode="tozero")
    fig.update_yaxes(
        type="category",
        categoryorder="array",
        categoryarray=cars,
        autorange="reversed",
    )
    if chosen:
        chosen.note_missing(fig, cars)
    return fig


def plot_pit_stops(source: Any, *, title: str = "Pit stops") -> go.Figure:
    """When each car pitted and for how long — a bubble per stop, by class.

    x = in-lap, y = car, bubble size = time in the pits (hover shows it); coloured
    by class. Builds on :func:`endurancepy.strategy.pit_stops`.
    """
    go = _import_go()
    from endurancepy.strategy import pit_stops

    fig = go.Figure(layout={"title": title})
    stops = pit_stops(source).dropna(subset=["Lap"])
    if stops.empty:
        return fig

    stops["_car"] = _clean_car_series(stops["CarNumber"])
    stops["_klass"] = _clean_class_series(stops)
    secs = _to_timedelta_series(stops["PitTime"]).dt.total_seconds()
    stops["_secs"] = secs
    formatted = _format_seconds_list(secs.to_numpy(dtype="float64"))
    stops["_fmt"] = [txt if txt else "N/A" for txt in formatted]

    positive = secs.dropna()
    positive = positive[positive > 0]
    if positive.empty:
        scale_cap = 1.0
    else:
        longest = float(positive.max())
        p95 = float(positive.quantile(0.95))
        # Prevent a single multi-hour garage repair from crushing normal pit stops.
        scale_cap = (
            min(longest, max(p95 * 2.5, 1.0)) if longest > p95 * 3.0 else longest
        )
    sizeref = 2.0 * scale_cap / (28.0**2)
    stops["_size"] = secs.fillna(0.0).clip(lower=0.0, upper=scale_cap)

    car_class = stops.groupby("_car")["_klass"].last()
    cars = sorted(car_class.index, key=lambda c: (str(car_class[c]), _car_sort_key(c)))

    traces: list[dict[str, Any]] = []
    for klass, rows in stops.groupby("_klass", sort=True):
        traces.append(
            {
                "type": "scatter",
                "x": rows["Lap"].astype(int).to_numpy(dtype=np.int32),
                "y": rows["_car"].tolist(),
                "mode": "markers",
                "name": str(klass),
                "legendgroup": str(klass),
                "marker": {
                    "color": get_class_color(str(klass)),
                    "size": rows["_size"].to_numpy(dtype="float64"),
                    "sizemode": "area",
                    "sizeref": sizeref,
                    "sizemin": 5,
                },
                "customdata": rows["_fmt"].tolist(),
                "hovertemplate": (
                    "Car %{y} · lap %{x}<br>pit %{customdata}<extra></extra>"
                ),
            }
        )
    fig.add_traces(traces)
    fig.update_layout(
        xaxis_title="Lap number",
        yaxis_title="Car",
        legend_title="Class",
        height=_car_axis_height(len(cars)),
    )
    fig.update_xaxes(rangemode="tozero")
    fig.update_yaxes(
        type="category",
        categoryorder="array",
        categoryarray=cars,
        autorange="reversed",
    )
    return fig
