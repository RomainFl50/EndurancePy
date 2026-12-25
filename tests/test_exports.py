"""Lossless file interchange on synthetic data only."""

from __future__ import annotations

import csv
from pathlib import Path

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy import exports

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(params=["csv", "parquet"])
def path(tmp_path, request):
    return tmp_path / f"séance.{request.param}"


def _sample(kind):
    floats = [0.12345678901234568, -1.2e-30, 0.0, None]
    values = {
        "float64": floats,
        "Float64": floats,
        "int64": [1, 0, 2**53 + 1, 42],
        "Int64": [1, -3, 2**53 + 1, None],
        "boolean": [False, True, False, None],
        "string": ["007", "7", "", None],
        "datetime64[ns]": [
            pd.Timestamp("2024-06-15 01:02:03.123456789"),
            pd.Timestamp("2024-06-16"),
            pd.Timestamp(1),
            None,
        ],
        "timedelta64[ns]": [
            pd.Timedelta(-1),
            pd.Timedelta("26h") + pd.Timedelta(1),
            pd.Timedelta.min,
            None,
        ],
    }
    return pd.DataFrame(
        {
            name: pd.Series(values[dtype], dtype=dtype)
            for name, dtype in exports._SCHEMAS[kind].items()
        }
    )


@pytest.mark.parametrize("kind", exports._SCHEMAS)
@pytest.mark.parametrize("empty", [False, True])
def test_round_trip(kind, empty, path):
    frame = _sample(kind).iloc[:, ::-1]
    if empty:
        frame = frame.iloc[:0]
    frame.attrs["ignored"] = object()
    ep.export(frame, path)
    restored = ep.read_export(path)
    pd.testing.assert_frame_equal(restored, frame, check_exact=True)
    assert not restored.attrs


def test_registry_matches_public_tables(tmp_path, mock_manifests):
    session = ep.get_session(2024, "WEC", "Test", "Race")
    session.load(
        source=FIXTURES / "analysis_sample.csv",
        weather_source=FIXTURES / "weather_sample.csv",
    )
    mock_manifests([])
    order = ep.qualifying_order({"Qualifying": session.results})
    tables = {
        "laps": session.laps,
        "results": session.results,
        "weather": session.weather_data,
        "track_status": session.track_status,
        "pit_stops": ep.pit_stops(session),
        "stint_summary": ep.stint_summary(session),
        "driver_summary": ep.driver_summary(session),
        "lead_changes": ep.lead_changes(session),
        "battles": ep.battles(session),
        "time_lost": ep.time_lost(session),
        "track_intervals": ep.track_intervals(session),
        "pit_stop_cost": ep.pit_stop_cost(session),
        "undercuts": ep.undercuts(session),
        "day_night_pace": ep.day_night_pace(session),
        "best_worst_stints": ep.best_worst_stints(session),
        "driver_pace": ep.driver_pace([session], min_laps=1),
        "manufacturer_pace": ep.manufacturer_pace(session),
        "manufacturer_summary": ep.manufacturer_pace(session, by_round=False),
        "qualifying_order": order,
        "entry_cars": ep.entry_metadata(session),
        "entry_drivers": ep.entry_metadata(session, level="driver"),
        "season_results": ep.get_season(2018, "WEC").results(),
        "season_form": ep.season_form([session]),
        "season_form_crew": ep.season_form([session], by="Crew"),
        "season_form_manufacturer": ep.season_form([session], by="Manufacturer"),
        "qualifying_vs_race": ep.qualifying_vs_race([session], [order]),
    }
    assert tables.keys() == exports._SCHEMAS.keys()
    for kind, table in tables.items():
        path = tmp_path / (kind + ".csv")
        ep.export(table, path, kind=kind)
        pd.testing.assert_frame_equal(
            ep.read_export(path),
            pd.DataFrame(table).reset_index(drop=True),
            check_exact=True,
        )


