"""Estimated time cost of each pit visit, derived from the laps.

``PitTime`` is the time spent in the pits. It is not the time lost: the car also
brakes for the pit lane and leaves on cold tyres, while the pit lane replaces a
part of the track. :func:`pit_stop_cost` estimates the loss from whole laps.
"""

from __future__ import annotations

from numbers import Integral
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from endurancepy.strategy import _empty, _is_clean, _typed_laps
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
    and ended under green, and no neutralisation recorded by another car
    meanwhile. With fewer than 3 such laps, all those of the car in ``source`` are
    used (``"race"``), which ignores weather and track changes: read these rows
    with care. ``window=0`` always does so. ``ReferenceLaps`` is the number of laps
    used. If the source records no flags, neutralised laps cannot be told apart
    and may be among them.

    **It is an estimate of everything that happened on two laps**, not of the stop
    alone: repairs, penalties, traffic, mistakes, cold tyres and the change of
    fuel load are included. It can be lower than ``PitTime``, since the pit lane
    replaces a part of the track, and even negative when the laps around the visit
    were slower than the visit itself (rain, unrecorded slow zones).

    There is no estimate (``Cost`` and the reference columns are missing) for an
    incomplete visit: no out-lap (retirement in the pits), an unknown lap time, an
    in-lap on lap 1, an in-lap that itself left the pits (two in-laps in a row,
    for both visits) or a car-lap found twice. Nor is there one when the car has
    fewer than 3 representative laps.

    ``Neutralised`` is true when any car of ``source`` recorded a neutralisation
    (safety car, full-course yellow, slow zone, red flag...) from the start of the
    in-lap to the end of the out-lap, so pass the laps of the whole field. It is
    false when the car itself crossed the line under a green or chequered flag at
    the start and end of the in-lap and at the end of the out-lap, and missing
    when one of these flags is unknown: everywhere if the source has no flags.
    **Flags are only sampled at the finish line**, so ``False`` does not rule out a
    neutralisation: a short or local one may not show, and the first slow laps of
    a longer one can still be recorded as green. The cost of a neutralised visit
    is measured against green laps, so it contains the slow running: do not
    average it with the others.
    """
    _check_window(window)
    laps = _typed_laps(
        source,
        required=("CarNumber",),
        optional=(
            *("Stint", "Class", "Time", "LapTime", "TrackStatus"),
            *("PitInTime", "PitOutTime", "PitTime"),
        ),
    )
    if laps is None or laps["PitInTime"].isna().all():
        return _empty(_PIT_COST_DTYPES)

    laps = laps.assign(
        _PitIn=laps["PitInTime"].notna(),
        _PitOut=laps["PitOutTime"].notna(),
        _Slow=_neutralised(laps["TrackStatus"]),
    )
    visits = laps[laps["_PitIn"]].rename(columns={"LapNumber": "Lap"})
    before, same, after = (_neighbours(laps, visits, step) for step in (-1, 0, 1))
    complete = (
        visits["Lap"].gt(1)
        & same["_Found"]  # neither unnumbered nor repeated
        & after["_Found"]
        & visits["LapTime"].notna()
        & after["LapTime"].notna()
        & ~visits["_PitOut"]
        & ~before["_PitIn"]
        & ~after["_PitIn"]
    )
    start = visits["Time"] - visits["LapTime"]
    table = visits.assign(
        InLapTime=visits["LapTime"],
        OutLapTime=after["LapTime"],
        # Kleene logic: one slow crossing is enough, one unknown leaves a doubt.
        Neutralised=before["_Slow"]
        | visits["_Slow"]
        | after["_Slow"]
        | _slow_between(laps, start, after["Time"]),
        **_references(laps, visits[complete], window),
    )
    table["Cost"] = table["InLapTime"] + table["OutLapTime"] - 2 * table["Reference"]
    table = table.sort_values(["Lap", "CarNumber"], kind="stable")
    return table[list(_PIT_COST_DTYPES)].astype(_PIT_COST_DTYPES).reset_index(drop=True)


def _check_window(window: int) -> None:
    if not isinstance(window, Integral) or isinstance(window, bool) or window < 0:
        raise ValueError(f"window must be a number of laps, 0 or more, got {window!r}")


def _neutralised(flags: pd.Series) -> pd.Series:
    """Whether each finish-line flag slows the field down; missing if unknown."""
    known = {
        flag: _NEUTRALISED.get(status_for_flag(flag))
        for flag in flags.dropna().unique()
    }
    return pd.Series(
        [known.get(flag) if pd.notna(flag) else None for flag in flags],
        index=flags.index,
        dtype="boolean",
    )


def _slow_between(laps: pd.DataFrame, start: pd.Series, end: pd.Series) -> pd.Series:
    """Whether any car recorded a neutralisation in each interval, ends included.

    ``False`` when it is unknown too: it only says that nothing was recorded.
    """
    slow = laps.loc[laps["_Slow"].eq(True).fillna(False), "Time"].dropna()
    recorded = np.sort(slow.to_numpy())
    known = start.notna() & end.notna()
    until_start = np.searchsorted(recorded, start[known].to_numpy(), side="left")
    until_end = np.searchsorted(recorded, end[known].to_numpy(), side="right")
    found = pd.Series(False, index=start.index)
    found[known] = until_end > until_start
    return found


def _neighbours(laps: pd.DataFrame, visits: pd.DataFrame, step: int) -> pd.DataFrame:
    """The lap ``step`` laps away from each in-lap, aligned with ``visits``.

    A car-lap that is absent, or present more than once, is not found: its lap time
    and flag are missing and it counts as no in-lap.
    """
    keys = ["CarNumber", "LapNumber"]
    unique = laps.dropna(subset=keys).drop_duplicates(keys, keep=False)
    wanted = pd.DataFrame(
        {"CarNumber": visits["CarNumber"], "LapNumber": visits["Lap"] + step}
    )
    found = wanted.merge(
        unique[[*keys, "Time", "LapTime", "_PitIn", "_Slow"]].assign(_Found=True),
        on=keys,
        how="left",
    ).set_axis(visits.index)
    return found.assign(
        _PitIn=found["_PitIn"].eq(True), _Found=found["_Found"].eq(True)
    )


def _references(
    laps: pd.DataFrame, visits: pd.DataFrame, window: int
) -> dict[str, pd.Series]:
    """Reference lap, number of laps behind it and scope, for complete visits."""
    green = _is_clean(laps) & laps["_FullyGreen"] & laps["LapNumber"].notna()
    slowed = _slow_between(laps, laps["Time"] - laps["LapTime"], laps["Time"])
    pool = laps[green & ~slowed]
    seconds = pool["LapTime"].astype("int64")
    by_car = {
        car: (pool.loc[rows, "LapNumber"].to_numpy(), seconds[rows].to_numpy())
        for car, rows in pool.groupby("CarNumber").groups.items()
    }
    nothing = (np.empty(0), np.empty(0, dtype="int64"))
    medians, counts, scopes = {}, {}, {}
    for row, car, lap in zip(
        visits.index, visits["CarNumber"], visits["Lap"], strict=True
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
