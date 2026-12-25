"""Per-car corrections for pauses and resets of the session clock."""

from __future__ import annotations

import pandas as pd

CLOCK_TOLERANCE = pd.Timedelta(seconds=1)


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
