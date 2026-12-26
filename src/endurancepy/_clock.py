"""Corrections for pauses and resets of the session clock."""

from __future__ import annotations

import pandas as pd

CLOCK_TOLERANCE = pd.Timedelta(seconds=1)
_DAY = pd.Timedelta(days=1)
_ZERO = pd.Timedelta(0)


def cumulative_offset(car: pd.Series, gap: pd.Series) -> pd.Series:
    """Accumulate LapTime minus elapsed time only when it exceeds one second."""
    lost = gap.where(gap > CLOCK_TOLERANCE, pd.Timedelta(0))
    return lost.groupby(car, sort=False).cumsum()


def crossing_offsets(laps: pd.DataFrame, *, include_opening: bool) -> pd.Series:
    """Offsets for consecutive finishes in lap order, optionally from session zero."""
    car = laps["CarNumber"]
    previous = laps.groupby(car, sort=False)[["LapNumber", "Time"]].shift()
    elapsed = laps["Time"] - previous["Time"]
    if include_opening:
        # Only lap 1 can be timed without a previous finish.
        consecutive = laps["LapNumber"].eq(previous["LapNumber"] + 1)
        opening = laps["LapNumber"].eq(1) & previous["LapNumber"].isna()
        elapsed = elapsed.where(consecutive).mask(opening, laps["Time"])
        gap = laps["LapTime"] - elapsed
    else:
        consecutive = (laps["LapNumber"] - previous["LapNumber"]).eq(1)
        gap = (laps["LapTime"] - elapsed).where(consecutive)
    return cumulative_offset(car, gap)


