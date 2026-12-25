"""Race form and qualifying comparisons across a season."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from numbers import Integral
from typing import Any, TypeAlias

import pandas as pd

from endurancepy._types import empty_column, is_unclassified
from endurancepy.core import Session, SessionResults, _name_key
from endurancepy.drivers import _used_laps, _validate_green_only
from endurancepy.exceptions import SessionNotAvailableError
from endurancepy.logger import LOGGER
from endurancepy.pace import _name_key as _driver_key
from endurancepy.qualifying import qualifying_order
from endurancepy.season import Season
from endurancepy.standings import _event_name, _positions
from endurancepy.strategy import _PACE_COLUMNS, _empty, _typed_laps

__all__ = ["qualifying_vs_race", "season_form"]

_Race: TypeAlias = Session | pd.DataFrame
_Races: TypeAlias = Season | Mapping[Any, _Race] | Iterable[_Race]
_Orders: TypeAlias = Mapping[Any, pd.DataFrame | None] | Iterable[pd.DataFrame | None]

_ROUND = {"RoundNumber": "Int64", "EventName": "string", "Class": "string"}
_ENTRANTS = {"CarNumber": "string", "Crew": "string", "Manufacturer": "string"}
_RESULT = {
    "Status": "string",
    "Classified": "boolean",
    "FinishPosition": "Int64",
    "FinishPositionInClass": "Int64",
    "RaceMedianLap": "timedelta64[ns]",
    "RaceBestLap": "timedelta64[ns]",
}
_ORDER = {
    "QualifyingPosition": "Int64",
    "QualifyingPositionInClass": "Int64",
    "QualifyingBestLap": "timedelta64[ns]",
}
_COMPARISON = {
    **_ROUND,
    **_ENTRANTS,
    **_RESULT,
    **_ORDER,
    "PlacesGained": "Int64",
    "PlacesGainedInClass": "Int64",
    "RaceToQualifyingDelta": "timedelta64[ns]",
    "RaceToQualifyingPct": "Float64",
}


def _rounds(
    races: _Races, round_names: Sequence[str] | None
) -> dict[int, tuple[str, _Race]]:
    """Number before skipping any empty results, keeping calendar gaps."""
    if isinstance(races, Season):
        entries: Mapping[int, _Race] = races.races()
    elif (
        isinstance(races, Mapping) and races and all(isinstance(k, str) for k in races)
    ):
        if round_names is not None:
            raise ValueError("round_names cannot override named mapping keys")
        round_names = list(races)
        entries = dict(enumerate(races.values(), 1))
    elif isinstance(races, Mapping):
        entries = races
    elif isinstance(races, Iterable) and not isinstance(races, (str, pd.DataFrame)):
        entries = dict(enumerate(races, 1))
    else:
        raise ValueError("Expected a Season, mapping or iterable of races")
    if any(
        not isinstance(n, Integral) or isinstance(n, bool) or n < 1 for n in entries
    ):
        raise ValueError("Round numbers must be positive integers")
    if round_names is not None and (
        not isinstance(round_names, Sequence)
        or isinstance(round_names, str)
        or len(round_names) != len(entries)
        or not all(isinstance(name, str) and name.strip() for name in round_names)
    ):
        raise ValueError("round_names must give one name per round")
    rounds = {}
    for i, n in enumerate(sorted(entries)):
        race = entries[n]
        if not isinstance(race, (Session, pd.DataFrame)):
            raise ValueError(f"Round {n} needs a loaded Session or results table")
        if round_names is not None:
            name = round_names[i]
        elif isinstance(races, Season):
            name = str(races.schedule.get_event_by_round(n)["EventName"])
        elif isinstance(race, Session):
            name = str(race.event)
        else:
            name = _event_name(race)
        rounds[n] = (name, race)
    return rounds


def _cars(source: pd.DataFrame, label: str) -> pd.DataFrame:
    """One row per car, ignoring the original index (which may repeat)."""
    frame = pd.DataFrame(source).reset_index(drop=True)
    if "CarNumber" not in frame:
        if label == "qualifying" and len(frame):
            raise ValueError("Missing CarNumber in qualifying table")
        return pd.DataFrame({"CarNumber": pd.Series(dtype="string")})
    numbers = frame["CarNumber"]
    # A missing number can promote a column of integers to floats.
    if pd.api.types.is_float_dtype(numbers) and numbers.dropna().mod(1).eq(0).all():
        numbers = numbers.astype("Int64")
    frame["CarNumber"] = numbers.astype("string").str.strip()
    frame = frame[frame["CarNumber"].ne("")]
    if frame["CarNumber"].duplicated().any():
        raise ValueError(f"Duplicate CarNumber in {label} table")
    return frame


def _race_table(race: _Race, green_only: bool) -> pd.DataFrame:
    raw = _cars(race.results if isinstance(race, Session) else race, "race")
    table = raw.reindex(columns=["Class", *_ENTRANTS, "Status"]).astype("string")
    out = is_unclassified(table["Status"])
    for column in ("Position", "PositionInClass"):
        rank = (
            _positions(raw, column)
            if column in raw
            else empty_column("Int64", raw.index)
        )
        table["Finish" + column] = rank.mask(out).astype("Int64")
    if "Position" in raw:
        table["FinishPositionInClass"] = table["FinishPositionInClass"].where(
            table["FinishPosition"].notna()
        )
    table["Classified"] = (
        table["FinishPosition"].notna() | table["FinishPositionInClass"].notna()
    )

    session = race.session if isinstance(race, SessionResults) else race
    if isinstance(session, Session) and session._laps is not None:
        # Match the results' car numbers before pairing green crossings.
        source = session.laps.copy(deep=False)
        if "CarNumber" in source:
            source["CarNumber"] = source["CarNumber"].astype("string").str.strip()
        laps = _typed_laps(source, required=("CarNumber",), optional=_PACE_COLUMNS)
        if laps is not None and not laps.empty:
            laps = laps[laps["LapTime"] > pd.Timedelta(0)]
            used = _used_laps(laps, ["CarNumber"], green_only=green_only)
            times = (
                laps.loc[used]
                .groupby("CarNumber")
                .agg(
                    RaceMedianLap=("LapTime", "median"), RaceBestLap=("LapTime", "min")
                )
            )
            return table.join(times, on="CarNumber")
    for name in ("RaceMedianLap", "RaceBestLap"):
        table[name] = empty_column(_RESULT[name], table.index)
    return table


def _crew_key(crew: str) -> str:
    """Keep the words of each driver together when a crew changes order."""
    drivers = (_driver_key(name) for name in crew.split(";"))
    return ";".join(sorted(filter(None, drivers)))


def _canonical(labels: pd.Series, *, crew: bool = False) -> pd.Series:
    """Use the latest spelling without merging unnamed entries."""
    names = labels.str.strip()
    keys = names.fillna("").map(_crew_key if crew else _name_key)
    return names.groupby(keys).transform("last").where(keys.ne(""))


def _group_form(cars: pd.DataFrame, by: str) -> pd.DataFrame:
    """Keep the best classified result together, give each car one pace vote."""
    keys = ["RoundNumber", "Class", by]
    cars[by] = _canonical(cars[by], crew=by == "Crew")
    cars = cars.dropna(subset=[by])
    cars = cars.sort_values(
        ["RoundNumber", "FinishPositionInClass", "FinishPosition"], kind="stable"
    )
    grouped = cars.groupby(keys, dropna=False, sort=False)
    cars["Cars"] = grouped["CarNumber"].transform("size")
    cars["RaceBestLap"] = grouped["RaceBestLap"].transform("min")
    # pandas 2.0 counts NaT in grouped medians. Exclude missing cars first.
    medians = (
        cars.dropna(subset=["RaceMedianLap"])
        .groupby(keys, dropna=False)["RaceMedianLap"]
        .median()
    )
    best = cars.drop_duplicates(keys).drop(columns="RaceMedianLap")
    return best.join(medians, on=keys)


def _form_schema(by: str) -> dict[str, str]:
    return {
        **_ROUND,
        **(_ENTRANTS if by == "CarNumber" else {by: "string"}),
        "Cars": "Int64",
        **_RESULT,
        "ClassPaceGap": "timedelta64[ns]",
        "ClassPaceGapPct": "Float64",
        "FinishChangeInClass": "Int64",
    }


def season_form(
    races: _Races,
    *,
    by: str = "CarNumber",
    round_names: Sequence[str] | None = None,
    green_only: bool = True,
) -> pd.DataFrame:
    """Return one row per round, class and car, crew or manufacturer.

    Pass a loaded Season, a mapping keyed by positive round number or name,
    or an iterable of Sessions or classification tables. Named mappings and
    iterables are numbered from one in input order. Optional round_names
    follow increasing round number. Only loaded laps supply pace.

    For Crew and Manufacturer, keep the best finish and its status, the
    fastest selected lap and the median of the individual car medians.
    ClassPaceGap and ClassPaceGapPct compare to the fastest car median in the
    class. FinishChangeInClass is positive for improvement from the preceding
    calendar round, missing across gaps. See qualifying_vs_race for lap rules.
    """
    if not isinstance(by, str) or by not in _ENTRANTS:
        raise ValueError("by must be CarNumber, Crew or Manufacturer")
    green = _validate_green_only(green_only)
    schema = _form_schema(by)
    frames = [
        _race_table(race, green).assign(RoundNumber=n, EventName=name)
        for n, (name, race) in _rounds(races, round_names).items()
    ]
    if not frames:
        return _empty(schema)
    cars = pd.concat(frames, ignore_index=True)
    cars["Class"] = _canonical(cars["Class"])
    fastest = cars.groupby(["RoundNumber", "Class"])["RaceMedianLap"].transform("min")
    cars["_Fastest"] = fastest.where(fastest > pd.Timedelta(0))
    cars["Cars"] = 1
    table = cars if by == "CarNumber" else _group_form(cars, by)
    table["ClassPaceGap"] = table["RaceMedianLap"] - table["_Fastest"]
    table["ClassPaceGapPct"] = 100 * (table["ClassPaceGap"] / table["_Fastest"])
    entries = table.groupby(["Class", by])
    adjacent = entries["RoundNumber"].shift() == table["RoundNumber"] - 1
    table["FinishChangeInClass"] = (
        entries["FinishPositionInClass"].shift() - table["FinishPositionInClass"]
    ).where(adjacent)
    return table[list(schema)].astype(schema).reset_index(drop=True)


def _orders(
    races: _Races, numbers: Sequence[int], qualifying: _Orders | None
) -> dict[int, pd.DataFrame | None]:
    if qualifying is None:
        orders: dict[int, pd.DataFrame | None] = {}
        for n in numbers:
            if not isinstance(races, Season):
                raise ValueError("Supply qualifying tables for races outside a Season")
            try:
                orders[n] = qualifying_order(races.schedule.get_event_by_round(n))
            except SessionNotAvailableError as exc:
                LOGGER.warning("Round %s: qualifying unavailable: %s", n, exc)
                orders[n] = None
        return orders
    if isinstance(qualifying, Mapping):
        if isinstance(races, Mapping) and all(isinstance(k, str) for k in races):
            if set(qualifying) != set(races):
                raise ValueError("qualifying keys must match race names")
            return {n: qualifying[k] for n, k in enumerate(races, 1)}
        if set(qualifying) != set(numbers) or any(
            not isinstance(n, Integral) or isinstance(n, bool) for n in qualifying
        ):
            raise ValueError("qualifying keys must match race round numbers")
        return dict(qualifying)
    if isinstance(qualifying, (str, pd.DataFrame)) or not isinstance(
        qualifying, Iterable
    ):
        raise ValueError("Expected one qualifying table per round")
    items = list(qualifying)
    if len(items) != len(numbers):
        raise ValueError("Expected one qualifying table per round")
    return dict(zip(numbers, items, strict=True))


def _compare(
    table: pd.DataFrame, order: pd.DataFrame | None, round_label: str
) -> pd.DataFrame:
    if order is not None and not isinstance(order, pd.DataFrame):
        raise ValueError("Expected a qualifying table or None")
    raw = _cars(order if order is not None else pd.DataFrame(), "qualifying")
    raw = raw.set_index("CarNumber").reindex(table["CarNumber"])
    raw.index = table.index
    if "Class" in raw:
        classes = raw["Class"].astype("string").fillna("").map(_name_key)
        race_classes = table["Class"].fillna("").map(_name_key)
        conflict = classes.ne("") & race_classes.ne("") & classes.ne(race_classes)
        if conflict.any():
            cars = ", ".join(table.loc[conflict, "CarNumber"])
            raise ValueError(
                f"{round_label}: different qualifying and race Class for cars {cars}"
            )
    for suffix in ("", "InClass"):
        key = "QualifyingPosition" + suffix
        rank = (
            _positions(raw, key) if key in raw else empty_column("Int64", table.index)
        )
        table[key] = rank.astype("Int64")
        table["PlacesGained" + suffix] = table[key] - table["FinishPosition" + suffix]
    best = empty_column(_ORDER["QualifyingBestLap"], table.index)
    if "BestLapTime" in raw and raw["BestLapTime"].notna().any():
        best = raw["BestLapTime"].astype("timedelta64[ns]")
    table["QualifyingBestLap"] = best.where(best > pd.Timedelta(0))
    delta = table["RaceMedianLap"] - table["QualifyingBestLap"]
    table["RaceToQualifyingDelta"] = delta
    table["RaceToQualifyingPct"] = 100 * (delta / table["QualifyingBestLap"])
    return table


def qualifying_vs_race(
    races: _Races,
    qualifying: _Orders | None = None,
    *,
    round_names: Sequence[str] | None = None,
    green_only: bool = True,
) -> pd.DataFrame:
    """Compare qualifying order and pace with each car's race result.

    Races and round_names follow season_form. For a Season, fetch
    qualifying_order for each loaded race by default. Unavailable orders
    are logged and left missing. To work offline or select a double-header
    race, pass one order per round (None if absent) in round number order
    or with matching mapping keys. This is required for non-Season inputs.

    PlacesGained is qualifying minus finish, positive for gains. Grid
    penalties may change the actual start. Unclassified entries have no
    finish. RaceMedianLap and RaceBestLap are the median and minimum of
    clean laps starting and ending under green, excluding lap one. Without
    flags only lap one and pit laps are excluded. With green_only=False,
    use all clean laps or all timed laps for cars with no clean laps.

    RaceToQualifyingPct expresses the median minus the qualifying time as
    a percentage of that qualifying time. Weather, traffic, neutralisations
    and strategy can all change this gap.
    """
    green = _validate_green_only(green_only)
    rounds = _rounds(races, round_names)
    orders = _orders(races, list(rounds), qualifying)
    frames = [
        _compare(
            _race_table(race, green),
            orders[n],
            f"Round {n} ({name})" if name else f"Round {n}",
        ).assign(RoundNumber=n, EventName=name)
        for n, (name, race) in rounds.items()
    ]
    if not frames:
        return _empty(_COMPARISON)
    return pd.concat(frames, ignore_index=True)[list(_COMPARISON)].astype(_COMPARISON)
