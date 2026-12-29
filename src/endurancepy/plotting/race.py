"""Charts along the race: lap times, positions and gaps, lap by lap."""

from __future__ import annotations

from collections.abc import Iterable
from numbers import Real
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
from endurancepy.plotting._highlight import (
    _blank,
    _checked_highlight,
    _choose,
    _Highlight,
)
from endurancepy.plotting.colors import (
    DEFAULT_COLOR,
    get_car_style,
)
from endurancepy.undercut import _DTYPES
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
    highlight: _Highlight | None = None,
) -> None:
    """Add one line per car (colour by class, dash/marker by car), legend by class.

    With ``highlight``, the chosen cars have their own colour and the others are
    grey and hidden. The legend is then in that order, with one group per car: a
    click acts on the line and the marks of that car.
    """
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
    if highlight is not None:
        first = highlight.cars
        rest = [car for car in highlight.order if car not in first]
        ordered_cars = [car for car in (*first, *rest) if car in groups]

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
        if highlight is not None:
            trace |= _highlighted_line(highlight, car, style)
        if trace_mode == "lines" and g[ycol].isna().any():
            # A single point between breaks needs a marker to be visible.
            drawn = g[ycol].notna()
            alone = (
                drawn
                & ~drawn.shift(fill_value=False)
                & ~drawn.shift(-1, fill_value=False)
            )
            if alone.any():
                trace["mode"] = "lines+markers"
                trace["marker"]["size"] = np.where(alone, 6, 0)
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
    if highlight is not None:
        fig.update_layout(legend_tracegroupgap=0)
        highlight.note_missing(fig, groups)


def _highlighted_line(
    highlight: _Highlight, car: str, style: dict[str, str]
) -> dict[str, Any]:
    """What ``highlight`` changes in the trace of a car."""
    look = highlight.look(car)
    color, dash, _ = look or (DEFAULT_COLOR, style["dash"], "")
    return {
        "legendgroup": car,
        "legendgrouptitle": None,
        "line": {"color": color, "dash": dash, "width": 2 if look else 1},
        "marker": {"color": color, "symbol": style["symbol"], "size": 6},
        "visible": True if look else "legendonly",
    }


def plot_lap_evolution(
    source: Any,
    *,
    title: str = "Lap-time evolution",
    highlight: bool | int | str | Iterable[str | int] = False,
) -> go.Figure:
    """Lap time vs lap number, one line per car (colour by class).

    The y-axis is a clock (ticks read ``M:SS.mmm``, or ``H:MM:SS`` when laps
    exceed one hour). ``source`` is a Session or Laps. Returns a
    :class:`plotly.graph_objects.Figure`.

    ``highlight`` brings out a few cars and raises ``ValueError`` as in
    :func:`plot_race_trace`. Use it on the laps of one class. A highlighted car that
    has laps but no lap time is named on the chart. A ``source`` without any lap gives
    an empty figure.
    """
    go = _import_go()
    wanted = _checked_highlight(highlight)
    fig = go.Figure(layout={"title": title})
    frame = _prep(source)
    chosen = _choose(wanted, source, frame)
    if frame.empty or "LapTime" not in frame.columns:
        return _blank(fig, chosen)
    frame["_lt"] = _to_timedelta_series(frame["LapTime"])
    frame = frame.dropna(subset=["_lt"]).copy()
    if frame.empty:
        return _blank(fig, chosen)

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
        highlight=chosen,
    )
    fig.update_layout(
        xaxis_title="Lap",
        yaxis_title="Lap time",
        legend_title=chosen.legend if chosen else "Class",
    )
    if yaxis_cfg:
        fig.update_yaxes(**yaxis_cfg)
    return fig


