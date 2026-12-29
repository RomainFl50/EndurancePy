"""Season/event/session resolution from public Al Kamel JSON manifests.

Pure legacy HTML helpers remain available for existing callers and fixtures;
network discovery uses :mod:`endurancepy.alkamel.manifests` exclusively.
"""

from __future__ import annotations

import datetime as dt
import html as html_lib
import math
import re
import warnings
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import quote, unquote

from endurancepy.alkamel.matching import match_event, match_session
from endurancepy.exceptions import SessionNotAvailableError
from endurancepy.logger import LOGGER

_RESULTS_RE = re.compile(r"Results/[^\"'<>]+?\.CSV", re.IGNORECASE)
# "Hour 3", or "3 Hours" and "3H" at ELMS 2012 and 2013. A longer name, such as
# "6 Hours Endurance Test", gives the length of the session and not an hour of it.
_HOUR_RE = re.compile(
    r"Hour\s*(?P<after>\d+)|(?:^|_)(?P<before>\d+)\s*H(?:ours?)?(?=\.|$)",
    re.IGNORECASE,
)
_SESSION_PREFIX_RE = re.compile(r"^\d+_(.*)$")
_SESSION_TS_RE = re.compile(r"^(\d{12})_")
_EVENT_PREFIX_RE = re.compile(r"^(\d+)_(.*)$")
# The legacy season page lists its events in ``<select name="evvent">``. It is the
# only source that shows mixed-case names (IMSA: ``Value="00_Daytona ..."``).
_EVENT_SELECT_RE = re.compile(
    r"<select[^>]+name=[\"']?evvent\b[^>]*>(.*?)</select>", re.IGNORECASE | re.DOTALL
)
_OPTION_VALUE_RE = re.compile(r"<option[^>]+value=([\"'])(.+?)\1", re.IGNORECASE)
# Fallback without that menu: event folders are ``NN_NAME`` with an ALL-CAPS
# circuit name (e.g. ``07_LE MANS``). The upper-case-only character class excludes
# file/report prefixes (CamelCase, e.g. ``23_Analysis``) and the negative
# look-behind excludes 3-digit series folders (e.g. ``267_FIA WEC``); the
# look-ahead anchors the end to a tag/quote/slash boundary.
_EVENT_NAME_RE = re.compile(r"(?<!\d)(\d{2}_[A-Z0-9][A-Z0-9 .&'/\-]{2,50})(?=[\"'<>/])")
_FILE_NUMBER_RE = re.compile(r"^(\d+)_")
_PLAIN_FILE_RE = re.compile(
    r"^\d+_(?:analysis|time cards|classification|weather|meteo)_",
    re.IGNORECASE,
)
_FINAL_FILE_RE = re.compile(r"_(?:final|official)(?=[_.])", re.IGNORECASE)
_DRAFT_FILE_RE = re.compile(r"_(?:provisional|unofficial)(?=[_.])", re.IGNORECASE)

#: Names some events use for the championship's own folder, tried in order when
#: the usual keyword is absent from the event (Le Mans 2016, Road to Le Mans, ...).
_SERIES_FALLBACKS: dict[str, tuple[str, ...]] = {
    "WEC": ("24 Heures du Mans", "Test Day"),
    "European Le Mans": ("ELMS",),
    "Le Mans Cup": ("Road to Le Mans", "MLMC"),
}


def _kind(filename: str) -> str:
    lower = filename.lower()
    if "flagsanalysis" in lower:
        return "other"  # flags and race-control messages, no laps
    # "Time Cards" at IMSA, "Analsysis" at Le Mans from 2011 to 2015.
    if any(name in lower for name in ("analysis", "analsysis", "time cards")):
        return "analysis"
    if "classification" in lower:
        return "classification"
    if "weather" in lower or "meteo" in lower:
        return "weather"
    return "other"


