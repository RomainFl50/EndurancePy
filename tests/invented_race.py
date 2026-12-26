"""An invented race, written as Al Kamel files. No team, driver or result is real."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, NamedTuple

import endurancepy as ep
from endurancepy.core import Session

#: Class -> (cars, lap time in seconds, laps between two stops).
FULL_FIELD = {
    "HYPERCAR": (23, 207.0, 12),
    "LMP2": (16, 216.0, 10),
    "LMGT3": (23, 236, 13),
}
SMALL_FIELD = {"HYPERCAR": (7, 100.0, 12), "LMGT3": (6, 112.0, 14)}

_TEAMS = (
    *("Halcyon Racing", "Team Northwind", "Osprey Motorsport", "Écurie Belvédère"),
    *("Kestrel Autosport", "Marlowe Competition", "Scuderia Ventura", "Team Ødegaard"),
    *("Bluefin Racing", "Larkspur Engineering", "Ironbark Motorsport", "Vega Sport"),
)
_MAKES = ("Aurelia", "Borealis", "Corvane", "Drakon", "Estrela", "Fennec")
_FIRST = (
    *("Ada", "Bruno", "Clara", "Dmitri", "Elio", "Freya", "Gaspard", "Hana", "Iker"),
    *("Jonas", "Katya", "Leandro", "Mireille", "Nils", "Odalys", "Pavel"),
)
_LAST = (
    *("Aldersey", "Brandvik", "Castellan", "Duvernoy", "Eskelund", "Fontanel"),
    *("Garrigue", "Holloway", "Ivarsson", "Jurado", "Kowalczuk", "Lindqvist"),
    *("Marchetta", "Novotna", "Okonjo", "Pemberton", "Quintrell", "Rasmusson"),
)
_ANALYSIS = (
    "NUMBER;DRIVER_NUMBER;LAP_NUMBER;LAP_TIME;LAP_IMPROVEMENT;"
    "CROSSING_FINISH_LINE_IN_PIT;KPH;ELAPSED;HOUR;TOP_SPEED;DRIVER_NAME;PIT_TIME;"
    "CLASS;TEAM;MANUFACTURER;FLAG_AT_FL;"
)
_CLASSIFICATION = (
    "POSITION;NUMBER;TEAM;DRIVER_1;DRIVER_2;DRIVER_3;VEHICLE;CLASS;STATUS;LAPS;"
    "TOTAL_TIME;FL_TIME;"
)
_WEATHER = "TIME_UTC_SECONDS;AIR_TEMP;TRACK_TEMP;HUMIDITY;PRESSURE;WIND_SPEED;"


class Files(NamedTuple):
    """The three files of a session, as bytes."""

    analysis: bytes
    classification: bytes
    weather: bytes


@dataclass
class _Car:
    number: str
    klass: str
    team: str
    make: str
    crew: list[str]
    pace: float
    stint: int
    laps: list[list[Any]] = field(default_factory=list)
    status: str = "Classified"
    best: float = float("inf")


def _clock(seconds: float) -> str:
    ms = round(seconds * 1000)
    return (
        f"{ms // 3600000}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"
    )


def _entries(rng: random.Random, field_: dict[str, Any]) -> list[_Car]:
    numbers = ["007", "7", *map(str, rng.sample(range(8, 100), 90))]
    cars = []
    for klass, (count, base, stint) in field_.items():
        for index in range(count):
            crew = [f"{rng.choice(_FIRST)} {rng.choice(_LAST).upper()}" for _ in "123"]
            cars.append(
                _Car(
                    number=numbers.pop(0),
                    klass=klass,
                    team=_TEAMS[(index + len(klass)) % len(_TEAMS)],
                    make=_MAKES[index % len(_MAKES)],
                    crew=crew,
                    pace=base * (1 + 0.0009 * index + rng.uniform(0, 0.001)),
                    stint=stint,
                )
            )
    return cars


def _drive(
    car: _Car,
    rng: random.Random,
    length: float,
    windows: list[tuple[float, float, str, float]],
    retirement: float | None,
) -> None:
    """Fill the laps of a car, until the first crossing after ``length``."""
    elapsed, lap, driver, fuel, pit = rng.uniform(1, 9), 0, 0, car.stint, 0.0
    while elapsed < length:
        lap += 1
        start = elapsed
        seconds = car.pace + 0.12 * (car.stint - fuel) + rng.gauss(0, 0.35)
        seconds += rng.expovariate(1 / 0.5) + (0.4 * driver) + pit
        for begin, end, _, factor in windows:
            if begin <= start < end:
                seconds *= factor
        elapsed = start + seconds
        flag = next((w[2] for w in windows if w[0] <= elapsed < w[1]), "GF")
        flag = "FF" if elapsed >= length else flag
        fuel -= 1
        out = retirement is not None and elapsed > retirement
        stops = not out and flag != "FF" and (fuel == 0 or rng.random() < 0.004)
        car.laps.append(
            [lap, driver, seconds, elapsed, "B" if stops or out else "", flag, pit]
        )
        if pit == 0 and lap > 1 and flag == "GF":
            car.best = min(car.best, seconds)
        pit = 0.0
        if stops:
            pit = rng.uniform(58, 75) if rng.random() > 0.03 else rng.uniform(300, 900)
            fuel = car.stint
            driver = (driver + (rng.random() < 0.45)) % len(car.crew)
        if out:
            car.status = "Retired"
            return


def race_files(
    *,
    hours: float = 24.0,
    start_hour: float = 16.0,
    field: dict[str, Any] = FULL_FIELD,
    seed: int = 1,
) -> Files:
    """A race with stops, driver changes, neutralisations and retirements."""
    rng = random.Random(seed)
    cars = _entries(rng, field)
    length = hours * 3600
    windows = [
        (0.11 * length, 0.11 * length + 700, "FCY", 1.5),
        (0.38 * length, 0.38 * length + 0.03 * length, "SF", 1.9),
        (0.40 * length + 0.02 * length, 0.44 * length, "FCY", 1.5),
        (0.79 * length, 0.79 * length + 1500, "SF", 1.9),
    ]
    out = set(rng.sample(range(1, len(cars)), max(3, len(cars) // 7)))
    for index, car in enumerate(cars):
        limit = rng.uniform(0.2, 0.9) * length if index in out else None
        _drive(car, rng, length, windows, limit)

    rows = [_ANALYSIS]
    for car in cars:
        for lap, driver, seconds, elapsed, crossing, flag, pit in car.laps:
            mark = 2 if seconds == car.best else 0
            hour = _clock((start_hour * 3600 + elapsed) % 86400)
            # Drawn from the lap time, to leave the random series as it is.
            speed = 335 - 0.25 * car.pace + round(seconds * 1000) % 90 / 10
            rows.append(
                f"{car.number};{driver + 1};{lap};{_clock(seconds)};{mark};{crossing};"
                f"220.0;{_clock(elapsed)};{hour};{speed:.1f};{car.crew[driver]};"
                f"{_clock(pit) if pit else ''};{car.klass};{car.team};{car.make};"
                f"{flag};"
            )

    order = sorted(
        cars, key=lambda c: (c.status != "Classified", -len(c.laps), c.laps[-1][3])
    )
    table = [_CLASSIFICATION]
    for position, car in enumerate(order, 1):
        table.append(
            f"{position};{car.number};{car.team};{';'.join(car.crew)};{car.make} R1;"
            f"{car.klass};{car.status};{len(car.laps)};{_clock(car.laps[-1][3])};"
            f"{_clock(car.best)};"
        )
    weather = [_WEATHER]
    for minute in range(0, int(hours * 60), 5):
        warm = abs(12 - (start_hour + minute / 60 + 9) % 24) / 12
        air, track = 13 + 11 * warm, 15 + 22 * warm
        weather.append(
            f"{1900000000 + 60 * minute};{air:.2f};{track:.2f};{80 - 35 * warm:.0f};"
            f"1012.0;{rng.uniform(2, 14):.2f};"
        )
    analysis, classification, measures = (
        "\n".join(lines).encode() for lines in (rows, table, weather)
    )
    return Files(analysis, classification, measures)


def load(
    files: Files,
    *,
    name: str = "Race",
    event: str = "Lac d'Ambre",
    series: str = "WEC",
    date: str | None = "2021-06-12",
    **sources: bytes | None,
) -> Session:
    """A session loaded from the files; give a source as ``None`` to leave it out."""
    given: dict[str, Any] = {
        "source": files.analysis,
        "results_source": files.classification,
        "weather_source": files.weather,
        **sources,
    }
    session = ep.get_session(2021, series, event, name)
    if given["source"] is None:
        session.load(laps=False, **{k: v for k, v in given.items() if v is not None})
    else:
        session.load(date=date, **given)
    return session


def without_column(csv: bytes, *names: str) -> bytes:
    """The same file with these columns left blank."""
    header, *rows = csv.decode().split("\n")
    blank = [header.split(";").index(name) for name in names]
    lines = [header]
    for row in rows:
        cells = row.split(";")
        for index in blank:
            cells[index] = ""
        lines.append(";".join(cells))
    return "\n".join(lines).encode()


def small_race(
    cars: dict[str, list[tuple[float, str]]],
    *,
    classes: dict[str, str] | None = None,
    order: list[str] | None = None,
) -> Files:
    """A few cars whose crossings are given as ``(seconds, flag)``, lap after lap.

    ``order`` gives the rows of the classification, without its header: position,
    number, class, status, laps and seconds.
    """
    classes = classes or {}
    laps = ["NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;CLASS;DRIVER_NAME;FLAG_AT_FL;HOUR;"]
    for car, crossings in cars.items():
        before = 0.0
        for lap, (seconds, flag) in enumerate(crossings, 1):
            laps.append(
                f"{car};{lap};{_clock(seconds - before)};{_clock(seconds)};"
                f"{classes.get(car, 'GT')};Driver {car};{flag};"
                f"{_clock(50400 + seconds)};"
            )
            before = seconds
    table = ["POSITION;NUMBER;CLASS;STATUS;LAPS;TOTAL_TIME;TEAM;"]
    for row in order or []:
        *cells, seconds = row.split(";")
        table.append(";".join([*cells, _clock(float(seconds)), "Team"]) + ";")
    return Files("\n".join(laps).encode(), "\n".join(table).encode(), b"")
