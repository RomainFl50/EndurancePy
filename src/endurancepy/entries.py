"""Car and driver entry lists from Al Kamel classifications."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator, Mapping
from typing import Literal, TypeAlias

import pandas as pd

from endurancepy.alkamel import client, discovery
from endurancepy.alkamel.classification import read_classification
from endurancepy.core import Session, SessionResults
from endurancepy.events import Event
from endurancepy.exceptions import SessionNotAvailableError
from endurancepy.logger import LOGGER
from endurancepy.pace import _category_code, _name_key

__all__ = ["entry_metadata"]

_Source: TypeAlias = Event | Session | pd.DataFrame | bytes | str | os.PathLike[str]
_CAR_FIELDS = ["Class", "TeamName", "Manufacturer", "Vehicle", "Tyres"]
_CAR_COLUMNS = dict.fromkeys(["CarNumber", *_CAR_FIELDS, "Crew"], "string")
_DRIVER_COLUMNS = dict.fromkeys(
    ["CarNumber", *_CAR_FIELDS, "Driver", "Category"], "string"
)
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
    elif isinstance(source, pd.DataFrame):
        if "CarNumber" not in source:
            raise ValueError("A results DataFrame must contain CarNumber")
        yield source if isinstance(source, SessionResults) else SessionResults(source)
    elif isinstance(source, (bytes, str, os.PathLike)):
        yield read_classification(source)
    else:
        raise TypeError("Expected an Event, loaded Session, results DataFrame or CSV")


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


def _driver_overrides(
    categories: Mapping[str, object] | None,
) -> dict[str, tuple[str, str]]:
    """Keep the original name alongside the code for unmatched-key warnings."""
    if categories is None:
        return {}
    if not isinstance(categories, Mapping):
        raise ValueError("categories must map driver names to FIA categories")
    drivers: dict[str, tuple[str, str]] = {}
    for name, value in categories.items():
        if pd.api.types.is_scalar(value) and pd.isna(value):
            continue
        key = _name_key(name) if isinstance(name, str) else ""
        code = _category_code(value) if isinstance(value, str) else None
        if not key or key in drivers or not code:
            raise ValueError(
                f"Invalid or duplicate category override: {name!r}={value!r}"
            )
        drivers[key] = (name, code)
    return drivers


def entry_metadata(
    source: _Source,
    *additional: _Source,
    level: Literal["car", "driver"] = "car",
    overrides: Mapping[str | int, Mapping[str, str]] | None = None,
    categories: Mapping[str, object] | None = None,
) -> pd.DataFrame:
    """Combine classifications for one meeting, one row per car or crew member.

    Pass an Event to fetch race classifications first, then practice, qualifying
    and Hyperpole (latest first within each group). Or give loaded Sessions,
    results DataFrames with CarNumber, Classification CSV paths or bytes in
    order of preference. Pass sessions or SessionResults separately to retain
    driver categories. Combining them with pd.concat can drop that metadata.
    The first non-empty value wins per car and field, including the whole Crew.
    Categories follow names within a car, never slot numbers.

    Supply ``overrides`` by car number for Class, TeamName, Manufacturer, Vehicle
    or Tyres. Supply ``categories`` by driver name as FIA codes or full labels.
    Caller values win without changing the inputs. Missing category values
    are ignored. Unmatched keys log a warning and invalid overrides raise
    ValueError. Missing data stays nullable, including unknown licences.

    At driver level, Driver and Category (P/G/S/B) replace Crew. Tyres retains
    the supplier identifier as published. Car numbers preserve leading zeros.
    """
    if level not in ("car", "driver"):
        raise ValueError("level must be 'car' or 'driver'")
    car_values = _car_overrides(overrides)
    driver_values = _driver_overrides(categories)

    fields = list(_CAR_COLUMNS)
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
    unmatched = []
    for number, values in car_values.items():
        if number not in cars.index:
            unmatched.append(number)
            continue
        for field, value in values.items():
            cars.at[number, field] = value
    if unmatched:
        LOGGER.warning("Unmatched car numbers in overrides: %s", ", ".join(unmatched))
    cars = cars.reset_index()
    if level == "car" and not driver_values:
        return cars

    drivers = cars.rename(columns={"Crew": "Driver"})
    drivers["Driver"] = drivers["Driver"].str.split(";")
    drivers = drivers.explode("Driver", ignore_index=True)
    drivers["Driver"] = drivers["Driver"].astype("string").str.strip()
    drivers = drivers.loc[drivers["Driver"].ne("")].copy()
    keys = drivers["Driver"].map(_name_key)
    if driver_values:
        present = set(keys)
        absent = [
            name for key, (name, _) in driver_values.items() if key not in present
        ]
        if absent:
            LOGGER.warning("Unmatched drivers in categories: %s", ", ".join(absent))
    if level == "car":
        return cars

    drivers["Category"] = [
        driver_values[key][1] if key in driver_values else licences.get((car, key))
        for car, key in zip(drivers["CarNumber"], keys, strict=True)
    ]
    return drivers.reset_index(drop=True).astype(_DRIVER_COLUMNS)
