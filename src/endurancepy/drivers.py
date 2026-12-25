"""Driver-level pace and stint analysis derived from the laps.

Complements :func:`endurancepy.strategy.driver_summary` and
:func:`endurancepy.strategy.stint_summary` with two endurance-specific tables:

* :func:`day_night_pace` — per-driver pace split between day and night hours,
  using the same ``Hour`` convention as :func:`endurancepy.plotting.add_day_night`.
* :func:`best_worst_stints` — each driver's fastest and slowest eligible stints
  by median pace.

Both functions reuse the clean/green lap selection from
:mod:`endurancepy.strategy` so figures agree with :func:`driver_summary` and
:func:`stint_summary`.
"""

from __future__ import annotations

import math
from numbers import Integral, Real
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from endurancepy.strategy import _PACE_COLUMNS, _empty, _is_clean, _typed_laps

if TYPE_CHECKING:
    from endurancepy.core import Laps, Session

__all__ = [
    "best_worst_stints",
    "day_night_pace",
]

#: Columns (and dtypes) of the table returned by :func:`day_night_pace`.
_DAY_NIGHT_DTYPES: dict[str, str] = {
    "CarNumber": "string",
    "Driver": "string",
    "Class": "string",
    "DayLaps": "Int64",
    "DayMedianLap": "timedelta64[ns]",
    "NightLaps": "Int64",
    "NightMedianLap": "timedelta64[ns]",
    "NightDelta": "timedelta64[ns]",
}

#: Columns (and dtypes) of the table returned by :func:`best_worst_stints`.
_BEST_WORST_DTYPES: dict[str, str] = {
    "CarNumber": "string",
    "Driver": "string",
    "Class": "string",
    "Stints": "Int64",
    "BestStint": "Int64",
    "BestStartLap": "Int64",
    "BestEndLap": "Int64",
    "BestLaps": "Int64",
    "BestMedianLap": "timedelta64[ns]",
    "WorstStint": "Int64",
    "WorstStartLap": "Int64",
    "WorstEndLap": "Int64",
    "WorstLaps": "Int64",
    "WorstMedianLap": "timedelta64[ns]",
}


def _validate_hour(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name} must be a number between 0 and 24, got {value!r}")
    hour = float(value)
    if not math.isfinite(hour) or not 0.0 <= hour <= 24.0:
        raise ValueError(f"{name} must be between 0 and 24, got {value!r}")
    return hour


def _validate_min_laps(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, Integral) or value < 1:
        raise ValueError(f"min_laps must be a positive integer, got {value!r}")
    return int(value)


def _used_laps(laps: pd.DataFrame, keys: list[str], *, green_only: bool) -> pd.Series:
    """Pace-lap mask matching :func:`endurancepy.strategy._pace_table`."""
    clean = _is_clean(laps)
    if green_only:
        return clean & laps["_FullyGreen"]
    has_clean = clean.groupby([laps[key] for key in keys]).transform("any")
    return clean | (~has_clean & laps["LapTime"].notna())


def _is_night(hours: pd.Series, night_start: float, night_end: float) -> pd.Series:
    """Whether each finite ``Hour`` falls in ``[night_start, night_end)``."""
    h_mod = np.mod(hours.to_numpy(dtype="float64"), 24.0)
    if night_start == 0.0 and night_end == 24.0:
        mask = np.ones(len(h_mod), dtype=bool)
    else:
        ns = night_start % 24.0
        ne = night_end % 24.0
        if ns > ne:
            mask = (h_mod >= ns) | (h_mod < ne)
        elif ns < ne:
            mask = (h_mod >= ns) & (h_mod < ne)
        else:
            mask = np.zeros(len(h_mod), dtype=bool)
    return pd.Series(mask, index=hours.index, dtype=bool)


def _period_stats(
    frame: pd.DataFrame,
    keys: list[str],
    index: pd.Index,
    laps_col: str,
    median_col: str,
) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(
            {
                laps_col: pd.Series(pd.NA, index=index, dtype="Int64"),
                median_col: pd.Series(pd.NaT, index=index, dtype="timedelta64[ns]"),
            }
        )
    # Aggregate timed/used laps only: pandas 2.0 counts NaT in a grouped median.
    stats = frame.groupby(keys).agg(
        **{
            laps_col: ("LapTime", "size"),
            median_col: ("LapTime", "median"),
        }
    )
    return pd.DataFrame(
        {
            laps_col: stats[laps_col].reindex(index).astype("Int64"),
            median_col: stats[median_col].reindex(index).astype("timedelta64[ns]"),
        }
    )


