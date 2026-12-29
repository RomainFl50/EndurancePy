"""Load the races of the four series and list what is missing or odd.

For maintainers, not part of the package. Only the championships that the package
finds are checked: not those of 2011 before them, such as the Le Mans Series.

    python tools/check_coverage.py FOLDER [--series WEC] [--season 13_2024] [--jobs 4]

``FOLDER`` must be outside Git, because it receives files of Al Kamel. They are
downloaded one at a time and kept compressed, so another run only downloads the new
ones. The races are then checked without a connection, several at once. This writes:

- ``races.json``: for each race, what is available and what looks wrong;
- ``findings.md``: the same findings, grouped, the most common first;
- ``coverage.md``: a table by season, without any result.
"""

from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import json
import logging
import re
import tempfile
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple
from unittest import mock

import pandas as pd

import endurancepy as ep
from endurancepy._types import WEATHER_COLUMNS, is_unclassified
from endurancepy.alkamel import client, discovery
from endurancepy.core import Session
from endurancepy.events import Series
from endurancepy.exceptions import EndurancePyError
from endurancepy.reporting._race import _names_a_race
from endurancepy.track_status import FLAG_STATUS

SERIES = (Series.WEC, Series.ELMS, Series.ASLMS, Series.LMC)
KINDS = ("analysis", "classification", "weather")
ITEMS = ("laps", "classification", "flags", "weather", "rain", "driver categories")
#: Channels that cannot stay at zero for a whole race when they are measured.
_SENSORS = ("AirTemp", "TrackTemp", "Humidity", "Pressure", "WindSpeed")
#: From the most to the least complete.
_STATUSES = ("yes", "partial", "absent", "failed")
#: A share of missing values above this one is reported.
_SOME = 0.01
#: A few cars stop before they set a best lap.
_MANY = 0.1
#: The laps and the classification can differ by so much, in seconds.
_CLOSE = 1.0
#: The longest time without weather, also before the end of the laps.
_WEATHER_GAP = pd.Timedelta(minutes=15)

_SECTORS = ("Sector1Time", "Sector2Time", "Sector3Time")

ANALYSES: dict[str, Callable[[Session], object]] = {
    "track_status": lambda session: session.track_status,
    "pit_stops": ep.pit_stops,
    "stint_summary": ep.stint_summary,
    "driver_summary": ep.driver_summary,
    "lead_changes": ep.lead_changes,
    "battles": ep.battles,
    "time_lost": ep.time_lost,
    "track_intervals": ep.track_intervals,
    "pit_stop_cost": ep.pit_stop_cost,
    "undercuts": ep.undercuts,
    "day_night_pace": ep.day_night_pace,
    "best_worst_stints": ep.best_worst_stints,
    "entry_metadata": partial(ep.entry_metadata, level="driver"),
}


class Race(NamedTuple):
    """A race session of the archive, with the files that load() would use."""

    series: str
    season: str
    event: str
    session: str
    files: dict[str, discovery.ResultFile]
    problems: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return f"{self.series} {self.season} {self.event} {self.session}"


def find_races(series: Series, season: str) -> list[Race]:
    """The race sessions of a season, found by their names like a user would."""
    records = discovery.fetch_index(series.host, season)
    events = discovery.build_events(records)
    year = int(season.split("_")[1][:4])
    folders = dict.fromkeys(
        (record.event, record.session)
        for record in discovery._series_records(records, series.keyword)
        if _names_a_race(discovery._session_label(record.session))
    )
    races = []
    for event, folder in folders:
        label = discovery._session_label(folder)
        files: dict[str, discovery.ResultFile] = {}
        problems: list[str] = []
        for name in (label, folder):  # the folder, when its label is not enough
            try:
                found = discovery.find_event(events, event, year=year).event_folder
                files = discovery.resolve_session_files(
                    [record for record in records if record.event == found],
                    event=found,
                    session=name,
                    series_keyword=series.keyword,
                )
                break
            except EndurancePyError as exc:
                problems.append(f"name: {exc}")
        if any(file.session != folder for file in files.values()):
            problems.append(f"name: gives another session than {folder}")
        unread = {
            record.filename
            for record in discovery._series_records(records, series.keyword)
            if (record.event, record.session, record.kind) == (event, folder, "other")
        }
        problems += [f"files: {name!r} is not used" for name in sorted(unread)]
        kinds = {
            record.kind
            for record in discovery._series_records(records, series.keyword)
            if (record.event, record.session) == (event, folder)
        }
        left_out = [kind for kind in KINDS if kind in kinds and kind not in files]
        problems += [f"files: no {kind} chosen, but one exists" for kind in left_out]
        races.append(Race(series.name, season, event, label, files, tuple(problems)))
    return races


