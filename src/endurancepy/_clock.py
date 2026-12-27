"""Corrections for pauses and resets of the session clock."""

from __future__ import annotations

from itertools import combinations
from typing import Any

import pandas as pd

from endurancepy.logger import LOGGER

CLOCK_TOLERANCE = pd.Timedelta(seconds=1)
_DAY = pd.Timedelta(days=1)
_ZERO = pd.Timedelta(0)
#: Longer session or lap times are errors, and could overflow.
_LONGEST = pd.Timedelta(days=30)
#: A larger lap number or time of day is an error, and could overflow.
_LARGEST = 1_000_000
#: In nanoseconds, just below what a duration can hold.
_LARGEST_DURATION = 9e18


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


def ordering_times(laps: pd.DataFrame, used: pd.Series) -> tuple[pd.Series, bool]:
    """Times that put the crossings in their real order, and whether it is certain.

    They are the session times, plus what the session clock had lost by then. It is
    all or nothing: if the time of day at the line does not prove the loss of each
    ``used`` crossing, all keep their session time, as a partial correction can be
    worse than none. The order is then doubtful if something shows a loss.
    """
    table = _clock_table(laps)
    timed = table[table["Time"] < _LONGEST]
    lost, doubtful = _lost(timed)
    needed = used.set_axis(range(len(laps))).reindex(timed.index)
    needed = needed.astype(bool)
    times = table["Time"].copy()
    if lost.nunique() > 1 and lost[needed].notna().all():
        real = timed["Time"] + lost
        if not (_goes_back(timed, real) or _contradicted(timed, lost)):
            times.update(real)
            doubtful = False
        else:
            doubtful = True
    doubtful |= _goes_back(timed, times.reindex(timed.index))
    return times.sort_index().set_axis(laps.index), not doubtful


def crossing_order(laps: pd.DataFrame) -> tuple[pd.Series, bool]:
    """Only rankable crossings can confirm or contradict a clock stoppage."""
    ranked = laps["CarNumber"].notna() & laps["LapNumber"].gt(0) & laps["Time"].notna()
    if not ranked.any():
        return laps["Time"].where(ranked), True
    seen = laps[ranked]
    order, certain = ordering_times(seen, pd.Series(True, index=seen.index))
    return order.reindex(laps.index), certain


def warn_if_order_uncertain(certain: bool) -> None:
    """Warn about the laps actually returned, including those from the cache."""
    if not certain:
        LOGGER.warning(
            "The session clock may have stopped. The laps do not establish the "
            "order of all crossings, so positions and gaps may be wrong around "
            "the stoppage."
        )


def real_order(laps: pd.DataFrame, source: Any) -> tuple[pd.Series, bool]:
    """Times that sort ``laps`` in their real order, and whether it is certain.

    ``laps`` come from ``source``: a session, its laps or a plain table. Some of the
    laps can prove less than all of them, so those of the session decide when they
    include these ones, unchanged. Another table can hold several sessions: a lap has
    to confirm each stoppage. A doubt is logged once per session.

    A row that is not a lap of a known car has its own time, or none if the clock
    stopped: nothing then tells its place.
    """
    crossings = _crossings(laps)
    session = getattr(source, "session", source)
    if isinstance(session, (pd.DataFrame, pd.Series)):
        session = None  # a plain table, whatever the names of its columns
    session = getattr(session, "_order_from", None) or session
    found = None
    if getattr(session, "_laps", None) is None:
        session = None
    else:
        found = _order_in_session(crossings, session)
    if found is None:
        order, certain = _order_of(crossings)
        if not _is_confirmed(crossings, order):
            order, certain = crossings["Time"], False
    else:
        order, certain = found
    if not certain and (
        session is None or (session._order_certain and not session._order_warned)
    ):
        warn_if_order_uncertain(certain)
        if session is not None:
            session._order_warned = True
    return order.set_axis(laps.index), certain


