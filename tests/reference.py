"""Naive recomputation of the analysis tables, for tests only.

Every function here is written from the public docstring with plain loops over
lists of dicts, sharing no code and no pandas idiom with the implementation. It
is slow on purpose: its only job is to be obviously right.
"""

from __future__ import annotations

import math
import random
import statistics
from collections import defaultdict
from collections.abc import Callable
from typing import Any

import pandas as pd

Row = dict[str, Any]

CLASSES = ("HYPERCAR", "LMP2", "LMGT3")


def synthetic_race(seed: int, *, cars: int = 9, laps: int = 40) -> pd.DataFrame:
    """A small race with everything that goes wrong in one.

    Stops every few laps (some back to back), driver changes at stops and once
    without one, a full course yellow, lapped cars, retirements, untimed laps,
    dead heats (times are rounded to the tenth) and shuffled rows under a
    non-unique index.
    """
    rng = random.Random(seed)
    rows: list[Row] = []
    for number in range(1, cars + 1):
        klass = CLASSES[number % len(CLASSES)]
        base = 90 + 3 * CLASSES.index(klass)
        elapsed, stint, driver, pit_out = 0.0, 1, 0, False
        last = rng.randint(3, laps) if rng.random() < 0.3 else laps
        for lap in range(1, last + 1):
            yellow = 15 <= lap <= 18
            pit_in = rng.random() < 0.12
            seconds = base + rng.choice([-0.2, -0.1, 0.0, 0.1, 0.2, 0.4])
            seconds += 60 * yellow + 5 * pit_in + 70 * pit_out
            if number == 2 and lap == 9:
                driver += 1  # a change recorded without any stop
            start, elapsed = elapsed, round(elapsed + seconds, 1)
            rows.append(
                {
                    "CarNumber": str(number),
                    "Driver": f"Driver {number}{'ABC'[driver % 3]}",
                    "Class": klass,
                    "Manufacturer": f"Make {number % 4}",
                    "Team": f"Team {number}",
                    "LapNumber": float(lap),
                    "Stint": float(stint),
                    "LapTime": None if rng.random() < 0.03 else seconds,
                    "Time": elapsed,
                    "PitInTime": elapsed if pit_in else None,
                    "PitOutTime": start if pit_out else None,
                    "PitTime": 60.0 if pit_in and rng.random() < 0.9 else None,
                    "TrackStatus": "FCY" if yellow else "GF",
                }
            )
            pit_out = pit_in
            if pit_in:
                stint += 1
                driver += rng.random() < 0.5
    _add_positions(rows)
    rng.shuffle(rows)
    frame = pd.DataFrame(rows, index=[i // 2 for i in range(len(rows))])
    for name in ("LapTime", "Time", "PitInTime", "PitOutTime", "PitTime"):
        frame[name] = pd.to_timedelta(frame[name].astype("float64"), unit="s")
    return frame


def _add_positions(rows: list[Row]) -> None:
    """Order at the line: first car to complete that many laps is first."""
    for row in rows:
        ahead = [
            other
            for other in rows
            if other["LapNumber"] == row["LapNumber"]
            and (other["Time"], int(other["CarNumber"]))
            < (row["Time"], int(row["CarNumber"]))
        ]
        row["Position"] = float(1 + len(ahead))
        row["PositionInClass"] = float(
            1 + sum(other["Class"] == row["Class"] for other in ahead)
        )


# --- helpers ----------------------------------------------------------------
def _car(number: str) -> tuple[int, str]:
    """Car numbers in numeric order; ``"007"`` and ``"7"`` stay distinct."""
    return int(number), number


def _rows(frame: pd.DataFrame) -> list[Row]:
    """Plain rows in lap order; missing values become None, durations seconds."""
    out: list[Row] = []
    for record in frame.to_dict("records"):
        out.append(
            {
                key: None
                if pd.isna(value)
                else value.total_seconds()
                if isinstance(value, pd.Timedelta)
                else value
                for key, value in record.items()
            }
        )
    return sorted(out, key=lambda row: (row["LapNumber"], row["CarNumber"]))


def _group(rows: list[Row], *keys: str) -> dict[tuple[Any, ...], list[Row]]:
    groups = defaultdict(list)
    for row in rows:
        if all(row[key] is not None for key in keys):
            groups[tuple(row[key] for key in keys)].append(row)
    return dict(sorted(groups.items()))


def _timed(rows: list[Row]) -> list[Row]:
    return [row for row in rows if row["LapTime"] is not None]


def _clean(rows: list[Row]) -> list[Row]:
    return [
        row
        for row in _timed(rows)
        if row.get("PitInTime") is None and row.get("PitOutTime") is None
    ]


def _fully_green(frame: pd.DataFrame) -> Callable[[Row], bool]:
    """Whether a lap started and ended under green, opening lap excluded."""
    flags = {
        (row["CarNumber"], row["LapNumber"]): row["TrackStatus"] for row in _rows(frame)
    }

    def check(row: Row) -> bool:
        car, lap = row["CarNumber"], row["LapNumber"]
        return lap > 1 and flags[car, lap] == flags.get((car, lap - 1)) == "GF"

    return check


def _slope(points: list[tuple[Any, Any]]) -> float:
    if len(points) < 2:
        return math.nan
    mx = sum(x for x, _ in points) / len(points)
    my = sum(y for _, y in points) / len(points)
    return sum((x - mx) * (y - my) for x, y in points) / sum(
        (x - mx) ** 2 for x, _ in points
    )


# --- tables -----------------------------------------------------------------
def pit_stops(frame: pd.DataFrame, settle: int = 2) -> list[Row]:
    rows = _rows(frame)
    out = []
    for row in rows:
        if row["PitInTime"] is None:
            continue
        before = after = None
        for other in rows:
            if other["CarNumber"] == row["CarNumber"]:
                if other["LapNumber"] == row["LapNumber"] - 1:
                    before = other["Position"]
                if other["LapNumber"] == row["LapNumber"] + settle:
                    after = other["Position"]
        out.append(
            {
                "CarNumber": row["CarNumber"],
                "Lap": row["LapNumber"],
                "Stint": row["Stint"],
                "PitTime": row["PitTime"],
                "Class": row["Class"],
                "Manufacturer": row["Manufacturer"],
                "TeamName": row["Team"],
                "PosBefore": before,
                "PosAfter": after,
                "PlacesGained": None
                if before is None or after is None
                else before - after,
            }
        )
    return out


def fuel_corrected(frame: pd.DataFrame, rate: float) -> list[float | None]:
    records: list[Row] = [
        {k: None if pd.isna(v) else v for k, v in r.items()}
        for r in frame.to_dict("records")
    ]
    out: list[float | None] = []
    for row in records:
        first: Any = min(
            r["LapNumber"]
            for r in records
            if (r["CarNumber"], r["Stint"]) == (row["CarNumber"], row["Stint"])
        )
        lap_time = row["LapTime"]
        out.append(
            None
            if lap_time is None
            else lap_time.total_seconds() + rate * (row["LapNumber"] - first)
        )
    return out


def stint_summary(frame: pd.DataFrame, green_only: bool = True) -> list[Row]:
    out = []
    green = _fully_green(frame)
    for (car, stint), rows in _group(_rows(frame), "CarNumber", "Stint").items():
        clean = [row for row in _clean(rows) if green(row) or not green_only]
        used = clean if green_only else clean or _timed(rows)
        pace = [row["LapTime"] for row in used]
        out.append(
            {
                "CarNumber": car,
                "Stint": stint,
                "Class": rows[-1]["Class"],
                "Driver": "; ".join(dict.fromkeys(row["Driver"] for row in rows)),
                "Laps": len(rows),
                "StartLap": rows[0]["LapNumber"],
                "EndLap": rows[-1]["LapNumber"],
                "BestLap": min(pace, default=None),
                "MedianLap": statistics.median(pace) if pace else None,
                "Degradation": _slope([(r["LapNumber"], r["LapTime"]) for r in clean]),
            }
        )
    return out


def driver_summary(frame: pd.DataFrame, green_only: bool = True) -> list[Row]:
    out = []
    green = _fully_green(frame)
    for (car, driver), rows in _group(_rows(frame), "CarNumber", "Driver").items():
        timed = [row["LapTime"] for row in _timed(rows)]
        clean = [row for row in _clean(rows) if green(row) or not green_only]
        pace = [row["LapTime"] for row in clean]
        if not green_only:
            pace = pace or timed
        out.append(
            {
                "CarNumber": car,
                "Driver": driver,
                "Class": rows[-1]["Class"],
                "Laps": len(rows),
                "TimeInCar": sum(timed) if timed else None,
                "BestLap": min(pace, default=None),
                "MedianLap": statistics.median(pace) if pace else None,
                "Consistency": statistics.stdev(pace) if len(pace) > 1 else None,
            }
        )
    return out


def lead_changes(frame: pd.DataFrame, in_class: bool = False) -> list[Row]:
    column = "PositionInClass" if in_class else "Position"
    rows = [row for row in _rows(frame) if row[column] == 1]
    groups = _group(rows, "Class") if in_class else {(None,): rows}
    out: list[Row] = []
    for (klass,), leaders in groups.items():
        current: Row | None = None
        for row in leaders:
            if current is None or current["Leader"] != row["CarNumber"]:
                current = {
                    "Class": klass,
                    "Leader": row["CarNumber"],
                    "FromLap": row["LapNumber"],
                    "ToLap": row["LapNumber"],
                    "Laps": 0,
                }
                out.append(current)
            current["ToLap"] = row["LapNumber"]
            current["Laps"] += 1
    return sorted(out, key=lambda row: (row["FromLap"], row["Class"] or ""))


def battles(
    frame: pd.DataFrame, within: float = 1.0, min_laps: int = 3, in_class: bool = True
) -> list[Row]:
    rows = [row for row in _rows(frame) if row["Time"] is not None]
    keys = ("LapNumber", "Class") if in_class else ("LapNumber",)
    close: dict[tuple[Any, ...], dict[float, float]] = defaultdict(dict)
    for key, group in _group(rows, *keys).items():
        order = sorted(group, key=lambda row: (row["Time"], _car(row["CarNumber"])))
        for first, second in zip(order, order[1:], strict=False):
            gap = round(second["Time"] - first["Time"], 6)
            if gap <= within:
                pair = sorted([first["CarNumber"], second["CarNumber"]], key=_car)
                klass = key[1] if in_class else None
                close[(klass, *pair)][key[0]] = gap
    out = []
    for (klass, car_a, car_b), by_lap in close.items():
        for lap in sorted(by_lap):
            if lap - 1 in by_lap:
                continue  # not the start of a run
            run = []
            while lap in by_lap:
                run.append(by_lap[lap])
                lap += 1
            if len(run) >= min_laps:
                out.append(
                    {
                        "Class": klass,
                        "CarA": car_a,
                        "CarB": car_b,
                        "FromLap": lap - len(run),
                        "ToLap": lap - 1,
                        "Laps": len(run),
                        "MinGap": min(run),
                        "MeanGap": sum(run) / len(run),
                    }
                )
    return sorted(
        out, key=lambda r: (r["FromLap"], r["Class"] or "", r["CarA"], r["CarB"])
    )


def time_lost(frame: pd.DataFrame, threshold: float = 0.0) -> list[Row]:
    out = []
    green = _fully_green(frame)
    for (car,), rows in _group(_rows(frame), "CarNumber").items():
        laps = [row for row in _clean(rows) if green(row)]
        if not laps:
            continue
        times = [row["LapTime"] for row in laps]
        reference = statistics.median(times)
        lost = [round(time - reference, 6) for time in times]
        out.append(
            {
                "CarNumber": car,
                "Class": rows[-1]["Class"],
                "Laps": len(times),
                "Reference": reference,
                "TimeLost": sum(x for x in lost if x > threshold),
            }
        )
    return out


def driver_pace(
    races: list[pd.DataFrame], min_laps: int = 10, top_fraction: float = 0.2
) -> dict[tuple[str, str], tuple[float, int, int]]:
    """``(class, driver) -> (mean gap %, races, laps)``."""
    seen: dict[tuple[str, str], list[tuple[float, int]]] = defaultdict(list)
    for frame in races:
        pace: dict[tuple[str, str], tuple[float, int]] = {}
        groups = _group(_rows(frame), "Class", "CarNumber", "Driver")
        for (klass, _car, driver), rows in groups.items():
            times = sorted(
                row["LapTime"]
                for row in _clean(rows)
                if row["LapNumber"] != 1 and row.get("IsAccurate", True)
            )
            if len(times) >= min_laps:
                best = times[: max(5, int(len(times) * top_fraction))]
                pace[(klass, driver)] = (sum(best) / len(best), len(times))
        for (klass, driver), (mean, laps) in pace.items():
            quickest = min(m for (k, _), (m, _n) in pace.items() if k == klass)
            seen[(klass, driver)].append((100 * (mean / quickest - 1), laps))
    return {
        key: (sum(g for g, _ in v) / len(v), len(v), sum(n for _, n in v))
        for key, v in seen.items()
    }


def mismatches(table: pd.DataFrame, expected: list[Row]) -> list[str]:
    """Differences between a returned table and the naive rows, in order."""
    if len(table) != len(expected):
        return [f"{len(table)} rows, expected {len(expected)}"]
    problems = []
    for i, (got, want) in enumerate(
        zip(table.to_dict("records"), expected, strict=True)
    ):
        for name, value in want.items():
            actual = got[name]
            if isinstance(actual, pd.Timedelta):
                actual = actual.total_seconds()
            missing = value is None or (isinstance(value, float) and math.isnan(value))
            if missing or pd.isna(actual):
                same = missing and pd.isna(actual)
            elif isinstance(value, float):
                same = math.isclose(float(actual), value, abs_tol=2e-6, rel_tol=1e-9)
            else:
                same = actual == value
            if not same:
                problems.append(f"row {i} {name}: {got[name]!r}, expected {value!r}")
    return problems
