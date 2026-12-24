"""Interactive chart builders (Plotly).

Endurance fields are large (30-60+ cars) and races are long (hundreds of laps),
so a static chart of the whole field quickly turns into spaghetti. These helpers
return interactive :class:`plotly.graph_objects.Figure` objects — zoom into a
stint, hover for the details, click the legend to isolate a class — instead of a
flat image.

Plotly is an optional dependency: ``pip install endurancepy[interactive]``. Each
helper returns the native Plotly figure so callers can keep customising it (then
``fig.show()`` / ``fig.write_html(...)``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from endurancepy.plotting.colors import (
    _DASHES,
    _SYMBOLS,
    get_car_style,
    get_class_color,
)
from endurancepy.utils import format_timedelta

if TYPE_CHECKING:
    import plotly.graph_objects as go

__all__ = [
    "add_day_night",
    "add_track_status",
    "plot_driver_comparison",
    "plot_fastest_laps",
    "plot_gap",
    "plot_lap_evolution",
    "plot_pace",
    "plot_pit_stops",
    "plot_position_evolution",
    "plot_race_trace",
    "plot_stint_pace",
    "plot_strategy",
    "plot_top_speeds",
]

#: Anchor a timedelta onto a clock so a Plotly date axis renders M:SS.mmm ticks.
_EPOCH = pd.Timestamp(0)

#: Label used when a row has no ``Class`` value.
_UNKNOWN_CLASS = "Unknown"

#: Above this point count, switch ``lines+markers`` traces to ``lines`` for readability.
_DENSE_POINT_THRESHOLD = 1000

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

#: Non-green field states worth shading on a chart, with a colour and label.
_NEUTRAL_STATUS: dict[str, tuple[str, str]] = {
    "FCY": ("#F1C40F", "FCY"),
    "SC": ("#E67E22", "Safety car"),
    "C60": ("#F39C12", "Code 60"),
    "CODE60": ("#F39C12", "Code 60"),
    "SF": ("#F1C40F", "Slow zone"),
    "YF": ("#F1C40F", "Yellow"),
    "YEL": ("#F1C40F", "Yellow"),
    "YELLOW": ("#F1C40F", "Yellow"),
    "RF": ("#E74C3C", "Red flag"),
    "RED": ("#E74C3C", "Red flag"),
    "FF": ("#9B59B6", "Chequered"),
}


def _import_go() -> Any:
    """Import ``plotly.graph_objects`` or raise a helpful error."""
    try:
        import plotly.graph_objects as go
    except ImportError as exc:  # pragma: no cover - depends on optional extra
        raise ImportError(
            "plotly is required for interactive charts; "
            "install endurancepy[interactive]."
        ) from exc
    return go


def _laps_frame(source: Any) -> pd.DataFrame:
    """Accept a Session (use its ``laps``) or a Laps/DataFrame directly (copied)."""
    laps = getattr(source, "laps", source)
    return pd.DataFrame(laps, copy=True)


def _has_columns(frame: pd.DataFrame, *columns: str) -> bool:
    """Return ``True`` when every required column exists in ``frame``."""
    return all(col in frame.columns for col in columns)


def _clean_class_series(frame: pd.DataFrame) -> pd.Series:
    """Return a non-empty string Class series, filling missing values."""
    if "Class" not in frame.columns:
        return pd.Series(_UNKNOWN_CLASS, index=frame.index, dtype="object")
    raw = frame["Class"]
    cleaned = raw.astype("object").where(raw.notna(), _UNKNOWN_CLASS).astype(str)
    cleaned = cleaned.str.strip()
    return cleaned.where(
        ~cleaned.isin(("", "<NA>", "nan", "NaN", "None")), _UNKNOWN_CLASS
    )


def _clean_car_series(series: pd.Series) -> pd.Series:
    """Convert non-null car numbers to stripped strings."""
    return series.astype(str).str.strip()


def _car_sort_key(car: str) -> tuple[int, Any]:
    """Sort car numbers numerically when possible, else lexically."""
    text = str(car).strip()
    return (0, int(text)) if text.isdigit() else (1, text)


def _to_timedelta_series(series: pd.Series) -> pd.Series:
    """Coerce a duration series safely to ``timedelta64[ns]`` (pandas 2 & 3)."""
    if pd.api.types.is_timedelta64_dtype(series):
        return series
    if pd.api.types.is_datetime64_any_dtype(series):
        # Assigning ``df[col] = pd.NaT`` in pandas 3 produces ``datetime64[s]``
        # rather than ``timedelta64[ns]``, which ``pd.to_timedelta`` rejects.
        return pd.Series(pd.NaT, index=series.index, dtype="timedelta64[ns]")
    try:
        return pd.to_timedelta(series, errors="coerce")
    except (TypeError, ValueError):
        return pd.Series(pd.NaT, index=series.index, dtype="timedelta64[ns]")


def _format_seconds_list(seconds: np.ndarray, *, millis: bool = True) -> list[str]:
    """Vector-fast equivalent of :func:`format_timedelta` over seconds."""
    out: list[str] = []
    for val in seconds:
        if not np.isfinite(val):
            out.append("")
            continue
        total_ms = round(float(val) * 1000)
        sign = "-" if total_ms < 0 else ""
        total_ms = abs(total_ms)
        ms = total_ms % 1000
        total_s = total_ms // 1000
        hours, rem = divmod(total_s, 3600)
        minutes, secs = divmod(rem, 60)
        tail = f".{ms:03d}" if millis else ""
        if hours:
            out.append(f"{sign}{hours}:{minutes:02d}:{secs:02d}{tail}")
        else:
            out.append(f"{sign}{minutes}:{secs:02d}{tail}")
    return out


def _duration_axis_data(
    series: pd.Series, *, need_labels: bool = False
) -> tuple[pd.Series | np.ndarray, dict[str, Any], str, list[str] | None]:
    """Build y values, y-axis config, and hover token for timedeltas.

    Uses a timezone-naive Plotly date axis (millisecond precision) for durations
    in ``[0, 24h)`` so interactive zooming automatically recomputes clock ticks
    and hover renders natively without duplicating 38k formatted strings:

    * ``< 1h``: ``%M:%S.%L``
    * ``1h .. <24h``: ``%H:%M:%S`` (and ``%H:%M:%S.%L`` on hover / zoomed in)

    Falls back to a numeric seconds axis with formatted ``customdata`` strings
    when negative or ``>= 24h`` durations are present so values never wrap.
    """
    td = _to_timedelta_series(series)
    secs = td.dt.total_seconds().to_numpy(dtype="float64")
    finite = secs[np.isfinite(secs)]
    if len(finite) == 0:
        return secs, {}, "%{y:.3f}s", None
    min_s = float(finite.min())
    max_s = float(finite.max())
    if min_s < 0.0 or max_s >= 86400.0:
        labels = _format_seconds_list(secs, millis=True)
        return secs, {"ticksuffix": "s"}, "%{customdata[0]}", labels

    clock = (_EPOCH + td).dt.round("ms").astype("datetime64[ms]")
    if max_s >= 3600.0:
        axis_cfg: dict[str, Any] = {
            "tickformat": "%H:%M:%S",
            "tickformatstops": [
                {"dtickrange": [None, 10_000], "value": "%H:%M:%S.%L"},
                {"dtickrange": [10_000, None], "value": "%H:%M:%S"},
            ],
        }
        hover_token = "%{y|%H:%M:%S.%L}"
    else:
        axis_cfg = {"tickformat": "%M:%S.%L"}
        hover_token = "%{y|%M:%S.%L}"
    labels_out = _format_seconds_list(secs, millis=True) if need_labels else None
    return clock, axis_cfg, hover_token, labels_out


def _validate_dist_kind(kind: str) -> None:
    if kind not in ("box", "violin"):
        raise ValueError(f"Unknown kind {kind!r}; expected 'box' or 'violin'.")


def _car_axis_height(n_cars: int) -> int:
    """Sensible figure height so horizontal car-axis labels stay readable."""
    return max(320, 22 * n_cars + 140)


def _lap_array(series: pd.Series) -> np.ndarray:
    """Return ``int32`` laps when all integral, else ``float64``."""
    arr = series.to_numpy(dtype="float64")
    if np.all(np.isfinite(arr)) and np.all(arr == np.floor(arr)):
        return arr.astype(np.int32)
    return arr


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


def _prep(source: Any) -> pd.DataFrame:
    """Laps as a frame, sorted per car/lap (drops laps with no car or lap number)."""
    frame = _laps_frame(source)
    if frame.empty or not _has_columns(frame, "CarNumber", "LapNumber"):
        return pd.DataFrame()
    frame = frame.dropna(subset=["CarNumber", "LapNumber"])
    if frame.empty:
        return pd.DataFrame()
    frame = frame.copy()
    frame["_car"] = _clean_car_series(frame["CarNumber"])
    frame["_klass"] = _clean_class_series(frame)
    return frame.sort_values(["_car", "LapNumber"], kind="mergesort")


def _car_lines(
    fig: Any,
    frame: pd.DataFrame,
    ycol: str,
    *,
    mode: str,
    hovertemplate: str,
    customcols: tuple[str, ...] = (),
) -> None:
    """Add one line per car (colour by class, dash/marker by car), legend by class."""
    effective_mode = (
        "lines"
        if (mode == "lines+markers" and len(frame) > _DENSE_POINT_THRESHOLD)
        else mode
    )

    groups = {car: g for car, g in frame.groupby("_car", sort=False)}
    ordered_cars = sorted(
        groups,
        key=lambda c: (str(groups[c]["_klass"].iloc[-1]), _car_sort_key(c)),
    )

    seen: set[str] = set()
    traces: list[dict[str, Any]] = []
    for car in ordered_cars:
        g = groups[car]
        klass = str(g["_klass"].iloc[-1])
        style = get_car_style(car, klass)
        trace_mode = "lines+markers" if len(g) == 1 else effective_mode
        trace: dict[str, Any] = {
            "type": "scatter",
            "x": _lap_array(g["LapNumber"]),
            "y": g[ycol],
            "mode": trace_mode,
            "name": car,
            "legendgroup": klass,
            "legendgrouptitle": {"text": klass} if klass not in seen else None,
            "line": {"color": style["color"], "dash": style["dash"]},
            "marker": {"color": style["color"], "symbol": style["symbol"], "size": 6},
            "hovertemplate": hovertemplate,
        }
        if customcols:
            if len(customcols) == 1:
                trace["customdata"] = g[customcols[0]].tolist()
            else:
                trace["customdata"] = list(
                    zip(*(g[col].tolist() for col in customcols), strict=True)
                )
        traces.append(trace)
        seen.add(klass)

    if traces:
        fig.add_traces(traces)


def plot_lap_evolution(source: Any, *, title: str = "Lap-time evolution") -> go.Figure:
    """Lap time vs lap number, one line per car (colour by class).

    The y-axis is a clock (ticks read ``M:SS.mmm``, or ``H:MM:SS`` when laps
    exceed one hour). ``source`` is a Session or Laps. Returns a
    :class:`plotly.graph_objects.Figure`.
    """
    go = _import_go()
    fig = go.Figure(layout={"title": title})
    frame = _prep(source)
    if frame.empty or "LapTime" not in frame.columns:
        return fig
    frame["_lt"] = _to_timedelta_series(frame["LapTime"])
    frame = frame.dropna(subset=["_lt"]).copy()
    if frame.empty:
        return fig

    y_vals, yaxis_cfg, hover_token, labels = _duration_axis_data(frame["_lt"])
    frame["_y"] = y_vals
    frame["_drv"] = (
        frame["Driver"].astype("object").where(frame["Driver"].notna(), "").astype(str)
        if "Driver" in frame.columns
        else ""
    )
    if labels is not None:
        frame["_lt_fmt"] = labels
        customcols: tuple[str, ...] = ("_lt_fmt", "_drv")
        hover = (
            "Car %{fullData.name}<br>Lap %{x} · %{customdata[0]}<br>"
            "%{customdata[1]}<extra></extra>"
        )
    else:
        customcols = ("_drv",)
        hover = (
            f"Car %{{fullData.name}}<br>Lap %{{x}} · {hover_token}<br>"
            "%{customdata}<extra></extra>"
        )
    _car_lines(
        fig,
        frame,
        "_y",
        mode="lines+markers",
        customcols=customcols,
        hovertemplate=hover,
    )
    fig.update_layout(xaxis_title="Lap", yaxis_title="Lap time", legend_title="Class")
    if yaxis_cfg:
        fig.update_yaxes(**yaxis_cfg)
    return fig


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


def plot_position_evolution(
    source: Any, *, in_class: bool = False, title: str | None = None
) -> go.Figure:
    """Position vs lap number, one line per car (P1 at the top)."""
    go = _import_go()
    column = "PositionInClass" if in_class else "Position"
    title = title or ("Class position" if in_class else "Overall position")
    fig = go.Figure(layout={"title": title})
    frame = _prep(source)
    if frame.empty or column not in frame.columns:
        return fig
    frame = frame.dropna(subset=[column]).copy()
    if frame.empty:
        return fig
    frame["_pos"] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["_pos"]).copy()
    if frame.empty:
        return fig
    frame["_pos"] = frame["_pos"].astype(np.int32)

    _car_lines(
        fig,
        frame,
        "_pos",
        mode="lines+markers",
        hovertemplate="Car %{fullData.name}<br>Lap %{x} · P%{y}<extra></extra>",
    )
    min_pos = int(frame["_pos"].min())
    max_pos = int(frame["_pos"].max())
    yaxis_cfg: dict[str, Any] = {
        "range": [max_pos + 0.5, max(0.5, min_pos - 0.5)],
        "tick0": 1,
    }
    if max_pos - min_pos <= 20:
        yaxis_cfg["dtick"] = 1
    else:
        yaxis_cfg["tickformat"] = "d"
    fig.update_layout(xaxis_title="Lap", yaxis_title="Position", legend_title="Class")
    fig.update_yaxes(**yaxis_cfg)
    return fig


def plot_gap(
    source: Any, *, in_class: bool = False, title: str | None = None
) -> go.Figure:
    """Gap to the (class) leader in seconds vs lap number, one line per car."""
    go = _import_go()
    column = "GapToLeaderInClass" if in_class else "GapToLeader"
    title = title or ("Gap to class leader" if in_class else "Gap to leader")
    fig = go.Figure(layout={"title": title})
    frame = _prep(source)
    if frame.empty or column not in frame.columns:
        return fig
    raw_gap = frame[column]
    if pd.api.types.is_numeric_dtype(raw_gap):
        secs = pd.to_numeric(raw_gap, errors="coerce")
    else:
        secs = _to_timedelta_series(raw_gap).dt.total_seconds()
    frame["_gap"] = secs
    frame = frame.dropna(subset=["_gap"]).copy()
    if frame.empty:
        return fig

    _car_lines(
        fig,
        frame,
        "_gap",
        mode="lines",
        hovertemplate="Car %{fullData.name}<br>Lap %{x} · %{y:+.1f}s<extra></extra>",
    )
    fig.update_layout(xaxis_title="Lap", yaxis_title="Gap (s)", legend_title="Class")
    fig.update_yaxes(autorange="reversed")  # leader (0) on top, behind goes down
    return fig


def plot_race_trace(source: Any, *, title: str = "Race trace") -> go.Figure:
    """Cumulative delta to a constant reference pace, one line per car.

    The reference is the field's median lap time; the y value is
    ``lap × reference − elapsed`` (seconds), so a rising line is gaining on the
    reference pace and a falling line is losing — isolating pace from the leader's
    own drift.
    """
    go = _import_go()
    fig = go.Figure(layout={"title": title})
    frame = _prep(source)
    if frame.empty or not _has_columns(frame, "Time", "LapTime"):
        return fig
    frame["_time"] = _to_timedelta_series(frame["Time"])
    frame["_lt"] = _to_timedelta_series(frame["LapTime"])
    frame = frame.dropna(subset=["_time", "_lt"]).copy()
    if frame.empty:
        return fig
    reference = frame["_lt"].median()
    if pd.isna(reference):
        return fig
    ref_seconds = reference.total_seconds()
    frame["_trace"] = (
        frame["LapNumber"] * ref_seconds - frame["_time"].dt.total_seconds()
    )
    _car_lines(
        fig,
        frame,
        "_trace",
        mode="lines",
        hovertemplate="Car %{fullData.name}<br>Lap %{x} · Δ%{y:+.1f}s<extra></extra>",
    )
    fig.update_layout(
        xaxis_title="Lap",
        yaxis_title=f"Δ to {format_timedelta(reference)} ref pace (s)",
        legend_title="Class",
    )
    return fig


def _leader_time_windows(
    frame: pd.DataFrame,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None:
    """Return ``(laps, lo_idx, hi_idx, order)`` aligning each lap to leader time.

    For each lap ``L``, finds the slice ``[lo_idx[i], hi_idx[i])`` of rows in
    ``frame`` (sorted by ``Time``) whose line crossing occurred within half a
    median lap of the leader's crossing for lap ``L``. Returns ``None`` if
    ``Time`` is absent or all missing.
    """
    if "Time" not in frame.columns:
        return None
    times_td = _to_timedelta_series(frame["Time"])
    valid = times_td.notna()
    if not valid.any():
        return None

    sub = frame.loc[valid]
    t_sec = times_td.loc[valid].dt.total_seconds().to_numpy(dtype="float64")
    order = np.argsort(t_sec, kind="mergesort")
    t_sorted = t_sec[order]

    # Estimate a sensible half-lap time window around the leader's timestamp.
    half_lap = 60.0
    if "LapTime" in sub.columns:
        lt_s = _to_timedelta_series(sub["LapTime"]).dt.total_seconds().dropna()
        if not lt_s.empty:
            med = float(lt_s.median())
            if np.isfinite(med) and med > 0:
                half_lap = med * 0.5

    leader = pd.Series(t_sec, index=sub.index).groupby(sub["LapNumber"]).min()
    leader = leader.sort_index()
    laps = leader.index.to_numpy(dtype="float64")
    leader_t = leader.to_numpy(dtype="float64")

    lo = np.searchsorted(t_sorted, leader_t - half_lap, side="left")
    hi = np.searchsorted(t_sorted, leader_t + half_lap, side="right")
    # Store original positional indices into ``frame`` so callers can index directly.
    orig_pos = np.flatnonzero(valid.to_numpy())[order]
    return laps, lo, hi, orig_pos


def add_track_status(fig: go.Figure, source: Any) -> go.Figure:
    """Shade the lap windows where the field ran under a neutralisation.

    Reads the per-lap ``TrackStatus`` and adds a coloured band for each
    contiguous run of FCY / safety car / code 60 / slow zone / red flag on the
    lap (x) axis. When ``Time`` is present, the active field flag for each lap
    is sampled at the leader's race timestamp so multi-class races align
    neutralisations with the right laps. A no-op when no flags are present (e.g.
    older seasons). Returns ``fig`` for chaining.
    """
    frame = _laps_frame(source)
    if frame.empty or not _has_columns(frame, "LapNumber", "TrackStatus"):
        return fig
    flags = frame.dropna(subset=["LapNumber", "TrackStatus"])
    if flags.empty:
        return fig

    codes_arr = flags["TrackStatus"].astype(str).str.strip().str.upper().to_numpy()
    windows = _leader_time_windows(flags)

    per_lap: list[tuple[float, str]] = []
    if windows is not None:
        laps, lo, hi, orig_pos = windows
        sorted_codes = codes_arr[orig_pos]
        for lap, start_i, end_i in zip(laps, lo, hi, strict=True):
            if end_i <= start_i:
                continue
            vals, counts = np.unique(sorted_codes[start_i:end_i], return_counts=True)
            # Break ties conservatively in favour of green flag if present.
            max_count = counts.max()
            winners = vals[counts == max_count]
            chosen = "GF" if "GF" in winners else str(winners[0])
            per_lap.append((float(lap), chosen))
    else:
        laps_arr = flags["LapNumber"].to_numpy(dtype="float64")
        order = np.argsort(laps_arr, kind="mergesort")
        laps_sorted = laps_arr[order]
        codes_sorted = codes_arr[order]
        uniq_laps, split_idx = np.unique(laps_sorted, return_index=True)
        for i, lap in enumerate(uniq_laps):
            start_i = int(split_idx[i])
            end_i = (
                int(split_idx[i + 1]) if i + 1 < len(split_idx) else len(laps_sorted)
            )
            vals, counts = np.unique(codes_sorted[start_i:end_i], return_counts=True)
            max_count = counts.max()
            winners = vals[counts == max_count]
            chosen = "GF" if "GF" in winners else str(winners[0])
            per_lap.append((float(lap), chosen))

    runs: list[tuple[float, float, str]] = []
    current: tuple[float, float, str] | None = None
    for lap, code in per_lap:
        if code in _NEUTRAL_STATUS:
            if current and current[2] == code and lap <= current[1] + 1.0:
                current = (current[0], lap, code)
            else:
                if current:
                    runs.append(current)
                current = (lap, lap, code)
        elif current:
            runs.append(current)
            current = None
    if current:
        runs.append(current)

    if not runs:
        return fig

    lap_span = max(
        1.0,
        float(flags["LapNumber"].max()) - float(flags["LapNumber"].min()),
    )
    last_label_x = -float("inf")
    tier = 0
    for start, end, code in runs:
        color, label = _NEUTRAL_STATUS[code]
        if (start - last_label_x) < lap_span * 0.12:
            tier = (tier + 1) % 3
        else:
            tier = 0
        last_label_x = start
        fig.add_vrect(
            x0=start - 0.5,
            x1=end + 0.5,
            fillcolor=color,
            opacity=0.18,
            line_width=0,
            layer="below",
            annotation_text=label,
            annotation_position="top left",
            annotation={"yshift": -16 * tier},
        )
    return fig


def add_day_night(
    fig: go.Figure,
    source: Any,
    *,
    night_start: float = 20.0,
    night_end: float = 6.0,
) -> go.Figure:
    """Shade the night-time lap windows on a lap-axis chart (for 24h races).

    Uses the per-lap ``Hour`` (time of day, populated by the Analysis parser):
    laps whose hour falls inside ``[night_start, night_end)`` (wrapping across
    midnight when ``night_start > night_end``) count as night. When ``Time`` is
    present, aligns each lap to the leader's timestamp so multi-class races stay
    accurate. A no-op when ``Hour`` is absent or the race ran entirely in
    daylight. Returns ``fig`` for chaining.
    """
    frame = _laps_frame(source)
    if frame.empty or not _has_columns(frame, "LapNumber", "Hour"):
        return fig
    hours = frame.dropna(subset=["LapNumber", "Hour"])
    if hours.empty:
        return fig

    h_vals = pd.to_numeric(hours["Hour"], errors="coerce").to_numpy(dtype="float64")
    valid_h = np.isfinite(h_vals)
    if not valid_h.any():
        return fig
    hours = hours.loc[valid_h]
    h_mod = np.mod(h_vals[valid_h], 24.0)
    ns = night_start % 24.0
    ne = night_end % 24.0
    if ns > ne:
        is_night = (h_mod >= ns) | (h_mod < ne)
    elif ns < ne:
        is_night = (h_mod >= ns) & (h_mod < ne)
    else:
        return fig

    windows = _leader_time_windows(hours)
    per_lap: list[tuple[float, bool]] = []
    if windows is not None:
        laps, lo, hi, orig_pos = windows
        night_sorted = is_night[orig_pos]
        for lap, start_i, end_i in zip(laps, lo, hi, strict=True):
            if end_i > start_i:
                per_lap.append(
                    (float(lap), bool(night_sorted[start_i:end_i].mean() >= 0.5))
                )
    else:
        laps_arr = hours["LapNumber"].to_numpy(dtype="float64")
        order = np.argsort(laps_arr, kind="mergesort")
        laps_sorted = laps_arr[order]
        night_sorted = is_night[order]
        uniq_laps, split_idx = np.unique(laps_sorted, return_index=True)
        for i, lap in enumerate(uniq_laps):
            start_i = int(split_idx[i])
            end_i = (
                int(split_idx[i + 1]) if i + 1 < len(split_idx) else len(laps_sorted)
            )
            per_lap.append(
                (float(lap), bool(night_sorted[start_i:end_i].mean() >= 0.5))
            )

    runs: list[tuple[float, float]] = []
    current: tuple[float, float] | None = None
    for lap, night_flag in per_lap:
        if night_flag:
            if current and lap <= current[1] + 1.0:
                current = (current[0], lap)
            else:
                if current:
                    runs.append(current)
                current = (lap, lap)
        elif current:
            runs.append(current)
            current = None
    if current:
        runs.append(current)

    for start, end in runs:
        fig.add_vrect(
            x0=start - 0.5,
            x1=end + 0.5,
            fillcolor="#3949AB",
            opacity=0.16,
            line_width=0,
            layer="below",
            annotation_text="Night",
            annotation_position="bottom left",
        )
    return fig


def plot_fastest_laps(source: Any, *, title: str = "Fastest lap per car") -> go.Figure:
    """Each car's best lap as a bar — the delta to the overall best, by class.

    Uses the minimum lap time among laps marked ``IsPersonalBest`` (matching
    :meth:`~endurancepy.core.Laps.pick_fastest`), falling back per car to the
    raw minimum when a car has no marked lap (or when ``IsPersonalBest`` is
    absent). Bars show how far off the quickest lap each car was (the quickest
    sits at the top with a zero-length bar); the hover gives the absolute lap
    time. Coloured by class.
    """
    go = _import_go()
    fig = go.Figure(layout={"title": title})
    frame = _laps_frame(source)
    if frame.empty or not _has_columns(frame, "CarNumber", "LapTime"):
        return fig
    frame["_lt"] = _to_timedelta_series(frame["LapTime"])
    frame = frame.dropna(subset=["CarNumber", "_lt"]).copy()
    if frame.empty:
        return fig

    frame["_car"] = _clean_car_series(frame["CarNumber"])
    frame["_klass"] = _clean_class_series(frame)

    raw_best = (
        frame.groupby("_car", sort=False)
        .agg(best=("_lt", "min"), klass=("_klass", "last"))
        .reset_index()
    )
    if "IsPersonalBest" in frame.columns:
        pb_mask = frame["IsPersonalBest"].fillna(False).astype(bool)
        if pb_mask.any():
            pb_best = frame.loc[pb_mask].groupby("_car", sort=False)["_lt"].min()
            raw_best["best"] = raw_best["_car"].map(pb_best).fillna(raw_best["best"])

    best = raw_best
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
    frame = frame.dropna(subset=["_lt", "Stint"])
    if car is not None:
        frame = frame[frame["_car"] == str(car).strip()]
    if frame.empty:
        return fig

    frame = frame.copy()
    frame["_stint"] = frame["Stint"].astype(int)
    frame["_lis"] = (
        frame["LapNumber"]
        - frame.groupby(["_car", "_stint"])["LapNumber"].transform("min")
        + 1
    ).astype(np.int32)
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
            for stint_num, sg in cg.groupby("_stint", sort=True):
                if x_parts:
                    x_parts.append(sep_x)
                    y_parts.append(sep_y)
                    cd_parts.append(["", ""] if labels is not None else "")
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
            traces.append(
                {
                    "type": "scatter",
                    "x": np.concatenate(x_parts),
                    "y": np.concatenate(y_parts),
                    "mode": "lines",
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


def plot_pit_stops(source: Any, *, title: str = "Pit stops") -> go.Figure:
    """When each car pitted and for how long — a bubble per stop, by class.

    x = in-lap, y = car, bubble size = time in the pits (hover shows it); coloured
    by class. Builds on :func:`endurancepy.strategy.pit_stops`.
    """
    go = _import_go()
    from endurancepy.strategy import pit_stops

    fig = go.Figure(layout={"title": title})
    raw = _laps_frame(source)
    if raw.empty or not _has_columns(raw, "CarNumber", "LapNumber", "PitInTime"):
        return fig
    # Guard against partial DataFrames lacking columns that strategy.pit_stops reads,
    # and against pandas 3's datetime64[s] inference when every PitTime is NaT.
    if "Stint" not in raw.columns:
        raw["Stint"] = np.nan
    has_pit_time = (
        "PitTime" in raw.columns
        and raw.loc[raw["PitInTime"].notna(), "PitTime"].notna().any()
    )
    if has_pit_time:
        stops = pit_stops(raw)
    else:
        in_laps = raw[raw["PitInTime"].notna()].dropna(
            subset=["CarNumber", "LapNumber"]
        )
        if in_laps.empty:
            return fig
        stops = pd.DataFrame(
            {
                "CarNumber": in_laps["CarNumber"],
                "Lap": in_laps["LapNumber"],
                "Class": in_laps["Class"]
                if "Class" in in_laps.columns
                else pd.Series(pd.NA, index=in_laps.index),
                "PitTime": pd.Series(
                    pd.NaT, index=in_laps.index, dtype="timedelta64[ns]"
                ),
            }
        )
    if stops.empty:
        return fig

    stops = stops.copy()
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
