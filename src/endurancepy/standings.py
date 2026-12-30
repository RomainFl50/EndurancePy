"""Configurable championship points. See docs/standings.md for regulations."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

import numpy as np
import pandas as pd

from endurancepy._types import is_unclassified

__all__ = [
    "POINTS_PRESETS",
    "POINTS_SYSTEMS",
    "PointsScheme",
    "Standings",
    "compute_standings",
]

_TOP_TEN = (25, 18, 15, 12, 10, 8, 6, 4, 2, 1)
POINTS_SYSTEMS: dict[str, list[float]] = {
    "default": list(_TOP_TEN),
    "fia_top10": list(_TOP_TEN),
}


@dataclass(frozen=True)
class PointsScheme:
    """Finish points (P1 first), optional bonuses and discarded round scores.

    Round keys are case-insensitive substrings, longest match first. A round
    table replaces the base table before multiplying finish points. Bonuses
    are never multiplied. Positions beyond the table earn tail_points.
    """

    points: Sequence[float]
    pole_bonus: float = 0.0
    fastest_lap_bonus: float = 0.0
    drop: int = 0
    round_multipliers: Mapping[str, float] = field(default_factory=dict)
    round_tables: Mapping[str, Sequence[float]] = field(default_factory=dict)
    tail_points: float = 0.0
    qualifying_fraction: float = 0.0
    countback: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.drop, int) or self.drop < 0:
            raise ValueError("drop must be a non-negative integer")
        object.__setattr__(self, "points", tuple(self.points))
        object.__setattr__(
            self, "round_multipliers", MappingProxyType(dict(self.round_multipliers))
        )
        tables = {name: tuple(table) for name, table in self.round_tables.items()}
        object.__setattr__(self, "round_tables", MappingProxyType(tables))


# Full-distance scales. Source links and scope in docs/standings.md.
_LONG = (38, 27, 23, 18, 15, 12, 9, 6, 3, 2)
_WEC = PointsScheme(
    _TOP_TEN,
    pole_bonus=1,
    countback=True,
    round_multipliers={"Le Mans": 2, "Lone Star Le Mans": 1},
    round_tables=dict.fromkeys(("Qatar", "Losail", "Lusail", "Bahrain", "1812"), _LONG),
)
POINTS_PRESETS = {
    # FIA WEC Sporting Regulations, Arts. 15.3 and 15.4.2 (both editions).
    "wec_2024": _WEC,
    "wec_2025": _WEC,
    # ELMS Sporting Regulations V2, Art. 15.3.1–2.
    "elms_2026": PointsScheme(_TOP_TEN, pole_bonus=1, countback=True),
    # IMSA WeatherTech SSR, Art. 12.20 and 40.6.1. Ties: Art. 53.
    "imsa_2024": PointsScheme(
        (350, 320, 300, 280, *range(260, 0, -10)),
        tail_points=10,
        qualifying_fraction=0.1,
        countback=True,
    ),
}

PointsInput = str | Sequence[float] | dict[int, float] | PointsScheme | None


class Standings(pd.DataFrame):
    """Championship standings table (a pandas DataFrame subclass)."""

    @property
    def _constructor(self) -> type[Standings]:
        return Standings


def _resolve_points(points: PointsInput) -> PointsScheme:
    if isinstance(points, PointsScheme):
        return points
    if points is None:
        points = "default"
    if isinstance(points, str):
        if points in POINTS_SYSTEMS:
            return PointsScheme(POINTS_SYSTEMS[points])
        if points in POINTS_PRESETS:
            return POINTS_PRESETS[points]
        raise KeyError(f"Unknown points system {points!r}.")
    if isinstance(points, dict):
        return PointsScheme(
            [float(points.get(i, 0)) for i in range(1, max(points, default=0) + 1)]
        )
    return PointsScheme([float(p) for p in points])


def _points_for(position: Any, table: Sequence[float], tail: float) -> float:
    if pd.isna(position) or int(position) < 1:
        return 0.0
    index = int(position) - 1
    return table[index] if index < len(table) else tail


def _match(name: str, options: Mapping[str, Any], default: Any) -> Any:
    for key in sorted(options, key=len, reverse=True):
        if key.casefold() in name.casefold():
            return options[key]
    return default


def _event_name(result: pd.DataFrame) -> str:
    if "EventName" not in result:
        return ""
    names = result["EventName"].dropna().unique()
    if len(names) > 1:
        raise ValueError("Expected one EventName per round")
    return str(names[0]) if len(names) else ""


def _positions(frame: pd.DataFrame, column: str) -> pd.Series:
    """Ignore non-positive placeholders without truncating fractional ranks."""
    values = pd.to_numeric(frame[column], errors="coerce")
    if (frame[column].notna() & (values.isna() | values.mod(1).ne(0))).any():
        raise ValueError(f"{column} must contain whole positions or missing values")
    return values.where(values.gt(0))


def _bonuses(
    frame: pd.DataFrame, scheme: PointsScheme, per_class: bool
) -> pd.DataFrame:
    """Calculate each bonus on the whole field, before aggregating by entrant."""
    bonus = pd.DataFrame(
        0.0, index=frame.index, columns=["Qualifying", "Pole", "FastestLap"]
    )
    suffix = "InClass" if per_class else ""
    key = "QualifyingPosition" + suffix
    qualifying = (
        _positions(frame, key)
        if key in frame and (scheme.pole_bonus or scheme.qualifying_fraction)
        else None
    )
    if scheme.qualifying_fraction and qualifying is not None:
        bonus["Qualifying"] = (
            qualifying.map(lambda p: _points_for(p, scheme.points, scheme.tail_points))
            * scheme.qualifying_fraction
        )
    if scheme.pole_bonus:
        grid = qualifying
        key = "GridPosition" + suffix
        if grid is None and key in frame:
            grid = _positions(frame, key)
        if grid is None and per_class and "GridPosition" in frame:
            grid = (
                _positions(frame, "GridPosition")
                .groupby(frame["Class"])
                .rank(method="min")
            )
        if grid is not None:
            bonus.loc[grid.eq(1).fillna(False), "Pole"] = scheme.pole_bonus
    if scheme.fastest_lap_bonus and "BestLapTime" in frame:
        best = frame["BestLapTime"]
        target = (
            frame.groupby("Class")["BestLapTime"].transform("min")
            if per_class
            else best.min()
        )
        fastest = best.eq(target).fillna(False)
        bonus.loc[fastest, "FastestLap"] = scheme.fastest_lap_bonus
    return bonus


def _best_entries(entries: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    """The best placed row of each (entrant, class), then the best scoring one."""

    def rank(entry: tuple[Any, ...]) -> tuple[float, float]:
        position, score = entry[2:]
        return (float("inf") if pd.isna(position) else position, -score)

    best: dict[tuple[Any, Any], tuple[Any, ...]] = {}
    for entry in entries:
        kept = best.setdefault(entry[:2], entry)
        if rank(entry) < rank(kept):
            best[entry[:2]] = entry
    return list(best.values())


def _sort_key(values: pd.Series) -> pd.Series:
    """Rank object keys without pandas promoting mixed numbers to float."""
    if pd.api.types.infer_dtype(values) not in {"mixed-integer", "mixed-integer-float"}:
        return values
    # Match pandas' numeric-before-string ordering with Python's exact
    # int/float comparisons, including scalars from nullable numeric columns.
    labels = values.tolist()
    if not all(isinstance(x, int | float | str) for x in labels):
        # Retain pandas' inferred ordering for other kinds of identifiers.
        return pd.Series(labels, index=values.index)
    ordered = sorted(set(labels), key=lambda x: (isinstance(x, str), x))
    ranks = {label: rank for rank, label in enumerate(ordered)}
    return pd.Series([ranks[label] for label in labels], index=values.index, dtype=int)


def compute_standings(
    results: Iterable[pd.DataFrame],
    *,
    points: PointsInput = None,
    by: str = "CarNumber",
    per_class: bool = False,
    round_names: Sequence[str] | None = None,
    use_source_points: bool = False,
    best_only: bool = False,
) -> Standings:
    """Aggregate one results frame per round into championship standings.

    Pass a PointsScheme, preset name, "fia_top10", P1-first sequence
    or position-to-points dict. Legacy calls retain their original columns.
    A scheme, round_names or use_source_points adds gross scores R1, R2, ...
    in input order. Missing rounds count as zero when dropping scores.

    The entrant and class columns keep their input dtypes. For each column,
    conflicting dtypes across populated rounds give an object column. Empty
    rounds supply the dtypes only when all rounds are empty.

    Use per_class for class positions and bonuses. Supply round_names in the
    same order as results or include EventName. Unnamed rounds use the
    base table. Source mode requires complete Points and bypasses scoring.

    Every row of an entrant scores, so by="Manufacturer" adds up all its cars.
    The 2024 WEC manufacturers' title counts only the best placed one: pass
    best_only=True to keep the best row per entrant and round, whichever preset
    is used. Each bonus still counts once if any of its cars earned it, such as
    the pole of a car that retired. The other cars keep their places, and so the
    points of the cars behind them do not change. The 2025 title counts every
    entered car: keep the default.
    The season standings guide lists the bonus columns and eligibility assumptions.
    """
    scheme = _resolve_points(points)
    configured = isinstance(points, PointsScheme) or (
        isinstance(points, str) and points not in POINTS_SYSTEMS
    )
    detail = configured or round_names is not None or use_source_points
    position_column = "PositionInClass" if per_class else "Position"
    aggregate: dict[tuple[Any, Any], dict[str, Any]] = {}
    key_columns = [by, *(["Class"] if per_class else [])]
    key_types: dict[str, Any] = {}
    empty_types: dict[str, Any] = {}
    rounds: list[str] = []
    for i, result in enumerate(results):
        if round_names is not None and i >= len(round_names):
            raise ValueError("round_names must match the number of results")
        name = round_names[i] if round_names is not None else ""
        if (
            not use_source_points
            and round_names is None
            and (scheme.round_tables or scheme.round_multipliers)
        ):
            name = _event_name(result)
        column = f"R{i + 1}"
        rounds.append(column)
        types = key_types if len(result) else empty_types
        for key in key_columns:
            if key in result:
                dtype = result[key].dtype
                if types.setdefault(key, dtype) != dtype:
                    types[key] = object
        if len(result) == 0:
            continue
        if by not in result:
            raise ValueError(f"{column} is missing the entrant column {by!r}")
        if per_class and ("Class" not in result or result["Class"].isna().any()):
            raise ValueError(f"{column} requires a Class for every entry")

        table = _match(name, scheme.round_tables, scheme.points)
        factor = _match(name, scheme.round_multipliers, 1)
        if use_source_points:
            if "Points" not in result:
                raise ValueError("Source scoring requires complete Points")
            scores = pd.to_numeric(result["Points"], errors="coerce").astype(float)
            if not np.isfinite(scores).all():
                raise ValueError("Source scoring requires complete finite Points")
        else:
            bonuses = _bonuses(result, scheme, per_class)
            if best_only:
                # A bonus belongs to the entrant, whichever of its cars earned it.
                keys = [result[by], *([result["Class"]] if per_class else [])]
                bonuses = bonuses.groupby(keys, dropna=False).transform("max")
            scores = bonuses.sum(axis=1)

        # The CSV can assign an ordinal even to a retired or excluded car.
        positions = (
            _positions(result, position_column)
            if position_column in result
            else pd.Series(index=result.index, dtype=float)
        )
        if per_class and "Position" in result:
            positions = positions.where(_positions(result, "Position").notna())
        if "Status" in result:
            positions = positions.mask(is_unclassified(result["Status"]))
        classes = result["Class"] if per_class else [None] * len(result)
        entries = []
        for entrant, class_name, position, score in zip(
            result[by], classes, positions, scores, strict=True
        ):
            if pd.isna(entrant):
                continue
            if not use_source_points:
                score += _points_for(position, table, scheme.tail_points) * factor
            entries.append((entrant, class_name, position, score))
        if best_only:
            entries = _best_entries(entries)
        for entrant, class_name, position, score in entries:
            record = aggregate.setdefault(
                (entrant, class_name),
                {"Wins": 0, "Events": 0},
            )
            record[column] = record.get(column, 0.0) + score
            record["Events"] += 1
            if pd.notna(position) and int(position) > 0:
                if int(position) == 1:
                    record["Wins"] += 1
                if scheme.countback:
                    record.setdefault("finishes", []).append((int(position), i))

    if round_names is not None and len(rounds) != len(round_names):
        raise ValueError("round_names must match the number of results")

    for record in aggregate.values():
        scores_by_round = [record.get(col, 0.0) for col in rounds]
        dropped = sum(sorted(scores_by_round)[: scheme.drop]) if scheme.drop else 0
        record["Points"] = sum(scores_by_round) - dropped
        record["Dropped"] = dropped
        if scheme.countback:
            finishes = record.get("finishes", [])
            # Compare best finishes first. An extra finish beats no finish.
            places = tuple(sorted(p for p, _ in finishes)) + (float("inf"),)
            earliest = min(finishes)[1] if finishes else 0
            record["_countback"] = (places, earliest)

    columns = ["Points", "Wins", "Events"]
    if detail:
        columns.extend(rounds)
        if scheme.drop:
            columns.append("Dropped")
    if scheme.countback:
        columns.append("_countback")
    frame = pd.DataFrame(list(aggregate.values()), columns=columns)
    # Keep keys out of DataFrame inference. Even a temporary float conversion
    # loses integer identifiers above 2**53. Sort by label before restoring
    # categorical metadata so category order never changes a tie-break.
    for index, key in enumerate(key_columns):
        # NumPy scalar equality can round large integers when filtering an
        # object column against a float. Use Python scalars before sorting.
        labels = [
            x.item()
            if isinstance(x, np.number) and not isinstance(x, np.timedelta64)
            else x
            for x in (pair[index] for pair in aggregate)
        ]
        frame.insert(index, key, pd.Series(labels, dtype=object))
    if detail:
        floats = [*rounds, "Dropped"] if scheme.drop else rounds
        frame[floats] = frame[floats].fillna(0.0).astype("float64")
    if scheme.countback:
        frame = frame.sort_values(
            ["Points", "_countback", by], ascending=[False, True, True], key=_sort_key
        )
        del frame["_countback"]
    else:
        frame = frame.sort_values(
            ["Points", "Wins", by], ascending=[False, False, True], key=_sort_key
        )
    frame = frame.reset_index(drop=True)
    if per_class:
        frame["Position"] = frame.groupby("Class", sort=False).cumcount() + 1
    else:
        frame["Position"] = frame.index + 1

    frame = frame.astype(
        {
            **(key_types or empty_types),
            "Points": "float64",
            "Wins": "int64",
            "Events": "int64",
        }
    )
    return Standings(frame)
