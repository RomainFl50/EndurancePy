"""What a report can say of a race, and how sure it is."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import pandas as pd

from endurancepy._types import is_unclassified
from endurancepy.alkamel.matching import _normalize_session
from endurancepy.core import (
    CarResult,
    Laps,
    Session,
    SessionResults,
    _is_settled,
    _name_key,
)
from endurancepy.exceptions import DataNotLoadedError
from endurancepy.results import from_laps
from endurancepy.track_status import status_for_flag

#: Words of the sessions that are held around a race and can be named after it.
_NOT_A_RACE = frozenset(
    "practice qualifying qualification hyperpole warm test prologue grid".split()
)

#: From this many laps between the two files, for half of the cars, one of them stops
#: before the end. A result counted back or a penalty moves a car by a lap or two.
_LAPS_APART = 5


@dataclass(frozen=True)
class RaceClass:
    """The cars of one class; the whole field when the race has no classes."""

    name: str
    known: bool
    laps: Laps
    results: SessionResults
    #: Position in the class of each row of ``results``, missing if not classified.
    places: pd.Series


@dataclass(frozen=True)
class Race:
    """A race to report on. ``laps`` is empty when only the results are known."""

    session: Session
    laps: Laps
    results: SessionResults
    #: Whether ``results`` is the published classification, not an estimate.
    published: bool
    #: Whether the cars may still be racing.
    running: bool
    classes: list[RaceClass]
    #: What the reader must know before reading the figures.
    notes: list[str]

    def winner(self, klass: RaceClass) -> CarResult | None:
        """The one classified car in first place of a class, if it is certain.

        A car whose class is unknown and that finished ahead could be the winner.
        """
        first = klass.places.eq(1).fillna(False).astype(bool)
        raced = klass.results["Laps"].ne(0).fillna(True).astype(bool)
        rows = klass.results[first & raced]
        if len(rows) != 1:
            return None
        car = rows.iloc[0]
        for other in self.classes:
            if other.known or other is klass:
                continue
            finished = other.results[~is_unclassified(other.results["Status"])]
            if finished["Position"].lt(car["Position"]).any():
                return None
        return car

    @property
    def flags_known(self) -> bool:
        return bool(self.laps["TrackStatus"].notna().any())


def is_race(session: Session) -> bool:
    words = set(_normalize_session(session.name).split())
    return "race" in words and not words & _NOT_A_RACE


def read_race(session: Session) -> Race:
    """Sort out what the session holds. Nothing is downloaded.

    Raises ``DataNotLoadedError`` for a session that is not loaded, and
    ``ValueError`` when neither its laps nor its classification can be used.
    """
    if session._laps is None and session._results is None:
        raise DataNotLoadedError(
            "The session is not loaded; call Session.load() before report()."
        )
    laps = _usable_laps(session)
    published = _published(session)
    if laps.empty and published is None:
        raise ValueError(f"{session!r} has no usable laps or classification to report.")

    notes = []
    ahead = _laps_ahead(laps, published)
    if ahead >= _LAPS_APART:
        published = None
        notes.append(
            "The classification stops before the laps do, so it is an intermediate "
            "one and is ignored."
        )
    elif ahead <= -_LAPS_APART:
        notes.append(
            "The laps stop before the classification does: the charts and the "
            "tables made from them miss the end of the race."
        )
    if published is None:
        notes.append(
            "Order estimated from the laps, by distance then time. There is no "
            "usable published classification, so no winner is announced, and "
            "penalties and retirements are unknown."
        )
        results = from_laps(laps, session=session)
    else:
        results = published

    recent = not laps.empty and _is_recent(session)
    finished = laps["TrackStatus"].map(status_for_flag, na_action="ignore")
    running = recent and not finished.eq("Chequered").any()
    if running:
        notes.append(
            "The race may not be over: it started less than 3 days ago and no car "
            "has taken the chequered flag in this data. The order can change."
        )
    elif recent and published is not None:
        notes.append(
            "The race started less than 3 days ago: the published classification can "
            "still be corrected."
        )
    classes = _classes(laps, results)
    if not any(c.known for c in classes):
        notes.append("Classes unknown: the cars are compared as one field.")
    if len(laps) and laps["TrackStatus"].isna().all():
        notes.append(
            "Neutralisations unknown: the source has no flags, so a safety car or "
            "another neutralisation would only show as slow laps."
        )
    return Race(
        session=session,
        laps=laps,
        results=results,
        published=published is not None,
        running=bool(running),
        classes=classes,
        notes=notes,
    )


def _usable_laps(session: Session) -> Laps:
    laps = session._laps
    if laps is None:
        from endurancepy.alkamel.analysis import to_laps

        return to_laps(pd.DataFrame(), session=session)
    return laps[laps["CarNumber"].notna() & laps["LapNumber"].gt(0)]


def _published(session: Session) -> SessionResults | None:
    """The published classification, unless it names no car."""
    results = session._results
    if results is None or not session._results_published:
        return None
    results = results[results["CarNumber"].notna()]
    return None if results.empty else results


def _laps_ahead(laps: Laps, published: SessionResults | None) -> float:
    """How many more laps the cars have in the laps than in the classification."""
    if published is None or laps.empty:
        return 0.0
    driven = laps.groupby("CarNumber")["LapNumber"].max()
    ranked = published[~is_unclassified(published["Status"])]
    counted = ranked["Laps"].astype("float64")
    ahead = ranked["CarNumber"].map(driven).astype("float64") - counted
    return 0.0 if ahead.isna().all() else float(ahead.median())


def _is_recent(session: Session) -> bool:
    start = session.start
    if pd.isna(start) or start > dt.datetime.now() + dt.timedelta(days=1):
        return False
    return not _is_settled(start)


def _classes(laps: Laps, results: SessionResults) -> list[RaceClass]:
    """The classes, in the order of their best placed car."""
    names: dict[str, str] = {}
    for table in (results, laps):
        for name in table["Class"].dropna().unique():
            if key := _name_key(str(name)):
                names.setdefault(key, str(name).strip())
    classified = ~is_unclassified(results["Status"])
    if not names:
        places = results["Position"].where(classified).rank(method="min")
        return [RaceClass("Overall", False, laps, results, places.astype("Int64"))]
    places = results["PositionInClass"].where(classified)
    classes = []
    for name in names.values():
        own = results.pick_classes(name)
        classes.append(
            RaceClass(name, True, laps.pick_classes(name), own, places.loc[own.index])
        )
    others = _unnamed(laps, names), _unnamed(results, names)
    if len(others[0]) or len(others[1]):
        nowhere = pd.Series(pd.NA, index=others[1].index, dtype="Int64")
        classes.append(RaceClass("Class unknown", False, *others, nowhere))
    return classes


def _unnamed(table: pd.DataFrame, names: dict[str, str]) -> pd.DataFrame:
    keys = table["Class"].map(lambda v: _name_key(str(v)), na_action="ignore")
    return table[~keys.isin(list(names))]
