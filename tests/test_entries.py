"""Synthetic compact and wide classifications, including mixed weekends."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.cache import PARSER_VERSION
from endurancepy.exceptions import DataNotLoadedError

RACE = (
    b"POSITION;NUMBER;TEAM;DRIVER_1;DRIVER_2;VEHICLE;TYRES;CLASS;\n"
    b"2;7;B;Alex FAST;;;;GT\n"
    b"1;007;A;Alex FAST;Jo SLOW;Acme One;M;P\n"
)
WIDE = (
    "POS;NUMBER;TEAM;VEHICLE; TIRES;CLASS;DRIVER1_FIRSTNAME;DRIVER1_SECONDNAME;"
    "DRIVER1_LICENSE;DRIVER2_FIRSTNAME;DRIVER2_SECONDNAME;DRIVER2_LICENSE;"
    "DRIVER6_FIRSTNAME;DRIVER6_SECONDNAME;DRIVER6_LICENSE;\n"
    "1;7;B;Beta Two;G;GT;Alex;Fast; silver ;;;;;;\n"
    "2;007;Old;Acme Zero;G;X;Jo;SLOW;g;Test;Reserve;B;Álex;Fast;P\n"
).encode()
LAPS = Path(__file__).parent / "fixtures" / "analysis_sample.csv"


def test_compact_classification(tmp_path):
    path = tmp_path / "race.csv"
    path.write_bytes(RACE)
    cars = ep.entry_metadata(path)
    assert cars.columns.tolist() == [
        "CarNumber",
        "Class",
        "TeamName",
        "Manufacturer",
        "Vehicle",
        "Tyres",
        "Crew",
    ]
    assert cars.iloc[0].tolist() == [
        "007",
        "P",
        "A",
        "Acme",
        "Acme One",
        "M",
        "Alex FAST; Jo SLOW",
    ]
    results = ep.read_classification(RACE)
    assert results.iloc[0]["Vehicle"] == "Acme One"
    assert pd.isna(results.iloc[1]["Tyres"])
    pd.testing.assert_frame_equal(ep.entry_metadata(results), cars)
    drivers = ep.entry_metadata(str(path), level="driver")
    assert drivers.Driver.tolist() == ["Alex FAST", "Jo SLOW", "Alex FAST"]
    assert drivers.Category.isna().all()


def test_wide_six_slots_and_result_slicing():
    results = ep.read_classification(WIDE)
    drivers = ep.entry_metadata(results, level="driver")
    assert drivers.Tyres.tolist() == ["G"] * 4
    assert drivers.Driver.tolist() == [
        "Alex Fast",
        "Jo SLOW",
        "Test Reserve",
        "Álex Fast",
    ]
    assert drivers.Category.tolist() == ["S", "G", "B", "P"]
    subset = ep.entry_metadata(results.pick_classes("X"), level="driver")
    assert subset.Category.tolist() == ["G", "B", "P"]
    merged = ep.entry_metadata(RACE, results.pick_classes("X"), level="driver")
    assert pd.isna(merged.iloc[-1].Category)


def test_categories_feed_driver_pace_with_missing_licences():
    drivers = ep.entry_metadata(
        b"NUMBER;DRIVER1_SECONDNAME;DRIVER1_LICENSE\n7;A;Platinum\n8;B;\n",
        level="driver",
    )
    laps = pd.DataFrame(
        {
            "CarNumber": ["7", "8"] * 10,
            "Driver": ["A", "B"] * 10,
            "Class": ["GT"] * 20,
            "LapTime": [pd.Timedelta(seconds=90)] * 20,
        }
    )
    pace = ep.driver_pace(
        [laps], categories=drivers.set_index("Driver")["Category"].to_dict(), min_laps=5
    )
    assert pace.set_index("Driver")["Category"].to_dict() == {"A": "P", "B": ""}


def test_category_mapping_round_trip():
    source = b"NUMBER;DRIVER1_SECONDNAME;DRIVER1_LICENSE\n7;A;P\n8;B;\n"
    drivers = ep.entry_metadata(source, level="driver")
    categories = drivers.set_index("Driver")["Category"].to_dict()
    pd.testing.assert_frame_equal(
        ep.entry_metadata(source, level="driver", categories=categories), drivers
    )


@pytest.mark.parametrize("missing", [None, pd.NA, np.nan])
def test_missing_overrides_preserve_archive_categories(missing, caplog):
    drivers = ep.entry_metadata(
        WIDE, level="driver", categories={"Jo Slow": missing, "Absent": missing}
    )
    assert drivers.Category.tolist() == ["S", "G", "B", "P"]
    assert not caplog.records


@pytest.mark.parametrize("level", ["car", "driver"])
def test_warn_for_unmatched_keys_only(level, caplog):
    result = ep.entry_metadata(
        b"NUMBER;DRIVER_1\n007;Alex FAST\n",
        level=level,
        overrides={7: {"Class": "GT"}, "007": {"Class": "P"}, "9": {"Tyres": "G"}},
        categories={"Fast Alex": "Gold", "Jo Slow": "P", "Test Reserve": "B"},
    )
    assert result.Class.tolist() == ["P"]
    assert caplog.messages == [
        "Unmatched car numbers in overrides: 7, 9",
        "Unmatched drivers in categories: Jo Slow, Test Reserve",
    ]
    assert all(record.levelname == "WARNING" for record in caplog.records)


def test_plain_results_frame():
    frame = pd.DataFrame(
        {"CarNumber": ["007", 7], "Crew": ["Jo SLOW; ;Álex Fast", "Alex FAST"]}
    )
    original = frame.copy()
    cars = ep.entry_metadata(frame)
    assert cars.CarNumber.tolist() == ["007", "7"]
    assert cars.Vehicle.isna().all()
    drivers = ep.entry_metadata(frame, ep.read_classification(WIDE), level="driver")
    assert drivers.Driver.tolist() == ["Jo SLOW", "Álex Fast", "Alex FAST"]
    assert drivers.Category.tolist() == ["G", "P", "S"]
    pd.testing.assert_frame_equal(frame, original)
    with pytest.raises(ValueError, match="CarNumber"):
        ep.entry_metadata(frame.drop(columns="CarNumber"))


def test_partial_and_empty():
    data = (
        b"NUMBER;DRIVER1_SECONDNAME;DRIVER1_LICENSE;DRIVER3_FIRSTNAME;"
        b"DRIVER3_LICENSE\n7;One;Pro;Two;\n;;S;;\n"
    )
    drivers = ep.entry_metadata(data, level="driver")
    assert drivers.Driver.tolist() == ["One", "Two"]
    assert drivers[["Vehicle", "Tyres", "Category"]].isna().all().all()
    for data in (b"NUMBER;CLASS\n", b"CLASS\nP\n", b"NUMBER\n7\n"):
        empty = ep.entry_metadata(data, level="driver")
        assert empty.empty and empty.columns.equals(drivers.columns)
        assert all(str(t) == "string" for t in empty.dtypes)


def test_combine_sessions_by_car_and_name():
    race = ep.get_session(2024, "WEC", "Spa", "Race")
    race.load(laps=False, results_source=RACE)
    fp = ep.get_session(2024, "WEC", "Spa", "FP1")
    fp.load(laps=False, results_source=WIDE)
    drivers = ep.entry_metadata(race, fp, level="driver")
    assert drivers.CarNumber.tolist() == ["007", "007", "7"]
    assert drivers.Driver.tolist() == ["Alex FAST", "Jo SLOW", "Alex FAST"]
    assert drivers.Category.tolist() == ["P", "G", "S"]
    assert drivers.Vehicle.tolist() == ["Acme One", "Acme One", "Beta Two"]
    assert drivers.Tyres.tolist() == ["M", "M", "G"]
    assert drivers.Class.tolist() == ["P", "P", "GT"]
    pd.testing.assert_frame_equal(
        drivers, ep.entry_metadata(RACE, WIDE, level="driver")
    )


def test_overrides_do_not_change_inputs():
    results = ep.read_classification(RACE)
    cars = {
        "007": {"Vehicle": "New", "Class": "Z", "Manufacturer": "Other"},
        7: {"Tyres": "New Tyre"},
    }
    categories = {"fast alex": "Bronze", "Jo Slow": "s"}
    drivers = ep.entry_metadata(
        results, WIDE, level="driver", overrides=cars, categories=categories
    )
    assert drivers.Category.tolist() == ["B", "S", "B"]
    assert drivers.Vehicle.tolist() == ["New", "New", "Beta Two"]
    assert drivers.Class.tolist() == ["Z", "Z", "GT"]
    assert drivers.Manufacturer.tolist() == ["Other", "Other", "Beta"]
    assert drivers.Tyres.tolist() == ["M", "M", "New Tyre"]
    assert ep.entry_metadata(
        RACE, level="driver", categories=categories
    ).Category.tolist() == ["B", "S", "B"]
    assert ep.entry_metadata(RACE, overrides=cars).iloc[1].Tyres == "New Tyre"
    assert categories["fast alex"] == "Bronze" and cars[7] == {"Tyres": "New Tyre"}
    pd.testing.assert_frame_equal(results, ep.read_classification(RACE))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"level": "other"},
        {"categories": []},
        {"categories": {"Alex": 2}},
        {"categories": {"Alex": [None]}},
        {"categories": {"Alex": "Pro"}},
        {"categories": {"": "G"}},
        {"categories": {7: "G"}},
        {"categories": {"Alex FAST": "G", "Fast Alex": "B"}},
        {"overrides": {"7": {}, 7: {}}},
        {"overrides": []},
        {"overrides": {"7": "Car"}},
        {"overrides": {"7": {"Class": 42}}},
        {"overrides": {"7": {"Driver": "X"}}},
        {"overrides": {"7": {"Tyres": " "}}},
        {"overrides": {True: {"Class": "P"}}},
        {"overrides": {"": {"Class": "P"}}},
    ],
)
def test_bad_arguments(kwargs):
    with pytest.raises(ValueError):
        ep.entry_metadata(RACE, **kwargs)


def test_bad_source():
    with pytest.raises(TypeError):
        ep.entry_metadata(42)
    with pytest.raises(DataNotLoadedError):
        ep.entry_metadata(ep.get_session(2024, "WEC", "Spa", "Race"))


def test_cache_reload_and_replacement(tmp_path, publish, monkeypatch):
    ep.Cache.enable_cache(tmp_path)
    assert PARSER_VERSION >= 4
    fp = ep.get_session(2024, "WEC", "Spa", "FP1")
    publish(LAPS, WIDE, event="03_SPA", session="202405091130_Free Practice 1")
    fp.load()
    monkeypatch.delattr("endurancepy.core.Session._load_via_discovery")
    restored = ep.get_session(2024, "WEC", "Spa", "FP1")
    restored.load()
    pd.testing.assert_frame_equal(
        ep.entry_metadata(restored, level="driver"),
        ep.entry_metadata(WIDE, level="driver"),
    )
    restored.load(laps=False, results_source=RACE)
    assert ep.entry_metadata(restored, level="driver").Category.isna().all()
    restored.load(source=LAPS)
    drivers = ep.entry_metadata(restored, level="driver")
    assert not drivers.empty
    assert drivers[["Category", "Vehicle", "Tyres"]].isna().all().all()


def test_event_downloads_only_relevant_classifications(mock_manifests, monkeypatch):
    folder = "Results/13_2024/01_SPA/"
    mock_manifests(
        [
            folder + path
            for path in [
                "01_WEC/202405011100_Free Practice 1/03_Classification_FP.CSV",
                "01_WEC/202405011200_Qualifying GT/03_Classification_Q.CSV",
                "01_WEC/202405011300_Hyperpole P/03_Classification_HP.CSV",
                "01_WEC/202405011400_Warm Up/03_Classification_Warm.CSV",
                "01_WEC/202405021100_Race/Hour 1/03_Classification_Early.CSV",
                "01_WEC/202405021100_Race/Hour 6/03_Classification_Race.CSV",
                "01_WEC/202405021100_Race/Hour 6/23_Analysis_Race.CSV",
                "02_Cup/202405021100_Race/03_Classification_Cup.CSV",
            ]
        ],
        seasons=("13_2024",),
    )
    calls = []

    def download(url):
        label = url.split("_")[-1]
        calls.append(label)
        return {
            "FP.CSV": WIDE,
            "Q.CSV": b"NUMBER;TEAM\n7;B\n",
            "HP.CSV": b"NUMBER;CLASS\n007;P\n",
            "Race.CSV": RACE,
        }[label]

    monkeypatch.setattr("endurancepy.alkamel.client.download", download)
    event = ep.get_event(2024, "WEC", 1)
    drivers = ep.entry_metadata(event, level="driver")
    assert sorted(calls) == ["FP.CSV", "HP.CSV", "Q.CSV", "Race.CSV"]
    pd.testing.assert_frame_equal(
        drivers, ep.entry_metadata(RACE, WIDE, level="driver")
    )


def test_event_without_race_skips_unusable_classifications(mock_manifests, monkeypatch):
    folder = "Results/13_2024/01_SPA/01_WEC/"
    mock_manifests(
        [
            folder + "202405011100_Free Practice 1/03_Classification_FP.CSV",
            folder + "202405011200_Qualifying/03_Classification_Q.CSV",
            folder + "202405011300_Hyperpole/23_Analysis_HP.CSV",
        ],
        seasons=("13_2024",),
    )
    monkeypatch.setattr(
        "endurancepy.alkamel.client.download",
        lambda url: WIDE if url.endswith("FP.CSV") else b"<html>",
    )
    event = ep.get_event(2024, "WEC", 1)
    pd.testing.assert_frame_equal(ep.entry_metadata(event), ep.entry_metadata(WIDE))
    monkeypatch.setattr("endurancepy.alkamel.client.download", lambda url: b"<html>")
    empty = ep.entry_metadata(event)
    assert empty.empty and all(str(t) == "string" for t in empty.dtypes)
