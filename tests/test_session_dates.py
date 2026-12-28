"""``LapStartDate``, ``Session.start`` and ``Session.observed_duration``."""

from __future__ import annotations

import datetime as dt
import re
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


@pytest.mark.parametrize(
    ("column", "lap"),
    # A wrong session time on lap 1 looks like a red flag just after it.
    [(2, 1), (2, 7), (2, 20), (3, 7), (3, 20), (4, 1), (4, 7), (4, 20)],
)
def test_one_wrong_value_does_not_shift_the_other_laps(lap: int, column: int) -> None:
    data, truth = _race("2024-06-15 16:00", {"7": [100.0] * 20, "8": [101.0] * 3})
    lines = data.decode().splitlines()
    row = lines[lap].split(";")
    row[column] = "03:33:33.000"  # lap time, session time, then time of day
    lines[lap] = ";".join(row)
    session = _session()
    session.load(source="\n".join(lines).encode(), date="2024-06-15")
    dates = _dates(session.laps)
    wrong = {("7", lap)} if column == 2 else set()
    assert {key for key in truth if dates[key] != truth[key]} == wrong
    assert session.start == pd.Timestamp("2024-06-15 16:00")
    assert session.observed_duration == pd.Timedelta(seconds=2000)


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
@pytest.mark.parametrize(
    "arguments",
    [{}, {"source": FIXTURE, "laps": False}, {"source": FIXTURE, "season": "13_2024"}],
)
def test_date_only_applies_to_the_laps_of_a_source(arguments: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="source"):
        _session().load(date="2024-06-15", **arguments)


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


