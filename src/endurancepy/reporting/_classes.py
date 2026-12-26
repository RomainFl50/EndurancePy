"""The classes of a race, and what makes the winner of one of them uncertain."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import pandas as pd

from endurancepy._clock import CLOCK_TOLERANCE
from endurancepy._types import is_unclassified
from endurancepy.core import CarResult, Laps, SessionResults, _name_key
from endurancepy.plotting import CLASS_COLORS, DEFAULT_COLOR, get_class_color
from endurancepy.plotting.colors import _HIGHLIGHT_COLORS
from endurancepy.track_status import status_for_flag

#: From this many laps between the two files, for most cars, one of them stops before
#: the end. A result counted back or a penalty moves a car by a lap or two.
LAPS_APART = 5


@dataclass(frozen=True)
class RaceClass:
    """The cars of one class; the whole field when the race has no classes."""

    name: str
    known: bool
    color: str
    laps: Laps
    results: SessionResults
    #: Position in the class of each row of ``results``, missing if not classified.
    #: With a ``doubt`` about the winner, it is the published overall position.
    places: pd.Series
    #: Why the classification does not tell who won, or nothing if it does.
    doubt: str

    @property
    def first(self) -> CarResult | None:
        """The car in first place, unless there is a doubt."""
        rows = self.results[self.places.eq(1).fillna(False).astype(bool)]
        return None if self.doubt or rows.empty else rows.iloc[0]


# --- the same classes in both files -----------------------------------------
def _key(name: object) -> str | None:
    return None if pd.isna(name) else _name_key(str(name)) or None


def reconcile(
    laps: Laps, results: SessionResults | None
) -> tuple[Laps, SessionResults | None, list[str]]:
    """Both tables with one spelling per class, and the classes that one of them lacks.

    A car takes a missing class from the other table if that leaves no choice. The
    cars that have several classes are returned: their rows stay as they are.
    """
    spelling: dict[str, str] = {}
    found: dict[str, set[str]] = {}
    for table in (results, laps):
        if table is None:
            continue
        pairs = table[["CarNumber", "Class"]].drop_duplicates()
        for car, name in pairs.itertuples(index=False, name=None):
            if key := _key(name):
                spelling.setdefault(key, str(name).strip())
                if pd.notna(car):
                    found.setdefault(car, set()).add(key)
    only = {car: spelling[min(keys)] for car, keys in found.items() if len(keys) == 1}

    def classes(table: pd.DataFrame) -> pd.Series:
        named = table["Class"].map(_key).map(spelling).astype("string")
        return named.fillna(table["CarNumber"].map(only).astype("string"))

    if results is not None:
        results = results.assign(Class=classes(results))
    named = classes(laps)
    if not named.equals(laps["Class"].astype("string")):
        laps = _with_classes(laps, named)
    return laps, results, [car for car, keys in found.items() if len(keys) > 1]


def _with_classes(laps: Laps, classes: pd.Series) -> Laps:
    """A copy of the laps with other classes, and the order and gaps that follow."""
    from endurancepy.alkamel.analysis import _derive_gaps, _derive_positions

    table = pd.DataFrame(laps).assign(Class=classes).reset_index(drop=True)
    _derive_positions(table)
    _derive_gaps(table)
    return Laps(table.astype(laps.dtypes.to_dict()), session=laps.session)


# --- a classification that is not the last one ------------------------------
def raced_on(laps: Laps, results: SessionResults) -> pd.Series:
    """Whether each classified car raced on after its row was written.

    Its published time is then the one of an earlier crossing of the line, on the
    published lap. That tells an earlier snapshot from a penalty, which changes the
    lap or the time alone. The laps after the chequered flag do not count, nor does a
    lap or so when the race ended under a red flag: its result is counted back.
    Missing for a car that cannot be compared.
    """
    status = laps["TrackStatus"].map(status_for_flag, na_action="ignore")

    def under(name: str) -> pd.DataFrame:
        return laps[status.eq(name).fillna(False).astype(bool)]

    last = laps.groupby("CarNumber")["LapNumber"].max()
    flagged = under("Chequered").groupby("CarNumber")["LapNumber"].min()
    finish = flagged.reindex(last.index).fillna(last)
    red, green = under("RedFlag")["Time"].max(), under("GreenFlag")["Time"].max()
    counted_back = pd.notna(red) and not green > red

    cars, count = results["CarNumber"], results["Laps"].astype("float64")
    extra = cars.map(finish).astype("float64") - count
    crossings = laps.drop_duplicates(["CarNumber", "LapNumber"])
    times = crossings.set_index(["CarNumber", "LapNumber"])["Time"]
    rows = pd.MultiIndex.from_arrays([cars.fillna(""), count])
    crossed = pd.Series(times.reindex(rows).to_numpy(), index=results.index)
    same = (results["Time"] - crossed).abs().le(CLOCK_TOLERANCE)
    same |= results["Time"].isna()
    earlier = extra.ge(LAPS_APART) | (extra.ge(1) & same & (not counted_back))
    unknown = extra.isna() | is_unclassified(results["Status"])
    return earlier.astype("boolean").mask(unknown)


def most(cars: pd.Series) -> bool:
    """Whether a statement is true for more than half of the cars it is known for."""
    known = cars.dropna().astype(bool)
    return bool(len(known) and known.mean() > 0.5)


# --- the classes and their winners ------------------------------------------
def split(
    laps: Laps, results: SessionResults, earlier: pd.Series | None
) -> list[RaceClass]:
    """The classes, in the order of their best placed car.

    ``earlier`` is the answer of :func:`raced_on` for a published classification, and
    ``None`` for an estimated order.
    """
    names = [*results["Class"].dropna(), *laps["Class"].dropna().unique()]
    names = list(dict.fromkeys(names))
    colors = _colors(names)
    unnamed = results[results["Class"].isna()]

    def build(name: str, own: SessionResults, own_laps: Laps) -> RaceClass:
        known = name in colors
        doubt = ""
        if earlier is not None:
            others = unnamed if known else unnamed.iloc[:0]
            doubt = _doubt(own, results, others, earlier.loc[own.index])
        if names and not known:
            doubt = "the class of these cars is unknown"
        # As floats: pandas 2.3 also ranks the missing values of an Int64 column.
        places = own["Position"].astype("float64")
        places = places.where(~is_unclassified(own["Status"]))
        if not doubt:
            places = places.rank(method="min")
        color = colors.get(name, DEFAULT_COLOR)
        places = places.astype("Int64")
        return RaceClass(name, known, color, own_laps, own, places, doubt)

    if not names:
        return [build("Overall", results, laps)]
    classes = [
        build(name, results[_equals(results, name)], laps[_equals(laps, name)])
        for name in names
    ]
    lost = laps[laps["Class"].isna()]
    if len(unnamed) or len(lost):
        classes.append(build("Class unknown", unnamed, lost))
    return classes


def _equals(table: pd.DataFrame, name: str) -> pd.Series:
    return table["Class"].eq(name).fillna(False).astype(bool)


def _doubt(
    own: SessionResults,
    results: SessionResults,
    unnamed: SessionResults,
    earlier: pd.Series,
) -> str:
    """Why the first classified car of ``own`` may not be the winner, if it may not.

    ``unnamed`` are the cars of the other classes that could belong to this one.
    """
    place = own["Position"].where(~is_unclassified(own["Status"])).astype("float64")
    best = place.min()
    if pd.isna(best):
        return "no car is classified"
    first = own[place.eq(best)]
    if len(first) > 1:
        return "several cars share the first place"
    car = first.iloc[0]
    if pd.isna(car["CarNumber"]):
        return "the car in first place has no number"
    if pd.notna(car["Laps"]) and car["Laps"] == 0:
        return "the car in first place has no laps"
    if results["Position"].lt(best).sum() < best - 1:
        return "a place ahead is missing from the classification"
    finished = unnamed[~is_unclassified(unnamed["Status"])]
    if finished["Position"].le(best).any():
        return "a car ahead or level has no known class"
    if most(earlier) or earlier.loc[first.index].fillna(False).any():
        return "the cars raced on after the lap and time of the classification"
    return ""


def _colors(names: Iterable[str]) -> dict[str, str]:
    """A colour per class. Those without their own get the most distinct ones left."""
    colors = {name: get_class_color(name) for name in names}
    used = [color for color in colors.values() if color != DEFAULT_COLOR]
    spare = list(dict.fromkeys((*_HIGHLIGHT_COLORS, *CLASS_COLORS.values())))
    for name in sorted(colors):
        if colors[name] != DEFAULT_COLOR:
            continue
        spare = [color for color in spare if color not in used]
        if not spare:
            break
        colors[name] = max(
            spare, key=lambda c: min((_distance(c, u) for u in used), default=0)
        )
        used.append(colors[name])
    return colors


def _distance(color: str, other: str) -> int:
    pairs = zip(bytes.fromhex(color[1:]), bytes.fromhex(other[1:]), strict=True)
    return sum((a - b) ** 2 for a, b in pairs)
