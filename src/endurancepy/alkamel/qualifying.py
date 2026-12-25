"""Read the portal's qualifying session names, and pair them with the races.

Every rule comes from the names seen in the public WEC, ELMS, Asian Le Mans Series
and Le Mans Cup archives. The pairing with the races was checked against the times
printed on the starting grids. See ``docs/qualifying.md``.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from endurancepy.alkamel.discovery import _listing, _session_label
from endurancepy.alkamel.matching import _normalize, _normalize_session
from endurancepy.exceptions import SessionNotAvailableError

_RACE_RE = re.compile(r"\brace (\d+)\b")
_HYPERPOLE_RE = re.compile(r"\bhyperpole(?: (\d+))?\b")
_QUALIFYING_RE = re.compile(r"\bqualifying(?: (?:practice|session))*(?: (\d+)\b)?")
_SECOND_BEST_RE = re.compile(r"\b(?:2nd|second) best(?: laps?)?\b")
_PUBLISHED_RE = re.compile(r"\bqualifying (?:results|after hyperpole)\b")


@dataclass(frozen=True)
class QualifyingLabel:
    """What the name of a qualifying session says.

    ``stage`` is 0 for qualifying and N for ``Hyperpole N`` (1 without a number).
    ``published`` marks the order that the timekeeper itself combined, as opposed
    to a session run on track. ``classes`` holds the words left, normalized.
    """

    name: str
    stage: int = 0
    number: int | None = None
    race: int | None = None
    published: bool = False
    second_best: bool = False
    classes: str = ""


def parse_label(name: str) -> QualifyingLabel | None:
    """Read a session name; ``None`` when it is not a qualifying session."""
    text = _normalize_session(name)
    published = bool(_PUBLISHED_RE.search(_normalize(name)))
    text = text.replace("after hyperpole", " ") if published else text
    race = _RACE_RE.search(text)
    text = _RACE_RE.sub(" ", text)
    second_best = bool(_SECOND_BEST_RE.search(text))
    text = _SECOND_BEST_RE.sub(" ", text)
    hyperpole = _HYPERPOLE_RE.search(text)
    qualifying = _QUALIFYING_RE.search(text)
    if hyperpole is None and qualifying is None:
        return None
    number = None
    if hyperpole is None and qualifying is not None and qualifying.group(1):
        number = int(qualifying.group(1))
    text = _QUALIFYING_RE.sub(" ", _HYPERPOLE_RE.sub(" ", text))
    return QualifyingLabel(
        name=name,
        stage=int(hyperpole.group(1) or 1) if hyperpole else 0,
        number=number,
        race=int(race.group(1)) if race else None,
        published=published or second_best,
        second_best=second_best,
        classes=" ".join(text.split()),
    )


def mark_published(labels: Sequence[QualifyingLabel]) -> list[QualifyingLabel]:
    """Tell the published ``Qualifying`` order from a session of the same name.

    A bare ``Qualifying`` next to ``Qualifying LMGT3`` or ``Qualifying 1`` is the
    order of all of them. Alone, or with a Hyperpole only, it was run on track.
    """
    split = any(
        label.stage == 0 and not label.published and (label.classes or label.number)
        for label in labels
    )
    return [
        replace(label, published=True)
        if split and not (label.stage or label.classes or label.number)
        else label
        for label in labels
    ]


def names_class(label: QualifyingLabel, name: str, known: Sequence[str]) -> bool:
    """Whether a session covers a class, as far as its name says.

    A name without any class covers them all. ``LMP2 Pro-Am`` is not ``LMP2``.
    """
    if not label.classes:
        return True
    text = f" {label.classes} "
    for other in sorted(map(_normalize, known), key=len, reverse=True):
        if f" {other} " in text:
            if other == _normalize(name):
                return True
            text = text.replace(f" {other} ", "  ")
    return False


@dataclass(frozen=True)
class Slot:
    """A session of the event: its name, folder and scheduled start."""

    label: QualifyingLabel
    folder: str = ""
    start: dt.datetime | None = None


@dataclass(frozen=True)
class RaceSlot:
    """A race of the event."""

    folder: str
    start: dt.datetime | None = None


def _number_races(
    slots: Sequence[Slot], races: Sequence[RaceSlot]
) -> dict[int, RaceSlot]:
    """Number the races by their name, else by their order in time."""
    ordered = sorted(races, key=lambda r: r.start or dt.datetime.max)
    numbered = {}
    for position, race in enumerate(ordered, 1):
        match = _RACE_RE.search(_normalize(_session_label(race.folder)))
        numbered[int(match.group(1)) if match else position] = race
    if len(numbered) < len(races):  # two folders claim the same number
        numbered = dict(enumerate(ordered, 1))
    # Before the races are run, only the qualifying sessions name them.
    known = {slot.label.race for slot in slots} - {None}
    if any(slot.label.second_best for slot in slots):
        known |= {1, 2}
    for number in known:
        if number is not None:
            numbered.setdefault(number, RaceSlot(f"Race {number}"))
    return dict(sorted(numbered.items()))


def _pick_race(race: int | str | None, races: dict[int, RaceSlot]) -> int | None:
    """The number of the requested race; ``None`` when there is only one."""
    choices = ", ".join(f"{n} ({r.folder!r})" for n, r in races.items())
    if race is None:
        if len(races) > 1:
            raise SessionNotAvailableError(
                f"There are several races, each with its own qualifying order. "
                f"Pass race= one of: {choices}."
            )
        return None
    text = str(race).strip()
    if text.isdigit():
        hits = [n for n in races if n == int(text)]
    else:
        hits = [n for n, r in races.items() if r.folder == text] or [
            n
            for n, r in races.items()
            if _normalize_session(_session_label(r.folder)) == _normalize_session(text)
        ]
    if len(hits) == 1:
        return hits[0]
    problem = "is ambiguous" if hits else "does not exist"
    raise SessionNotAvailableError(
        f"Race {race!r} {problem}. Choose one of: {choices or 'none'}."
    )


def _between_races(
    slots: Sequence[Slot], races: dict[int, RaceSlot]
) -> dict[int, list[Slot]] | None:
    """Sessions held before each race and after the previous one.

    ``None`` unless every race has some: two sessions before the first race do
    not say which one serves the second race.
    """
    groups: dict[int, list[Slot]] = {number: [] for number in races}
    ordered = sorted(races.items(), key=lambda item: item[1].start or dt.datetime.max)
    if any(race.start is None for race in races.values()):
        return None
    for slot in slots:
        for number, race in ordered:
            if slot.start and race.start and slot.start < race.start:
                groups[number].append(slot)
                break
    return groups if all(groups.values()) else None


def select_race(
    slots: Sequence[Slot], races: Sequence[RaceSlot], race: int | str | None
) -> tuple[int | None, list[Slot]]:
    """The requested race and the qualifying sessions that set its order.

    In order: the race named by the session, the published order of the second
    best laps (race 2), as many numbered sessions as races, then the dates.
    Raises :class:`SessionNotAvailableError` with the choices otherwise.
    """
    numbers = {slot.label.number for slot in slots} - {None}
    unknown = not _number_races(slots, races)
    if race is not None and unknown and numbers:
        # Loaded sessions do not say how many races there were: the caller does.
        races = [RaceSlot(f"Race {number}") for number in sorted(filter(None, numbers))]
    numbered = _number_races(slots, races)
    if not numbered and str(race).strip().casefold() in ("1", "race", "race 1"):
        race = None
    chosen = _pick_race(race, numbered)
    if len(numbered) < 2:
        return chosen, list(slots)

    named = [slot for slot in slots if slot.label.race is not None]
    others = [slot for slot in slots if slot.label.race is None]
    selected = [slot for slot in named if slot.label.race == chosen]
    if not others:
        return chosen, selected
    if any(slot.label.second_best for slot in others):
        second = chosen == 2
        return chosen, selected + [
            slot
            for slot in others
            if slot.label.second_best == second and chosen in (1, 2)
        ]
    if sorted(slot.label.number or 0 for slot in others) == list(numbered):
        return chosen, selected + [s for s in others if s.label.number == chosen]
    groups = _between_races(others, numbered)
    if groups is None or chosen is None:
        raise SessionNotAvailableError(
            f"Nothing says which race these sessions belong to: "
            f"{_listing(slot.folder or slot.label.name for slot in others)}. "
            f"Load the right ones and pass them to qualifying_order() as a list."
        )
    return chosen, selected + groups[chosen]