def plot_position_evolution(
    source: Any,
    *,
    in_class: bool = False,
    title: str | None = None,
    highlight: bool | int | str | Iterable[str | int] = False,
) -> go.Figure:
    """Position vs lap number, one line per car (P1 at the top).

    ``highlight`` brings out a few cars and raises ``ValueError`` as in
    :func:`plot_race_trace`. Use it on the laps of one class, with ``in_class=True``.
    The axis keeps room for the cars that are hidden. A highlighted car that has laps
    but no position is named on the chart. A ``source`` without any lap gives an empty
    figure.
    """
    go = _import_go()
    wanted = _checked_highlight(highlight)
    column = "PositionInClass" if in_class else "Position"
    title = title or ("Class position" if in_class else "Overall position")
    fig = go.Figure(layout={"title": title})
    frame = _prep(source)
    chosen = _choose(wanted, source, frame)
    if frame.empty or column not in frame.columns:
        return _blank(fig, chosen)
    frame = frame.dropna(subset=[column]).copy()
    if frame.empty:
        return _blank(fig, chosen)
    frame["_pos"] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["_pos"]).copy()
    if frame.empty:
        return _blank(fig, chosen)
    frame["_pos"] = frame["_pos"].astype(np.int32)

    _car_lines(
        fig,
        frame,
        "_pos",
        mode="lines+markers",
        hovertemplate="Car %{fullData.name}<br>Lap %{x} · P%{y}<extra></extra>",
        highlight=chosen,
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
    fig.update_layout(
        xaxis_title="Lap",
        yaxis_title="Position",
        legend_title=chosen.legend if chosen else "Class",
    )
    fig.update_yaxes(**yaxis_cfg)
    return fig


def plot_gap(
    source: Any,
    *,
    in_class: bool = False,
    title: str | None = None,
    highlight: bool | int | str | Iterable[str | int] = False,
) -> go.Figure:
    """Gap to the (class) leader in seconds vs lap number, one line per car.

    A missing gap breaks the line. An isolated value appears as a point.

    ``highlight`` brings out a few cars and raises ``ValueError`` as in
    :func:`plot_race_trace`. Use it on the laps of one class, with ``in_class=True``.
    A highlighted car that has laps but no gap is named on the chart. A ``source``
    without any lap gives an empty figure.
    """
    go = _import_go()
    wanted = _checked_highlight(highlight)
    column = "GapToLeaderInClass" if in_class else "GapToLeader"
    title = title or ("Gap to class leader" if in_class else "Gap to leader")
    fig = go.Figure(layout={"title": title})
    frame = _prep(source)
    chosen = _choose(wanted, source, frame)
    if frame.empty or column not in frame.columns:
        return _blank(fig, chosen)
    raw_gap = frame[column]
    if pd.api.types.is_numeric_dtype(raw_gap):
        secs = pd.to_numeric(raw_gap, errors="coerce")
    else:
        secs = _to_timedelta_series(raw_gap).dt.total_seconds()
    frame["_gap"] = secs
    # An empty gap cuts the line. A car without any gap has none.
    known = frame["_gap"].notna().groupby(frame["_car"]).transform("any")
    frame = frame[known.astype(bool)].copy()
    if frame.empty:
        return _blank(fig, chosen)

    _car_lines(
        fig,
        frame,
        "_gap",
        mode="lines",
        hovertemplate="Car %{fullData.name}<br>Lap %{x} · %{y:+.1f}s<extra></extra>",
        highlight=chosen,
    )
    fig.update_layout(
        xaxis_title="Lap",
        yaxis_title="Gap (s)",
        legend_title=chosen.legend if chosen else "Class",
    )
    fig.update_yaxes(autorange="reversed")  # leader (0) on top, behind goes down
    return fig


#: Columns (and dtypes) of :func:`endurancepy.undercuts` that the marks need.
_UNDERCUT_DTYPES = {k: v for k, v in _DTYPES.items() if k != "Class"}

#: Legend name and symbol of a mark, by the car that gained time. When one point
#: ends several exchanges, the first of these keys that applies names its mark.
_UNDERCUT_MARKS = {
    "first": ("First stopper gained", "triangle-up"),
    "second": ("Second stopper gained", "diamond"),
    "none": ("No time gained", "circle"),
}

#: The same symbols as text, for a chart whose legend only lists cars.
_UNDERCUT_SIGNS = {"first": "▲", "second": "◆", "none": "●"}


def _is_bare_number(value: object) -> bool:
    """Whether ``value`` is a unitless number or numeric string."""
    if isinstance(value, Real) and not isinstance(value, np.timedelta64):
        return True
    if isinstance(value, str):
        try:
            float(value)
        except ValueError:
            return False
        return True
    return False


def _durations(values: pd.Series) -> pd.Series:
    """Durations or their text; a bare number has no unit, so it is refused."""
    if any(_is_bare_number(v) for v in values):
        raise TypeError("numbers are not durations")
    return _to_timedelta_series(values)


def _checked_undercuts(table: Any) -> pd.DataFrame:
    """The columns of an undercut table with their dtypes, or ``ValueError``."""
    if not isinstance(table, pd.DataFrame):
        raise ValueError(
            "undercuts must be True, False or a table from endurancepy.undercuts(), "
            f"not {table!r}"
        )
    absent = [name for name in _UNDERCUT_DTYPES if name not in table.columns]
    if absent:
        raise ValueError(f"undercuts has no column {', '.join(absent)}")

    columns = {}
    for name, dtype in _UNDERCUT_DTYPES.items():
        values = table[name].astype("object").reset_index(drop=True)
        values = values.where(values.notna(), None)
        try:
            if dtype.startswith("timedelta64"):
                typed = _durations(values)
            else:
                if dtype == "Int64" and any(_is_flag(v) for v in values):
                    raise TypeError("booleans are not lap numbers")
                typed = values.astype(dtype)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"undercuts has invalid values in {name}") from exc
        if dtype == "string":
            typed = typed.str.strip()
        # No car gains when the gap is unchanged, and flags can be unknown.
        if name not in ("GainedBy", "Neutralised") and (
            typed.isna().any() or (dtype == "string" and typed.eq("").any())
        ):
            raise ValueError(f"undercuts has missing or invalid values in {name}")
        columns[name] = typed

    checked = pd.DataFrame(columns)
    gained = checked["GainedBy"]
    known = gained.eq(checked["FirstCar"]) | gained.eq(checked["SecondCar"])
    if not (known | gained.isna()).all():
        raise ValueError("undercuts has a GainedBy that is not one of its two cars")
    if (gained.isna() & checked["TimeGained"].ne(pd.Timedelta(0))).any():
        raise ValueError("undercuts has a missing GainedBy with non-zero TimeGained")
    return checked


