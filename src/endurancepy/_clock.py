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


def _elapsed(timed: pd.DataFrame, step: int) -> pd.Series:
    """Session time to the previous (1) or the next (-1) lap, if it is consecutive."""
    other = timed.groupby("Car")[["Lap", "Time"]].shift(step)
    return (timed["Time"] - other["Time"]).where(timed["Lap"] - other["Lap"] == step)


def _lost_by_hour(timed: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """The difference between the two clocks is the same until one of them stops."""
    shift = ((timed["Hour"] - timed["Time"]) % _DAY).dropna().sort_values()
    # Around the clock, the first level comes after the longest gap.
    first = shift.iloc[
        shift.diff().fillna(shift.iloc[0] + _DAY - shift.iloc[-1]).argmax()
    ]
    shift = ((shift - first) % _DAY).sort_values()
    level = shift.groupby(shift.diff().ge(CLOCK_TOLERANCE).cumsum()).transform("min")
    single = level.nunique() == 1
    lost = level.reindex(timed.index)

    # A time of day that no other one supports is wrong if the lap times deny it.
    after = (timed["LapTime"] - _elapsed(timed, 1)).abs()
    next_lap = timed.groupby("Car")["LapTime"].shift(-1)
    before = (next_lap + _elapsed(timed, -1)).abs()
    denied = after.lt(CLOCK_TOLERANCE) | before.lt(CLOCK_TOLERANCE)
    alone = ~lost.duplicated(keep=False)
    lost = lost.mask(alone & denied & (not single))

    previous = lost.groupby(timed["Car"]).ffill()
    following = lost.groupby(timed["Car"]).bfill()
    filled = previous.fillna(following)
    certain = filled.notna() & (previous.eq(following) | single)
    return filled.fillna(_ZERO), certain | single


def _lost_by_lap_time(timed: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """A lap longer than the session time it took, for two cars or back in time."""
    elapsed = _elapsed(timed, 1)
    gap = timed["LapTime"] - elapsed
    gap = gap[gap >= CLOCK_TOLERANCE].sort_values()
    car = timed["Car"].reindex(gap.index)
    shared = pd.Series(False, index=gap.index)
    for step in (1, -1):
        near = gap.diff(step).abs() < CLOCK_TOLERANCE
        shared |= near & car.ne(car.shift(step))
    shared |= elapsed.reindex(gap.index).lt(_ZERO)
    proven = gap[shared].reindex(timed.index).fillna(_ZERO)
    lost = proven.groupby(timed["Car"]).cumsum()

    # After a missing lap, or lap time, what was lost meanwhile is unknown.
    broken = timed["Lap"].ne(1) & (elapsed.isna() | timed["LapTime"].isna())
    # A single car can be right, unless another one ran on without any loss.
    odd = broken | timed.index.isin(gap.index)
    witnesses = timed.loc[~odd.groupby(timed["Car"]).transform("any"), "Time"]
    alone = timed.index.isin(gap.index[~shared]) & ~timed["Time"].le(witnesses.max())
    doubtful = alone & (timed["Car"].nunique() > 1)
    if shared.any():
        doubtful |= broken
    return lost, ~doubtful.groupby(timed["Car"]).cummax()
