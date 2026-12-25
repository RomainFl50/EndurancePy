"""Local CSV and Parquet interchange for complete EndurancePy tables."""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pandas as pd

from endurancepy import (
    comparison,
    drivers,
    entries,
    intervals,
    pace,
    pit_cost,
    season,
    strategy,
    trends,
    undercut,
)
from endurancepy._types import (
    LAPS_COLUMNS,
    LAPS_COMPAT_COLUMNS,
    RESULTS_COLUMNS,
    TRACK_STATUS_COLUMNS,
    WEATHER_COLUMNS,
)
from endurancepy.core import Session, SessionResults
from endurancepy.exceptions import DataNotLoadedError
from endurancepy.qualifying import QUALIFYING_COLUMNS

__all__ = ["export", "read_export"]

_SCHEMAS = {
    "laps": {**LAPS_COLUMNS, **LAPS_COMPAT_COLUMNS},
    "results": RESULTS_COLUMNS,
    "weather": WEATHER_COLUMNS,
    "track_status": TRACK_STATUS_COLUMNS,
    "pit_stops": strategy._PIT_STOP_DTYPES,
    "stint_summary": strategy._STINT_DTYPES,
    "driver_summary": strategy._DRIVER_DTYPES,
    "lead_changes": strategy._LEAD_DTYPES,
    "battles": strategy._BATTLE_DTYPES,
    "time_lost": strategy._TIME_LOST_DTYPES,
    "track_intervals": intervals._INTERVAL_DTYPES,
    "pit_stop_cost": pit_cost._PIT_COST_DTYPES,
    "undercuts": undercut._DTYPES,
    "day_night_pace": drivers._DAY_NIGHT_DTYPES,
    "best_worst_stints": drivers._BEST_WORST_DTYPES,
    "driver_pace": pace._PACE_DTYPES,
    "manufacturer_pace": comparison._ROUND_DTYPES,
    "manufacturer_summary": comparison._SUMMARY_DTYPES,
    "qualifying_order": QUALIFYING_COLUMNS,
    "entry_cars": entries._CAR_COLUMNS,
    "entry_drivers": entries._DRIVER_COLUMNS,
    "season_results": season._SEASON_RESULTS,
    "season_form": trends._form_schema("CarNumber"),
    "season_form_crew": trends._form_schema("Crew"),
    "season_form_manufacturer": trends._form_schema("Manufacturer"),
    "qualifying_vs_race": trends._COMPARISON,
}
_CATEGORIES = "DriverCategories"
_MISSING = r"\N"
_NOTICE = """EndurancePy {version}
Data from Al Kamel Systems for personal and research use only.
Do not redistribute without permission from Al Kamel Systems.
EndurancePy is unofficial and unaffiliated with Al Kamel Systems, the FIA,
the ACO or the championships.

Tables in this export: {files}
"""


def _schema(columns: list[str], kind: str | None) -> dict[str, str]:
    if kind is not None and kind not in _SCHEMAS:
        raise ValueError(f"Unknown table kind {kind!r}. See docs/exports.md.")
    names = set(columns)
    matches = [
        schema
        for key, schema in _SCHEMAS.items()
        if (kind is None or kind == key) and names == schema.keys()
    ]
    if len(names) != len(columns) or not matches:
        raise ValueError(
            "Expected a complete EndurancePy table schema with no extra or "
            "duplicate columns. See docs/exports.md for supported tables and kind=."
        )
    if len(matches) > 1:
        raise ValueError("Ambiguous table schema. Specify kind= explicitly.")
    return matches[0]


def _check_dtypes(data: pd.DataFrame, schema: dict[str, str]) -> None:
    for column, dtype in schema.items():
        if data[column].dtype != pd.api.types.pandas_dtype(dtype):
            raise ValueError(
                f"Expected schema dtype {dtype} for {column}, got {data[column].dtype}"
            )


def _prepare(data: pd.DataFrame, kind: str | None) -> pd.DataFrame:
    schema = _schema(list(data.columns), kind)
    if isinstance(data, SessionResults) and schema is not RESULTS_COLUMNS:
        raise ValueError("A SessionResults table requires the complete results schema")
    _check_dtypes(data, schema)
    table = pd.DataFrame(data).reset_index(drop=True)
    table.attrs = {}
    if schema is RESULTS_COLUMNS:
        categories = (
            data._categories
            if isinstance(data, SessionResults)
            else data.attrs.get("driver_categories")
        )
        if categories:
            table[_CATEGORIES] = pd.array(
                [
                    json.dumps(categories[car], ensure_ascii=False)
                    if car in categories
                    else None
                    for car in table["CarNumber"]
                ],
                dtype="string",
            )
    return table


def _encode(value: Any) -> str:
    if pd.isna(value):
        return _MISSING
    if isinstance(value, pd.Timedelta):
        return str(value.value)
    if isinstance(value, str):
        # Escape our own marker as well as possible spreadsheet formulas.
        if value.startswith(("\\", "\t", "\r", "\n")) or value.lstrip().startswith(
            ("=", "+", "-", "@")
        ):
            return "\\" + value
    return str(value)


