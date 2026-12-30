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
# Key names and their order vary. Do not rely on a list of known secrets.
_PRIVATE = re.compile(r"\.(?:csv|parquet)[?#]|[?#][^?#]*=|:[^/\\]*@", re.I)
_HIDDEN = "(hidden: it can be an address)"


def _address_text(raw: str) -> str:
    text = re.sub(r"[\t\r\n]", "", raw.replace("\\", "/"))
    # Both Windows device prefixes can introduce a UNC share. The question
    # mark in an extended path is part of its prefix, not a query.
    if text.startswith(("//?/", "//./")):
        text = text[4:]
        if text[:4].upper() == "UNC/":
            text = "//" + text[4:]
    elif text[:6].upper() == "//UNC/":
        # A POSIX Path drops the dot in //./UNC/ before we see it.
        text = "//" + text[6:]
    # A numbered file or folder ("Race #1/season=2024") is not a fragment.
    return re.sub(r" #\d+(?=[ ./]|$)", " ", text)


def display_path(path: Path) -> str:
    """Keep query values out of format errors after a successful open."""
    text = _address_text(str(path))
    return _HIDDEN if "#" in text or _PRIVATE.search(text) else str(path)


def read_local(source: str | os.PathLike[str], reader: Callable[[Path], _T]) -> _T:
    """Keep useful local errors without repeating a possible private address."""
    raw = os.fspath(source)
    path = Path(raw)
    text = _address_text(raw)
    # A scheme-relative address can trigger a network share lookup on Windows.
    if text.startswith("//") and (
        "@" in text[2:].partition("/")[0] or "?" in text or _PRIVATE.search(text)
    ):
        raise OSError(None, "Expected a local file", _HIDDEN)
    try:
        return reader(path)
    except OSError as exc:
        # Keep names such as "race #1.csv" inside an existing local directory.
        if not _LIKE_URL.search(text) or (
            "#" not in text
            and not _PRIVATE.search(text)
            and os.path.isdir(os.path.dirname(raw))
        ):
            raise
        # A reader's own error text can also repeat the path.
        hidden = OSError(exc.errno, "Cannot read local file", _HIDDEN)
    # Leave the original exception out of the traceback.
    raise hidden
