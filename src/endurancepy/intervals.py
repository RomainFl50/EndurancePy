"""On-track intervals from recorded timing-line crossings."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

import pandas as pd

from endurancepy.core import _to_list
from endurancepy.exceptions import DataNotLoadedError
from endurancepy.strategy import _car_key, _empty, _typed_laps

if TYPE_CHECKING:
    from endurancepy.core import Laps, Session

__all__ = ["track_intervals"]

_LINES = {"Sector1SessionTime": "S1", "Sector2SessionTime": "S2", "Time": "Finish"}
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


def track_intervals(
    source: Laps | Session | pd.DataFrame,
    *,
    cars: str | int | Iterable[str | int] | None = None,
    pair: tuple[str | int, str | int] | None = None,
    in_class: bool = False,
) -> pd.DataFrame:
    """Measure the interval to the car immediately ahead at each timing line.

    Return one row per comparison in session time order. At each line, the
    previous recorded crossing defines 'ahead', regardless of race position.
    Skip the first crossing and consecutive crossings by the same car (no
    intervening evidence of another car). Lap 1 counts, with no synthetic
    start or lap 0. Ties give zero interval, ordered by numeric car number
    then text. The order can change between timing lines.

    ``cars`` selects the following car(s) *after* finding neighbours.
    ``pair=(a, b)`` restricts the field to those two cars *before* matching,
    in either order. ``in_class=True`` compares only cars of the same known
    class. Car numbers match exactly, including leading zeros.

    ``Line`` is S1, S2 or Finish. ``Time`` is the car's crossing time there
    (Sector1SessionTime, Sector2SessionTime or Time respectively). Missing
    times omit only that crossing, so an unrecorded car may be skipped.
    ``Interval`` is Time minus the crossing time of CarAhead. ``LapDifference``
    is LapAhead minus LapNumber. Positive means CarAhead is on a higher
    numbered lap, negative a lower one and zero the same lap.

    ``PitCrossing`` and ``AheadPitCrossing`` flag recorded finish-line
    crossings in the pits (PitInTime present) for each side. They remain in
    the order. False means no such marker, including at the sector lines.
    """
    try:
        laps = _typed_laps(
            source,
            required=("CarNumber", "LapNumber"),
            optional=("Class", "PitInTime", *_LINES),
        )
    except DataNotLoadedError:
        return _empty(_INTERVAL_DTYPES)
    if laps is None:
        return _empty(_INTERVAL_DTYPES)

    lap = laps["LapNumber"]
    laps = laps[(lap > 0) & (lap % 1 == 0)]
    if in_class:
        laps = laps.dropna(subset=["Class"])
    if pair is not None:
        laps = laps[laps["CarNumber"].isin([str(car) for car in pair])]
    if laps.empty:
        return _empty(_INTERVAL_DTYPES)

    # Stack only the three independent clocks. Sector3SessionTime repeats Time.
    crossings = []
    for column, line in _LINES.items():
        timed = laps.dropna(subset=[column])
        crossings.append(
            timed[["CarNumber", "Class", "LapNumber"]].assign(
                Line=line,
                Time=timed[column],
                PitCrossing=timed["PitInTime"].notna() & (line == "Finish"),
            )
        )
    rows = pd.concat(crossings, ignore_index=True)
    order = sorted(rows["CarNumber"].unique(), key=_car_key)
    rows["_Rank"] = rows["CarNumber"].map({car: i for i, car in enumerate(order)})
    rows = rows.sort_values(["Time", "_Rank"])
    keys = ["Line", "Class"] if in_class else ["Line"]
    ahead = rows.groupby(keys, sort=False)[
        ["CarNumber", "LapNumber", "Time", "PitCrossing"]
    ].shift()
    keep = rows["CarNumber"].ne(ahead["CarNumber"])
    if cars is not None:
        keep &= rows["CarNumber"].isin([str(car) for car in _to_list(cars)])
    if not keep.any():
        return _empty(_INTERVAL_DTYPES)

    result = rows.loc[keep].assign(
        CarAhead=ahead["CarNumber"],
        LapAhead=ahead["LapNumber"],
        Interval=rows["Time"] - ahead["Time"],
        LapDifference=ahead["LapNumber"] - rows["LapNumber"],
        AheadPitCrossing=ahead["PitCrossing"],
    )
    return (
        result[list(_INTERVAL_DTYPES)].astype(_INTERVAL_DTYPES).reset_index(drop=True)
    )
