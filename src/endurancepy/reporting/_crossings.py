"""The crossings of the line: which ones belong to the race, and what they prove.

A crossing can lack its elapsed time. A comparison with it is false, whatever the
truth: what cannot be put in order is unknown here, never proven.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator

import pandas as pd

from endurancepy._clock import (
    CLOCK_TOLERANCE,
    real_order,
)
from endurancepy.core import Laps, SessionResults
from endurancepy.track_status import status_for_flag

#: Stands for the time of what comes after the last known crossing.
NEVER = pd.Timedelta.max
_ZERO = pd.Timedelta(0)
_MINUTE = pd.Timedelta(minutes=1)
_DAY = pd.Timedelta(days=1)


def under(laps: Laps, status: str) -> pd.Series:
    """Whether each lap ended under a status; an unknown flag is not that one."""
    seen = laps["TrackStatus"].map(status_for_flag, na_action="ignore")
    return seen.eq(status).fillna(False).astype(bool)


def rerank(laps: Laps, classes: pd.Series, all_laps: Laps) -> Laps:
    """Recompute positions and gaps after trimming laps or reconciling classes.

    Even a lap after the flag can confirm a clock stoppage. Establish the order
    on the full session, then keep only the crossings that count for the race.
    """
    from endurancepy.alkamel.analysis import _derive_gaps, _derive_positions

    table = pd.DataFrame(laps).assign(Class=classes).reset_index(drop=True)
    order, _ = real_order(all_laps, all_laps)
    order = order.loc[laps.index].reset_index(drop=True)
    _derive_positions(table, order)
    _derive_gaps(table, order)
    return Laps(table.astype(laps.dtypes.to_dict()), session=laps.session)


def until_the_flag(laps: Laps) -> Laps:
    """Exclude laps after each car's first chequered flag, retaining the row indices."""
    flagged = laps[under(laps, "Chequered")].groupby("CarNumber")["LapNumber"].min()
    after = laps["LapNumber"] > laps["CarNumber"].map(flagged).astype("float64")
    return laps[~after] if after.any() else laps


def bounds(laps: Laps) -> pd.DataFrame:
    """The times of the car around each lap, ``After`` and ``Before``.

    Both are the time of the lap itself when it is known. Otherwise the crossing was
    after the first one and before the second one.
    """
    ordered = laps.sort_values(["CarNumber", "LapNumber"], kind="stable")
    times = ordered["Time"].groupby(ordered["CarNumber"])
    around = pd.DataFrame({"After": times.ffill(), "Before": times.bfill()})
    return around.fillna({"After": pd.Timedelta(0), "Before": NEVER}).loc[laps.index]


def in_real_time(laps: Laps) -> Laps | None:
    """The laps with their real times since the start, or ``None`` if not proven.

    The session clock can stop under a red flag, then give the same times again. The
    dates of the laps tell the real times, else the times of day, else the lap times.
    They also give the time of most laps that have no session time.
    """
    if laps.empty:
        return laps
    ordered = laps.sort_values(["CarNumber", "LapNumber"], kind="stable")
    driven = _driven(ordered)
    for times in _clocks(ordered, driven):
        # One time of day can be wrong, unless a lap time can be the wrong one.
        shift = _shift(ordered, times, wrong=0 if times is driven else 1)
        if shift is None or _too_short(ordered, times, shift, driven):
            continue
        real = _completed(ordered, times, shift)
        if (real.isna() & ordered["Time"].notna()).any():
            continue
        if _loss_is_doubtful(ordered, real, shift):
            continue
        return laps.assign(Time=real.loc[laps.index].astype(laps["Time"].dtype))
    return None


def _clocks(laps: Laps, driven: pd.Series) -> Iterator[pd.Series]:
    """The real times that each clock gives, the best first. Some can be missing."""
    timed = laps["Time"].notna()
    if not timed.any():
        yield driven
        yield laps["Time"]
        return
    if laps.session is not None:
        dates = laps["LapStartDate"] + laps["LapTime"] - laps.session._clock.start
        if dates.notna().any():
            yield dates
    order, certain = real_order(laps, laps)
    # Without the time of day, nothing tells that the clock stopped under a red flag.
    seen = _time_of_day(laps)[timed].notna().mean() > 0.5
    if certain and (seen or not under(laps, "RedFlag").any()):
        yield order
    if driven.notna().all():
        yield driven


