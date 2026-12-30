"""Lossless file interchange on synthetic data only."""

from __future__ import annotations

import csv
import os
import shutil
import stat
from codecs import BOM_UTF8
from pathlib import Path

import pandas as pd
import pytest

import endurancepy as ep
import reference
from endurancepy import exports
from endurancepy._types import restore_parquet_strings
from endurancepy.core import SessionResults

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


def test_registry_matches_public_tables(path, mock_manifests, monkeypatch):
    session = ep.get_session(2024, "WEC", "Test", "Race")
    session.load(
        source=FIXTURES / "analysis_sample.csv",
        weather_source=FIXTURES / "weather_sample.csv",
    )
    mock_manifests(
        ["Results/13_2024/01_TEST/267_FIA WEC/202405041330_Race/01_Classification.CSV"],
        seasons=("13_2024",),
    )
    monkeypatch.setattr(
        "endurancepy.alkamel.client.download",
        lambda url: (FIXTURES / "classification_race_sample.csv").read_bytes(),
    )
    season = ep.get_season(2024, "WEC")
    season.load(laps=False)
    race = reference.synthetic_race(10)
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
        "battles": ep.battles(race),
        "time_lost": ep.time_lost(session),
        "track_intervals": ep.track_intervals(session),
        "pit_stop_cost": ep.pit_stop_cost(session),
        "undercuts": ep.undercuts(race),
        "day_night_pace": ep.day_night_pace(session),
        "best_worst_stints": ep.best_worst_stints(race),
        "driver_pace": ep.driver_pace([session], min_laps=1),
        "manufacturer_pace": ep.manufacturer_pace(session),
        "manufacturer_summary": ep.manufacturer_pace(session, by_round=False),
        "qualifying_order": order,
        "entry_cars": ep.entry_metadata(session),
        "entry_drivers": ep.entry_metadata(session, level="driver"),
        "season_results": season.results(),
        "season_form": ep.season_form([session]),
        "season_form_crew": ep.season_form([session], by="Crew"),
        "season_form_manufacturer": ep.season_form([session], by="Manufacturer"),
        "qualifying_vs_race": ep.qualifying_vs_race([session], [order]),
    }
    assert tables.keys() == exports._SCHEMAS.keys()
    for kind, table in tables.items():
        assert not table.empty, kind
        target = path.with_stem(kind)
        ep.export(table, target, kind=kind)
        pd.testing.assert_frame_equal(
            ep.read_export(target),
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
        assert path.read_bytes().startswith(BOM_UTF8)
        with path.open(encoding="utf-8-sig", newline="") as stream:
            drivers = [row["Driver"] for row in csv.DictReader(stream)]
        assert drivers[:5] == ["NA", r"\E", "", r"\\N", r"\\\N"]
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
    for source in [restored, SessionResults(restored)]:
        assert ep.entry_metadata(source, level="driver").Category.tolist() == ["P"]
        ep.export(source, path, overwrite=True)
        assert ep.read_export(path).attrs["driver_categories"] == expected
    assert "DriverCategories" not in results


def test_session(path):
    session = ep.get_session(2024, "WEC", "Test", "Race")
    session.load(
        source=FIXTURES / "analysis_sample.csv",
        weather_source=FIXTURES / "weather_sample.csv",
    )
    folder = path.with_suffix("")
    assert ep.export(session, str(folder), format=path.suffix[1:]) == folder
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
        laps.drop(columns="Hour"),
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

    def broken(table, target):
        assert target.parent.parent == path.parent
        assert target.parent != path.parent
        target.write_bytes(b"partial")
        raise OSError("disk full")

    monkeypatch.setattr(exports, "_write_table", broken)
    with pytest.raises(FileExistsError):
        ep.export(frame, path)
    with pytest.raises(TypeError, match="overwrite"):
        ep.export(frame, path, overwrite="False")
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


def test_csv_display_and_pandas_recipe(tmp_path):
    laps = _sample("laps")
    laps["LapTime"] = pd.Series(
        [
            pd.Timedelta("112.345s"),
            pd.Timedelta(-1),
            pd.Timedelta("29h") + pd.Timedelta(1200),
            None,
        ],
        dtype="timedelta64[ns]",
    )
    laps["Driver"] = pd.array(["NA", "", r"\E", None], dtype="string")
    path = tmp_path / "car.csv"
    assert ep.export(laps, str(path)) == path
    raw = pd.read_csv(path, dtype="string", keep_default_na=False)
    assert raw.CarNumber.tolist() == ["007", "7", r"\E", ""]
    assert raw.Driver.tolist() == ["NA", r"\E", r"\\E", ""]
    assert raw.LapTime.tolist() == [
        "0:01:52.345",
        "-0:00:00.000000001",
        "29:00:00.0000012",
        "",
    ]
    assert raw.SpeedST.iloc[1].startswith("-")
    assert raw.iloc[-1].eq("").all()
    pd.testing.assert_frame_equal(laps, ep.read_export(path), check_exact=True)


def test_one_column_blank_rows(tmp_path, monkeypatch):
    monkeypatch.setitem(exports._SCHEMAS, "single", {"Driver": "string"})
    frame = pd.DataFrame({"Driver": pd.array([None, "", None], dtype="string")})
    path = tmp_path / "one.csv"
    ep.export(frame, path)
    assert path.read_text(encoding="utf-8-sig").splitlines() == [
        "Driver",
        '""',
        r"\E",
        '""',
    ]
    pd.testing.assert_frame_equal(frame, ep.read_export(path))


@pytest.mark.parametrize("storage", ["python", "pyarrow"])
def test_nullable_string_storage(path, storage):
    frame = _sample("results").astype({"Crew": pd.StringDtype(storage=storage)})
    ep.export(frame, path)
    frame["Crew"] = frame["Crew"].astype("string")
    pd.testing.assert_frame_equal(ep.read_export(path), frame)


def test_restore_inferred_strings_leaves_other_types_alone():
    values = ["007", "", None]
    inferred = pd.Series(values)
    if not isinstance(inferred.dtype, pd.StringDtype):
        if not hasattr(getattr(pd.options, "future", None), "infer_string"):
            pytest.skip("pandas has no optional string inference")
        with pd.option_context("future.infer_string", True):
            inferred = pd.Series(values)
    frame = pd.DataFrame(
        {
            "text": inferred,
            "number": [1, 2, 3],
            "object": pd.Series(values, dtype=object),
        }
    )
    expected = frame.copy()
    expected["text"] = pd.Series(values, dtype="string")
    restore_parquet_strings(frame)
    pd.testing.assert_frame_equal(frame, expected)


def test_parquet_nullable_text_from_other_storage(tmp_path):
    path = tmp_path / "results.parquet"
    with pd.option_context("mode.string_storage", "python"):
        frame = _sample("results")
        frame["TeamName"] = pd.Series(pd.NA, index=frame.index, dtype="string")
        frame.to_parquet(path, index=False)
    original = path.read_bytes()
    with pd.option_context("mode.string_storage", "pyarrow"):
        restored = ep.read_export(path)
        assert restored["CarNumber"].tolist()[:3] == ["007", "7", ""]
        assert restored["CarNumber"].iloc[3] is pd.NA
        assert restored["TeamName"].eq("team").isna().all()
        assert pd.get_option("mode.string_storage") == "pyarrow"
    assert path.read_bytes() == original


def test_parquet_rejects_numeric_car_numbers(tmp_path):
    path = tmp_path / "results.parquet"
    _sample("results").assign(CarNumber=[1, 2, 3, 4]).to_parquet(path, index=False)
    with pytest.raises(ValueError, match="Expected schema dtype string for CarNumber"):
        ep.read_export(path)


@pytest.mark.parametrize("bad", ['["P"]', '{"x":1}', "not JSON", "null"])
def test_bad_categories(path, bad):
    frame = _sample("results")
    frame["DriverCategories"] = pd.array([bad, None, None, None], dtype="string")
    exports._write_table(frame, path)
    with pytest.raises(ValueError, match="DriverCategories.*text"):
        ep.read_export(path)


def test_schema_diagnostics(path):
    frame = _sample("laps").rename(columns={"Driver": "Name"})
    with pytest.raises(ValueError, match="laps.*Driver.*Name"):
        ep.export(frame, path)
    if path.suffix == ".csv":
        path.write_text("Time;Status;Message\n", encoding="utf-8")
        with pytest.raises(ValueError, match="separator"):
            ep.read_export(path)


@pytest.mark.parametrize(
    ("cell", "error"),
    [
        ("0:99:00.123", "Time"),
        ("?", "Rainfall"),
        ("false", "Rainfall"),
        ("1..0", "AirTemp"),
        ("short", "WindDirection"),
        ("long", "9"),
    ],
)
def test_bad_csv_row(tmp_path, cell, error):
    path = tmp_path / "weather.csv"
    row = [""] * 8
    if cell == "short":
        row.pop()
    elif cell == "long":
        row.append("")
    else:
        row[list(exports._SCHEMAS["weather"]).index(error)] = cell
    path.write_text(
        ",".join(exports._SCHEMAS["weather"]) + "\n" + ",".join(row) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=rf"weather.csv.*line 2.*column.*{error}"):
        ep.read_export(path)


def test_truncated_csv(tmp_path):
    path = tmp_path / "weather.csv"
    path.write_text(
        ",".join(exports._SCHEMAS["weather"]) + "\n,,,,,,,18", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="weather.csv.*line 2.*truncated"):
        ep.read_export(path)


def test_session_arguments_and_second_format(path):
    session = ep.get_session(2024, "WEC", "Test", "Race")
    session.load(source=FIXTURES / "analysis_sample.csv")
    with pytest.raises(ValueError, match="directory"):
        ep.export(session, path)
    folder = path.with_suffix("")
    with pytest.raises(TypeError, match="format"):
        ep.export(session, folder, format=1)
    ep.export(session, folder)
    with pytest.raises(FileExistsError, match="NOTICE"):
        ep.export(session, folder, format="parquet")
    assert not list(folder.glob("*.parquet"))
    ep.export(session, folder, format="parquet", overwrite=True)
    notice = (folder / "NOTICE.txt").read_text(encoding="utf-8")
    assert "latest" in notice.lower() and "laps.parquet" in notice
    assert "laps.csv" not in notice
    assert not list(folder.glob("*.csv"))


def _loaded(**sources):
    session = ep.get_session(2024, "WEC", "Test", "Race")
    session.load(source=FIXTURES / "analysis_sample.csv", **sources)
    return session


def test_a_second_export_removes_the_tables_it_does_not_have(tmp_path, caplog):
    ep.export(_loaded(weather_source=FIXTURES / "weather_sample.csv"), tmp_path)
    assert (tmp_path / "weather.csv").exists()
    ep.export(_loaded(), tmp_path, overwrite=True)
    assert {p.name for p in tmp_path.iterdir()} == {
        *("laps.csv", "results.csv", "track_status.csv", "NOTICE.txt")
    }
    assert not caplog.records


def test_a_second_export_keeps_the_files_of_the_user(tmp_path, caplog):
    session = _loaded()
    ep.export(session, tmp_path)
    changed = tmp_path / "results.csv"
    with changed.open("a", encoding="utf-8") as stream:
        stream.write("mine")
    os.utime(changed, ns=(0, 0))  # its date says nothing
    # Same names as tables, but no export wrote them.
    unlisted = [tmp_path / name for name in ("weather.csv", "notes.csv", "laps.txt")]
    for file in unlisted:
        file.write_text("mine", encoding="utf-8")
    ep.export(session, tmp_path, format="parquet", overwrite=True)

    assert changed.read_text(encoding="utf-8").endswith("mine")
    assert all(file.read_text(encoding="utf-8") == "mine" for file in unlisted)
    assert not (tmp_path / "laps.csv").exists()
    [record] = caplog.records
    assert "results.csv, weather.csv" in record.getMessage()


@pytest.mark.parametrize(
    "notice",
    [
        None,
        b"\xff\xfe",
        b"EndurancePy 0.8.1\nTables in the latest export: laps.csv\n",
        b"0" * 64 + b"  laps.csv\n",
    ],
    ids=["none", "unreadable", "0.8.1", "other digest"],
)
def test_nothing_is_removed_without_its_digest(tmp_path, notice):
    mine = tmp_path / "laps.csv"
    mine.write_text("mine", encoding="utf-8")
    if notice is not None:
        (tmp_path / "NOTICE.txt").write_bytes(notice)
    ep.export(_loaded(), tmp_path, format="parquet", overwrite=True)
    assert mine.read_text(encoding="utf-8") == "mine"


def test_a_read_only_table_stays(tmp_path):
    session = _loaded()
    ep.export(session, tmp_path)
    table = tmp_path / "laps.csv"
    table.chmod(0o444)
    if os.access(table, os.W_OK):
        pytest.skip("this user can write any file")
    ep.export(session, tmp_path, format="parquet", overwrite=True)
    assert table.exists()
    assert not list(tmp_path.glob(".endurancepy-*"))
    table.chmod(0o666)


def _contents(folder):
    return {file.name: file.read_bytes() for file in folder.iterdir()}


@pytest.mark.parametrize("moved", [False, True])
@pytest.mark.parametrize("error", [PermissionError, KeyboardInterrupt])
def test_a_removal_that_stops_undoes_the_export(tmp_path, monkeypatch, moved, error):
    session = _loaded()
    ep.export(session, tmp_path)
    with (tmp_path / "results.csv").open("a", encoding="utf-8") as stream:
        stream.write("mine")
    before = _contents(tmp_path)
    replace = Path.replace

    def stop(source, target):
        if source == tmp_path / "track_status.csv":
            if moved:
                replace(source, target)
            raise error("stopped")
        return replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", stop)
        with pytest.raises(error, match="stopped"):
            ep.export(session, tmp_path, format="parquet", overwrite=True)
    assert _contents(tmp_path) == before

    # The next one still knows what the user changed.
    ep.export(session, tmp_path, format="parquet", overwrite=True)
    assert (tmp_path / "results.csv").read_bytes() == before["results.csv"]


def _interrupt_moves(patch, stops):
    """Ctrl+C before (step 2n) or after (step 2n + 1) the n-th move of a file."""
    replace, steps = Path.replace, iter(range(1000))

    def move(source, target):
        if next(steps) in stops:
            raise KeyboardInterrupt
        result = replace(source, target)
        if next(steps) in stops:
            raise KeyboardInterrupt
        return result

    patch.setattr(Path, "replace", move)
    return steps


@pytest.mark.parametrize("format", ["csv", "parquet"])
def test_an_interruption_never_loses_a_file(tmp_path, monkeypatch, caplog, format):
    session = _loaded()

    def run(folder, stops):
        ep.export(session, folder)
        (folder / "laps.csv").write_bytes(b"mine")
        before = _contents(folder)
        caplog.clear()
        with monkeypatch.context() as patch:
            steps = _interrupt_moves(patch, stops)
            if stops:
                with pytest.raises(KeyboardInterrupt):
                    ep.export(session, folder, format=format, overwrite=True)
            else:
                ep.export(session, folder, format=format, overwrite=True)
        return before, next(steps)

    _, total = run(tmp_path / "whole", set())
    assert total >= 8
    for first in range(total):
        folder = tmp_path / str(first)
        before, used = run(folder, {first})
        assert _contents(folder) == before
        # Then a second Ctrl+C, while the files are put back.
        for second in range(first + 1, used):
            folder = tmp_path / f"{first}-{second}"
            before, _ = run(folder, {first, second})
            left = {
                path.name.removesuffix(".bak"): path.read_bytes()
                for path in folder.rglob("*.bak")
            }
            now = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
            for name, content in before.items():
                assert content in (now.get(name), left.get(name))
            assert bool(left) == ("The previous files (.bak) are in" in caplog.text)


@pytest.mark.parametrize("links", [True, False])
@pytest.mark.parametrize("after", [False, True])
@pytest.mark.parametrize("name", ["laps.csv", "NOTICE.txt"])
def test_an_interrupted_first_export_leaves_nothing(
    tmp_path, monkeypatch, name, after, links
):
    session = _loaded()
    windows = os.name == "nt"
    publish = Path.rename if windows else exports._link_or_copy

    def stop(source, target):
        if target.name != name:
            return publish(source, target)
        if after:
            publish(source, target)
        raise KeyboardInterrupt

    def no_links(target, source):
        raise OSError("no hard links")

    with monkeypatch.context() as patch:
        if windows:
            patch.setattr(Path, "rename", stop)
        else:
            patch.setattr(exports, "_link_or_copy", stop)
        if not links:
            patch.setattr(Path, "hardlink_to", no_links)
        with pytest.raises(KeyboardInterrupt):
            ep.export(session, tmp_path / "race")
    assert not list((tmp_path / "race").iterdir())
    ep.export(session, tmp_path / "race")


def test_an_interrupted_first_table_leaves_nothing(tmp_path, monkeypatch):
    windows = os.name == "nt"
    publish = Path.rename if windows else exports._link_or_copy

    def stop(source, target):
        publish(source, target)
        raise KeyboardInterrupt

    owner, attribute = (Path, "rename") if windows else (exports, "_link_or_copy")
    monkeypatch.setattr(owner, attribute, stop)
    with pytest.raises(KeyboardInterrupt):
        ep.export(_sample("laps"), tmp_path / "laps.csv")
    assert not list(tmp_path.iterdir())


def test_a_backup_stays_when_its_folder_cannot_be_listed(tmp_path, monkeypatch):
    session = _loaded()
    ep.export(session, tmp_path)
    (tmp_path / "laps.csv").write_bytes(b"mine")
    replace = Path.replace

    def fail(source, target):
        if source == tmp_path / "results.csv" or source.name == "laps.csv.bak":
            raise PermissionError("locked")
        return replace(source, target)

    def unreadable(path):
        raise PermissionError("busy")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail)
        patch.setattr(os, "listdir", unreadable)
        patch.setattr(os, "scandir", unreadable)
        with pytest.raises(OSError, match=r"laps\.csv\.bak"):
            ep.export(session, tmp_path, overwrite=True)
    assert [p.read_bytes() for p in tmp_path.rglob("laps.csv.bak")] == [b"mine"]


