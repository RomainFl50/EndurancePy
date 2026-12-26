"""Anonymous, cache-aware HTTP and legacy URL construction for Al Kamel."""

from __future__ import annotations

import datetime as dt
import re
import time
from email.utils import parsedate_to_datetime
from http import HTTPStatus
from typing import Any
from urllib.parse import quote, urlsplit

import requests

from endurancepy.cache import Cache
from endurancepy.exceptions import SessionNotAvailableError
from endurancepy.logger import LOGGER

#: Default request headers (identify the client honestly; be a good citizen).
DEFAULT_HEADERS = {
    "User-Agent": "EndurancePy (+https://github.com/RomainFl50/EndurancePy)"
}

#: Default per-request ``(connect, read)`` timeouts, in seconds.
REQUEST_TIMEOUT = (10, 30)

#: Attempts per request, the first one included. Only transient failures (rate
#: limit, server error, dropped connection) are tried again.
MAX_ATTEMPTS = 3
#: Delay before the second attempt, in seconds; doubled before the third.
BACKOFF_SECONDS = 1.0
#: Longest ``Retry-After`` honoured by waiting; beyond it the request fails.
MAX_RETRY_AFTER = 30.0

_TRANSIENT_STATUS = frozenset({429, 500, 502, 503, 504})
_TRANSIENT_ERRORS = (
    requests.ConnectionError,
    requests.Timeout,
    requests.exceptions.ChunkedEncodingError,
    requests.exceptions.ContentDecodingError,
)


def build_results_url(
    host: str,
    season: str,
    event: str,
    series_folder: str,
    session: str,
    filename: str,
    *,
    hour: int | str | None = None,
) -> str:
    """Build a download URL into a portal's ``Results`` tree.

    Parameters
    ----------
    host:
        Portal host, e.g. ``"fiawec.alkamelsystems.com"``.
    season, event, series_folder, session:
        Path components, e.g. ``"13_2024"``, ``"04_LE MANS"``, ``"267_FIA WEC"``,
        ``"201905041330_Race"``. Spaces are URL-encoded.
    filename:
        The file to fetch, e.g. ``"23_Analysis_Race.CSV"``.
    hour:
        For races, the hour sub-folder (e.g. ``6`` -> ``"Hour 6"``).
    """
    parts = ["Results", season, event, series_folder, session]
    if hour is not None:
        parts.append(f"Hour {hour}")
    parts.append(filename)
    encoded = "/".join(quote(part, safe="") for part in parts)
    return f"https://{host}/{encoded}"


class _TransientError(Exception):
    """A failure worth another attempt, after ``retry_after`` seconds if given."""

    def __init__(self, reason: object, retry_after: float | None = None):
        super().__init__(str(reason))
        self.retry_after = retry_after


def shown(url: object) -> str:
    """An address as it can be shown: without its credentials, query and fragment.

    Those can hold a password or a token. An address with an ``@``, or that cannot be
    read, is not shown at all: a password can then be in any part of it.
    """
    text = str(url)
    try:
        parsed = urlsplit(text)
        _ = parsed.port
    except ValueError:
        return "(hidden address)"
    if "@" in text or (parsed.scheme and not parsed.netloc):
        return "(hidden address)"
    return re.split("[?#]", text, maxsplit=1)[0]


def _clean(exc: requests.RequestException, url: str) -> requests.RequestException:
    """The same error, with a message that does not repeat the address."""
    response = exc.response
    if isinstance(exc, requests.HTTPError) and response is not None:
        # Not the reason given by the server: it can repeat the address too.
        code = response.status_code
        known = code in HTTPStatus._value2member_map_
        text = f"{code} {HTTPStatus(code).phrase}" if known else str(code)
    elif isinstance(exc, ValueError):  # the address is not valid
        text = "invalid address"
    else:
        private = re.search(r"[?#].*", url, re.S)
        text = str(exc).replace(private[0], "") if private else str(exc)
        text = type(exc).__name__ if "@" in text else re.sub(r"[?#]\S*", "", text)
    return type(exc)(text, request=exc.request, response=response)


def _check_url(url: str) -> None:
    try:
        parsed = urlsplit(url)
        _ = parsed.port
    except ValueError:  # its message repeats a part of the address
        raise SessionNotAvailableError("Expected a public HTTP(S) URL.") from None
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise SessionNotAvailableError("Expected a public HTTP(S) URL.")


def _anonymous_session() -> requests.Session:
    """The cache's session, without .netrc credentials, cookies, auth or headers."""
    session = Cache.requests_session()
    session.trust_env = False
    session.auth = None
    session.cookies.clear()
    session.headers.clear()
    return session


def _require_full_body(response: requests.Response, *args: Any, **kwargs: Any) -> None:
    """Make urllib3 1.x report a truncated body, as urllib3 2 does by default."""
    if response.raw is not None:
        response.raw.enforce_content_length = True


