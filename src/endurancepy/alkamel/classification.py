"""Parser for the Al Kamel Classification CSV -> ``SessionResults``.

Targets the race classification layout (verified real header)::

    POSITION;NUMBER;TEAM;DRIVER_1;DRIVER_2;DRIVER_3;DRIVER_4;VEHICLE;TYRES;
    CLASS;GROUP;DIVISION;STATUS;LAPS;TOTAL_TIME;GAP_FIRST;GAP_PREVIOUS;
    FL_LAPNUM;FL_TIME;FL_KPH;DRIVER_5;

Times use an apostrophe for minutes (e.g. ``5:58'12.345``, ``1'52.345``). The
parser is tolerant: practice/qualifying classifications use a different, wider
schema with DRIVER1_FIRSTNAME / DRIVER1_SECONDNAME through driver 6.
Missing columns are left empty. When a Classification CSV is
not available, results are instead derived from the laps (see
:mod:`endurancepy.results`).
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pandas as pd

from endurancepy._types import RESULTS_COLUMNS, empty_column, is_unclassified
from endurancepy.alkamel.headers import _numeric, read_alkamel_csv
from endurancepy.alkamel.timeparse import _durations
from endurancepy.core import SessionResults
from endurancepy.pace import _category_code, _name_key

if TYPE_CHECKING:
    from endurancepy.core import Session

_DRIVER_COLUMNS = ["DRIVER_1", "DRIVER_2", "DRIVER_3", "DRIVER_4", "DRIVER_5"]


def read_classification(
    source: bytes | str | os.PathLike[str], *, session: Session | None = None
) -> SessionResults:
    """Read and parse a Classification CSV (bytes or path) into ``SessionResults``."""
    return to_results(read_alkamel_csv(source), session=session)


def to_results(raw: pd.DataFrame, *, session: Session | None = None) -> SessionResults:
    """Convert a normalised Classification DataFrame into ``SessionResults``."""
    cols = set(raw.columns)

    def get(*names: str) -> pd.Series | None:
        for name in names:
            if name in cols:
                return raw[name].reset_index(drop=True)
        return None

    if len(raw) == 0:
        empty = {
            name: empty_column(dtype, pd.RangeIndex(0))
            for name, dtype in RESULTS_COLUMNS.items()
        }
        return SessionResults(empty, session=session)

    index = pd.RangeIndex(len(raw))

    def text(series: pd.Series | None) -> pd.Series:
        if series is None:
            return pd.Series(pd.NA, index=index, dtype="string")
        return series.replace("", pd.NA).astype("string")

    def clock(series: pd.Series | None) -> pd.Series:
        if series is None:
            return pd.Series(pd.NaT, index=index, dtype="timedelta64[ns]")
        return _durations(series.astype("string").str.replace("'", ":", regex=False))

    def counter(series: pd.Series | None, minimum: int) -> pd.Series:
        if series is None:
            return empty_column("Int64", index)
        values = _numeric(series)
        valid = (values >= minimum) & (values < 2**63) & (values % 1 == 0)
        return values.where(valid).astype("Int64")

    position = counter(get("POSITION", "POS"), 1)

    categories: dict[str, dict[str, str]] = {}
    numbers = text(get("NUMBER"))
    driver_cols = [c for c in _DRIVER_COLUMNS if c in cols]
    if driver_cols:
        crew = (
            raw[driver_cols]
            .apply(
                lambda row: "; ".join(
                    v for v in row if isinstance(v, str) and v.strip()
                ),
                axis=1,
            )
            .reset_index(drop=True)
        )
    else:
        # Wide practice/qualifying files split names into up to six slots.
        names = []
        for slot in range(1, 7):
            first = text(get(f"DRIVER{slot}_FIRSTNAME")).fillna("")
            last = text(get(f"DRIVER{slot}_SECONDNAME")).fillna("")
            driver = (first + " " + last).str.strip()
            names.append(driver)
            # Some race classifications also use this layout. A missing
            # licence must not shift later slots onto the wrong driver.
            licences = get(f"DRIVER{slot}_LICENSE")
            if licences is not None:
                for car, name, value in zip(numbers, driver, licences, strict=True):
                    if pd.notna(car) and name and isinstance(value, str):
                        if code := _category_code(value):
                            categories.setdefault(car, {})[_name_key(name)] = code
        crew = pd.Series(
            ["; ".join(filter(None, row)) for row in zip(*names, strict=True)],
            index=index,
        )

    vehicle = get("VEHICLE")
    manufacturer = get("MANUFACTURER")
    if manufacturer is None and vehicle is not None:
        manufacturer = vehicle.map(
            lambda v: v.split()[0] if isinstance(v, str) and v.strip() else pd.NA
        )

    summary = pd.DataFrame(
        {
            "CarNumber": numbers,
            "Class": text(get("CLASS")),
            "Manufacturer": text(manufacturer),
            "Vehicle": text(vehicle),
            "Tyres": text(get("TYRES", "TIRES")),
            "TeamName": text(get("TEAM")),
            "Crew": crew.astype("string"),
            "Position": position,
            "Time": clock(get("TOTAL_TIME")),
            "BestLapTime": clock(get("FL_TIME", "TIME")),
            "Status": text(get("STATUS")),
            "Laps": counter(get("LAPS"), 0),
        }
    )
    summary = summary.sort_values("Position", kind="stable").reset_index(drop=True)
    # Race files can give even retired cars a numeric result order. Preserve
    # that order, but only rank classified cars within a class. A missing
    # STATUS (e.g. qualifying) does not disqualify an entry.
    ranked = summary["Position"].mask(is_unclassified(summary["Status"]))
    # pandas 2.x can turn ranks for missing group keys into the minimum int64.
    classes = summary["Class"].dropna()
    summary["PositionInClass"] = (
        ranked.loc[classes.index]
        .groupby(classes, sort=False)
        .rank(method="min")
        .astype("Int64")
        .reindex(summary.index)
    )
    summary["ClassifiedPosition"] = summary["Position"].astype("string")
    summary["ClassifiedPositionInClass"] = summary["PositionInClass"].astype("string")

    columns: dict[str, pd.Series] = {}
    for name, dtype in RESULTS_COLUMNS.items():
        if name in summary.columns:
            columns[name] = summary[name].reset_index(drop=True).astype(dtype)
        else:
            columns[name] = empty_column(dtype, pd.RangeIndex(len(summary)))
    results = SessionResults(columns, session=session)
    results._categories = categories
    return results