def _order_in_session(
    crossings: pd.DataFrame, session: Any
) -> tuple[pd.Series, bool] | None:
    """The order of ``crossings`` among the laps of a session, if it has them all.

    The order of the session is kept as long as its laps do not change.
    """
    whole = _crossings(session._laps)
    rows = _row_hashes(whole)
    state = rows.tobytes()
    if session._order is None or session._order[0] != state:
        order, certain = _order_of(whole)
        order = order.set_axis(rows)
        session._order = state, order[~order.index.duplicated()], certain
    _, order, certain = session._order
    found = order.index.get_indexer(pd.Index(_row_hashes(crossings)))
    if (found < 0).any():
        return None
    return pd.Series(order.array[found], index=crossings.index), certain


def _is_confirmed(crossings: pd.DataFrame, order: pd.Series) -> bool:
    """Whether a lap of a car goes through each stoppage, and lasted as long.

    Two sessions in one table also have clocks that differ, but no such lap.
    """
    if order.equals(crossings["Time"]):
        return True
    known = crossings["LapNumber"].gt(0) & crossings["CarNumber"].notna()
    known &= crossings["Time"].between(-_LONGEST, _LONGEST)
    laps = crossings[known].assign(Order=order[known])
    laps["Lost"] = laps["Order"] - laps["Time"]
    laps = laps.sort_values(["CarNumber", "LapNumber"], kind="stable")
    before = laps.groupby("CarNumber")[["LapNumber", "Order", "Lost"]].shift()
    lasted = (laps["LapTime"] - (laps["Order"] - before["Order"])).abs()
    through = laps["LapNumber"].eq(before["LapNumber"] + 1) & lasted.le(CLOCK_TOLERANCE)
    jumps = pd.DataFrame({"From": before["Lost"], "To": laps["Lost"]})[through]
    jumps = jumps.drop_duplicates()
    levels = laps["Lost"].drop_duplicates()
    # A lap can go through two stoppages: follow the laps from level to level.
    reached = levels.eq(levels.min())
    for _ in levels:
        known = levels[reached]
        linked = jumps[jumps["From"].isin(known) | jumps["To"].isin(known)]
        reached |= levels.isin(linked["From"]) | levels.isin(linked["To"])
    return bool(reached.all())


def _order_of(crossings: pd.DataFrame) -> tuple[pd.Series, bool]:
    time = crossings["Time"]
    usable = time.where(time.between(-_LONGEST, _LONGEST))
    order, certain = crossing_order(crossings.assign(Time=usable))
    moved = (order - usable).fillna(_ZERO).ne(_ZERO).any()
    return order.where(usable.notna(), time) if moved else time, certain


def _crossings(laps: pd.DataFrame) -> pd.DataFrame:
    """What tells the order of the laps, with a new index.

    What is not a number or a duration is missing: any table can be passed.
    """

    def column(name: str) -> pd.Series:
        index = pd.RangeIndex(len(laps))
        if name not in laps:
            return pd.Series(None, index=index, dtype="object")
        values = laps[name]
        if isinstance(values, pd.DataFrame):  # a repeated column
            values = values.iloc[:, 0]
        return values.set_axis(index)

    def number(name: str) -> pd.Series:
        values = column(name)
        if values.dtype.kind in "mM":
            return pd.Series(float("nan"), index=values.index)
        values = pd.to_numeric(values, errors="coerce").astype("float64")
        return values.where(values.abs() < _LARGEST)

    def duration(name: str) -> pd.Series:
        values = column(name)
        if values.dtype.kind == "f":  # nanoseconds
            values = values.astype("float64")
            values = values.where(values.abs() < _LARGEST_DURATION)
        if values.dtype.kind == "M":  # dates, or a column of NaT
            values = pd.Series(None, index=values.index, dtype="object")
        try:
            return pd.to_timedelta(values, errors="coerce").astype("timedelta64[ns]")
        except (TypeError, ValueError, OverflowError):  # because of some values only
            return pd.Series(
                [_duration_or_none(value) for value in values],
                index=values.index,
                dtype="timedelta64[ns]",
            )

    car, lap_time = column("CarNumber"), duration("LapTime")
    return pd.DataFrame(
        {
            "CarNumber": car.astype(str).astype("object").where(car.notna(), None),
            "LapNumber": number("LapNumber"),
            "Time": duration("Time"),
            "LapTime": lap_time.where(lap_time.between(-_LONGEST, _LONGEST)),
            "Hour": number("Hour"),
        }
    )


