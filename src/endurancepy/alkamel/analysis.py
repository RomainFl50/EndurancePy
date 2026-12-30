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
* ``LapStartDate``, when the date of the session is known (see ``clock.py``)

See ``docs/analyse_fastf1.md`` §14.4 for the verified CSV format.
"""

from __future__ import annotations

import datetime as dt
import os
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from endurancepy._clock import crossing_order, warn_if_order_uncertain
from endurancepy._types import LAPS_COLUMNS, empty_column
from endurancepy.alkamel.clock import (
    SessionClock,
    approximate_start,
    date_laps,
    parse_clock,
)
from endurancepy.alkamel.headers import _InvalidCSV, _numeric, read_alkamel_csv
from endurancepy.alkamel.timeparse import _durations
from endurancepy.core import Laps

if TYPE_CHECKING:
    from endurancepy.core import Session

#: Tolerance for the "sum of sectors ≈ lap time" accuracy check.
_SECTOR_SUM_TOLERANCE = pd.Timedelta(seconds=0.5)


def read_analysis(
    source: bytes | str | os.PathLike[str],
    *,
    session: Session | None = None,
    date: str | dt.date | None = None,
) -> Laps:
    """Read and parse an Analysis CSV file (bytes or path) into ``Laps``.

    The file does not say on which day the session took place. Give ``date`` to
    fill ``LapStartDate``, which is otherwise ``NaT``: the day the session started
    (``"2024-06-15"``), or its start time to within 12 hours. Strings are in ISO
    format, and times are local to the circuit, without a time zone. A ``datetime``
    or ``Timestamp`` at 00:00 is refused, because it can mean the day or midnight.
    """
    return to_laps(read_alkamel_csv(source), session=session, date=date)


def to_laps(
    raw: pd.DataFrame,
    *,
    session: Session | None = None,
    date: str | dt.date | None = None,
) -> Laps:
    """Convert normalised Analysis rows to laps, sorted by car and lap.

    Exact repeats of a completed car-lap are counted once. Conflicting
    duplicates raise ValueError. Positions and gaps require a car, a positive
    lap number and elapsed time. Class metrics also require a known class.

    If a red flag stopped the session clock, they follow the real order of the
    crossings when the time of day proves it, and a gap across the stoppage is
    empty. Otherwise they follow the session clock, with a warning if it is doubtful.

    IsPersonalBest marks LAP_IMPROVEMENT 1, 2 or 3 (including the session
    best). A faster unmarked time remains in LapTime. It is missing on every lap
    when the file has no such column or leaves it blank.

    ``date`` fills LapStartDate, as in :func:`read_analysis`.
    """
    laps, _, certain = parse_laps(raw, session=session, date=date)
    warn_if_order_uncertain(certain)
    return laps


def complete_laps(laps: Laps, results: pd.DataFrame, lacking: list[str]) -> Laps:
    """Fill the columns that the lap file lacks from the classification.

    ``lacking`` can hold ``Class`` and ``Team``, which the files of 2012 to 2014 do
    not give. A car that the classification does not list, or lists with two
    different names, keeps what it has.
    """
    from endurancepy.reporting._crossings import rerank

    found = {}
    for column in lacking:
        name = "TeamName" if column == "Team" else column
        pairs = results[["CarNumber", name]].dropna().drop_duplicates()
        pairs = pairs.drop_duplicates("CarNumber", keep=False)
        known = dict(zip(pairs["CarNumber"], pairs[name], strict=True))
        names = laps["CarNumber"].map(known).astype("string")
        found[column] = names.fillna(laps[column])
    completed = laps.assign(**found)
    if "Class" in found:
        completed = rerank(completed, found["Class"], laps)
    return completed


def parse_laps(
    raw: pd.DataFrame,
    *,
    session: Session | None = None,
    date: str | dt.date | None = None,
) -> tuple[Laps, SessionClock, bool]:
    """Return laps, session timing and whether the crossing order is reliable."""
    near = approximate_start(date)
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
    df["_Clock"], precision = parse_clock(text("HOUR"))
    df["Hour"] = df["_Clock"].dt.total_seconds() / 3600.0
    df["SpeedST"] = number("TOP_SPEED").astype("float64")
    df["LapAvgSpeed"] = number("KPH").astype("float64")
    df["TrackStatus"] = text("FLAG_AT_FL")
    improvement = number("LAP_IMPROVEMENT")
    marked = improvement.isin([1, 2, 3]).astype("boolean")
    df["IsPersonalBest"] = marked if improvement.notna().any() else pd.NA

    # Helper columns (dropped before returning).
    crossing = text("CROSSING_FINISH_LINE_IN_PIT").fillna("").str.upper()
    df["PitTime"] = duration("PIT_TIME")
    # pandas 2.0 cannot cumulatively sum grouped Arrow booleans for stints.
    df["_Pitted"] = (crossing == "B").astype("boolean")

    # Count a repeated record only once. There is no reliable way to choose
    # between conflicting records for the same completed car-lap.
    keys = ["CarNumber", "LapNumber"]
    duplicate = df.duplicated(keys) & df["CarNumber"].notna() & (lap > 0)
    if duplicate.any():
        if (duplicate & ~raw.reset_index(drop=True).duplicated()).any():
            raise _InvalidCSV("Conflicting duplicate car/lap in Analysis CSV")
        df = df.loc[~duplicate]

    # Order per car/lap so the shift-based derivations are correct.
    df = df.sort_values(["CarNumber", "LapNumber"]).reset_index(drop=True)

    out_lap = _derive_stints_and_pits(
        # Some files leave the whole column blank (ELMS Silverstone 2013).
        df,
        has_crossings=bool(df["_Pitted"].any()),
    )
    _derive_sector_session_times(df)
    _derive_driver_change(df)
    order, certain = crossing_order(df)
    _derive_positions(df, order)
    _derive_gaps(df, order)
    _derive_accuracy(df, out_lap)
    df["LapStartDate"], clock = date_laps(df, df["_Clock"], precision, near)

    df = df.drop(columns=["_Pitted", "_Clock"])
    return _finalize(df, session=session), clock, certain


def _derive_stints_and_pits(df: pd.DataFrame, *, has_crossings: bool) -> pd.Series:
    """Pair pit crossings with durations after sorting and deduplication.

    WEC and ELMS Analysis files mark the in-lap with B and report PIT_TIME
    on the out-lap. Consecutive B laps can each end a visit and start another.
    PitInTime and PitOutTime are line-crossing proxies, not pit-lane timestamps.
    """
    car = df["CarNumber"]
    lap = df["LapNumber"]
    reported = df["PitTime"]
    adjacent = lap.groupby(car).diff().eq(1)
    following = reported.where(adjacent).groupby(car).shift(-1)
    if not has_crossings:
        # Without a crossing column only a contiguous pair supports inference.
        df["_Pitted"] = following.notna() & (lap > 0)
    pitted = df["_Pitted"]
    previous_stop = pitted.groupby(car).shift(fill_value=False)
    after_stop = previous_stop & adjacent

    # Preserve same-row exports only when the duration cannot belong to a
    # previous stop and there is no duration on the following lap.
    same_row = pitted & adjacent & ~previous_stop & (lap > 1) & following.isna()
    df["PitTime"] = following.fillna(reported.where(same_row)).where(pitted)
    df["Stint"] = previous_stop.groupby(car).cumsum().astype("float64") + 1
    df["PitInTime"] = df["Time"].where(pitted)
    df["LapStartTime"] = df["Time"] - df["LapTime"]
    # Initial outings and orphan durations indicate an exit, not another stop.
    out_lap = after_stop | (reported.notna() & ~same_row)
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


def _derive_positions(df: pd.DataFrame, order: pd.Series) -> None:
    """Rank each car at the line in the order given by ``crossing_order``."""
    # Keep only each car's latest crossing. Iterating tuples avoids repeated
    # scalar DataFrame access on long races.
    crossings = df[["CarNumber", "LapNumber"]].assign(Order=order, Class=df["Class"])
    crossings = crossings[order.notna()].sort_values("Order", kind="stable")
    latest: dict[str, tuple[float, pd.Timedelta, str | None]] = {}
    position = np.full(len(df), np.nan)
    position_in_class = np.full(len(df), np.nan)
    for idx, car, lap, time, cls in crossings.itertuples(name=None):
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


def _derive_gaps(df: pd.DataFrame, order: pd.Series) -> None:
    """Elapsed-time gap to the leader at equal lap count, overall and per class.

    The first car to complete a lap leads it. The difference in crossing times
    is meaningful only if both cars have lost the same time to clock stoppages.
    """
    lost = order - df["Time"]

    def gap(keys: list[pd.Series]) -> pd.Series:
        leader = order.groupby(keys).transform("min")
        lost_by_leader = lost.where(order.eq(leader)).groupby(keys).transform("min")
        return (order - leader).where(lost.eq(lost_by_leader))

    df["GapToLeader"] = gap([df["LapNumber"]])
    df["GapToLeaderInClass"] = gap([df["LapNumber"], df["Class"]])


def _derive_accuracy(df: pd.DataFrame, out_lap: pd.Series) -> None:
    # Missing as soon as one sector is. DataFrame.sum fails on an empty table with
    # pandas 2.0.
    sector_sum = df["Sector1Time"] + df["Sector2Time"] + df["Sector3Time"]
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


def _finalize(df: pd.DataFrame, *, session: Session | None) -> Laps:
    columns: dict[str, pd.Series] = {}
    for name, dtype in LAPS_COLUMNS.items():
        series = df[name] if name in df.columns else empty_column(dtype, df.index)
        columns[name] = series.astype(dtype)
    return Laps(columns, session=session)
