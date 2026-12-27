"""The top of a report: the race, its winners and the facts in short."""

from __future__ import annotations

import datetime as dt
import math

import pandas as pd

from endurancepy._types import is_unclassified
from endurancepy.core import Laps, Session
from endurancepy.events import Series
from endurancepy.reporting import _page
from endurancepy.reporting._classes import RaceClass
from endurancepy.reporting._crossings import (
    NEVER,
    bounds,
    end_is_timed,
    in_real_time,
    retired,
)
from endurancepy.reporting._race import Race, start_of
from endurancepy.reporting._sections import _crew, _plural, _team, _text
from endurancepy.track_status import FLAG_STATUS, changes, status_for_flag

_SERIES = {
    Series.WEC: "FIA World Endurance Championship",
    Series.ELMS: "European Le Mans Series",
    Series.ASLMS: "Asian Le Mans Series",
    Series.LMC: "Le Mans Cup",
    Series.IMSA: "IMSA SportsCar Championship",
}

#: Statuses that slow the field down, in the order of the header.
_NEUTRALISATIONS = {
    "RedFlag": "Red flag",
    "SafetyCar": "Safety car",
    "VirtualSafetyCar": "Virtual safety car",
    "FullCourseYellow": "Full course yellow",
    "Code60": "Code 60",
    "Yellow": "Yellow flag",
}


def heading(race: Race) -> str:
    event = race.session.event
    return f"Round {event}" if isinstance(event, int) else str(event).strip()


def start_day(session: Session) -> dt.date | None:
    """The local date of the start, as far as it is known."""
    start = start_of(session)
    return start.date() if start is not None else None


def _year(session: Session) -> int:
    day = start_day(session)
    return day.year if day else session.year


def overline(race: Race) -> str:
    session = race.session
    name = "" if session.name.strip().lower() in ("race", "r") else f", {session.name}"
    return f"{_SERIES[session.series]} {_year(session)}{name} · Race report"


def title(race: Race) -> str:
    session = race.session
    return f"{heading(race)} {_year(session)} ({session.series.name}) – Race report"


def html(race: Race, left_out: list[str]) -> str:
    """The winners, the facts and what the report does not know."""
    facts = {
        "Date": _date(race),
        "Duration": _duration(race),
        "Cars": _cars(race),
        "Neutralisations": _neutralisations(race),
        "Weather": _weather(race),
    }
    notes = list(race.notes)
    if left_out:
        notes.append(f"Left out for lack of data: {', '.join(left_out)}.")
    care = (
        f'<div class="care"><p><strong>Read with care</strong></p>'
        f"{_page.bullets(notes)}</div>\n"
        if notes
        else ""
    )
    return _winners(race) + _page.facts(facts) + care


def _winners(race: Race) -> str:
    """The winner of each class, or nothing if the order is not a final result."""
    if not race.final:
        return ""
    items = []
    for klass in race.classes:
        first = race.winner(klass)
        name = klass.name if klass.known else klass.name.lower()
        if first is not None:
            who = (_text(first["CarNumber"]), _team(first), _crew(first["Crew"]))
            items.append(_page.winner(name, klass.color, *who))
        elif klass.known or len(race.classes) == 1:
            items.append(_page.no_winner(name, klass.color, klass.doubt))
    return f'<ul class="winners">{"".join(items)}</ul>\n' if items else ""


def _date(race: Race) -> str:
    start, day = race.session._clock.start, start_day(race.session)
    if pd.notna(start):
        return f"{_page.day(start)}, started at {start:%H:%M} local time"
    if day is not None:
        return f"{_page.day(day)}, start time unknown"
    return f"{race.session.year}, day unknown"


