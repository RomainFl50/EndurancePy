"""Strategy charts: stints and pit stops."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np

from endurancepy.plotting._common import (
    _car_axis_height,
    _car_sort_key,
    _clean_car_series,
    _clean_class_series,
    _format_seconds_list,
    _has_columns,
    _import_go,
    _laps_frame,
    _to_timedelta_series,
)
from endurancepy.plotting.colors import (
    get_class_color,
)

if TYPE_CHECKING:
    import plotly.graph_objects as go


def plot_strategy(
    source: Any, *, title: str = "Race strategy", show_driver_changes: bool = True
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

    Each car gets a horizontal bar per stint along the lap axis; the gaps/borders
    between a car's bars mark its pit stops. Bars are coloured by class (one
    legend entry per class, click to toggle) and the hover shows the stint's
    driver(s) and lap range. Returns a :class:`plotly.graph_objects.Figure`.
    """
    go = _import_go()
    frame = _laps_frame(source)
    if frame.empty or not _has_columns(frame, "CarNumber", "LapNumber", "Stint"):
        return go.Figure(layout={"title": title})

    frame = frame.dropna(subset=["CarNumber", "LapNumber", "Stint"])
    if frame.empty:
        return go.Figure(layout={"title": title})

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

    # Order the car axis by class, then numeric car number (top-down).
    car_class = stints.groupby("_car")["klass"].last()
    cars = sorted(car_class.index, key=lambda c: (str(car_class[c]), _car_sort_key(c)))

    traces: list[dict[str, Any]] = []
    for klass, rows in stints.groupby("klass", sort=True):
        first = rows["first"].to_numpy(dtype=np.int32)
        last = rows["last"].to_numpy(dtype=np.int32)
        customdata = list(
            zip(
                rows["_stint"].tolist(),
                rows["drivers"].tolist(),
                rows["laps"].astype(int).tolist(),
                first.tolist(),
                last.tolist(),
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
                "name": str(klass),
                "legendgroup": str(klass),
                "marker": {
                    "color": get_class_color(str(klass)),
                    "line": {"color": "rgba(255,255,255,0.55)", "width": 0.75},
                },
                "customdata": customdata,
                "hovertemplate": (
                    "Car %{y} · %{fullData.name}<br>"
                    "Stint %{customdata[0]} — laps %{customdata[3]}–%{customdata[4]} "
                    "(%{customdata[2]})<br>"
                    "%{customdata[1]}<extra></extra>"
                ),
            }
        )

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
        if not changes.empty:
            traces.append(
                {
                    "type": "scatter",
                    "x": changes["first"].to_numpy(dtype=np.int32),
                    "y": changes["_car"].tolist(),
                    "mode": "markers",
                    "name": "Driver change",
                    "marker": {
                        "symbol": "triangle-down",
                        "color": "#111111",
                        "size": 9,
                        "line": {"color": "#FFFFFF", "width": 1.2},
                    },
                    "customdata": changes["drivers"].tolist(),
                    "hovertemplate": (
                        "Car %{y} → %{customdata} (lap %{x})<extra></extra>"
                    ),
                }
            )

    fig = go.Figure(data=traces)
    fig.update_layout(
        title=title,
        barmode="overlay",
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
