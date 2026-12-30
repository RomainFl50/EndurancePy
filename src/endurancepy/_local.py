"""Local input paths shared by sessions, archive readers and exports."""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

_T = TypeVar("_T")

# A single letter before a colon can be a Windows drive.
_LIKE_URL = re.compile(r"[?#@]|https?\W*:|[a-z][a-z0-9+.-]+:[/\\]", re.I)
_PARAMETERS = re.compile(r"\.(?:csv|parquet)[?#]|[?#][\w.-]*token=", re.I)
_HIDDEN = "(hidden: it can be an address)"


def read_local(source: str | os.PathLike[str], reader: Callable[[Path], _T]) -> _T:
    """Keep useful local errors without repeating a possible private address."""
    text = os.fspath(source)
    path = Path(text)
    # A scheme-relative address can trigger a network share lookup on Windows.
    # The question mark in an extended Windows path is part of its prefix.
    if text.startswith("\\\\?\\"):
        text = text[4:]
        if text[:4].upper() == "UNC\\":
            text = "\\\\" + text[4:]
    normalized = text.replace("\\", "/")
    if normalized.startswith("//") and (
        "@" in normalized[2:].partition("/")[0]
        or "?" in normalized[2:]
        or _PARAMETERS.search(text)
    ):
        raise OSError(None, "Expected a local file", _HIDDEN)
    try:
        return reader(path)
    except OSError as exc:
        # Keep names such as "race #1.csv" inside an existing local directory.
        if not _LIKE_URL.search(re.sub(r"[\t\r\n]", "", text)) or (
            not _PARAMETERS.search(text) and os.path.isdir(os.path.dirname(text))
        ):
            raise
        hidden = OSError(exc.errno, exc.strerror, _HIDDEN)
    # Leave the original exception out of the traceback.
    raise hidden
