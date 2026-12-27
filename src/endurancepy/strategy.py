"""Race-craft / strategy analysis derived from the laps (milestone 0.4.0).

Endurance racing is won and lost on strategy, so this module turns the lap table
into the artefacts an analyst reaches for first. It starts with pit stops; stint
degradation, on-track gaps and battle detection follow.
"""

from __future__ import annotations

from numbers import Real
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from endurancepy._clock import real_order
from endurancepy._types import LAPS_COLUMNS
from endurancepy.logger import LOGGER

if TYPE_CHECKING:
    from endurancepy.core import Laps, Session

__all__ = [
    "battles",
    "driver_summary",
    "fuel_corrected",
    "lead_changes",
    "pit_stops",
    "stint_summary",
    "time_lost",
]

#: Columns (and dtypes) of the pit-stop table returned by :func:`pit_stops`.
_PIT_STOP_DTYPES: dict[str, str] = {
    "CarNumber": "string",
    "Lap": "Int64",
    "Stint": "Int64",
    "PitTime": "timedelta64[ns]",
    "Class": "string",
    "Manufacturer": "string",
    "TeamName": "string",
    "PosBefore": "Int64",  # overall position on the lap before the stop
    "PosAfter": "Int64",  # overall position `settle` laps after the stop
    "PlacesGained": "Int64",  # PosBefore - PosAfter (+ = undercut/overcut worked)
}

#: Columns (and dtypes) of the stint table returned by :func:`stint_summary`.
_STINT_DTYPES: dict[str, str] = {
    "CarNumber": "string",
    "Stint": "Int64",
    "Class": "string",
    "Driver": "string",
    "Laps": "Int64",
    "StartLap": "Int64",
    "EndLap": "Int64",
    "BestLap": "timedelta64[ns]",
    "MedianLap": "timedelta64[ns]",
    "Degradation": "float64",  # lap-time trend, seconds per lap (+ = slowing)
}

#: Columns (and dtypes) of the driver table returned by :func:`driver_summary`.
_DRIVER_DTYPES: dict[str, str] = {
    "CarNumber": "string",
    "Driver": "string",
    "Class": "string",
    "Laps": "Int64",
    "TimeInCar": "timedelta64[ns]",
    "BestLap": "timedelta64[ns]",
    "MedianLap": "timedelta64[ns]",
    "Consistency": "float64",  # std-dev of clean lap times, in seconds
}


#: Columns (and dtypes) of the lead table returned by :func:`lead_changes`.
_LEAD_DTYPES: dict[str, str] = {
    "Class": "string",
    "Leader": "string",
    "FromLap": "Int64",
    "ToLap": "Int64",
    "Laps": "Int64",
}

#: Columns (and dtypes) of the table returned by :func:`time_lost`.
_TIME_LOST_DTYPES: dict[str, str] = {
    "CarNumber": "string",
    "Class": "string",
    "Laps": "Int64",
    "Reference": "timedelta64[ns]",
    "TimeLost": "timedelta64[ns]",
}

#: Columns (and dtypes) of the battle table returned by :func:`battles`.
_BATTLE_DTYPES: dict[str, str] = {
    "Class": "string",
    "CarA": "string",
    "CarB": "string",
    "FromLap": "Int64",
    "ToLap": "Int64",
    "Laps": "Int64",
    "MinGap": "timedelta64[ns]",
    "MeanGap": "timedelta64[ns]",
}


def _car_key(car: str) -> tuple[int, int, str]:
    """Sort key putting numeric car numbers first, in numeric order."""
    text = str(car)
    return (0, int(text), text) if text.isdecimal() else (1, 0, text)


def _empty(dtypes: dict[str, str]) -> pd.DataFrame:
    return pd.DataFrame({name: [] for name in dtypes}).astype(dtypes)


def _duration(value: str | float | pd.Timedelta) -> pd.Timedelta:
    """A user-given duration; bare numbers are seconds (not pandas' nanoseconds)."""
    # numpy registers its durations as numbers.
    if isinstance(value, Real) and not isinstance(value, np.timedelta64):
        return pd.Timedelta(seconds=float(value))
    return pd.Timedelta(value)