def _retry_after(response: requests.Response) -> float | None:
    """Seconds asked by ``Retry-After`` (a number or an HTTP date), if any."""
    value = response.headers.get("Retry-After", "").strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    return max(0.0, (when - dt.datetime.now(dt.timezone.utc)).total_seconds())


def _unusable_body(response: requests.Response) -> str | None:
    """Describe a "successful" body that cannot be data: empty, or a web page."""
    start = response.content[:512].lstrip(b"\xef\xbb\xbf \t\r\n")
    if not start:
        return "an empty file"
    if start.startswith(b"<"):  # neither CSV nor JSON; the portal's HTML shell
        return "a web page instead of data"
    return None


def _evict(response: requests.Response) -> bool:
    """Forget an unusable response; return whether it came from the cache."""
    key = getattr(response, "cache_key", None)
    if key:
        Cache.forget_response(key)
    return bool(getattr(response, "from_cache", False))


def _send(url: str, payload: dict[str, str] | None) -> requests.Response:
    """Send one request; never follow redirects nor send authentication."""
    try:
        response = _anonymous_session().request(
            "GET" if payload is None else "POST",
            url,
            json=payload,
            headers=DEFAULT_HEADERS,
            timeout=REQUEST_TIMEOUT,
            allow_redirects=False,
            hooks={"response": _require_full_body},
        )
        if 300 <= response.status_code < 400:
            raise SessionNotAvailableError("Al Kamel redirected the request; stopping.")
        response.raise_for_status()
    except requests.exceptions.SSLError as exc:
        cause = _clean(exc, url)
        raise SessionNotAvailableError(
            f"Al Kamel request failed for {shown(url)}: {cause}"
        ) from cause
    except requests.HTTPError as exc:
        cause = _clean(exc, url)
        if exc.response.status_code in _TRANSIENT_STATUS:
            raise _TransientError(cause, _retry_after(exc.response)) from cause
        raise SessionNotAvailableError(
            f"Al Kamel request failed for {shown(url)}: {cause}"
        ) from cause
    except _TRANSIENT_ERRORS as exc:
        cause = _clean(exc, url)
        raise _TransientError(cause) from cause
    except requests.RequestException as exc:
        cause = _clean(exc, url)
        raise SessionNotAvailableError(
            f"Al Kamel request failed for {shown(url)}: {cause}"
        ) from cause
    return response


def _request(url: str, *, payload: dict[str, str] | None = None) -> requests.Response:
    """Send a request, trying again a bounded number of times if it may help."""
    _check_url(url)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = _send(url, payload)
            problem = _unusable_body(response)
            if problem and _evict(response):
                # Cached by an older version: ask the portal again.
                response = _send(url, payload)
                problem = _unusable_body(response)
        except _TransientError as exc:
            if Cache.is_offline():
                raise SessionNotAvailableError(
                    f"Offline mode is on and {shown(url)} is not in the cache."
                ) from exc
            delay = max(BACKOFF_SECONDS * 2 ** (attempt - 1), exc.retry_after or 0.0)
            if attempt == MAX_ATTEMPTS or delay > MAX_RETRY_AFTER:
                hint = (
                    f" The server asks to wait {exc.retry_after:.0f} s."
                    if exc.retry_after
                    else ""
                )
                raise SessionNotAvailableError(
                    f"Al Kamel request failed for {shown(url)} "
                    f"(attempt {attempt} of {MAX_ATTEMPTS}): {exc}.{hint}"
                ) from exc
            LOGGER.warning("%s; trying again in %.0f s", exc, delay)
            time.sleep(delay)
            continue
        if problem:
            _evict(response)
            raise SessionNotAvailableError(f"Al Kamel returned {problem}: {shown(url)}")
        return response
    raise AssertionError("unreachable")  # pragma: no cover


def _json_object(response: requests.Response) -> dict[str, Any] | None:
    try:
        data = response.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def download_json(url: str, *, payload: dict[str, str] | None = None) -> dict[str, Any]:
    """GET a public manifest or POST settings, through the HTTP cache."""
    response = _request(url, payload=payload)
    data = _json_object(response)
    if data is None and _evict(response):
        response = _request(url, payload=payload)
        data = _json_object(response)
    if data is None:
        _evict(response)
        raise SessionNotAvailableError(
            f"Al Kamel returned invalid JSON (expected an object): {shown(url)}"
        )
    return data


def download(url: str) -> bytes:
    """Download a file's bytes, honouring the cache.

    Uses the session returned by :meth:`endurancepy.cache.Cache.requests_session`
    (cached unless caching is disabled). Raises
    :class:`~endurancepy.exceptions.SessionNotAvailableError` when the file cannot
    be obtained, including when the portal answers with a web page or nothing.
    """
    LOGGER.debug("Downloading %s", shown(url))
    response = _request(url)
    from_cache = getattr(response, "from_cache", False)
    LOGGER.info(
        "%s %s (%d bytes)",
        "CACHE" if from_cache else "GET",
        shown(url),
        len(response.content),
    )
    return response.content