def _driven(laps: Laps) -> pd.Series:
    """The time of each crossing by the lap times, if the car has all of them."""
    car = laps["CarNumber"]
    known = laps["LapTime"].notna() & laps["LapNumber"].eq(
        laps.groupby("CarNumber").cumcount() + 1
    )
    total = laps["LapTime"].fillna(_ZERO).groupby(car).cumsum()
    return total.where(known.groupby(car).cummin())


def _too_short(
    laps: Laps, times: pd.Series, shift: pd.Timedelta, driven: pd.Series
) -> bool:
    """Whether the lap times show that the race lasted longer than these times.

    One lap time can be wrong: the time of day of the lap then agrees with ``times``.
    """
    car = laps["CarNumber"]
    if (laps["LapTime"] - times).gt(CLOCK_TOLERANCE).sum() > 1:
        return True
    more = driven.groupby(car).ffill() - times
    agreed = more.where(_confirmed(laps, times, shift)).groupby(car).ffill()
    return bool((more - agreed.fillna(_ZERO)).gt(CLOCK_TOLERANCE).any())


def _confirmed(laps: Laps, times: pd.Series, shift: pd.Timedelta) -> pd.Series:
    """Whether the time of day of each lap agrees with these times."""
    hour = _time_of_day(laps)
    ahead = (hour - shift - times + _DAY / 2) % _DAY - _DAY / 2
    return ahead.abs().le(_MINUTE if _to_the_minute(hour) else CLOCK_TOLERANCE)


def _loss_is_doubtful(laps: Laps, real: pd.Series, shift: pd.Timedelta) -> bool:
    """Whether a wrong value can explain what the session clock seems to have lost.

    It has lost nothing at the start and never catches up. If only one car shows a
    loss, a time of day has to confirm it.
    """
    lost, car = real - laps["Time"], laps["CarNumber"]
    known = lost.dropna()
    if lost.min() > CLOCK_TOLERANCE:
        return True
    if known.groupby(car[known.index]).diff().lt(-CLOCK_TOLERANCE).any():
        return True
    most = lost.groupby(car).max().dropna().nlargest(2)
    if len(most) < 2:
        return False
    alone = lost.gt(most.iloc[1] + CLOCK_TOLERANCE)
    return bool(alone.any() and not (alone & _confirmed(laps, real, shift)).any())


def _shift(laps: Laps, times: pd.Series, *, wrong: int) -> pd.Timedelta | None:
    """The time of day at the start: ``NaT`` if unknown, ``None`` if it varies.

    More than ``wrong`` times of day that differ show that the times are not real.
    """
    hour = _time_of_day(laps)
    shifts = ((hour - times) % _DAY).dropna()
    if shifts.empty:
        return pd.NaT
    around = (shifts - shifts.iloc[0] + _DAY / 2) % _DAY
    middle = around.median()
    limit = _MINUTE if _to_the_minute(hour) else CLOCK_TOLERANCE
    if (around - middle).abs().gt(limit).sum() > wrong:
        return None
    return (middle + shifts.iloc[0] - _DAY / 2) % _DAY


def _time_of_day(laps: Laps) -> pd.Series:
    if "Hour" not in laps:  # removed by the user
        return pd.Series(pd.NaT, index=laps.index, dtype="timedelta64[ns]")
    return pd.to_timedelta((laps["Hour"] * 3_600_000).round(), unit="ms")


def _to_the_minute(hour: pd.Series) -> bool:
    return bool((hour.dropna() % _MINUTE).lt(pd.Timedelta(milliseconds=2)).all())