def _duration_or_none(value: Any) -> pd.Timedelta | None:
    try:
        duration = pd.to_timedelta(value, errors="coerce")
        return None if pd.isna(duration) else duration.as_unit("ns")
    except (TypeError, ValueError, OverflowError):
        return None


def _row_hashes(crossings: pd.DataFrame) -> Any:
    cars = crossings["CarNumber"]
    table = crossings.assign(CarNumber=cars.where(cars.notna(), ""))
    return pd.util.hash_pandas_object(table, index=False).to_numpy()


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
    """Lap time minus the time since the previous crossing of the car, or the start.

    Around zero for a lap that follows. After missing laps it can only be negative:
    those values are left out.
    """
    before = timed.assign(Time=times).groupby("Car")[["Lap", "Time"]].shift()
    follows = timed["Lap"].eq(before["Lap"].fillna(0) + 1)
    lap_time = timed["LapTime"].where(timed["LapTime"] < _LONGEST)
    gained = lap_time - (times - before["Time"].fillna(_ZERO))
    return gained.where(follows | (timed["Lap"].gt(0) & gained.ge(CLOCK_TOLERANCE)))


def _goes_back(timed: pd.DataFrame, times: pd.Series) -> bool:
    """Whether a car ends a lap before the previous one."""
    known = timed["Car"].ne("") & timed["Lap"].gt(0)
    return bool((times[known].groupby(timed["Car"]).diff() < _ZERO).any())


def _lost(timed: pd.DataFrame) -> tuple[pd.Series, bool]:
    """What the session clock had lost at each crossing, missing if it is not proven.

    Also whether some crossings without a proof hint at a loss.
    """
    car = timed["Car"]
    hour = timed["Hour"]
    if hour.dt.total_seconds().round(3).mod(60).fillna(0).eq(0).all():
        hour = hour.where(hour < _ZERO)  # none: missing, or only known to the minute
    # The difference between the two clocks is the same until one of them stops.
    shift = ((hour - timed["Time"]) % _DAY).dropna().sort_values()
    if len(shift):
        # Around the clock, the first level comes after the longest gap.
        gaps = shift.diff().fillna(shift.iloc[0] + _DAY - shift.iloc[-1])
        shift = ((shift - shift.iloc[gaps.argmax()]) % _DAY).sort_values()
    number = shift.diff().ge(CLOCK_TOLERANCE).cumsum()
    level = shift.groupby(number).transform("min")
    # A time of day can be wrong: it takes two cars to prove a level.
    cars = car.reindex(level.index).groupby(level).transform("nunique")
    proven = level[(cars > 1) | (car.nunique() == 1)]

    lost = proven.reindex(timed.index)
    previous, following = lost.groupby(car).ffill(), lost.groupby(car).bfill()
    lost = lost.fillna(previous.where(previous.eq(following)))
    alone = lost.isna() & level.reindex(timed.index).notna()
    longer = _gained(timed, timed["Time"]).ge(CLOCK_TOLERANCE)
    hint = alone | (lost.isna() & longer & (car.nunique() > 1))
    return lost, bool(hint.any() or (lost.nunique() > 1 and lost.isna().any()))


def _contradicted(timed: pd.DataFrame, lost: pd.Series) -> bool:
    """Whether a lap time puts a loss elsewhere, or the first level can be another."""
    levels = lost.dropna().drop_duplicates().sort_values()
    if levels.diff().max() >= _DAY / 4:
        return True
    gained = _gained(timed, timed["Time"] + lost)
    after_a_gap = timed["Lap"].groupby(timed["Car"]).diff().gt(1)
    return bool(gained[after_a_gap].notna().any()) or any(
        (gained.abs() - (high - low)).abs().lt(CLOCK_TOLERANCE).any()
        for low, high in combinations(levels, 2)
    )
