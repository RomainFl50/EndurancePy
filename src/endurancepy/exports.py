"""Local CSV and Parquet interchange for complete EndurancePy tables."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TextIO
from uuid import uuid4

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
from endurancepy._local import display_path, read_local
from endurancepy._types import (
    LAPS_COLUMNS,
    RESULTS_COLUMNS,
    TRACK_STATUS_COLUMNS,
    WEATHER_COLUMNS,
    restore_parquet_strings,
)
from endurancepy.core import Session, SessionResults
from endurancepy.exceptions import DataNotLoadedError
from endurancepy.logger import LOGGER
from endurancepy.qualifying import QUALIFYING_COLUMNS

__all__ = ["export", "read_export"]

_SCHEMAS = {
    "laps": LAPS_COLUMNS,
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
#: Part of the laps until 0.8.1, whose exports can still be read. They were always
#: empty, and ``Generated`` always False.
_OLD_LAPS_COLUMNS = {
    "Compound": "string",
    "TyreLife": "float64",
    "FreshTyre": "boolean",
    "SpeedI1": "float64",
    "SpeedI2": "float64",
    "SpeedFL": "float64",
    "Deleted": "boolean",
    "DeletedReason": "string",
    "Generated": "boolean",
}
_CATEGORIES = "DriverCategories"
_SESSION_TABLES = ("laps", "results", "weather", "track_status")
_FORMATS = ("csv", "parquet")
_DIGEST = re.compile(r"^([0-9a-f]{64})  (\S+)$", re.MULTILINE)
_EMPTY = r"\E"
_DATE = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(\.\d{1,9})?", re.ASCII)
_DURATION = re.compile(r"(-?)([0-9]+):([0-5][0-9]):([0-5][0-9])\.([0-9]{3,9})")
_NOTICE = """EndurancePy {version}
Data from Al Kamel Systems for personal and research use only.
Do not redistribute without permission from Al Kamel Systems.
EndurancePy is unofficial and unaffiliated with Al Kamel Systems, the FIA,
the ACO or the championships.

Tables in the latest export: {files}