def _undercut_hover(row: Any, gained: str) -> str:
    """Describe one exchange; ``gained`` is a key of ``_UNDERCUT_MARKS``."""
    first, second = row.FirstCar, row.SecondCar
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


def _add_undercuts(
    fig: Any,
    frame: pd.DataFrame,
    table: pd.DataFrame,
    highlight: _Highlight | None = None,
) -> None:
    """Mark each exchange on the ``_trace`` line of the car that gained time.

    ``table`` comes from :func:`_checked_undercuts`. The mark is on the lap after the
    second stop, where the gap is measured again. An exchange is skipped when that
    point is not drawn; the rival need not be.

    A mark belongs to the legend group of its class, or of its car with
    ``highlight``: it is then hidden with the line, and the axis names the symbols.
    """
    points = dict(
        zip(
            zip(frame["_car"], frame["LapNumber"], strict=True),
            frame["_trace"],
            strict=True,
        )
    )
    owner = frame.groupby("_car")["_klass" if highlight is None else "_car"].last()
    # Several exchanges can end at one point: a single mark tells them all.
    texts: dict[tuple[str, int, float], list[str]] = {}
    outcomes: dict[tuple[str, int, float], set[str]] = {}
    for row in table.itertuples(index=False):
        if pd.isna(row.GainedBy):
            car, gained = row.FirstCar, "none"
        else:
            car = row.GainedBy
            gained = "first" if car == row.FirstCar else "second"
        lap = row.SecondLap + 1
        if (car, lap) not in points:
            continue
        point = (owner[car], lap, points[car, lap])
        texts.setdefault(point, []).append(_undercut_hover(row, gained))
        outcomes.setdefault(point, set()).add(gained)

    marks: dict[tuple[str, str], list[tuple[str, int, float]]] = {}
    for point, found in outcomes.items():
        gained = next(key for key in _UNDERCUT_MARKS if key in found)
        marks.setdefault((point[0], gained), []).append(point)

    traces: list[dict[str, Any]] = []
    for (group, gained), at in sorted(marks.items()):
        name, symbol = _UNDERCUT_MARKS[gained]
        traces.append(
            {
                "type": "scatter",
                "x": np.array([lap for _, lap, _ in at], dtype=np.int32),
                "y": [y for _, _, y in at],
                "mode": "markers",
                "name": name,
                "legendgroup": group,
                "marker": {
                    "symbol": symbol,
                    "color": "#111111",
                    "size": 10,
                    "line": {"color": "#FFFFFF", "width": 1.2},
                },
                "customdata": ["<br><br>".join(texts[point]) for point in at],
                "hovertemplate": "%{customdata}<extra></extra>",
            }
        )
        if highlight is not None:
            shown = True if group in highlight.cars else "legendonly"
            traces[-1] |= {"showlegend": False, "visible": shown}
    fig.add_traces(traces)
    if highlight is not None and marks:
        present = {gained for _, gained in marks}
        key = [
            f"{_UNDERCUT_SIGNS[gained]} {name.lower()}"
            for gained, (name, _) in _UNDERCUT_MARKS.items()
            if gained in present
        ]
        fig.update_xaxes(title_text=f"Lap ({', '.join(key)})")