def _laps_frame(source: Any) -> pd.DataFrame:
    """Accept a Session (use its ``laps``) or a Laps/DataFrame directly."""
    laps = getattr(source, "laps", source)
    return pd.DataFrame(laps)


def _typed_laps(
    source: Any, *, required: tuple[str, ...], optional: tuple[str, ...] = ()
) -> pd.DataFrame | None:
    """The requested lap columns with their schema dtypes, in lap order.

    Returns ``None`` when a ``required`` column is absent; laps with no value in
    a required column are dropped. Absent ``optional`` columns come back empty,
    so tables can be built from old caches and hand-made frames alike. The input
    is never modified and its index is ignored.
    """
    frame = _laps_frame(source)
    if not set(required) <= set(frame.columns):
        return None
    names = dict.fromkeys(("CarNumber", "LapNumber", *required, *optional))
    index = pd.RangeIndex(len(frame))
    columns = {}
    for name in names:
        dtype = LAPS_COLUMNS[name]
        if name in frame and frame[name].notna().any():
            columns[name] = pd.Series(frame[name].array, index=index).astype(dtype)
        else:
            # An all-missing column may have any dtype, including one that does
            # not cast (NaT is a datetime to pandas), so it is rebuilt as well.
            columns[name] = pd.Series(None, index=index, dtype=dtype)
    laps = pd.DataFrame(columns)
    if "TrackStatus" in laps:
        laps["_FullyGreen"] = _is_fully_green(laps)  # needs the laps dropped next
    laps = laps.dropna(subset=list(required))
    laps = laps.sort_values("LapNumber", kind="stable")
    _warn_if_repeated(laps)
    return laps


def _warn_if_repeated(laps: pd.DataFrame) -> None:
    known = laps[["CarNumber", "LapNumber"]].dropna()
    repeated = int(known.duplicated().sum())
    if repeated:
        LOGGER.warning(
            "%d laps share their car and lap number with another one. Were several "
            "sessions concatenated? Analyse one session at a time.",
            repeated,
        )


def _is_clean(laps: pd.DataFrame) -> pd.Series:
    """Timed laps with no pit in/out — representative of pure pace."""
    return (
        laps["LapTime"].notna() & laps["PitInTime"].isna() & laps["PitOutTime"].isna()
    )


def _is_green(laps: pd.DataFrame) -> pd.Series:
    """Laps that crossed the line under a green flag."""
    return laps["TrackStatus"].str.upper().eq("GF").fillna(False).astype(bool)


def _is_fully_green(laps: pd.DataFrame) -> pd.Series:
    """Laps that also *started* under green, opening lap excluded.

    The timing data only has the flag at the finish line, so the first lap after
    a neutralisation reads green although most of it was slow. The lap before must
    therefore be present and green: a lap filtered out proves nothing. When the
    source records no flag at all, every lap but the first qualifies.
    """
    raced = laps["LapNumber"].ne(1)
    if laps["TrackStatus"].isna().all():
        return raced
    green = _is_green(laps) & laps["LapNumber"].notna()
    line = pd.MultiIndex.from_arrays([laps["CarNumber"], laps["LapNumber"]])
    start = pd.MultiIndex.from_arrays([laps["CarNumber"], laps["LapNumber"] - 1])
    return raced & green & start.isin(line[green])


#: Lap columns needed by :func:`_pace_table`.
_PACE_COLUMNS = ("Class", "LapTime", "PitInTime", "PitOutTime", "TrackStatus")