def test_filtered_laps_and_csv_text(path):
    laps = ep.read_analysis(FIXTURES / "analysis_sample.csv")
    names = [
        "NA",
        "",
        None,
        r"\N",
        r"\\N",
        'É,"A"\r\nB',
        "=1+1",
        " +2",
        "-3",
        "@x",
        "\tTEST",
        "NULL",
    ]
    subset = laps.iloc[[0, 2] * (len(names) // 2)].copy()
    subset["Driver"] = pd.array(names, dtype="string")
    ep.export(subset, str(path), kind="laps")
    result = ep.read_export(str(path), kind="laps")
    assert type(result) is pd.DataFrame
    pd.testing.assert_frame_equal(
        result, pd.DataFrame(subset).reset_index(drop=True), check_exact=True
    )
    if path.suffix == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            drivers = [row["Driver"] for row in csv.DictReader(stream)]
        assert drivers[0] == "NA"
        assert all(value.startswith("\\") for value in drivers[6:11])


def test_categories_survive_filter_and_second_export(path):
    results = ep.read_classification(
        b"POS;NUMBER;TEAM;DRIVER1_FIRSTNAME;DRIVER1_SECONDNAME;DRIVER1_LICENSE;\n"
        b"1;7;B;One;Fast;S;\n2;007;A;Two;Fast;P;\n"
    )
    filtered = results.iloc[[1]]
    # Selecting the entry list columns still leaves classification metadata.
    with pytest.raises(ValueError, match="schema"):
        ep.export(filtered[list(exports._SCHEMAS["entry_cars"])], path)
    ep.export(filtered, path)
    restored = ep.read_export(path)
    pd.testing.assert_frame_equal(
        restored, pd.DataFrame(filtered).reset_index(drop=True)
    )
    expected = {"007": results._categories["007"]}
    assert restored.attrs["driver_categories"] == expected
    ep.export(restored, path, overwrite=True)
    assert ep.read_export(path).attrs["driver_categories"] == expected
    assert "DriverCategories" not in results


def test_session(path):
    session = ep.get_session(2024, "WEC", "Test", "Race")
    session.load(
        source=FIXTURES / "analysis_sample.csv",
        weather_source=FIXTURES / "weather_sample.csv",
    )
    folder = path.with_suffix("")
    ep.export(session, folder, format=path.suffix[1:])
    for kind, table in [
        ("laps", session.laps),
        ("results", session.results),
        ("weather", session.weather_data),
        ("track_status", session.track_status),
    ]:
        restored = ep.read_export(folder / (kind + path.suffix))
        pd.testing.assert_frame_equal(restored, pd.DataFrame(table), check_exact=True)
    notice = (folder / "NOTICE.txt").read_text(encoding="utf-8")
    for phrase in [
        ep.__version__,
        "Al Kamel Systems",
        "personal and research",
        "redistribute",
        "unofficial",
    ]:
        assert phrase in notice
    with pytest.raises(FileExistsError):
        ep.export(session, folder, format=path.suffix[1:])
    ep.export(session, folder, format=path.suffix[1:], overwrite=True)


def test_unloaded_then_results_only(tmp_path):
    folder = tmp_path / "session"
    session = ep.get_session(2024, "WEC", "Test", "Race")
    with pytest.raises(ValueError, match="no .*tables"):
        ep.export(session, folder)
    assert not folder.exists()
    session.load(
        laps=False,
        weather=False,
        results_source=FIXTURES / "classification_race_sample.csv",
    )
    ep.export(session, folder)
    assert {p.name for p in folder.iterdir()} == {"NOTICE.txt", "results.csv"}


def test_refuse_incomplete_ambiguous_or_unknown_tables(path, monkeypatch):
    laps = _sample("laps")
    for table in [
        laps.drop(columns="Deleted"),
        laps.assign(Custom=1),
        laps.assign(Stint=pd.array([1, 2, 3, None], dtype="Int64")),
        laps[["Position", "Stint"]],
        laps[["Time", "Time"]],
        ep.Standings({"R1": [10]}),
    ]:
        with pytest.raises(ValueError, match="schema"):
            ep.export(table, path)
    with pytest.raises(ValueError, match="schema"):
        ep.export(laps, path, kind="results")
    with pytest.raises(ValueError, match="kind"):
        ep.export(laps, path, kind="unknown")
    assert not path.exists()
    monkeypatch.setitem(exports._SCHEMAS, "other", exports._SCHEMAS["laps"])
    with pytest.raises(ValueError, match="kind"):
        ep.export(laps, path)
    ep.export(laps, path, kind="laps")
    with pytest.raises(ValueError, match="kind"):
        ep.read_export(path)
    pd.testing.assert_frame_equal(ep.read_export(path, kind="laps"), laps)


def test_write_failure_leaves_original_intact(path, monkeypatch):
    path.write_bytes(b"original")
    frame = _sample("weather")
    with pytest.raises(FileExistsError):
        ep.export(frame, path)
    with pytest.raises(TypeError, match="overwrite"):
        ep.export(frame, path, overwrite="False")

    def broken(table, target):
        target.write_bytes(b"partial")
        raise OSError("disk full")

    monkeypatch.setattr(exports, "_write_table", broken)
    with pytest.raises(OSError, match="disk full"):
        ep.export(frame, path, overwrite=True)
    assert path.read_bytes() == b"original"
    assert list(path.parent.iterdir()) == [path]


def test_bad_files(tmp_path):
    with pytest.raises(ValueError, match="csv.*parquet"):
        ep.export(_sample("laps"), tmp_path / "laps.xlsx")
    with pytest.raises(ValueError, match="csv.*parquet"):
        ep.export(ep.get_session(2024, "WEC", "Test", "Race"), tmp_path, format="xls")
    path = tmp_path / "laps.csv"
    path.write_text("Position,Stint\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="schema"):
        ep.read_export(path, kind="laps")
    parquet = tmp_path / "weather.parquet"
    _sample("weather").astype({"Rainfall": "Int64"}).to_parquet(parquet)
    with pytest.raises(ValueError, match="schema"):
        ep.read_export(parquet)


def test_session_stages_all_tables_before_publishing(tmp_path, monkeypatch):
    session = ep.get_session(2024, "WEC", "Test", "Race")
    session.load(source=FIXTURES / "analysis_sample.csv")
    original = tmp_path / "laps.csv"
    original.write_bytes(b"earlier export")
    write = exports._write_table

    def broken(table, target):
        if target.name == "results.csv":
            raise OSError("disk full")
        write(table, target)

    monkeypatch.setattr(exports, "_write_table", broken)
    with pytest.raises(OSError, match="disk full"):
        ep.export(session, tmp_path, overwrite=True)
    assert original.read_bytes() == b"earlier export"
    assert list(tmp_path.iterdir()) == [original]