def _field_trace(frame: pd.DataFrame, leader: str) -> pd.Series:
    """Delta to a reference car that follows the field, for a few cars side by side.

    From one lap to the next, the reference takes the median time of the field, plus
    the same amount on every lap so that it is level with ``leader`` on the first and
    last laps of that car.

    The times are differences of ``Time``, the clock that is plotted, and not
    ``LapTime``, which also counts a stoppage of that clock. A car that misses a lap
    is taken at an even pace between its crossings on both sides. Where no car links
    two laps, the reference takes the median lap of the field.
    """
    elapsed = frame["_Time"].dt.total_seconds()
    crossings = (
        frame.assign(_elapsed=elapsed)
        .drop_duplicates(["_car", "LapNumber"], keep="last")
        .pivot(index="LapNumber", columns="_car", values="_elapsed")
        .sort_index()
        .interpolate(method="index", limit_area="inside")
    )
    laps = crossings.index.to_series()
    steps = crossings.diff().median(axis=1)
    lap = (steps / laps.diff()).median()
    if pd.isna(lap):  # one crossing per car: count from the start of the session
        lap = (elapsed / frame["LapNumber"]).median()
    reference = steps.fillna(lap * laps.diff()).fillna(0.0).cumsum()
    late = (crossings[leader] - reference).dropna()
    first, last = late.index[0], late.index[-1]
    slope = (late[last] - late[first]) / (last - first) if last > first else 0.0
    reference += late[first] + slope * (laps - first)
    return frame["LapNumber"].map(reference) - elapsed


def plot_race_trace(
    source: Any,
    *,
    title: str = "Race trace",
    undercuts: bool | pd.DataFrame = False,
    highlight: bool | int | str | Iterable[str | int] = False,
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
    hover gives both in-laps, the gaps, the gain and any neutralisation. An
    exchange is skipped when ``source`` does not have that car on that lap; the
    rival may be absent.

    ``highlight`` makes one class of a large field readable: pass the laps of that
    class. ``True`` brings out its first five cars, a number that many, and a list
    of car numbers those cars. Each has its own colour. From the seventh car on, the
    colours come back with another dash; from the 25th, both do. The other cars are
    grey and hidden: click one in the legend to show it, with its undercuts. Several
    classes, or none, count as one field.

    - The order is the finishing order: the published classification when the session
      holds one, with the cars that are not classified last, or else distance then
      elapsed time in ``source``. Nothing is downloaded.
    - The reference is no longer constant. From one lap to the next, it takes the
      median time of the cars in ``source``, plus the same amount on every lap so
      that it starts and finishes level with the first car of that order.
    - The distance between two lines on a lap is the difference between the recorded
      elapsed times. It is not the gap on track when the clock of a car stopped: see
      :func:`endurancepy.track_intervals`.
    - A highlighted car that has laps but no elapsed time is named on the chart, even
      when there is nothing else to draw. A ``source`` without any lap gives an empty
      figure, whatever cars ``highlight`` names.

    Raises ``ValueError`` if ``undercuts`` is neither a boolean nor such a table, or
    if the table has missing or invalid values. Also raises it if ``highlight`` is
    something else or, as soon as ``source`` has a lap, if it names a car that has
    none or if two classes share a car number.
    """
    go = _import_go()
    exchanges = None if _is_flag(undercuts) else _checked_undercuts(undercuts)
    wanted = _checked_highlight(highlight)
    fig = go.Figure(layout={"title": title})
    frame = _prep(source)
    chosen = _choose(wanted, source, frame)
    # The reference of ``highlight`` does not need the lap times.
    needed = ("Time",) if chosen else ("Time", "LapTime")
    if frame.empty or not _has_columns(frame, *needed):
        return _blank(fig, chosen)
    for column in needed:
        frame[f"_{column}"] = _to_timedelta_series(frame[column])
    frame = frame.dropna(subset=[f"_{column}" for column in needed]).copy()
    if frame.empty:
        return _blank(fig, chosen)
    hover = "Car %{fullData.name}<br>Lap %{x} · Δ%{y:+.1f}s"
    if chosen:
        drawn = set(frame["_car"])
        leader = next(car for car in chosen.order if car in drawn)
        frame["_trace"] = _field_trace(frame, leader)
        axis_title = f"Δ to the median pace, level with car {leader} at both ends (s)"
        hover += f" to the median pace<br>(level with car {leader} at both ends)"
    else:
        reference = frame["_LapTime"].median()
        ref_seconds = reference.total_seconds()
        frame["_trace"] = (
            frame["LapNumber"] * ref_seconds - frame["_Time"].dt.total_seconds()
        )
        axis_title = f"Δ to {format_timedelta(reference)} ref pace (s)"
    _car_lines(
        fig,
        frame,
        "_trace",
        mode="lines",
        hovertemplate=f"{hover}<extra></extra>",
        highlight=chosen,
    )
    fig.update_layout(
        xaxis_title="Lap",
        yaxis_title=axis_title,
        legend_title=chosen.legend if chosen else "Class",
    )
    if exchanges is None and undercuts:
        table = find_undercuts(source)
        exchanges = _checked_undercuts(table[table["Adjacent"] & table["OrderChanged"]])
    if exchanges is not None:
        _add_undercuts(fig, frame, exchanges, chosen)
    return fig
