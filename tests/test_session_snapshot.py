"""A repeated ``Session.load()`` must give the same session as the first one."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.core import Session
from endurancepy.exceptions import DataNotLoadedError, SessionNotAvailableError

_DATA = Path(__file__).parent / "fixtures"
_FILES = {
    "23_Analysis_Race.CSV": _DATA / "analysis_sample.csv",
    "26_Weather_Race.CSV": _DATA / "weather_sample.csv",
    "05_Classification_Race.CSV": _DATA / "classification_race_sample.csv",
}
_TABLES = ("laps", "results", "weather_data")


class Portal:
    """A synthetic archive that counts downloads and can go offline."""

    def __init__(self, mock_manifests: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        self._install = mock_manifests
        self._monkeypatch = monkeypatch
        self.calls: list[str] = []
        monkeypatch.setattr("endurancepy.alkamel.client.download", self._download)

    def _download(self, url: str) -> bytes:
        self.calls.append(url)
        return _FILES[url.rsplit("/", 1)[1]].read_bytes()

    def publish(
        self,
        *files: str,
        start: str = "202406151500",
        seasons: tuple[str, ...] = ("13_2024",),
    ) -> None:
        folder = f"04_LE MANS/267_FIA WEC/{start}_Race"
        self._install(
            [f"Results/{s}/{folder}/{f}" for s in seasons for f in files or _FILES],
            seasons=seasons,
        )

    def close(self) -> None:
        def unavailable(*args: object, **kwargs: object) -> None:
            raise SessionNotAvailableError("Public archive unavailable")

        self._monkeypatch.setattr(
            "endurancepy.alkamel.client.download_json", unavailable
        )


@pytest.fixture
def portal(
    mock_manifests: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Portal:
    ep.Cache.enable_cache(tmp_path)
    archive = Portal(mock_manifests, monkeypatch)
    archive.publish()
    return archive


def _session(year: int = 2024) -> Session:
    return ep.get_session(year, "WEC", "Le Mans", "Race")


def test_second_load_restores_every_table_without_network(portal: Portal) -> None:
    first = _session()
    first.load()
    portal.close()
    again = _session()
    again.load()
    assert len(portal.calls) == 3
    for name in _TABLES:
        table = getattr(again, name)
        assert type(table) is type(getattr(first, name))
        pd.testing.assert_frame_equal(
            pd.DataFrame(table), pd.DataFrame(getattr(first, name))
        )
    assert again.results.session is again
    assert again.results["Status"].notna().all()  # official, not estimated


def test_reexport_cached_session_offline(portal: Portal, tmp_path: Path) -> None:
    first = _session()
    first.load()
    portal.close()
    restored = _session()
    restored.load()
    for fmt in ("csv", "parquet"):
        folder = tmp_path / fmt
        ep.export(restored, folder, format=fmt)
        for name in ("laps", "results"):
            table = ep.read_export(folder / f"{name}.{fmt}")
            pd.testing.assert_frame_equal(table, pd.DataFrame(getattr(first, name)))
    assert len(portal.calls) == 3


def test_event_session_uses_its_own_season_from_the_cache(portal: Portal) -> None:
    portal.publish(start="201906151500", seasons=("08_2018-2019", "09_2019-2020"))
    events = [
        ep.get_event(2019, "WEC", "Le Mans", season=season)
        for season in ("08_2018-2019", "09_2019-2020")
    ]
    for event in events:
        event.get_race().load()
    assert ["08_2018" in url for url in portal.calls] == [True] * 3 + [False] * 3
    portal.close()
    again = events[1].get_race()
    again.load()
    assert len(portal.calls) == 6 and len(again.weather_data) == 3


@pytest.mark.parametrize("same_object", [True, False])
def test_weather_left_out_at_first_is_fetched_later(
    portal: Portal, same_object: bool
) -> None:
    first = _session()
    first.load(weather=False)
    with pytest.raises(DataNotLoadedError):
        _ = first.weather_data
    second = first if same_object else _session()
    second.load()
    assert len(second.weather_data) == 3
    portal.close()
    third = _session()
    third.load()
    assert len(third.weather_data) == 3


def test_missing_weather_file_is_not_searched_again(portal: Portal) -> None:
    portal.publish("23_Analysis_Race.CSV")
    _session().load()
    portal.close()
    again = _session()
    again.load()
    assert len(again.laps) == 11 and len(portal.calls) == 1
    with pytest.raises(DataNotLoadedError):
        _ = again.weather_data


def test_cached_laps_survive_an_unavailable_archive(
    portal: Portal, caplog: pytest.LogCaptureFixture
) -> None:
    _session().load(weather=False)
    portal.close()
    again = _session()
    again.load()
    assert len(again.laps) == 11
    assert "weather" in caplog.text


@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize("weather", [True, False])
def test_local_files_do_not_replace_the_real_session(
    portal: Portal, tmp_path: Path, weather: bool, first: bool
) -> None:
    lines = _FILES["23_Analysis_Race.CSV"].read_bytes().splitlines()
    local = _session()
    if first:
        _session().load()
    local.load(source=b"\n".join(lines[:3]), weather=weather)
    assert len(local.laps) == 2
    assert local.results["Status"].isna().all()
    with pytest.raises(DataNotLoadedError):
        _ = local.weather_data
    local.load()  # the same object keeps its files
    assert len(local.laps) == 2
    assert any(tmp_path.rglob("*.parquet")) is first
    if first:
        portal.close()
    again = _session()
    again.load()
    assert len(again.laps) == 11 and again.results["Status"].notna().all()
    assert len(again.weather_data) == 3


def test_local_weather_does_not_reach_a_new_session(portal: Portal) -> None:
    lines = _FILES["26_Weather_Race.CSV"].read_bytes().splitlines()
    local = _session()
    local.load(laps=False, weather_source=b"\n".join(lines[:2]))
    local.load(weather=False)
    assert len(local.weather_data) == 1  # this session keeps it
    again = _session()
    again.load()
    assert len(again.weather_data) == 3


def test_partial_local_files_do_not_replace_the_real_session(portal: Portal) -> None:
    _session().load()
    portal.close()
    lines = _FILES["05_Classification_Race.CSV"].read_bytes().splitlines()
    local = _session()
    local.load(results_source=b"\n".join(lines[:2]))
    assert len(local.laps) == 11 and len(local.results) == 1
    again = _session()
    again.load()
    assert len(again.results) > 1


def test_local_files_stored_by_an_older_version_are_not_reused(portal: Portal) -> None:
    lines = _FILES["23_Analysis_Race.CSV"].read_bytes().splitlines()
    local = _session()
    local.load(source=b"\n".join(lines[:3]))
    local._store()
    again = _session()
    again.load()
    assert len(again.laps) == 11


def test_interrupted_snapshot_is_not_reused(
    portal: Portal, monkeypatch: pytest.MonkeyPatch
) -> None:
    _session().load()
    save = ep.Cache.save_dataframe
    with monkeypatch.context() as patch:
        patch.setattr(
            ep.Cache,
            "save_dataframe",
            lambda key, df: save(key, df) if key.endswith("laps") else None,
        )
        _session().load(season="13_2024")
    before = len(portal.calls)
    _session().load()
    assert len(portal.calls) == before + 3


@pytest.mark.parametrize(("age", "stored"), [(1, False), (2, False), (4, True)])
def test_recent_session_is_not_frozen(portal: Portal, age: int, stored: bool) -> None:
    start = dt.datetime.now() - dt.timedelta(days=age)
    portal.publish(start=f"{start:%Y%m%d%H%M}")
    _session().load()
    _session().load()
    assert len(portal.calls) == (3 if stored else 6)


def test_another_season_does_not_answer_for_the_year(portal: Portal) -> None:
    # 2019 belongs to two seasons; a plain load() means the one starting in 2019.
    portal.publish(start="201906151500", seasons=("08_2018-2019", "09_2019-2020"))
    _session(2019).load(season="08_2018-2019")
    _session(2019).load()
    assert "08_2018-2019" in portal.calls[0]
    assert "09_2019-2020" in portal.calls[-1]


def test_classification_only_load_finds_the_archive(portal: Portal) -> None:
    session = _session()
    session.load(laps=False, weather=False)
    assert len(portal.calls) == 1
    assert session.results["Status"].notna().all()
    with pytest.raises(DataNotLoadedError):
        _ = session.laps
    session.load(laps=False, weather=False)
    assert len(portal.calls) == 1
    session.load()
    assert len(session.laps) == 11


def test_published_results_are_told_from_estimated_ones(portal: Portal) -> None:
    analysis = _FILES["23_Analysis_Race.CSV"]
    official = _FILES["05_Classification_Race.CSV"]
    session = _session()
    assert not session._results_published
    session.load()
    assert session._results_published

    # New laps drop the classification; reading an estimate does not publish it.
    session.load(source=analysis)
    assert not session._results_published
    assert session.results["Status"].isna().all()
    assert not session._results_published

    # A session without a classification, then a partial reload.
    again = _session()
    again.load(source=analysis)
    assert not again.results.empty and not again._results_published
    again.load(laps=False, weather_source=_FILES["26_Weather_Race.CSV"])
    assert not again._results_published
    again.load(laps=False, results_source=official)
    assert again._results_published
    again.load(laps=False, weather_source=_FILES["26_Weather_Race.CSV"])
    assert again._results_published
    with pytest.raises(FileNotFoundError):
        again.load(source=analysis.with_name("absent.csv"))
    assert again._results_published


def test_restore_missing_class_rank_from_pandas_2(portal: Portal) -> None:
    first = _session()
    first.load()
    key = first._cache_key("results")
    legacy = ep.Cache.load_dataframe(key)
    assert legacy is not None
    legacy.loc[0, "Class"] = pd.NA
    legacy.loc[0, "PositionInClass"] = -(2**63)
    legacy.loc[0, "ClassifiedPositionInClass"] = str(-(2**63))
    assert ep.Cache.save_dataframe(key, legacy) is not None
    portal.close()
    again = _session()
    again.load()
    assert pd.isna(again.results.loc[0, "PositionInClass"])
    assert pd.isna(again.results.loc[0, "ClassifiedPositionInClass"])
    assert again.results.loc[0, "Position"] == 1
    assert again.results.loc[1, "PositionInClass"] == 2
    pd.testing.assert_frame_equal(ep.Cache.load_dataframe(key), legacy)


def test_restored_results_are_published(portal: Portal) -> None:
    _session().load()
    portal.close()
    again = _session()
    again.load()
    assert again._results_published
    alone = _session()
    alone.load(laps=False, results_source=_FILES["05_Classification_Race.CSV"])
    assert alone._results_published


def test_a_session_saved_by_an_older_version_has_no_published_results() -> None:
    state = {k: v for k, v in vars(_session()).items() if k != "_results_published"}
    old = Session.__new__(Session)
    old.__dict__.update(state)
    assert old._results_published is False