@dataclass(frozen=True)
class ResultFile:
    """A single downloadable result file discovered on the portal."""

    season: str
    event: str
    series: str
    session: str
    hour: int | None
    filename: str
    kind: str
    path: str
    download_url: str | None = None

    def url(self, host: str) -> str:
        """Use the manifest URL, or build a legacy URL for older records."""
        if self.download_url is not None:
            return self.download_url
        encoded = "/".join(quote(part, safe="") for part in self.path.split("/"))
        return f"https://{host}/{encoded}"


def parse_results_paths(html: str) -> list[str]:
    """Return the unique ``Results/...CSV`` paths found in a portal page."""
    return list(dict.fromkeys(_RESULTS_RE.findall(html)))


def _parse_path(path: str, *, download_url: str | None = None) -> ResultFile | None:
    # Portal hrefs are percent-encoded; decode so components are human-readable
    # (and so url() re-encodes exactly once).
    path = unquote(path)
    parts = path.split("/")
    # Locate the timestamped session, not a fixed depth: modern URLs add a
    # client prefix and races add NN_Hour N between the session and the CSV.
    position = next(
        (i for i, part in enumerate(parts) if _SESSION_TS_RE.match(part)), -1
    )
    if position < 3 or position >= len(parts) - 1:
        return None
    season, event, series = parts[position - 3 : position]
    session = parts[position]
    rest = parts[position + 1 :]
    filename = rest[-1]
    hour: int | None = None
    for segment in rest[:-1]:
        if match := _HOUR_RE.search(segment):
            hour = int(match["after"] or match["before"])
    if hour is None and (match := _HOUR_RE.search(filename)):
        # A final file can sit next to the hourly folders (Sebring 2022).
        hour = int(match["after"] or match["before"])
    return ResultFile(
        season=season,
        event=event,
        series=series,
        session=session,
        hour=hour,
        filename=filename,
        kind=_kind(filename),
        path=path,
        download_url=download_url,
    )


def index_page(html: str) -> list[ResultFile]:
    """Parse a portal page into a list of :class:`ResultFile` records."""
    records = [_parse_path(p) for p in parse_results_paths(html)]
    return [r for r in records if r is not None]


def find_files(
    records: list[ResultFile],
    *,
    kind: str | None = None,
    event: str | None = None,
    session: str | None = None,
    hour: int | None = None,
) -> list[ResultFile]:
    """Filter discovered records by kind / event / session substrings and hour."""

    def matches(record: ResultFile) -> bool:
        if kind is not None and record.kind != kind:
            return False
        if event is not None and event.lower() not in record.event.lower():
            return False
        if session is not None and session.lower() not in record.session.lower():
            return False
        if hour is not None and record.hour != hour:
            return False
        return True

    return [record for record in records if matches(record)]


def _session_label(session_folder: str) -> str:
    """Strip the timestamp prefix from a session folder (``201905041330_Race``)."""
    match = _SESSION_PREFIX_RE.match(session_folder)
    return match.group(1) if match else session_folder


def _series_records(
    records: list[ResultFile], series_keyword: str | None
) -> list[ResultFile]:
    """Records of one championship, without each event's support series."""
    if series_keyword is None:
        return records
    names = (series_keyword, *_SERIES_FALLBACKS.get(series_keyword, ()))

    def rank(record: ResultFile) -> int:
        folder = record.series.lower()
        return next((i for i, n in enumerate(names) if n.lower() in folder), len(names))

    best: dict[str, int] = {}
    for record in records:
        best[record.event] = min(rank(record), best.get(record.event, len(names)))
    return [r for r in records if rank(r) == best[r.event] < len(names)]


def _listing(values: Iterable[str]) -> str:
    return ", ".join(repr(v) for v in values) or "none"


