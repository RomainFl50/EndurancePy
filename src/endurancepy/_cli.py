"""Write a race report from the command line."""

from __future__ import annotations

import argparse
import errno
import io
import logging
import os
import re
import sys
import unicodedata
import warnings
from pathlib import Path

import requests
from pandas.errors import EmptyDataError

from endurancepy import Cache, Series, __version__, get_session, report
from endurancepy.core import Session
from endurancepy.events import _SEASON_YEAR_RE
from endurancepy.exceptions import (
    ParsingError,
    SeriesNotSupportedError,
    SessionNotAvailableError,
)
from endurancepy.reporting import _SECTIONS, _check_report
from endurancepy.reporting._header import start_day
from endurancepy.reporting._page import DATA_NOTICE, UNOFFICIAL
from endurancepy.reporting._race import _NoReportData, archive_name, is_race


def _nonempty(value: str) -> str:
    if not value.strip():
        raise argparse.ArgumentTypeError("expected a non-empty value")
    return value


def _first_year(season: str, year: int) -> int | None:
    """The season's starting year if it includes the requested year."""
    match = _SEASON_YEAR_RE.fullmatch(season)
    if match and int(match[1]) <= year <= int(match[2] or match[1]):
        return int(match[1])
    return None


def _parser() -> tuple[argparse.ArgumentParser, argparse.ArgumentParser]:
    """The whole command and its ``report`` part."""
    parser = argparse.ArgumentParser(prog="endurancepy", allow_abbrev=False)
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    commands = parser.add_subparsers(required=True)
    description = "Write a race report as one offline HTML file."
    race = commands.add_parser(
        "report",
        help=description,
        description=description,
        allow_abbrev=False,
        usage="%(prog)s YEAR SERIES EVENT [options]",
    )
    race.add_argument(
        "year", metavar="YEAR", help="season start year unless --season is given"
    )
    race.add_argument("series", metavar="SERIES", help="WEC, ELMS, ASLMS or LMC")
    race.add_argument(
        "event", type=_nonempty, metavar="EVENT", help="event name, folder or round"
    )
    race.add_argument(
        "--session",
        type=_nonempty,
        metavar="NAME",
        default="Race",
        help="race name (default: Race)",
    )
    race.add_argument(
        "-o",
        "--output",
        type=_nonempty,
        metavar="FILE",
        help="default: YEAR-SERIES-EVENT-SESSION.html in the current folder",
    )
    race.add_argument(
        "--sections",
        action="extend",
        metavar="LIST",
        type=lambda text: [_nonempty(s.strip()) for s in text.split(",")],
        help=f"comma-separated names (repeatable): {', '.join(_SECTIONS)}",
    )
    race.add_argument(
        "--season", type=_nonempty, metavar="ID", help="season ID, e.g. 08_2018-2019"
    )
    race.add_argument(
        "--cache",
        type=_nonempty,
        metavar="DIR",
        help="cache folder (default: ENDURANCEPY_CACHE or ~/.cache/endurancepy)",
    )
    race.add_argument(
        "--overwrite", action="store_true", help="replace an existing file"
    )
    return parser, race


def _parse(
    argv: list[str] | None,
) -> tuple[argparse.ArgumentParser, argparse.Namespace]:
    parser, race = _parser()
    args, extra = parser.parse_known_args(argv)
    if extra:
        race.error(f"unrecognized arguments: {' '.join(extra)}")
    if not re.fullmatch(r"[1-9][0-9]{3}", args.year):
        race.error("YEAR must be a four-digit year")
    args.year = int(args.year)
    if args.season and _first_year(args.season, args.year) is None:
        race.error(f"--season must include {args.year} (NN_YYYY or NN_YYYY-YYYY)")
    return race, args


def _filename(year: int, series: Series, event: str, session: str) -> Path:
    # A numeric prefix avoids Windows device names. Keep combining marks too.
    def part(text: str) -> str:
        clean = "".join(
            c if c.isalnum() or unicodedata.category(c).startswith("M") else "-"
            for c in unicodedata.normalize("NFC", text)
        )
        clean = re.sub("-+", "-", clean).strip("-")
        return clean.encode("utf-8")[:80].decode("utf-8", "ignore")

    return Path(f"{year}-{series.name}-{part(event)}-{part(session)}.html")


def _error(message: str) -> int:
    print(f"endurancepy: {message}", file=sys.stderr)
    return 1


