"""Write a race report from the command line."""

from __future__ import annotations

import argparse
import io
import logging
import re
import sys
from pathlib import Path

import requests

from endurancepy import Cache, Series, __version__, get_session, report
from endurancepy.exceptions import (
    DataNotLoadedError,
    ParsingError,
    SeriesNotSupportedError,
    SessionNotAvailableError,
)
from endurancepy.reporting import _SECTIONS, _check_report
from endurancepy.reporting._page import DATA_NOTICE, UNOFFICIAL
from endurancepy.reporting._race import _NoReportData


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="endurancepy")
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    commands = parser.add_subparsers(required=True)
    description = "Write a race report as one offline HTML file."
    race = commands.add_parser(
        "report", help=description, description=description, allow_abbrev=False
    )
    race.add_argument("year", type=int, metavar="YEAR")
    race.add_argument("series", metavar="SERIES", help="WEC, ELMS, ASLMS or LMC")
    race.add_argument("event", metavar="EVENT", help="event name, folder or round")
    race.add_argument(
        "session",
        metavar="SESSION",
        nargs="?",
        default="Race",
        help="race name (default: Race)",
    )
    race.add_argument(
        "-o",
        "--output",
        type=Path,
        metavar="FILE",
        help="default: YEAR-SERIES-EVENT-SESSION.html in the current folder",
    )
    race.add_argument(
        "--sections",
        nargs="+",
        metavar="NAME",
        help=f"include only these sections: {', '.join(_SECTIONS)}",
    )
    race.add_argument("--season", metavar="ID", help="season ID, e.g. 08_2018-2019")
    race.add_argument(
        "--cache",
        type=Path,
        metavar="DIR",
        help="cache folder (default: ENDURANCEPY_CACHE or ~/.cache/endurancepy)",
    )
    race.add_argument(
        "--overwrite", action="store_true", help="replace an existing file"
    )
    return parser


def _filename(year: int, series: Series, event: str, session: str) -> Path:
    # A numeric prefix avoids Windows device names. Bound both long path components
    # in bytes and leave room for the staging folder used by report().
    def part(text: str) -> str:
        clean = re.sub(r"[\W_]+", "-", text).strip("-")
        return clean.encode("utf-8")[:80].decode("utf-8", "ignore")

    return Path(f"{year}-{series.name}-{part(event)}-{part(session)}.html")


def _error(message: str) -> int:
    print(f"endurancepy: {message}", file=sys.stderr)
    return 1


def _run(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    try:
        race = get_session(args.year, args.series, args.event, args.session)
    except SeriesNotSupportedError as exc:
        parser.error(str(exc))
    if race.series is Series.IMSA:
        return _error(
            "IMSA has no automatic discovery. Use report(session, path) in Python "
            "with local files."
        )
    path = args.output or _filename(args.year, race.series, args.event, args.session)
    if not path.parent.is_dir():
        return _error(f"Output folder does not exist: {path.parent}")
    if path.is_dir():
        return _error(f"Cannot write {path}: it is a directory.")
    if args.cache is not None:
        try:
            Cache.enable_cache(args.cache)
        except NotADirectoryError as exc:
            return _error(str(exc))
    try:
        try:
            _check_report(race, path, args.sections, args.overwrite)
        except ValueError as exc:
            parser.error(str(exc))
        except ImportError as exc:
            return _error(str(exc))

        print(
            f"Loading {race.year} {race.series.name} {race.event} {race.name}...",
            file=sys.stderr,
        )
        race.load(season=args.season)
        saved = report(race, path, sections=args.sections, overwrite=args.overwrite)
    except FileExistsError:
        return _error(f"{path} already exists. Use --overwrite to replace it.")
    except SessionNotAvailableError as exc:
        cause = exc.__cause__
        while cause is not None:
            if isinstance(cause, (requests.ConnectionError, requests.Timeout)):
                return _error(
                    "Cannot reach Al Kamel. Check your connection and try again."
                )
            cause = cause.__cause__
        return _error(f"Race unavailable: {exc}")
    except DataNotLoadedError:
        return _error(
            "Race unavailable: no laps or classification have been published."
        )
    except (ParsingError, _NoReportData) as exc:
        return _error(str(exc))
    except OSError as exc:
        return _error(f"Cannot write {path}: {exc}")

    print(saved.absolute())
    print(DATA_NOTICE, UNOFFICIAL)
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for both the console script and python -m endurancepy."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    logging.basicConfig(format="%(levelname)s: %(message)s")
    parser = _parser()
    try:
        return _run(parser, parser.parse_args(argv))
    except KeyboardInterrupt:
        return _error("Interrupted.")