def _pace_table(laps: pd.DataFrame, keys: list[str], *, green_only: bool) -> Any:
    """Laps, span and pace statistics per ``keys`` group, indexed by ``keys``."""
    clean = _is_clean(laps)
    if green_only:
        clean &= laps["_FullyGreen"]
        used = clean
    else:
        has_clean = clean.groupby([laps[key] for key in keys]).transform("any")
        used = clean | (~has_clean & laps["LapTime"].notna())
    # Aggregate the used laps only: pandas 2.0 counts NaT in a grouped median.
    seconds = laps["LapTime"].dt.total_seconds()
    pace = laps.assign(_Seconds=seconds, _Clean=clean)[used]
    # (x, y) of the clean laps, centred on the group mean.
    fitted = pace[pace["_Clean"] & pace["LapNumber"].notna()]
    grouped = fitted.groupby(keys)
    x = fitted["LapNumber"] - grouped["LapNumber"].transform("mean")
    y = fitted["_Seconds"] - grouped["_Seconds"].transform("mean")
    sums = (
        fitted[keys].assign(xy=x * y, xx=x * x).groupby(keys)[["xy", "xx"]].sum()
    )  # least-squares slope = sum(xy) / sum(xx), 0 / 0 = NaN for a single lap

    table = laps.groupby(keys, sort=True).agg(
        Class=("Class", "last"),
        Laps=("CarNumber", "size"),
        StartLap=("LapNumber", "min"),
        EndLap=("LapNumber", "max"),
    )
    figures = pace.groupby(keys).agg(
        BestLap=("LapTime", "min"),
        MedianLap=("LapTime", "median"),
        Consistency=("_Seconds", "std"),
    )
    return table.join(figures).assign(Degradation=sums["xy"] / sums["xx"])


def pit_stops(
    source: Laps | Session | pd.DataFrame, *, settle: int = 2
) -> pd.DataFrame:
    """One row per pit stop, derived from the laps.

    A stop is an in-lap (a lap crossing the line in the pits). Each row gives the
    car, the in-lap number, the stint that just ended, the reported time in the
    pits (``PitTime``, may be ``NaT``), the car's class / manufacturer / team, and
    the overall position before the stop (`PosBefore`, the previous lap) versus
    ``settle`` laps after it (`PosAfter`). `PlacesGained = PosBefore - PosAfter` is
    a rough undercut/overcut outcome (positive = places gained across the stop).
    Ordered by lap then car.

    A car that retires in the pits has a last row with no `PosAfter`. Positions
    are not corrected for rivals' own stops: with staggered strategies part of
    `PlacesGained` is given back when they pit in turn.
    """
    details = ("Stint", "PitTime", "Class", "Manufacturer", "Team", "Position")
    laps = _typed_laps(
        source, required=("CarNumber",), optional=("PitInTime", *details)
    )
    if laps is None or laps["PitInTime"].isna().all():
        return _empty(_PIT_STOP_DTYPES)

    crossings = zip(laps["CarNumber"], laps["LapNumber"], strict=True)
    positions = dict(zip(crossings, laps["Position"], strict=True))
    table = laps[laps["PitInTime"].notna()].rename(
        columns={"LapNumber": "Lap", "Team": "TeamName"}
    )

    def position(offset: int) -> pd.Series:
        wanted = zip(table["CarNumber"], table["Lap"] + offset, strict=True)
        found = [positions.get(crossing, np.nan) for crossing in wanted]
        return pd.Series(found, index=table.index, dtype="float64")

    before, after = position(-1), position(settle)
    table = table.assign(
        PosBefore=before, PosAfter=after, PlacesGained=before - after
    ).sort_values(["Lap", "CarNumber"], kind="stable")
    return table[list(_PIT_STOP_DTYPES)].astype(_PIT_STOP_DTYPES).reset_index(drop=True)


def fuel_corrected(source: Laps | Session | pd.DataFrame, *, rate: float) -> pd.Series:
    """Fuel-correct each lap to its stint-start (full-tank) fuel load.

    Cars get lighter and faster through a stint; ``rate`` is how many **seconds
    per lap** of fuel that benefit is worth. The correction adds ``rate`` × (laps
    of fuel already burned) back onto each lap, so the returned lap times are
    comparable at a common fuel load — what's left is tyre degradation, traffic
    and driver pace. Returns a ``Timedelta`` Series aligned to the laps.

    Every stop is assumed to fill the tank and every lap to burn the same amount,
    neutralised laps included. Pass whole stints: the first lap *present* for a
    stint counts as its start, so filter the result rather than the input.
    """
    frame = _laps_frame(source)
    if not {"CarNumber", "LapNumber", "LapTime"} <= set(frame.columns):
        return pd.Series(pd.NaT, index=frame.index, dtype="timedelta64[ns]")
    by = ["CarNumber", "Stint"] if "Stint" in frame else ["CarNumber"]
    lap_number = frame["LapNumber"].astype("float64")
    stint_start = lap_number.groupby([frame[key] for key in by]).transform("min")
    burned = lap_number - stint_start  # laps of fuel used (0 at stint start)
    correction = pd.to_timedelta(rate * burned, unit="s")
    return (frame["LapTime"] + correction).astype("timedelta64[ns]")


