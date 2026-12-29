"""Core data objects: Session, Laps/Lap, SessionResults/CarResult.

Sessions can load local CSVs, cached laps or public manifest files. Where no
official classification is supplied, results are estimated from lap crossings.
"""

from __future__ import annotations

import datetime as dt
import math
import os
import re
import unicodedata
from collections.abc import Iterable
from numbers import Real
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, unquote, urlsplit

import pandas as pd

from endurancepy._clock import warn_if_order_uncertain
from endurancepy.alkamel.clock import SessionClock, approximate_start
from endurancepy.cache import Cache
from endurancepy.exceptions import DataNotLoadedError, SessionNotAvailableError
from endurancepy.logger import LOGGER

if TYPE_CHECKING:
    from endurancepy.alkamel.discovery import ResultFile
    from endurancepy.events import Series

#: A younger session may still be running or be corrected, so its parsed tables
#: are not kept. Covers a 24-hour race, any time zone (the archive gives local
#: times) and the 12 hours during which a downloaded file is reused.
_SETTLED_AFTER = dt.timedelta(days=3)

__all__ = ["CarResult", "Lap", "Laps", "Session", "SessionResults"]


def _to_list(value: Any) -> list[Any]:
    """Wrap a scalar in a list; pass through (non-string) iterables as a list."""
    if isinstance(value, (bytes, bytearray)):
        raise TypeError("Expected text or numbers, got raw bytes")
    if isinstance(value, str) or not isinstance(value, Iterable):
        return [value]
    return list(value)


def _integers(value: Any) -> list[int]:
    numbers = []
    for item in _to_list(value):
        if isinstance(item, bool) or not isinstance(item, (Real, str)):
            raise TypeError(f"Expected a lap or stint number, got {item!r}")
        number = float(item)
        if not number.is_integer():
            raise ValueError(f"Expected a whole lap or stint number, got {item!r}")
        numbers.append(int(number))
    return numbers


