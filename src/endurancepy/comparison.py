"""Observed manufacturer pace within each class, round by round or across races."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from numbers import Real
from typing import Any, TypeAlias

import numpy as np
import pandas as pd

from endurancepy.core import Session, _matches
from endurancepy.drivers import _used_laps, _validate_green_only
from endurancepy.exceptions import DataNotLoadedError
from endurancepy.logger import LOGGER
from endurancepy.season import Season
from endurancepy.strategy import _PACE_COLUMNS, _empty, _typed_laps

__all__ = ["manufacturer_pace"]

_Race: TypeAlias = Session | pd.DataFrame
_Source: TypeAlias = Season | Mapping[Any, _Race] | Iterable[_Race] | _Race
_KEYS = ["Class", "Manufacturer"]
_ROUND_DTYPES = {
    "Round": "string",
    "Class": "string",
    "Manufacturer": "string",
    "Cars": "Int64",
    "Laps": "Int64",
    "MedianLap": "timedelta64[ns]",
    "BestLap": "timedelta64[ns]",
    "GapToFastest": "timedelta64[ns]",
    "GapPct": "float64",
}
_SUMMARY_DTYPES = {
    "Class": "string",
    "Manufacturer": "string",
    "Rounds": "Int64",
    "FastestRounds": "Int64",
    "MeanGapPct": "float64",
}


def _rounds(
    source: _Source, round_names: Sequence[str] | None
) -> list[tuple[str, _Race]]:
    if isinstance(source, Season):
        source = {f"R{n}": race for n, race in source.races().items()}
    if isinstance(source, Mapping):
        if round_names is not None:
            raise ValueError("round_names is only for unnamed sources")
        names = [str(key) for key in source]
        races = list(source.values())
    else:
        if isinstance(source, (Session, pd.DataFrame)):
            races = [source]
        elif isinstance(source, Iterable) and not isinstance(source, (str, bytes)):
            races = list(source)
        else:
            raise ValueError("source must contain sessions or lap tables")
        if round_names is None:
            names = [f"R{i}" for i in range(1, len(races) + 1)]
        elif (
            not isinstance(round_names, Sequence)
            or isinstance(round_names, str)
            or len(round_names) != len(races)
        ):
            raise ValueError("round_names must match the number of races")
        else:
            names = list(round_names)
    if any(not isinstance(n, str) or not n.strip() for n in names):
        raise ValueError("round_names must be non-empty strings")
    if len(set(names)) != len(names):
        raise ValueError("round_names must be distinct, non-empty labels")
    if not all(isinstance(race, (Session, pd.DataFrame)) for race in races):
        raise ValueError("source must contain sessions or lap tables")
    return list(zip(names, races, strict=True))


def _round_pace(
    name: str, race: _Race, classes: list[str] | None, green_only: bool, top_pct: float
) -> pd.DataFrame | None:
    try:
        laps = _typed_laps(
            race,
            required=("CarNumber", "LapNumber", "Manufacturer", "Class", "LapTime"),
            optional=_PACE_COLUMNS,
        )
    except DataNotLoadedError:
        LOGGER.warning("%s skipped: laps are not loaded.", name)
        return None
    if laps is None or laps.empty:
        LOGGER.warning(
            "%s skipped: missing lap times, car, class or manufacturer.", name
        )
        return None
    if green_only and laps["TrackStatus"].isna().all():
        LOGGER.warning("%s: No track status recorded, using clean laps.", name)
    if classes is not None:
        laps = laps[_matches(laps["Class"], classes)]

    # _typed_laps has already checked the previous crossing on the full race.
    keys = [*_KEYS, "CarNumber"]
    laps = laps[(laps["LapNumber"] > 1) & (laps["LapTime"] > pd.Timedelta(0))]
    for key in keys:
        laps = laps[laps[key].str.strip().ne("")]
    laps = laps[_used_laps(laps, keys, green_only=green_only)]
    if laps.empty:
        return None
    if top_pct < 100:
        laps = laps.sort_values("LapTime")
        groups = laps.groupby(keys)
        limit = np.ceil(groups["LapTime"].transform("size") * top_pct / 100)
        laps = laps[groups.cumcount() < limit]

    cars = laps.groupby(keys).agg(
        Laps=("LapTime", "size"),
        MedianLap=("LapTime", "median"),
        BestLap=("LapTime", "min"),
    )
    table = (
        cars.groupby(level=_KEYS)
        .agg(
            Cars=("Laps", "size"),
            Laps=("Laps", "sum"),
            MedianLap=("MedianLap", "median"),
            BestLap=("BestLap", "min"),
        )
        .reset_index()
    )
    fastest = table.groupby("Class")["MedianLap"].transform("min")
    table["Round"] = name
    table["GapToFastest"] = table["MedianLap"] - fastest
    table["GapPct"] = table["GapToFastest"] / fastest * 100
    return table.sort_values(["Class", "MedianLap", "Manufacturer"])


def manufacturer_pace(
    source: _Source,
    *,
    round_names: Sequence[str] | None = None,
    classes: str | Iterable[str] | None = None,
    green_only: bool = True,
    top_pct: float = 100,
    by_round: bool = True,
) -> pd.DataFrame:
    """Compare manufacturers against the quickest pace in their class.

    Pass a loaded Season (races labelled R1, R2, ... with calendar gaps),
    a mapping of round labels to sessions or lap tables, or one or more
    sessions, Laps or DataFrames. For a sequence, supply distinct
    ``round_names`` or use R1, R2, ... in input order. ``classes`` selects
    one or more classes as in ``pick_classes``. Unloaded races and laps missing
    car number, lap number, class, manufacturer or a positive time are skipped.

    Exclude lap 1 and pit laps. By default the previous and current finish
    must both be green, unless the whole race lacks flags. With
    ``green_only=False``, include neutralisations and fall back to timed laps
    after lap 1 for a car with no clean laps. Keep the fastest ``top_pct``
    percent per car (0 < top_pct <= 100, rounded up to a whole lap).

    Each round lists contributing ``Cars`` and counted ``Laps``, the median of
    the individual car medians (``MedianLap``, equal weight per car), and
    ``BestLap`` (raw minimum, possibly deleted). ``GapToFastest`` is the
    difference from the lowest manufacturer median in that round and class.
    ``GapPct`` expresses it as a percentage of that reference.

    With ``by_round=False``, rank by ``MeanGapPct`` within each class, weighting
    each of the manufacturer's counted ``Rounds`` equally. ``FastestRounds``
    includes ties and uncontested rounds. These observed gaps cannot be
    attributed to Balance of Performance, tyres, weather, traffic or strategy.
    """
    _validate_green_only(green_only)
    if not isinstance(by_round, bool):
        raise ValueError("by_round must be a boolean")
    if (
        isinstance(top_pct, (bool, np.timedelta64))
        or not isinstance(top_pct, Real)
        or not 0 < top_pct <= 100
    ):
        raise ValueError("top_pct must be greater than 0 and at most 100")
    if isinstance(classes, str):
        classes = [classes]
    if classes is not None:
        if not isinstance(classes, Iterable):
            raise ValueError("classes must be a name or an iterable of names")
        classes = list(classes)
        if any(not isinstance(c, str) or not c.strip() for c in classes):
            raise ValueError("classes must contain non-empty names")

    frames = []
    for name, race in _rounds(source, round_names):
        frame = _round_pace(name, race, classes, green_only, float(top_pct))
        if frame is not None:
            frames.append(frame)
    if not frames:
        return _empty(_ROUND_DTYPES if by_round else _SUMMARY_DTYPES)
    table = pd.concat(frames, ignore_index=True)
    if by_round:
        return table[list(_ROUND_DTYPES)].astype(_ROUND_DTYPES)

    summary = (
        table.assign(_Fastest=table["GapToFastest"].eq(pd.Timedelta(0)))
        .groupby(_KEYS, as_index=False)
        .agg(
            Rounds=("Round", "size"),
            FastestRounds=("_Fastest", "sum"),
            MeanGapPct=("GapPct", "mean"),
        )
    )
    return summary.astype(_SUMMARY_DTYPES).sort_values(
        ["Class", "MeanGapPct", "Manufacturer"], ignore_index=True
    )
