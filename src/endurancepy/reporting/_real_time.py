"""The real time of each crossing of the line, by the clocks that agree on it.

Three clocks time a crossing. The session clock can stop under a red flag, then give
the same times again. The lap times keep running, and so does the time of day. Any
value can be missing or wrong: a time counts when two clocks agree on it.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import NamedTuple

import pandas as pd

from endurancepy._clock import CLOCK_TOLERANCE, real_order
from endurancepy.core import Laps
from endurancepy.track_status import status_for_flag

_DAY = 86400.0
#: Two clocks that differ by less than this, in seconds, agree.
_CLOSE = CLOCK_TOLERANCE.total_seconds()
_MINUTE = 60.0
#: The first lap can be timed from the line, up to so long after the start.
_GRID = 60.0
#: With more crossings without a proven time, in proportion, none is used.
_FEW = 0.05


class _Lap(NamedTuple):
    """What the clocks say of a lap, in seconds. A missing value is not a number."""

    number: float
    lap_time: float
    elapsed: float
    hour: float


class _Evidence(NamedTuple):
    """What all the cars tell of the clocks."""

    #: The time of day at the start, or not a number.
    start: float
    #: How close a time of day has to be: it can be known to the minute only.
    precision: float
    #: What the session clock had lost at some point of the race, as two cars show.
    losses: tuple[float, ...]
    #: Whether the session clock can have stopped without any other sign.
    can_stop: bool
    #: Until when a car shows that the session clock has never stopped.
    steady: float


def in_real_time(laps: Laps) -> Laps | None:
    """The laps with their real times since the start, or ``None`` if not proven.

    A crossing that the clocks do not agree on has no time. Another one can have a
    time without an elapsed one, as the other clocks tell it.
    """
    if laps.empty:
        return laps
    ordered = laps.sort_values(["CarNumber", "LapNumber"], kind="stable")
    clocks = pd.DataFrame(
        {
            "Car": ordered["CarNumber"],
            "Lap": ordered["LapNumber"].astype("float64"),
            "LapTime": ordered["LapTime"].dt.total_seconds(),
            "Elapsed": ordered["Time"].dt.total_seconds(),
            "Hour": (ordered["Hour"].astype("float64") * 3600).round(3)
            if "Hour" in ordered
            else float("nan"),
        }
    )
    evidence = _evidence(clocks, ordered["TrackStatus"])
    times: list[float] = []
    for _, car in clocks.groupby("Car", sort=False):
        rows = car[["Lap", "LapTime", "Elapsed", "Hour"]].itertuples(index=False)
        times += _follow((_Lap(*row) for row in rows), evidence)
    real = pd.Series(times, index=clocks.index, dtype="float64")
    if _is_refuted(clocks, real, evidence):
        return None
    found = pd.to_timedelta((real * 1000).round(), unit="ms")
    return laps.assign(Time=found.loc[laps.index].astype(laps["Time"].dtype))


def crossing_order(laps: Laps) -> tuple[pd.Series, bool]:
    """Like ``real_order``; the clocks can also prove that none has stopped."""
    order, certain = real_order(laps, laps)
    if not certain and (real := in_real_time(laps)) is not None:
        same = (real["Time"] - laps["Time"]).abs().le(CLOCK_TOLERANCE)
        certain = bool((same | laps["Time"].isna()).all())
    return order, certain


def _evidence(clocks: pd.DataFrame, flags: pd.Series) -> _Evidence:
    car, hour, elapsed = clocks["Car"], clocks["Hour"], clocks["Elapsed"]
    # The time of each crossing by the lap times, if the car has all of them.
    whole = clocks["Lap"].eq(clocks.groupby("Car").cumcount() + 1)
    whole = (whole & clocks["LapTime"].notna()).groupby(car).cummin()
    driven = clocks["LapTime"].fillna(0).groupby(car).cumsum().where(whole)

    # Some files give the time of day to the minute.
    coarse = (hour.dropna() % _MINUTE).eq(0).mean() > 0.5
    precision = _MINUTE if coarse else _CLOSE
    # The session clock gives a later start once it has stopped.
    starts = pd.concat([hour - driven, hour - elapsed]) % _DAY
    if len(known := starts.dropna().sort_values()):
        gaps = known.diff().fillna(known.iloc[0] + _DAY - known.iloc[-1])
        first = known.iloc[gaps.argmax()]  # around the clock
        starts = (starts - first) % _DAY
        levels = _shared(starts, pd.concat([car, car]), precision)
        # Else most of the laps that have one.
        most = starts.round().mode().iloc[0] if starts.count() > 1 else float("nan")
        start = (first + (levels[0] if levels else most)) % _DAY
        # The session clock alone does not tell what it lost before the first lap.
        apart = (hour - driven - start + _DAY / 2) % _DAY - _DAY / 2
        if apart.notna().any() and apart.dropna().lt(-precision).all():
            start = float("nan")
    else:
        start = float("nan")

    lost, cars = driven - elapsed, car
    if not coarse:
        by_hour = (hour - start - elapsed + _DAY / 2) % _DAY - _DAY / 2
        lost, cars = pd.concat([by_hour, lost]), pd.concat([car, car])
    red = flags.map(status_for_flag, na_action="ignore").eq("RedFlag").any()
    set_back = elapsed.dropna().groupby(car).diff().lt(-_CLOSE).any()
    can_stop = bool(red or set_back)
    # One car alone repeats its own errors: it needs another sign of a stoppage.
    shared = _shared(lost, cars, _CLOSE) if can_stop or car.nunique() > 1 else []
    # That clock can lose time, but never gain any.
    losses = tuple(time for time in shared if time >= -_CLOSE)
    # A car has lost nothing up to there, by all its lap times.
    never = not can_stop and max(losses, default=_DAY) <= _CLOSE
    whole = elapsed[(driven - elapsed).abs().le(_CLOSE)]
    steady = float(whole.max()) if never and len(whole) else 0.0
    return _Evidence(start, precision, losses, can_stop, steady)


def _shared(values: pd.Series, car: pd.Series, apart: float) -> list[float]:
    """The values on which two cars agree, or two laps of the only one."""
    table = pd.DataFrame({"Value": values.array, "Car": car.array}).dropna()
    table = table.sort_values("Value")
    groups = table.groupby(table["Value"].diff().gt(apart).cumsum())
    alone = car.nunique() == 1
    seen = groups["Car"].size() if alone else groups["Car"].nunique()
    return groups["Value"].median()[seen > 1].tolist()


def _follow(laps: Iterable[_Lap], evidence: _Evidence) -> list[float]:
    """The real times of the crossings of a car, from the start."""
    unknown = float("nan")
    times: list[float] = []
    # The last known crossing, and the lap times since then.
    number, real, elapsed, driven = 0.0, 0.0, 0.0, 0.0
    doubtful: tuple[float, ...] = ()
    for lap in laps:
        driven += lap.lap_time if lap.number == number + 1 else unknown
        number = lap.number
        by_hour = (lap.hour - evidence.start - real + _DAY / 2) % _DAY - _DAY / 2
        # The previous crossing cannot be later than this one.
        by_hour = real + by_hour if by_hour >= -evidence.precision else unknown
        by_laps, by_clock = real + driven, real + lap.elapsed - elapsed
        if lap.number == 1 and lap.hour != lap.hour and 0 < by_clock - by_laps <= _GRID:
            by_laps = by_clock
        found, sure = _agreed(by_hour, by_laps, by_clock, lap.elapsed, evidence)
        if found < real - _CLOSE:
            found = unknown  # that clock has gone back
        precise = by_hour if evidence.precision == _CLOSE else unknown
        steady = by_clock if lap.elapsed <= evidence.steady else unknown
        for time in (precise, found, steady) if doubtful else ():
            before = time - lap.lap_time
            if any(abs(before - other) <= _CLOSE for other in doubtful):
                # This lap tells which clock was right at the previous crossing.
                times[-1], found = before, time
                break
        times.append(found)
        doubtful = () if sure else (by_hour, by_laps, by_clock)
        if found == found:
            # Without a session time, that clock went on as far as we know.
            clock = (
                elapsed + found - real if lap.elapsed != lap.elapsed else lap.elapsed
            )
            real, elapsed, driven = found, clock, 0.0
    return times


def _agreed(
    by_hour: float, by_laps: float, by_clock: float, elapsed: float, clocks: _Evidence
) -> tuple[float, bool]:
    """The time that two clocks give, or the only one, and whether that is certain."""
    precise = by_hour if clocks.precision == _CLOSE else float("nan")
    pairs = ((by_clock, by_laps), (by_clock, precise), (by_laps, precise))
    close = [pair for pair in pairs if abs(pair[0] - pair[1]) <= _CLOSE]
    if close:
        return min(close, key=lambda pair: round(abs(pair[0] - pair[1]), 3))[0], True
    # Other cars show what the session clock had lost: it is the second one.
    for time in (precise, by_laps):
        if any(abs(time - elapsed - lost) <= _CLOSE for lost in clocks.losses):
            return time, False  # a wrong time can match by chance
    for time in (by_clock, by_laps):
        if abs(time - by_hour) <= clocks.precision:
            return time, True
    known = [time for time in (precise, by_laps, by_clock) if time == time]
    if len(known) != 1 or (known[0] == by_clock and clocks.can_stop):
        return float("nan"), False
    return known[0], True


def _is_refuted(clocks: pd.DataFrame, real: pd.Series, evidence: _Evidence) -> bool:
    """Whether several values contradict these times, or too few times are proven."""
    unproven = int((real.isna() & clocks["Elapsed"].notna()).sum())
    if unproven > max(1, _FEW * len(clocks)):
        return True
    ahead = (clocks["Hour"] - evidence.start - real + _DAY / 2) % _DAY - _DAY / 2
    if ahead.abs().gt(evidence.precision).sum() > 1:
        return True
    # A lap cannot last longer than the race: its start is missing.
    return bool((clocks["LapTime"] - real).gt(_CLOSE).sum() > 1)