def _completed(laps: Laps, times: pd.Series, shift: pd.Timedelta) -> pd.Series:
    """The times, with those of other laps from the time of day and the lap times.

    A time that they do not agree on, or that is not between those of the car around
    it, stays unknown.
    """
    car, missing = laps["CarNumber"], times.isna()
    if not missing.any():
        return times
    around = bounds(laps.assign(Time=times))
    hour = _time_of_day(laps)
    if _to_the_minute(hour):  # not precise enough
        hour = hour.mask(hour.notna())
    # A crossing that seems earlier than the previous one is not a day later.
    since = (hour - shift - around["After"] + _DAY / 2) % _DAY - _DAY / 2
    by_hour = around["After"] + since
    # From the last known crossing, as long as all the lap times are known.
    follows = laps["LapNumber"].groupby(car).diff().eq(1) & laps["LapTime"].notna()
    chain = [car, (~follows | ~missing).groupby(car).cumsum()]
    lasted = laps["LapTime"].where(missing, _ZERO).fillna(_ZERO).groupby(chain).cumsum()
    by_laps = times.groupby(chain).transform("first") + lasted
    by_laps = by_laps.fillna(_driven(laps))
    agreed = ~(by_hour - by_laps).abs().gt(CLOCK_TOLERANCE)
    found = by_hour.fillna(by_laps).where(agreed)
    return times.fillna(found.where(found.between(around["After"], around["Before"])))


def crossing_order(laps: Laps) -> tuple[pd.Series, bool]:
    """Like ``real_order``; lap times can also prove that the clock never stopped."""
    order, certain = real_order(laps, laps)
    if not certain and (real := in_real_time(laps)) is not None:
        certain = not (real["Time"] - laps["Time"]).abs().gt(CLOCK_TOLERANCE).any()
    return order, certain


def ended_under_red(laps: Laps) -> bool:
    """Whether the race is proven to end under a red flag: its result is counted back.

    Every other crossing must come before that flag: by its lap for a car that saw
    it, and else by its real time, as the session clock can go back at a restart.
    """
    stopped = under(laps, "RedFlag")
    red = laps[stopped]
    if red.empty:
        return False
    last = laps["CarNumber"].map(red.groupby("CarNumber")["LapNumber"].max())
    last = last.astype("float64")
    before = laps["LapNumber"].lt(last)
    if (ordered := in_real_time(laps)) is not None:
        end = ordered.loc[stopped, "Time"].max()
        before = before.where(last.notna(), bounds(ordered)["Before"].le(end))
    return bool(before[~stopped].all())


def last_laps(laps: Laps) -> Laps:
    ordered = laps.sort_values("LapNumber", kind="stable")
    return ordered.drop_duplicates("CarNumber", keep="last")


def retired(results: SessionResults) -> set[str]:
    """The cars that the results say to have stopped before the end."""
    status = results["Status"].astype("string").str.strip().str.casefold()
    out = status.isin(["retired", "did not finish", "dnf"])
    return set(results.loc[out, "CarNumber"].dropna())


def end_is_timed(laps: Laps, stopped: Collection[str] = ()) -> bool:
    """Whether the last crossing of the race is proven to have a time.

    The last lap of a car can lack one if the race went on, up to a chequered flag
    whose time is known: the car had ``stopped`` before, or its flag was another one.
    """
    last = last_laps(laps)
    flagged = laps.loc[under(laps, "Chequered"), "Time"].notna().any()
    earlier = last["TrackStatus"].notna() & ~under(last, "Chequered")
    earlier |= last["CarNumber"].isin(stopped)
    return bool((last["Time"].notna() | (earlier & flagged)).all())


def lost_at_the_end(laps: Laps) -> pd.Series:
    """What the session clock had lost when each car ended its last lap."""
    order, _ = real_order(laps, laps)
    last = last_laps(laps)
    lost = (order - laps["Time"]).loc[last.index]
    return lost.set_axis(last["CarNumber"])


def with_known_leaders(laps: Laps, *, in_class: bool) -> Laps:
    """The laps without the positions of those whose first car is not certain.

    A car without a time on a lap may have ended it first, unless its previous time is
    already later than the first known one. No first car is certain if the session
    clock stopped and the laps do not prove the real order.
    """
    column = "PositionInClass" if in_class else "Position"
    order, certain = crossing_order(laps)
    if not certain:
        return laps.assign(**{column: laps[column].mask(laps[column].notna())})
    if laps["Time"].notna().all():
        return laps
    timed = laps.assign(Time=order.astype(laps["Time"].dtype))
    keys = [laps["LapNumber"], laps["Class"].fillna("")][: 1 + in_class]
    first = timed["Time"].groupby(keys).transform("min")
    after = bounds(timed)["After"].where(laps["Time"].isna())
    doubtful = after.groupby(keys).transform("min") < first
    return laps.assign(**{column: laps[column].mask(doubtful)})
