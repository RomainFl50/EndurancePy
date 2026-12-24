"""Configurable championship points. See docs/standings.md for regulations."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

import pandas as pd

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
    "elms_2026": PointsScheme(_TOP_TEN, pole_bonus=1),
    # IMSA WeatherTech SSR, Art. 12.20 and 40.6.1.
    "imsa_2024": PointsScheme(
        (350, 320, 300, 280, *range(260, 0, -10)),
        tail_points=10,
        qualifying_fraction=0.1,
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


_UNCLASSIFIED = {
    "retired",
    "not classified",
    "disqualified",
    "excluded",
    "dnf",
    "dsq",
    "nc",
    "dns",
    "did not start",
}


def _bonuses(frame: pd.DataFrame, scheme: PointsScheme, per_class: bool) -> pd.Series:
    """Calculate bonuses on the whole field, before aggregating by entrant."""
    bonus = pd.Series(0.0, index=frame.index)
    suffix = "InClass" if per_class else ""
    qualifying = frame.get("QualifyingPosition" + suffix)
    if scheme.qualifying_fraction and qualifying is not None:
        bonus += (
            qualifying.map(lambda p: _points_for(p, scheme.points, scheme.tail_points))
            * scheme.qualifying_fraction
        )
    if scheme.pole_bonus:
        grid = qualifying
        if grid is None:
            grid = frame.get("GridPosition" + suffix)
        if grid is None and per_class and "GridPosition" in frame:
            grid = frame.groupby("Class")["GridPosition"].rank(method="min")
        if grid is not None:
            bonus.loc[grid.eq(1).fillna(False)] += scheme.pole_bonus
    if scheme.fastest_lap_bonus and "BestLapTime" in frame:
        best = frame["BestLapTime"]
        target = (
            frame.groupby("Class")["BestLapTime"].transform("min")
            if per_class
            else best.min()
        )
        bonus.loc[best.eq(target).fillna(False)] += scheme.fastest_lap_bonus
    return bonus


def compute_standings(
    results: Iterable[pd.DataFrame],
    *,
    points: PointsInput = None,
    by: str = "CarNumber",
    per_class: bool = False,
    round_names: Sequence[str] | None = None,
    use_source_points: bool = False,
) -> Standings:
    """Aggregate one results frame per round into championship standings.

    Pass a PointsScheme, preset name, POINTS_SYSTEMS key, P1-first sequence
    or position-to-points dict. Legacy calls retain their original columns.
    A scheme, round_names or use_source_points adds gross scores R1, R2, ...
    in input order. Missing rounds count as zero when dropping scores.

    Use per_class for class positions and bonuses. Supply round_names in the
    same order as results or include EventName. Unnamed rounds use the
    base table. Source mode requires complete Points and bypasses scoring.
    See docs/standings.md for bonus columns and eligibility assumptions.
    """
    scheme = _resolve_points(points)
    configured = isinstance(points, PointsScheme) or (
        isinstance(points, str) and points not in POINTS_SYSTEMS
    )
    detail = configured or round_names is not None or use_source_points
    position_column = "PositionInClass" if per_class else "Position"
    aggregate: dict[tuple[Any, Any], dict[str, Any]] = {}
    rounds: list[str] = []
    for i, result in enumerate(results):
        if round_names is not None and i >= len(round_names):
            raise ValueError("round_names must match the number of results")
        name = round_names[i] if round_names is not None else ""
        if round_names is None and (scheme.round_tables or scheme.round_multipliers):
            name = _event_name(result)
        column = f"R{i + 1}"
        rounds.append(column)
        table = _match(name, scheme.round_tables, scheme.points)
        factor = _match(name, scheme.round_multipliers, 1)
        if use_source_points:
            if "Points" not in result or result["Points"].isna().any():
                raise ValueError("Source scoring requires complete Points")
            scores = result["Points"].astype(float)
        else:
            scores = _bonuses(result, scheme, per_class)
        for (_, row), score in zip(result.iterrows(), scores, strict=True):
            entrant = row.get(by)
            if pd.isna(entrant):
                continue
            position = row.get(position_column)
            # Classification CSVs may still assign a class ordinal to a DNF.
            if configured and (
                ("Position" in row and pd.isna(row["Position"]))
                or str(row.get("Status")).strip().casefold() in _UNCLASSIFIED
            ):
                position = None
            if not use_source_points:
                score += _points_for(position, table, scheme.tail_points) * factor
            class_name = row.get("Class") if per_class else None
            record = aggregate.setdefault(
                (entrant, class_name),
                {"Wins": 0, "Events": 0, "Class": class_name},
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

    rows = []
    for (entrant, _class), record in aggregate.items():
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
        rows.append({**record, by: entrant})

    columns = [by, *(["Class"] if per_class else []), "Points", "Wins", "Events"]
    if detail:
        columns.extend(rounds)
        if scheme.drop:
            columns.append("Dropped")
    if scheme.countback:
        columns.append("_countback")
    frame = pd.DataFrame(rows, columns=columns)
    if detail:
        frame[rounds] = frame[rounds].fillna(0.0).astype("float64")
    if scheme.countback:
        frame = frame.sort_values(
            ["Points", "_countback", by], ascending=[False, True, True]
        )
        del frame["_countback"]
    else:
        frame = frame.sort_values(
            ["Points", "Wins", by], ascending=[False, False, True]
        )
    frame = frame.reset_index(drop=True)
    if per_class:
        frame["Position"] = frame.groupby("Class", sort=False).cumcount() + 1
    else:
        frame["Position"] = frame.index + 1

    frame = frame.astype({"Points": "float64", "Wins": "int64", "Events": "int64"})
    return Standings(frame)