def test_what_cannot_be_replaced_stops_the_export(tmp_path):
    session = _loaded()
    ep.export(session, tmp_path)
    (tmp_path / "laps.csv").write_bytes(b"mine")
    notice = tmp_path / "NOTICE.txt"
    notice.unlink()
    notice.mkdir()
    (notice / "mine.txt").write_bytes(b"mine")
    with pytest.raises(IsADirectoryError):
        ep.export(session, tmp_path, overwrite=True)
    assert (notice / "mine.txt").read_bytes() == b"mine"
    assert (tmp_path / "laps.csv").read_bytes() == b"mine"

    shutil.rmtree(notice)
    if os.name == "nt":  # elsewhere a read-only file can be replaced
        table = tmp_path / "results.csv"
        table.chmod(stat.S_IREAD)
        with pytest.raises(PermissionError, match="read-only"):
            ep.export(session, tmp_path, overwrite=True)
        table.chmod(stat.S_IWRITE | stat.S_IREAD)
        assert (tmp_path / "laps.csv").read_bytes() == b"mine"


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions and links")
def test_a_rollback_keeps_permissions_and_links(tmp_path):
    session = _loaded()
    ep.export(session, tmp_path)
    private, link = tmp_path / "laps.csv", tmp_path / "results.csv"
    private.chmod(0o600)
    link.unlink()
    link.symlink_to("missing.csv")
    (tmp_path / "NOTICE.txt").unlink()
    (tmp_path / "NOTICE.txt").mkdir()
    with pytest.raises(IsADirectoryError):
        ep.export(session, tmp_path, overwrite=True)
    assert stat.S_IMODE(private.stat().st_mode) == 0o600
    assert os.readlink(link) == "missing.csv"


