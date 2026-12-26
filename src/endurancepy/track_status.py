"""Reconstruct the track-status (flag) timeline from lap data.

The Analysis CSV records the flag in force as each car crossed the finish line
(``FLAG_AT_FL``). Collapsing those crossings into a chronological sequence of
flag *changes* yields a session-wide track-status timeline, similar to FastF1's
``Session.track_status`` but with endurance-specific states (FCY and Code 60)
in addition to green/SC/red.
"""

from __future__ import annotations

import pandas as pd

from endurancepy._clock import ordering_times
from endurancepy._types import TRACK_STATUS_COLUMNS
from endurancepy.core import Laps
from endurancepy.logger import LOGGER

#: Map raw Al Kamel finish-line flags to readable statuses.
FLAG_STATUS: dict[str, str] = {
    "GF": "GreenFlag",
    "FCY": "FullCourseYellow",
    "SC": "SafetyCar",
    "SF": "SafetyCar",  # Al Kamel's safety-car flag in WEC and ELMS
    "VSC": "VirtualSafetyCar",
    "FF": "Chequered",
    "CODE60": "Code60",
    "C60": "Code60",
    "YF": "Yellow",
    "YEL": "Yellow",
    "YELLOW": "Yellow",
    "RF": "RedFlag",
    "RED": "RedFlag",
}


def status_for_flag(flag: str) -> str:
    """Map a raw flag code (e.g. ``"FCY"``) to a readable status."""
    code = str(flag).strip().upper()
    return FLAG_STATUS.get(code, code)


def from_laps(laps: Laps) -> pd.DataFrame:
    """Return observed status changes, retaining input order for tied times.

    Crossing flags cannot establish exact transition times or which of two
    simultaneous observations took precedence.

    The session clock can stop under a red flag, then give the same times again. The
    crossings are put in their real order if the time of day proves it for all of them.
    Otherwise they stay in the order of the session clock, with a warning if it is
    doubtful. ``Time`` stays the session time, so it can decrease.
    """
    if len(laps) == 0:
        return changes(laps, pd.Series(dtype="timedelta64[ns]"))
    flags = laps["TrackStatus"].astype("string").str.strip().fillna("")
    seen = laps["Time"].notna() & flags.ne("")
    order, certain = ordering_times(laps, seen)
    if seen.any() and not certain:
        LOGGER.warning(
            "The session clock may have stopped, and the laps do not prove the real "
            "order of all the crossings: the order of some flags is uncertain."
        )
    return changes(laps, order)


def changes(laps: Laps, order: pd.Series) -> pd.DataFrame:
    """The status changes of the crossings sorted by ``order``."""
    empty = {
        name: pd.Series(dtype=dtype) for name, dtype in TRACK_STATUS_COLUMNS.items()
    }
    if len(laps) == 0:
        return pd.DataFrame(empty)

    events = pd.DataFrame(laps)[["Time", "TrackStatus"]].assign(_order=order.array)
    events = events.dropna(subset=["Time"])
    events = events[events["TrackStatus"].notna()]
    if len(events) == 0:
        return pd.DataFrame(empty)
    events = events.sort_values("_order", kind="stable")

    labels = {flag: status_for_flag(flag) for flag in events["TrackStatus"].unique()}
    events["Status"] = events["TrackStatus"].map(labels).astype("string")
    events = events[events["Status"] != ""]
    status = events["Status"]
    changed = status.ne(status.shift()).fillna(True).astype(bool)
    changes = events[changed].reset_index(drop=True)
    return pd.DataFrame(
        {
            "Time": changes["Time"].astype("timedelta64[ns]"),
            "Status": changes["Status"],
            "Message": changes["TrackStatus"].astype("string"),
        }
    )
