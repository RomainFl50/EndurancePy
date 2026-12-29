"""Parser for the Al Kamel Weather CSV (``26_Weather_*.CSV``).

Verified real header (semicolon-separated)::

    TIME_UTC_SECONDS;TIME_UTC_STR;AIR_TEMP;TRACK_TEMP;HUMIDITY;PRESSURE;
    WIND_SPEED;WIND_DIRECTION;RAIN;

Produces the same channels as FastF1's ``weather_data`` where available. ``Time``
is relative to the first sample (derived from ``TIME_UTC_SECONDS``).

Older files have no ``RAIN``, and it often holds -1 or -999: no gauge. A gauge can
also stay at 0 in a wet race, and dry ones have tiny amounts or one isolated value.
``Rainfall`` is thus only known when the gauge measures rain twice in the session.
"""

from __future__ import annotations

import os

import numpy as np
import pandas as pd

from endurancepy._types import WEATHER_COLUMNS
from endurancepy.alkamel.headers import _numeric, read_alkamel_csv

#: The smallest amount that counts as rain. Dry races have values up to 0.09.
_RAIN = 0.1


def read_weather(source: bytes | str | os.PathLike[str]) -> pd.DataFrame:
    """Read and parse a Weather CSV (bytes or path) into a weather DataFrame."""
    return to_weather(read_alkamel_csv(source))


def to_weather(raw: pd.DataFrame) -> pd.DataFrame:
    """Convert a normalised Weather DataFrame into FastF1-style ``weather_data``."""
    index = pd.RangeIndex(len(raw))

    def num(name: str) -> pd.Series:
        if name in raw.columns:
            return _numeric(raw[name])
        return pd.Series(np.nan, index=index)

    def sensor(name: str) -> pd.Series:
        """A channel that reads exactly 0 when its sensor is not working."""
        values = num(name)
        return values.mask(values.eq(0))

    epoch = num("TIME_UTC_SECONDS")
    limit = pd.Timedelta.max.total_seconds()
    epoch = epoch.where(epoch.abs() < limit)
    elapsed = epoch - epoch.min()
    time = pd.to_timedelta(elapsed.where(elapsed < limit), unit="s", errors="coerce")

    data = {
        "Time": time,
        "AirTemp": sensor("AIR_TEMP"),
        "TrackTemp": sensor("TRACK_TEMP"),
        "Humidity": sensor("HUMIDITY"),
        "Pressure": sensor("PRESSURE"),
        "Rainfall": _rainfall(num("RAIN")),
        "WindSpeed": num("WIND_SPEED"),
        "WindDirection": num("WIND_DIRECTION"),
    }
    frame = pd.DataFrame(data)
    return frame.astype(WEATHER_COLUMNS)


def _rainfall(amount: pd.Series) -> pd.Series:
    rain = amount.ge(_RAIN)
    known = (rain | amount.eq(0)) & (rain.sum() >= 2)
    return rain.astype("boolean").where(known)
