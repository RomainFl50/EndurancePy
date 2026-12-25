"""``LapStartDate``, ``Session.start`` and ``Session.observed_duration``."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.core import Laps, Session
from endurancepy.exceptions import DataNotLoadedError

FIXTURE = Path(__file__).parent / "fixtures" / "analysis_sample.csv"
HEADER = "NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;HOUR"


def _clock(seconds: float) -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3_600_000}:{ms // 60_000 % 60:02}:{ms % 60_000 / 1000:06.3f}"


def _ms(seconds: float) -> pd.Timedelta:
    return pd.Timedelta(milliseconds=round(seconds * 1000))


def _csv(*rows: str) -> bytes:
    return "\n".join([HEADER, *rows]).encode()


def _race(
    start: str,
    cars: dict[str, list[float]],
    *,
    stop: tuple[float, float] = (0, 0),
    clock: str = "%H:%M:%S.%f",
) -> tuple[bytes, dict[tuple[str, int], pd.Timestamp]]:
    """A race built from real instants, and the true start of each lap.

    ``stop`` is when the session clock stops, in seconds, and for how long. Lap
    times and the time of day keep running, as at Spa in 2024.
    """
    origin, rows, truth = pd.Timestamp(start), [], {}
    for car, laps in cars.items():
        real = 0.0
        for number, seconds in enumerate(laps, 1):
            truth[car, number] = origin + _ms(real)
            real += seconds
            elapsed = real - (stop[1] if real > stop[0] else 0)
            hour = (origin + _ms(real)).strftime(clock)
            hour = hour[:-3] if clock.endswith("%f") else hour
            rows.append(f"{car};{number};{_clock(seconds)};{_clock(elapsed)};{hour}")
    return _csv(*rows), truth


def _dates(laps: Laps) -> dict[tuple[str, int], pd.Timestamp]:
    keys = zip(laps["CarNumber"], laps["LapNumber"].astype(int), strict=True)
    return dict(zip(keys, laps["LapStartDate"], strict=True))


def _session() -> Session:
    return ep.get_session(2024, "WEC", "Le Mans", "Race")


@pytest.fixture(autouse=True)
def _cache(tmp_path: Path) -> None:
    ep.Cache.enable_cache(tmp_path)


# -- LapStartDate -----------------------------------------------------------
@pytest.mark.parametrize(
    "date",
    [
        "2024-06-15",
        "2024-06-15 16:00",
        dt.date(2024, 6, 15),
        dt.datetime(2024, 6, 15),
        dt.datetime(2024, 6, 15, 17, 30),  # a start announced later than the real one
        pd.Timestamp("2024-06-15 16:00"),
    ],
)
def test_a_date_fills_every_lap(date: Any) -> None:
    data, truth = _race("2024-06-15 16:00:26.602", {"7": [233.276, 210.5, 209.001]})
    laps = ep.read_analysis(data, date=date)
    assert laps["LapStartDate"].dtype == "datetime64[ns]"
    assert laps["LapStartDate"].dt.tz is None
    assert _dates(laps) == truth


@pytest.mark.parametrize("date", [None, pd.NaT])
def test_without_a_date_there_is_none(date: Any) -> None:
    laps = ep.read_analysis(FIXTURE, date=date)
    assert laps["LapStartDate"].isna().all()
    assert laps["LapStartDate"].dtype == "datetime64[ns]"


def test_race_over_two_midnights_with_long_laps() -> None:
    cars = {
        "7": [3600.001] * 34,  # crosses the line at any time of day, twice
        "8": [210.0, 25 * 3600.0, 220.5],  # a full day in the garage
        "9": [30 * 3600.0],  # first crossing on the next day
    }
    data, truth = _race("2024-06-15 16:00:26.602", cars)
    assert _dates(ep.read_analysis(data, date="2024-06-15")) == truth
    assert max(truth.values()) > pd.Timestamp("2024-06-17")


def test_missing_laps_do_not_shift_the_day() -> None:
    data, truth = _race("2024-06-15 16:00", {"7": [3000.0] * 30, "8": [200.0] * 9})
    lines = data.decode().splitlines()
    kept = [x for x in lines if not 3 <= _lap(x) <= 27]
    laps = ep.read_analysis("\n".join(kept).encode(), date="2024-06-15")
    dates = _dates(laps)
    assert len(laps) == 5 + 9
    assert dates == {key: truth[key] for key in dates}


def _lap(line: str) -> int:
    """Lap number of car 7, else 0."""
    car, number = line.split(";")[:2]
    return int(number) if car == "7" else 0


def test_start_just_before_midnight_and_before_the_announced_time() -> None:
    data, truth = _race("2024-06-14 23:59:57.093", {"7": [100.0] * 3})
    laps = ep.read_analysis(data, date="2024-06-15 00:01")
    assert _dates(laps) == truth


def test_session_clock_stopped_by_a_red_flag() -> None:
    cars = {"7": [130.0] * 5 + [7300.005, 140.0], "8": [131.0] * 4}
    data, truth = _race("2024-05-11 13:01:04.011", cars, stop=(700, 6986.066))
    session = _session()
    session.load(source=data, date="2024-05-11")
    assert _dates(session.laps) == truth
    assert session.start == pd.Timestamp("2024-05-11 13:01:04.011")
    assert session.observed_duration == pd.Timedelta(seconds=130 * 5 + 7440.005)
    assert session.laps["Time"].max() < pd.Timedelta("1h")


def test_session_clock_set_back_at_the_restart() -> None:
    # Spa 2024 restarted 87 s behind. This race ends before the clock catches up,
    # so the last crossing does not have the highest session time.
    cars = {"7": [130.0] * 5 + [7300.0], "8": [131.0] * 5 + [7302.5]}
    data, truth = _race("2024-05-11 13:01:04.011", cars, stop=(700, 7387))
    session = _session()
    session.load(source=data, date="2024-05-11")
    laps = session.laps
    assert laps["Time"].max() == pd.Timedelta(seconds=655)
    assert _dates(laps) == truth
    assert session.observed_duration == pd.Timedelta(seconds=655 + 7302.5)
    last = (laps["LapStartDate"] + laps["LapTime"]).max()
    assert session.start + session.observed_duration == last


@pytest.mark.parametrize("wrong", [b"03:33:33.000", b""])
def test_one_wrong_or_missing_clock_value_keeps_the_duration(wrong: bytes) -> None:
    data, _ = _race("2024-06-15 16:00", {"7": [100.0] * 20})
    for right in (b"16:16:40.000", b"16:33:20.000"):  # laps 10 and 20
        session = _session()
        session.load(source=data.replace(right, wrong))
        assert session.observed_duration == pd.Timedelta(seconds=2000)


def test_minute_clock_of_the_files_up_to_2015() -> None:
    cars = {"7": [97.313] * 60, "8": [101.77] * 57}
    data, truth = _race("2013-04-13 14:59:17", cars, clock="%H:%M")
    session = _session()
    session.load(source=data, date="2013-04-13")
    laps = session.laps
    assert laps["Hour"].between(15, 17).all()
    dates = _dates(laps)
    late = pd.Series([dates[key] - truth[key] for key in truth])
    assert late.abs().max() < pd.Timedelta("1min")
    # Laps still follow each other: the clock's rounding is not passed on.
    assert late.nunique() == 1
    assert session.observed_duration == laps["Time"].max()


def test_time_of_day_with_seconds_only_is_not_read_as_hours() -> None:
    laps = ep.read_analysis(_csv("7;1;1:30.000;1:30.000;1:30.000"))
    assert laps["Hour"].iloc[0] == pytest.approx(90 / 3600)


def test_missing_values_give_missing_dates_only_where_needed() -> None:
    laps = ep.read_analysis(
        _csv(
            "7;1;1:40.000;1:40.000;16:01:40.000",
            "7;2;;3:20.000;16:03:20.000",
            "7;3;1:40.000;;16:05:00.000",
            "7;4;1:40.000;6:40.000;",
            "7;5;1:40.000;8:20.000;16:08:20.000",
        ),
        date="2024-06-15",
    )
    assert laps["LapStartDate"].isna().tolist() == [False, True, True, True, False]
    assert laps["LapStartDate"].iloc[4] == pd.Timestamp("2024-06-15 16:06:40")


def test_one_wrong_clock_value_only_affects_its_lap() -> None:
    data, truth = _race("2024-06-15 16:00", {"7": [100.0] * 20})
    broken = data.replace(b"16:01:40.000", b"03:33:33.000")
    dates = _dates(ep.read_analysis(broken, date="2024-06-15"))
    assert [k for k in truth if dates[k] != truth[k]] == [("7", 1)]


@pytest.mark.parametrize(
    "data",
    [
        HEADER.encode(),
        b"NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED\n7;1;1:40.000;1:40.000",
        b"NUMBER;LAP_NUMBER;LAP_TIME;HOUR\n7;1;1:40.000;16:01:40.000",
    ],
)
def test_nothing_to_compute_from(data: bytes) -> None:
    session = _session()
    session.load(source=data, date="2024-06-15")
    assert session.laps["LapStartDate"].isna().all()
    assert session.laps["LapStartDate"].dtype == "datetime64[ns]"
    assert session.start is pd.NaT


def test_absurd_elapsed_time_has_no_date() -> None:
    data = _csv(
        "7;1;1:40.000;1:40.000;16:01:40.000", "7;2;1:40.000;2500000:00:00;16:03:20.000"
    )
    laps = ep.read_analysis(data, date="2024-06-15")
    assert laps["LapStartDate"].isna().tolist() == [False, True]


@pytest.mark.parametrize(
    ("date", "error"),
    [
        ("15/06/2024", ValueError),
        ("", ValueError),
        ("2024-06-15T16:00+02:00", ValueError),
        (pd.Timestamp("2024-06-15", tz="UTC"), ValueError),
        (20240615, TypeError),
        (True, TypeError),
    ],
)
def test_unusable_dates_are_refused(date: Any, error: type[Exception]) -> None:
    with pytest.raises(error, match="date"):
        ep.read_analysis(FIXTURE, date=date)
    session = _session()
    with pytest.raises(error, match="date"):
        session.load(source=FIXTURE, date=date)
    with pytest.raises(DataNotLoadedError):
        _ = session.laps


# -- Session ----------------------------------------------------------------
def test_date_needs_a_source() -> None:
    with pytest.raises(ValueError, match="source"):
        _session().load(date="2024-06-15")


def test_start_and_duration_need_laps() -> None:
    session = _session()
    with pytest.raises(DataNotLoadedError):
        _ = session.start
    with pytest.raises(DataNotLoadedError):
        _ = session.observed_duration


def test_local_file_without_date_still_has_a_duration() -> None:
    session = _session()
    session.load(source=FIXTURE)
    assert session.start is pd.NaT
    assert session.observed_duration == session.laps["Time"].max()


def test_no_lap_has_no_duration() -> None:
    session = _session()
    session.load(source=HEADER.encode())
    assert session.observed_duration is pd.NaT


def test_duration_without_a_clock_is_the_session_time() -> None:
    session = _session()
    session.load(source=b"NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED\n7;1;1:40.000;1:40.000")
    assert session.observed_duration == pd.Timedelta(seconds=100)


@pytest.fixture
def archive(mock_manifests: Any, monkeypatch: pytest.MonkeyPatch) -> dict[Any, Any]:
    """Le Mans 2024 in a synthetic archive: 23 hours, so over midnight."""
    data, truth = _race("2024-06-15 16:00:26.602", {"7": [230.25] * 360, "8": [4e4]})
    folder = "Results/13_2024/04_LE MANS/267_FIA WEC/202406151600_Race"
    mock_manifests([f"{folder}/24_Hour 24/23_Analysis_Race.CSV"], seasons=("13_2024",))
    monkeypatch.setattr("endurancepy.alkamel.client.download", lambda url: data)
    return truth


def test_discovered_session_is_dated(archive: dict[Any, Any]) -> None:
    session = _session()
    session.load()
    assert _dates(session.laps) == archive
    assert session.start == pd.Timestamp("2024-06-15 16:00:26.602")
    assert session.observed_duration == pd.Timedelta(seconds=230.25 * 360)
    scheduled = ep.get_event(2024, "WEC", "Le Mans").get_sessions().iloc[0]
    assert scheduled["StartTime"] == pd.Timestamp("2024-06-15 16:00")
    assert scheduled["Duration"] == pd.Timedelta("24h")


def test_season_sessions_are_dated(archive: dict[Any, Any]) -> None:
    season = ep.get_season(2024, "WEC")
    season.load()
    assert _dates(season.races()[4].laps) == archive


@pytest.mark.parametrize("discovered", [True, False])
def test_dates_survive_the_parsed_cache(
    archive: dict[Any, Any], monkeypatch: pytest.MonkeyPatch, discovered: bool
) -> None:
    first = _session()
    if discovered:
        first.load()
    else:
        first.load(source=FIXTURE, date="2024-06-15")
    monkeypatch.setattr(
        "endurancepy.core.Session._load_via_discovery",
        lambda *args, **kwargs: pytest.fail("not read from the cache"),
    )
    again = _session()
    again.load(weather=False)
    assert again.laps["LapStartDate"].notna().all()
    pd.testing.assert_series_equal(
        pd.DataFrame(again.laps)["LapStartDate"],
        pd.DataFrame(first.laps)["LapStartDate"],
    )
    assert again.start == first.start
    assert again.observed_duration == first.observed_duration


def test_laps_parsed_before_dates_existed_are_not_reused() -> None:
    assert ep.cache.PARSER_VERSION >= 3
