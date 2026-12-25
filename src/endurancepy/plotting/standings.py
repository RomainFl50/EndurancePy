"""Chart of a championship: the standings after each round."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from numbers import Integral
from typing import TYPE_CHECKING, Any, NamedTuple

import numpy as np
import pandas as pd

from endurancepy.plotting._common import _UNKNOWN_CLASS, _import_go
from endurancepy.plotting.colors import (
    get_car_style,
    get_manufacturer_color,
    get_team_color,
)
from endurancepy.season import Season
from endurancepy.standings import (
    PointsInput,
    PointsScheme,
    _resolve_points,
    compute_standings,
)

if TYPE_CHECKING:
    import plotly.graph_objects as go

_METRICS = {"points": "Points", "position": "Position"}

#: Above this many characters in all, the round labels are slanted.
_LEVEL_LABELS = 80

#: (entrant, class), the class being ``None`` outside per-class standings.
_Entrant = tuple[Any, Any]


class _Rounds(NamedTuple):
    """The rounds to score, with their numbers and names."""

    results: list[pd.DataFrame]
    numbers: list[int]
    #: Names that select the points scale. ``None`` reads each ``EventName``.
    names: list[str] | None

    def labels(self) -> list[str]:
        """``R3 · Imola``, or ``R3`` for a round without a name."""
        names = self.names or [_event_label(frame) for frame in self.results]
        return [
            f"R{number} · {name}" if name else f"R{number}"
            for number, name in zip(self.numbers, names, strict=True)
        ]


def _event_label(frame: pd.DataFrame) -> str:
    """The event of a results table, or an empty string when it is not clear."""
    if "EventName" not in frame.columns:
        return ""
    names = frame["EventName"].dropna().unique()
    return str(names[0]).strip() if len(names) == 1 else ""


def _validate_top(value: int | None) -> int | None:
    if value is None:
        return None
    if (
        isinstance(value, (bool, np.timedelta64))
        or not isinstance(value, Integral)
        or value < 1
    ):
        raise ValueError(f"top must be a positive integer or None, got {value!r}")
    return int(value)


def _read_rounds(source: Any, round_names: Sequence[str] | None) -> _Rounds:
    """Take the loaded races of a Season, or one results table per round."""
    if isinstance(source, Season):
        if round_names is not None:
            raise ValueError(
                "round_names only applies to a list of results: "
                "a Season uses the event names of its calendar"
            )
        races = source.races()
        return _Rounds(
            [race.results for race in races.values()],
            list(races),
            [str(source.schedule.get_event_by_round(n)["EventName"]) for n in races],
        )

    results = (
        list(source)
        if isinstance(source, Iterable) and not isinstance(source, pd.DataFrame)
        else [None]
    )
    if not all(isinstance(frame, pd.DataFrame) for frame in results):
        raise ValueError("source must be a Season or a list with one table per round")
    names = None if round_names is None else [str(name) for name in round_names]
    if names is not None and len(names) != len(results):
        raise ValueError("round_names must match the number of results")
    return _Rounds(results, list(range(1, len(results) + 1)), names)


def _entrants(table: pd.DataFrame, by: str, per_class: bool) -> list[_Entrant]:
    classes = table["Class"] if per_class else [None] * len(table)
    return list(zip(table[by], classes, strict=True))


def _last_classes(results: list[pd.DataFrame], by: str) -> dict[Any, str]:
    """The last known class of each entrant, to colour overall standings."""
    classes: dict[Any, str] = {}
    for frame in results:
        if by in frame.columns and "Class" in frame.columns:
            known = frame[frame[by].notna() & frame["Class"].notna()]
            classes.update(zip(known[by], known["Class"].astype(str), strict=True))
    return classes


def _entrant_style(by: str, name: str, klass: str, per_class: bool) -> dict[str, str]:
    """Colour by manufacturer, team or class; the dash and marker by entrant."""
    if by == "CarNumber":
        return get_car_style(name, klass)
    # A make can race in two classes: the class then changes its dash and marker.
    style = get_car_style(f"{klass} {name}" if per_class else name, klass)
    if by == "Manufacturer":
        return {**style, "color": get_manufacturer_color(name)}
    if by == "TeamName":
        return {**style, "color": get_team_color(name)}
    return style


def _hover(by: str, per_class: bool, dropped: bool) -> str:
    round_label = "gross in this round" if dropped else "in this round"
    lines = [
        ("Car " if by == "CarNumber" else "") + "%{fullData.name}",
        "%{customdata[0]}",
        f"%{{customdata[1]:.3~f}} points (%{{customdata[2]:+.3~f}} {round_label})",
        "P%{customdata[3]} · wins: %{customdata[4]}",
    ]
    if per_class:
        lines[0] += " · %{customdata[6]}"
    if dropped:
        lines.append("Dropped: %{customdata[5]:.3~f} points")
    return "<br>".join(lines) + "<extra></extra>"


def _history(
    rounds: _Rounds,
    scheme: PointsScheme,
    *,
    by: str,
    per_class: bool,
    use_source_points: bool,
    best_only: bool,
) -> tuple[pd.DataFrame, dict[_Entrant, list[dict[str, Any]]]]:
    """The final standings, and every entrant's row after each round.

    The standings are computed again for each round, never added up: dropped
    scores and tie-breaks depend on all the rounds so far.
    """
    table = pd.DataFrame()
    history: dict[_Entrant, list[dict[str, Any]]] = {}
    labels = rounds.labels()
    for done, (number, label) in enumerate(
        zip(rounds.numbers, labels, strict=True), start=1
    ):
        table = compute_standings(
            rounds.results[:done],
            points=scheme,
            by=by,
            per_class=per_class,
            round_names=None if rounds.names is None else rounds.names[:done],
            use_source_points=use_source_points,
            best_only=best_only,
        )
        dropped = table["Dropped"] if scheme.drop else [0.0] * len(table)
        for entrant, points, scored, position, wins, lost in zip(
            _entrants(table, by, per_class),
            table["Points"],
            table[f"R{done}"],
            table["Position"],
            table["Wins"],
            dropped,
            strict=True,
        ):
            history.setdefault(entrant, []).append(
                {
                    "Round": number,
                    "Label": label,
                    "Points": float(points),
                    "Scored": float(scored),
                    "Position": int(position),
                    "Wins": int(wins),
                    "Dropped": float(lost),
                }
            )
    return table, history


def plot_standings_evolution(
    source: Season | Iterable[pd.DataFrame],
    *,
    points: PointsInput = None,
    by: str = "CarNumber",
    per_class: bool = False,
    round_names: Sequence[str] | None = None,
    use_source_points: bool = False,
    best_only: bool = False,
    metric: str = "points",
    top: int | None = None,
    title: str | None = None,
) -> go.Figure:
    """Championship points or position after each round, one line per entrant.

    ``source`` is a loaded :class:`~endurancepy.Season`, or one results table per
    round in calendar order. ``points``, ``by``, ``per_class``, ``round_names``,
    ``use_source_points`` and ``best_only`` are those of
    :func:`~endurancepy.compute_standings`. A Season uses its own event names and
    round numbers, so it takes no ``round_names``, and a race that is not loaded
    leaves a gap on the axis.

    The standings are computed again after each round. Dropped scores and ties are
    therefore right at every point, and the last one equals the final standings.
    ``PointsScheme.drop`` applies from the first round: with ``drop=1``, everyone
    has 0 points after round 1.

    A line starts at the first round that the entrant took part in, for both
    metrics: before it, the entrant is not in the standings. The rounds missed
    still count as zero scores. An entrant that stops racing keeps its points, and
    its line goes on to the last round.

    ``metric`` is ``"points"`` or ``"position"`` (P1 at the top). ``top`` keeps the
    first entrants of the final standings, of each class with ``per_class=True``.

    Colours follow the manufacturer with ``by="Manufacturer"``, the team with
    ``by="TeamName"``, and the class otherwise. The dash and marker tell apart
    entrants that share a colour. The legend is in the order of the final standings,
    grouped by class with ``per_class=True``.

    Returns an empty figure when there is nothing to score. Raises ``ValueError``
    for an unknown ``metric``, a ``top`` that is not a positive integer, a
    ``source`` of another type, or ``round_names`` that do not match it.
    """
    go = _import_go()
    if not isinstance(metric, str) or metric not in _METRICS:
        raise ValueError(f"Unknown metric {metric!r}; expected 'points' or 'position'.")
    limit = _validate_top(top)
    # A PointsScheme also gives the score of each round, whatever the input was.
    scheme = _resolve_points(points)
    rounds = _read_rounds(source, round_names)

    if title is None:
        scope = "Class championship" if per_class else "Championship"
        title = f"{scope} {metric} after each round"
    fig = go.Figure(layout={"title": title})
    final, history = _history(
        rounds,
        scheme,
        by=by,
        per_class=per_class,
        use_source_points=use_source_points,
        best_only=best_only,
    )
    if not history:
        return fig

    if limit is not None:
        final = final[final["Position"] <= limit]
    shown = _entrants(final, by, per_class)
    if per_class:
        shown = sorted(shown, key=lambda entrant: str(entrant[1]))
    column = _METRICS[metric]
    shown_classes = {str(klass) for _, klass in shown}
    # A click acts on a whole group: with a single class, it would empty the chart.
    grouped = per_class and len(shown_classes) > 1
    legend_title = None
    if per_class:
        legend_title = "Class" if grouped else shown_classes.pop()
    _add_lines(
        fig,
        {entrant: pd.DataFrame(history[entrant]) for entrant in shown},
        column,
        classes=_last_classes(rounds.results, by),
        by=by,
        per_class=per_class,
        grouped=grouped,
        hovertemplate=_hover(by, per_class, scheme.drop > 0),
    )

    fig.update_layout(
        xaxis_title="Round",
        yaxis_title=column,
        legend_title=legend_title,
    )
    labels = rounds.labels()
    fig.update_xaxes(
        tickmode="array",
        tickvals=rounds.numbers,
        ticktext=labels,
        # Plotly slants long labels to the right and then hides the last one.
        tickangle=-35 if sum(map(len, labels)) > _LEVEL_LABELS else 0,
        ticklabeloverflow="allow",
        automargin=True,
    )
    if metric == "position":
        lowest = max(row["Position"] for entrant in shown for row in history[entrant])
        fig.update_yaxes(range=[lowest + 0.5, 0.5], tick0=1, tickformat="d")
        if lowest <= 20:
            fig.update_yaxes(dtick=1)
    else:
        fig.update_yaxes(autorangeoptions={"include": 0})
    return fig


def _add_lines(
    fig: Any,
    lines: dict[_Entrant, pd.DataFrame],
    column: str,
    *,
    classes: dict[Any, str],
    by: str,
    per_class: bool,
    grouped: bool,
    hovertemplate: str,
) -> None:
    """Add one line per entrant, in the given order."""
    traces: list[dict[str, Any]] = []
    titled: set[str] = set()
    for (entrant, class_name), rows in lines.items():
        name = str(entrant).strip()
        klass = str(class_name) if per_class else classes.get(entrant, _UNKNOWN_CLASS)
        style = _entrant_style(by, name, klass, per_class)
        trace: dict[str, Any] = {
            "type": "scatter",
            "x": rows["Round"].tolist(),
            "y": rows[column].tolist(),
            "mode": "lines+markers",
            "name": name,
            "line": {"color": style["color"], "dash": style["dash"], "width": 2},
            "marker": {"color": style["color"], "symbol": style["symbol"], "size": 8},
            "customdata": [
                [*row, klass]
                for row in rows[
                    ["Label", "Points", "Scored", "Position", "Wins", "Dropped"]
                ].itertuples(index=False, name=None)
            ],
            "hovertemplate": hovertemplate,
        }
        if grouped:
            trace["legendgroup"] = klass
            if klass not in titled:
                trace["legendgrouptitle"] = {"text": klass}
                titled.add(klass)
        traces.append(trace)
    fig.add_traces(traces)