def _find_session(query: str, folders: list[str]) -> str:
    """Return the only session folder that ``query`` designates, or raise."""
    wanted = query.strip().lower()
    for folder in folders:
        if folder.strip().lower() == wanted:
            return folder
    names = [_session_label(folder) for folder in folders]
    # Two sessions can share a name (the days of a test); then only the
    # timestamped folder tells them apart.
    choices = [
        name if names.count(name) == 1 else folder
        for name, folder in zip(names, folders, strict=True)
    ]
    hits = match_session(query, names)
    if len(hits) == 1:
        return folders[hits[0]]
    if hits and len({names[i] for i in hits}) == 1:
        # Two races in one meeting (ELMS Portimão 2023), or the days of a test.
        dated = []
        for folder in (folders[i] for i in hits):
            start = session_datetime(folder)
            dated.append(
                f"{folder!r} ({start:%Y-%m-%d %H:%M})" if start else repr(folder)
            )
        raise SessionNotAvailableError(
            f"Session {query!r} is ambiguous: {len(hits)} sessions have this name. "
            f"Give the full name of one of them, with its date: {', '.join(dated)}."
        )
    if hits:
        raise SessionNotAvailableError(
            f"Session {query!r} is ambiguous. "
            f"Choose one of: {_listing(choices[i] for i in hits)}."
        )
    raise SessionNotAvailableError(
        f"No session matches {query!r}. Available sessions: {_listing(choices)}."
    )


def _hour(record: ResultFile) -> float:
    """Hour of the race that a file stops at; infinity for a complete file."""
    return math.inf if record.hour is None else record.hour


def _file_preference(record: ResultFile) -> tuple[float, bool, int, int]:
    """Sort key: latest hour, plain report, final version, lowest number.

    A file without an hour covers the whole race (``03_Race`` at ELMS 2013).
    The portal can publish variants next to the plain report, such as
    ``04_Classification2ndFL`` (second fastest laps).
    """
    status = bool(_FINAL_FILE_RE.search(record.filename)) - bool(
        _DRAFT_FILE_RE.search(record.filename)
    )
    number = _FILE_NUMBER_RE.match(record.filename)
    return (
        _hour(record),
        bool(_PLAIN_FILE_RE.match(record.filename)),
        status,
        -int(number.group(1)) if number else 0,
    )


def resolve_session_files(
    records: list[ResultFile],
    *,
    event: str,
    session: str,
    series_keyword: str | None = None,
) -> dict[str, ResultFile]:
    """Pick the Analysis/Classification/Weather file of the requested session.

    Names are matched tolerantly (accents, typos, ``FP1``), but never guessed:
    an unknown or ambiguous one raises :class:`SessionNotAvailableError` with the
    available choices. For multi-hour races, the latest hour is chosen for each
    file kind. A classification that stops before the laps do is an intermediate
    one: it is left out, with a warning, and results are estimated from the laps.
    """
    pool = _series_records(records, series_keyword)
    if not pool:
        message = "No matching result files were discovered"
        if records:
            series = _listing(dict.fromkeys(r.series for r in records))
            message += f" for {series_keyword!r}. Series at this event: {series}"
        raise SessionNotAvailableError(f"{message}.")

    chosen_event = find_event(build_events(pool), event).event_folder
    pool = [r for r in pool if r.event == chosen_event]

    chosen_session = _find_session(
        session, list(dict.fromkeys(r.session for r in pool))
    )
    pool = sorted(
        (r for r in pool if r.session == chosen_session), key=lambda r: r.filename
    )

    resolved: dict[str, ResultFile] = {}
    for kind in ("analysis", "classification", "weather"):
        matching = [r for r in pool if r.kind == kind]
        if matching:
            resolved[kind] = max(matching, key=_file_preference)

    laps, classification = resolved.get("analysis"), resolved.get("classification")
    if laps and classification and _hour(classification) < _hour(laps):
        LOGGER.warning(
            "Ignoring the intermediate classification %s: the laps go further (%s). "
            "Results will be estimated from the laps.",
            classification.filename,
            laps.filename,
        )
        del resolved["classification"]
    return resolved


def fetch_index(host: str, season: str, event: str | None = None) -> list[ResultFile]:
    """Load a public season manifest, optionally scoped to one exact event."""
    from endurancepy.alkamel.manifests import result_files

    records = result_files(host, season)
    return [r for r in records if event is None or r.event == event]


def fetch_seasons(host: str) -> list[str]:
    """Return the public index's season ids (e.g. ``13_2024``)."""
    from endurancepy.alkamel.manifests import season_index

    _, seasons = season_index(host)
    return sorted(seasons)