def stint_summary(
    source: Laps | Session | pd.DataFrame, *, green_only: bool = True
) -> pd.DataFrame:
    """One row per ``(car, stint)``: pace and tyre/fuel degradation.

    For each stint: its driver(s), lap span, best and median lap over its clean
    laps (timed, no pit in/out), and **`Degradation`**, the least-squares slope of
    clean lap time vs lap-in-stint in seconds/lap (positive = slowing; ``NaN`` with
    fewer than two clean laps). Ordered by car then stint.

    By default best lap, median and slope use only laps that **started and ended
    under green**, without the opening lap (missing when a stint has none). A lap
    whose previous one is not in ``source`` is left out, its start is unknown; if
    the source records no flags, only the opening lap is left out.

    ``green_only=False`` also uses laps run under a safety car, FCY or red flag,
    which can dominate the slope and even flip its sign, and falls back to all
    timed laps when a stint has no clean one.

    The slope is an ordinary fit: over a handful of laps, or with one very slow
    lap (spin, repair, traffic), it is mostly noise, so check `Laps` first. Fuel
    burn-off is part of it; see :func:`fuel_corrected`.

    `BestLap` is the raw minimum, so it can be a lap the officials later deleted.
    The official best is only marked per car (`IsPersonalBest`), not per stint or
    driver: use :meth:`Laps.pick_fastest` on the laps of a car for it.
    """
    laps = _typed_laps(
        source, required=("CarNumber", "Stint"), optional=("Driver", *_PACE_COLUMNS)
    )
    if laps is None or laps.empty:
        return _empty(_STINT_DTYPES)

    keys = ["CarNumber", "Stint"]
    named = laps.dropna(subset=["Driver"]).drop_duplicates([*keys, "Driver"])
    table = _pace_table(laps, keys, green_only=green_only)
    drivers = named.groupby(keys)["Driver"].agg("; ".join)
    table["Driver"] = drivers.reindex(table.index).astype("string").fillna("")
    return table.reset_index()[list(_STINT_DTYPES)].astype(_STINT_DTYPES)


def driver_summary(
    source: Laps | Session | pd.DataFrame, *, green_only: bool = True
) -> pd.DataFrame:
    """One row per ``(car, driver)``: laps, time in car, pace and consistency.

    Pace stats (`BestLap`, `MedianLap`, `Consistency` = std-dev in seconds) are
    over clean laps (timed, no pit in/out); `TimeInCar` sums every timed lap the
    driver did, so the time of a stop goes to the driver who leaves the pits.
    Ordered by car then driver.

    By default the pace stats use only laps that **started and ended under
    green**, without the opening lap, as in :func:`stint_summary`. With
    ``green_only=False`` they include neutralised laps, so `Consistency` measures
    the race's neutralisations more than the driver. `BestLap` is the raw minimum
    there too, deleted laps included.
    """
    laps = _typed_laps(source, required=("CarNumber", "Driver"), optional=_PACE_COLUMNS)
    if laps is None or laps.empty:
        return _empty(_DRIVER_DTYPES)

    keys = ["CarNumber", "Driver"]
    table = _pace_table(laps, keys, green_only=green_only)
    table["TimeInCar"] = laps.groupby(keys)["LapTime"].sum(min_count=1)
    return table.reset_index()[list(_DRIVER_DTYPES)].astype(_DRIVER_DTYPES)


