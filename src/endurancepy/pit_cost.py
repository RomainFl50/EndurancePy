"""Estimated time cost of each pit visit, derived from the laps.

``PitTime`` is the time spent in the pits. It is not the time lost: the car also
brakes for the pit lane and leaves on cold tyres, while the pit lane replaces a
part of the track. :func:`pit_stop_cost` estimates the loss from whole laps.
"""

from __future__ import annotations

from numbers import Integral
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from endurancepy.strategy import _empty, _is_clean, _laps_frame, _typed_laps
from endurancepy.track_status import status_for_flag

if TYPE_CHECKING:
    from endurancepy.core import Laps, Session

__all__ = ["pit_stop_cost"]

#: Columns (and dtypes) of the table returned by :func:`pit_stop_cost`.
_PIT_COST_DTYPES: dict[str, str] = {
    "CarNumber": "string",
    "Lap": "Int64",
    "Stint": "Int64",
    "Class": "string",
    "PitTime": "timedelta64[ns]",
    "InLapTime": "timedelta64[ns]",
    "OutLapTime": "timedelta64[ns]",
    "Reference": "timedelta64[ns]",  # one representative clean lap
    "ReferenceLaps": "Int64",  # number of laps behind it
    "ReferenceScope": "string",  # "near" the stop, or whole "race"
    "Cost": "timedelta64[ns]",  # InLapTime + OutLapTime - 2 * Reference
    "Neutralised": "boolean",
}

#: Fewest clean green laps whose median is called representative.
_MIN_REFERENCE_LAPS = 3

#: Largest gap between a lap time and the session clock over the same lap. Some
#: files hold the clock during a stoppage while the lap time runs on.
_CLOCK_TOLERANCE = pd.Timedelta(seconds=1)

#: Statuses (see ``track_status``) by whether they slow the field down. Any other
#: code is unknown, and is not taken for a green one.
_NEUTRALISED = {
    "GreenFlag": False,
    "Chequered": False,
    "FullCourseYellow": True,
    "SafetyCar": True,
    "SlowZone": True,
    "Code60": True,
    "Yellow": True,
    "RedFlag": True,
}
_RACE_STOPPED = {status: status == "RedFlag" for status in _NEUTRALISED}


