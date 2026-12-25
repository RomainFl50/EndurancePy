"""The top of a report: the race, its winners and the facts in short."""

from __future__ import annotations

import math

import pandas as pd

from endurancepy._types import is_unclassified
from endurancepy.events import Series
from endurancepy.plotting import get_class_color
from endurancepy.reporting import _page
from endurancepy.reporting._race import Race
from endurancepy.reporting._sections import _crew, _plural, _team, _text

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


def overline(race: Race) -> str:
    session = race.session
    name = "" if session.name.strip().lower() in ("race", "r") else f", {session.name}"
    return f"{_SERIES[session.series]} {session.year}{name} · Race report"


def title(race: Race) -> str:
    session = race.session
    return f"{heading(race)} {session.year} ({session.series.name}) – Race report"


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
    if not race.published or race.running:
        return ""
    items = []
    for klass in race.classes:
        color, first = get_class_color(klass.name), race.winner(klass)
        name = klass.name if klass.known else klass.name.lower()
        if first is not None:
            who = (_text(first["CarNumber"]), _team(first), _crew(first["Crew"]))
            items.append(_page.winner(name, color, *who))
        elif not klass.results.empty and (klass.known or len(race.classes) == 1):
            items.append(_page.no_winner(name, color))
    return f'<ul class="winners">{"".join(items)}</ul>\n' if items else ""


def _date(race: Race) -> str:
    start = race.session.start if len(race.laps) else pd.NaT
    if pd.isna(start):
        return f"{race.session.year}, day unknown"
    return f"{_page.day(start)}, started at {start:%H:%M} local time"


def _length(duration: pd.Timedelta) -> str:
    minutes = round(duration.total_seconds() / 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min" if hours else f"{minutes} min"


def _duration(race: Race) -> str:
    if race.laps.empty:
        longest = race.results["Time"].max()
        return "Unknown" if pd.isna(longest) else _length(longest)
    observed = race.session.observed_duration
    if pd.isna(observed):
        return "Unknown"
    text = f"{_length(observed)}, from the start to the last car over the line"
    return f"{text}, so far" if race.running else text


def _cars(race: Race) -> str:
    total = race.results["CarNumber"].nunique()
    text = _plural(total, "car")
    if any(klass.known for klass in race.classes):
        counts = [(c.results["CarNumber"].nunique(), c.name) for c in race.classes]
        text += ": " + ", ".join(f"{count} {name}" for count, name in counts if count)
    if race.published:
        out = int(is_unclassified(race.results["Status"]).sum())
        text += f". {out} not classified" if out else ""
    return text


def _neutralisations(race: Race) -> str:
    """How many periods of each kind, and how long, as seen at the finish line."""
    timeline = race.session.track_status if len(race.laps) else pd.DataFrame()
    if timeline.empty:
        reason = "the source has no flags" if len(race.laps) else "there are no laps"
        return f"Neutralisations unknown: {reason}"
    end = race.laps["Time"].max()
    lengths = timeline["Time"].shift(-1).fillna(end) - timeline["Time"]
    parts = []
    for status, name in _NEUTRALISATIONS.items():
        periods = lengths[timeline["Status"].eq(status)]
        if len(periods):
            # The session clock can stop under a red flag.
            time = "" if status == "RedFlag" else f" ({_length(periods.sum())})"
            parts.append(f"{name} × {len(periods)}{time}")
    if parts:
        return ", ".join(parts)
    missing = int(race.laps["TrackStatus"].isna().sum())
    gap = f", but {missing} laps have no flag" if missing else ""
    return f"None recorded{gap}"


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
