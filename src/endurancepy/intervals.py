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


def _crossings(laps: pd.DataFrame) -> pd.DataFrame:
    """Stack recorded crossings, discarding unreliable derived sector times."""
    # A stoppage can count towards LapTime and sectors but not elapsed Time.
    # Only consecutive lap numbers give us a full lap to check against.
    previous = laps.groupby("CarNumber", sort=False)[["LapNumber", "Time"]].shift()
    adjacent = (laps["LapNumber"] - previous["LapNumber"]).eq(1)
    error = laps["Time"] - previous["Time"] - laps["LapTime"]
    mismatch = adjacent & (error.abs() > _CLOCK_TOLERANCE)

    crossings = []
    for column, line in _LINES.items():
        time = laps[column]
        valid = time.notna()
        if line != "Finish":
            valid &= ~(mismatch | (time < pd.Timedelta(0)) | (time <= previous["Time"]))
        timed = laps.loc[valid]
        crossings.append(
            timed[["CarNumber", "Class", "LapNumber", "Hour"]].assign(
                Line=line,
                Time=timed[column],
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

    Return one row per comparison in session time order. At each line, the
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

    ``Line`` is S1, S2 or Finish. ``Time`` is the car's crossing time there
    (Sector1SessionTime, Sector2SessionTime or Time respectively). Missing
    times omit only that crossing, so an unrecorded car may be skipped.
    ``Interval`` is Time minus the crossing time of CarAhead. ``LapDifference``
    is LapAhead minus LapNumber. Positive means CarAhead is on a higher
    numbered lap, negative a lower one and zero the same lap.

    Stoppages can make intervals unreliable. Omit negative sector times and
    those at or before the previous finish. Omit both sectors if elapsed time
    between consecutive laps differs from LapTime by more than one second.
    At Finish, omit comparisons where the time-of-day difference (Hour)
    disagrees with the interval by more than one second, allowing for midnight.
    Missing clock data can leave restart overlaps undetected.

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
        optional=("Class", "PitInTime", "LapTime", "Hour", *_LINES),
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
    rows = rows.sort_values(["Time", "_Rank"])
    keys = ["Line", "Class"] if in_class else ["Line"]
    ahead = rows.groupby(keys, sort=False)[
        ["CarNumber", "LapNumber", "Time", "Hour", "PitCrossing"]
    ].shift()
    keep = rows["CarNumber"].ne(ahead["CarNumber"])
    interval = rows["Time"] - ahead["Time"]
    # A restart can overlap earlier finish crossings in elapsed time. Reject
    # only the comparison across clocks, keeping each crossing in the order.
    finish = rows["Line"].eq("Finish")
    hours = (rows.loc[finish, "Hour"] - ahead.loc[finish, "Hour"]).dropna()
    wall = pd.to_timedelta(hours, unit="h").dt.round("ms")
    drift = wall - interval.loc[hours.index]
    drift = drift - drift.dt.round("D")  # Hour wraps at midnight
    keep.loc[drift.index[drift.abs() > _CLOCK_TOLERANCE]] = False
    if cars is not None:
        keep &= rows["CarNumber"].isin([str(car) for car in _to_list(cars)])
    if not keep.any():
        return _empty(_INTERVAL_DTYPES)

    result = rows.loc[keep].assign(
        CarAhead=ahead["CarNumber"],
        LapAhead=ahead["LapNumber"],
        Interval=interval,
        LapDifference=ahead["LapNumber"] - rows["LapNumber"],
        AheadPitCrossing=ahead["PitCrossing"],
    )
    return (
        result[list(_INTERVAL_DTYPES)].astype(_INTERVAL_DTYPES).reset_index(drop=True)
    )
