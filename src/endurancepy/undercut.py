"""Pairwise changes of gap across staggered pit stops."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterator
from typing import TYPE_CHECKING

import pandas as pd

from endurancepy.strategy import _car_key, _duration, _empty, _typed_laps
from endurancepy.track_status import FLAG_STATUS

if TYPE_CHECKING:
    from endurancepy.core import Laps, Session

__all__ = ["undercuts"]

_DTYPES = {
    "Class": "string",
    "FirstCar": "string",
    "SecondCar": "string",
    "FirstLap": "Int64",
    "SecondLap": "Int64",
    "GapBefore": "timedelta64[ns]",
    "GapAfter": "timedelta64[ns]",
    "TimeGained": "timedelta64[ns]",
    "GainedBy": "string",
    "OrderChanged": "boolean",
    "Neutralised": "boolean",
}


def _neutralisations(laps: pd.DataFrame) -> list[pd.Timedelta] | None:
    """Times of recorded neutralisations across the field, or no flag feed."""
    flags = laps["TrackStatus"].str.strip().str.upper()
    if not flags.isin(FLAG_STATUS).any():
        return None
    neutral = flags.isin(FLAG_STATUS.keys() - {"GF", "FF"})
    return sorted(laps.loc[neutral, "Time"])


_Crossing = tuple[str, int]


def _candidates(
    stops: set[_Crossing],
    times: dict[_Crossing, pd.Timedelta],
    max_laps: int,
) -> Iterator[tuple[str, int, str, int]]:
    """Staggered visits in lap order with a complete window for both cars."""
    ordered = sorted(stops, key=lambda s: (s[1], _car_key(s[0])))
    for i, (a, first) in enumerate(ordered):
        for j in range(i + 1, len(ordered)):
            b, second = ordered[j]
            if second - first > max_laps:
                break
            if a == b or first == second or times[a, first] >= times[b, second]:
                continue
            if all(
                (car, lap) in times and (lap == stop or (car, lap) not in stops)
                for car, stop in ((a, first), (b, second))
                for lap in range(first - 1, second + 2)
            ):
                yield a, first, b, second


def undercuts(
    source: Laps | Session | pd.DataFrame,
    *,
    max_laps: int = 3,
    max_gap: str | float | pd.Timedelta = "30s",
) -> pd.DataFrame:
    """Compare same-class rivals across staggered pit stops, in first-lap order.

    The in-laps (marked by ``PitInTime``) must be 1 to ``max_laps`` laps apart.
    Same-lap stops and visits whose elapsed times contradict that order are
    excluded. One lap before ``FirstLap``, the absolute gap must be strictly below
    ``max_gap`` (numbers are seconds). Both cars must reach that line before
    either completes the next lap.

    ``GapBefore`` and ``GapAfter`` are elapsed ``Time`` of ``FirstCar`` minus that
    of ``SecondCar`` at equal lap count, on ``FirstLap - 1`` and ``SecondLap + 1``
    respectively. Positive means the first stopper is behind. ``TimeGained`` is
    the absolute change, credited to ``GainedBy`` (missing for zero change).
    Only a strict sign reversal counts as ``OrderChanged``.

    Both cars need a timed crossing on every lap in that inclusive window and
    no other stop there. For each pair, the earliest qualifying exchange takes
    precedence and neither visit is reused against that rival.

    This reports what happened, not why. Traffic, stop length and neutralisations
    also move the gap. ``Neutralised`` marks a known yellow, slow zone, Code 60,
    FCY, safety car or red flag recorded by any car from the earlier opening
    crossing through the later closing crossing. It is missing without recognised
    flags. A neutralisation between observations can go undetected.
    """
    laps = _typed_laps(
        source, required=("Time",), optional=("Class", "PitInTime", "TrackStatus")
    )
    if laps is None or laps["PitInTime"].isna().all():
        return _empty(_DTYPES)

    flags = _neutralisations(laps)
    laps = laps.dropna(subset=["CarNumber", "LapNumber", "Class"])
    laps = laps[laps["LapNumber"].mod(1).eq(0)].astype({"LapNumber": "int64"})
    laps = laps.drop_duplicates(["CarNumber", "LapNumber"], keep=False)
    limit = _duration(max_gap)
    zero = pd.Timedelta(0)
    rows = []
    for klass, group in laps.groupby("Class"):
        times = group.set_index(["CarNumber", "LapNumber"])["Time"].to_dict()
        visits = group.loc[group["PitInTime"].notna(), ["CarNumber", "LapNumber"]]
        stops = set(visits.itertuples(index=False, name=None))
        # A later stop could otherwise become the first stop in a second
        # exchange with the same rival. Other rivals remain eligible.
        used = set()
        for a, first, b, second in _candidates(stops, times, max_laps):
            if (a, first, b) in used:
                continue
            start, end = first - 1, second + 1
            opening = times[a, start], times[b, start]
            before = opening[0] - opening[1]
            if abs(before) >= limit or max(opening) >= min(
                times[a, first], times[b, first]
            ):
                continue
            closing = times[a, end], times[b, end]
            after = closing[0] - closing[1]
            gain = before - after
            neutralised = pd.NA
            if flags is not None:
                k = bisect_left(flags, min(opening))
                neutralised = k < len(flags) and flags[k] <= max(closing)
            rows.append(
                {
                    "Class": klass,
                    "FirstCar": a,
                    "SecondCar": b,
                    "FirstLap": first,
                    "SecondLap": second,
                    "GapBefore": before,
                    "GapAfter": after,
                    "TimeGained": abs(gain),
                    "GainedBy": a if gain > zero else b if gain < zero else pd.NA,
                    "OrderChanged": before < zero < after or after < zero < before,
                    "Neutralised": neutralised,
                }
            )
            used.add((b, second, a))

    if not rows:
        return _empty(_DTYPES)
    table = pd.DataFrame(rows).astype(_DTYPES)
    return table.sort_values("FirstLap", kind="stable", ignore_index=True)