def pit_stop_cost(
    source: Laps | Session | pd.DataFrame, *, window: int = 5
) -> pd.DataFrame:
    """Estimate the time each pit visit cost, one row per visit.

    ``Cost = InLapTime + OutLapTime - 2 * Reference``: how much longer the in-lap
    and the out-lap took than two representative laps of the same car. The visits
    and their order are those of :func:`pit_stops`.

    ``Reference`` is the median of the car's clean laps among the ``window`` laps
    before the in-lap and the ``window`` laps after the out-lap (``ReferenceScope``
    is ``"near"``). Clean means timed, no pit in/out, not the opening lap, started
    and ended under green, no neutralisation recorded by another car meanwhile, and
    present once in ``source``. With fewer than 3 such laps, all those of the car
    in ``source`` are used (``"race"``), which ignores weather and track changes:
    read these rows with care. ``window=0`` always does so. ``ReferenceLaps`` is the
    number of laps used. If the source records no flags, neutralised laps cannot be
    told apart and may be among them.

    **It is an estimate of everything that happened on two laps**, not of the stop
    alone: repairs, penalties, traffic, mistakes, cold tyres and the change of
    fuel load are included. It can be lower than ``PitTime``, since the pit lane
    replaces a part of the track, and even negative when the laps around the visit
    were slower than the visit itself (rain, unrecorded neutralisations).

    There is no estimate (``Cost`` and the reference columns are missing) when:

    * the visit is incomplete: no out-lap (retirement in the pits), an unknown lap
      time, an in-lap on lap 1, an in-lap that itself left the pits (two in-laps in
      a row, for both visits) or a car-lap found twice;
    * the race was stopped meanwhile: the car crossed the line under a red flag at
      the start or end of one of the two laps, or one of the lap times differs by
      more than a second from the session clock (``Time``), which some files hold
      during a stoppage. A red flag recorded by another car during the two laps
      counts too, unless the clock was held in ``source``: times of different cars
      cannot be compared then. A long repair is no stoppage and keeps its estimate;
    * the car has fewer than 3 clean laps.

    ``Neutralised`` is true when any car of ``source`` recorded a neutralisation
    (safety car, full-course yellow, Code 60, red flag...) from the start of the
    in-lap to the end of the out-lap, or in the known part of that time, so pass
    the laps of the whole field. Otherwise it is false when the car itself crossed
    the line under a green or chequered flag at the start and end of the in-lap and
    at the end of the out-lap, and missing when one of these flags is unknown:
    everywhere if the source has no flags. **Flags are only sampled at the finish
    line**, so ``False`` does not rule out a neutralisation: a short or local one
    may not show, and the first slow laps of a longer one can still be recorded as
    green. The cost of a neutralised visit is measured against green laps, so it
    contains the slow running: do not average it with the others.
    """
    _check_window(window)
    observed = _observed_laps(source)
    laps = observed.dropna(subset=["CarNumber"])
    if not laps["_PitIn"].any():
        return _empty(_PIT_COST_DTYPES)

    visits = laps[laps["_PitIn"]]
    before, after = _neighbours(laps, visits, -1), _neighbours(laps, visits, 1)
    # The in-lap always ends at a known time; without the other end of a lap, only
    # the other lap is searched for flags.
    start = visits["_Start"].fillna(visits["_End"])
    end = after["_End"].fillna(visits["_End"] + after["LapTime"])
    end = end.fillna(visits["_End"])

    def own(name: str) -> pd.Series:
        # Kleene logic: one crossing is enough, one unknown flag leaves a doubt.
        return before[name] | visits[name] | after[name]

    neutralised = own("_Slow") | _seen_between(observed, "_Slow", start, end)
    red = own("_Red").fillna(False).astype(bool)
    if not observed["_Stopped"].any():
        # Else the clock may have stepped back at the restart (Spa 2024), and cars
        # still under red come after cars that had restarted.
        red |= _seen_between(observed, "_Red", start, end)
    complete = (
        visits["LapNumber"].gt(1)
        & ~visits["_Repeated"]
        & visits["LapTime"].notna()
        & after["LapTime"].notna()
        & ~visits["_PitOut"]
        & ~after["_PitIn"].eq(True)
    )
    stopped = visits["_Stopped"] | after["_Stopped"].eq(True) | red
    table = visits.assign(
        Lap=visits["LapNumber"],
        InLapTime=visits["LapTime"],
        OutLapTime=after["LapTime"],
        Neutralised=neutralised,
        **_references(observed, visits[complete & ~stopped], window),
    )
    table["Cost"] = table["InLapTime"] + table["OutLapTime"] - 2 * table["Reference"]
    table = table.sort_values(["Lap", "CarNumber"], kind="stable")
    return table[list(_PIT_COST_DTYPES)].astype(_PIT_COST_DTYPES).reset_index(drop=True)


def _check_window(window: int) -> None:
    # numpy registers its durations as integers.
    is_count = isinstance(window, Integral) and not isinstance(
        window, bool | np.timedelta64
    )
    if not is_count or window < 0:
        raise ValueError(f"window must be a number of laps, 0 or more, got {window!r}")


def _observed_laps(source: Any) -> pd.DataFrame:
    """Every row of ``source`` with what is known of its lap, in lap order.

    Rows without a car are kept: their flag was in force for the whole field.
    """
    frame = _laps_frame(source)
    if "TrackStatus" in frame and frame["TrackStatus"].notna().any():
        flags = frame["TrackStatus"].astype("string").str.strip()
        frame = frame.assign(TrackStatus=flags.mask(flags.eq("")))
    laps = _typed_laps(
        frame,
        required=(),
        optional=(
            *("Stint", "Class", "Time", "LapTime", "TrackStatus"),
            *("PitInTime", "PitOutTime", "PitTime"),
        ),
    )
    assert laps is not None  # no column is required
    keys = ["CarNumber", "LapNumber"]
    pit_in = laps["PitInTime"].notna()
    in_laps = pd.MultiIndex.from_frame(laps.loc[pit_in, keys].dropna())
    previous = pd.MultiIndex.from_arrays([laps["CarNumber"], laps["LapNumber"] - 1])
    laps = laps.assign(
        _PitIn=pit_in,
        _PitOut=laps["PitOutTime"].notna() | previous.isin(in_laps),
        _Repeated=laps.duplicated(keys, keep=False) & laps[keys].notna().all(axis=1),
        _Slow=_flagged(laps["TrackStatus"], _NEUTRALISED),
        _Red=_flagged(laps["TrackStatus"], _RACE_STOPPED),
        # An in-lap crosses the line in the pits.
        _End=laps["Time"].fillna(laps["PitInTime"]),
    )
    # The previous crossing rather than the lap time, which includes stoppages.
    start = _neighbours(laps, laps, -1)["_End"]
    gap = (laps["_End"] - start - laps["LapTime"]).abs()
    return laps.assign(
        _Start=start.fillna(laps["_End"] - laps["LapTime"]),
        _Stopped=gap > _CLOCK_TOLERANCE,
    )