def test_only_an_overwrite_reads_the_previous_tables(tmp_path, monkeypatch):
    session = _loaded()
    ep.export(session, tmp_path)
    read = []
    digest = exports._digest
    monkeypatch.setattr(
        exports, "_digest", lambda path: read.append(path.name) or digest(path)
    )
    with pytest.raises(FileExistsError):
        ep.export(session, tmp_path, format="parquet")
    assert not read

    # Without its digest, a table is not read either.
    (tmp_path / "NOTICE.txt").write_text("EndurancePy 0.8.1", encoding="utf-8")
    ep.export(session, tmp_path, format="parquet", overwrite=True)
    assert not [name for name in read if name.endswith(".csv")]
    assert (tmp_path / "laps.csv").exists()


@pytest.mark.skipif(os.name == "nt", reason="links need a privilege")
@pytest.mark.parametrize("absolute", [False, True])
def test_a_link_is_never_removed(tmp_path, absolute):
    session = _loaded()
    ep.export(session, tmp_path)
    link, table = tmp_path / "laps.csv", tmp_path / "mine"
    link.rename(table)
    link.symlink_to(table if absolute else table.name)
    ep.export(session, tmp_path, format="parquet", overwrite=True)
    assert link.is_symlink()
    assert table.exists()


@pytest.mark.skipif(os.name == "nt", reason="links need a privilege")
def test_a_broken_link_is_an_existing_file(tmp_path):
    notice = tmp_path / "NOTICE.txt"
    notice.symlink_to("missing")
    with pytest.raises(FileExistsError):
        ep.export(_loaded(), tmp_path)
    assert _names(tmp_path) == ["NOTICE.txt"]
    assert notice.is_symlink()


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions and links")
def test_a_link_to_a_forbidden_folder_does_not_stop_an_export(tmp_path):
    private, folder = tmp_path / "private", tmp_path / "race"
    private.mkdir()
    folder.mkdir()
    (folder / "weather.csv").symlink_to(private / "weather.csv")
    private.chmod(0)
    try:
        ep.export(_loaded(), folder, overwrite=True)
    finally:
        private.chmod(0o700)
    assert (folder / "laps.csv").exists()


