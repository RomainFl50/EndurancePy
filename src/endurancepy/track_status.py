"""Reconstruct the track-status (flag) timeline from lap data.

The Analysis CSV records the flag in force as each car crossed the finish line
(``FLAG_AT_FL``). Collapsing those crossings into a chronological sequence of
flag *changes* yields a session-wide track-status timeline, similar to FastF1's
``Session.track_status`` but with endurance-specific states (FCY and Code 60)
in addition to green/SC/red.
"""

from __future__ import annotations

import pandas as pd

from endurancepy._types import TRACK_STATUS_COLUMNS
from endurancepy.alkamel.clock import real_times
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

    The crossings are put in the order of their real times, as the session clock can
    stop under a red flag, then give the same times again. ``Time`` keeps the session
    time, so it can decrease after a stoppage. A warning tells when the laps do not
    say enough to place every crossing.
    """
    empty = {
        name: pd.Series(dtype=dtype) for name, dtype in TRACK_STATUS_COLUMNS.items()
    }
    if len(laps) == 0:
        return pd.DataFrame(empty)

    real, certain = real_times(laps)
    if not certain:
        LOGGER.warning(
            "The session clock stopped and some laps are missing: the order of some "
            "flags is uncertain."
        )
    events = pd.DataFrame(laps)[["Time", "TrackStatus"]].assign(_Real=real.array)
    events = events.dropna(subset=["Time"])
    events = events[events["TrackStatus"].notna()]
    if len(events) == 0:
        return pd.DataFrame(empty)
    events = events.sort_values("_Real", kind="stable")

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
