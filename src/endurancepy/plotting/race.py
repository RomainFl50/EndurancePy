"""Charts along the race: lap times, positions and gaps, lap by lap."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from endurancepy.plotting._common import (
    _DENSE_POINT_THRESHOLD,
    _car_sort_key,
    _duration_axis_data,
    _has_columns,
    _import_go,
    _is_flag,
    _lap_array,
    _prep,
    _to_timedelta_series,
)
from endurancepy.plotting.colors import (
    get_car_style,
)
from endurancepy.undercut import undercuts as find_undercuts
from endurancepy.utils import format_timedelta

if TYPE_CHECKING:
    import plotly.graph_objects as go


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


#: Columns of :func:`endurancepy.undercuts` that the marks need.
_UNDERCUT_COLUMNS = (
    "FirstCar",
    "SecondCar",
    "FirstLap",
    "SecondLap",
    "Adjacent",
    "GapBefore",
    "GapAfter",
    "TimeGained",
    "GainedBy",
    "OrderChanged",
    "Neutralised",
)

#: Legend name and symbol of a mark, by the car that gained time.
_UNDERCUT_MARKS = {
    "first": ("First stopper gained", "triangle-up"),
    "second": ("Second stopper gained", "diamond"),
    "none": ("No time gained", "circle"),
}


def _validate_undercuts(undercuts: Any) -> None:
    if _is_flag(undercuts):
        return
    if not isinstance(undercuts, pd.DataFrame):
        raise ValueError(
            "undercuts must be True, False or a table from endurancepy.undercuts(), "
            f"not {undercuts!r}"
        )
    missing = [name for name in _UNDERCUT_COLUMNS if name not in undercuts.columns]
    if missing:
        raise ValueError(f"undercuts has no column {', '.join(missing)}")


def _undercut_hover(row: Any, first: str, second: str, gained: str) -> str:
    """Describe one exchange; ``gained`` is a key of ``_UNDERCUT_MARKS``."""
    before, after = row.GapBefore.total_seconds(), row.GapAfter.total_seconds()
    if gained == "none":
        gain = "No time gained"
    else:
        winner = first if gained == "first" else second
        gain = f"#{winner} gained {row.TimeGained.total_seconds():.3f}s"
    order = "order changed" if row.OrderChanged else "same order"
    apart = "" if row.Adjacent else ", not adjacent"
    if pd.isna(row.Neutralised):
        flags = "Neutralisation unknown"
    else:
        flags = "Neutralised" if row.Neutralised else "Not neutralised"
    return (
        f"#{first} (in on lap {row.FirstLap}) vs #{second} (in on lap {row.SecondLap})"
        f"<br>Gap of #{first}: {before:+.3f}s → {after:+.3f}s (+ is behind)"
        f"<br>{gain}, {order}{apart}"
        f"<br>{flags}"
    )


def _add_undercuts(fig: Any, frame: pd.DataFrame, table: pd.DataFrame) -> None:
    """Mark each exchange on the ``_trace`` line of the car that gained time.

    The mark is on the lap after the second stop, where the gap is measured again.
    Exchanges whose point is not drawn are skipped.
    """
    points = dict(
        zip(
            zip(frame["_car"], frame["LapNumber"], strict=True),
            frame["_trace"],
            strict=True,
        )
    )
    klass = frame.groupby("_car")["_klass"].last()
    marks: dict[tuple[str, str], dict[tuple[int, float], list[str]]] = {}
    for row in table.itertuples(index=False):
        first, second = str(row.FirstCar).strip(), str(row.SecondCar).strip()
        if pd.isna(row.GainedBy):
            car, gained = first, "none"
        else:
            car = str(row.GainedBy).strip()
            gained = "first" if car == first else "second"
        lap = int(row.SecondLap) + 1
        if (car, lap) not in points:
            continue
        # Several rivals can be passed at once: one mark tells them all.
        mark = marks.setdefault((klass[car], gained), {})
        text = _undercut_hover(row, first, second, gained)
        mark.setdefault((lap, points[car, lap]), []).append(text)

    traces = []
    for (group, gained), texts in sorted(marks.items()):
        name, symbol = _UNDERCUT_MARKS[gained]
        traces.append(
            {
                "type": "scatter",
                "x": np.array([lap for lap, _ in texts], dtype=np.int32),
                "y": [y for _, y in texts],
                "mode": "markers",
                "name": name,
                "legendgroup": group,
                "marker": {
                    "symbol": symbol,
                    "color": "#111111",
                    "size": 10,
                    "line": {"color": "#FFFFFF", "width": 1.2},
                },
                "customdata": ["<br><br>".join(parts) for parts in texts.values()],
                "hovertemplate": "%{customdata}<extra></extra>",
            }
        )
    fig.add_traces(traces)


def plot_race_trace(
    source: Any,
    *,
    title: str = "Race trace",
    undercuts: bool | pd.DataFrame = False,
) -> go.Figure:
    """Cumulative delta to a constant reference pace, one line per car.

    The reference is the field's median lap time; the y value is
    ``lap × reference − elapsed`` (seconds), so a rising line is gaining on the
    reference pace and a falling line is losing — isolating pace from the leader's
    own drift.

    ``undercuts=True`` marks the pit exchanges where two adjacent cars of a class
    swapped places (see :func:`endurancepy.undercuts`). Pass a table from that
    function, filtered as you like, to choose the exchanges. Each mark is on the
    line of the car that gained time, on the lap after the second stop, and its
    hover gives both in-laps, the gaps, the gain and any neutralisation. Exchanges
    of cars or laps that are not in ``source`` are skipped.

    Raises ``ValueError`` if ``undercuts`` is neither a boolean nor such a table.
    """
    go = _import_go()
    _validate_undercuts(undercuts)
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
    if isinstance(undercuts, pd.DataFrame):
        _add_undercuts(fig, frame, undercuts)
    elif undercuts:
        table = find_undercuts(source)
        swaps = table["Adjacent"] & table["OrderChanged"]
        _add_undercuts(fig, frame, table[swaps])
    fig.update_layout(
        xaxis_title="Lap",
        yaxis_title=f"Δ to {format_timedelta(reference)} ref pace (s)",
        legend_title="Class",
    )
    return fig