def _names(folder):
    return sorted(path.name for path in folder.iterdir())


def test_an_interruption_leaves_one_whole_table(tmp_path, monkeypatch):
    table = _sample("laps")
    path = ep.export(table, tmp_path / "laps.csv")
    new = path.read_bytes()
    for stop, content in ((0, b"mine"), (1, new)):
        path.write_bytes(b"mine")
        with monkeypatch.context() as patch:
            _interrupt_moves(patch, {stop})
            with pytest.raises(KeyboardInterrupt):
                ep.export(table, path, overwrite=True)
        assert _contents(tmp_path) == {"laps.csv": content}


@pytest.mark.parametrize("folder", [False, True])
def test_a_table_changed_during_the_export_is_put_back(tmp_path, monkeypatch, folder):
    session = _loaded()
    ep.export(session, tmp_path)
    write = exports._write_table
    table = tmp_path / "laps.csv"

    def edited(frame, target):
        write(frame, target)
        if table.is_file():
            table.unlink()
            if folder:
                table.mkdir()
            mine = table / "mine.txt" if folder else table
            mine.write_text("mine", encoding="utf-8")

    monkeypatch.setattr(exports, "_write_table", edited)
    with pytest.raises(OSError, match="changed during the export"):
        ep.export(session, tmp_path, format="parquet", overwrite=True)
    mine = table / "mine.txt" if folder else table
    assert mine.read_text(encoding="utf-8") == "mine"
    assert not list(tmp_path.glob("*.parquet"))