def day_night_pace(
    source: Laps | Session | pd.DataFrame,
    *,
    night_start: float = 20.0,
    night_end: float = 6.0,
    green_only: bool = True,
) -> pd.DataFrame:
    """One row per ``(car, driver)``: day vs night pace and lap counts.

    Laps are classified by their time of day (``Hour``, in decimal hours) using
    the same half-open interval ``[night_start, night_end)`` as
    :func:`endurancepy.plotting.add_day_night` — wrapping past midnight when
    ``night_start > night_end``. Equal endpoints yield an empty night window,
    while ``(0, 24)`` treats every lap as night.

    Counted laps (``DayLaps``, ``NightLaps``) and medians (``DayMedianLap``,
    ``NightMedianLap``) use the exact same clean/green lap selection as
    :func:`endurancepy.strategy.driver_summary`: timed laps with no pit in/out
    that started and ended under green (opening lap excluded) when
    ``green_only=True``; with ``green_only=False`` neutralised laps are included
    and a driver with no clean lap falls back to all timed laps.

    ``NightDelta`` is ``NightMedianLap - DayMedianLap`` (negative means faster
    at night). A driver without counted laps in a period gets missing values
    (``<NA>`` / ``NaT``) for that period and ``NaT`` for ``NightDelta``, never
    zero. Ordered by car then driver.

    Returns a typed empty DataFrame when ``Hour``, ``CarNumber`` or ``Driver``
    is absent or empty. Raises :class:`ValueError` if ``night_start`` or
    ``night_end`` is not a finite number in ``[0, 24]``.
    """
    start = _validate_hour(night_start, "night_start")
    end = _validate_hour(night_end, "night_end")

    laps = _typed_laps(
        source, required=("CarNumber", "Driver", "Hour"), optional=_PACE_COLUMNS
    )
    if laps is None or laps.empty:
        return _empty(_DAY_NIGHT_DTYPES)
    laps = laps[np.isfinite(laps["Hour"].to_numpy(dtype="float64"))]
    if laps.empty:
        return _empty(_DAY_NIGHT_DTYPES)

    keys = ["CarNumber", "Driver"]
    table = laps.groupby(keys, sort=True).agg(Class=("Class", "last"))
    pace = laps[_used_laps(laps, keys, green_only=green_only)]
    night_mask = _is_night(pace["Hour"], start, end)

    day = _period_stats(pace[~night_mask], keys, table.index, "DayLaps", "DayMedianLap")
    night = _period_stats(
        pace[night_mask], keys, table.index, "NightLaps", "NightMedianLap"
    )
    table = table.join(day).join(night)
    table["NightDelta"] = (table["NightMedianLap"] - table["DayMedianLap"]).astype(
        "timedelta64[ns]"
    )
    return table.reset_index()[list(_DAY_NIGHT_DTYPES)].astype(_DAY_NIGHT_DTYPES)


def best_worst_stints(
    source: Laps | Session | pd.DataFrame,
    *,
    min_laps: int = 3,
    green_only: bool = True,
) -> pd.DataFrame:
    """One row per ``(car, driver)``: fastest and slowest eligible stints.

    Each driver's stints (grouped by ``(CarNumber, Driver, Stint)``) are scored
    by the median of their counted pace laps, using the exact same clean/green
    lap selection as :func:`endurancepy.strategy.stint_summary`. Stints with
    fewer than ``min_laps`` counted laps are left out, and drivers with no
    eligible stint are omitted.

    For each remaining driver, ``Stints`` is the number of eligible stints,
    ``Best*`` describes the stint with the lowest median lap time (ties broken
    by earliest stint number), and ``Worst*`` describes the stint with the
    highest median lap time (ties broken by latest stint number). When a driver
    has only **one** eligible stint, it is reported under ``Best*`` and all
    ``Worst*`` columns are left missing (``<NA>`` / ``NaT``), since a single
    stint cannot meaningfully be both best and worst.

    ``BestStartLap`` / ``BestEndLap`` (and ``WorstStartLap`` / ``WorstEndLap``)
    give the driver's full lap span in that stint (matching
    :func:`stint_summary` for single-driver stints), while ``BestLaps`` /
    ``WorstLaps`` give the number of counted pace laps. Ordered by car then
    driver.

    Raises :class:`ValueError` if ``min_laps`` is not a positive integer.
    """
    min_count = _validate_min_laps(min_laps)

    laps = _typed_laps(
        source, required=("CarNumber", "Driver", "Stint"), optional=_PACE_COLUMNS
    )
    if laps is None or laps.empty:
        return _empty(_BEST_WORST_DTYPES)

    driver_keys = ["CarNumber", "Driver"]
    stint_keys = ["CarNumber", "Driver", "Stint"]

    klass = laps.groupby(driver_keys, sort=True)["Class"].last()
    spans = laps.groupby(stint_keys, sort=True).agg(
        StartLap=("LapNumber", "min"),
        EndLap=("LapNumber", "max"),
    )
    pace = laps[_used_laps(laps, stint_keys, green_only=green_only)]
    if pace.empty:
        return _empty(_BEST_WORST_DTYPES)

    stints = pace.groupby(stint_keys).agg(
        Laps=("LapTime", "size"),
        MedianLap=("LapTime", "median"),
    )
    stints = stints[stints["Laps"] >= min_count]
    if stints.empty:
        return _empty(_BEST_WORST_DTYPES)

    stints = stints.join(spans).reset_index()
    stints = stints.sort_values(
        ["CarNumber", "Driver", "MedianLap", "Stint"], kind="stable"
    )

    counts = stints.groupby(driver_keys, sort=True).size()
    index = counts.index
    best = (
        stints.drop_duplicates(driver_keys, keep="first")
        .set_index(driver_keys)
        .reindex(index)
    )
    multi = counts[counts >= 2].index
    worst = (
        stints.drop_duplicates(driver_keys, keep="last")
        .set_index(driver_keys)
        .loc[multi]
        .reindex(index)
    )

    table = pd.DataFrame(
        {
            "Class": klass.reindex(index),
            "Stints": counts,
            "BestStint": best["Stint"],
            "BestStartLap": best["StartLap"],
            "BestEndLap": best["EndLap"],
            "BestLaps": best["Laps"],
            "BestMedianLap": best["MedianLap"],
            "WorstStint": worst["Stint"],
            "WorstStartLap": worst["StartLap"],
            "WorstEndLap": worst["EndLap"],
            "WorstLaps": worst["Laps"],
            "WorstMedianLap": worst["MedianLap"],
        },
        index=index,
    )
    return table.reset_index()[list(_BEST_WORST_DTYPES)].astype(_BEST_WORST_DTYPES)