def _copy_of(folder: Path, url: str) -> Path:
    return folder / f"{hashlib.sha256(url.encode()).hexdigest()[:20]}.csv.gz"


def fetch(race: Race, folder: Path) -> list[str]:
    """Keep a compressed copy of the files of a race; return what went wrong."""
    host = Series[race.series].host
    problems = []
    for kind, file in race.files.items():
        kept = _copy_of(folder, file.url(host))
        if kept.exists():
            continue
        try:
            with ep.Cache.disabled():  # the copy is enough
                content = client.download(file.url(host))
        except EndurancePyError as exc:
            problems.append(f"download: {kind}: {exc}")
            continue
        unfinished = kept.with_suffix(".tmp")
        unfinished.write_bytes(gzip.compress(content))
        unfinished.replace(kept)
    return problems


class _Messages(logging.Handler):
    """Collect the warnings of the package."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.texts: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.texts.append(record.getMessage())


def check(race: Race, folder: Path) -> dict[str, Any]:
    """What is available for a race, and what looks wrong."""
    entry: dict[str, Any] = {
        "series": race.series,
        "season": race.season,
        "event": race.event,
        "session": race.session,
        "status": {
            "laps": "failed" if "analysis" in race.files else "absent",
            "classification": "failed" if "classification" in race.files else "absent",
            "flags": "absent",
            "weather": "failed" if "weather" in race.files else "absent",
            "rain": "absent",
            "driver categories": "absent",
        },
        "findings": list(race.problems),
    }
    if not race.files:
        return entry
    year = int(race.season.split("_")[1][:4])
    session = ep.get_session(year, race.series, race.event, race.session)
    messages = _Messages()
    logger = logging.getLogger("endurancepy")
    logger.addHandler(messages)
    logger.propagate = False

    def kept(url: str) -> bytes:
        return gzip.decompress(_copy_of(folder, url).read_bytes())

    findings: list[str] = entry["findings"]
    try:
        with ep.Cache.disabled(), mock.patch.object(client, "download", kept):
            readable = _readable(race, session, findings)
            _load(session, readable)
            findings += _look_at(
                session, race._replace(files=readable), entry["status"]
            )
            findings += _run_analyses(session)
    except Exception as exc:  # any failure is what this tool looks for
        findings.append(f"load: {type(exc).__name__}: {exc}")
    finally:
        logger.removeHandler(messages)
        logger.propagate = True
    findings += [f"warning: {text}" for text in dict.fromkeys(messages.texts)]
    return entry


def _load(session: Session, files: dict[str, discovery.ResultFile]) -> None:
    session._load_files(files, laps="analysis" in files, weather="weather" in files)


def _readable(
    race: Race, session: Session, findings: list[str]
) -> dict[str, discovery.ResultFile]:
    """The files that load, so that a bad one does not hide the others."""
    readable = {}
    for kind, file in race.files.items():
        try:
            _load(copy.copy(session), {kind: file})
            readable[kind] = file
        except Exception as exc:  # any failure is what this tool looks for
            findings.append(f"load: {kind}: {type(exc).__name__}: {exc}")
    return readable


def _look_at(session: Session, race: Race, status: dict[str, str]) -> list[str]:
    findings: list[str] = []
    if session._laps is not None:
        laps = pd.DataFrame(session.laps)
        found = _check_laps(laps)
        findings += found
        status["laps"] = "partial" if found else "yes"
        if laps.empty:
            status["laps"] = "failed"
        flags = laps["TrackStatus"].astype("string").str.strip().replace("", pd.NA)
        if flags.notna().any():
            status["flags"] = "partial" if flags.isna().mean() > _SOME else "yes"
        unknown = Counter(
            code for code in flags.dropna().str.upper() if code not in FLAG_STATUS
        )
        if unknown:
            findings.append(f"flags: unknown codes {dict(unknown)}")
        findings += _check_date(session, race)
    if "classification" in race.files:
        results = pd.DataFrame(session.results)
        found = _check_results(results)
        findings += found
        status["classification"] = "partial" if found else "yes"
        if results.empty:
            status["classification"] = "failed"
        if session._laps is not None:
            compared = _compare(pd.DataFrame(session.laps), results)
            findings += compared
            if _STOPS_EARLY in compared:
                status["classification"] = "partial"
            if any(text.endswith(_LAPS_LACK) for text in compared):
                status["laps"] = "partial"
        status["driver categories"] = _categories(session)
    if "weather" in race.files:
        found = _check_weather(session)
        findings += found
        status["weather"] = "partial" if found else "yes"
        if session.weather_data.empty:
            status["weather"] = "failed"
        if session.weather_data["Rainfall"].notna().any():
            status["rain"] = "yes"
    return findings


def _check_weather(session: Session) -> list[str]:
    weather = session.weather_data
    findings = []
    for name in WEATHER_COLUMNS:
        if name != "Rainfall" and weather[name].isna().all():
            findings.append(f"weather: nothing in {name}")
        elif name in _SENSORS:
            zero = weather[name].fillna(0).eq(0)
            if zero.all():
                findings.append(f"weather: {name} is always 0")
            elif name != "WindSpeed" and zero.mean() > _SOME:  # the wind can drop
                findings.append(f"weather: {name} is 0 on {_share(zero)}")
    if weather["Time"].sort_values().diff().max() > _WEATHER_GAP:
        findings.append("weather: has a long hole")
    if session._laps is not None:
        early = session.laps["Time"].max() - weather["Time"].max()
        if early > _WEATHER_GAP:
            findings.append("weather: stops long before the laps")
    return findings


def _share(missing: pd.Series) -> str:
    return f"{missing.sum()} of {len(missing)}"


def _check_laps(laps: pd.DataFrame) -> list[str]:
    findings = []
    for name in ("CarNumber", "LapNumber", "LapTime", "Time", "Hour", "Class"):
        missing = laps[name].isna()
        if missing.mean() > _SOME:
            findings.append(f"laps: {name} missing on {_share(missing)}")
    for name in ("Driver", "Team", "Manufacturer", "Position", *_SECTORS):
        missing = laps[name].isna()
        if missing.mean() > _SOME:
            findings.append(f"laps: {name} missing on {_share(missing)}")
    if repeated := int(laps.duplicated(["CarNumber", "LapNumber"]).sum()):
        findings.append(f"laps: {repeated} repeated")
    by_car = laps.groupby("CarNumber")["LapNumber"]
    holes = by_car.max() - by_car.nunique()
    if holes.gt(0).any():
        findings.append(f"laps: {int(holes.sum())} missing in {(holes > 0).sum()} cars")
    if wrong := int(laps["LapTime"].le(pd.Timedelta(0)).sum()):
        findings.append(f"laps: {wrong} without a positive time")
    sectors = laps[list(_SECTORS)]
    total = sectors.sum(axis=1).where(sectors.notna().all(axis=1))
    differ = (total - laps["LapTime"]).abs().gt(pd.Timedelta(seconds=_CLOSE))
    if differ.mean() > _SOME:
        findings.append(f"laps: sectors differ from the lap time on {_share(differ)}")
    if not laps["IsPersonalBest"].fillna(False).any():
        findings.append("laps: no official best lap")
    if laps["PitInTime"].isna().all():
        findings.append("laps: no pit stop")
    classes = laps.groupby("CarNumber")["Class"].nunique()
    if classes.gt(1).any():
        findings.append(f"laps: {int(classes.gt(1).sum())} cars with several classes")
    return findings


def _check_date(session: Session, race: Race) -> list[str]:
    planned = discovery.session_datetime(next(iter(race.files.values())).session)
    if pd.isna(session.start):
        return ["date: unknown start"]
    if planned is None:
        return ["date: no date in the archive"]
    late = (session.start - pd.Timestamp(planned)).total_seconds() / 60
    # The start is known to the minute, and formation laps can be long.
    return [] if -5 <= late <= 60 else [f"date: started {late:.0f} min after the plan"]


def _check_results(results: pd.DataFrame) -> list[str]:
    findings = []
    for name in ("CarNumber", "Class", "TeamName", "Laps", "Status"):
        missing = results[name].isna()
        if missing.any():
            findings.append(f"classification: {name} missing on {_share(missing)}")
    crew = results["Crew"].fillna("").str.strip().eq("")
    if crew.any():
        findings.append(f"classification: no driver on {_share(crew)}")
    ran = results[results["Laps"].fillna(1).gt(1)]
    for name in ("Time", "BestLapTime"):
        missing = ran[name].isna()
        if missing.mean() > _MANY:
            findings.append(f"classification: {name} missing on {_share(missing)}")
    out = is_unclassified(results["Status"]).fillna(False)
    missing = results.loc[~out, "Position"].isna()
    if missing.any():
        findings.append(f"classification: Position missing on {_share(missing)}")
    if results["CarNumber"].duplicated().any():
        findings.append("classification: a car is repeated")
    places = results["Position"].dropna()
    if places.duplicated().any():
        findings.append("classification: a position is repeated")
    known = {"classified", "running", "finished"}
    status = results.loc[~out, "Status"].dropna().str.strip().str.casefold()
    if other := sorted(set(status) - known):
        findings.append(f"classification: other statuses {other}")
    return findings


#: How the findings about missing laps end.
_LAPS_LACK = ("without their laps", "with fewer laps")
_STOPS_EARLY = "both: the classification stops before the laps"


def _compare(laps: pd.DataFrame, results: pd.DataFrame) -> list[str]:
    """Where the laps and the published classification do not tell the same.

    Time added to the laps is a penalty: only a longer time in the laps is reported.
    """
    findings = []
    counted = laps.groupby("CarNumber")["LapNumber"].max()
    published = results.dropna(subset=["CarNumber"]).drop_duplicates("CarNumber")
    published = published.set_index("CarNumber")
    if absent := sorted(set(counted.index) - set(published.index)):
        findings.append(f"both: {len(absent)} cars only in the laps")
    raced = published.index[published["Laps"].fillna(0).gt(0)]
    if absent := sorted(set(raced) - set(counted.index)):
        findings.append(f"both: {len(absent)} cars without their laps")
    gap = counted.reindex(published.index) - published["Laps"].astype("float64")
    if gap.lt(0).any():
        findings.append(f"both: {int(gap.lt(0).sum())} cars with fewer laps")
    if gap.gt(0).mean() > 0.5:
        findings.append(_STOPS_EARLY)
    elif gap.gt(0).any():
        findings.append(f"both: {int(gap.gt(0).sum())} cars with more laps")
    classes = laps.groupby("CarNumber")["Class"].last().reindex(published.index)
    differ = classes.ne(published["Class"]) & classes.notna()
    if differ.any():
        findings.append(f"both: {int(differ.sum())} cars in another class")
    last = laps.sort_values("LapNumber").groupby("CarNumber")["Time"].last()
    late = (last.reindex(published.index) - published["Time"]).dt.total_seconds()
    differ = late.gt(_CLOSE) & gap.reindex(published.index).eq(0)
    if differ.any():
        findings.append(f"both: {int(differ.sum())} cars with a longer total time")
    order = laps[laps["IsPersonalBest"].fillna(False).astype(bool)]
    best = order.groupby("CarNumber")["LapTime"].min().reindex(published.index)
    differ = (best - published["BestLapTime"]).abs().gt(pd.Timedelta(milliseconds=1))
    if differ.any():
        findings.append(f"both: {int(differ.sum())} cars with another best lap")
    unmarked = best.isna() & published["BestLapTime"].notna() & gap.notna()
    if unmarked.any():
        findings.append(f"both: {int(unmarked.sum())} cars without a marked best lap")
    return findings


def _categories(session: Session) -> str:
    drivers = ep.entry_metadata(session, level="driver")
    if drivers.empty or drivers["Category"].isna().all():
        return "absent"
    return "partial" if drivers["Category"].isna().any() else "yes"


def _run_analyses(session: Session) -> list[str]:
    findings = []
    analyses = ANALYSES if session._laps is not None else {}
    for name, analysis in analyses.items():
        try:
            analysis(session)
        except Exception as exc:  # any failure is what this tool looks for
            findings.append(f"{name}: {type(exc).__name__}: {exc}")
    with tempfile.TemporaryDirectory() as folder:
        try:
            ep.report(session, Path(folder) / "race.html")
        except Exception as exc:  # any failure is what this tool looks for
            findings.append(f"report: {type(exc).__name__}: {exc}")
    return findings


def table(entries: Iterable[dict[str, Any]]) -> str:
    """The coverage by season: the most common status, and how many races have it."""
    seasons: dict[tuple[str, str], list[dict[str, str]]] = {}
    for entry in entries:
        key = (entry["series"], entry["season"])
        seasons.setdefault(key, []).append(entry["status"])
    lines = [
        "| Series | Season | Races | " + " | ".join(ITEMS) + " |",
        "|---" * (3 + len(ITEMS)) + "|",
    ]
    for (series, season), races in seasons.items():
        cells = []
        for item in ITEMS:
            counts = Counter(race[item] for race in races)
            told = [name for name in _STATUSES if counts[name]]
            cells.append(
                told[0]
                if len(told) == 1
                else ", ".join(f"{name} ({counts[name]})" for name in told)
            )
        name = season.split("_", 1)[1]
        lines.append(f"| {series} | {name} | {len(races)} | {' | '.join(cells)} |")
    return "\n".join(lines) + "\n"


def groups(entries: Iterable[dict[str, Any]]) -> str:
    """The findings without their figures, and the races that have each one."""
    found: dict[str, list[str]] = {}
    for entry in entries:
        race = " ".join(entry[key] for key in ("series", "season", "event", "session"))
        for kind in dict.fromkeys(
            re.sub(r"'[^']*\.csv'|\b\d[\w.:]*", "N", text, flags=re.IGNORECASE)
            for text in entry["findings"]
        ):
            found.setdefault(kind, []).append(race)
    ordered = sorted(found.items(), key=lambda item: -len(item[1]))
    return "\n".join(
        f"## {kind} ({len(races)})\n\n" + "".join(f"- {race}\n" for race in races)
        for kind, races in ordered
    )


def _outside_git(folder: Path) -> Path:
    folder = folder.expanduser().resolve()
    if any((parent / ".git").exists() for parent in (folder, *folder.parents)):
        raise SystemExit(f"{folder} is in a Git repository: choose another folder.")
    return folder


def main(arguments: list[str] | None = None) -> None:
    """Run the command."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--series", choices=[series.name for series in SERIES])
    parser.add_argument("--season", help="a season id, such as 13_2024")
    parser.add_argument("--jobs", type=int, default=4)
    options = parser.parse_args(arguments)
    folder = _outside_git(options.folder)
    files = folder / "files"
    files.mkdir(parents=True, exist_ok=True)
    (folder / "cache").mkdir(exist_ok=True)
    ep.Cache.enable_cache(folder / "cache")

    races: list[Race] = []
    for series in SERIES:
        if options.series in (None, series.name):
            for season in discovery.fetch_seasons(series.host):
                if options.season in (None, season):
                    races += find_races(series, season)
    print(f"{len(races)} races found", flush=True)

    ready = []
    for number, race in enumerate(races, 1):
        problems = fetch(race, files)
        ready.append(race._replace(problems=(*race.problems, *problems)))
        if problems or number % 20 == 0:
            print(f"downloaded {number}: {race.name} {problems or ''}", flush=True)

    entries = []
    # One job stays in this process, which is simpler to debug and to test.
    with (
        ProcessPoolExecutor(options.jobs) if options.jobs > 1 else nullcontext() as pool
    ):
        checked = (pool.map if pool else map)(partial(check, folder=files), ready)
        for entry in checked:
            entries.append(entry)
            if len(entries) % 20 == 0:
                print(f"checked {len(entries)}", flush=True)
    text = json.dumps(entries, indent=1, ensure_ascii=False)
    (folder / "races.json").write_text(text, encoding="utf-8")
    (folder / "findings.md").write_text(groups(entries), encoding="utf-8")
    (folder / "coverage.md").write_text(table(entries), encoding="utf-8")
    print(f"written in {folder}")


if __name__ == "__main__":
    main()
