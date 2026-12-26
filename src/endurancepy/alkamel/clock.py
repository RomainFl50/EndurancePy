"""Calendar dates from the clocks of an Analysis file.

``ELAPSED`` counts from the start of the session, but can stop during a red flag:
at Spa in 2024 it lost almost two hours, and restarted 87 seconds behind the last
crossing. ``LAP_TIME`` keeps running, so on consecutive laps of a car it gives each
stoppage. ``HOUR``, the time of day at the line, tells when the session started. It
also confirms the lap times, and replaces them where laps are missing.

Files up to 2015 give ``HOUR`` to the minute only (``"15:01"``).
"""

from __future__ import annotations

import datetime as dt
from typing import NamedTuple

import numpy as np
import pandas as pd

from endurancepy.alkamel.timeparse import _durations

_DAY = pd.Timedelta(days=1)
_MINUTE = pd.Timedelta(minutes=1)
_SECOND = pd.Timedelta(seconds=1)
_ZERO = pd.Timedelta(0)
#: Longer session or lap times are errors, and could overflow.
_LONGEST = pd.Timedelta(days=30)
#: What tells the real time of a crossing, besides its session time.
_CLOCK_COLUMNS = {
    "CarNumber": "string",
    "LapNumber": "float64",
    "LapTime": "timedelta64[ns]",
    "Hour": "float64",
}


class SessionClock(NamedTuple):
    """Start and real duration of a session, ``NaT`` when unknown."""

    start: pd.Timestamp = pd.NaT
    observed_duration: pd.Timedelta = pd.NaT


def parse_clock(values: pd.Series) -> tuple[pd.Series, pd.Timedelta]:
    """Parse ``HOUR`` and return it with its precision.

    ``"15:01"`` means hours and minutes. ``"24:01:00"`` is just after midnight.
    Anything else than a time of day is missing.
    """
    text = values.astype("string").fillna("").str.strip()
    minutes = text.str.fullmatch(r"\d{1,2}:\d{2}").astype(bool)
    full = text.str.fullmatch(r"\d{1,2}:\d{2}:\d{2}([.,]\d+)?").astype(bool)
    clock = _durations(text.where(~minutes, text + ":00")).where(minutes | full)
    clock = clock.where(clock < _DAY + pd.Timedelta(hours=1)) % _DAY
    return clock, _MINUTE if minutes.any() else _SECOND


def approximate_start(date: str | dt.date | None) -> pd.Timestamp | None:
    """Validate a date given by the caller; the real start is within 12 hours.

    A date without a time of day means that whole calendar day, hence its noon. A
    ``datetime`` at 00:00 is refused, as pandas gives one for a plain day. A string
    with a time says midnight without ambiguity.
    """
    if date is None or date is pd.NaT:
        return None
    given = date
    if isinstance(date, str):
        date = _parse_date(date.strip())
    elif not isinstance(date, dt.date):
        raise TypeError(f"date must be a string or a date, got {date!r}")
    start = pd.Timestamp(date).as_unit("ns")
    if start.tzinfo is not None:
        raise ValueError(
            "date must not have a time zone: the archives give local times."
        )
    if isinstance(given, dt.datetime) and start == start.normalize():
        day = f"{start:%Y-%m-%d}"
        raise ValueError(
            f"Ambiguous date at 00:00. For the whole day, pass date.date() or "
            f"'{day}'. For a start at midnight, pass '{day} 00:00'."
        )
    return start if isinstance(date, dt.datetime) else start + _DAY / 2


def _parse_date(text: str) -> dt.date:
    for kind in (dt.date, dt.datetime):
        try:
            return kind.fromisoformat(text)
        except ValueError:
            continue
    raise ValueError(
        f"Invalid date {text!r}: expected 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM'."
    )


def date_laps(
    laps: pd.DataFrame,
    hour: pd.Series,
    precision: pd.Timedelta,
    near: pd.Timestamp | None,
) -> tuple[pd.Series, SessionClock]:
    """Start of each lap and of the session, without a time zone.

    ``laps`` are sorted by car and lap; ``hour`` and ``precision`` come from
    :func:`parse_clock`, and ``near`` is within 12 hours of the start. A lap without
    a time of day, session time or lap time has no date.
    """
    lap_time = laps["LapTime"].where(laps["LapTime"] < _LONGEST)
    real, zero, _ = _real_times(laps, hour, precision)

    if near is None or zero is pd.NaT:
        dates = pd.Series(pd.NaT, index=laps.index, dtype="datetime64[ns]")
        return dates, SessionClock(observed_duration=real.max())
    start = near + _signed(zero - (near - near.normalize()))
    dates = (start + real - lap_time).where(hour.notna())
    return dates, SessionClock(start, real.max())


