"""Session lifecycle, discovery and classification edge cases."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.alkamel import client
from endurancepy.core import Session
from endurancepy.exceptions import DataNotLoadedError, SessionNotAvailableError
from endurancepy.results import from_laps
from endurancepy.track_status import from_laps as timeline

DATA = Path(__file__).parent / "fixtures"
LAPS = DATA / "analysis_sample.csv"
WEATHER = DATA / "weather_sample.csv"
#: The folder of the invented archive that holds the session of these tests.
ARCHIVE = {
    "season": "08_2018-2019",
    "event": "01_SPA",
    "session": "201805051330_Race",
}
OFFICIAL = (
    b"POSITION;NUMBER;CLASS;STATUS;LAPS\n"
    b"1;007;GT;Classified;10\n;7;GT;Retired;1\n;8;GT;DNS;0"
)
BASE = "Results/08_2018-2019/{}/267_FIA WEC/"


@pytest.fixture
def session(tmp_path: Path) -> Session:
    ep.Cache.enable_cache(tmp_path)
    return ep.get_session(2018, "WEC", 1, "Race")


def test_unloaded_and_classification_only(session: Session) -> None:
    for attr in ("laps", "results", "weather_data", "track_status", "cars"):
        with pytest.raises(DataNotLoadedError):
            getattr(session, attr)
    session.load(laps=False, results_source=OFFICIAL)
    assert session.cars == ["007", "7", "8"]
    assert session.get_car("007").Position == 1
    assert session.get_car(7).Status == "Retired"
    assert session.get_car("8").Laps == 0
    with pytest.raises(DataNotLoadedError):
        _ = session.laps


def test_mutable_tables_and_repeat_load(session: Session, publish: Any) -> None:
    publish(LAPS, OFFICIAL, WEATHER, **ARCHIVE)
    session.load()
    for attr in ("laps", "results", "weather_data", "track_status"):
        table = getattr(session, attr)
        table["Custom"] = 1
        assert getattr(session, attr) is table
        assert "Custom" in getattr(session, attr)
    session.load()
    assert session.cars == ["007", "7", "8"]
    assert len(session.weather_data) == 3
    reused = ep.get_session(2018, "WEC", 1, "Race")
    reused.load()
    assert len(reused.laps) == 11
    assert "Custom" not in reused.laps


def test_cached_frame_cannot_share_mutable_data(
    session: Session, monkeypatch: pytest.MonkeyPatch, publish: Any
) -> None:
    cache: dict[str, pd.DataFrame] = {}

    def save(key: str, df: pd.DataFrame) -> Path:
        cache[key] = df
        return Path(key)

    monkeypatch.setattr(ep.Cache, "save_dataframe", save)
    monkeypatch.setattr(ep.Cache, "load_dataframe", cache.get)
    publish(LAPS, **ARCHIVE)
    session.load()
    session.laps.loc[0, "LapNumber"] = 777
    reused = ep.get_session(2018, "WEC", 1, "Race")
    reused.load()
    assert reused.laps.loc[0, "LapNumber"] == 1
    reused.laps.loc[0, "LapNumber"] = 888
    assert cache[session._cache_key()].loc[0, "LapNumber"] == 1


def test_failed_reload_does_not_replace_data_or_cache(
    session: Session, publish: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    publish(LAPS, OFFICIAL, **ARCHIVE)
    session.load(weather=False)
    monkeypatch.delattr("endurancepy.core.Session._load_via_discovery")
    replacement = b"\n".join(LAPS.read_bytes().splitlines()[:3])
    with pytest.raises(FileNotFoundError):
        session.load(
            source=replacement,
            weather_source=WEATHER,
            results_source=DATA / "absent.csv",
        )
    assert len(session.laps) == 11
    assert session.cars == ["007", "7", "8"]
    with pytest.raises(DataNotLoadedError):
        _ = session.weather_data
    reused = ep.get_session(2018, "WEC", 1, "Race")
    reused.load(weather=False)
    assert len(reused.laps) == 11


def test_replace_laps_and_partial_weather(session: Session) -> None:
    session.load(source=LAPS, weather_source=WEATHER, results_source=OFFICIAL)
    assert len(session.track_status) == 3
    session.load(source=b"\n".join(LAPS.read_bytes().splitlines()[:3]))
    assert session.cars == ["7"]
    assert len(session.track_status) == 1
    with pytest.raises(DataNotLoadedError):
        _ = session.weather_data
    session.load(laps=False, weather_source=WEATHER)
    assert len(session.laps) == 2 and len(session.weather_data) == 3


def test_explicit_source_overrides_event_default(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session.default_season = "08_2018-2019"
    monkeypatch.setattr(client, "download_json", lambda *a, **k: pytest.fail("network"))
    session.load(source=LAPS)
    assert len(session.laps) == 11


def test_discovery_uses_round_and_drops_stale_data(
    session: Session,
    mock_manifests: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session.load(source=LAPS, weather_source=WEATHER)
    assert not session.track_status.empty
    mock_manifests(
        [
            BASE.format(folder) + "201901011000_Race/Classification.CSV"
            for folder in ("01_LE MANS", "10_SPA")
        ]
    )
    calls = []

    def download(url: str) -> bytes:
        calls.append(url)
        return OFFICIAL

    monkeypatch.setattr(client, "download", download)
    session.load(season="08_2018-2019")
    assert len(calls) == 1 and "01_LE" in calls[0]
    assert session.cars == ["007", "7", "8"]
    for attr in ("laps", "weather_data", "track_status"):
        with pytest.raises(DataNotLoadedError):
            getattr(session, attr)
    with pytest.raises(SessionNotAvailableError):
        ep.get_session(2018, "WEC", 99, "Race").load(season="08_2018-2019")


def test_no_race_cannot_fall_back_to_practice(
    session: Session,
    mock_manifests: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_manifests(
        [BASE.format("01_SPA") + "201901011000_Free Practice 1/Analysis.CSV"]
    )
    monkeypatch.setattr(client, "download", lambda url: LAPS.read_bytes())
    with pytest.raises(SessionNotAvailableError):
        session.load(season="08_2018-2019")


def test_cross_year_event_uses_local_start_dates(mock_manifests: Any) -> None:
    mock_manifests(
        [
            BASE.format("01_SPA") + "201812311000_Practice/Analysis.CSV",
            BASE.format("01_SPA") + "201901011400_Race/Hour 24/Analysis.CSV",
        ]
    )
    schedule = ep.get_event_schedule(2018, "WEC")
    race = schedule.get_event_by_round(1)
    sessions = race.get_sessions()
    assert sessions.StartTime.dt.tz is None
    assert sessions.Duration.iloc[-1] == pd.Timedelta(hours=24)
    assert race.get_dates() == (dt.date(2018, 12, 31), dt.date(2019, 1, 1))
    with pytest.raises(SessionNotAvailableError):
        schedule.get_event_by_name("  ")


def test_lap_estimates_cannot_identify_retirements() -> None:
    laps = ep.read_analysis(LAPS).iloc[:6].copy()
    laps["CarNumber"] = ["007", "7", "8", "9", "10", "7"]
    laps["LapNumber"] = [301, 301, 300, 10, 0, float("nan")]
    laps["Time"] = pd.to_timedelta([86400, 86401, 86402, 3600, 0, 1], unit="s")
    laps["Class"] = ["GT", "gt", "P", pd.NA, "GT", "GT"]
    table = from_laps(laps)
    assert table.CarNumber.tolist() == ["007", "7", "8", "9"]
    assert table.Time.iloc[1] == pd.Timedelta(seconds=86401)
    assert table.PositionInClass.tolist()[:3] == [1, 2, 1]
    assert pd.isna(table.ClassifiedPositionInClass.iloc[-1])
    assert table.Status.isna().all()
    for col in ("CarNumber", "LapNumber"):
        partial = laps.copy()
        partial[col] = None
        pd.testing.assert_frame_equal(from_laps(partial), from_laps(laps.iloc[:0]))


def test_flag_aliases_and_simultaneous_observations() -> None:
    laps = ep.read_analysis(LAPS).iloc[:9].copy()
    laps["Time"] = pd.to_timedelta([3, 1, 2, 4, 5, 6, 6, 7, None], unit="s")
    laps[["LapTime", "Hour"]] = None  # they would contradict these times
    laps["TrackStatus"] = [" ", "gf", "GF", "C60", "CODE60", "RF", "SC", "SC", "FF"]
    flags = timeline(laps)
    assert flags.Status.tolist() == ["GreenFlag", "Code60", "RedFlag", "SafetyCar"]
    assert flags.Time.dt.total_seconds().tolist() == [1, 4, 6, 6]


def test_cache_key_distinguishes_event_names() -> None:
    names = ["A/B", "A-B", "A_B", "A B", r"A\B", ".."]
    keys = [ep.get_session(2018, "WEC", name, "Race")._cache_key() for name in names]
    assert len(set(keys)) == len(keys)
    assert all("\\" not in key and ".." not in key.split("/") for key in keys)


def test_no_misleading_lookup_for_blank_names(
    session: Session, mock_manifests: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    mock_manifests([BASE.format("01_SPA") + "201901011000_Race/Analysis.CSV"])
    monkeypatch.setattr(client, "download", lambda url: LAPS.read_bytes())
    for event, name in ((" ", "Race"), ("Spa", " ")):
        with pytest.raises(SessionNotAvailableError):
            ep.get_session(session.year, "WEC", event, name).load(season="08_2018-2019")


def test_unknown_final_time_never_borrows_a_previous_crossing() -> None:
    laps = ep.read_analysis(LAPS)
    laps.loc[7, "Time"] = pd.NaT
    table = from_laps(laps)
    assert table.CarNumber.tolist() == ["7", "8", "83"]
    assert pd.isna(table.Time.iloc[1])


TIMING = (
    b"NUMBER;LAP_NUMBER;LAP_TIME;LAP_IMPROVEMENT;CLASS\n"
    b"007;4;91.100;2;P\n007;6;90.900;0;P\n8;9;91.200;2;P\n9;8;92.000;0;GT"
)


@pytest.mark.parametrize(
    "name", ["Free Practice 1", "FP2", "Qualifying P", "Q", "Hyperpole 2"]
)
def test_timed_session_best_valid_time_and_gap(name: str) -> None:
    session = ep.get_session(2025, "WEC", 1, name)
    laps = ep.read_analysis(TIMING, session=session)
    original = laps.copy()
    table = from_laps(laps)
    assert table.session is session
    assert table.CarNumber.tolist() == ["007", "8", "9"]
    assert table.PositionInClass.tolist() == [1, 2, pd.NA]  # car 9: no valid lap
    assert table.BestLapTime.iloc[0] == pd.Timedelta(milliseconds=91100)
    assert table.BestLapTime.iloc[1] - table.BestLapTime.iloc[0] == pd.Timedelta(
        milliseconds=100
    )
    assert pd.isna(table.BestLapTime.iloc[2])
    assert laps.pick_fastest().LapNumber == 4
    assert laps.pick_fastest(only_by_time=True).LapNumber == 6
    pd.testing.assert_frame_equal(laps, original)


def test_race_best_marker_does_not_change_distance_order(session: Session) -> None:
    laps = ep.read_analysis(TIMING)
    table = from_laps(laps, session=session)
    assert table.CarNumber.tolist() == ["8", "9", "007"]
    assert table.BestLapTime.iloc[-1] == pd.Timedelta(milliseconds=91100)
    laps["IsPersonalBest"] = pd.NA
    for unmarked in (laps, laps.drop(columns="IsPersonalBest")):
        assert unmarked.pick_fastest().LapNumber == 6
        assert from_laps(unmarked).BestLapTime.iloc[-1] == pd.Timedelta(
            milliseconds=90900
        )


@pytest.mark.parametrize(
    "partial", [b"NUMBER;LAP_TIME\n007;90", b"LAP_NUMBER;LAP_TIME\n1;90"]
)
def test_partial_analysis_with_no_rankable_lap(partial: bytes) -> None:
    assert from_laps(ep.read_analysis(partial)).empty


def test_no_time_has_no_qualifying_rank(session: Session) -> None:
    session.name = "Qualifying"
    laps = ep.read_analysis(TIMING, session=session)
    laps.loc[laps.CarNumber == "007", "LapTime"] = pd.NaT
    table = from_laps(laps)
    assert table.CarNumber.tolist() == ["8", "007", "9"]  # neither has a best lap
    assert pd.isna(table.Position.iloc[-1])
    assert pd.isna(table.PositionInClass.iloc[-1])
    assert pd.isna(table.ClassifiedPosition.iloc[-1])