def test_dates_survive_the_parsed_cache(
    archive: dict[Any, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _session()
    first.load()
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


def test_laps_parsed_before_dates_existed_are_not_reused(
    archive: dict[Any, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as older:
        older.setattr("endurancepy.cache.PARSER_VERSION", 2)
        first = _session()
        first.load()
        first.laps["LapStartDate"] = pd.NaT
        first._store()
        reused = _session()
        reused.load()
        assert reused.laps["LapStartDate"].isna().all()
    session = _session()
    session.load()
    assert _dates(session.laps) == archive


def test_undated_snapshot_is_reloaded_as_it_was(
    publish: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Without the time of day, the date of the archive does not give the start.
    publish(re.sub(rb"\d\d:\d\d:\d\d\.\d{3};", b";", FIXTURE.read_bytes()))
    first = _session()
    first.load()
    monkeypatch.delattr("endurancepy.core.Session._load_via_discovery")
    again = _session()
    again.load()
    assert again.laps["LapStartDate"].dtype == "datetime64[ns]"
    assert again.laps["LapStartDate"].isna().all()
    assert again.start is pd.NaT
    assert again.observed_duration == first.observed_duration


@pytest.mark.parametrize("days", [1, 5])
def test_a_local_file_is_dated_but_not_stored(
    monkeypatch: pytest.MonkeyPatch, days: int
) -> None:
    day = dt.date.today() - dt.timedelta(days=days)
    session = _session()
    session.load(source=FIXTURE, date=day)
    assert session.start.date() == day
    monkeypatch.setattr("endurancepy.events._resolve_season", lambda *args: "13_2024")
    searched: list[Any] = []
    monkeypatch.setattr(
        "endurancepy.core.Session._load_via_discovery",
        lambda *args, **kwargs: searched.append(args),
    )
    _session().load(weather=False)
    assert searched


@pytest.mark.parametrize(("limit", "stored"), [("15:30", False), ("16:30", True)])
def test_freshness_uses_the_parsed_start(
    monkeypatch: pytest.MonkeyPatch, publish: Any, limit: str, stored: bool
) -> None:
    # The race starts at 16:00, and the archive announces it at 15:00.
    age = dt.datetime.now() - dt.datetime.fromisoformat(f"2024-06-15 {limit}")
    monkeypatch.setattr("endurancepy.core._SETTLED_AFTER", age)
    publish(_csv(*EARLY_FLAG))
    session = _session()
    session.load()
    assert session.start == pd.Timestamp("2024-06-15 16:00")
    assert _session()._restore() is stored


# -- stoppages of the session clock -----------------------------------------
#: A two-hour red flag on lap 3.
EARLY_FLAG = (
    "7;1;1:40.000;1:40.000;16:01:40.000",
    "7;2;1:40.000;3:20.000;16:03:20.000",
    "7;3;2:01:40.000;5:00.000;18:05:00.000",
    "7;4;1:40.000;6:40.000;18:06:40.000",
    "7;5;1:40.000;8:20.000;18:08:20.000",
)


def _load(*rows: str, date: str | None = "2024-06-15") -> Session:
    session = _session()
    session.load(source=_csv(*rows), date=date)
    return session


@pytest.mark.parametrize("count", [3, 4, 5])
def test_early_red_flag_does_not_move_the_start(count: int) -> None:
    session = _load(*EARLY_FLAG[:count])
    assert session.start == pd.Timestamp("2024-06-15 16:00")
    starts = ["16:00", "16:01:40", "16:03:20", "18:05", "18:06:40"][:count]
    assert session.laps["LapStartDate"].tolist() == [
        pd.Timestamp(f"2024-06-15 {time}") for time in starts
    ]
    real = pd.Timedelta("2:05:00") + (count - 3) * pd.Timedelta("1min40s")
    assert session.observed_duration == real


@pytest.mark.parametrize("real_first_lap", [True, False])
def test_red_flag_after_four_crossings(real_first_lap: bool) -> None:
    """Six cars end lap 1 after the restart, timed on either clock."""
    rows = []
    for car in range(1, 11):
        for lap in range(1, 6):
            elapsed = 100 * lap + car
            late = 7200 if lap > 1 or car > 4 else 0
            lap_time = 100 + (car if lap == 1 else 0)
            if late and (lap == 1 and real_first_lap or lap == 2 and car <= 4):
                lap_time += 7200
            clock = _clock(16 * 3600 + elapsed + late)
            rows.append(f"{car};{lap};{_clock(lap_time)};{_clock(elapsed)};{clock}")
    session = _load(*rows)
    assert session.start == pd.Timestamp("2024-06-15 16:00")
    assert session.observed_duration == pd.Timedelta(seconds=7200 + 510)
    crossings = session.laps["LapStartDate"] + session.laps["LapTime"]
    hours = (crossings - pd.Timestamp("2024-06-15")).dt.total_seconds() / 3600
    assert hours.to_numpy() == pytest.approx(session.laps["Hour"].to_numpy())


def test_stoppage_hidden_by_missing_laps() -> None:
    rows = [*EARLY_FLAG[:2], *EARLY_FLAG[3:]]
    rows += [row.replace("7;", "8;", 1) for row in EARLY_FLAG]
    dates = _dates(_load(*rows).laps)
    assert dates["7", 4] == dates["8", 4] == pd.Timestamp("2024-06-15 18:05")


@pytest.mark.parametrize("clock", ["%H:%M:%S.%f", "%H:%M"])
def test_single_crossing_after_a_stoppage_shown_by_others(clock: str) -> None:
    cars = {"7": [130.0] * 5 + [7300.0, 140.0], "8": [131.0] * 5 + [7295.0, 160.0]}
    data, truth = _race("2024-05-11 13:01:04", cars, stop=(700, 7000), clock=clock)
    lines = data.decode().splitlines()
    alone = "\n".join([*lines[:8], lines[-1]])  # car 8 only has its last lap
    session = _session()
    session.load(source=alone.encode(), date="2024-05-11")
    error = _dates(session.laps)["8", 7] - truth["8", 7]
    assert abs(error) < pd.Timedelta("1min" if clock == "%H:%M" else "1ms")
    late = session.observed_duration - pd.Timedelta(seconds=655 + 7295 + 160)
    assert abs(late) < pd.Timedelta("1min" if clock == "%H:%M" else "1ms")


def test_missing_clock_before_a_set_back() -> None:
    # Car 8 has no time of day on its last crossing before the flag. In session
    # time it comes after the first crossing of the restart.
    session = _load(
        "7;1;5:00.000;5:00.000;16:05:00.000",
        "7;2;2:00:10.000;4:20.000;18:05:10.000",
        "7;3;1:27.000;5:47.000;18:06:37.000",
        "8;1;3:00.000;3:00.000;16:03:00.000",
        "8;2;3:27.000;6:27.000;",
    )
    assert session.observed_duration == pd.Timedelta("2:06:37")


def test_absurd_elapsed_time_after_a_stoppage() -> None:
    session = _load(*EARLY_FLAG[:4], "7;5;1:40.000;2562047:00:00;18:08:20.000")
    assert session.start == pd.Timestamp("2024-06-15 16:00")
    assert session.observed_duration == pd.Timedelta("2:06:40")
    assert session.laps["LapStartDate"].isna().tolist() == [False] * 4 + [True]


def test_start_does_not_need_lap_times(
    publish: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = ("7;1;;1:40.000;16:01:40.000", "7;2;;3:20.000;16:03:20.000")
    publish(_csv(*rows))
    session = _session()
    session.load()
    monkeypatch.delattr("endurancepy.core.Session._load_via_discovery")
    assert session.start == pd.Timestamp("2024-06-15 16:00")
    assert session.laps["LapStartDate"].isna().all()
    again = _session()
    again.load()
    assert again.start == session.start


# -- resolution of the time of day ------------------------------------------
def test_minute_clock_through_a_red_flag() -> None:
    cars = {"7": [97.313] * 9 + [7300.4] + [97.313] * 30, "8": [101.77] * 8}
    data, truth = _race("2013-04-13 14:59:17", cars, stop=(880, 7212.9), clock="%H:%M")
    session = _session()
    session.load(source=data, date="2013-04-13")
    dates = _dates(session.laps)
    late = pd.Series([dates[key] - truth[key] for key in truth])
    assert late.nunique() == 1 and abs(late[0]) < pd.Timedelta("1min")
    assert session.observed_duration == pd.Timedelta(seconds=97.313 * 39 + 7300.4)


@pytest.mark.parametrize("lap", [1, 2, 9])
def test_wrong_value_in_a_minute_clock(lap: int) -> None:
    data, truth = _race("2013-04-13 14:59:17", {"7": [97.313] * 30}, clock="%H:%M")
    right = ep.read_analysis(data, date="2013-04-13")
    lines = data.decode().splitlines()
    lines[lap] = lines[lap].rsplit(";", 1)[0] + ";15:59"
    wrong = ep.read_analysis("\n".join(lines).encode(), date="2013-04-13")
    assert _dates(wrong) == _dates(right)


def test_wrong_values_that_agree_by_chance() -> None:
    data, truth = _race("2013-04-13 14:59:17", {"7": [97.313] * 30}, clock="%H:%M")
    lines = data.decode().splitlines()
    for lap, hour in ((5, "09:30"), (12, "09:42")):
        lines[lap] = lines[lap].rsplit(";", 1)[0] + f";{hour}"
    session = _session()
    session.load(source="\n".join(lines).encode(), date="2013-04-13")
    assert abs(session.start - truth["7", 1]) < pd.Timedelta("1min")
    assert session.observed_duration == pd.Timedelta(seconds=97.313 * 30)


def test_clock_jitter_with_an_early_wrong_value() -> None:
    rows = [
        f"7;{n};1:40.000;{_clock(100 * n)};{_clock(57600 + 100 * n + n % 3 / 10)}"
        for n in range(1, 21)
    ]
    rows[1] = "7;2;1:40.000;3:20.000;17:44:44.000"
    session = _load(*rows)
    late = session.start - pd.Timestamp("2024-06-15 16:00")
    assert pd.Timedelta(0) <= late < pd.Timedelta("1s")
    assert session.observed_duration == pd.Timedelta(seconds=2000)


def test_precise_clock_on_whole_minutes_is_not_a_minute_clock() -> None:
    # The session clock lost 30 s: a minute clock would hide it.
    session = _load(
        "7;1;1:00.000;1:00.000;16:01:00.000",
        "7;2;1:00.000;2:00.000;16:02:00.000",
        "7;3;2:00.000;3:30.000;16:04:00.000",
        "7;4;1:00.000;4:30.000;16:05:00.000",
        "8;4;;4:30.000;16:05:00.000",
    )
    assert session.observed_duration == pd.Timedelta("5min")


def test_hour_of_the_files_up_to_2015() -> None:
    laps = ep.read_analysis(
        _csv("7;1;1:40.000;1:40.000;12:01", "7;2;1:40.000;3:20.000;0:03")
    )
    assert laps["Hour"].tolist() == pytest.approx([12 + 1 / 60, 3 / 60])


@pytest.mark.parametrize(
    "hour",
    ["99:01:40", "25:05:00", "12:60", "12:05:61", "43200", "1:30.5", "-1:00"],
)
def test_impossible_time_of_day_is_missing(hour: str) -> None:
    laps = _load(*EARLY_FLAG[:1], f"7;2;1:40.000;3:20.000;{hour}").laps
    assert laps["Hour"].isna().tolist() == [False, True]
    assert laps["LapStartDate"].isna().tolist() == [False, True]


# -- midnight ---------------------------------------------------------------
@pytest.mark.parametrize("start", ["2024-06-15 00:00:26.602", "2024-06-14 23:59:58"])
def test_explicit_midnight_is_a_time(start: str) -> None:
    data, truth = _race(start, {"7": [100.0] * 3})
    assert _dates(ep.read_analysis(data, date="2024-06-15 00:00")) == truth


@pytest.mark.parametrize("date", [dt.datetime(2024, 6, 15), pd.Timestamp("2024-06-15")])
def test_datetime_at_midnight_is_ambiguous(date: dt.datetime) -> None:
    # pandas has no plain date: this is more often a day than a midnight start.
    with pytest.raises(ValueError, match=r"\.date\(\).*2024-06-15 00:00"):
        ep.read_analysis(FIXTURE, date=date)
    with pytest.raises(ValueError, match=r"\.date\(\)"):
        _session().load(source=FIXTURE, date=date)
    assert ep.read_analysis(FIXTURE, date=date.date())["LapStartDate"].notna().all()


@pytest.mark.parametrize("start", ["2018-06-16 00:00:26.602", "2018-06-15 23:59:58"])
def test_archive_session_scheduled_at_midnight(
    mock_manifests: Any, monkeypatch: pytest.MonkeyPatch, start: str
) -> None:
    data, truth = _race(start, {"7": [100.0] * 3})
    folder = "Results/13_2024/04_LE MANS/267_FIA WEC/201806160000_Race"
    mock_manifests([f"{folder}/23_Analysis_Race.CSV"], seasons=("13_2024",))
    monkeypatch.setattr("endurancepy.alkamel.client.download", lambda url: data)
    session = _session()
    session.load()
    assert _dates(session.laps) == truth