def _length(duration: pd.Timedelta) -> str:
    minutes = round(duration.total_seconds() / 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min" if hours else f"{minutes} min"


def _duration(race: Race) -> str:
    if pd.isna(race.duration):
        return "Unknown"
    if race.laps.empty:
        doubt = " in this classification, which is not the final one"
        return _length(race.duration) + ("" if race.complete else doubt)
    if not (race.complete or race.running):
        return (
            f"Unknown. The last known crossing is after {_length(race.duration)}, and "
            "nothing proves that it ended the race"
        )
    text = f"{_length(race.duration)}, from the start to the last car over the line"
    return f"{text}, so far" if race.running else text


def _count(race: Race, klass: RaceClass) -> int:
    """The cars of a class. One without a number can be one that is not listed."""
    numbers = klass.results["CarNumber"]
    # A car has the class of its first lap, not to be counted in several ones.
    first = race.laps.drop_duplicates("CarNumber")
    unlisted = first.index[first["CarNumber"].isin(race.omitted)]
    others = int(klass.laps.index.isin(unlisted).sum())
    return numbers.nunique() + max(int(numbers.isna().sum()), others)


def _cars(race: Race) -> str:
    counts = {klass.name: _count(race, klass) for klass in race.classes}
    text = _plural(sum(counts.values()), "car")
    if any(klass.known for klass in race.classes):
        text += ": " + ", ".join(f"{n} {name}" for name, n in counts.items() if n)
    if race.published:
        out = int(is_unclassified(race.results["Status"]).sum())
        text += f". {out} not classified" if out else ""
        if race.omitted:
            text += f". {len(race.omitted)} missing from the classification"
    return text


def _neutralisations(race: Race) -> str:
    """How many periods of each kind, and how long, as seen at the finish line."""
    if gap := race.flag_gap:
        return f"Neutralisations unknown: {gap}"
    codes = sorted(race.laps["TrackStatus"].dropna().unique())
    unknown = [
        code for code in codes if status_for_flag(code) not in FLAG_STATUS.values()
    ]
    text = _periods(race, {status_for_flag(code) for code in codes})
    if race.running:
        text = f"So far: {text}"
    elif not race.complete:
        text = f"Up to the last known lap: {text}"
    return f"{text}. Unknown flag codes: {', '.join(unknown)}" if unknown else text


def _periods(race: Race, seen: set[str]) -> str:
    """The periods of the statuses that were ``seen``, green included."""
    names = {k: name for k, name in _NEUTRALISATIONS.items() if k in seen}
    if not names:
        missing = int(race.laps["TrackStatus"].isna().sum())
        return "None recorded" + (
            f", but {missing} laps have no flag" if missing else ""
        )
    laps = in_real_time(race.laps)
    if laps is None:
        return (
            f"{', '.join(names.values())}: recorded, but the session clock stopped or "
            "may have stopped, so their number and duration are unknown"
        )
    timeline = changes(laps, laps["Time"])  # already real times
    if timeline.empty:
        return (
            f"{', '.join(names.values())}: recorded, but the source has no elapsed "
            "times, so their number and duration are unknown"
        )
    periods = timeline.assign(End=timeline["Time"].shift(-1).fillna(NEVER))
    unknown = _unproven(laps, periods, retired(race.results))
    lengths = periods["End"].clip(upper=laps["Time"].max()) - periods["Time"]
    parts, timed = [], False
    for status, name in names.items():
        own = periods["Status"].eq(status)
        if status in unknown:
            parts.append(f"{name} (number and duration unknown)")
            continue
        # The session clock can stop under a red flag.
        time = "" if status == "RedFlag" else f" ({_length(lengths[own].sum())})"
        timed |= bool(time)
        parts.append(f"{name} × {own.sum()}{time}")
    note = ". Durations estimated from the crossings of the line" if timed else ""
    if unknown & set(names):
        note += ". Some crossings have no time"
    return ", ".join(parts) + note


def _unproven(laps: Laps, periods: pd.DataFrame, retired: set[str]) -> set[str]:
    """The statuses whose periods are not certain, for lack of a time.

    A crossing without a time belongs to a known period of its status, if there is one
    between the times of the car around it, after the one of the previous crossing.
    Otherwise it is a period of its own, which can split any other one of that interval.
    """
    around = bounds(laps).assign(
        Status=laps["TrackStatus"].map(status_for_flag, na_action="ignore")
    )
    untimed = around[laps["Time"].isna() & around["Status"].notna()]
    untimed = untimed.assign(Car=laps["CarNumber"], Lap=laps["LapNumber"])
    untimed = untimed.sort_values(["Car", "Lap"], kind="stable")
    # What comes after the last known time can make the last period longer.
    end = end_is_timed(laps, retired)
    gaps = set() if end else {(("",), laps["Time"].max(), NEVER)}
    for (_, after, before), rows in untimed.groupby(["Car", "After", "Before"]):
        gaps.add((tuple(rows["Status"]), after, before))
    unknown: set[str] = set()
    for statuses, after, before in gaps:
        near = periods["Time"].lt(before) & periods["End"].gt(after)
        found = periods.loc[near, "Status"].tolist()
        if not _in_order(statuses, found):
            unknown |= {*statuses, *found}
    return unknown


def _in_order(statuses: tuple[str, ...], periods: list[str]) -> bool:
    """Whether successive crossings can all be in these periods, one after another."""
    place = 0
    for status in statuses:
        if status not in periods[place:]:
            return False
        place = periods.index(status, place)
    return True


def _weather(race: Race) -> str:
    weather = race.session._weather_data
    unit = "°" if race.session.series is Series.IMSA else " °C"
    parts = []
    if weather is not None:
        for name, column, suffix in (
            ("Air", "AirTemp", unit),
            ("track", "TrackTemp", unit),
            ("humidity", "Humidity", "%"),
        ):
            low, high = weather[column].min(), weather[column].max()
            if math.isfinite(low) and math.isfinite(high):
                span = (
                    f"{low:.0f}"
                    if round(low) == round(high)
                    else (f"{low:.0f} to {high:.0f}")
                )
                parts.append(f"{name} {span}{suffix}")
    if not parts:
        return "Weather unknown"
    assert weather is not None
    if weather["Rainfall"].isna().all():
        rain = "The source does not say if it rained"
    else:
        rain = "Rain recorded" if weather["Rainfall"].any() else "No rain recorded"
    return f"{', '.join(parts)}. {rain}"
