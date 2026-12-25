"""On-track intervals from recorded timing-line crossings."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from numbers import Integral
from typing import TYPE_CHECKING

import pandas as pd

from endurancepy.core import _to_list
from endurancepy.strategy import _car_key, _empty, _typed_laps

if TYPE_CHECKING:
    from endurancepy.core import Laps, Session

__all__ = ["track_intervals"]

_LINES = {"Sector1SessionTime": "S1", "Sector2SessionTime": "S2", "Time": "Finish"}
_CLOCK_TOLERANCE = pd.Timedelta(seconds=1)
_INTERVAL_DTYPES = {
    "CarNumber": "string",
    "Class": "string",
    "LapNumber": "Int64",
    "Line": "string",
    "Time": "timedelta64[ns]",
    "CarAhead": "string",
    "LapAhead": "Int64",
    "Interval": "timedelta64[ns]",
    "LapDifference": "Int64",
    "PitCrossing": "boolean",
    "AheadPitCrossing": "boolean",
}


def _clock_offset(laps: pd.DataFrame) -> pd.Series:
    """Accumulate each car's time lost to pauses or resets of the session clock."""
    previous = laps.groupby("CarNumber", sort=False)[["LapNumber", "Time"]].shift()
    adjacent = laps["LapNumber"].eq(previous["LapNumber"] + 1)
    elapsed = (laps["Time"] - previous["Time"]).where(adjacent)
    # Only lap 1 has a known starting point without a previous finish.
    opening = laps["LapNumber"].eq(1) & previous["LapNumber"].isna()
    elapsed = elapsed.mask(opening, laps["Time"])
    lost = laps["LapTime"] - elapsed
    lost = lost.where(lost > _CLOCK_TOLERANCE, pd.Timedelta(0))
    return lost.groupby(laps["CarNumber"], sort=False).cumsum()


def _crossings(laps: pd.DataFrame) -> pd.DataFrame:
    """Keep the original timestamp alongside the clock used to order crossings."""
    offset = _clock_offset(laps)
    crossings = []
    for column, line in _LINES.items():
        timed = laps.dropna(subset=[column])
        # Both sector timestamps are derived backwards from the finish. The
        # durations already subtract any stoppage in a later sector, so the
        # current lap's full offset applies to all three timestamps.
        crossings.append(
            timed[["CarNumber", "Class", "LapNumber"]].assign(
                Line=line,
                Time=timed[column],
                _Clock=timed[column] + offset.loc[timed.index],
                PitCrossing=timed["PitInTime"].notna() & (line == "Finish"),
            )
        )
    return pd.concat(crossings, ignore_index=True)


def track_intervals(
    source: Laps | Session | pd.DataFrame,
    *,
    cars: str | int | Iterable[str | int] | None = None,
    pair: Collection[str | int] | None = None,
    in_class: bool = False,
) -> pd.DataFrame:
    """Measure the interval to the car immediately ahead at each timing line.

    Return one row per comparison in corrected clock order. At each line, the
    previous recorded crossing defines 'ahead', regardless of race position.
    Skip the first crossing and consecutive crossings by the same car (no
    intervening evidence of another car). Lap 1 counts, with no synthetic
    start or lap 0. Ties give zero interval, ordered by numeric car number
    then text. The order can change between timing lines.

    ``CarNumber`` and ``Class`` describe the following car, even when
    ``in_class=False``. ``cars`` selects followers *after* finding neighbours.
    ``pair=(a, b)`` restricts the field to those two cars *before* matching,
    in either order. ``in_class=True`` compares only cars of the same known
    class. Car numbers match exactly, including leading zeros. Pass a
    collection of two distinct car numbers for ``pair`` or it raises
    ValueError. An unloaded Session raises DataNotLoadedError.

    ``Line`` is S1, S2 or Finish. ``Time`` preserves the source session time
    (Sector1SessionTime, Sector2SessionTime or Time respectively) for joining
    back to the laps. Missing times omit only that crossing. ``LapDifference``
    is LapAhead minus LapNumber. Positive means CarAhead is on a higher
    numbered lap, negative a lower one and zero the same lap.

    Ordering and ``Interval`` use a corrected clock. For each car, when
    LapTime exceeds the elapsed time between consecutive finishes by more
    than one second, the excess is added to all timestamps on that lap and
    subsequent laps. Lap 1 uses session time zero as its start. An interval
    spanning a stoppage includes it. A missing lap or lap time at the
    stoppage can hide the clock shift and affect later comparisons.

    ``PitCrossing`` and ``AheadPitCrossing`` flag recorded finish-line
    crossings in the pits (PitInTime present) for each side. They remain in
    the order. False means no such marker, including at the sector lines.
    """
    if pair is not None and (
        isinstance(pair, (str, bytes, bytearray))
        or not isinstance(pair, Collection)
        or len(pair) != 2
        or not all(isinstance(car, (str, Integral)) for car in pair)
        or len(set(map(str, pair))) != 2
    ):
        raise ValueError("pair must contain two distinct car numbers")

    laps = _typed_laps(
        source,
        required=("CarNumber", "LapNumber"),
        optional=("Class", "PitInTime", "LapTime", *_LINES),
    )
    if laps is None:
        return _empty(_INTERVAL_DTYPES)

    lap = laps["LapNumber"]
    laps = laps[(lap > 0) & (lap % 1 == 0)]
    if pair is not None:
        laps = laps[laps["CarNumber"].isin([str(car) for car in pair])]
    if laps.empty:
        return _empty(_INTERVAL_DTYPES)

    rows = _crossings(laps)
    if in_class:
        rows = rows.dropna(subset=["Class"])
    order = sorted(rows["CarNumber"].unique(), key=_car_key)
    rows["_Rank"] = rows["CarNumber"].map({car: i for i, car in enumerate(order)})
    rows = rows.sort_values(["_Clock", "_Rank"])
    keys = ["Line", "Class"] if in_class else ["Line"]
    ahead = rows.groupby(keys, sort=False)[
        ["CarNumber", "LapNumber", "_Clock", "PitCrossing"]
    ].shift()
    keep = rows["CarNumber"].ne(ahead["CarNumber"])
    if cars is not None:
        keep &= rows["CarNumber"].isin([str(car) for car in _to_list(cars)])
    if not keep.any():
        return _empty(_INTERVAL_DTYPES)

    result = rows.loc[keep].assign(
        CarAhead=ahead["CarNumber"],
        LapAhead=ahead["LapNumber"],
        Interval=rows["_Clock"] - ahead["_Clock"],
        LapDifference=ahead["LapNumber"] - rows["LapNumber"],
        AheadPitCrossing=ahead["PitCrossing"],
    )
    return (
        result[list(_INTERVAL_DTYPES)].astype(_INTERVAL_DTYPES).reset_index(drop=True)
    )
