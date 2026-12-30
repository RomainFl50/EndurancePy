"""Tolerant reading of Al Kamel CSV files.

The Analysis CSV is semicolon-separated, UTF-8 **with BOM**, and the first ~15
header tokens carry a leading space (e.g. ``" DRIVER_NUMBER"``). The header also
drifts across seasons/series (older files lack ``Sn_SECONDS``/``FLAG_AT_FL``; the
IMSA "WithSections" variant adds intermediate-loop columns) and the rows have a
trailing separator (an empty final column). Read fields as stripped strings,
normalise header names and drop unnamed columns. Parsers match columns by name.
"""

from __future__ import annotations

import csv
import io
import os
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from endurancepy._local import read_local
from endurancepy.exceptions import ParsingError


class _InvalidCSV(ParsingError, ValueError):
    """Malformed archive data, still a ValueError for existing callers."""


#: Encoding to use when reading Al Kamel CSV files (handles the BOM).
CSV_ENCODING = "utf-8-sig"

#: Field separator used by Al Kamel CSV files.
CSV_SEPARATOR = ";"


def normalize_header(name: str) -> str:
    """Normalise a raw CSV column name (strip BOM/whitespace, upper-case)."""
    return name.replace("﻿", "").strip().upper()


def normalize_headers(names: list[str]) -> list[str]:
    """Normalise a list of raw CSV column names."""
    return [normalize_header(name) for name in names]


def read_alkamel_csv(source: bytes | str | os.PathLike[str]) -> pd.DataFrame:
    """Read an Al Kamel CSV into a DataFrame of stripped strings.

    Parameters
    ----------
    source:
        Raw file bytes, or a path to a file on disk.

    Returns
    -------
    pandas.DataFrame
        All values as stripped strings; columns normalised (upper-case, no BOM
        or surrounding spaces); empty/unnamed trailing columns dropped.

    Semicolon, comma and tab separators are accepted. UTF-8 is preferred,
    with support for BOM-marked UTF-16 and legacy Windows-1252. Missing
    trailing fields are padded. Duplicate headers, extra data fields, malformed
    quoting and HTML responses raise ValueError.
    """
    if isinstance(source, (bytes, bytearray)):
        data = source
    else:
        data = read_local(source, Path.read_bytes)
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16")
    else:
        try:
            text = data.decode(CSV_ENCODING)
        except UnicodeDecodeError:
            if data.startswith(b"\xef\xbb\xbf"):
                raise  # explicitly UTF-8, possibly truncated
            text = data.decode("cp1252")
    if "\x00" in text:
        raise _InvalidCSV("Unexpected NUL byte in Al Kamel CSV")
    text = text.lstrip(" \r\n")
    if not text.strip():
        raise pd.errors.EmptyDataError("Missing Al Kamel CSV header")
    if text.lstrip().startswith("<"):
        raise _InvalidCSV("Expected Al Kamel CSV, received HTML or XML")

    # Detect the separator from the header only. Decimal commas and quoted
    # punctuation in data rows must not influence the choice.
    header = text.split("\n", 1)[0].split("\r", 1)[0]
    unquoted = "".join(header.split('"')[::2])
    sep = next((c for c in (CSV_SEPARATOR, "\t", ",") if c in unquoted), CSV_SEPARATOR)
    reader = csv.reader(
        io.StringIO(text, newline=""), delimiter=sep, skipinitialspace=True, strict=True
    )
    try:
        names = normalize_headers(next(reader))
        keep = {
            i: name
            for i, name in enumerate(names)
            if name and not name.startswith("UNNAMED")
        }
        for name, count in Counter(keep.values()).items():
            if count > 1:
                raise _InvalidCSV(f"Duplicate Al Kamel CSV column: {name}")
        if not keep:
            raise pd.errors.EmptyDataError("Missing Al Kamel CSV header")

        # pandas can infer an index from excess fields, silently shifting
        # every value. Accept trailing separators and pad truncated rows.
        rows = []
        for row in reader:
            if not row:
                continue
            if any(field.strip() for field in row[len(names) :]):
                raise _InvalidCSV(f"Extra CSV field on line {reader.line_num}")
            rows.append([row[i].strip() if i < len(row) else "" for i in keep])
    except csv.Error as exc:
        raise _InvalidCSV(f"Invalid CSV on line {reader.line_num}: {exc}") from exc
    return pd.DataFrame(rows, columns=list(keep.values()), dtype=str)


def _numeric(values: pd.Series) -> pd.Series:
    """Parse finite numeric fields, including decimal commas."""
    text = (
        values.reset_index(drop=True)
        .astype("string")
        .str.replace(",", ".", regex=False)
    )
    numbers = pd.to_numeric(text, errors="coerce").astype("float64")
    return numbers.where(np.isfinite(numbers))
