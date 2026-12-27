"""The charts of the package, laid out for the page of a report."""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable
from html import escape, unescape
from typing import TYPE_CHECKING, Any

import pandas as pd

from endurancepy.core import Laps, _name_key
from endurancepy.plotting import (
    DEFAULT_COLOR,
    add_day_night,
    add_track_status,
    plot_gap,
    plot_pace,
    plot_race_trace,
    plot_strategy,
)
from endurancepy.reporting import _page
from endurancepy.reporting._assets import FONT
from endurancepy.reporting._race import NIGHT
from endurancepy.track_status import status_for_flag

if TYPE_CHECKING:
    import plotly.graph_objects as go

    from endurancepy.reporting._classes import RaceClass
    from endurancepy.reporting._race import Race

_HEIGHT = 520
#: Height of a line in the legend.
_ENTRY = 20
#: Height of a row of labels above a chart; ``add_track_status`` uses up to three.
_LABEL = 16
_INK, _RULE = "#1b1b18", "#dedcd3"


def chart_laps(race: Race) -> Laps:
    """The laps for the charts, with the order of the report behind them.

    Plotly reads some HTML in its texts, so the names are escaped. The charts take
    the finishing order from the session of the laps: it only holds a classification
    if the report uses one.
    """
    view = copy.copy(race.session)
    # The laps after the flag can prove the order. The cars need the same names there.
    view._order_from = race.session
    if (whole := race.session._laps) is not None:
        named = _escaped(whole)
        if not named["CarNumber"].equals(whole["CarNumber"]):
            view._order_from = copy.copy(race.session)
            view._order_from._laps = named
    view._results_published = race.published
    numbered = race.results[race.results["CarNumber"].notna()]
    view._results = _escaped(numbered) if race.published else None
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


def _colors(names: Iterable[str], race: Race) -> dict[str, str]:
    """Class names of a chart -> their colour, in the order of the report."""
    order = {
        _name_key(escape(klass.name, quote=False)): klass.color
        for klass in race.classes
    }
    keys = {_name_key(name): name for name in names}
    found = {keys[key]: color for key, color in order.items() if key in keys}
    return found | {name: DEFAULT_COLOR for name in keys.values() if name not in found}


def overview(laps: Laps, race: Race) -> tuple[go.Figure, list[str]]:
    """Every car, in the colour of its class, with one legend entry per class.

    A car hours behind would squash the others. The first view leaves it out, and it
    is then in the list that comes with the figure.
    """
    fig = plot_race_trace(laps)
    colors = _colors((trace.legendgroup for trace in fig.data), race)
    for trace in fig.data:
        line = {"width": 1, "dash": "solid", "color": colors[trace.legendgroup]}
        trace.update(showlegend=False, line=line)
    lowest = pd.Series({unescape(t.name): min(t.y) for t in fig.data}, dtype="float64")
    highest = max((max(trace.y) for trace in fig.data), default=0.0)
    far = _far_behind(lowest, highest)
    if far:
        bottom = lowest.drop(far).min()
        margin = 0.05 * (highest - bottom)
        fig.update_yaxes(range=[bottom - margin, highest + margin])
    for name, color in colors.items():
        line = {"color": color, "width": 3}
        fig.add_scatter(
            x=[None], y=[None], mode="lines", name=name, legendgroup=name, line=line
        )
    fig.update_yaxes(title_text="Time against a constant pace (s)")
    return _with_bands(fig, laps), far


def _far_behind(lowest: pd.Series, highest: float) -> list[str]:
    """The cars below a gap of a third of the height, a tenth of them at most."""
    ranked = lowest.sort_values()
    few = max(1, len(ranked) // 10)
    count = 0
    for index in range(1, min(few, len(ranked) - 1) + 1):
        below, above = ranked.iloc[index - 1], ranked.iloc[index]
        if above - below > (highest - below) / 3:
            count = index
    return list(ranked.index[:count])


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
    colors = _colors((trace.name for trace in fig.data), race)
    for trace in fig.data:
        trace.update(marker={"color": colors[trace.name]})
    return fig.update_xaxes(categoryorder="array", categoryarray=list(colors))


#: What draws the chart of one class.
ClassChart = Callable[[Laps, "RaceClass"], "go.Figure"]


def _with_bands(fig: go.Figure, laps: Laps) -> go.Figure:
    # The chequered flag is no neutralisation: its band would only hide the finish.
    ended = laps["TrackStatus"].map(status_for_flag, na_action="ignore")
    raced = laps[ended.ne("Chequered").fillna(True).astype(bool)]
    others = len(fig.layout.annotations)
    add_track_status(fig, raced)
    # The labels go above the lines, and a remark on the chart above them.
    for index, label in enumerate(fig.layout.annotations):
        shift = 3 * _LABEL if index < others else -(label.yshift or 0)
        label.update(yanchor="bottom", yshift=shift)
    start, end = NIGHT
    return add_day_night(fig, laps, night_start=start, night_end=end)


def html(fig: go.Figure, name: str, caption: str) -> str:
    """The chart as a part of the page, or nothing if it has no data."""
    if not fig.data:
        return ""
    # Tall enough for the legend of a large class.
    entries = sum(trace.showlegend is not False for trace in fig.data)
    top = 4 * _LABEL + 8 if fig.layout.annotations else 24
    height = max(_HEIGHT, fig.layout.height or 0, _ENTRY * entries + 100 + top)
    axis = {"gridcolor": _RULE, "zerolinecolor": _RULE, "linecolor": _INK}
    fig.update_layout(
        template="plotly_white",
        title=None,
        height=height,
        margin={"l": 64, "r": 16, "t": top, "b": 52},
        font={"family": FONT, "size": 13, "color": _INK},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        hoverlabel={"font": {"family": FONT}},
        xaxis=axis,
        yaxis=axis | {"exponentformat": "none", "separatethousands": True},
    )
    return _page.chart(name, caption, str(fig.to_json()), height)