def test_a_new_file_is_not_replaced_by_the_old_table(tmp_path, monkeypatch):
    session = _loaded()
    ep.export(session, tmp_path)
    old = (tmp_path / "laps.csv").read_bytes()
    replace = Path.replace

    def stop(source, target):
        replace(source, target)
        if source.parent == tmp_path and source.suffix == ".csv":
            source.write_text("new", encoding="utf-8")
            raise PermissionError("stopped")

    monkeypatch.setattr(Path, "replace", stop)
    monkeypatch.setattr(exports, "_SESSION_TABLES", ("laps",))
    with pytest.raises(OSError, match="laps.csv.bak"):
        ep.export(session, tmp_path, format="parquet", overwrite=True)
    assert (tmp_path / "laps.csv").read_text(encoding="utf-8") == "new"
    assert [file.read_bytes() for file in tmp_path.rglob("laps.csv.bak")] == [old]


#: As 0.8.1 wrote them, on purpose not taken from the code under test.
_COLUMNS_OF_0_8_1 = {
    "Compound": "string",
    "TyreLife": "float64",
    "FreshTyre": "boolean",
    "SpeedI1": "float64",
    "SpeedI2": "float64",
    "SpeedFL": "float64",
    "Deleted": "boolean",
    "DeletedReason": "string",
    "Generated": "boolean",
}


