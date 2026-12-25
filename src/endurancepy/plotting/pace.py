"""Pace charts: distributions, best laps, stints and drivers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from endurancepy.core import _best_lap_times
from endurancepy.plotting._common import (
    _DENSE_POINT_THRESHOLD,
    _car_axis_height,
    _car_sort_key,
    _clean_car_series,
    _clean_class_series,
    _duration_axis_data,
    _format_seconds_list,
    _has_columns,
    _import_go,
    _laps_frame,
    _prep,
    _to_timedelta_series,
    _validate_dist_kind,
)
from endurancepy.plotting.colors import (
    _DASHES,
    _SYMBOLS,
    get_car_style,
    get_class_color,
)

if TYPE_CHECKING:
    import plotly.graph_objects as go


#: Above this stint count (whole-field view), group stints per car with ``None`` breaks.
_STINT_GROUP_THRESHOLD = 100


#: Colour-blind-safe Okabe-Ito-inspired palette for distinguishing stints of one car.
_STINT_PALETTE = (
    "#0072B2",
    "#D55E00",
    "#009E73",
    "#CC79A7",
    "#E69F00",
    "#56B4E9",
    "#B58500",
    "#8E44AD",
)


def plot_pace(
    source: Any, *, kind: str = "box", title: str = "Pace by class"
) -> go.Figure:
    """Lap-time distribution per class (y-axis reads ``M:SS.mmm`` / ``H:MM:SS``).

    ``kind`` is ``"box"`` (default) or ``"violin"``.
    """
    _validate_dist_kind(kind)
    go = _import_go()
    fig = go.Figure(layout={"title": title})
    frame = _laps_frame(source)
    if frame.empty or "LapTime" not in frame.columns:
        return fig
    frame["_lt"] = _to_timedelta_series(frame["LapTime"])
    frame = frame.dropna(subset=["_lt"]).copy()
    if frame.empty:
        return fig

    frame["_klass"] = _clean_class_series(frame)
    y_vals, yaxis_cfg, _, _ = _duration_axis_data(frame["_lt"])
    frame["_y"] = y_vals

    traces: list[dict[str, Any]] = []
    for klass in sorted(frame["_klass"].unique()):
        rows = frame[frame["_klass"] == klass]
        color = get_class_color(str(klass))
        if kind == "violin":
            traces.append(
                {
                    "type": "violin",
                    "y": rows["_y"],
                    "name": str(klass),
                    "line": {"color": color},
                    "meanline": {"visible": True},
                }
            )
        else:
            traces.append(
                {
                    "type": "box",
                    "y": rows["_y"],
                    "name": str(klass),
                    "marker": {"color": color},
                }
            )
    fig.add_traces(traces)
    fig.update_layout(xaxis_title="Class", yaxis_title="Lap time", showlegend=False)
    if yaxis_cfg:
        fig.update_yaxes(**yaxis_cfg)
    return fig


def plot_fastest_laps(source: Any, *, title: str = "Fastest lap per car") -> go.Figure:
    """Each car's best lap as a bar — the delta to the overall best, by class.

    Uses the official best laps (``IsPersonalBest``), like
    :meth:`~endurancepy.core.Laps.pick_fastest`: a car without one is left out.
    The raw minimum counts only when the source has no such markers. Bars show how
    far off the quickest lap each car was (the quickest sits at the top with a
    zero-length bar); the hover gives the absolute lap time. Coloured by class.
    """
    go = _import_go()
    fig = go.Figure(layout={"title": title})
    frame = _laps_frame(source)
    if frame.empty or not _has_columns(frame, "CarNumber", "LapTime"):
        return fig
    frame["LapTime"] = _to_timedelta_series(frame["LapTime"])
    frame["_lt"] = _best_lap_times(frame)
    frame = frame.dropna(subset=["CarNumber", "_lt"]).copy()
    if frame.empty:
        return fig

    frame["_car"] = _clean_car_series(frame["CarNumber"])
    frame["_klass"] = _clean_class_series(frame)

    best = (
        frame.groupby("_car", sort=False)
        .agg(best=("_lt", "min"), klass=("_klass", "last"))
        .reset_index()
    )
    best["_sort"] = best["_car"].map(_car_sort_key)
    best = best.sort_values(["best", "_sort"]).drop(columns=["_sort"])

    overall = best["best"].min()
    best["_delta"] = (best["best"] - overall).dt.total_seconds()
    best["_abs"] = _format_seconds_list(
        best["best"].dt.total_seconds().to_numpy(dtype="float64")
    )
    cars = best["_car"].tolist()

    traces: list[dict[str, Any]] = []
    for klass, rows in best.groupby("klass", sort=True):
        traces.append(
            {
                "type": "bar",
                "y": rows["_car"].tolist(),
                "x": rows["_delta"].to_numpy(dtype="float64"),
                "orientation": "h",
                "name": str(klass),
                "legendgroup": str(klass),
                "marker": {"color": get_class_color(str(klass))},
                "customdata": rows["_abs"].tolist(),
                "hovertemplate": (
                    "Car %{y} · %{fullData.name}<br>%{customdata} "
                    "(+%{x:.3f}s)<extra></extra>"
                ),
            }
        )
    fig.add_traces(traces)
    fig.update_layout(
        xaxis_title="Gap to overall best (s)",
        yaxis_title="Car",
        legend_title="Class",
        height=_car_axis_height(len(cars)),
    )
    fig.update_yaxes(
        type="category",
        categoryorder="array",
        categoryarray=cars,
        autorange="reversed",
    )
    return fig


def plot_stint_pace(
    source: Any, *, car: str | None = None, title: str | None = None
) -> go.Figure:
    """Lap time vs lap-in-stint, one line per stint — the degradation view.

    A line per ``(car, stint)`` against the lap number *within* the stint, so
    tyre/fuel degradation and out-laps are visible. Pass ``car`` to focus on a
    single car; otherwise the whole field is drawn (toggle classes in the legend).
    The y-axis reads ``M:SS.mmm`` (or ``H:MM:SS`` past the hour).
    """
    go = _import_go()
    title = title or (f"Stint pace — car {car}" if car else "Stint pace")
    fig = go.Figure(layout={"title": title})
    frame = _prep(source)
    if frame.empty or not _has_columns(frame, "LapTime", "Stint"):
        return fig
    frame["_lt"] = _to_timedelta_series(frame["LapTime"])
    # From every lap of the stint: the first one may have no lap time.
    stint_start = frame.groupby(["_car", "Stint"])["LapNumber"].transform("min")
    frame["_lis"] = frame["LapNumber"] - stint_start + 1
    frame = frame.dropna(subset=["_lt", "Stint"])
    if car is not None:
        frame = frame[frame["_car"] == str(car).strip()]
    if frame.empty:
        return fig

    frame = frame.copy()
    frame["_stint"] = frame["Stint"].astype(int)
    frame["_lis"] = frame["_lis"].astype(np.int32)
    y_vals, yaxis_cfg, hover_token, labels = _duration_axis_data(frame["_lt"])
    frame["_y"] = y_vals
    if labels is not None:
        frame["_lt_fmt"] = labels

    n_stints = int(frame.groupby(["_car", "_stint"], sort=False).ngroups)
    traces: list[dict[str, Any]] = []
    seen: set[str] = set()

    if car is None and n_stints > _STINT_GROUP_THRESHOLD:
        # Large multi-car endurance field: emit one NaN/NaT-separated numpy
        # trace per car so figure build stays fast and the legend stays readable.
        car_groups = {c: g for c, g in frame.groupby("_car", sort=False)}
        ordered_cars = sorted(
            car_groups,
            key=lambda c: (str(car_groups[c]["_klass"].iloc[-1]), _car_sort_key(c)),
        )
        is_dt = pd.api.types.is_datetime64_any_dtype(frame["_y"])
        sep_y = np.array([np.datetime64("NaT", "ms")] if is_dt else [np.nan])
        sep_x = np.array([np.nan], dtype="float64")
        for this_car in ordered_cars:
            cg = car_groups[this_car]
            klass = str(cg["_klass"].iloc[-1])
            style = get_car_style(this_car, klass)
            x_parts: list[np.ndarray] = []
            y_parts: list[np.ndarray] = []
            cd_parts: list[Any] = []
            # A single lap has no line: mark it, or it would be invisible.
            sizes: list[int] = []
            for stint_num, sg in cg.groupby("_stint", sort=True):
                if x_parts:
                    x_parts.append(sep_x)
                    y_parts.append(sep_y)
                    cd_parts.append(["", ""] if labels is not None else "")
                    sizes.append(0)
                sizes.extend([6] if len(sg) == 1 else [0] * len(sg))
                x_parts.append(sg["_lis"].to_numpy(dtype="float64"))
                y_parts.append(sg["_y"].to_numpy())
                stint_str = str(stint_num)
                if labels is not None:
                    cd_parts.extend([stint_str, fmt] for fmt in sg["_lt_fmt"].tolist())
                else:
                    cd_parts.extend([stint_str] * len(sg))
            hover = (
                "#%{fullData.name} stint %{customdata[0]}<br>"
                "Lap in stint %{x} · %{customdata[1]}<extra></extra>"
                if labels is not None
                else f"#%{{fullData.name}} stint %{{customdata}}<br>"
                f"Lap in stint %{{x}} · {hover_token}<extra></extra>"
            )
            lone = any(sizes)
            marker = {
                "color": style["color"],
                "symbol": style["symbol"],
                "size": sizes,
            }
            traces.append(
                {
                    "type": "scatter",
                    "x": np.concatenate(x_parts),
                    "y": np.concatenate(y_parts),
                    "mode": "lines+markers" if lone else "lines",
                    "marker": marker if lone else None,
                    "name": this_car,
                    "legendgroup": klass,
                    "legendgrouptitle": {"text": klass} if klass not in seen else None,
                    "line": {"color": style["color"], "dash": style["dash"]},
                    "customdata": cd_parts,
                    "hovertemplate": hover,
                }
            )
            seen.add(klass)
    else:
        single_car_mode = car is not None
        effective_mode = (
            "lines" if len(frame) > _DENSE_POINT_THRESHOLD else "lines+markers"
        )
        stint_groups = {
            (c, s): g for (c, s), g in frame.groupby(["_car", "_stint"], sort=False)
        }
        ordered_keys = sorted(
            stint_groups,
            key=lambda cs: (
                str(stint_groups[cs]["_klass"].iloc[-1]),
                _car_sort_key(cs[0]),
                cs[1],
            ),
        )
        for idx, (this_car, stint_num) in enumerate(ordered_keys):
            g = stint_groups[(this_car, stint_num)]
            klass = str(g["_klass"].iloc[-1])
            if single_car_mode:
                color = _STINT_PALETTE[idx % len(_STINT_PALETTE)]
                dash = _DASHES[idx % len(_DASHES)]
                symbol = _SYMBOLS[idx % len(_SYMBOLS)]
            else:
                style = get_car_style(this_car, klass)
                color = style["color"]
                dash = style["dash"]
                symbol = style["symbol"]
            trace_mode = "lines+markers" if len(g) == 1 else effective_mode
            trace_dict: dict[str, Any] = {
                "type": "scatter",
                "x": g["_lis"].to_numpy(dtype=np.int32),
                "y": g["_y"],
                "mode": trace_mode,
                "name": f"#{this_car} stint {stint_num}",
                "legendgroup": klass if not single_car_mode else None,
                "legendgrouptitle": (
                    {"text": klass}
                    if (not single_car_mode and klass not in seen)
                    else None
                ),
                "line": {"color": color, "dash": dash},
                "marker": {"color": color, "symbol": symbol, "size": 6},
                "hovertemplate": (
                    "%{fullData.name}<br>Lap in stint %{x} · %{customdata}"
                    "<extra></extra>"
                    if labels is not None
                    else f"%{{fullData.name}}<br>Lap in stint %{{x}} · {hover_token}"
                    "<extra></extra>"
                ),
            }
            if labels is not None:
                trace_dict["customdata"] = g["_lt_fmt"].tolist()
            traces.append(trace_dict)
            seen.add(klass)

    fig.add_traces(traces)
    fig.update_layout(
        xaxis_title="Lap in stint",
        yaxis_title="Lap time",
        legend_title="Stint" if car is not None else "Class",
    )
    max_lis = int(frame["_lis"].max())
    if max_lis <= 25:
        fig.update_xaxes(dtick=1)
    else:
        fig.update_xaxes(tickformat="d")
    if yaxis_cfg:
        fig.update_yaxes(**yaxis_cfg)
    return fig


def plot_driver_comparison(
    source: Any, car: str, *, kind: str = "box", title: str | None = None
) -> go.Figure:
    """Lap-time distribution per driver within one car's crew.

    ``kind`` is ``"box"`` (default) or ``"violin"``. The y-axis reads
    ``M:SS.mmm`` (or ``H:MM:SS`` past the hour).
    """
    _validate_dist_kind(kind)
    go = _import_go()
    title = title or f"Car {car} — pace by driver"
    fig = go.Figure(layout={"title": title})
    frame = _laps_frame(source)
    if frame.empty or not _has_columns(frame, "CarNumber", "LapTime", "Driver"):
        return fig
    frame["_lt"] = _to_timedelta_series(frame["LapTime"])
    frame = frame.dropna(subset=["CarNumber", "_lt", "Driver"])
    frame = frame[_clean_car_series(frame["CarNumber"]) == str(car).strip()].copy()
    if frame.empty:
        return fig

    frame["_drv"] = frame["Driver"].astype(str).str.strip()
    frame = frame[frame["_drv"] != ""].copy()
    if frame.empty:
        return fig

    frame["_klass"] = _clean_class_series(frame)
    color = get_class_color(str(frame["_klass"].iloc[-1]))
    y_vals, yaxis_cfg, _, _ = _duration_axis_data(frame["_lt"])
    frame["_y"] = y_vals

    traces: list[dict[str, Any]] = []
    for driver in dict.fromkeys(frame["_drv"]):
        laptimes = frame.loc[frame["_drv"] == driver, "_y"]
        if kind == "violin":
            traces.append(
                {
                    "type": "violin",
                    "y": laptimes,
                    "name": driver,
                    "line": {"color": color},
                    "meanline": {"visible": True},
                }
            )
        else:
            traces.append(
                {
                    "type": "box",
                    "y": laptimes,
                    "name": driver,
                    "marker": {"color": color},
                }
            )
    fig.add_traces(traces)
    fig.update_layout(xaxis_title="Driver", yaxis_title="Lap time", showlegend=False)
    if yaxis_cfg:
        fig.update_yaxes(**yaxis_cfg)
    return fig


def plot_top_speeds(source: Any, *, title: str = "Top speed by class") -> go.Figure:
    """Top-speed (km/h) distribution as one box per class."""
    go = _import_go()
    fig = go.Figure(layout={"title": title})
    frame = _laps_frame(source)
    if frame.empty or "SpeedST" not in frame.columns:
        return fig
    frame["_speed"] = pd.to_numeric(frame["SpeedST"], errors="coerce")
    frame = frame.dropna(subset=["_speed"]).copy()
    if frame.empty:
        return fig

    frame["_klass"] = _clean_class_series(frame)
    traces: list[dict[str, Any]] = []
    for klass in sorted(frame["_klass"].unique()):
        rows = frame[frame["_klass"] == klass]
        traces.append(
            {
                "type": "box",
                "y": rows["_speed"].to_numpy(dtype="float64"),
                "name": str(klass),
                "marker": {"color": get_class_color(str(klass))},
            }
        )
    fig.add_traces(traces)
    fig.update_layout(
        xaxis_title="Class", yaxis_title="Top speed (km/h)", showlegend=False
    )
    return fig