SHA-256 of these tables. An export over this one (overwrite=True) removes those that it
does not write itself, if they have not changed:
{digests}
"""

_GUIDE = "https://romainfl50.github.io/EndurancePy/exports.html"


def _schema(columns: list[str], kind: str | None) -> dict[str, str]:
    if kind is not None and kind not in _SCHEMAS:
        raise ValueError(f"Unknown table kind {kind!r}. See {_GUIDE}")
    names = set(columns)
    matches = [
        schema
        for key, schema in _SCHEMAS.items()
        if (kind is None or kind == key) and names == schema.keys()
    ]
    if len(names) != len(columns):
        raise ValueError("Duplicate columns in table schema")
    if not matches:
        if len(columns) == 1:
            raise ValueError(
                "Unknown schema with one column. Check the CSV separator (comma)."
            )
        # A nearby schema is only a diagnostic, never a reason to accept a table.
        closest = kind or min(_SCHEMAS, key=lambda k: len(names ^ _SCHEMAS[k].keys()))
        expected = _SCHEMAS[closest].keys()
        if names.isdisjoint(expected) and kind is None:
            raise ValueError(f"Unsupported table schema. See {_GUIDE}")
        raise ValueError(
            f"Expected a complete schema (closest: {closest}). "
            f"Missing columns {sorted(expected - names)}, "
            f"unexpected columns {sorted(names - expected, key=str)}. "
            f"See {_GUIDE}"
        )
    if len(matches) > 1:
        raise ValueError("Ambiguous table schema. Specify kind= explicitly.")
    return matches[0]


def _check_dtypes(data: pd.DataFrame, schema: dict[str, str]) -> None:
    for column, dtype in schema.items():
        actual = data[column].dtype
        if (
            dtype == "string"
            and isinstance(actual, pd.StringDtype)
            and actual.na_value is pd.NA
        ):
            continue
        if actual != pd.api.types.pandas_dtype(dtype):
            raise ValueError(
                f"Expected schema dtype {dtype} for {column}, got {data[column].dtype}"
            )


def _licences(value: Any) -> dict[str, str]:
    if not isinstance(value, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items()
    ):
        raise ValueError("DriverCategories must map text names to text codes")
    return value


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
                    json.dumps(_licences(categories[car]), ensure_ascii=False)
                    if car in categories
                    else None
                    for car in table["CarNumber"]
                ],
                dtype="string",
            )
    return table


def _encode(value: Any) -> str:
    if pd.isna(value):
        return ""
    if isinstance(value, pd.Timedelta):
        # Integer arithmetic keeps negative sub-millisecond times exact.
        seconds, ns = divmod(abs(value.value), 1_000_000_000)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        sign = "-" if value.value < 0 else ""
        fraction = f"{ns:09d}".rstrip("0").ljust(3, "0")
        return f"{sign}{hours}:{minutes:02d}:{seconds:02d}.{fraction}"
    if isinstance(value, str):
        if not value:
            return _EMPTY
        # Escape our own marker as well as possible spreadsheet formulas.
        if value.startswith(("\\", "\t", "\r", "\n")) or value.lstrip().startswith(
            ("=", "+", "-", "@")
        ):
            return "\\" + value
    return str(value)


def _decode(text: str, dtype: str) -> Any:
    if not text:
        if dtype == "int64":
            raise ValueError("Missing non-nullable integer")
        return None
    if dtype == "string":
        return "" if text == _EMPTY else text.removeprefix("\\")
    if dtype == "timedelta64[ns]":
        match = _DURATION.fullmatch(text)
        if not match:
            raise ValueError("Expected H:MM:SS.mmm with up to nine fractional digits")
        sign, hours, minutes, seconds, fraction = match.groups()
        total = (int(hours) * 60 + int(minutes)) * 60 + int(seconds)
        ns = total * 1_000_000_000 + int(fraction.ljust(9, "0"))
        if ns > pd.Timedelta.max.value:
            raise ValueError("Duration out of range")
        return pd.Timedelta(-ns if sign else ns, unit="ns")
    if dtype == "datetime64[ns]":
        if not _DATE.fullmatch(text):  # Timestamp also accepts "now" or "12:30".
            raise ValueError("Expected YYYY-MM-DD HH:MM:SS")
        return pd.Timestamp(text)
    if dtype == "boolean":
        if text not in ("True", "False"):
            raise ValueError(f"Invalid boolean {text!r}")
        return text == "True"
    if dtype in ("Int64", "int64"):
        number = int(text)
        if not -(2**63) <= number < 2**63:
            raise ValueError("Integer out of range")
        return number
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
        others = columns.copy()
        others.remove(_CATEGORIES)
        if _schema(others, kind) is not RESULTS_COLUMNS:
            raise ValueError("DriverCategories requires the results schema")
        return {**RESULTS_COLUMNS, _CATEGORIES: "string"}
    names = set(columns)
    if (
        kind in (None, "laps")
        and _OLD_LAPS_COLUMNS.keys() <= names
        and len(names) == len(columns)
    ):
        _schema([name for name in columns if name not in _OLD_LAPS_COLUMNS], "laps")
        return {**LAPS_COLUMNS, **_OLD_LAPS_COLUMNS}
    return _schema(columns, kind)


def _lines(stream: TextIO, label: str) -> Iterator[str]:
    for number, line in enumerate(stream, 1):
        if not line.endswith(("\n", "\r")):
            raise ValueError(f"{label}, line {number}: truncated CSV (missing newline)")
        yield line


def _read_csv(path: Path, kind: str | None) -> pd.DataFrame:
    label = display_path(path)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(_lines(stream, label), strict=True)
        try:
            columns = next(reader, [])
            if not columns:
                raise ValueError(f"{label}: empty file or first line")
            schema = _file_schema(columns, kind)
            values: dict[str, list[Any]] = {name: [] for name in columns}
            for row in reader:
                if len(row) != len(columns):
                    column = (
                        columns[len(row)]
                        if len(row) < len(columns)
                        else str(len(columns) + 1)
                    )
                    raise ValueError(
                        f"{label}, line {reader.line_num}, column {column}: "
                        f"expected {len(columns)} fields, got {len(row)}"
                    )
                for name, text in zip(columns, row, strict=True):
                    try:
                        values[name].append(_decode(text, schema[name]))
                    except (ValueError, OverflowError) as exc:
                        raise ValueError(
                            f"{label}, line {reader.line_num}, column {name}: {exc}"
                        ) from exc
        except csv.Error as exc:
            raise ValueError(f"{label}, line {reader.line_num}: {exc}") from exc
        except UnicodeDecodeError as exc:
            raise ValueError(f"{label}: not a UTF-8 file ({exc.reason})") from exc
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
    The empty columns that laps had until 0.8.1 are left out.
    """
    return read_local(path, lambda source: _read_export(source, kind))


