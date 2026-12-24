"""Estimate running order from lap crossings when classification is absent.

Only the official classification can establish retirements, penalties and
entries without a recorded lap. Do not infer a finishing status from distance.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from endurancepy._types import RESULTS_COLUMNS
from endurancepy.core import Laps, SessionResults, _name_key

if TYPE_CHECKING:
    from endurancepy.core import Session


def _empty_column(dtype: str, index: pd.Index) -> pd.Series:
    if dtype.startswith("timedelta"):
        return pd.Series(pd.NaT, index=index, dtype="timedelta64[ns]")
    if dtype.startswith("datetime"):
        return pd.Series(pd.NaT, index=index, dtype="datetime64[ns]")
    if dtype == "float64":
        return pd.Series(np.nan, index=index, dtype="float64")
    if dtype == "Int64":
        return pd.Series(pd.NA, index=index, dtype="Int64")
    if dtype == "boolean":
        return pd.Series(pd.NA, index=index, dtype="boolean")
    return pd.Series(pd.NA, index=index, dtype="string")


def from_laps(laps: Laps, *, session: Session | None = None) -> SessionResults:
    """Reconstruct a :class:`SessionResults` from a :class:`Laps` table.

    Cars are ranked by laps completed (descending) then total time (ascending),
    both overall and within each class. Only identifiable cars with positive,
    whole lap numbers can be ranked. Status remains unknown.
    """
    frame = pd.DataFrame(laps)
    if not frame.empty:
        number = pd.to_numeric(frame["LapNumber"], errors="coerce")
        valid = number.gt(0) & number.mod(1).eq(0) & frame["CarNumber"].notna()
        frame = frame.loc[valid].assign(LapNumber=number[valid])

    if frame.empty:
        empty = {
            name: _empty_column(dtype, pd.RangeIndex(0))
            for name, dtype in RESULTS_COLUMNS.items()
        }
        return SessionResults(empty, session=session)

    # Keep one actual crossing per car: groupby.last() would fill a missing
    # final Time with an earlier lap's elapsed time and distort the order.
    frame = frame.sort_values("LapNumber", kind="stable")
    groups = frame.groupby("CarNumber", sort=False, observed=True)
    summary = frame.drop_duplicates("CarNumber", keep="last").set_index("CarNumber")
    summary = summary[["Class", "Manufacturer", "Team", "Time", "LapNumber"]].rename(
        columns={"Team": "TeamName", "LapNumber": "Laps"}
    )
    summary["BestLapTime"] = groups["LapTime"].min()
    summary["Crew"] = groups["Driver"].agg(
        lambda drivers: "; ".join(drivers.dropna().astype(str).unique())
    )
    summary = summary.reset_index()
    summary = summary.sort_values(
        ["Laps", "Time"], ascending=[False, True]
    ).reset_index(drop=True)
    summary["Position"] = summary.index + 1
    classes = summary["Class"].map(_name_key, na_action="ignore")
    summary["PositionInClass"] = (
        summary.groupby(classes, sort=False).cumcount() + 1
    ).astype("Int64")
    summary["ClassifiedPosition"] = summary["Position"].astype("string")
    summary["ClassifiedPositionInClass"] = summary["PositionInClass"].astype("string")

    index = pd.RangeIndex(len(summary))
    columns: dict[str, pd.Series] = {}
    for name, dtype in RESULTS_COLUMNS.items():
        if name in summary.columns:
            columns[name] = summary[name].reset_index(drop=True).astype(dtype)
        else:
            columns[name] = _empty_column(dtype, index)
    return SessionResults(columns, session=session)