def _name_key(name: str) -> str:
    decomposed = unicodedata.normalize("NFD", name.strip().casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _matches(names: pd.Series, values: Any) -> pd.Series:
    # Normalize each distinct label only once, even for a 24-hour race.
    keys = {_name_key(str(v)) for v in _to_list(values)}
    matches = [v for v in names.dropna().unique() if _name_key(str(v)) in keys]
    return names.isin(matches)


def _best_lap_times(laps: pd.DataFrame) -> pd.Series:
    """The lap times that can be a best lap; the others are ``NaT``.

    Officials mark one best lap per car, so a faster unmarked lap was deleted and
    a car without a marked lap has no best lap. ``IsPersonalBest`` is missing when
    the source has no such markers: every lap time then counts.
    """
    times = laps["LapTime"]
    if "IsPersonalBest" not in laps:
        return times
    marked = laps["IsPersonalBest"].astype("boolean").fillna(True).astype(bool)
    return times.where(marked)


class _Metadata:
    """Extend pandas' single-input metadata propagation to concat and merge."""

    _metadata: list[str]

    def __finalize__(self, other: Any, method: str | None = None, **kwargs: Any) -> Any:
        super().__finalize__(other, method=method, **kwargs)  # type: ignore[misc]
        if method in ("concat", "merge"):
            inputs = other.objs if method == "concat" else [other.left, other.right]
            for field in self._metadata:
                if field == "name":  # pandas handles Series names on concat
                    continue
                values = [
                    getattr(obj, field, None)
                    for obj in inputs
                    if field in obj._metadata
                ]
                if values and all(value == values[0] for value in values):
                    setattr(self, field, values[0])
        return self


class Laps(_Metadata, pd.DataFrame):
    """A table of laps (one row per car-lap), as a pandas ``DataFrame`` subclass.

    Adds endurance-aware ``pick_*`` filtering helpers on top of normal DataFrame
    functionality. Slicing a single row yields a :class:`Lap`. Name filters
    match full labels ignoring case, accents and surrounding whitespace.
    Car numbers preserve leading zeros, so 7 and "7" differ from "007".
    """

    _metadata = ["session"]

    #: Threshold used by :meth:`pick_quicklaps` (defaults to the 107% rule).
    QUICKLAP_THRESHOLD: float = 1.07

    def __init__(self, *args: Any, session: Session | None = None, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.session = session

    @property
    def _constructor(self) -> type[Laps]:
        return Laps

    @property
    def _constructor_sliced(self) -> type[Lap]:
        return Lap

    # -- filtering (FastF1 parity) ------------------------------------------
    def pick_drivers(self, identifiers: Any) -> Laps:
        """Return the laps of one or more drivers (by crew slot or full name)."""
        ids = [str(i) for i in _to_list(identifiers)]
        mask = self["DriverNumber"].isin(ids) | _matches(self["Driver"], ids)
        return self[mask]

    def pick_teams(self, names: Any) -> Laps:
        """Return the laps of one or more teams."""
        return self[_matches(self["Team"], names)]

    def pick_laps(self, lap_numbers: Any) -> Laps:
        """Return laps matching one or more lap numbers."""
        nums = _integers(lap_numbers)
        return self[self["LapNumber"].isin(nums)]

    def pick_fastest(self, only_by_time: bool = False) -> Lap | None:
        """Return the fastest official lap, or ``None`` if there is none.

        Officials mark the best lap of each car (``IsPersonalBest``). Only marked
        laps count, so a selection without one, such as a single stint or a
        driver who did not set the car's best lap, gives ``None``. Unmarked laps
        may have been deleted. When the source has no markers at all, or with
        ``only_by_time=True``, the lowest time counts. Ties return the first
        matching row.
        """
        if not isinstance(only_by_time, bool):
            raise TypeError("only_by_time must be a boolean")
        times = self["LapTime"] if only_by_time else _best_lap_times(self)
        if times.isna().all():
            return None
        return self.iloc[int(times.reset_index(drop=True).idxmin())]

    def pick_quicklaps(self, threshold: float | None = None) -> Laps:
        """Return laps at or below ``threshold`` times the best lap time."""
        coefficient = self.QUICKLAP_THRESHOLD if threshold is None else threshold
        if isinstance(coefficient, bool) or not isinstance(coefficient, Real):
            raise TypeError("threshold must be a number")
        if not math.isfinite(coefficient) or coefficient <= 0:
            raise ValueError("threshold must be positive and finite")
        fastest = self["LapTime"].min()
        if pd.isna(fastest):
            return self.iloc[0:0]
        return self[self["LapTime"] <= fastest * coefficient]

    def pick_track_status(self, status: str, how: str = "equals") -> Laps:
        """Filter finish-line flags, e.g. "GF" or "FCY".

        "any" and "none" match whole codes separated by punctuation or
        whitespace, e.g. "FCY,SC". "contains" and "excludes" use substrings.
        """
        if not isinstance(status, str):
            raise TypeError("status must be a string")
        status = status.strip().upper()
        values = self["TrackStatus"].fillna("")
        flags = {v: v.strip().upper() for v in values.unique()}
        if how == "equals":
            matches = [v for v, flag in flags.items() if flag == status]
        elif how in ("contains", "excludes"):
            matches = [v for v, flag in flags.items() if status in flag]
        elif how in ("any", "none"):
            codes = set(re.findall(r"[A-Z0-9]+", status))
            matches = [
                v
                for v, flag in flags.items()
                if codes.intersection(re.findall(r"[A-Z0-9]+", flag))
            ]
        else:
            raise ValueError(f"Invalid value for 'how': {how!r}")
        mask = values.isin(matches)
        return self[~mask if how in ("none", "excludes") else mask]

    def pick_wo_box(self) -> Laps:
        """Return laps that are neither in-laps nor out-laps."""
        return self[self["PitInTime"].isna() & self["PitOutTime"].isna()]

    def pick_box_laps(self, which: str = "both") -> Laps:
        """Return in-laps (``"in"``), out-laps (``"out"``) or both."""
        if which == "in":
            mask = self["PitInTime"].notna()
        elif which == "out":
            mask = self["PitOutTime"].notna()
        elif which == "both":
            mask = self["PitInTime"].notna() | self["PitOutTime"].notna()
        else:
            raise ValueError(f"Invalid value for 'which': {which!r}")
        return self[mask]

    def pick_accurate(self) -> Laps:
        """Return laps that pass the accuracy validation check."""
        return self[self._truthy("IsAccurate")]

    # -- filtering (endurance additions) ------------------------------------
    def pick_cars(self, numbers: Any) -> Laps:
        """Return the laps of one or more cars (by car number)."""
        return self[self["CarNumber"].isin([str(n) for n in _to_list(numbers)])]

    def pick_classes(self, classes: Any) -> Laps:
        """Return the laps of one or more classes (e.g. ``"HYPERCAR"``)."""
        return self[_matches(self["Class"], classes)]

    def pick_manufacturers(self, names: Any) -> Laps:
        """Return the laps of one or more manufacturers."""
        return self[_matches(self["Manufacturer"], names)]

    def pick_stints(self, numbers: Any) -> Laps:
        """Return the laps belonging to one or more stints."""
        return self[self["Stint"].isin(_integers(numbers))]

    def _truthy(self, column: str) -> pd.Series:
        """Boolean mask for a nullable-boolean column (``NA`` treated as False)."""
        return self[column].fillna(False).astype(bool)


class Lap(_Metadata, pd.Series):
    """A single lap, as a pandas ``Series`` subclass."""

    _metadata = ["name", "session"]

    @property
    def _constructor(self) -> type[Lap]:
        return Lap

    @property
    def _constructor_expanddim(self) -> type[Laps]:
        return Laps


class SessionResults(_Metadata, pd.DataFrame):
    """Classification for a session (one row per car/crew), per overall and class."""

    _metadata = ["session", "_categories"]

    def __init__(self, *args: Any, session: Session | None = None, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.session = session
        # Published licences by car and driver, independent of row/crew order.
        source = args[0] if args else kwargs.get("data")
        self._categories: dict[str, dict[str, str]] = (
            source.attrs.get("driver_categories", {})
            if isinstance(source, pd.DataFrame)
            else {}
        )

    @property
    def _constructor(self) -> type[SessionResults]:
        return SessionResults

    @property
    def _constructor_sliced(self) -> type[CarResult]:
        return CarResult

    def pick_classes(self, classes: Any) -> SessionResults:
        """Return the results restricted to one or more classes."""
        return self[_matches(self["Class"], classes)]


class CarResult(_Metadata, pd.Series):
    """The result of a single car/crew, as a pandas ``Series`` subclass."""

    _metadata = ["name", *SessionResults._metadata]

    @property
    def _constructor(self) -> type[CarResult]:
        return CarResult

    @property
    def _constructor_expanddim(self) -> type[SessionResults]:
        return SessionResults


def _is_settled(start: dt.datetime | None) -> bool:
    """Whether a session is old enough for its files to be final."""
    return start is None or dt.datetime.now() - start > _SETTLED_AFTER


#: An address, whatever its scheme: a wrong one is refused without being repeated.
#: A single letter is a Windows drive.
_URL = re.compile(r"\s*[a-z][a-z0-9+.-]+://", re.I)

#: What a mistyped address still holds: the sign before or after its private part, or
#: its scheme.
_LIKE_URL = re.compile(r"[?#@]|https?\W*:|[a-z][a-z0-9+.-]+:[/\\]", re.I)


def _read_file(source: str | os.PathLike[str]) -> bytes:
    """Read a local file; an error does not repeat what can be an address.

    A text that starts with an existing folder is a path, and is named as usual.
    """
    try:
        return Path(source).read_bytes()
    except OSError as exc:
        text = re.sub(r"[\t\r\n]", "", str(source))
        if not _LIKE_URL.search(text) or os.path.isdir(os.path.dirname(text)):
            raise
        hidden = OSError(exc.errno, exc.strerror, "(hidden: it can be an address)")
    raise hidden


def _file_name(source: bytes | str | os.PathLike[str]) -> str | None:
    """Name of a given file, or of the path of a URL; raw bytes have none.

    The rest of a URL can hold a password or a token.
    """
    if isinstance(source, (bytes, bytearray)):
        return None
    if _URL.match(text := str(source)):
        return unquote(urlsplit(text).path.rstrip("/").rsplit("/", 1)[-1])
    return Path(source).name


class Session:
    """Entry point for accessing the data of a single endurance session.

    A ``Session`` is normally created via :func:`endurancepy.get_session`. Most
    data is only available after calling :meth:`load`. Data properties expose
    the stored tables. Use ``.copy()`` before editing to avoid altering the session.
    Edits do not invalidate previously derived results or track status.
    """

    #: Whether ``_results`` is the classification of the source, not an estimate.
    #: Set here so that a session pickled by an older version has it too.
    _results_published: bool = False
    #: Whether the order at the line is reliable for the loaded laps.
    _order_certain: bool = True
    #: The real order of the laps: ``_clock`` keeps it while they do not change.
    _order: tuple[bytes, pd.Series, bool] | None = None
    #: Whether a doubt about that order was logged after the load.
    _order_warned: bool = False
    #: The session with all the laps, for a view that only has some of them.
    _order_from: Session | None = None
    #: The start, to within 12 hours, when the laps have no time of day.
    _start_hint: pd.Timestamp | None = None
    #: Whether ``_weather_data`` comes from a given file, which is never cached.
    _weather_given: bool = False
    # Keep what discovery found separate from the caller's year and cache key.
    _loaded_season: str | None = None
    _event_folder: str | None = None
    _session_folder: str | None = None
    #: File name of the published classification: it can say that it is provisional.
    _classification_file: str | None = None

    def __init__(
        self,
        year: int,
        series: Series,
        event: str | int,
        name: str,
        default_season: str | None = None,
    ):
        self.year = year
        self.series = series
        self.event = event
        self.name = name
        self.default_season = default_season
        self._laps: Laps | None = None
        #: Columns that the lap file does not give, completed from the results.
        self._lacking: list[str] = []
        self._results: SessionResults | None = None
        self._weather_data: pd.DataFrame | None = None
        self._track_status: pd.DataFrame | None = None
        self._clock = SessionClock()
        # Whether weather was looked for, as opposed to left out by weather=False.
        self._weather_checked = False

    def __repr__(self) -> str:
        return f"<Session {self.year} {self.series} {self.event!r} - {self.name}>"

    def load(
        self,
        *,
        laps: bool = True,
        weather: bool = True,
        messages: bool = True,
        source: bytes | str | os.PathLike[str] | None = None,
        weather_source: bytes | str | os.PathLike[str] | None = None,
        results_source: bytes | str | os.PathLike[str] | None = None,
        season: str | None = None,
        date: str | dt.date | None = None,
    ) -> None:
        """Load the session's data.

        Explicit files take precedence over a default event season. An
        explicit season selects discovery and overrides file sources. Loading
        new laps replaces derived data and, if requested, weather. A failed
        parse leaves the previous session intact.

        With no arguments a loaded session reuses its in-memory data, and a new
        one reuses the laps, classification and weather parsed earlier. Only a
        session that started more than 3 days ago is kept that way: a race in
        progress is read again from the archive, through downloads that are
        reused for 12 hours. To get the very latest files, load inside
        ``with endurancepy.Cache.disabled():``.

        Given files only serve this session. They are never kept for the next one,
        which finds the real session in the archive again.

        Parameters
        ----------
        laps:
            Load lap data. ``results`` and ``track_status`` are derived from it
            on access unless an explicit ``results_source`` is given.
        weather:
            Load weather data (from ``weather_source`` or via ``season``).
        messages:
            Accepted for FastF1 API compatibility; not loaded yet.
        source:
            Analysis CSV to read laps from: raw ``bytes``, a filesystem path, or
            an ``http(s)`` URL. When omitted, the parsed tables are loaded from
            the cache if present, otherwise the season is resolved from ``year``
            and the public manifests are used.
        weather_source:
            Optional Weather CSV (``bytes`` / path / URL) for ``weather_data``.
        results_source:
            Optional Classification CSV (``bytes`` / path / URL) for ``results``.
            When omitted, results are derived from the laps.
        season:
            Al Kamel season id (e.g. ``"08_2018-2019"``). When given, the event's
            files are discovered from the portal and downloaded automatically
            (the event/session are matched against this session's names).
        date:
            Only for the laps of ``source``: the day the session started
            (``"2024-06-15"``), or its local start time to within 12 hours. A
            ``datetime`` at 00:00 is refused: pass its ``.date()`` for the day, or
            ``"2024-06-15 00:00"`` for midnight. A file does not contain its date,
            and ``LapStartDate`` and ``start`` are ``NaT`` without it. Sessions
            found in the archive are dated automatically.

        Raises
        ------
        ValueError
            If ``date`` is invalid or ambiguous, has a time zone, or comes without
            the laps of a ``source``.
        SessionNotAvailableError
            If no public archive is available, access is restricted, or the
            upstream request/manifest is invalid.
        """
        if date is not None and (source is None or season is not None or not laps):
            raise ValueError("date only applies to the laps of a given source.")
        explicit = any(x is not None for x in (source, weather_source, results_source))
        if season is not None:
            self._load_via_discovery(season, laps=laps, weather=weather)
            return

        if not explicit:
            self._load_default(laps=laps, weather=weather)
            return

        if laps and source is None and self._laps is None and not self._restore():
            raise SessionNotAvailableError(
                "No laps in cache. Pass source or set laps=False to "
                "load only weather or classification."
            )
        self._load_sources(
            source=source if laps else None,
            results_source=results_source,
            weather_source=weather_source if weather else None,
            loaded=self._laps,
            replace_laps=laps and source is not None,
            replace_weather=weather and laps and source is not None,
            # Given files stand for the whole session: there is nothing to search.
            weather_checked=self._weather_checked or source is not None,
            date=date,
        )
        if laps:
            warn_if_order_uncertain(self._order_certain)

    def _load_default(self, *, laps: bool, weather: bool) -> None:
        """Load from memory, else the parsed cache, else the public archive."""
        if laps and self._laps is None:
            self._restore()
        loaded = self._laps is not None or (not laps and self._results is not None)
        if not loaded or (weather and not self._weather_checked):
            from endurancepy.events import _resolve_season

            try:
                season = self.default_season or _resolve_season(self.series, self.year)
                self._load_via_discovery(season, laps=laps, weather=weather)
                return
            except SessionNotAvailableError as exc:
                if not loaded:
                    raise
                LOGGER.warning("Using the loaded session without weather: %s", exc)
        # A weather refresh can replace the cached laps. Only warn if we kept them.
        if laps:
            warn_if_order_uncertain(self._order_certain)

    def _load_via_discovery(self, season: str, *, laps: bool, weather: bool) -> None:
        from endurancepy.alkamel import discovery

        if not str(self.event).strip() or not self.name.strip():
            raise SessionNotAvailableError("Event and session names must not be blank.")
        host = self.series.host
        LOGGER.info(
            "Loading %s %s '%s' %s (season %s)",
            self.series.name,
            self.year,
            self.event,
            self.name,
            season,
        )
        events = discovery.fetch_events(host, season)
        if isinstance(self.event, int):
            match = next((e for e in events if e.round == self.event), None)
            if match is None:
                raise SessionNotAvailableError(f"No event with round {self.event}.")
            event = match
        else:
            event = discovery.find_event(events, self.event, year=self.year)
        LOGGER.info("Matched event '%s' -> %s", self.event, event.event_folder)
        records = discovery.fetch_index(host, season, event=event.event_folder)
        if self.name.strip().casefold() == "race":
            # A weekend may have practice data but no race yet.
            records = [
                r
                for r in records
                if re.search(r"\brace\b", discovery._session_label(r.session), re.I)
            ]
        files = discovery.resolve_session_files(
            records,
            event=event.name,
            session=self.name,
            series_keyword=self.series.keyword,
        )
        self._load_files(files, laps=laps, weather=weather)

    def _load_files(
        self, files: dict[str, ResultFile], *, laps: bool, weather: bool
    ) -> None:
        """Load resolved files, shared by single-session and season discovery."""
        from endurancepy.alkamel.discovery import session_datetime

        LOGGER.info(
            "Resolved files: %s",
            ", ".join(f"{kind}={rf.filename}" for kind, rf in files.items()) or "none",
        )

        # The files of a session share its folder, hence its date.
        archive = next(iter(files.values()), None)
        start = session_datetime(archive.session) if archive else None

        def url(kind: str) -> str | None:
            return files[kind].url(self.series.host) if kind in files else None

        self._load_sources(
            source=url("analysis") if laps else None,
            weather_source=url("weather") if weather else None,
            results_source=url("classification"),
            loaded=None if laps else self._laps,
            replace_laps=laps,
            replace_weather=weather,
            weather_checked=weather,
            archive=archive,
            classification=files.get("classification"),
            # As text, because a folder at 00:00 does mean midnight.
            date=start.isoformat() if start else None,
        )
        if laps:
            warn_if_order_uncertain(self._order_certain)

    def _load_sources(
        self,
        *,
        source: bytes | str | os.PathLike[str] | None,
        weather_source: bytes | str | os.PathLike[str] | None,
        results_source: bytes | str | os.PathLike[str] | None,
        loaded: Laps | None,
        replace_laps: bool,
        replace_weather: bool,
        weather_checked: bool,
        archive: ResultFile | None = None,
        classification: ResultFile | None = None,
        date: str | dt.date | None = None,
    ) -> None:
        """Parse all requested files before publishing or caching a new snapshot."""
        from endurancepy.alkamel.analysis import complete_laps, parse_laps
        from endurancepy.alkamel.classification import read_classification
        from endurancepy.alkamel.headers import read_alkamel_csv
        from endurancepy.alkamel.weather import read_weather

        results = None if replace_laps else self._results
        weather = None if replace_weather else self._weather_data
        clock = SessionClock() if loaded is None else self._clock
        certain = True if loaded is None else self._order_certain
        lacking = self._lacking
        if source is not None:
            raw = read_alkamel_csv(self._read_source(source))
            loaded, clock, certain = parse_laps(raw, session=self, date=date)
            LOGGER.info("Parsed %d laps", len(loaded))
            lacking = [name for name in ("Class", "Team") if loaded[name].isna().all()]
        if results_source is not None:
            results = read_classification(
                self._read_source(results_source), session=self
            )
            if loaded is not None and lacking:
                loaded = complete_laps(loaded, results, lacking)
        if weather_source is not None:
            weather = read_weather(self._read_source(weather_source))

        if source is not None or loaded is None:
            self._track_status = None
            self._order_warned = False
        # Tables that stay keep the name and the date of the session they come from.
        if archive or replace_laps or (loaded is None and results_source is not None):
            self._loaded_season = archive.season if archive else None
            self._event_folder = archive.event if archive else None
            self._session_folder = archive.session if archive else None
        self._laps = loaded
        self._lacking = lacking
        self._clock = clock
        self._order_certain = certain
        self._results = results
        if results_source is not None:
            self._results_published = True
            self._classification_file = (
                classification.filename
                if classification
                else _file_name(results_source)
            )
        elif results is None:
            self._results_published = False
            self._classification_file = None
        if weather_source is not None:
            self._weather_given = archive is None
        elif weather is None:
            self._weather_given = False
        self._weather_data = weather
        self._weather_checked = weather is not None or weather_checked
        if replace_laps or date is not None:
            self._start_hint = approximate_start(date)
        # A given file must not take the place of the real session next time.
        if source is not None and archive is not None:
            start = clock.start if pd.notna(clock.start) else self._start_hint
            if _is_settled(start):
                self._store()

    def _store(self) -> None:
        """Cache the parsed tables as one snapshot.

        The description is emptied first and written last, so tables of two
        different loads, or of an interrupted one, are never combined.
        """
        info = self._cache_key("session")
        Cache.save_metadata(info, {})
        tables = {
            "laps": self._laps,
            "results": self._results,
            "weather": None if self._weather_given else self._weather_data,
        }
        present = [name for name, table in tables.items() if table is not None]
        for name in present:
            frame = pd.DataFrame(tables[name]).copy()
            if Cache.save_dataframe(self._cache_key(name), frame) is None:
                return
        Cache.save_metadata(
            info,
            {
                "tables": present,
                "categories": self._results._categories
                if self._results is not None
                else {},
                "weather_checked": self._weather_checked and not self._weather_given,
                "order_certain": self._order_certain,
                "lacking": self._lacking,
                "season": self._loaded_season,
                "event_folder": self._event_folder,
                "session_folder": self._session_folder,
                "classification_file": self._classification_file,
                "clock": [value.value for value in self._clock],  # nanoseconds
                "start_hint": self._start_hint and self._start_hint.isoformat(),
            },
        )

    def _restore(self) -> bool:
        """Read the snapshot written by :meth:`_store`, if it is complete.

        It must come from the season of the archive that ``load()`` would choose:
        2019 belongs to two WEC seasons. Older versions also stored given files.
        """
        from endurancepy.events import _season_year

        info = Cache.load_metadata(self._cache_key("session")) or {}
        season = info.get("season")
        if season is None:
            return False
        if season != self.default_season:
            if self.default_season or _season_year(season) != self.year:
                return False
        if "classification_file" not in info:
            return False  # written before the names of the archive were kept
        tables: dict[str, pd.DataFrame] = {}
        for name in info.get("tables", ()):
            table = Cache.load_dataframe(self._cache_key(name))
            if table is None:
                return False
            tables[name] = table.copy()
        if "laps" not in tables or "clock" not in info or "order_certain" not in info:
            return False
        self._laps = Laps(tables["laps"], session=self)
        self._order_certain = info["order_certain"]
        self._lacking = info.get("lacking", [])
        self._order_warned = False
        self._loaded_season = season
        self._event_folder = info.get("event_folder")
        self._session_folder = info.get("session_folder")
        self._classification_file = info.get("classification_file")
        start, duration = info["clock"]
        self._clock = SessionClock(pd.Timestamp(start), pd.Timedelta(duration))
        hint = info.get("start_hint")
        self._start_hint = pd.Timestamp(hint) if hint else None
        if "results" in tables:
            self._results = SessionResults(tables["results"], session=self)
            self._results._categories = info.get("categories", {})
            # Only _load_sources stores a snapshot, before any estimate is made.
            self._results_published = True
        if "weather" in tables:
            self._weather_data = tables["weather"]
            self._weather_given = False
        self._weather_checked = bool(info.get("weather_checked"))
        self._track_status = None
        return True

    def _cache_key(self, table: str = "laps") -> str:
        def safe(value: object) -> str:
            return quote(str(value).strip(), safe="").replace(".", "%2E")

        names = f"{safe(self.event)}/{safe(self.name)}/{table}"
        return f"{self.series.name}/{self.year}/{names}"

    @staticmethod
    def _read_source(source: bytes | str | os.PathLike[str]) -> bytes:
        if isinstance(source, (bytes, bytearray)):
            return bytes(source)
        text = str(source)
        if _URL.match(text):
            from endurancepy.alkamel.client import download

            return download(text)
        return _read_file(source)

    @property
    def laps(self) -> Laps:
        """All laps of the session. Available after :meth:`load`."""
        if self._laps is None:
            raise DataNotLoadedError("Laps are not loaded; call Session.load() first.")
        return self._laps

    @property
    def start(self) -> pd.Timestamp:
        """Local date and time at which the session clock started, from the laps.

        It has no time zone. A race can start some seconds or minutes away from
        the scheduled ``StartTime`` of :meth:`Event.get_sessions`. ``NaT`` for a
        local file loaded without a ``date``, or without the time of day.
        """
        _ = self.laps  # must be loaded
        return self._clock.start

    @property
    def observed_duration(self) -> pd.Timedelta:
        """Real time from the start to the last crossing of the line, by any car.

        It is measured by the clock on the wall, not by the session clock
        (``laps["Time"]``), which can stop during a red flag. Nor is it the
        scheduled ``Duration`` of :meth:`Event.get_sessions`. ``NaT`` without laps.
        """
        _ = self.laps  # must be loaded
        return self._clock.observed_duration

    @property
    def results(self) -> SessionResults:
        """Session classification (per car & per class).

        Without a supplied classification, rank by best lap for practice,
        qualifying and hyperpole, or by distance then elapsed time for races.
        """
        if self._results is None:
            if self._laps is None:
                raise DataNotLoadedError(
                    "Results are not loaded; call Session.load() first."
                )
            from endurancepy.results import from_laps

            self._results = from_laps(self._laps, session=self)
        return self._results

    @property
    def weather_data(self) -> pd.DataFrame:
        """Weather data. Available after ``load(weather=True)``.

        ``Rainfall`` is missing when the source does not measure rain, and when its
        gauge never shows any: that does not prove a dry session.
        """
        if self._weather_data is None:
            raise DataNotLoadedError(
                "Weather data is not loaded; call Session.load() first."
            )
        return self._weather_data

    @property
    def track_status(self) -> pd.DataFrame:
        """Track/flag status timeline (green / FCY / SC / code 60 / red).

        Each row marks the first observed crossing under a new status.
        Both ``SF`` and ``SC`` give ``SafetyCar`` in ``Status``. ``Message`` keeps
        the finish-line flag from that crossing. Rows are in real order, as far as
        the laps tell it. ``Time`` is the session time, which can decrease after a
        red flag that stopped the session clock. Available once laps are loaded.
        """
        if self._track_status is None:
            if self._laps is None:
                raise DataNotLoadedError(
                    "Track status is not loaded; call Session.load() first."
                )
            from endurancepy.track_status import from_laps

            self._track_status = from_laps(self._laps)
        return self._track_status

    @property
    def cars(self) -> list[str]:
        """Car numbers that took part, in finishing order (endurance equivalent
        of FastF1's ``Session.drivers``). Available once lap data is loaded."""
        return [str(number) for number in self.results["CarNumber"].tolist()]

    def get_car(self, number: str | int) -> CarResult:
        """Return the :class:`CarResult` for a given car number."""
        results = self.results
        match = results[results["CarNumber"] == str(number)]
        if len(match) == 0:
            raise ValueError(f"No car {number!r} in this session")
        return match.iloc[0]