def _read_export(source: Path, kind: str | None) -> pd.DataFrame:
    _check_suffix(source)
    if source.suffix.lower() == ".csv":
        table = _read_csv(source, kind)
    else:
        # Give pandas a stream so it cannot interpret the path as a URL.
        with source.open("rb") as stream:
            table = pd.read_parquet(stream, engine="pyarrow")
        schema = _file_schema(list(table.columns), kind)
        restore_parquet_strings(table)
        _check_dtypes(table, schema)
        table = table.reset_index(drop=True)
    # Only a user can have filled one of them: then it stays.
    table = table.drop(
        columns=[
            name
            for name in _OLD_LAPS_COLUMNS
            if name in table
            and set(table[name].dropna()) <= ({False} if name == "Generated" else set())
        ]
    )
    if _CATEGORIES in table:
        licences = table.pop(_CATEGORIES)
        categories = {}
        for line, (car, value) in enumerate(
            zip(table["CarNumber"], licences, strict=True), 2
        ):
            if pd.notna(value):
                try:
                    categories[car] = _licences(json.loads(value))
                except ValueError as exc:
                    raise ValueError(
                        f"{display_path(source)}, line {line}, "
                        "column DriverCategories: expected JSON mapping "
                        "text names to text codes"
                    ) from exc
        table.attrs["driver_categories"] = categories
    return table


def _session_tables(session: Session) -> dict[str, pd.DataFrame]:
    tables = {}
    for kind in _SESSION_TABLES:
        try:
            data = getattr(session, "weather_data" if kind == "weather" else kind)
        except DataNotLoadedError:
            continue
        tables[kind] = _prepare(data, kind)
    if not tables:
        raise ValueError("Session has no loaded tables. Call Session.load() first.")
    return tables


def _present_tables(folder: Path) -> list[str]:
    """The files of a folder that have the name of a session table."""
    names = [f"{kind}.{suffix}" for kind in _SESSION_TABLES for suffix in _FORMATS]
    # Unlike Path.is_file, never raises when a link leads to a forbidden folder.
    return [name for name in names if os.path.isfile(folder / name)]


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _previous_tables(folder: Path) -> dict[str, str]:
    """The tables that the last export wrote in a folder, with their digests.

    A table that changed since belongs to the user and is not in the result. Neither
    is a read-only one or a link. Exports of 0.8.1 and before have no digests.
    """
    source = folder / "NOTICE.txt"
    if not os.path.isfile(source):
        return {}
    try:
        notice = source.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    digests = {name: digest for digest, name in _DIGEST.findall(notice)}
    found = {}
    for name in _present_tables(folder):
        path = folder / name
        if name not in digests or path.is_symlink():
            continue
        try:
            if os.access(path, os.W_OK) and digests[name] == _digest(path):
                found[name] = digests[name]
        except OSError:  # unreadable: leave it
            continue
    return found


def _link_or_copy(source: Path, target: Path) -> None:
    try:
        target.hardlink_to(source)
    except FileExistsError:
        raise
    except OSError:
        # Some shares have no hard links. Only clean up a file we created.
        output = target.open("xb")
        try:
            with output, source.open("rb") as stream:
                shutil.copyfileobj(stream, output)
        except BaseException:
            target.unlink()
            raise


def _publish(
    staging: Path, names: list[str], overwrite: bool, removed: dict[str, str]
) -> None:
    folder = staging.parent
    linked: set[str] = set()
    several = len(names) + len(removed) > 1
    try:
        for name in names:
            source, target = staging / name, folder / name
            if overwrite:
                if several and os.path.lexists(target):
                    _check_replaceable(target)
                    target.replace(_backup(source))  # keeps its rights, or a link
                source.replace(target)
            elif os.name == "nt":
                source.rename(target)  # On Windows rename never replaces a file.
            else:
                linked.add(name)  # first: an interruption can follow the link
                try:
                    _link_or_copy(source, target)
                except FileExistsError:
                    linked.discard(name)
                    raise
        for name, digest in removed.items():
            target, backup = folder / name, _backup(staging / name)
            target.replace(backup)
            if not backup.is_file() or _digest(backup) != digest:
                raise OSError(f"{target} changed during the export")
    except BaseException as exc:
        # One file replaced in one step is either the old one or the new one.
        if several or not overwrite:
            _roll_back(staging, names, linked, removed, exc)
        raise


def _check_replaceable(target: Path) -> None:
    """Refuse what replacing a file in one step refuses, but moving it does not."""
    if target.is_dir() and not target.is_symlink():
        raise IsADirectoryError(target)
    if os.name == "nt" and not os.access(target, os.W_OK):
        raise PermissionError(f"{target} is read-only")


