"""One qualifying order per class, from the sessions of a round.

A round has one qualifying session or one per class, then possibly one or two
Hyperpole sessions. See ``docs/qualifying.md`` for the rules and how they were
checked.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import pandas as pd

from endurancepy._types import empty_column, is_unclassified
from endurancepy.alkamel import discovery
from endurancepy.alkamel.qualifying import (
    QualifyingLabel,
    RaceSlot,
    Slot,
    mark_published,
    names_class,
    parse_label,
    select_race,
)
from endurancepy.core import Session, _Metadata
from endurancepy.events import Event
from endurancepy.exceptions import ParsingError, SessionNotAvailableError
from endurancepy.logger import LOGGER

__all__ = ["QualifyingOrder", "QualifyingSession", "qualifying_order"]

QUALIFYING_COLUMNS: dict[str, str] = {
    "CarNumber": "string",
    "Class": "string",
    "QualifyingPositionInClass": "Int64",
    "QualifyingPosition": "Int64",
    "BestLapTime": "timedelta64[ns]",
    "Session": "string",
    "Status": "string",
    "TeamName": "string",
    "Manufacturer": "string",
    "Crew": "string",
}
_RESULT_COLUMNS = {
    name: QUALIFYING_COLUMNS[name]
    for name in (
        "CarNumber",
        "Class",
        "BestLapTime",
        "Status",
        "TeamName",
        "Manufacturer",
        "Crew",
    )
}
#: Status given to a car that set a time but was left without a position.
_WITHHELD = "Not classified"


@dataclass(frozen=True)
class QualifyingSession:
    """A session looked at by :func:`qualifying_order`, and what became of it.

    ``stage`` is 0 for qualifying, then 1, 2... for Hyperpole, and missing for an
    order ``published`` by the timekeeper. ``used`` tells whether it decided the
    place of a car. ``note`` says why it was left out, or how it was used.
    """

    name: str
    stage: int | None
    published: bool
    used: bool
    classes: tuple[str, ...]
    cars: int
    timed: int
    note: str = ""


class QualifyingOrder(_Metadata, pd.DataFrame):
    """The qualifying order of a round: one row per car, best first in each class.

    ``sessions`` lists the sessions looked at and ``issues`` what was missing,
    empty or contradictory. An order without ``issues`` is complete as far as the
    archive tells.
    """

    _metadata = ["sessions", "issues"]

    def __init__(
        self,
        *args: Any,
        sessions: tuple[QualifyingSession, ...] = (),
        issues: tuple[str, ...] = (),
        **kwargs: Any,
    ):
        super().__init__(*args, **kwargs)
        self.sessions = sessions
        self.issues = issues

    @property
    def _constructor(self) -> type[QualifyingOrder]:
        return QualifyingOrder


@dataclass(frozen=True, eq=False)
class _Entry:
    """A session with its normalized results; ``frame`` is None when unusable.

    ``overall`` tells whether the source ranks all its cars together.
    """

    label: QualifyingLabel
    frame: pd.DataFrame | None
    note: str = ""
    overall: bool = False

    def of_class(self, name: str) -> pd.DataFrame:
        if self.frame is None:
            return _no_rows()
        return self.frame[self.frame["Class"] == name]


@dataclass(frozen=True)
class _ClassOrder:
    """The rows of one class, best first, and what to report about it.

    ``hidden_by`` names the sessions without which some places are not known.
    """

    rows: pd.DataFrame
    issues: tuple[str, ...] = ()
    hidden_by: tuple[str, ...] = ()
    notes: Mapping[str, str] = field(default_factory=dict)


def _no_rows() -> pd.DataFrame:
    columns = {**_RESULT_COLUMNS, "Session": "string"}
    frame = pd.DataFrame(
        {name: empty_column(dtype, pd.RangeIndex(0)) for name, dtype in columns.items()}
    )
    return frame.assign(_rank=pd.Series(dtype=float), _timed=False, _out=False)


# --- Reading the results ----------------------------------------------------


def _normalize_results(result: pd.DataFrame, name: str) -> pd.DataFrame:
    """Keep the useful columns and add the rank, and whether each car is timed.

    A car with a time but no position was left out of the ranking by the stewards
    (``_out``), like one with an unclassified status.
    """
    raw = pd.DataFrame(result).reset_index(drop=True)
    missing = [column for column in ("CarNumber", "Class") if column not in raw]
    if missing:
        raise ValueError(f"{name!r} is missing the columns {missing}")
    frame = pd.DataFrame(
        {
            column: raw[column].astype(dtype)
            if column in raw
            else empty_column(dtype, raw.index)
            for column, dtype in _RESULT_COLUMNS.items()
        }
    )
    rank = pd.Series(float("nan"), index=raw.index)
    for column in ("Position", "PositionInClass"):
        if column in raw and raw[column].notna().any():
            rank = pd.to_numeric(raw[column]).astype("float64")
            break
    ranked = rank.notna()
    if not ranked.any():
        rank = frame["BestLapTime"].dt.total_seconds()
    # Without the times, the given positions are all there is to know.
    timed = frame["BestLapTime"].notna() if "BestLapTime" in raw else ranked
    withheld = timed & ~ranked & ranked.any()
    frame["Status"] = frame["Status"].mask(withheld & frame["Status"].isna(), _WITHHELD)
    out = withheld | is_unclassified(frame["Status"])
    frame = frame.assign(Session=name, _rank=rank, _timed=timed, _out=out)
    frame = frame[frame["CarNumber"].notna()].astype({"Session": "string"})
    twice = frame.loc[frame["CarNumber"].duplicated(), "CarNumber"]
    if len(twice):
        raise ValueError(f"{name!r} lists several times the cars {twice.tolist()}")
    return frame


def _entry(label: QualifyingLabel, result: pd.DataFrame) -> _Entry:
    frame = _normalize_results(result, label.name)
    if frame.empty:
        return _Entry(label, None, "the session is empty")
    unknown = frame["Class"].isna()
    if unknown.all():
        return _Entry(label, None, "the file does not give the classes")
    if unknown.any():
        cars = ", ".join(frame.loc[unknown, "CarNumber"])
        return _Entry(label, frame[~unknown], f"cars without a class: {cars}")
    overall = "Position" in result and bool(result["Position"].notna().any())
    return _Entry(label, frame, overall=overall)


# --- Combining the stages of one class --------------------------------------


def _sorted_rows(frame: pd.DataFrame) -> pd.DataFrame:
    """Ranked cars, then those without a time, then those left out."""
    keys = frame.assign(_untimed=~frame["_timed"].astype(bool))
    return _sort(keys, ["_out", "_untimed", "_rank"]).drop(columns="_untimed")


def _sort(frame: pd.DataFrame, by: str | list[str]) -> pd.DataFrame:
    """Stable sort with a new index.

    pandas 2.0 forgets ``ignore_index`` when the rows are already sorted.
    """
    return frame.sort_values(by, kind="stable").reset_index(drop=True)


def _number(rows: pd.DataFrame, known: pd.Series | bool) -> pd.DataFrame:
    """Number sorted rows from 1, except the cars left out or not ``known``."""
    position = pd.Series(range(1, len(rows) + 1), index=rows.index, dtype="Int64")
    shown = ~rows["_out"].astype(bool) & known
    return rows.assign(QualifyingPositionInClass=position.where(shown))


def _merge_stage(
    name: str, stage: int, entries: Sequence[_Entry]
) -> tuple[pd.DataFrame, str]:
    """The rows of one stage, and a note when it took several sessions.

    Le Mans had three numbered sessions until 2019, and the best time counted.
    Any other overlap is ambiguous.
    """
    frames = [entry.of_class(name) for entry in entries]
    if len(frames) == 1:
        return _sorted_rows(frames[0]), ""
    names = discovery._listing(entry.label.name for entry in entries)
    if any(entry.label.number is None for entry in entries):
        raise ValueError(
            f"Ambiguous sessions for {name}: {names} are the same stage "
            f"({'qualifying' if stage == 0 else f'Hyperpole {stage}'}). Pass only "
            f"one, or several results without names, first stage first."
        )
    merged = pd.concat(frames, ignore_index=True)
    merged = merged.assign(_rank=merged["BestLapTime"].dt.total_seconds())
    best = _sorted_rows(merged).drop_duplicates("CarNumber")
    return best, f"best time of {names}"


def _stage_issues(name: str, stages: Iterable[int], last: int) -> list[str]:
    """Stages that the class should have, given the others."""
    found = set(stages)
    issues = []
    if found and 0 not in found:
        issues.append(
            f"{name}: no qualifying session, only Hyperpole. "
            f"The cars eliminated before it are missing."
        )
    for stage in range(1, last + 1):
        if found and stage not in found:
            issues.append(f"{name}: no results for Hyperpole {stage}.")
    return issues


def _combine_class(
    name: str, entries: Sequence[_Entry], lost: Sequence[_Entry], last: int
) -> _ClassOrder:
    """Order one class: the latest stage first, then those eliminated before.

    A stage without results, or without any time, hides who was in it. The places
    are then known only for the cars of the later stages.
    """
    by_stage: dict[int, list[_Entry]] = {}
    for entry in entries:
        if not entry.of_class(name).empty:
            by_stage.setdefault(entry.label.stage, []).append(entry)
    issues = _stage_issues(name, by_stage, last)
    notes: dict[str, str] = {}
    decided, undecided = [], []
    unknown = max((entry.label.stage for entry in lost), default=-1)
    for stage in sorted(by_stage, reverse=True):
        rows, note = _merge_stage(name, stage, by_stage[stage])
        rows = rows.assign(_stage=stage)
        if note:
            notes.update({entry.label.name: note for entry in by_stage[stage]})
        if rows["_timed"].any():
            decided.append(rows)
            continue
        undecided.append(rows)
        lost = [*lost, *by_stage[stage]]
        unknown = max(unknown, stage)
        sessions = discovery._listing(entry.label.name for entry in by_stage[stage])
        issues.append(f"{name}: no car set a time in {sessions}.")
    parts = [*decided, *undecided]
    if not parts:
        return _ClassOrder(_number(_no_rows(), False), tuple(issues))
    rows = pd.concat(parts, ignore_index=True).drop_duplicates("CarNumber")
    rows = _sort(rows, "_out")
    known = rows["_stage"].gt(unknown)
    hidden_by = () if known.all() else tuple(entry.label.name for entry in lost)
    return _ClassOrder(_number(rows, known), tuple(issues), hidden_by, notes)


def _published_rows(name: str, published: _Entry) -> pd.DataFrame:
    """The rows of a class in the published order, which is already final."""
    rows = _sort(published.of_class(name), ["_out", "_rank"])
    return _number(rows, bool(rows["_timed"].any()))


def _timed_positions(rows: pd.DataFrame) -> list[tuple[str, int]]:
    rows = rows[rows["_timed"] & rows["QualifyingPositionInClass"].notna()]
    return list(zip(rows["CarNumber"], rows["QualifyingPositionInClass"], strict=True))


def _with_stages(official: pd.DataFrame, combined: pd.DataFrame) -> pd.DataFrame:
    """The published order, with the last stage of each car and its time there.

    A car found only in the published order keeps what that order says. Values are
    looked up by car number, never aligned by row.
    """
    extra = official[~official["CarNumber"].isin(combined["CarNumber"])]
    rows = pd.concat([combined, extra], ignore_index=True) if len(extra) else combined
    row = {car: i for i, car in enumerate(official["CarNumber"])}
    rows = _sort(rows.assign(_row=[row[car] for car in rows["CarNumber"]]), "_row")
    # Only the published order says that a car was disqualified.
    out = official["_out"].astype(bool).to_numpy()
    status = rows["Status"].where(~out, official["Status"].reset_index(drop=True))
    places = official["QualifyingPositionInClass"].reset_index(drop=True)
    return rows.assign(QualifyingPositionInClass=places, Status=status)


def _apply_published(
    combined: _ClassOrder, name: str, published: _Entry, incomplete: bool
) -> _ClassOrder:
    """Prefer the published order: it includes the late corrections.

    The archive keeps the sessions as first published. A different order of the
    cars without a time is not a contradiction.
    """
    source = published.label.name
    official = _published_rows(name, published)
    listed = combined.rows["CarNumber"].isin(official["CarNumber"])
    issues, notes = combined.issues, dict(combined.notes)
    if incomplete or combined.issues:
        notes = {source: "replaces missing sessions"}
        rows = official
    elif _timed_positions(combined.rows) != _timed_positions(official):
        issues = (
            f"{name}: {source!r} corrects the order of the sessions, and is used.",
        )
        notes = {source: "corrects the sessions"}
        rows = official
    else:
        rows = _with_stages(official, combined.rows[listed])
    absent = combined.rows[~listed]
    if absent.empty:
        return _ClassOrder(rows, issues, notes=notes)
    text = (
        f"{name}: {source!r} does not list the cars {', '.join(absent['CarNumber'])}."
    )
    rows = pd.concat([rows, _number(absent, False)], ignore_index=True)
    return _ClassOrder(rows, (*issues, text), notes=notes)


def _decide_class(
    name: str, stages: Sequence[_Entry], published: _Entry | None, known: Sequence[str]
) -> _ClassOrder:
    """Combine the stages of a class, or take the published order without them."""
    lost = [
        entry
        for entry in stages
        if entry.frame is None and names_class(entry.label, name, known)
    ]
    # A stage counts as missing for this class only if another class had it.
    last = max((e.label.stage for e in stages if e not in lost), default=0)
    if published is not None and not published.of_class(name).empty:
        combined = _combine_class(name, stages, (), last)
        if combined.rows.empty and not stages:
            return _ClassOrder(_published_rows(name, published))
        incomplete = bool(lost) or combined.rows.empty
        return _apply_published(combined, name, published, incomplete)
    combined = _combine_class(name, stages, lost, last)
    if published is not None and names_class(published.label, name, known):
        text = (
            f"{name}: {published.label.name!r} does not list this class. "
            "The order of its sessions is used."
        )
        combined = replace(combined, issues=(*combined.issues, text))
    if not combined.hidden_by:
        return combined
    sessions = discovery._listing(combined.hidden_by)
    text = f"{name}: positions unknown without the results of {sessions}."
    return replace(combined, issues=(*combined.issues, text))


# --- Assembling the round ---------------------------------------------------


def _overall(
    rows: pd.DataFrame, stages: Sequence[_Entry], published: _Entry | None
) -> pd.Series:
    """Position among all the classes, when a source gives it.

    Series do not rank the classes against each other in the same way, so it is
    left empty rather than computed from sessions split by class.
    """
    split = any(entry.label.classes for entry in stages)
    if rows["Class"].nunique() == 1 and not split:
        return rows["QualifyingPositionInClass"]
    source = published
    if source is None and len(stages) == 1 and not split:
        source = stages[0]
    if source is None or source.frame is None or not source.overall:
        return empty_column("Int64", rows.index)
    ordered = _sorted_rows(source.frame)
    if published is not None:  # already in its final order
        ordered = _sort(source.frame, ["_out", "_rank"])
    ranked = ordered.loc[~ordered["_out"].astype(bool), "CarNumber"]
    places = pd.Series(range(1, len(ranked) + 1), index=ranked, dtype="Int64")
    overall = rows["CarNumber"].map(places).astype("Int64")
    return overall.where(rows["QualifyingPositionInClass"].notna())


def _describe(
    entries: Sequence[_Entry], rows: pd.DataFrame, notes: Mapping[str, str]
) -> tuple[QualifyingSession, ...]:
    used = set(rows["Session"].dropna())
    described = []
    for entry in entries:
        frame = _no_rows() if entry.frame is None else entry.frame
        label = entry.label
        described.append(
            QualifyingSession(
                name=label.name,
                stage=None if label.published else label.stage,
                published=label.published,
                used=label.name in used,
                classes=tuple(frame["Class"].dropna().unique()),
                cars=len(frame),
                timed=int(frame["_timed"].sum()),
                note=entry.note or notes.get(label.name, ""),
            )
        )
    return tuple(described)


def _assemble(entries: Sequence[_Entry]) -> QualifyingOrder:
    """Build the order of a round from its sessions."""
    stages = [entry for entry in entries if not entry.label.published]
    # The latest one, should there be several.
    orders = [e for e in reversed(entries) if e.label.published]
    published = next((e for e in orders if e.frame is not None), None)
    issues = [f"{e.label.name}: {e.note}." for e in entries if e.note]
    frames = [e.frame for e in entries if e.frame is not None]
    if not frames:
        issues.append("No qualifying results.")
        return _finish(_no_rows(), entries, issues, {})
    everything = pd.concat(frames, ignore_index=True)
    fastest = everything.groupby("Class")["BestLapTime"].min()
    known = list(fastest.sort_values(kind="stable").index)
    parts: list[pd.DataFrame] = []
    notes: dict[str, str] = {}
    for name in known:
        order = _decide_class(name, stages, published, known)
        parts.append(order.rows)
        issues.extend(order.issues)
        notes.update(order.notes)
    rows = pd.concat(parts, ignore_index=True)
    rows = rows.assign(QualifyingPosition=_overall(rows, stages, published))
    return _finish(rows, entries, issues, notes)


def _finish(
    rows: pd.DataFrame,
    entries: Sequence[_Entry],
    issues: Sequence[str],
    notes: Mapping[str, str],
) -> QualifyingOrder:
    for issue in issues:
        LOGGER.warning("Qualifying order: %s", issue)
    table = rows.reindex(columns=list(QUALIFYING_COLUMNS)).astype(QUALIFYING_COLUMNS)
    return QualifyingOrder(
        table, sessions=_describe(entries, rows, notes), issues=tuple(issues)
    )


# --- Inputs -----------------------------------------------------------------


def _load(event: Event, files: Sequence[Any], slot: Slot, laps: bool) -> _Entry:
    """Load one session of the event; a failure is noted, not raised."""
    label = slot.label
    try:
        found = discovery.resolve_session_files(
            [file for file in files if file.session == slot.folder],
            event=str(event["EventFolder"]),
            session=slot.folder,
        )
        estimated = "classification" not in found
        if estimated and not (laps and "analysis" in found):
            return _Entry(label, None, "no classification was published")
        session = event.get_session(label.name)
        session._load_files(found, laps=estimated, weather=False)
        entry = _entry(label, session.results)
        if estimated and not entry.note:
            return replace(entry, note="no classification, estimated from the laps")
        return entry
    except (
        SessionNotAvailableError,
        ParsingError,
        # pandas raises these on malformed files, as in Season.load().
        ValueError,
        TypeError,
        OverflowError,
    ) as exc:
        return _Entry(label, None, f"not usable ({exc})")


def _from_event(event: Event, race: int | str | None, laps: bool) -> QualifyingOrder:
    folder = str(event["EventFolder"])
    records = discovery.fetch_index(event.series.host, str(event["Season"]), folder)
    files = discovery._series_records(records, event.series.keyword)
    folders = list(dict.fromkeys(file.session for file in files))
    slots, races = [], []
    for name in sorted(folders):
        start = discovery.session_datetime(name)
        label = parse_label(discovery._session_label(name))
        if label is not None:
            slots.append(Slot(label, name, start))
        elif "race" in discovery._session_label(name).casefold().split():
            races.append(RaceSlot(name, start))
    if not slots:
        raise SessionNotAvailableError(
            f"{folder} has no qualifying session. "
            f"Available sessions: {discovery._listing(folders)}."
        )
    chosen, slots = select_race(slots, races, race)
    if not slots:
        raise SessionNotAvailableError(
            f"{folder} has no qualifying session for race {chosen}."
        )
    labels = mark_published([slot.label for slot in slots])
    slots = [
        replace(slot, label=label) for slot, label in zip(slots, labels, strict=True)
    ]
    entries = [_load(event, files, slot, laps) for slot in slots]
    if all(entry.frame is None for entry in entries):
        reasons = "; ".join(f"{e.label.name}: {e.note}" for e in entries)
        raise SessionNotAvailableError(
            f"{folder} has no usable qualifying results. {reasons}."
        )
    return _assemble(entries)


def _result_of(item: Any) -> pd.DataFrame:
    if isinstance(item, Session):
        return item.results
    if isinstance(item, pd.DataFrame):
        return item
    raise TypeError(
        f"Expected an Event, loaded sessions or results, got {type(item).__name__}"
    )


def _name_of(item: Any) -> str | None:
    session = item if isinstance(item, Session) else getattr(item, "session", None)
    return session.name if isinstance(session, Session) else None


def _unnamed_entries(results: Sequence[pd.DataFrame]) -> list[_Entry]:
    """Number the stages by the given order, separately for each set of classes.

    An unusable result could be of any class, so it counts as a stage of them all.
    """
    entries: list[_Entry] = []
    classes: list[set[str] | None] = []
    for i, result in enumerate(results, 1):
        entry = _entry(QualifyingLabel(f"Result {i}"), result)
        own = None if entry.frame is None else set(entry.frame["Class"])
        before = [
            earlier.label.stage
            for earlier, other in zip(entries, classes, strict=True)
            if own is None or other is None or own & other
        ]
        label = replace(entry.label, stage=max(before, default=-1) + 1)
        entries.append(replace(entry, label=label))
        classes.append(own)
    return entries


def _from_results(
    items: Sequence[tuple[str | None, Any]], race: int | str | None
) -> QualifyingOrder:
    results = [_result_of(item) for _, item in items]
    names = [name for name, _ in items if name is not None]
    if names and len(names) < len(items):
        raise ValueError(
            "Some results have a session name and others do not. Pass a "
            "{name: result} mapping, or only results without names."
        )
    if not names:
        if race is not None:
            raise ValueError("race= needs results with their session names.")
        return _assemble(_unnamed_entries(results))
    slots = []
    for i, name in enumerate(names):
        label = parse_label(name)
        if label is None:
            raise ValueError(f"{name!r} is not a qualifying or Hyperpole session.")
        slots.append(Slot(label, str(i)))
    _, slots = select_race(slots, (), race)
    labels = mark_published([slot.label for slot in slots])
    return _assemble(
        [
            _entry(label, results[int(slot.folder)])
            for slot, label in zip(slots, labels, strict=True)
        ]
    )


def qualifying_order(
    source: Event
    | Session
    | pd.DataFrame
    | Mapping[str, Session | pd.DataFrame]
    | Iterable[Session | pd.DataFrame],
    *,
    race: int | str | None = None,
    laps: bool = False,
) -> QualifyingOrder:
    """Combine the qualifying sessions of a round into one order per class.

    The cars of the latest stage come first, in its order, then those eliminated
    in the stage before, and so on. Within a stage, cars without a time follow the
    timed ones. A car whose result was withdrawn comes last, without a position.

    Parameters
    ----------
    source:
        An :class:`~endurancepy.Event`, whose sessions are then downloaded, or
        results already loaded: one or several sessions, ``SessionResults`` or
        DataFrames, or a ``{session name: result}`` mapping. Named results are
        sorted by their names. Without names, pass the first stage first.
    race:
        The race, by number or name, when a round has several. Required then.
    laps:
        For an event only: download the laps of the sessions that have no
        classification, and rank them by best lap. Off by default, such sessions
        are reported as missing.

    Returns
    -------
    QualifyingOrder
        One row per car, with the ``QualifyingPositionInClass`` and
        ``QualifyingPosition`` that :func:`~endurancepy.compute_standings` reads.
        ``Session`` and ``BestLapTime`` are those of the car's last stage.
        ``QualifyingPosition`` ranks all the classes together, and is missing
        unless a source gives that order. The places that depend on a session
        without usable results are missing too. Read ``.issues`` for what was missing
        and ``.sessions`` for what was combined. Issues are logged as warnings.

    Raises
    ------
    SessionNotAvailableError
        If the round has no usable qualifying session, or has several races and
        ``race`` does not choose one. The message lists the choices.
    ValueError
        If two sessions claim the same stage of a class, or the results or their
        names are not qualifying ones.
    """
    if isinstance(source, Event):
        return _from_event(source, race, laps)
    if isinstance(source, Mapping):
        wrong = [key for key in source if not isinstance(key, str) or not key.strip()]
        if wrong:
            raise ValueError(f"The mapping keys must be session names, got {wrong}.")
        return _from_results(list(source.items()), race)
    if isinstance(source, (Session, pd.DataFrame)):
        source = [source]
    return _from_results([(_name_of(item), item) for item in source], race)
