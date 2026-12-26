"""What a report can say of a race, and how sure it is."""

from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

from endurancepy._types import is_unclassified
from endurancepy.alkamel.matching import _normalize_session
from endurancepy.core import CarResult, Laps, Session, SessionResults, _is_settled
from endurancepy.exceptions import DataNotLoadedError
from endurancepy.reporting._classes import (
    LAPS_APART,
    RaceClass,
    most,
    raced_on,
    reconcile,
    split,
)
from endurancepy.results import from_laps
from endurancepy.track_status import FLAG_STATUS, status_for_flag

#: Words of the sessions that are held around a race and can be named after it.
_NOT_A_RACE = frozenset(
    "practice qualifying qualification hyperpole warm test prologue grid pre post "
    "race races and".split()
)
#: Words of a result that is not the last one: "Race (Provisional)", "Race 1 Hour 3".
_EARLY = (
    r"(?:provisional|unofficial|interim|intermediate|partial|hour \d+"
    r"|after \d+ ?h(?:ours?)?)"
)
_RACE_RE = re.compile(
    rf"(?P<before>.*?)\brace(?: \d+)?(?: {_EARLY})*"
    r"(?: (?:final|official|results?|classification))*"
)

#: Night by the clock, in hours: the default of the package.
NIGHT = (20.0, 6.0)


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
    #: Whether the name of the session says that the result is not the last one.
    early: bool
    classes: list[RaceClass]
    #: What the reader must know before reading the figures.
    notes: list[str]

    def winner(self, klass: RaceClass) -> CarResult | None:
        """The winner of a class, if the data leaves no doubt."""
        return klass.first if self.final else None

    @property
    def final(self) -> bool:
        """Whether the order can be the final one."""
        return self.published and not self.running and not self.early

    @property
    def flag_gap(self) -> str:
        """Why the flags say nothing of the race, or nothing if they do."""
        return _flag_gap(self.laps)

    @property
    def has_night(self) -> bool:
        start, end = NIGHT
        hour = self.laps["Hour"] % 24
        return bool((hour.ge(start) | hour.lt(end)).any())


def is_race(session: Session) -> bool:
    """Whether the name is the one of a single race, provisional or not."""
    name = _RACE_RE.fullmatch(_normalize_session(session.name))
    return name is not None and not set(name["before"].split()) & _NOT_A_RACE


class _NoReportData(ValueError):
    """There is nothing to show in the requested report."""


def read_race(session: Session) -> Race:
    """Sort out what the session holds. Nothing is downloaded.

    Raises ``DataNotLoadedError`` for a session that is not loaded, and
    ``ValueError`` when neither its laps nor its classification can be used.
    """
    if session._laps is None and session._results is None:
        raise DataNotLoadedError(
            "The session is not loaded; call Session.load() before report()."
        )
    laps, published, split_cars = reconcile(_usable_laps(session), _published(session))
    if laps.empty and published is None:
        raise _NoReportData(
            f"{session!r} has no usable laps or classification to report."
        )

    notes = []
    earlier = None
    if published is not None:
        earlier = raced_on(laps, published)
        if most(earlier):
            published = earlier = None
            notes.append(
                "The classification is an intermediate one and is ignored: the cars "
                "raced on after the lap and time that it gives."
            )
        elif _laps_missing(laps, published):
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
    results = from_laps(laps, session=session) if published is None else published
    running, doubts = _doubts(session, laps, published is not None)
    classes = split(laps, results, earlier)
    return Race(
        session=session,
        laps=laps,
        results=results,
        published=published is not None,
        running=running,
        early=_is_early(session),
        classes=classes,
        notes=[*notes, *doubts, *_gaps(laps, classes, split_cars)],
    )


def _usable_laps(session: Session) -> Laps:
    laps = session._laps
    if laps is None:
        from endurancepy.alkamel.analysis import to_laps

        return to_laps(pd.DataFrame(), session=session)
    usable = laps["CarNumber"].notna() & laps["LapNumber"].gt(0)
    return laps[usable].reset_index(drop=True)


def _published(session: Session) -> SessionResults | None:
    """The published classification, unless it names no car.

    A row without a number is kept for its position: the next car did not win.
    """
    results = session._results
    if results is None or not session._results_published:
        return None
    if results["CarNumber"].isna().all():
        return None
    kept = results["CarNumber"].notna() | results["Position"].notna()
    return results[kept].reset_index(drop=True)


def _laps_missing(laps: Laps, published: SessionResults) -> bool:
    """Whether most cars have far fewer laps than in the classification."""
    driven = laps.groupby("CarNumber")["LapNumber"].max()
    ranked = published[~is_unclassified(published["Status"])]
    # The conversions are for empty tables, whose columns keep the type of the texts.
    seen = ranked["CarNumber"].map(driven).astype("float64")
    missing = ranked["Laps"].astype("float64") - seen
    return most(missing.ge(LAPS_APART).astype("boolean").mask(missing.isna()))


def _is_early(session: Session) -> bool:
    return bool(re.search(rf"\b{_EARLY}\b", _normalize_session(session.name)))


def _doubts(session: Session, laps: Laps, published: bool) -> tuple[bool, list[str]]:
    """Whether the race may still be running, and what to say of its order."""
    notes = []
    if _is_early(session):
        notes.append(
            "The name of the session says that it is not the final result, so no "
            "winner is announced."
        )
    start = session._clock.start
    if pd.isna(start):
        start = session._start_hint
    if _is_settled(start):
        return False, notes
    status = laps["TrackStatus"].map(status_for_flag, na_action="ignore")
    running = not status.eq("Chequered").any()
    if running:
        notes.append(
            "The race may not be over: it started less than 3 days ago and no car "
            "has taken the chequered flag in this data. The order can change, so no "
            "winner is announced."
        )
    elif published:
        notes.append(
            "The race started less than 3 days ago: the published classification can "
            "still be corrected."
        )
    return running, notes


def _gaps(laps: Laps, classes: list[RaceClass], split_cars: list[str]) -> list[str]:
    """What is missing or contradictory in the data."""
    notes = []
    if not any(c.known for c in classes):
        notes.append("Classes unknown: the cars are compared as one field.")
    if split_cars:
        cars = f"car{'s' * (len(split_cars) > 1)} {', '.join(sorted(split_cars))}"
        notes.append(
            f"The data gives several classes for {cars}: the results follow the "
            "classification, and the rest follows the laps."
        )
    if len(laps) and (gap := _flag_gap(laps)):
        notes.append(
            f"Neutralisations unknown: {gap}, so a safety car or another "
            "neutralisation would only show as slow laps."
        )
    return notes


def _flag_gap(laps: Laps) -> str:
    if laps.empty:
        return "there are no laps"
    codes = laps["TrackStatus"].dropna().unique()
    if not len(codes):
        return "the source has no flags"
    if any(status_for_flag(code) in FLAG_STATUS.values() for code in codes):
        return ""
    return f"the flag codes of the source are not known ({', '.join(sorted(codes))})"
