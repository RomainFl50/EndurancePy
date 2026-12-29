"""On-disk cache, mirroring :class:`fastf1.Cache`.

Two stages (see ``docs/plan_implementation.md`` §8):

1. **Raw HTTP responses**, via ``requests-cache`` (SQLite).
2. **Parsed data objects**, serialised as Parquet (+ JSON session metadata),
   namespaced by :data:`PARSER_VERSION` so a schema change invalidates them.

All methods are class methods (like FastF1). Caching is enabled by default; the
cache directory is resolved from :meth:`enable_cache`, then the
``ENDURANCEPY_CACHE`` environment variable, then an OS-default location.

The cache is an optimisation, never a reason to fail: an entry that cannot be
read counts as missing (the next write replaces it), and one that cannot be
written is skipped with a warning in the ``endurancepy`` log.
"""

from __future__ import annotations

import gc
import hashlib
import json
import os
import re
import shutil
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar

import pandas as pd
import pyarrow as pa
import requests
import requests_cache

from endurancepy.logger import LOGGER

_T = TypeVar("_T")

#: Environment variable used to locate the cache when not set explicitly.
CACHE_ENV_VAR = "ENDURANCEPY_CACHE"

#: Bumped whenever the parsed data changes (schema, or which file a session name
#: resolves to), to invalidate stage-2 files. 2: ``FP2`` could hold ``FP1``.
#: 3: ``LapStartDate`` was empty, and ``Hour`` wrong up to 2015.
#: 4: classification vehicle, tyre supplier and driver categories.
#: 5: a car with the status ``DQ`` or ``EXC`` had a place in its class.
#: 6: positions and gaps in the real order after a stopped session clock.
#: 7: rain, no zeros of a broken sensor, class and team of the oldest laps.
#: 8: laps without the columns that were always empty.
#: 9: laps without ``Generated``.
PARSER_VERSION = 9

_HTTP_CACHE_NAME = "endurancepy_http_cache"
#: SQLite's own temporary files, next to the database.
_SQLITE_SIDECARS = ("-journal", "-wal", "-shm")
_PARSED_SUBDIR = "parsed"
_HTTP_EXPIRE_SECONDS = 12 * 3600

#: Characters Windows forbids in file names, plus the escape character itself.
_UNSAFE_CHARS_RE = re.compile(r'[\x00-\x1f<>:"\\|?*%]')
_WINDOWS_DEVICES_RE = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)", re.I)
_MAX_NAME_LENGTH = 120
#: Attempts to access a file that another process is using (Windows only).
_ACCESS_ATTEMPTS = 6


def _escape(char: str) -> str:
    return f"%{ord(char):02X}"


def _safe_name(name: str) -> str:
    """Turn one part of a cache key into a portable file name, one to one."""
    safe = _UNSAFE_CHARS_RE.sub(lambda m: _escape(m.group()), name)
    if safe[-1] in ". ":  # dropped by Windows; also covers "." and ".."
        safe = safe[:-1] + _escape(safe[-1])
    if _WINDOWS_DEVICES_RE.match(safe):
        safe = _escape(safe[0]) + safe[1:]
    if len(safe) > _MAX_NAME_LENGTH:
        digest = hashlib.sha256(name.encode("utf-8", "replace")).hexdigest()[:16]
        safe = f"{safe[: _MAX_NAME_LENGTH - 20]}-{digest}"
    return safe


def _patiently(action: Callable[[], _T]) -> _T:
    """Run a file operation, waiting for another process to release the file."""
    for attempt in range(1, _ACCESS_ATTEMPTS):
        try:
            return action()
        except PermissionError:
            time.sleep(0.02 * 2**attempt)
    return action()


def _read_table(path: Path) -> pd.DataFrame:
    """Read a Parquet file that PyArrow opens itself.

    Given a path, pandas before 3.1 passes PyArrow a Python file. PyArrow's I/O
    threads then release Python buffers, possibly after the read has returned; if
    the interpreter is exiting by then, Python before 3.14 ends the thread inside a
    C++ destructor, which aborts the process ("terminate called without an active
    exception").
    """
    with pa.OSFile(str(path)) as file:
        return pd.read_parquet(file)


def _is_damaged(exc: sqlite3.Error) -> bool:
    """Whether SQLite reports a corrupt file.

    That is a plain ``DatabaseError``; its subclasses mean a busy or read-only
    file, a closed connection, etc., where the data is fine.
    """
    return type(exc) is sqlite3.DatabaseError


def _delete_database(database: Path) -> None:
    """Delete a SQLite file and its sidecars, and nothing else."""
    for suffix in ("", *_SQLITE_SIDECARS):
        database.with_name(database.name + suffix).unlink(missing_ok=True)


class _Session(requests.Session):
    """A session that obeys offline mode, even when it was obtained before."""

    def send(
        self, request: requests.PreparedRequest, **kwargs: Any
    ) -> requests.Response:
        if Cache.is_offline():
            raise requests.ConnectionError("Offline mode is on.")
        return super().send(request, **kwargs)