@pytest.mark.parametrize("kind", [None, "laps"])
def test_laps_exported_by_an_older_version(path, kind, monkeypatch):
    laps = _sample("laps")
    old = laps.assign(
        **{
            name: pd.Series(None, index=laps.index, dtype=dtype)
            for name, dtype in _COLUMNS_OF_0_8_1.items()
        }
    )
    old["Generated"] = old["Generated"].fillna(False)  # never missing, always False
    exports._write_table(old, path)
    restored = ep.read_export(path, kind=kind)
    pd.testing.assert_frame_equal(restored, laps, check_exact=True)
    ep.export(restored, path, overwrite=True)

    # A user can have filled a column: it is not lost.
    old["Compound"] = pd.array(["Soft", None, None, None], dtype="string")
    exports._write_table(old, path)
    assert list(ep.read_export(path)) == [*laps, "Compound"]
    old["Generated"] = pd.array([True, False, False, False], dtype="boolean")
    exports._write_table(old, path)
    assert list(ep.read_export(path)) == [*laps, "Compound", "Generated"]
    with pytest.raises(ValueError, match="schema"):
        ep.read_export(path, kind="results")


def test_a_repeated_old_column_is_refused(tmp_path):
    old = [*exports.LAPS_COLUMNS, *_COLUMNS_OF_0_8_1]
    file = tmp_path / "laps.csv"
    file.write_text(",".join([*old, "Compound"]) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        ep.read_export(file)


def test_concurrent_writer_wins(path, monkeypatch):
    write = exports._write_table

    def concurrent(table, target):
        write(table, target)
        path.write_bytes(b"winner")

    monkeypatch.setattr(exports, "_write_table", concurrent)
    with pytest.raises(FileExistsError):
        ep.export(_sample("weather"), path)
    assert path.read_bytes() == b"winner"


def test_copy_fallback(path, monkeypatch):
    def unsupported(*args, **kwargs):
        raise OSError("no hard links")

    def interrupted(source, dest):
        dest.write(b"partial")
        raise OSError("full")

    monkeypatch.setattr(Path, "hardlink_to", unsupported)
    staged = path.with_name("staged")
    staged.write_bytes(b"complete")
    exports._link_or_copy(staged, path)
    with pytest.raises(FileExistsError):
        exports._link_or_copy(staged, path)
    assert path.read_bytes() == b"complete"
    path.unlink()
    monkeypatch.setattr(shutil, "copyfileobj", interrupted)
    with pytest.raises(OSError, match="full"):
        exports._link_or_copy(staged, path)
    assert not path.exists()


@pytest.mark.parametrize("restore_fails", [False, True])
def test_session_rollback(tmp_path, monkeypatch, restore_fails):
    session = ep.get_session(2024, "WEC", "Test", "Race")
    session.load(source=FIXTURES / "analysis_sample.csv")
    original = tmp_path / "laps.csv"
    original.write_bytes(b"old")
    locked = tmp_path / "track_status.csv"
    locked.write_bytes(b"locked")
    replace = Path.replace

    def fail(source, target, *args, **kwargs):
        if source == locked:
            assert original.read_bytes() != b"old"
            assert (tmp_path / "results.csv").exists()
            raise PermissionError("open in Excel")
        if (
            restore_fails
            and Path(target) == original
            and Path(source).name == "laps.csv.bak"
        ):
            raise PermissionError("restore failed")
        return replace(source, target, *args, **kwargs)

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError, match="laps.csv.bak" if restore_fails else "Excel"):
        ep.export(session, tmp_path, overwrite=True)
    assert not (tmp_path / "results.csv").exists()
    assert locked.read_bytes() == b"locked"
    if restore_fails:
        assert [p.read_bytes() for p in tmp_path.rglob("laps.csv.bak")] == [b"old"]
    else:
        assert original.read_bytes() == b"old"
        assert set(tmp_path.iterdir()) == {original, locked}