def _flagged(flags: pd.Series, meaning: dict[str, bool]) -> pd.Series:
    """What each finish-line flag means; missing if the flag is unknown."""
    known = {
        flag: meaning.get(status_for_flag(flag)) for flag in flags.dropna().unique()
    }
    return pd.Series(
        [known.get(flag) if pd.notna(flag) else None for flag in flags],
        index=flags.index,
        dtype="boolean",
    )


def _seen_between(
    observed: pd.DataFrame, name: str, start: pd.Series, end: pd.Series
) -> pd.Series:
    """Whether a flag column is true at any crossing in each interval, ends included.

    ``False`` when it is unknown too: it only says that nothing was recorded.
    """
    times = observed.loc[observed[name].fillna(False).astype(bool), "Time"].dropna()
    recorded = np.sort(times.to_numpy())
    known = start.notna() & end.notna()
    until_start = np.searchsorted(recorded, start[known].to_numpy(), side="left")
    until_end = np.searchsorted(recorded, end[known].to_numpy(), side="right")
    found = pd.Series(False, index=start.index)
    found[known] = until_end > until_start
    return found


def _neighbours(laps: pd.DataFrame, rows: pd.DataFrame, step: int) -> pd.DataFrame:
    """The lap of the same car ``step`` laps away from each of ``rows``.

    Aligned with ``rows``. Everything is missing for a car-lap that is absent, or
    present more than once.
    """
    keys = ["CarNumber", "LapNumber"]
    unique = laps[~laps["_Repeated"]].dropna(subset=keys)
    wanted = rows[keys].assign(LapNumber=rows["LapNumber"] + step)
    return wanted.merge(unique, on=keys, how="left").set_axis(rows.index)


def _references(
    observed: pd.DataFrame, visits: pd.DataFrame, window: int
) -> dict[str, pd.Series]:
    """Reference lap, number of laps behind it and scope, for complete visits."""
    pool = observed[
        _is_clean(observed)
        & observed["_FullyGreen"]
        & observed["LapNumber"].notna()
        & ~observed["_PitOut"]
        & ~observed["_Repeated"]
        & ~observed["_Stopped"]
        & ~_seen_between(observed, "_Slow", observed["_Start"], observed["_End"])
    ]
    seconds = pool["LapTime"].astype("int64")
    by_car = {
        car: (pool.loc[rows, "LapNumber"].to_numpy(), seconds[rows].to_numpy())
        for car, rows in pool.groupby("CarNumber").groups.items()
    }
    nothing = (np.empty(0), np.empty(0, dtype="int64"))
    medians, counts, scopes = {}, {}, {}
    for row, car, lap in zip(
        visits.index, visits["CarNumber"], visits["LapNumber"], strict=True
    ):
        numbers, times = by_car.get(car, nothing)
        # The in-lap and the out-lap are not clean, so they are not in the pool.
        near = times[(numbers >= lap - window) & (numbers <= lap + 1 + window)]
        used = near if len(near) >= _MIN_REFERENCE_LAPS else times
        if len(used) < _MIN_REFERENCE_LAPS:
            continue
        medians[row] = pd.Timedelta(int(np.median(used)), unit="ns")
        counts[row] = len(used)
        scopes[row] = "near" if used is near else "race"
    return {
        "Reference": pd.Series(medians, dtype="timedelta64[ns]"),
        "ReferenceLaps": pd.Series(counts, dtype="Int64"),
        "ReferenceScope": pd.Series(scopes, dtype="string"),
    }