def _unavailable(exc: SessionNotAvailableError, year: int) -> str:
    cause = exc.__cause__
    while cause is not None:
        if isinstance(cause, requests.exceptions.SSLError):
            return f"Secure connection to Al Kamel failed: {cause}"
        if isinstance(cause, (requests.ConnectionError, requests.Timeout)):
            return "Cannot reach Al Kamel. Check your connection and try again."
        cause = cause.__cause__
    for season in exc._available_seasons or ():
        if first := _first_year(season, year):
            return (
                f"{year} is part of season {season}: use {first} "
                f"or pass --season {season}."
            )
    return f"Race unavailable: {exc}"


def _run(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    event = args.event.strip()
    if event.isascii() and event.isdigit():
        try:
            event = int(event)
        except ValueError:
            parser.error("Round number is too long")
    try:
        race = get_session(args.year, args.series, event, args.session)
    except SeriesNotSupportedError:
        parser.error(f"Unknown series {args.series!r}. Choose WEC, ELMS, ASLMS or LMC.")
    if race.series is Series.IMSA:
        return _error(
            "IMSA has no automatic discovery. Use report(session, path) in Python "
            "with local files."
        )

    if args.cache:
        try:
            Cache.enable_cache(args.cache)
        except (OSError, RuntimeError) as exc:
            return _error(f"Cannot use cache {args.cache}: {exc}")

    path = (
        Path(args.output)
        if args.output
        else _filename(args.year, race.series, args.event, args.session)
    )
    try:
        path = path.expanduser()
    except (OSError, RuntimeError) as exc:
        return _error(f"Cannot check output {path}: {exc}")
    try:
        if not path.parent.is_dir():
            return _error(f"Output folder missing or inaccessible: {path.parent}")
        if path.is_dir():
            return _error(f"Cannot use {path}: it is a directory.")
        _check_report(race, path, args.sections, args.overwrite)
    except FileExistsError:
        return _error(f"{path} already exists. Use --overwrite to replace it.")
    except OSError as exc:
        return _error(f"Cannot check output {path}: {exc}")
    except ValueError as exc:
        if not is_race(race):
            parser.error(
                f'{race.name!r} is not a race. Try --session Race or "Race 1".'
            )
        parser.error(str(exc))
    except ImportError as exc:
        return _error(str(exc))

    print(
        f"Loading {race.year} {race.series.name} {race.event} {race.name}...",
        file=sys.stderr,
    )
    try:
        with warnings.catch_warnings():
            warnings.showwarning = lambda message, *a, **kw: print(
                f"Warning: {message}", file=sys.stderr
            )
            race.load(season=args.season)
    except SessionNotAvailableError as exc:
        return _error(_unavailable(exc, args.year))
    except (ParsingError, EmptyDataError, UnicodeDecodeError, OSError) as exc:
        return _error(f"Cannot load the race: {exc}")
    if race._laps is None and race._results is None:
        return _error(
            "Race unavailable: no laps or classification have been published."
        )

    if not is_race(race):
        return _error(
            f"Race unavailable: the archive only has {archive_name(race)!r} under the "
            f"name {race.name!r}, which is not a race."
        )

    season = f", season {race._loaded_season}" if race._loaded_season else ""
    day = start_day(race) or "date unknown"
    print(f"Found {race._event_folder or race.event}{season}, {day}.", file=sys.stderr)
    return _write(race, path, args)


def _write(race: Session, path: Path, args: argparse.Namespace) -> int:
    try:
        saved = report(race, path, sections=args.sections, overwrite=args.overwrite)
    except FileExistsError:
        return _error(f"{path} already exists. Use --overwrite to replace it.")
    except _NoReportData:
        return _error("Race unavailable: no usable data for the requested sections.")
    except OSError as exc:
        return _error(f"Cannot write {path}: {exc}")

    try:
        print(saved.absolute())
        print(DATA_NOTICE, UNOFFICIAL, flush=True)
    except OSError as exc:
        # Windows reports EINVAL for a closed pipe. Avoid a second flush at exit.
        if exc.errno != errno.EPIPE and not (
            os.name == "nt" and exc.errno == errno.EINVAL
        ):
            raise
        with open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for both the console script and python -m endurancepy."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    logging.basicConfig(format="%(levelname)s: %(message)s")
    try:
        return _run(*_parse(argv))
    except KeyboardInterrupt:
        return _error("Interrupted.")