@pytest.mark.parametrize(
    "date", ["05/06/2024 14:00", "now", "12:30", "2024-06-15 14:00:00+02:00"]
)
def test_damaged_date_is_refused(tmp_path, date):
    path = ep.export(_sample("laps").head(1), tmp_path / "laps.csv")
    header, row = path.read_text(encoding="utf-8-sig").splitlines()
    cells = row.split(",")
    cells[header.split(",").index("LapStartDate")] = date
    path.write_text(f"{header}\n{','.join(cells)}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"laps\.csv, line 2, column LapStartDate"):
        ep.read_export(path)


@pytest.mark.parametrize(
    "content",
    [b"", b'"Time"x,AirTemp\n', "Dur\u00e9e,\n".encode("cp1252"), b'Time,"Status\n'],
)
def test_unreadable_csv_names_the_file(tmp_path, content):
    path = tmp_path / "damaged.csv"
    path.write_bytes(content)
    with pytest.raises(ValueError, match=r"damaged\.csv"):
        ep.read_export(path)


def test_unterminated_quote_is_refused(tmp_path):
    path = tmp_path / "status.csv"
    path.write_text('Time,Status,Message\n0:01:35.000,"GreenFlag,GF\n', "utf-8")
    with pytest.raises(ValueError, match=r"status\.csv, line 2"):
        ep.read_export(path)


def test_cleanup_failure_keeps_a_finished_export(tmp_path, monkeypatch, caplog):
    def locked(*args, **kwargs):
        raise PermissionError("locked")

    monkeypatch.setattr(exports.shutil, "rmtree", locked)
    path = ep.export(_sample("track_status"), tmp_path / "status.csv")
    assert not ep.read_export(path).empty
    assert "temporary directory" in caplog.text


def test_new_file_that_cannot_be_removed_is_named(tmp_path, monkeypatch):
    session = ep.get_session(2024, "WEC", "Test", "Race")
    session.load(source=FIXTURES / "analysis_sample.csv")
    replace, unlink = Path.replace, Path.unlink

    def fail(source, target):
        if Path(target).name == "track_status.csv":
            raise PermissionError("open in Excel")
        return replace(source, target)

    def locked(path, *args, **kwargs):
        if path == tmp_path / "results.csv":
            raise PermissionError("locked")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "replace", fail)
    monkeypatch.setattr(Path, "unlink", locked)
    with pytest.raises(OSError, match=r"remove the new file .*results\.csv"):
        ep.export(session, tmp_path, overwrite=True)
