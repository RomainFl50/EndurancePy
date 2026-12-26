"""Shared preparation and formatting of the interactive charts."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

#: Anchor a timedelta onto a clock so a Plotly date axis renders M:SS.mmm ticks.
_EPOCH = pd.Timestamp(0)


#: Label used when a row has no ``Class`` value.
_UNKNOWN_CLASS = "Unknown"


#: Above this point count, switch ``lines+markers`` traces to ``lines`` for readability.
_DENSE_POINT_THRESHOLD = 1000


def _import_go() -> Any:
    """Import ``plotly.graph_objects`` or raise a helpful error."""
    try:
        import plotly.graph_objects as go
    except ImportError as exc:  # pragma: no cover - depends on optional extra
        raise ImportError(
            "plotly is required for interactive charts. Install it with: "
            'pip install "endurancepy[interactive]"'
        ) from exc
    return go


def _laps_frame(source: Any) -> pd.DataFrame:
    """Accept a Session (use its ``laps``) or a Laps/DataFrame directly (copied)."""
    laps = getattr(source, "laps", source)
    return pd.DataFrame(laps, copy=True)


def _has_columns(frame: pd.DataFrame, *columns: str) -> bool:
    """Return ``True`` when every required column exists in ``frame``."""
    return all(col in frame.columns for col in columns)


def _clean_class_series(frame: pd.DataFrame) -> pd.Series:
    """Return a non-empty string Class series, filling missing values."""
    if "Class" not in frame.columns:
        return pd.Series(_UNKNOWN_CLASS, index=frame.index, dtype="object")
    raw = frame["Class"]
    cleaned = raw.astype("object").where(raw.notna(), _UNKNOWN_CLASS).astype(str)
    cleaned = cleaned.str.strip()
    return cleaned.where(
        ~cleaned.isin(("", "<NA>", "nan", "NaN", "None")), _UNKNOWN_CLASS
    )


def _clean_car_series(series: pd.Series) -> pd.Series:
    """Convert non-null car numbers to stripped strings."""
    return series.astype(str).str.strip()


def _car_sort_key(car: str) -> tuple[int, Any]:
    """Sort car numbers numerically when possible, else lexically."""
    text = str(car).strip()
    return (0, int(text)) if text.isdigit() else (1, text)


def _to_timedelta_series(series: pd.Series) -> pd.Series:
    """Coerce a duration series safely to ``timedelta64[ns]`` (pandas 2 & 3)."""
    if pd.api.types.is_timedelta64_dtype(series):
        return series
    if pd.api.types.is_datetime64_any_dtype(series):
        # Assigning ``df[col] = pd.NaT`` in pandas 3 produces ``datetime64[s]``
        # rather than ``timedelta64[ns]``, which ``pd.to_timedelta`` rejects.
        return pd.Series(pd.NaT, index=series.index, dtype="timedelta64[ns]")
    try:
        return pd.to_timedelta(series, errors="coerce")
    except (TypeError, ValueError):
        return pd.Series(pd.NaT, index=series.index, dtype="timedelta64[ns]")


def _format_seconds_list(seconds: np.ndarray, *, millis: bool = True) -> list[str]:
    """Vector-fast equivalent of :func:`format_timedelta` over seconds."""
    out: list[str] = []
    for val in seconds:
        if not np.isfinite(val):
            out.append("")
            continue
        total_ms = round(float(val) * 1000)
        sign = "-" if total_ms < 0 else ""
        total_ms = abs(total_ms)
        ms = total_ms % 1000
        total_s = total_ms // 1000
        hours, rem = divmod(total_s, 3600)
        minutes, secs = divmod(rem, 60)
        tail = f".{ms:03d}" if millis else ""
        if hours:
            out.append(f"{sign}{hours}:{minutes:02d}:{secs:02d}{tail}")
        else:
            out.append(f"{sign}{minutes}:{secs:02d}{tail}")
    return out


def _duration_axis_data(
    series: pd.Series, *, need_labels: bool = False
) -> tuple[pd.Series | np.ndarray, dict[str, Any], str, list[str] | None]:
    """Build y values, y-axis config, and hover token for timedeltas.

    Uses a timezone-naive Plotly date axis (millisecond precision) for durations
    in ``[0, 24h)`` so interactive zooming automatically recomputes clock ticks
    and hover renders natively without duplicating 38k formatted strings:

    * ``< 1h``: ``%M:%S.%L``
    * ``1h .. <24h``: ``%H:%M:%S`` (and ``%H:%M:%S.%L`` on hover / zoomed in)

    Falls back to a numeric seconds axis with formatted ``customdata`` strings
    when negative or ``>= 24h`` durations are present so values never wrap.
    """
    td = _to_timedelta_series(series)
    secs = td.dt.total_seconds().to_numpy(dtype="float64")
    finite = secs[np.isfinite(secs)]
    if len(finite) == 0:
        return secs, {}, "%{y:.3f}s", None
    min_s = float(finite.min())
    max_s = float(finite.max())
    if min_s < 0.0 or max_s >= 86400.0:
        labels = _format_seconds_list(secs, millis=True)
        return secs, {"ticksuffix": "s"}, "%{customdata[0]}", labels

    clock = (_EPOCH + td).dt.round("ms").astype("datetime64[ms]")
    if max_s >= 3600.0:
        axis_cfg: dict[str, Any] = {
            "tickformat": "%H:%M:%S",
            "tickformatstops": [
                {"dtickrange": [None, 10_000], "value": "%H:%M:%S.%L"},
                {"dtickrange": [10_000, None], "value": "%H:%M:%S"},
            ],
        }
        hover_token = "%{y|%H:%M:%S.%L}"
    else:
        axis_cfg = {"tickformat": "%M:%S.%L"}
        hover_token = "%{y|%M:%S.%L}"
    labels_out = _format_seconds_list(secs, millis=True) if need_labels else None
    return clock, axis_cfg, hover_token, labels_out


def _validate_dist_kind(kind: str) -> None:
    if kind not in ("box", "violin"):
        raise ValueError(f"Unknown kind {kind!r}; expected 'box' or 'violin'.")


def _is_flag(value: Any) -> bool:
    """``True`` for a real boolean, numpy's included."""
    return isinstance(value, (bool, np.bool_))


def _car_axis_height(n_cars: int, *, row: int = 22) -> int:
    """Sensible figure height so horizontal car-axis labels stay readable."""
    return max(320, row * n_cars + 140)


def _lap_array(series: pd.Series) -> np.ndarray:
    """Return ``int32`` laps when all integral, else ``float64``."""
    arr = series.to_numpy(dtype="float64")
    if np.all(np.isfinite(arr)) and np.all(arr == np.floor(arr)):
        return arr.astype(np.int32)
    return arr


def _prep(source: Any) -> pd.DataFrame:
    """Laps as a frame, sorted per car/lap (drops laps with no car or lap number)."""
    frame = _laps_frame(source)
    if frame.empty or not _has_columns(frame, "CarNumber", "LapNumber"):
        return pd.DataFrame()
    frame = frame.dropna(subset=["CarNumber", "LapNumber"])
    if frame.empty:
        return pd.DataFrame()
    frame = frame.copy()
    frame["_car"] = _clean_car_series(frame["CarNumber"])
    frame["_klass"] = _clean_class_series(frame)
    return frame.sort_values(["_car", "LapNumber"], kind="mergesort")
