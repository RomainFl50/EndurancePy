"""The top of a report: the race, its winners and the facts in short."""

from __future__ import annotations

import datetime as dt
import math

import pandas as pd

from endurancepy._types import is_unclassified
from endurancepy.core import Session
from endurancepy.events import Series
from endurancepy.reporting import _page
from endurancepy.reporting._race import Race, start_of
from endurancepy.reporting._sections import _crew, _plural, _team, _text
from endurancepy.track_status import FLAG_STATUS, from_laps, status_for_flag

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
    if race.laps.empty:
        longest = race.results["Time"].max()
        return "Unknown" if pd.isna(longest) else _length(longest)
    if pd.isna(race.duration):
        return "Unknown"
    text = f"{_length(race.duration)}, from the start to the last car over the line"
    return f"{text}, so far" if race.running else text


def _count(results: pd.DataFrame, laps: pd.DataFrame, omitted: list[str]) -> int:
    """The number of cars. One without a number can be one that is not listed."""
    unnumbered = int(results["CarNumber"].isna().sum())
    unlisted = laps.loc[laps["CarNumber"].isin(omitted), "CarNumber"].nunique()
    return results["CarNumber"].nunique() + max(unnumbered, unlisted)


def _cars(race: Race) -> str:
    total = _count(race.results, race.laps, race.omitted)
    text = _plural(total, "car")
    if any(klass.known for klass in race.classes):
        counts = [
            (_count(c.results, c.laps, race.omitted), c.name) for c in race.classes
        ]
        text += ": " + ", ".join(f"{count} {name}" for count, name in counts if count)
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
    return f"{text}. Unknown flag codes: {', '.join(unknown)}" if unknown else text


def _periods(race: Race, seen: set[str]) -> str:
    """The periods of the statuses that were ``seen``, green included."""
    names = {k: name for k, name in _NEUTRALISATIONS.items() if k in seen}
    if not names:
        missing = int(race.laps["TrackStatus"].isna().sum())
        return "None recorded" + (
            f", but {missing} laps have no flag" if missing else ""
        )
    timeline = from_laps(race.laps)
    if not set(_NEUTRALISATIONS) & set(timeline["Status"]):
        return (
            f"{', '.join(names.values())}: recorded, but the source has no elapsed "
            "times, so their number and duration are unknown"
        )
    end = race.laps["Time"].max()
    periods = timeline.assign(End=timeline["Time"].shift(-1).fillna(end))
    lost = _untimed(race.laps, periods)
    parts, timed = [], False
    for status, name in names.items():
        own = periods[periods["Status"].eq(status)]
        if status in set(lost["Status"]):
            parts.append(f"{name} (number and duration unknown)")
        elif any(_overlap(own, *gap).any() for gap in _spans(lost)):
            parts.append(f"{name} × {len(own)} (duration unknown)")
        else:
            # The session clock can stop under a red flag.
            length = (own["End"] - own["Time"]).sum()
            time = "" if status == "RedFlag" else f" ({_length(length)})"
            timed |= bool(time)
            parts.append(f"{name} × {len(own)}{time}")
    note = ". Durations estimated from the crossings of the line" if timed else ""
    if len(lost):
        note += ". Some crossings under a neutralisation have no time"
    return ", ".join(parts) + note


def _untimed(laps: pd.DataFrame, periods: pd.DataFrame) -> pd.DataFrame:
    """The neutralised crossings without a time that no period of their kind explains.

    They happened between the two timed crossings of the car around them, in ``After``
    and ``Before``.
    """
    laps = laps.sort_values(["CarNumber", "LapNumber"], kind="stable")
    times = laps["Time"].groupby(laps["CarNumber"])
    table = pd.DataFrame(
        {
            "Status": laps["TrackStatus"].map(status_for_flag, na_action="ignore"),
            "After": times.ffill().fillna(pd.Timedelta(0)),
            "Before": times.bfill().fillna(laps["Time"].max()),
        }
    )
    table = table[laps["Time"].isna() & table["Status"].isin(_NEUTRALISATIONS)]
    seen = [
        _overlap(periods[periods["Status"].eq(status)], after, before).any()
        for status, after, before in table.itertuples(index=False, name=None)
    ]
    return table[~pd.Series(seen, index=table.index, dtype=bool)]


def _spans(lost: pd.DataFrame) -> list[tuple[pd.Timedelta, pd.Timedelta]]:
    return list(lost[["After", "Before"]].itertuples(index=False, name=None))


def _overlap(
    periods: pd.DataFrame, after: pd.Timedelta, before: pd.Timedelta
) -> pd.Series:
    return periods["Time"].le(before) & periods["End"].ge(after)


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
