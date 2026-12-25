"""Pairwise changes of gap across staggered pit stops."""

from __future__ import annotations

import re
from collections.abc import Iterator
from numbers import Integral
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
    "Adjacent": "boolean",
    "GapBefore": "timedelta64[ns]",
    "GapAfter": "timedelta64[ns]",
    "TimeGained": "timedelta64[ns]",
    "GainedBy": "string",
    "OrderChanged": "boolean",
    "Neutralised": "boolean",
}


_CLEAR = {"GF", "FF"}
_NEUTRAL = (FLAG_STATUS.keys() - _CLEAR) | {"VSC"}


def _neutralised(flags: pd.Series) -> bool | None:
    """Interpret whole finish-line codes in one window, including compound flags."""
    codes: set[str] = set()
    for flag in flags.unique():
        if flag.strip():
            codes.update(re.findall(r"[A-Z0-9]+", flag.upper()) or [flag])
    if codes & _NEUTRAL:
        return True
    if codes and codes <= _CLEAR:
        return False
    return None


def _clock_offsets(laps: pd.DataFrame) -> pd.Series:
    """Accumulate time omitted by the session clock on consecutive laps."""
    car = laps["CarNumber"]
    previous = laps.groupby(car)[["LapNumber", "Time"]].shift()
    consecutive = (laps["LapNumber"] - previous["LapNumber"]).eq(1)
    lost = laps["LapTime"] - (laps["Time"] - previous["Time"])
    lost = lost.where(consecutive & (lost > pd.Timedelta("1s")), pd.Timedelta(0))
    return lost.groupby(car).cumsum()


def _gap_limit(value: str | float | pd.Timedelta) -> pd.Timedelta:
    message = "max_gap must be a positive duration or number of seconds"
    try:
        limit = _duration(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(message) from exc
    if pd.isna(limit) or limit <= pd.Timedelta(0):
        raise ValueError(message)
    return limit


_Crossing = tuple[str, int]


def _straddles_reset(
    offsets: dict[_Crossing, pd.Timedelta], a: str, b: str, lap: int
) -> bool:
    """Did one car cross before a clock reset and the other after it?"""
    if offsets[a, lap] == offsets[b, lap]:
        return False
    if offsets[a, lap] > offsets[b, lap]:
        a, b = b, a
    if (a, lap + 1) in offsets:
        return offsets[a, lap + 1] == offsets[b, lap]
    # Without a next crossing for a, check whether b just left a's clock offset.
    return offsets[a, lap] == offsets.get((b, lap - 1))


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
    either completes the next lap. The same test applies at the closing line.
    When the earlier finisher's next crossing is missing, lapping cannot be
    confirmed there and the exchange is kept.

    On consecutive laps, any excess of ``LapTime`` over the elapsed increment
    above one second is added back to this and later crossings of that car.
    A missing lap or lap time can hide a clock reset. A gap across a shared
    reset is excluded even if neither car completed another lap during it.

    ``GapBefore`` and ``GapAfter`` are elapsed ``Time`` of ``FirstCar`` minus that
    of ``SecondCar`` at equal lap count, on ``FirstLap - 1`` and ``SecondLap + 1``
    respectively. Positive means the first stopper is behind. ``TimeGained`` is
    the absolute change, credited to ``GainedBy`` (missing for zero change).
    Only a strict sign reversal counts as ``OrderChanged``.

    Both cars need a timed crossing on every lap in that inclusive window and
    no other stop there. For each pair, the earliest qualifying exchange takes
    precedence and neither visit is reused against that rival. A stop can appear
    against many rivals. ``Adjacent`` is true if no other car of that class crossed
    strictly between them at the opening lap count.

    This reports what happened, not why. Traffic, stop length and neutralisations
    also move the gap. ``Neutralised`` marks a known yellow, slow zone, Code 60,
    FCY, safety car (including VSC) or red flag recorded by any car from the
    earlier opening crossing through the later closing crossing. It is false
    for GF/FF alone and missing for no observations or unresolved codes.
    A neutralisation between observations can go undetected.

    Raises ``ValueError`` unless ``max_laps`` is a positive integer and
    ``max_gap`` is a positive duration.
    """
    if isinstance(max_laps, bool) or not isinstance(max_laps, Integral) or max_laps < 1:
        raise ValueError("max_laps must be a positive integer")
    limit = _gap_limit(max_gap)
    laps = _typed_laps(
        source,
        required=("Time",),
        optional=("Class", "PitInTime", "TrackStatus", "LapTime"),
    )
    if laps is None or laps["PitInTime"].isna().all():
        return _empty(_DTYPES)

    number = laps["LapNumber"]
    valid = laps["CarNumber"].notna() & number.ge(1) & number.mod(1).eq(0)
    if not valid.any():
        return _empty(_DTYPES)
    # Even crossings without a usable lap number can record a flag.
    laps["_Offset"] = _clock_offsets(laps[valid]).reindex(
        laps.index, fill_value=pd.Timedelta(0)
    )
    laps["Time"] += laps["_Offset"]
    flags = laps.set_index("Time")["TrackStatus"].dropna().sort_index()
    laps = laps[valid & laps["Class"].notna()].astype({"LapNumber": "int64"})
    laps = laps.drop_duplicates(["CarNumber", "LapNumber"], keep=False)
    zero = pd.Timedelta(0)
    rows = []
    for klass, group in laps.groupby("Class"):
        crossings = group.set_index(["CarNumber", "LapNumber"])
        times = crossings["Time"].to_dict()
        offsets = crossings["_Offset"].to_dict()
        ranks = (
            crossings["Time"].groupby(level="LapNumber").rank(method="dense").to_dict()
        )
        visits = group.loc[group["PitInTime"].notna(), ["CarNumber", "LapNumber"]]
        stops = set(visits.itertuples(index=False, name=None))
        # A later stop could otherwise become the first stop in a second
        # exchange with the same rival. Other rivals remain eligible.
        used = set()
        for a, first, b, second in _candidates(stops, times, max_laps):
            if (a, first, b) in used:
                continue
            start, end = first - 1, second + 1
            if any(_straddles_reset(offsets, a, b, lap) for lap in (start, end)):
                continue
            opening = times[a, start], times[b, start]
            before = opening[0] - opening[1]
            if abs(before) >= limit or max(opening) >= min(
                times[a, first], times[b, first]
            ):
                continue
            closing = times[a, end], times[b, end]
            leader = a if closing[0] < closing[1] else b
            following = times.get((leader, end + 1))
            if following is not None and following <= max(closing):
                continue
            after = closing[0] - closing[1]
            gain = before - after
            window = flags.loc[min(opening) : max(closing)]
            rows.append(
                {
                    "Class": klass,
                    "FirstCar": a,
                    "SecondCar": b,
                    "FirstLap": first,
                    "SecondLap": second,
                    "Adjacent": abs(ranks[a, start] - ranks[b, start]) <= 1,
                    "GapBefore": before,
                    "GapAfter": after,
                    "TimeGained": abs(gain),
                    "GainedBy": a if gain > zero else b if gain < zero else pd.NA,
                    "OrderChanged": before < zero < after or after < zero < before,
                    "Neutralised": _neutralised(window),
                }
            )
            used.add((b, second, a))

    if not rows:
        return _empty(_DTYPES)
    table = pd.DataFrame(rows).astype(_DTYPES)
    return table.sort_values("FirstLap", kind="stable", ignore_index=True)
