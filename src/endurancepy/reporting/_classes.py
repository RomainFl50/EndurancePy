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


# --- the end of the race ----------------------------------------------------
def _under(laps: Laps, status: str) -> pd.Series:
    """Whether each lap ended under a status; an unknown flag is not that one."""
    seen = laps["TrackStatus"].map(status_for_flag, na_action="ignore")
    return seen.eq(status).fillna(False).astype(bool)


def until_the_flag(laps: Laps) -> Laps:
    """The laps of the race: those of a car after its first chequered flag are not."""
    flagged = laps[_under(laps, "Chequered")].groupby("CarNumber")["LapNumber"].min()
    after = laps["LapNumber"] > laps["CarNumber"].map(flagged).astype("float64")
    return _with_classes(laps[~after], laps["Class"]) if after.any() else laps


def ended_under_red(laps: Laps) -> bool:
    """Whether the red flag is the last one of the race: its result is counted back.

    After a restart, even behind the safety car, some car crosses the line under
    another flag, or without one, which proves nothing.
    """
    stopped = _under(laps, "RedFlag")
    red, others = laps[stopped], laps[~stopped]
    if red.empty or others["Time"].max() > red["Time"].max():
        return False
    last = others["CarNumber"].map(red.groupby("CarNumber")["LapNumber"].max())
    return not (others["LapNumber"] > last.astype("float64")).any()


# --- the two files compared -------------------------------------------------
@dataclass(frozen=True)
class Comparison:
    """What the laps say of the published classification, row by row."""

    #: Laps of each row. A missing number is found from the time, if a lap has it.
    count: pd.Series
    #: Last lap of each row in the laps, missing for a car that has none.
    finish: pd.Series
    #: Whether the car raced on after its row was written, missing if not comparable.
    earlier: pd.Series
    #: Whether the car has later laps, and no times to tell why.
    unverified: pd.Series
    #: Time at the line at the end of the published lap.
    crossed: pd.Series
    #: Whether the result was counted back, after a red flag that ended the race.
    counted_back: bool
    #: The laps of the cars that the classification does not list.
    omitted: Laps


def compare(laps: Laps, results: SessionResults) -> Comparison:
    """Compare the classification with ``laps``, which stop at the chequered flag.

    A car raced on if its published time is the one of an earlier crossing of the
    line, on the published lap. That tells an earlier snapshot from a penalty, which
    changes the lap or the time alone. A lap or so does not count when the race ended
    under a red flag.
    """
    cars, counted_back = results["CarNumber"], ended_under_red(laps)
    count = results["Laps"].astype("float64").fillna(_laps_at(laps, results))
    finish = cars.map(laps.groupby("CarNumber")["LapNumber"].max()).astype("float64")
    extra = finish - count
    crossed = _crossings(laps, cars, count)
    same = (results["Time"] - crossed).abs().le(CLOCK_TOLERANCE)
    same |= results["Time"].isna()
    later = extra.ge(1) & (not counted_back)
    earlier = extra.ge(LAPS_APART) | (later & same)
    unknown = extra.isna() | is_unclassified(results["Status"])
    unverified = later & ~earlier & crossed.isna() & ~unknown
    return Comparison(
        count,
        finish,
        earlier.astype("boolean").mask(unknown),
        unverified.astype(bool),
        crossed,
        counted_back,
        laps[~laps["CarNumber"].isin(cars.dropna())],
    )


def _laps_at(laps: Laps, results: SessionResults) -> pd.Series:
    """The lap that a car ended at its published time, for the rows without laps."""
    found = {}
    rows = results.loc[results["Laps"].isna(), ["CarNumber", "Time"]].dropna()
    for index, car, time in rows.itertuples(name=None):
        near = (laps["Time"] - time).abs().le(CLOCK_TOLERANCE)
        found[index] = laps.loc[near & laps["CarNumber"].eq(car), "LapNumber"].max()
    return pd.Series(found, index=results.index, dtype="float64")


