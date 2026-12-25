"""The charts of the package, laid out for the page of a report."""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable
from html import escape
from typing import TYPE_CHECKING, Any

import pandas as pd

from endurancepy.core import Laps, _name_key
from endurancepy.plotting import (
    add_day_night,
    add_track_status,
    get_class_color,
    plot_gap,
    plot_pace,
    plot_race_trace,
    plot_strategy,
)
from endurancepy.reporting import _page
from endurancepy.reporting._assets import FONT
from endurancepy.track_status import status_for_flag

if TYPE_CHECKING:
    import plotly.graph_objects as go

    from endurancepy.reporting._race import Race, RaceClass

_HEIGHT = 520
#: Height of a line in the legend.
_ENTRY = 20
_INK, _RULE = "#1b1b18", "#dedcd3"


def chart_laps(race: Race) -> Laps:
    """The laps for the charts, with the order of the report behind them.

    Plotly reads some HTML in its texts, so the names are escaped. The charts take
    the finishing order from the session of the laps: it only holds a classification
    if the report uses one.
    """
    view = copy.copy(race.session)
    view._results_published = race.published
    view._results = _escaped(race.results) if race.published else None
    view._laps = Laps(pd.DataFrame(_escaped(race.laps)), session=view)
    return view._laps


def _escaped(table: Any) -> Any:
    columns = {}
    for name in ("CarNumber", "Class", "Driver"):
        if name in table:
            values = {v: escape(v, quote=False) for v in table[name].dropna().unique()}
            if any(key != value for key, value in values.items()):
                columns[name] = table[name].map(values).astype("string")
    return table.assign(**columns)


def of_class(laps: Laps, klass: RaceClass) -> Laps:
    """The laps of a class in :func:`chart_laps`, whose rows are those of the race."""
    return laps.loc[klass.laps.index]


def _in_order(names: Iterable[str], race: Race) -> list[str]:
    """Class names of a chart in the order of the report."""
    order = [_name_key(escape(klass.name, quote=False)) for klass in race.classes]
    keys = {name: _name_key(name) for name in names}
    return sorted(
        keys, key=lambda n: order.index(keys[n]) if keys[n] in order else len(order)
    )


def overview(laps: Laps, race: Race) -> go.Figure:
    """Every car, in the colour of its class, with one legend entry per class."""
    fig = plot_race_trace(laps)
    fig.update_traces(showlegend=False, line={"width": 1, "dash": "solid"})
    for name in _in_order((trace.legendgroup for trace in fig.data), race):
        line = {"color": get_class_color(name), "width": 3}
        fig.add_scatter(
            x=[None], y=[None], mode="lines", name=name, legendgroup=name, line=line
        )
    fig.update_yaxes(title_text="Time against a constant pace (s)")
    return _with_bands(fig, laps)


def trace(laps: Laps, klass: RaceClass) -> go.Figure:
    fig = plot_race_trace(laps, highlight=True)
    fig.update_yaxes(title_text="Time against the median pace (s)")
    return _with_bands(fig, laps)


def gaps(laps: Laps, klass: RaceClass) -> go.Figure:
    return _with_bands(plot_gap(laps, in_class=klass.known, highlight=True), laps)


def strategy(laps: Laps, klass: RaceClass) -> go.Figure:
    return plot_strategy(laps, highlight=True)


def pace(laps: Laps, race: Race) -> go.Figure:
    fig = plot_pace(laps)
    names = _in_order((trace.name for trace in fig.data), race)
    return fig.update_xaxes(categoryorder="array", categoryarray=names)


#: What draws the chart of one class.
ClassChart = Callable[[Laps, "RaceClass"], "go.Figure"]


def _with_bands(fig: go.Figure, laps: Laps) -> go.Figure:
    # The chequered flag is no neutralisation: its band would only hide the finish.
    ended = laps["TrackStatus"].map(status_for_flag, na_action="ignore")
    raced = laps[ended.ne("Chequered").fillna(True).astype(bool)]
    return add_day_night(add_track_status(fig, raced), laps)


def html(fig: go.Figure, name: str, caption: str) -> str:
    """The chart as a part of the page, or nothing if it has no data."""
    if not fig.data:
        return ""
    # Tall enough for the legend of a large class.
    entries = sum(trace.showlegend is not False for trace in fig.data)
    height = max(_HEIGHT, fig.layout.height or 0, _ENTRY * entries + 140)
    axis = {"gridcolor": _RULE, "zerolinecolor": _RULE, "linecolor": _INK}
    fig.update_layout(
        template="plotly_white",
        title=None,
        height=height,
        margin={"l": 64, "r": 16, "t": 40, "b": 52},
        font={"family": FONT, "size": 13, "color": _INK},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        hoverlabel={"font": {"family": FONT}},
        xaxis=axis,
        yaxis=axis | {"exponentformat": "none", "separatethousands": True},
    )
    return _page.chart(name, caption, str(fig.to_json()), height)
