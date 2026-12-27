"""Bands added on a lap axis: neutralisations and night."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from endurancepy._clock import real_order
from endurancepy.plotting._common import (
    _has_columns,
    _laps_frame,
    _to_timedelta_series,
)
from endurancepy.track_status import status_for_flag

if TYPE_CHECKING:
    import plotly.graph_objects as go


#: Non-green field states worth shading on a chart, with a colour and label.
_NEUTRAL_STATUS: dict[str, tuple[str, str]] = {
    "FullCourseYellow": ("#F1C40F", "FCY"),
    "SafetyCar": ("#E67E22", "Safety car"),
    "VirtualSafetyCar": ("#E67E22", "VSC"),
    "Code60": ("#F39C12", "Code 60"),
    "Yellow": ("#F1C40F", "Yellow"),
    "RedFlag": ("#E74C3C", "Red flag"),
    "Chequered": ("#9B59B6", "Chequered"),
}


def _in_order(source: Any) -> pd.DataFrame:
    """The laps of ``source`` with ``_order``, the times that sort them, if known.

    Every lap can help to prove the real order: find it before leaving some out.
    """
    frame = _laps_frame(source)
    if not _has_columns(frame, "CarNumber", "LapNumber", "Time"):
        return frame
    frame["Time"] = _to_timedelta_series(frame["Time"])
    return frame.assign(_order=real_order(frame, source)[0].array)


def _leader_crossings(frame: pd.DataFrame) -> pd.DataFrame | None:
    """The first crossing of each lap; ``None`` without any elapsed time.

    A slower class completes the same lap number much later, so its flag or hour
    says nothing about the leader's lap.
    """
    if "Time" not in frame.columns:
        return None
    column = "_order" if "_order" in frame.columns else "Time"
    order = _to_timedelta_series(frame[column])
    if order.isna().all():
        return None
    ordered = frame.assign(_order=order).sort_values("_order", kind="mergesort")
    return ordered.drop_duplicates("LapNumber").sort_values("LapNumber")


def _lap_runs(laps: pd.Series, labels: pd.Series) -> list[tuple[float, float, Any]]:
    """``(first, last, label)`` of consecutive laps sharing a (non-null) label."""
    runs: list[tuple[float, float, Any]] = []
    for lap, label in zip(laps.astype("float64"), labels, strict=True):
        if pd.isna(label):
            continue
        if runs and runs[-1][2] == label and lap <= runs[-1][1] + 1.0:
            runs[-1] = (runs[-1][0], lap, label)
        else:
            runs.append((lap, lap, label))
    return runs


def add_track_status(fig: go.Figure, source: Any) -> go.Figure:
    """Shade the lap windows where the field ran under a neutralisation.

    Reads the per-lap ``TrackStatus`` and adds a coloured band for each
    contiguous run of FCY / safety car (SF or SC) / code 60 / red flag on the
    lap (x) axis. The flag of a lap is the one the leader crossed the line under,
    or the next car on that lap if the leader's is unknown. Without ``Time``, it
    is the most frequent one. A no-op when no flags are present (e.g. older
    seasons). Returns ``fig`` for chaining.
    """
    frame = _in_order(source)
    if frame.empty or not _has_columns(frame, "LapNumber", "TrackStatus"):
        return fig
    flags = frame.dropna(subset=["LapNumber", "TrackStatus"]).copy()
    if flags.empty:
        return fig

    flags["_status"] = flags["TrackStatus"].map(status_for_flag)
    leader = _leader_crossings(flags)
    if leader is None:
        # Break ties in favour of green if present.
        counts = flags.groupby(["LapNumber", "_status"]).size().reset_index(name="_n")
        counts["_other"] = counts["_status"].ne("GreenFlag")
        counts = counts.sort_values(["LapNumber", "_n", "_other"], ascending=[1, 0, 1])
        leader = counts.drop_duplicates("LapNumber")
    statuses = leader["_status"].where(leader["_status"].isin(_NEUTRAL_STATUS))
    runs = _lap_runs(leader["LapNumber"], statuses)
    if not runs:
        return fig

    lap_span = max(
        1.0,
        float(flags["LapNumber"].max()) - float(flags["LapNumber"].min()),
    )
    last_label_x = -float("inf")
    tier = 0
    for start, end, status in runs:
        color, label = _NEUTRAL_STATUS[status]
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
    midnight when ``night_start > night_end``) count as night. The hour of a lap
    is the leader's at the line; without ``Time``, at least half of the cars must
    have completed it at night. A no-op when ``Hour`` is absent or the race ran
    entirely in daylight. Returns ``fig`` for chaining.
    """
    frame = _in_order(source)
    if frame.empty or not _has_columns(frame, "LapNumber", "Hour"):
        return fig
    hours = frame.dropna(subset=["LapNumber", "Hour"])
    if hours.empty:
        return fig

    h_vals = pd.to_numeric(hours["Hour"], errors="coerce").to_numpy(dtype="float64")
    valid_h = np.isfinite(h_vals)
    if not valid_h.any():
        return fig
    hours = hours.loc[valid_h].copy()
    h_mod = np.mod(h_vals[valid_h], 24.0)
    ns = night_start % 24.0
    ne = night_end % 24.0
    if ns > ne:
        is_night = (h_mod >= ns) | (h_mod < ne)
    elif ns < ne:
        is_night = (h_mod >= ns) & (h_mod < ne)
    else:
        return fig

    hours["_night"] = is_night
    leader = _leader_crossings(hours)
    if leader is None:
        share = hours.groupby("LapNumber")["_night"].mean()
        leader = (share >= 0.5).reset_index()
    runs = _lap_runs(leader["LapNumber"], leader["_night"].where(leader["_night"]))
    for start, end, _ in runs:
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