class _CachedSession(requests_cache.CacheMixin, _Session):  # type: ignore[misc]
    """A cached session that goes on without its cache if SQLite fails."""

    def send(  # type: ignore[override]
        self, request: requests.PreparedRequest, **kwargs: Any
    ) -> Any:
        self.settings.only_if_cached = Cache.is_offline()
        received: list[requests.Response] = []

        def keep(response: requests.Response, *args: Any, **kwargs: Any) -> None:
            received.append(response)

        request = request.copy()
        request.register_hook("response", keep)
        try:
            return super().send(request, **kwargs)
        except sqlite3.Error as exc:
            LOGGER.warning("HTTP cache unusable (%s); continuing without it", exc)
            if _is_damaged(exc):
                Cache._discard_http_cache(self)
            if received:  # only storing it failed: do not ask the portal twice
                return received[-1]
            return _Session.send(self, request, **kwargs)


def _default_cache_dir() -> Path:
    """Return the cache directory from the env var, else the OS default."""
    if env := os.environ.get(CACHE_ENV_VAR):
        return Path(env).expanduser()
    return Path.home() / ".cache" / "endurancepy"


class Cache:
    """Manage the on-disk cache. All methods are class methods (like FastF1)."""

    _cache_dir: Path | None = None
    _enabled: bool = True
    _offline: bool = False
    _http_session: Any = None  # lazily-built requests_cache.CachedSession

    # -- configuration ------------------------------------------------------
    @classmethod
    def enable_cache(cls, cache_dir: str | os.PathLike[str]) -> None:
        """Enable the cache, storing data under ``cache_dir`` (must exist)."""
        path = Path(cache_dir).expanduser()
        if not path.is_dir():
            raise NotADirectoryError(f"Cache directory does not exist: {path}")
        cls._close_http_session()  # rebuild against the new directory
        cls._cache_dir = path
        cls._enabled = True
        LOGGER.debug("Cache enabled at %s", path)

    @classmethod
    def _active_dir(cls) -> Path:
        """Return the active cache directory, which may not exist yet."""
        return cls._cache_dir or _default_cache_dir()

    @classmethod
    def get_cache_info(cls) -> tuple[Path | None, int | None]:
        """Return ``(path, size_in_bytes)``, or ``(None, None)`` if unconfigured."""
        if cls._cache_dir is None:
            return (None, None)
        size = 0
        for file in cls._cache_dir.rglob("*"):
            try:
                size += file.stat().st_size if file.is_file() else 0
            except OSError:  # removed meanwhile by another process
                continue
        return (cls._cache_dir, size)

    @classmethod
    def clear_cache(
        cls, cache_dir: str | os.PathLike[str] | None = None, deep: bool = False
    ) -> None:
        """Delete cached data.

        Removes the parsed (stage-2) data. With ``deep=True``, also removes the
        raw HTTP (stage-1) SQLite cache.
        """
        path = (
            Path(cache_dir).expanduser() if cache_dir is not None else cls._active_dir()
        )
        if not path.is_dir():
            raise NotADirectoryError(f"Cache directory does not exist: {path}")
        parsed = path / _PARSED_SUBDIR
        if parsed.is_dir():
            shutil.rmtree(parsed)
        if deep:
            cls._close_http_session()  # Windows cannot delete an open database
            _delete_database(path / f"{_HTTP_CACHE_NAME}.sqlite")

    # -- enable/disable -----------------------------------------------------
    @classmethod
    def set_disabled(cls) -> None:
        """Stop reading and writing the cache, keeping the configured directory."""
        cls._enabled = False

    @classmethod
    def set_enabled(cls) -> None:
        """Re-enable caching after :meth:`set_disabled`."""
        cls._enabled = True

    @classmethod
    @contextmanager
    def disabled(cls) -> Iterator[None]:
        """Context manager that temporarily disables caching."""
        previous = cls._enabled
        cls._enabled = False
        try:
            yield
        finally:
            cls._enabled = previous

    @classmethod
    def offline_mode(cls, enabled: bool) -> None:
        """Only serve responses from the cache; do not make real requests."""
        cls._offline = enabled

    @classmethod
    def is_offline(cls) -> bool:
        """Whether :meth:`offline_mode` is on."""
        return cls._offline

    # -- stage 1: HTTP ------------------------------------------------------
    @classmethod
    def requests_session(cls) -> requests.Session:
        """Return a session: cached when enabled, plain otherwise.

        In offline mode, including when it is set later, the cached one only
        answers from the cache and the plain one refuses every request.
        """
        if cls._enabled:
            session = cls._http_session
            if session is not None and not Path(session.cache.db_path).is_file():
                cls._close_http_session()  # the cache folder was deleted
            if cls._http_session is None:
                cls._http_session = cls._open_http_session()
            if cls._http_session is not None:
                return cls._http_session
        return _Session()

    @classmethod
    def _open_http_session(cls) -> Any:
        """Open the HTTP cache, or return ``None`` if it cannot be used."""
        directory = cls._active_dir()
        for _ in range(2):  # once more after discarding a damaged database
            try:
                directory.mkdir(parents=True, exist_ok=True)
                return _CachedSession(
                    cache_name=str(directory / _HTTP_CACHE_NAME),
                    backend="sqlite",
                    expire_after=_HTTP_EXPIRE_SECONDS,
                    allowable_methods=("GET", "HEAD", "POST"),
                    stale_if_error=False,
                )
            except (OSError, sqlite3.Error) as exc:
                LOGGER.warning(
                    "Cannot open the HTTP cache in %s: %s", directory, str(exc)
                )
                if not isinstance(exc, sqlite3.Error) or not _is_damaged(exc):
                    break
            # The exception held the half-open connection (hence ``str`` above and
            # leaving the handler first); Windows cannot delete an open file.
            gc.collect()
            cls._delete_damaged(directory / f"{_HTTP_CACHE_NAME}.sqlite")
        return None

    @classmethod
    def _close_http_session(cls) -> None:
        session, cls._http_session = cls._http_session, None
        if session is not None:
            session.close()

    @classmethod
    def _discard_http_cache(cls, session: Any) -> None:
        """Delete the damaged database of ``session``, unless another took over."""
        database = Path(session.cache.db_path)
        session.close()
        current = cls._http_session
        if current is session:
            cls._http_session = None
        elif current is not None and Path(current.cache.db_path) == database:
            return
        cls._delete_damaged(database)

    @staticmethod
    def _delete_damaged(database: Path) -> None:
        """Delete a damaged HTTP cache; it only holds downloadable copies."""
        try:
            _delete_database(database)
        except OSError as exc:
            LOGGER.warning("Cannot delete the damaged cache %s: %s", database, exc)

    @classmethod
    def forget_response(cls, cache_key: str) -> None:
        """Remove one HTTP response from the cache, if it is there."""
        if cls._http_session is None:
            return
        try:
            cls._http_session.cache.delete(cache_key)
        except sqlite3.Error as exc:
            LOGGER.warning("Cannot remove a response from the HTTP cache: %s", exc)

    # -- stage 2: parsed data ----------------------------------------------
    @classmethod
    def _entry_path(cls, key: str, suffix: str) -> Path:
        """File of an entry, always inside the parsed-data directory."""
        names = [_safe_name(part) for part in key.split("/") if part]
        if not names:
            raise ValueError("Empty cache key.")
        root = cls._active_dir() / _PARSED_SUBDIR / f"v{PARSER_VERSION}"
        # The digest separates keys that give the same path: "a//b" and "a/b", or
        # "RACE" and "race" where the file system ignores case.
        digest = hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()[:12]
        return root.joinpath(*names[:-1], f"{names[-1]}-{digest}{suffix}")

    @classmethod
    def _save(cls, path: Path, write: Callable[[Path], object]) -> Path | None:
        """Write a complete file or none: readers never see a partial entry."""
        if not cls._enabled:
            return None
        partial = path.with_name(f".{uuid.uuid4().hex}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            write(partial)
            _patiently(lambda: os.replace(partial, path))
        except OSError as exc:
            LOGGER.warning("Cannot write the cache entry %s: %s", path, exc)
            return None
        finally:
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                LOGGER.debug("Left a temporary file behind: %s", partial)
        return path

    @classmethod
    def _load(cls, path: Path, read: Callable[[Path], Any]) -> Any:
        """Read an entry; ``None`` if absent, disabled, unreadable or damaged.

        A damaged file is left for the next write to replace. Deleting it here
        could remove what another process has just written.
        """
        if not cls._enabled or not path.is_file():
            return None
        try:
            return _patiently(lambda: read(path))
        except (OSError, ValueError, pa.ArrowException) as exc:
            LOGGER.warning("Ignoring the unreadable cache entry %s: %s", path, exc)
        return None

    @classmethod
    def save_dataframe(cls, key: str, df: pd.DataFrame) -> Path | None:
        """Persist a parsed ``DataFrame`` under ``key`` (as Parquet).

        Returns the file, or ``None`` if nothing was stored: caching is disabled
        or the cache directory cannot be written.
        """
        return cls._save(cls._entry_path(key, ".parquet"), df.to_parquet)

    @classmethod
    def load_dataframe(cls, key: str) -> pd.DataFrame | None:
        """Load a parsed ``DataFrame`` for ``key``, or ``None`` if absent/disabled."""
        return cls._load(cls._entry_path(key, ".parquet"), _read_table)

    @classmethod
    def save_metadata(cls, key: str, metadata: dict[str, Any]) -> Path | None:
        """Persist a small JSON metadata blob under ``key``.

        Returns the file, or ``None`` if nothing was stored.
        """
        text = json.dumps(metadata)
        return cls._save(
            cls._entry_path(key, ".json"),
            lambda path: path.write_text(text, encoding="utf-8"),
        )

    @classmethod
    def load_metadata(cls, key: str) -> dict[str, Any] | None:
        """Load a JSON metadata blob for ``key``, or ``None`` if absent/disabled."""
        return cls._load(
            cls._entry_path(key, ".json"),
            lambda path: json.loads(path.read_text(encoding="utf-8")),
        )