def _crossings(laps: Laps, cars: pd.Series, count: pd.Series) -> pd.Series:
    """The time at which each car ended the lap of that number."""
    first = laps.drop_duplicates(["CarNumber", "LapNumber"])
    times = first.set_index(["CarNumber", "LapNumber"])["Time"]
    rows = pd.MultiIndex.from_arrays([cars.fillna(""), count])
    return pd.Series(times.reindex(rows).to_numpy(), index=cars.index)


def most(cars: pd.Series) -> bool:
    """Whether a statement is true for more than half of the cars it is known for."""
    known = cars.dropna().astype(bool)
    return bool(len(known) and known.mean() > 0.5)


# --- the classes and their winners ------------------------------------------
def split(
    laps: Laps, results: SessionResults, compared: Comparison | None
) -> list[RaceClass]:
    """The classes, in the order of their best placed car.

    ``compared`` is the answer of :func:`compare` for a published classification, and
    ``None`` for an estimated order.
    """
    names = [*results["Class"].dropna(), *laps["Class"].dropna().unique()]
    names = list(dict.fromkeys(names))
    colors = _colors(names)
    unnamed = results[results["Class"].isna()]

    def build(name: str, own: SessionResults, own_laps: Laps) -> RaceClass:
        known = name in colors
        doubt = ""
        if compared is not None:
            others = unnamed if known else unnamed.iloc[:0]
            doubt = _doubt(own, results, others)
            if not doubt:
                doubt = _contradiction(own, compared, name if known else None)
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
    own: SessionResults, results: SessionResults, unnamed: SessionResults
) -> str:
    """Why the first classified car of ``own`` may not be the winner, if it may not.

    ``unnamed`` are the cars of the other classes that could belong to this one.
    """
    place = _places(own)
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
    return ""


def _places(own: SessionResults) -> pd.Series:
    place = own["Position"].where(~is_unclassified(own["Status"]))
    return place.astype("float64")


def _contradiction(own: SessionResults, compared: Comparison, name: str | None) -> str:
    """What the laps have against the first car of ``own``, of the class ``name``."""
    first = _places(own).idxmin()
    count, earlier = compared.count[first], compared.earlier.loc[own.index]
    if pd.isna(count):
        return "the number of laps of the car in first place is unknown"
    if most(earlier) or bool(earlier.fillna(False)[first]):
        return "the cars raced on after the lap and time of the classification"
    unverified = compared.unverified.loc[own.index]
    if unverified[first] and most((earlier | unverified).mask(earlier.isna())):
        return "the cars have later laps, and no times to compare with the results"

    omitted = compared.omitted
    if name is not None:
        omitted = omitted[_equals(omitted, name) | omitted["Class"].isna()]
    time = own.at[first, "Time"]
    if pd.isna(time):
        time = compared.crossed[first]
    rivals = _level_with(omitted, count, time, compared.counted_back)
    if (seen := compared.finish[first]) < count:
        rivals = sorted({*rivals, *_still_racing(omitted, seen)})
    if rivals:
        return f"{_named(rivals)} missing from the classification and could have won"
    return ""


def _level_with(
    laps: Laps, count: float, time: pd.Timedelta, counted_back: bool
) -> list[str]:
    """The cars of ``laps`` that are not proven to be behind that lap and time.

    When the result is counted back, the laps that follow do not count.
    """
    last = laps.groupby("CarNumber")["LapNumber"].max()
    cars = pd.Series(last.index, index=last.index)
    crossed = _crossings(laps, cars, pd.Series(count, index=last.index))
    level = last.ge(count) & ~(crossed > time)
    return list(last.index[level if counted_back else level | last.gt(count)])


def _still_racing(laps: Laps, lap: float) -> list[str]:
    """The cars close to ``lap``, the last known one of the winner, without a flag.

    The laps then stop before the end, which such a car could have won.
    """
    last = laps.groupby("CarNumber")["LapNumber"].max()
    flagged = laps.loc[_under(laps, "Chequered"), "CarNumber"]
    return list(last.index[last.gt(lap - LAPS_APART) & ~last.index.isin(flagged)])


def _named(cars: list[str]) -> str:
    """The cars, with the verb that follows."""
    return f"car {cars[0]} is" if len(cars) == 1 else f"cars {', '.join(cars)} are"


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
