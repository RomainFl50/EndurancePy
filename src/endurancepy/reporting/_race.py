"""What a report can say of a race, and how sure it is."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

import pandas as pd

from endurancepy._clock import CLOCK_TOLERANCE
from endurancepy._types import is_unclassified
from endurancepy.alkamel.discovery import _session_label, session_datetime
from endurancepy.alkamel.matching import _normalize_session
from endurancepy.core import CarResult, Laps, Session, SessionResults, _is_settled
from endurancepy.exceptions import DataNotLoadedError
from endurancepy.reporting._classes import (
    LAPS_APART,
    STILL_RACING,
    Comparison,
    RaceClass,
    compare,
    most,
    reconcile,
    split,
)
from endurancepy.reporting._crossings import (
    end_is_timed,
    last_laps,
    retired,
    under,
    until_the_flag,
)
from endurancepy.reporting._real_time import crossing_order, in_real_time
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
#: The same in the name of a file, where "Hour 6" can be the end of the race.
_DRAFT_FILE_RE = re.compile("provisional|unofficial|interim|intermediate|partial", re.I)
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
    #: The laps up to the chequered flag.
    laps: Laps
    results: SessionResults
    #: Whether ``results`` is the published classification, not an estimate.
    published: bool
    #: Whether some cars may still be racing.
    running: bool
    #: Whether the session or the file is named as a result that is not the last one.
    early: bool
    #: ``laps`` with their real times since the start, if the clocks prove them.
    timed: Laps | None
    #: Whether the last crossing of ``laps`` is proven to have a time in ``timed``.
    end_timed: bool
    #: Whether the laps are proven to go on until the end of the race.
    complete: bool
    #: The cars that have laps and are not in the classification.
    omitted: list[str]
    classes: list[RaceClass]
    #: What the reader must know before reading the figures.
    notes: list[str]

    def winner(self, klass: RaceClass) -> CarResult | None:
        """The winner of a class, if the data leaves no doubt."""
        return klass.first if self.final else None

    @property
    def final(self) -> bool:
        """Whether the order can be the final one."""
        return self.published and not self.early

    @property
    def duration(self) -> pd.Timedelta:
        """Real time from the start to the last crossing, if it is known.

        Without laps, the results tell.
        """
        if self.laps.empty:
            times = self.results.loc[~is_unclassified(self.results["Status"]), "Time"]
            return self.results["Time"].max() if times.notna().all() else pd.NaT
        if self.timed is None or not self.end_timed:
            return pd.NaT
        return self.timed["Time"].max()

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
    """Whether the session is a single race, provisional or not.

    Its name says so, and the one that the archive gave once it is loaded: ``Race``
    can find ``Pre-Race`` alone.
    """
    return all(_names_a_race(name) for name in (session.name, archive_name(session)))


def _names_a_race(name: str | None) -> bool:
    if name is None:
        return True
    found = _RACE_RE.fullmatch(_normalize_session(name))
    return found is not None and not set(found["before"].split()) & _NOT_A_RACE


def archive_name(session: Session) -> str | None:
    """The name of the session in the archive, if it was loaded from there."""
    folder = session._session_folder
    return None if folder is None else _session_label(folder)


def start_of(session: Session) -> dt.datetime | None:
    """The measured start, else the date given by the caller or by the archive."""
    if pd.notna(session._clock.start):
        return session._clock.start
    return session._start_hint or session_datetime(session._session_folder or "")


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
    usable = _usable_laps(session)
    finished = until_the_flag(usable)
    laps, published, split_cars = reconcile(finished, _published(session), usable)
    if laps.empty and published is None:
        raise _NoReportData(
            f"{session!r} has no usable laps or classification to report."
        )

    notes = []
    compared = None
    if published is not None:
        compared = compare(laps, published)
        if most(compared.earlier):
            published = compared = None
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
    flagged = _flagged(session, laps)
    classes = split(laps, results, compared, flagged)
    running, doubts = _doubts(session, classes, flagged, published is not None)
    omitted = [] if compared is None else sorted(set(compared.omitted["CarNumber"]))
    timed = in_real_time(laps)
    before = _over_before(laps, timed, published)
    return Race(
        session=session,
        laps=laps,
        results=results,
        published=published is not None,
        running=running,
        early=bool(_early(session)),
        timed=timed,
        end_timed=timed is not None and end_is_timed(timed, before),
        complete=_is_complete(
            laps, timed, published, compared, before, early=bool(_early(session))
        ),
        omitted=omitted,
        classes=classes,
        notes=[*notes, *doubts, *_gaps(laps, classes, split_cars, omitted)],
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


def _over_before(
    laps: Laps, timed: Laps | None, published: SessionResults | None
) -> set[str]:
    """The cars whose published time proves that they stopped before the last crossing.

    That time can be the one of the session clock: it proves nothing unless that
    clock was right at the last crossing, nor if the car has more laps than published.
    """
    if published is None or timed is None or laps.empty:
        return set()
    real = timed["Time"].sort_values()  # the missing ones are last
    end = real[real.notna()].index[-1:]
    if not (real - laps["Time"])[end].abs().le(CLOCK_TOLERANCE).all():
        return set()
    last = last_laps(laps).set_index("CarNumber")["LapNumber"].astype("float64")
    seen = published["CarNumber"].map(last).astype("float64")
    before = published["Time"].le(timed["Time"].max() + CLOCK_TOLERANCE)
    before &= ~seen.gt(published["Laps"].astype("float64"))
    return set(published.loc[before, "CarNumber"].dropna())


def _is_complete(
    laps: Laps,
    timed: Laps | None,
    published: SessionResults | None,
    compared: Comparison | None,
    before: set[str],
    *,
    early: bool,
) -> bool:
    """Whether no car can have crossed the line after the last known lap.

    Each car has its published laps, has taken the flag, or stopped ``before`` that
    lap. A flag must be known without a classification, or with an ``early`` one,
    which can stop with the laps.
    """
    flagged = laps.loc[under(laps, "Chequered"), "CarNumber"]
    if laps.empty:
        return not early
    if flagged.empty and (published is None or early):
        return False
    if published is None or compared is None:
        return True
    done = compared.finish.ge(compared.count)
    done |= published["CarNumber"].isin({*flagged, *before})
    absent = compared.count.fillna(0).eq(0) & is_unclassified(published["Status"])
    out = published["CarNumber"].isin(retired(published))
    # The time of a classified car can include a penalty.
    end = (laps if timed is None else timed)["Time"].max() + CLOCK_TOLERANCE
    later = published["Time"].gt(end) & (out | absent)
    return bool(((done | absent) & ~later).all())


def _early(session: Session) -> str:
    """What says that the result is not the last one, or nothing."""

    def early(name: str | None) -> bool:
        return bool(re.search(rf"\b{_EARLY}\b", _normalize_session(name or "")))

    if early(session.name):
        return "The name of the session says that it is not the final result"
    if early(name := archive_name(session)):
        return f"The archive names this session {name!r}, which is not the final result"
    file = session._classification_file
    if file and _DRAFT_FILE_RE.search(file):
        return f"The classification file, {file!r}, is not the final one"
    return ""


def _flagged(session: Session, laps: Laps) -> set[str] | None:
    """The cars that have taken the chequered flag, if the race is a recent one."""
    if _is_settled(start_of(session)):
        return None
    return set(laps.loc[under(laps, "Chequered"), "CarNumber"])


def _doubts(
    session: Session,
    classes: list[RaceClass],
    flagged: set[str] | None,
    published: bool,
) -> tuple[bool, list[str]]:
    """Whether the race may still be running, and what to say of its order."""
    notes = []
    if reason := _early(session):
        notes.append(f"{reason}, so no winner is announced.")
    if flagged is None:
        return False, notes
    racing = [klass.name for klass in classes if klass.doubt == STILL_RACING]
    if not flagged:
        notes.append(
            "The race may not be over: it started less than 3 days ago and no car "
            "has taken the chequered flag in this data. The order can change, so no "
            "winner is announced."
        )
    elif racing:
        notes.append(
            "The race may not be over: it started less than 3 days ago and the first "
            f"car of {', '.join(racing)} has not taken the chequered flag in this data."
        )
    if flagged and published:
        notes.append(
            "The race started less than 3 days ago: the published classification can "
            "still be corrected."
        )
    return bool(racing or not flagged), notes


def _gaps(
    laps: Laps, classes: list[RaceClass], split_cars: list[str], omitted: list[str]
) -> list[str]:
    """What is missing or contradictory in the data."""
    notes = []
    if omitted:
        cars = f"car{'s' * (len(omitted) > 1)} {', '.join(omitted)}"
        notes.append(
            f"The classification does not list {cars}, although the data has laps for "
            f"{'them' if len(omitted) > 1 else 'it'}. The reason is unknown."
        )
    if not any(c.known for c in classes):
        notes.append("Classes unknown: the cars are compared as one field.")
    if split_cars:
        cars = f"car{'s' * (len(split_cars) > 1)} {', '.join(sorted(split_cars))}"
        notes.append(
            f"The data gives several classes for {cars}: the results follow the "
            "classification, and the rest follows the laps."
        )
    if not crossing_order(laps)[1]:
        notes.append(
            "The session clock may have stopped, and the laps do not prove the order "
            "of all the crossings: positions and gaps may be wrong around the "
            "stoppage, and the laps led are unknown."
        )
    if untimed := int(laps["Time"].isna().sum()):
        notes.append(
            f"{untimed} lap{' has' if untimed == 1 else 's have'} no elapsed time: the "
            "gaps, the charts and the estimated places only know the others."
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
