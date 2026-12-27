"""The cars that stand out on a race chart, and the finishing order behind them."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from numbers import Integral
from typing import Any

import numpy as np
import pandas as pd

from endurancepy._clock import real_order
from endurancepy._types import is_unclassified
from endurancepy.core import Session, _name_key
from endurancepy.plotting._common import (
    _UNKNOWN_CLASS,
    _clean_car_series,
    _clean_class_series,
    _is_flag,
    _to_timedelta_series,
)
from endurancepy.plotting.colors import _DASHES, _HIGHLIGHT_COLORS

#: How many cars ``highlight=True`` brings out.
_LEADERS = 5

#: Fill pattern of a bar, where a line would change its dash.
_PATTERNS = ("", "/", ".", "x")


@dataclass(frozen=True)
class _Highlight:
    """Cars in finishing order, those that stand out, and the legend title."""

    order: list[str]
    cars: list[str]
    legend: str

    def look(self, car: str) -> tuple[str, str, str] | None:
        """Colour, dash and bar pattern of a highlighted car, else ``None``."""
        if car not in self.cars:
            return None
        # The dash only changes once every colour is in use.
        turn, index = divmod(self.cars.index(car), len(_HIGHLIGHT_COLORS))
        turn %= len(_DASHES)
        return _HIGHLIGHT_COLORS[index], _DASHES[turn], _PATTERNS[turn]

    def note_missing(self, fig: Any, drawn: Iterable[str]) -> None:
        """Say on the chart which highlighted cars it could not draw.

        The next car does not take the place: its colour would then differ from one
        chart to another.
        """
        missing = [car for car in self.cars if car not in set(drawn)]
        if missing:
            fig.add_annotation(
                text=f"No data here for car {', '.join(missing)}",
                showarrow=False,
                **{"xref": "paper", "x": 1, "xanchor": "right"},
                **{"yref": "paper", "y": 1, "yanchor": "bottom"},
            )


def _blank(fig: Any, highlight: _Highlight | None) -> Any:
    """A chart with nothing to draw: it names the highlighted cars, if any."""
    if highlight is not None:
        highlight.note_missing(fig, ())
    return fig


def _is_whole(value: Any) -> bool:
    """Whether ``value`` is an integer (numpy counts durations as integers)."""
    return (
        isinstance(value, Integral)
        and not _is_flag(value)
        and not isinstance(value, np.timedelta64)
    )


def _checked_highlight(value: Any) -> int | list[str]:
    """How many cars, or which ones; 0 for none. Raise ``ValueError`` otherwise."""
    if _is_flag(value):
        return _LEADERS if value else 0
    if _is_whole(value) and value > 0:
        return int(value)
    named = [value] if isinstance(value, str) else value
    if isinstance(named, Iterable) and not isinstance(named, (bytes, bytearray)):
        items = list(named)
        cars = [str(i).strip() for i in items if isinstance(i, str) or _is_whole(i)]
        if cars and len(cars) == len(items) and all(cars):
            return list(dict.fromkeys(cars))
    raise ValueError(
        "highlight must be True, False, a positive number of cars or a list of "
        f"car numbers, not {value!r}"
    )


def _published(source: Any) -> pd.DataFrame | None:
    """The published classification behind ``source``, if its session holds one.

    ``Session.results`` would estimate one from all the laps when there is none.
    """
    session = source
    if isinstance(source, pd.DataFrame):
        # A plain table can have a column with this name.
        session = getattr(source, "session", None)
    if isinstance(session, Session) and session._results_published:
        return session._results
    return None


def _class_by_car(frame: pd.DataFrame) -> dict[str, str]:
    """Class of each car; ``ValueError`` when two classes share a number."""
    pairs = frame.loc[frame["_klass"] != _UNKNOWN_CLASS, ["_car", "_klass"]]
    pairs = pairs.drop_duplicates()
    pairs = pairs.assign(_key=pairs["_klass"].map(_name_key))
    pairs = pairs.drop_duplicates(["_car", "_key"])
    shared = pairs.loc[pairs["_car"].duplicated(), "_car"].unique()
    if len(shared):
        raise ValueError(
            f"highlight: car {', '.join(shared)} is in several classes; "
            "pass the laps of one class"
        )
    return dict(zip(pairs["_car"], pairs["_key"], strict=True))


def _finishing_order(source: Any, frame: pd.DataFrame) -> list[str]:
    """The cars of ``frame`` (see :func:`_prep`) in finishing order.

    The published classification decides, and cars that it does not classify come
    last. Cars without a position there, or all of them without a classification,
    are in the order of these laps: distance, then real order at the line.

    A car is found by class and number. When its class is unknown, in the laps or in
    the classification, the number alone is enough if a single row can be meant.
    """
    class_of = _class_by_car(frame)
    order: Any = pd.NaT
    if "Time" in frame.columns:
        timed = frame.assign(Time=_to_timedelta_series(frame["Time"]))
        order = real_order(timed, source)[0].array
    last = (
        frame[["_car", "LapNumber"]]
        .assign(_order=order)
        .sort_values("LapNumber", kind="stable")
        .drop_duplicates("_car", keep="last")
        .sort_values(["LapNumber", "_order"], ascending=[False, True])
    )
    on_the_road = last["_car"].tolist()

    results = _published(source)
    if results is None or results.empty:
        return on_the_road
    position = pd.to_numeric(results["Position"], errors="coerce").astype("float64")
    unknown = _name_key(_UNKNOWN_CLASS)
    rows: dict[str, list[tuple[str, tuple[int, float]]]] = {}
    for car, klass, place, out in zip(
        _clean_car_series(results["CarNumber"]),
        _clean_class_series(results).map(_name_key),
        position.fillna(np.inf),
        is_unclassified(results["Status"]),
        strict=True,
    ):
        rank = (2 if out else 0 if np.isfinite(place) else 1, place)
        rows.setdefault(car, []).append((klass, rank))

    def rank_of(car: str) -> tuple[int, float]:
        own = class_of.get(car, unknown)
        found = rows.get(car, [])
        exact = [rank for klass, rank in found if klass == own != unknown]
        loose = [rank for klass, rank in found if unknown in (klass, own)]
        if exact:
            return exact[0]
        return loose[0] if len(loose) == 1 else (1, np.inf)

    # The sort is stable, so ties keep the order of the laps.
    return sorted(on_the_road, key=rank_of)


def _choose(
    wanted: int | list[str], source: Any, frame: pd.DataFrame
) -> _Highlight | None:
    """Apply a :func:`_checked_highlight` value; ``None`` without it or without laps.

    ``frame`` comes from :func:`_prep`. It holds every car of the source, before a
    chart drops the laps that it cannot draw: a car then has the same colour on all
    the charts.
    """
    if not wanted or frame.empty:
        return None
    order = _finishing_order(source, frame)
    if isinstance(wanted, int):
        cars = order[:wanted]
    else:
        cars = wanted
        unknown = [car for car in cars if car not in order]
        if unknown:
            raise ValueError(
                f"highlight: no laps of car {', '.join(unknown)}; "
                f"the cars are {', '.join(order)}"
            )
    classes = frame["_klass"].unique()
    named = len(classes) == 1 and classes[0] != _UNKNOWN_CLASS
    return _Highlight(order, cars, str(classes[0]) if named else "Car")