def _event_from_folder(folder: str) -> EventInfo | None:
    """Build an event from an ``NN_NAME`` folder; ``None`` for a season id."""
    match = _EVENT_PREFIX_RE.match(folder)
    name = match.group(2).strip() if match else ""
    if match is None or not name or re.fullmatch(r"\d{4}(?:-\d{4})?", name):
        return None
    return EventInfo(
        round=int(match.group(1)),
        name=name,
        date=None,
        sessions=(),
        event_folder=folder,
    )


def parse_events(html: str) -> list[EventInfo]:
    """Extract the event folders (``NN_NAME``) from a season page's menu.

    Reads the page's event ``<select>``; without one, falls back to scanning for
    ALL-CAPS ``NN_NAME`` tokens.
    """
    menu = _EVENT_SELECT_RE.search(html)
    folders = [
        unquote(html_lib.unescape(value)).strip()
        for _, value in _OPTION_VALUE_RE.findall(menu.group(1) if menu else "")
    ]
    events = [e for e in map(_event_from_folder, dict.fromkeys(folders)) if e]
    if not events:
        tokens = dict.fromkeys(raw.strip() for raw in _EVENT_NAME_RE.findall(html))
        events = [
            e
            for e in map(_event_from_folder, tokens)
            if e and re.search(r"[A-Z]", e.name)
        ]
    return sorted(events, key=_event_order)


def fetch_events(host: str, season: str) -> list[EventInfo]:
    """Build the event list from a public season manifest's records."""
    events = build_events(fetch_index(host, season))
    LOGGER.info(
        "Discovered %d events for season %s: %s",
        len(events),
        season,
        ", ".join(e.name for e in events),
    )
    return events


@dataclass(frozen=True)
class SessionInfo:
    """A single session of an event, with its start time and duration.

    ``start`` keeps the time-of-day (parsed from the session folder's
    ``YYYYMMDDHHMM`` prefix). ``duration`` is only known for races, where the
    portal exposes per-hour snapshot folders (``Hour N``): the highest hour is
    the race length, unless a complete file sits outside of them. It is ``None``
    for sessions that carry no such marker
    (practice / qualifying), whose length is not encoded in the file index.
    """

    name: str
    start: dt.datetime | None
    duration: dt.timedelta | None


def fetch_event_sessions(
    host: str, season: str, event_folder: str, *, series_keyword: str | None = None
) -> list[SessionInfo]:
    """List an event's sessions (name, start time, duration), chronologically.

    Reads the event's records from the season manifest and returns one
    :class:`SessionInfo` per session, ordered by start.
    """
    records = fetch_index(host, season, event=event_folder)
    pool = _series_records(records, series_keyword)

    hours: dict[str, float] = {}
    for record in pool:
        if record.kind != "other":
            hours[record.session] = max(hours.get(record.session, 0), _hour(record))

    folders = list(dict.fromkeys(r.session for r in pool))
    folders.sort(key=lambda f: session_datetime(f) or dt.datetime.min)

    sessions = []
    for folder in folders:
        length = hours.get(folder, math.inf)
        sessions.append(
            SessionInfo(
                name=_session_label(folder),
                start=session_datetime(folder),
                duration=(dt.timedelta(hours=length) if length < math.inf else None),
            )
        )
    LOGGER.info(
        "Event %s has %d sessions: %s",
        event_folder,
        len(sessions),
        ", ".join(s.name for s in sessions),
    )
    return sessions


def fetch_event_dates(
    host: str, season: str, event_folder: str, *, series_keyword: str | None = None
) -> tuple[dt.date, dt.date] | None:
    """Resolve the span of *dates* an event runs over (``(first, last)`` days).

    Like :func:`fetch_event_sessions`, this reads the season manifest and uses
    the session folders' ``YYYYMMDDHHMM`` timestamps -- but only their date part
    (no time): the first and last calendar day of the race weekend. ``None`` if
    no date can be parsed.
    """
    records = fetch_index(host, season, event=event_folder)
    pool = _series_records(records, series_keyword)
    days = [d.date() for d in (session_datetime(r.session) for r in pool) if d]
    if not days:
        LOGGER.info("Event %s has no resolvable dates", event_folder)
        return None
    span = (min(days), max(days))
    LOGGER.info("Event %s runs from %s to %s", event_folder, span[0], span[1])
    return span