def _real_times(
    laps: pd.DataFrame, hour: pd.Series, precision: pd.Timedelta
) -> tuple[pd.Series, pd.Timedelta, pd.Series]:
    """Real time of each crossing since the start, and the time of day at the start.

    The last value tells which crossings have a known place after a stoppage. The
    arguments are those of :func:`date_laps`.
    """
    car = laps["CarNumber"].fillna("")
    time = laps["Time"].where(laps["Time"] < _LONGEST)
    lap_time = laps["LapTime"].where(laps["LapTime"] < _LONGEST)

    # What the session clock lost on each lap that follows a previous one.
    before = pd.DataFrame({"Time": time, "Hour": hour, "Lap": laps["LapNumber"]})
    before = before.groupby(car).shift()
    follows = laps["LapNumber"].eq(before["Lap"] + 1)
    lost = lap_time - (time - before["Time"])
    # A lap time that the time of day contradicts proves nothing.
    error = _signed(hour - before["Hour"] - lap_time).abs()
    linked = follows & lost.notna() & ~(error >= precision)
    stopped = lost.where(linked & (lost.abs() >= _SECOND), _ZERO).groupby(car).cumsum()

    shift = (hour - time) % _DAY
    offset = (shift - stopped) % _DAY
    shared = _agreeing(offset, offset, precision) > 1  # itself and another
    # Best evidence first: two laps of a car, two crossings, or a single one.
    evidence = (linked & (error < precision), shared, offset.notna())
    known = next((rows for rows in evidence if rows.any()), shared)
    zero = _earliest(offset[known], precision)
    # Where a link is broken, the time of day shows what was lost. It must agree
    # with the start or with a stoppage known from other laps, of any car.
    reliable = _agreeing(shift, shift[known], precision) > 0
    chain = (~linked).groupby(car).cumsum()
    unseen = _signed(offset - zero).where(reliable).dt.total_seconds()
    unseen = unseen.groupby([car, chain]).transform("median").groupby(car).ffill()
    unseen = unseen.where(unseen.abs() >= precision.total_seconds(), 0)
    real = time + stopped + pd.to_timedelta((unseen * 1e6).round(), unit="us")
    # Without a link to lap 1 or a time of day, a chain of laps can be anywhere.
    opening = laps["LapNumber"].eq(1) | reliable
    placed = opening.groupby([car, chain]).transform("any")
    return real, zero, placed


def real_times(laps: pd.DataFrame) -> tuple[pd.Series, bool]:
    """Real time of each crossing of parsed laps, and whether their order is certain.

    No date is needed. A crossing whose real time is unknown keeps its session time.
    Times that already are real ones do not change.
    """
    table = pd.DataFrame({"Time": laps["Time"]}).reset_index(drop=True)
    for name, dtype in _CLOCK_COLUMNS.items():
        known = laps[name].array if name in laps else None
        table[name] = pd.Series(known, index=table.index, dtype=dtype)
    table = table.sort_values(["CarNumber", "LapNumber"], kind="stable")
    seconds = (table["Hour"] * 3600).round(3)
    hour = pd.to_timedelta(seconds, unit="s").astype("timedelta64[ns]")
    whole = seconds.notna().any() and seconds.dropna().mod(60).eq(0).all()
    real, _, placed = _real_times(table, hour, _MINUTE if whole else _SECOND)
    stopped = (real - table["Time"]).abs().ge(_SECOND).any()
    certain = not stopped or bool(placed[table["Time"].notna()].all())
    return real.fillna(table["Time"]).sort_index().set_axis(laps.index), certain


def _signed(difference: pd.Series | pd.Timedelta) -> pd.Series | pd.Timedelta:
    """The same difference between times of day, within 12 hours."""
    return (difference + _DAY / 2) % _DAY - _DAY / 2


def _nanoseconds(times: pd.Series) -> np.ndarray:
    return times.dropna().to_numpy("timedelta64[ns]").astype("int64")


def _agreeing(
    offset: pd.Series, others: pd.Series, precision: pd.Timedelta
) -> pd.Series:
    """How many of the other times of day are within the precision of each one."""
    ordered = np.sort(_nanoseconds(others))
    around = np.concatenate([ordered - _DAY.value, ordered, ordered + _DAY.value])
    values = _nanoseconds(offset)
    count = np.searchsorted(around, values + precision.value, side="left")
    count -= np.searchsorted(around, values - precision.value, side="right")
    return pd.Series(count, index=offset.dropna().index).reindex(
        offset.index, fill_value=0
    )


def _earliest(offset: pd.Series, precision: pd.Timedelta) -> pd.Timedelta:
    """Time of day at the start: the earliest offset, after the longest gap."""
    if offset.empty:
        return pd.NaT
    ordered = np.sort(_nanoseconds(offset))
    gaps = np.diff(ordered, prepend=ordered[-1:] - _DAY.value)  # around the clock
    first = ordered[gaps.argmax()]
    later = np.sort((ordered - first) % _DAY.value)
    later = later[later < 2 * precision.value]
    # The clock cuts off what is below its precision, so the start is the end of
    # the interval of that length with the most crossings.
    count = np.arange(1, len(later) + 1)
    count -= np.searchsorted(later, later - precision.value, side="right")
    return pd.Timedelta(int(first + later[count.argmax()])) % _DAY
