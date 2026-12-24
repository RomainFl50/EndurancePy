"""Parser for the Al Kamel "Analysis" CSV (``23_Analysis*.CSV``) -> ``Laps``.

This is the primary data product: one row per car-lap, with lap/sector times,
average and top speed, a pit indicator, class/team/manufacturer, and the flag at
the finish line. From these raw fields a number of FastF1-style columns are
derived here:

* ``Stint`` (segment between pit stops) and ``PitInTime`` / ``PitOutTime``
* ``LapStartTime`` and the cumulative ``SectorNSessionTime`` columns
* ``Position`` and ``PositionInClass`` (reconstructed from line crossings)
* ``GapToLeader`` / ``GapToLeaderInClass`` (elapsed-time delta to the leader at
  equal lap count, overall and within the class)
* ``Hour`` (time of day, from the CSV ``HOUR`` column, in decimal hours)
* ``IsPersonalBest``, ``IsAccurate`` and ``DriverChange``

``LapStartDate`` needs the session's calendar date and is left empty here; it is
filled in a later step.

See ``docs/analyse_fastf1.md`` §14.4 for the verified CSV format.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from endurancepy._types import LAPS_COLUMNS, LAPS_COMPAT_COLUMNS
from endurancepy.alkamel.headers import _numeric, read_alkamel_csv
from endurancepy.alkamel.timeparse import _durations
from endurancepy.core import Laps

if TYPE_CHECKING:
    from endurancepy.core import Session

#: Tolerance for the "sum of sectors ≈ lap time" accuracy check.
_SECTOR_SUM_TOLERANCE = pd.Timedelta(seconds=0.5)


def read_analysis(
    source: bytes | str | os.PathLike[str], *, session: Session | None = None
) -> Laps:
    """Read and parse an Analysis CSV file (bytes or path) into ``Laps``."""
    return to_laps(read_alkamel_csv(source), session=session)


def to_laps(raw: pd.DataFrame, *, session: Session | None = None) -> Laps:
    """Convert normalised Analysis rows to laps, sorted by car and lap.

    Exact repeats of a completed car-lap are counted once. Conflicting
    duplicates raise ValueError. Positions and gaps require a car, a positive
    lap number and elapsed time. Class metrics also require a known class.
    """
    n = len(raw)
    index = pd.RangeIndex(n)

    def text(name: str) -> pd.Series:
        if name in raw.columns:
            return raw[name].reset_index(drop=True).replace("", pd.NA).astype("string")
        return pd.Series(pd.NA, index=index, dtype="string")

    def number(name: str) -> pd.Series:
        if name in raw.columns:
            return _numeric(raw[name])
        return pd.Series(np.nan, index=index)

    def duration(name: str) -> pd.Series:
        if name in raw.columns:
            times = _durations(raw[name])
            return times.where(times >= pd.Timedelta(0))
        return pd.Series(pd.NaT, index=index, dtype="timedelta64[ns]")

    def sector(idx: int) -> pd.Series:
        seconds_col = f"S{idx}_SECONDS"
        # Leave room to add all three sectors in nanoseconds.
        limit = pd.Timedelta.max // 3
        seconds = duration(seconds_col)
        seconds = seconds.where(seconds <= limit)
        if seconds.isna().any() and f"S{idx}" in raw.columns:
            fallback = duration(f"S{idx}")
            seconds = seconds.fillna(fallback.where(fallback <= limit))
        return seconds

    df = pd.DataFrame(index=index)
    df["CarNumber"] = text("NUMBER")
    df["DriverNumber"] = text("DRIVER_NUMBER")
    df["Driver"] = text("DRIVER_NAME")
    df["Team"] = text("TEAM")
    df["Class"] = text("CLASS")
    df["Manufacturer"] = text("MANUFACTURER")
    lap = number("LAP_NUMBER")
    df["LapNumber"] = lap.where((lap >= 0) & (lap % 1 == 0))
    df["LapTime"] = duration("LAP_TIME").replace(pd.Timedelta(0), pd.NaT)
    df["Sector1Time"] = sector(1)
    df["Sector2Time"] = sector(2)
    df["Sector3Time"] = sector(3)
    df["Time"] = duration("ELAPSED")
    # Time of day (the CSV HOUR column) as decimal hours -> enables day/night.
    df["Hour"] = (duration("HOUR").dt.total_seconds() / 3600.0) % 24
    df["SpeedST"] = number("TOP_SPEED").astype("float64")
    df["LapAvgSpeed"] = number("KPH").astype("float64")
    df["TrackStatus"] = text("FLAG_AT_FL")
    df["IsPersonalBest"] = number("LAP_IMPROVEMENT").isin([1, 2])

    # Helper columns (dropped before returning).
    crossing = text("CROSSING_FINISH_LINE_IN_PIT").fillna("").str.upper()
    df["_PitTime"] = duration("PIT_TIME")
    df["_Pitted"] = (crossing == "B") | df["_PitTime"].notna()

    # Count a repeated record only once. There is no reliable way to choose
    # between conflicting records for the same completed car-lap.
    keys = ["CarNumber", "LapNumber"]
    duplicate = df.duplicated(keys) & df["CarNumber"].notna() & (lap > 0)
    if duplicate.any():
        if (duplicate & ~raw.reset_index(drop=True).duplicated()).any():
            raise ValueError("Conflicting duplicate car/lap in Analysis CSV")
        df = df.loc[~duplicate]

    # Order per car/lap so the shift-based derivations are correct.
    df = df.sort_values(["CarNumber", "LapNumber"]).reset_index(drop=True)

    out_lap = _derive_stints_and_pits(df)
    _derive_sector_session_times(df)
    _derive_driver_change(df)
    _derive_positions(df)
    _derive_gaps(df)
    _derive_accuracy(df, out_lap)

    df["PitTime"] = df["_PitTime"]  # keep the reported pit time (in-laps only)
    df = df.drop(columns=["_PitTime", "_Pitted"])
    return _finalize(df, session=session)


def _derive_stints_and_pits(df: pd.DataFrame) -> pd.Series:
    pitted = df["_Pitted"]
    car = df["CarNumber"]
    # A new stint starts on the lap *after* a pit-in lap.
    previous_stop = pitted.groupby(car).shift(fill_value=False)
    df["Stint"] = previous_stop.groupby(car).cumsum().astype("float64") + 1
    df["PitInTime"] = df["Time"].where(pitted)
    df["LapStartTime"] = df["Time"] - df["LapTime"]
    # A missing lap must not move the pit exit to a later observed lap.
    out_lap = previous_stop & df["LapNumber"].groupby(car).diff().eq(1)
    df["PitOutTime"] = df["LapStartTime"].where(out_lap)
    return out_lap


def _derive_sector_session_times(df: pd.DataFrame) -> None:
    df["Sector3SessionTime"] = df["Time"]
    df["Sector2SessionTime"] = df["Time"] - df["Sector3Time"]
    df["Sector1SessionTime"] = df["Time"] - df["Sector3Time"] - df["Sector2Time"]


def _derive_driver_change(df: pd.DataFrame) -> None:
    def changed(s: pd.Series) -> pd.Series:
        return (s != s.shift()) & s.shift().notna()

    df["DriverChange"] = df.groupby("CarNumber")["DriverNumber"].transform(changed)


def _derive_positions(df: pd.DataFrame) -> None:
    """Reconstruct overall and in-class position at each line crossing."""
    # Keep only each car's latest crossing. Iterating tuples avoids repeated
    # scalar DataFrame access on long races.
    crossings = df[["CarNumber", "LapNumber", "Time", "Class"]]
    valid = crossings.dropna(subset=["CarNumber", "LapNumber", "Time"])
    order = valid[valid["LapNumber"] > 0].sort_values("Time", kind="stable")
    latest: dict[str, tuple[float, pd.Timedelta, str | None]] = {}
    position = np.full(len(df), np.nan)
    position_in_class = np.full(len(df), np.nan)
    for idx, car, lap, time, cls in order.itertuples(name=None):
        if pd.isna(cls):
            cls = None
        latest[car] = lap, time, cls
        rank = rank_in_class = 1
        for other_lap, other_time, other_class in latest.values():
            if other_lap > lap or (other_lap == lap and other_time < time):
                rank += 1
                if other_class == cls:
                    rank_in_class += 1
        position[idx] = rank
        if cls is not None:
            position_in_class[idx] = rank_in_class

    df["Position"] = position
    df["PositionInClass"] = position_in_class


def _derive_gaps(df: pd.DataFrame) -> None:
    """Elapsed-time gap to the leader at equal lap count, overall and per class.

    At each lap number the "leader" is the car with the smallest cumulative
    ``Time`` for that many laps; the gap is this car's ``Time`` minus that
    minimum (``0`` for the leader). The in-class variant compares within ``Class``.
    """
    time = df["Time"].where(df["CarNumber"].notna() & (df["LapNumber"] > 0))
    leader = time.groupby(df["LapNumber"]).transform("min")
    df["GapToLeader"] = time - leader
    leader_in_class = time.groupby([df["LapNumber"], df["Class"]]).transform("min")
    df["GapToLeaderInClass"] = time - leader_in_class


def _derive_accuracy(df: pd.DataFrame, out_lap: pd.Series) -> None:
    sector_sum = df[["Sector1Time", "Sector2Time", "Sector3Time"]].sum(
        axis=1, min_count=3
    )
    consistent = (df["LapTime"] - sector_sum).abs() <= _SECTOR_SUM_TOLERANCE
    flag = df["TrackStatus"].fillna("").str.upper()
    accurate = (
        df["LapTime"].notna()
        & ~df["_Pitted"]
        & ~out_lap
        & (flag == "GF")
        & (consistent | sector_sum.isna())
    )
    df["IsAccurate"] = accurate


def _empty_column(dtype: str, index: pd.Index) -> pd.Series:
    if dtype.startswith("timedelta"):
        return pd.Series(pd.NaT, index=index, dtype="timedelta64[ns]")
    if dtype.startswith("datetime"):
        return pd.Series(pd.NaT, index=index, dtype="datetime64[ns]")
    if dtype == "float64":
        return pd.Series(np.nan, index=index, dtype="float64")
    if dtype == "boolean":
        return pd.Series(pd.NA, index=index, dtype="boolean")
    return pd.Series(pd.NA, index=index, dtype="string")


def _finalize(df: pd.DataFrame, *, session: Session | None) -> Laps:
    schema = {**LAPS_COLUMNS, **LAPS_COMPAT_COLUMNS}
    df["Generated"] = False
    columns: dict[str, pd.Series] = {}
    for name, dtype in schema.items():
        series = df[name] if name in df.columns else _empty_column(dtype, df.index)
        columns[name] = series.astype(dtype)
    return Laps(columns, session=session)
