"""Car and driver entry lists from Al Kamel classifications."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator, Mapping
from typing import Literal

import pandas as pd

from endurancepy.alkamel import client, discovery
from endurancepy.alkamel.classification import read_classification
from endurancepy.core import Session, SessionResults
from endurancepy.events import Event
from endurancepy.exceptions import SessionNotAvailableError
from endurancepy.logger import LOGGER
from endurancepy.pace import _category_code, _name_key

__all__ = ["entry_metadata"]

_Source = Event | Session | SessionResults | bytes | str | os.PathLike[str]
_CAR_FIELDS = ["Class", "TeamName", "Manufacturer", "Vehicle", "Tyres"]
_RACE = re.compile(r"\brace\b", re.I)
_TIMED = re.compile(
    r"\b(?:practice|qualifying|qualification|quali|hyperpole|fp\d*|q\d*)\b", re.I
)


def _event_results(event: Event) -> Iterator[SessionResults]:
    """Resolve each exact folder, retaining hour and final-file preferences."""
    host = event.series.host
    folder = str(event["EventFolder"])
    records = discovery.fetch_index(host, str(event["Season"]), event=folder)
    pool = discovery._series_records(records, event.series.keyword)
    races, timed = [], []
    for session in sorted({r.session for r in pool}, reverse=True):
        label = discovery._session_label(session)
        if _RACE.search(label):
            races.append(session)
        elif _TIMED.search(label):
            timed.append(session)

    for session in races + timed:
        files = discovery.resolve_session_files(pool, event=folder, session=session)
        if file := files.get("classification"):
            try:
                yield read_classification(client.download(file.url(host)))
            except (SessionNotAvailableError, ValueError) as exc:
                LOGGER.warning("Skipping %s %s: %s", folder, session, exc)


def _results(source: _Source) -> Iterator[SessionResults]:
    if isinstance(source, Event):
        yield from _event_results(source)
    elif isinstance(source, Session):
        yield source.results
    elif isinstance(source, SessionResults):
        yield source
    elif isinstance(source, (bytes, str, os.PathLike)):
        yield read_classification(source)
    else:
        raise TypeError("Expected an Event, loaded Session, SessionResults or CSV")


def _car_overrides(
    overrides: Mapping[str | int, Mapping[str, str]] | None,
) -> dict[str, dict[str, str]]:
    if overrides is None:
        return {}
    if not isinstance(overrides, Mapping):
        raise ValueError("overrides must map car numbers to field mappings")
    cars: dict[str, dict[str, str]] = {}
    for number, fields in overrides.items():
        key = str(number).strip()
        if (
            isinstance(number, bool)
            or not isinstance(number, (str, int))
            or not key
            or key in cars
        ):
            raise ValueError(f"Invalid or duplicate car number: {number!r}")
        if not isinstance(fields, Mapping):
            raise ValueError(f"Expected a mapping of fields for car {key}")
        cars[key] = {}
        for field, value in fields.items():
            if (
                field not in _CAR_FIELDS
                or not isinstance(value, str)
                or not value.strip()
            ):
                raise ValueError(f"Invalid override for car {key}: {field!r}={value!r}")
            cars[key][field] = value.strip()
    return cars


def _driver_overrides(categories: Mapping[str, str] | None) -> dict[str, str]:
    if categories is None:
        return {}
    if not isinstance(categories, Mapping):
        raise ValueError("categories must map driver names to FIA categories")
    drivers: dict[str, str] = {}
    for name, value in categories.items():
        key = _name_key(name) if isinstance(name, str) else ""
        code = _category_code(value) if isinstance(value, str) else None
        if not key or key in drivers or not code:
            raise ValueError(
                f"Invalid or duplicate category override: {name!r}={value!r}"
            )
        drivers[key] = code
    return drivers


def entry_metadata(
    source: _Source,
    *additional: _Source,
    level: Literal["car", "driver"] = "car",
    overrides: Mapping[str | int, Mapping[str, str]] | None = None,
    categories: Mapping[str, str] | None = None,
) -> pd.DataFrame:
    """Combine classifications for one meeting, one row per car or crew member.

    Pass an Event to fetch race classifications first, then practice, qualifying
    and Hyperpole (latest first within each group). Or give loaded Sessions,
    SessionResults, Classification CSV paths or bytes in order of preference.
    The first non-empty value wins per car and field, including the whole Crew.
    Categories follow names within a car, never slot numbers.

    Supply ``overrides`` by car number for Class, TeamName, Manufacturer, Vehicle
    or Tyres. Supply ``categories`` by driver name as FIA codes or full labels.
    Caller values win without changing the inputs. Invalid overrides raise
    ValueError. Missing data stays nullable, including unknown licences.

    At driver level, Driver and Category (P/G/S/B) replace Crew. Tyres retains
    the supplier identifier as published. Car numbers preserve leading zeros.
    """
    if level not in ("car", "driver"):
        raise ValueError("level must be 'car' or 'driver'")
    car_values = _car_overrides(overrides)
    driver_values = _driver_overrides(categories)

    fields = ["CarNumber", *_CAR_FIELDS, "Crew"]
    frames = []
    licences: dict[tuple[str, str], str] = {}
    for item in (source, *additional):
        for result in _results(item):
            frame = pd.DataFrame(result).reindex(columns=fields)
            frames.append(frame)
            # A filtered SessionResults inherits the original metadata.
            for car in frame["CarNumber"].dropna():
                for key, code in result._categories.get(car, {}).items():
                    licences.setdefault((car, key), code)

    # Keep the first published crew intact even when practice had substitutes.
    entries = (
        pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=fields)
    )
    cars = (
        entries.astype("string")
        .replace("", pd.NA)
        .groupby("CarNumber", sort=False)
        .first()
    )
    for number, values in car_values.items():
        if number in cars.index:
            for field, value in values.items():
                cars.at[number, field] = value
    cars = cars.reset_index()
    if level == "car":
        return cars

    cars["Driver"] = cars.pop("Crew").str.split("; ")
    drivers = cars.explode("Driver", ignore_index=True).dropna(subset=["Driver"])
    drivers["Category"] = [
        driver_values.get(key, licences.get((car, key)))
        for car, key in zip(
            drivers["CarNumber"], drivers["Driver"].map(_name_key), strict=True
        )
    ]
    return drivers.reset_index(drop=True).astype("string")
