"""Parsing of Al Kamel time strings into pandas ``Timedelta`` values.

Times appear in several forms (``SS.mmm``, ``M:SS.mmm``, ``H:MM:SS.mmm``) and the
cumulative ``ELAPSED`` field can exceed 24 hours (e.g. ``24:01:02.345``), which a
plain clock parser would reject. A single duration parser handles all
cases; empty/invalid values become ``NaT``.
"""

from __future__ import annotations

import re

import pandas as pd

_DURATION = re.compile(
    r"(?P<sign>[+-]?)(?:(?:(?P<hours>\d+):)?(?P<minutes>\d+):)?"
    r"(?P<seconds>\d*)(?:[.,](?P<fraction>\d+))?"
)


def parse_duration(value: object) -> pd.Timedelta:
    """Parse a duration string (lap/sector time) into a ``Timedelta``.

    Accepts ``SS.mmm``, ``M:SS.mmm`` and ``H:MM:SS.mmm`` (hours may exceed 24).
    A leading sign and decimal point or comma are allowed. Returns
    ``pd.NaT`` for empty, malformed or out-of-range values.
    """
    return pd.Timedelta(_duration_ns(value), unit="ns")


def _duration_ns(value: object) -> int:
    match = _DURATION.fullmatch(str(value).strip())
    if not match or not (match["seconds"] or match["fraction"]):
        return pd.NaT.value
    # Construct integer nanoseconds directly. Floating-point seconds can lose
    # a nanosecond even at millisecond precision (e.g. 262.143).
    try:
        hours = int(match["hours"] or 0)
        minutes = int(match["minutes"] or 0)
        seconds = int(match["seconds"] or 0)
    except ValueError:  # Python's integer string conversion limit
        return pd.NaT.value
    if (match["hours"] and minutes >= 60) or (match["minutes"] and seconds >= 60):
        return pd.NaT.value
    fraction = (match["fraction"] or "")[:9].ljust(9, "0")
    ns = ((hours * 60 + minutes) * 60 + seconds) * 1_000_000_000 + int(fraction)
    if ns > pd.Timedelta.max.value:
        return pd.NaT.value
    return -ns if match["sign"] == "-" else ns


def _durations(values: pd.Series) -> pd.Series:
    """Force timedelta dtype even when every input parses as NaT."""
    return pd.Series([_duration_ns(v) for v in values], dtype="timedelta64[ns]")


def parse_elapsed(value: object) -> pd.Timedelta:
    """Parse a cumulative ``ELAPSED`` time, tolerating the >24h rollover."""
    return parse_duration(value)
