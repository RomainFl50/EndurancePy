"""Calendar dates from the two clocks of an Analysis file.

``ELAPSED`` counts from the start of the session. It can stop during a red flag:
at Spa in 2024 it lost almost two hours, and restarted 87 seconds behind the last
crossing. ``HOUR`` is the time of day at
the line. It never stops, but has no date. Together they place a crossing on the
calendar: ``HOUR`` gives the instant and ``ELAPSED`` the day, whatever the length
of the lap and the number of missing laps.

Files up to 2015 give ``HOUR`` to the minute only (``"15:01"``).
"""

from __future__ import annotations

import datetime as dt
import re

import pandas as pd

from endurancepy.alkamel.timeparse import _durations

_DAY = pd.Timedelta(days=1)
_HOUR = pd.Timedelta(hours=1)
_MINUTE = pd.Timedelta(minutes=1)
_ZERO = pd.Timedelta(0)

_MINUTE_CLOCK_RE = re.compile(r"\d{1,2}:\d{2}")
#: Crossings that give the start of the session clock: enough to outvote a wrong
#: value, too few to include a red flag.
_FIRST_CROSSINGS = 10


def parse_clock(values: pd.Series) -> pd.Series:
    """Parse ``HOUR``, where ``"15:01"`` means hours and minutes."""
    text = values.astype("string").fillna("").str.strip()
    minutes = text.str.fullmatch(_MINUTE_CLOCK_RE.pattern).astype(bool)
    return _durations(text.where(~minutes, text + ":00"))


def approximate_start(date: str | dt.date | None) -> pd.Timestamp | None:
    """Validate a date given by the caller; the real start is within 12 hours.

    A date without a time of day means that whole calendar day, hence its noon.
    """
    if date is None or date is pd.NaT:
        return None
    if isinstance(date, str):
        try:
            date = dt.datetime.fromisoformat(date.strip())
        except ValueError:
            raise ValueError(
                f"Invalid date {date!r}: expected 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM'."
            ) from None
    elif not isinstance(date, dt.date):
        raise TypeError(f"date must be a string or a date, got {date!r}")
    start = pd.Timestamp(date).as_unit("ns")
    if start.tzinfo is not None:
        raise ValueError(
            "date must not have a time zone: the archives give local times."
        )
    return start + _DAY / 2 if start == start.normalize() else start


def _clock_at_zero(hour: pd.Series, time: pd.Series) -> tuple[pd.Timedelta, pd.Series]:
    """Time of day when the session clock started, and its stoppages so far.

    ``hour`` and ``time`` are the time of day and the session clock at the line.
    Stoppages are missing where either is.
    """
    offset = (hour % _DAY - time % _DAY) % _DAY
    known = offset[time.sort_values(kind="stable").index].dropna()
    if known.empty:
        return pd.NaT, offset
    origin = known.iloc[0]
    first = (known.iloc[:_FIRST_CROSSINGS] - origin + _DAY / 2) % _DAY - _DAY / 2
    to_the_minute = bool((hour.dropna() % _MINUTE == _ZERO).all())
    # Minutes are cut off, not rounded: the latest offset is the closest one.
    zero = (origin + (first.max() if to_the_minute else first.mode().iloc[0])) % _DAY
    # The session clock never runs ahead; the hour only absorbs small errors.
    stopped = (offset - zero + _HOUR) % _DAY - _HOUR
    if to_the_minute:
        stopped = stopped.mask(stopped.abs() < _MINUTE, _ZERO)
    return zero, stopped


def lap_start_dates(
    hour: pd.Series, time: pd.Series, lap_time: pd.Series, near: pd.Timestamp
) -> pd.Series:
    """Date and time at which each lap started, without a time zone.

    ``near`` is within 12 hours of the start of the session. A lap without a time
    of day, session time or lap time has no date.
    """
    zero, stopped = _clock_at_zero(hour, time)
    if zero is pd.NaT:
        return pd.Series(pd.NaT, index=time.index, dtype="datetime64[ns]")
    ahead = (zero - (near - near.normalize()) + _DAY / 2) % _DAY - _DAY / 2
    start = near + ahead
    # An absurd session time must not overflow.
    time = time.where(time < pd.Timestamp.max - start - 2 * _DAY)
    return start + (time + stopped) - lap_time


def _clocks(laps: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Stoppages and session clock of parsed laps, by session time."""
    # Decimal hours are exact to a few nanoseconds; the source has milliseconds.
    hour = pd.to_timedelta((laps["Hour"] * 3.6e9).round(), unit="us")
    return _clock_at_zero(hour, laps["Time"])[1], laps["Time"]


def session_start(laps: pd.DataFrame) -> pd.Timestamp:
    """When the session clock started; ``NaT`` if the laps have no dates."""
    stopped, time = _clocks(laps)
    starts = (laps["LapStartDate"] + laps["LapTime"] - (time + stopped)).dropna()
    return pd.NaT if starts.empty else starts.iloc[0]


def observed_duration(laps: pd.DataFrame) -> pd.Timedelta:
    """Real time from the start of the session clock to the last crossing.

    That crossing may not have the highest session time: the clock can be set back
    after a red flag.
    """
    stopped, time = _clocks(laps)
    # Several crossings share a real stoppage. A lone one is a wrong time of day.
    ordered = stopped.sort_values()
    shared = (ordered.diff() <= _MINUTE) | (ordered.diff(-1) >= -_MINUTE)
    order = time.dropna().sort_values(kind="stable").index
    known = stopped.where(shared)[order].ffill().fillna(_ZERO)
    return (time[order] + known).max()