def _decode(text: str, dtype: str) -> Any:
    if text == _MISSING:
        return None
    if dtype == "string":
        return text.removeprefix("\\")
    if dtype == "timedelta64[ns]":
        return pd.Timedelta(int(text), unit="ns")
    if dtype == "datetime64[ns]":
        return pd.Timestamp(text)
    if dtype == "boolean":
        if text not in ("True", "False"):
            raise ValueError(f"Invalid boolean {text!r}")
        return text == "True"
    if dtype in ("Int64", "int64"):
        return int(text)
    return float(text)


def _write_table(table: pd.DataFrame, target: Path) -> None:
    if target.suffix.lower() == ".parquet":
        table.to_parquet(target, engine="pyarrow", index=False, version="2.6")
        return
    with target.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(table.columns)
        for row in table.itertuples(index=False, name=None):
            writer.writerow(map(_encode, row))


def _file_schema(columns: list[str], kind: str | None) -> dict[str, str]:
    if _CATEGORIES in columns:
        names = columns.copy()
        names.remove(_CATEGORIES)
        if _schema(names, kind) is not RESULTS_COLUMNS:
            raise ValueError("DriverCategories requires the results schema")
        return {**RESULTS_COLUMNS, _CATEGORIES: "string"}
    return _schema(columns, kind)


def _read_csv(path: Path, kind: str | None) -> pd.DataFrame:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        columns = next(reader, [])
        schema = _file_schema(columns, kind)
        values: dict[str, list[Any]] = {name: [] for name in columns}
        for row in reader:
            for name, text in zip(columns, row, strict=True):
                values[name].append(_decode(text, schema[name]))
    return pd.DataFrame(
        {name: pd.Series(items, dtype=schema[name]) for name, items in values.items()}
    )


def _check_suffix(path: Path) -> None:
    if path.suffix.lower() not in (".csv", ".parquet"):
        raise ValueError("Expected a .csv or .parquet file")


def read_export(
    path: str | os.PathLike[str], *, kind: str | None = None
) -> pd.DataFrame:
    """Read one file written by export into a plain DataFrame with a fresh index.

    Set kind to resolve an ambiguous schema. Classification licences, when
    present, are available in the returned frame's attrs["driver_categories"].
    """
    source = Path(path)
    _check_suffix(source)
    if source.suffix.lower() == ".csv":
        table = _read_csv(source, kind)
    else:
        table = pd.read_parquet(source, engine="pyarrow")
        schema = _file_schema(list(table.columns), kind)
        _check_dtypes(table, schema)
        table = table.reset_index(drop=True)
    if _CATEGORIES in table:
        licences = table.pop(_CATEGORIES)
        table.attrs["driver_categories"] = {
            car: json.loads(value)
            for car, value in zip(table["CarNumber"], licences, strict=True)
            if pd.notna(value)
        }
    return table


def _session_tables(session: Session) -> dict[str, pd.DataFrame]:
    tables = {}
    for kind in ("laps", "results", "weather", "track_status"):
        try:
            data = getattr(session, "weather_data" if kind == "weather" else kind)
        except DataNotLoadedError:
            continue
        tables[kind] = _prepare(data, kind)
    if not tables:
        raise ValueError("Session has no loaded tables. Call Session.load() first.")
    return tables


def export(
    data: Session | pd.DataFrame,
    path: str | os.PathLike[str],
    *,
    format: str | None = None,
    kind: str | None = None,
    overwrite: bool = False,
) -> None:
    """Save a complete table (.csv or .parquet) or a Session (directory).

    For a session, format defaults to "csv". For a table, kind can resolve
    ambiguity but cannot override schema checks. Existing files require
    overwrite=True. See docs/exports.md for supported schemas and limitations.
    """
    from endurancepy import __version__

    if not isinstance(overwrite, bool):
        raise TypeError("overwrite must be True or False")
    target = Path(path)
    if isinstance(data, Session):
        if kind is not None:
            raise ValueError("kind is only for a single table")
        suffix = "csv" if format is None else format.lower()
        if suffix not in ("csv", "parquet"):
            raise ValueError("Session format must be csv or parquet")
        files = {
            f"{key}.{suffix}": table for key, table in _session_tables(data).items()
        }
        folder = target
    elif isinstance(data, pd.DataFrame):
        if format is not None:
            raise ValueError("Use the file suffix to select the format for a table")
        _check_suffix(target)
        files = {target.name: _prepare(data, kind)}
        folder = target.parent
    else:
        raise TypeError("Expected a Session or a supported EndurancePy DataFrame")

    names = list(files)
    if isinstance(data, Session):
        names.append("NOTICE.txt")
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        if not overwrite and (folder / name).exists():
            raise FileExistsError(folder / name)

    # Stage all files on the destination filesystem before publishing any.
    with TemporaryDirectory(dir=folder) as temp:
        staging = Path(temp)
        for name, table in files.items():
            _write_table(table, staging / name)
        if isinstance(data, Session):
            notice = _NOTICE.format(version=__version__, files=", ".join(files))
            (staging / "NOTICE.txt").write_text(notice, encoding="utf-8")
        for name in names:
            if overwrite:
                (staging / name).replace(folder / name)
            else:
                # Atomic create-if-absent, even if a concurrent writer won.
                (folder / name).hardlink_to(staging / name)