def _backup(source: Path) -> Path:
    return source.with_name(source.name + ".bak")


def _roll_back(
    staging: Path,
    names: list[str],
    linked: set[str],
    removed: dict[str, str],
    cause: BaseException,
) -> None:
    """Put the previous files back, and use up their backups.

    Only the files on disk tell what was done: an interruption can come between a move
    and any note of it.
    """
    failures = []
    for name in reversed([*names, *removed]):
        source, target = staging / name, staging.parent / name
        backup = _backup(source)
        saved = os.path.lexists(backup)
        published = name not in removed and (name in linked or not source.exists())
        try:
            if saved:
                if not published and os.path.lexists(target):  # someone wrote a new one
                    raise FileExistsError(target)
                backup.replace(target)
            elif published:
                target.unlink(missing_ok=True)
        except OSError:
            failures.append(
                f"restore {name} from {backup}"
                if saved
                else f"remove the new file {target}"
            )
    if failures:
        raise OSError(f"Could not {', or '.join(failures)}") from cause


def _holds_backups(staging: Path) -> bool:
    try:
        return any(name.endswith(".bak") for name in os.listdir(staging))
    except OSError:  # unknown: keep the folder
        return True


@contextmanager
def _staged(
    folder: Path,
    names: list[str],
    overwrite: bool,
    removed: dict[str, str] | None = None,
) -> Iterator[Path]:
    """Give a directory to write ``names`` in, then move them all to ``folder``.

    Nothing is moved if the block fails. Existing files need ``overwrite``. The files
    ``removed``, given with their digests, leave the folder at the same time.
    """
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        if not overwrite and os.path.lexists(folder / name):
            raise FileExistsError(folder / name)

    # Inherit the destination's permissions, including shared Windows ACLs.
    staging = folder / f".endurancepy-{uuid4().hex}"
    staging.mkdir()
    published = False
    try:
        yield staging
        _publish(staging, names, overwrite, removed or {})
        published = True
    finally:
        # A backup still there was not restored: it is the only copy.
        if not published and _holds_backups(staging):
            LOGGER.warning("The previous files (.bak) are in %s", staging)
        else:
            try:
                shutil.rmtree(staging)
            except OSError as exc:  # The files are in place, or it already failed.
                LOGGER.warning("Could not remove temporary directory: %s", exc)


def export(
    data: Session | pd.DataFrame,
    path: str | os.PathLike[str],
    *,
    format: str | None = None,
    kind: str | None = None,
    overwrite: bool = False,
) -> Path:
    """Save a complete table (.csv or .parquet) or a Session (directory).

    Return the written file or directory path. Session format defaults to
    "csv". For a table, kind checks the schema. Existing files require
    overwrite=True, which also removes the other tables of the previous session
    export, unless they changed since. The supported schemas and the limitations are
    in the guide:
    https://romainfl50.github.io/EndurancePy/exports.html
    """
    from endurancepy import __version__

    if not isinstance(overwrite, bool):
        raise TypeError("overwrite must be True or False")
    target = Path(path)
    if isinstance(data, Session):
        if target.suffix.lower() in (".csv", ".parquet"):
            raise ValueError(
                "A session needs a directory path without .csv or .parquet"
            )
        if format is not None and not isinstance(format, str):
            raise TypeError("Session format must be a string (csv or parquet)")
        if kind is not None:
            raise ValueError("kind is only for a single table")
        suffix = "csv" if format is None else format.lower()
        if suffix not in _FORMATS:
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
    removed: dict[str, str] = {}
    if isinstance(data, Session):
        names.append("NOTICE.txt")
        previous = _previous_tables(folder) if overwrite else {}
        removed = {name: previous[name] for name in previous.keys() - files.keys()}
    with _staged(folder, names, overwrite, removed) as staging:
        for name, table in files.items():
            _write_table(table, staging / name)
        if isinstance(data, Session):
            notice = _NOTICE.format(
                version=__version__,
                files=", ".join(files),
                digests="\n".join(f"{_digest(staging / n)}  {n}" for n in files),
            )
            (staging / "NOTICE.txt").write_text(notice, encoding="utf-8")
    if isinstance(data, Session):
        if others := [name for name in _present_tables(folder) if name not in files]:
            LOGGER.warning(
                "%s also holds %s, which this export did not write.",
                folder,
                ", ".join(others),
            )
    return target