def lead_changes(
    source: Laps | Session | pd.DataFrame, *, in_class: bool = False
) -> pd.DataFrame:
    """Leadership periods over the race — one row per stint in the lead.

    Each row is a contiguous run of laps led by one car (``Leader``, ``FromLap``,
    ``ToLap``, ``Laps``); the transitions between rows are the lead changes. With
    ``in_class=True`` the lead is computed per class (``Class`` is set), otherwise
    overall (``Class`` is ``<NA>``). Ordered by first lap.

    The leader of a lap is the first car to complete it, so changes caused by pit
    stops count, and places swapped back before the line do not. A lap has one
    leader, even in a dead heat. Laps with no known leader are skipped: they do
    not end a run, but are not counted in ``Laps``.
    """
    column = "PositionInClass" if in_class else "Position"
    required = ("CarNumber", "LapNumber", column, *(("Class",) if in_class else ()))
    laps = _typed_laps(source, required=required, optional=("Class", "Time"))
    if laps is None:
        return _empty(_LEAD_DTYPES)
    leaders = laps[laps[column] == 1]
    if leaders.empty:
        return _empty(_LEAD_DTYPES)
    if not in_class:
        leaders = leaders.assign(Class=pd.NA).astype({"Class": "string"})

    leaders = leaders.sort_values(["Class", "LapNumber", "Time", "CarNumber"])
    leaders = leaders.drop_duplicates(["Class", "LapNumber"])
    table = (
        leaders.groupby(_runs(leaders, ["Class", "CarNumber"]))
        .agg(
            Class=("Class", "first"),
            Leader=("CarNumber", "first"),
            FromLap=("LapNumber", "min"),
            ToLap=("LapNumber", "max"),
            Laps=("LapNumber", "size"),
        )
        .astype(_LEAD_DTYPES)
    )
    return table.sort_values(["FromLap", "Class"]).reset_index(drop=True)


def _runs(rows: pd.DataFrame, columns: list[str]) -> pd.Series:
    """Number the runs of consecutive rows sharing the same ``columns``."""
    changed = pd.Series(False, index=rows.index)
    for name in columns:
        codes = pd.Series(pd.factorize(rows[name])[0], index=rows.index)
        changed |= codes.ne(codes.shift())
    return changed.cumsum()