def ordering_times(laps: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Times that put the crossings in their real order, and which ones are certain.

    They are the session times, plus what the session clock had lost by then. The time
    of day at the line tells it for each crossing. Files without it, or that give it
    to the minute, only have the lap times: a loss then needs a second proof. Only
    ``Time`` is required. Without a loss, the times are the session times.
    """
    table = _clock_table(laps)
    timed = table[table["Time"].notna()]
    seconds = timed["Hour"].dt.total_seconds().dropna()
    precise = seconds.round(3).mod(60).ne(0).any()
    lost, certain = (_lost_by_hour if precise else _lost_by_lap_time)(timed)
    times = timed["Time"] + lost
    # A car cannot go back in time: something is wrong or missing.
    known = timed["Car"].ne("") & timed["Lap"].gt(0)
    back = times[known].groupby(timed["Car"]).diff() < _ZERO
    wrong = timed["Car"].isin(timed.loc[back.index[back], "Car"])
    certain = (certain & ~wrong).reindex(table.index, fill_value=False)
    return (
        times.reindex(table.index).sort_index().set_axis(laps.index),
        certain.sort_index().set_axis(laps.index),
    )


def _clock_table(laps: pd.DataFrame) -> pd.DataFrame:
    """What the laps say of the clock, by car and lap, with a new index."""

    def column(name: str) -> pd.Series:
        if name not in laps:
            return pd.Series(None, index=range(len(laps)), dtype="object")
        values = pd.Series(laps[name].array).astype("object")
        return values.where(values.notna(), None)

    def duration(values: pd.Series) -> pd.Series:
        return pd.to_timedelta(values).astype("timedelta64[ns]")

    hour = pd.to_numeric(column("Hour")).astype("float64")
    table = pd.DataFrame(
        {
            "Car": column("CarNumber").fillna("").astype(str),
            "Lap": pd.to_numeric(column("LapNumber")).astype("float64"),
            "Time": duration(column("Time")),
            "LapTime": duration(column("LapTime")),
            "Hour": duration((hour * 3_600_000).round() * 1_000_000),
        }
    )
    return table.sort_values(["Car", "Lap"], kind="stable")


def _gained(timed: pd.DataFrame, times: pd.Series) -> pd.Series:
    """Lap time minus the time since the previous lap; missing if not consecutive."""
    car = timed["Car"]
    follows = timed["Lap"].groupby(car).diff().eq(1)
    return (timed["LapTime"] - times.groupby(car).diff()).where(follows)


def _lost_by_hour(timed: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """The difference between the two clocks is the same until one of them stops."""
    car = timed["Car"]
    shift = ((timed["Hour"] - timed["Time"]) % _DAY).dropna().sort_values()
    # Around the clock, the first level comes after the longest gap.
    gaps = shift.diff().fillna(shift.iloc[0] + _DAY - shift.iloc[-1])
    shift = ((shift - shift.iloc[gaps.argmax()]) % _DAY).sort_values()
    level = shift.groupby(shift.diff().ge(CLOCK_TOLERANCE).cumsum()).transform("min")
    lost = level.reindex(timed.index)

    # The lap times deny a time of day on both sides, or on one if it is the only one
    # of its level.
    before = _gained(timed, timed["Time"] + lost)
    after = before.groupby(car).shift(-1)
    wrong_before, wrong_after = (
        side.abs().ge(CLOCK_TOLERANCE) for side in (before, after)
    )
    both = wrong_before & wrong_after & (before + after).abs().lt(CLOCK_TOLERANCE)
    alone = ~lost.duplicated(keep=False) & (level.nunique() > 1)
    lost = lost.mask(both | (alone & (wrong_before | wrong_after)))

    # A lap without a time of day has the level of a known lap that its lap times
    # reach without a loss, or that of the known laps around it.
    known = lost.notna()
    previous, following = lost.groupby(car).ffill(), lost.groupby(car).bfill()
    broken = ~_gained(timed, timed["Time"]).abs().lt(CLOCK_TOLERANCE)
    since = (broken & ~known).groupby([car, known.groupby(car).cumsum()]).cummax()
    ahead = broken.groupby(car).shift(-1, fill_value=True) & ~known
    ahead, back = ahead[::-1], known[::-1]
    until = ahead.groupby([car[::-1], back.groupby(car[::-1]).cumsum()]).cummax()
    from_previous = previous.notna() & ~since
    from_following = following.notna() & ~until.reindex(timed.index)
    filled = previous.where(from_previous | ~from_following, following)
    certain = from_previous | from_following | previous.eq(following)

    # A new level needs a lap time that agrees, if there is one. A lap time that
    # holds a known loss needs a new level.
    denied = _gained(timed, timed["Time"] + filled).abs()
    change = filled.groupby(car).diff().abs().ge(CLOCK_TOLERANCE)
    for loss in level.drop_duplicates().sort_values().diff().dropna():
        change |= (denied - loss).abs().lt(CLOCK_TOLERANCE)
    # The time of day does not tell a long stop from the rest of the day.
    clear = filled.max() - filled.min() < _DAY / 4
    certain &= clear & ~(change & denied.ge(CLOCK_TOLERANCE))
    return filled.fillna(following).fillna(_ZERO), certain


def _lost_by_lap_time(timed: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """A lap longer than the session time it took, for two cars or back in time."""
    car = timed["Car"]
    gained = _gained(timed, timed["Time"])
    gap = gained[gained >= CLOCK_TOLERANCE].sort_values()
    end = timed["Time"].reindex(gap.index)
    start = timed["Time"].groupby(car).shift().reindex(gap.index)
    who = car.reindex(gap.index)
    proven = end < start
    for step in (1, -1):
        near = gap.diff(step).abs() < CLOCK_TOLERANCE
        # Both laps hold the same stoppage: the clock lost at least what it went back.
        latest = start.where(start > start.shift(step), start.shift(step))
        earliest = end.where(end < end.shift(step), end.shift(step))
        proven |= near & who.ne(who.shift(step)) & (latest - earliest <= gap)
    lost = gap[proven].reindex(timed.index).fillna(_ZERO).groupby(car).cumsum()

    # One car alone can be right or wrong. After a missing lap, or lap time, what was
    # lost meanwhile is unknown.
    doubtful = timed.index.isin(gap.index[~proven]) & (car.nunique() > 1)
    if proven.any():
        doubtful |= gained.isna() & timed["Lap"].ne(1)
    return lost, ~pd.Series(doubtful, index=timed.index).groupby(car).cummax()