def _pick_repeated_event(
    query: str, twins: list[EventInfo], year: int | None
) -> EventInfo:
    """Choose between events of the same name (Spa and Le Mans in 2018-2019)."""
    dated = [e for e in twins if e.date is not None and e.date.year == year]
    if len(dated) == 1:
        return dated[0]
    chosen = twins[-1]
    warnings.warn(
        f"The season has several events named {chosen.name!r}: "
        f"{_listing(e.event_folder for e in twins)}. Using the last one, "
        f"{chosen.event_folder!r}; pass the folder name or the round number to "
        f"choose another.",
        stacklevel=3,
    )
    return chosen


def find_event(
    events: list[EventInfo], query: str, *, year: int | None = None
) -> EventInfo:
    """Return the event designated by ``query`` (name, folder or round number).

    ``year`` separates events that a season visits twice. Raises
    :class:`SessionNotAvailableError`, listing the choices, when nothing matches
    or when several different events do. A folder name is exact: ``02_SPA`` never
    stands for ``01_SPA``.
    """
    if not events:
        raise SessionNotAvailableError("No events were discovered for this season.")
    query = str(query).strip()
    folders = [e.event_folder.strip().lower() for e in events]
    if query.lower() in folders:
        return events[folders.index(query.lower())]
    if query.isdigit():
        hits = [e for e in events if e.round == int(query)]
    elif _EVENT_PREFIX_RE.match(query):
        hits = []  # no such folder, and another one is another event
    else:
        hits = [events[i] for i in match_event(query, [e.name for e in events])]
    if len(hits) == 1:
        return hits[0]
    if hits and len({e.name for e in hits}) == 1:
        return _pick_repeated_event(query, hits, year)
    if hits:
        raise SessionNotAvailableError(
            f"Event {query!r} is ambiguous. "
            f"Choose one of: {_listing(e.event_folder for e in hits)}."
        )
    raise SessionNotAvailableError(
        f"No event matches {query!r}. "
        f"Available events: {_listing(e.event_folder for e in events)}."
    )


def session_datetime(session_folder: str) -> dt.datetime | None:
    """Parse the ``YYYYMMDDHHMM`` timestamp prefix of a session folder."""
    match = _SESSION_TS_RE.match(session_folder)
    if not match:
        return None
    try:
        return dt.datetime.strptime(match.group(1), "%Y%m%d%H%M")
    except ValueError:
        return None


@dataclass(frozen=True)
class EventInfo:
    """A single event (meeting) derived from the discovered result files."""

    round: int | None
    name: str
    date: dt.datetime | None
    sessions: tuple[str, ...]
    event_folder: str


def _event_order(event: EventInfo) -> tuple[int, str]:
    return (event.round if event.round is not None else 9999, event.name)


def build_events(
    records: list[ResultFile], *, series_keyword: str | None = None
) -> list[EventInfo]:
    """Group discovered records into events, ordered by round number."""
    pool = _series_records(records, series_keyword)

    by_event: dict[str, list[ResultFile]] = {}
    for record in pool:
        by_event.setdefault(record.event, []).append(record)

    events = []
    for event_folder, recs in by_event.items():
        match = _EVENT_PREFIX_RE.match(event_folder)
        round_number = int(match.group(1)) if match else None
        name = match.group(2) if match else event_folder
        sessions = tuple(dict.fromkeys(_session_label(r.session) for r in recs))
        dates = [d for d in (session_datetime(r.session) for r in recs) if d]
        events.append(
            EventInfo(
                round=round_number,
                name=name,
                date=max(dates) if dates else None,
                sessions=sessions,
                event_folder=event_folder,
            )
        )
    return sorted(events, key=_event_order)