def battles(
    source: Laps | Session | pd.DataFrame,
    *,
    within: str | float | pd.Timedelta = "1s",
    min_laps: int = 3,
    in_class: bool = True,
) -> pd.DataFrame:
    """Find on-track battles — pairs of cars running nose-to-tail.

    Two cars are "battling" while they are **adjacent in the order** (consecutive
    on elapsed time at equal lap count) and within ``within`` of each other for at
    least ``min_laps`` consecutive laps — regardless of who is ahead, so a
    position swap doesn't end the fight. With ``in_class=True`` the order is taken
    within each class. Returns one row per battle (the pair, lap span, and the
    closest / mean gap), ordered by first lap.

    ``within`` is a duration (``"1s"``, a ``Timedelta``) or a number of seconds.
    Gaps are measured at the finish line, whatever the flag: cars queueing behind
    a safety car also count as nose-to-tail. A third car slipping in between
    splits a battle in two.

    The session clock can stop during a red flag. Two cars that crossed the line on
    either side of the stoppage are not compared, if the laps prove their order.
    """
    keys = ["LapNumber", "Class"] if in_class else ["LapNumber"]
    laps = _typed_laps(source, required=("CarNumber", "Time", *keys))
    if laps is None or laps.empty:
        return _empty(_BATTLE_DTYPES)

    # Cars as integers in display order, to order pairs and break dead heats.
    cars = sorted(laps["CarNumber"].unique(), key=_car_key)
    rank = {car: i for i, car in enumerate(cars)}
    laps = laps.assign(_Car=laps["CarNumber"].map(rank).astype("int64"))
    # A lap without a class can still prove the order: ask with all of them.
    order = real_order(_laps_frame(source), source)[0].reset_index(drop=True)
    laps = laps.assign(_Order=order.loc[laps.index])
    laps["_Lost"] = laps["_Order"] - laps["Time"]
    laps = laps.sort_values([*keys, "_Order", "_Car"])
    laps = laps.drop_duplicates(["CarNumber", "LapNumber"])

    # Every car with the one just ahead of it, at the same lap (and class).
    ahead = laps.groupby(keys)[["_Car", "Time", "_Lost"]].shift()
    gap = (laps["Time"] - ahead["Time"]).where(laps["_Lost"].eq(ahead["_Lost"]))
    close = laps.assign(_Gap=gap, _Ahead=ahead["_Car"])[gap <= _duration(within)]
    if close.empty:
        return _empty(_BATTLE_DTYPES)
    pairs = pd.DataFrame(
        {
            "Class": close["Class"] if in_class else pd.NA,
            "CarA": close[["_Car", "_Ahead"]].min(axis=1).astype("int64"),
            "CarB": close[["_Car", "_Ahead"]].max(axis=1).astype("int64"),
            "Lap": close["LapNumber"],
            "Gap": close["_Gap"],
        }
    ).sort_values(["Class", "CarA", "CarB", "Lap"])
    # Constant along consecutive laps, so a missing lap starts a new run.
    pairs["_Block"] = pairs["Lap"] - np.arange(len(pairs))

    table = pairs.groupby(_runs(pairs, ["Class", "CarA", "CarB", "_Block"])).agg(
        Class=("Class", "first"),
        CarA=("CarA", "first"),
        CarB=("CarB", "first"),
        FromLap=("Lap", "min"),
        ToLap=("Lap", "max"),
        Laps=("Lap", "size"),
        MinGap=("Gap", "min"),
        MeanGap=("Gap", "mean"),
    )
    table = table[table["Laps"] >= min_laps]
    table = table.assign(
        CarA=[cars[i] for i in table["CarA"]], CarB=[cars[i] for i in table["CarB"]]
    ).astype(_BATTLE_DTYPES)
    return table.sort_values(["FromLap", "Class", "CarA", "CarB"]).reset_index(
        drop=True
    )


def time_lost(
    source: Laps | Session | pd.DataFrame,
    *,
    threshold: str | float | pd.Timedelta = "0s",
) -> pd.DataFrame:
    """Per-car time lost relative to the car's own clean pace.

    For each car, the reference is the median of its clean laps (timed, no pit
    in/out) that **started and ended under green**, without the opening lap: the
    laps :func:`stint_summary` uses. A car without such a lap is not listed. If the
    source records no flags, only the opening lap is left out. A neutralisation
    that starts and ends within one lap does not show at the line, so it counts.
    ``TimeLost`` sums, over those laps, how much each was slower than the
    reference by more than ``threshold`` — a rough proxy for traffic and mistakes
    (it also picks up tyre degradation). Ordered by car.

    ``threshold`` is a duration (``"2s"``, a ``Timedelta``) or a number of
    seconds; a lap beyond it counts in full. Being the sum of one-sided deviations
    from a median, ``TimeLost`` is positive even for a flawless race and grows with
    ``Laps``: compare cars of the same class over similar distances.
    """
    laps = _typed_laps(
        source, required=("CarNumber", "LapTime"), optional=_PACE_COLUMNS
    )
    if laps is None or laps.empty:
        return _empty(_TIME_LOST_DTYPES)
    klass = laps.groupby("CarNumber")["Class"].last()
    pace = laps[_is_clean(laps) & laps["_FullyGreen"]]
    if pace.empty:
        return _empty(_TIME_LOST_DTYPES)

    reference = pace.groupby("CarNumber")["LapTime"].transform("median")
    excess = pace["LapTime"] - reference
    lost = excess.where(excess > _duration(threshold), pd.Timedelta(0))
    table = (
        pace.assign(_Reference=reference, _Lost=lost)
        .groupby("CarNumber", sort=True)
        .agg(
            Laps=("LapTime", "size"),
            Reference=("_Reference", "first"),
            TimeLost=("_Lost", "sum"),
        )
    )
    table = table.assign(Class=klass.reindex(table.index)).reset_index()
    return table[list(_TIME_LOST_DTYPES)].astype(_TIME_LOST_DTYPES)
