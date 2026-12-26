"""A report announces nothing that its data does not prove.

Each test is a race where one file is provisional, incomplete or contradicted by the
other. The race that is only unusual keeps its winner.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy._cli import main
from endurancepy.alkamel import client
from endurancepy.cache import Cache
from endurancepy.core import Session
from endurancepy.exceptions import SessionNotAvailableError
from invented_race import Files, load, small_race, without_column
from report_page import Page, read

pytest.importorskip("plotly.graph_objects")

GF, FF, RF, SC, FCY = "GF", "FF", "RF", "SC", "FCY"
#: Car 2 wins on the same lap as car 1.
CARS = {"1": [(100, GF), (220, FF)], "2": [(105, GF), (205, FF)]}
ORDER = ["1;2;GT;Classified;2;205", "2;1;GT;Classified;2;220"]
RESULT = "03_Classification_Race.CSV"


@pytest.fixture
def write(tmp_path: Path) -> Any:
    return lambda session, **options: read(session, tmp_path, **options)


def _load(race: Files, **options: Any) -> Session:
    return load(race, weather_source=None, **options)


# --- what the archive calls the session -------------------------------------
@pytest.fixture
def archive(mock_manifests: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Publish one session of an invented event, and load it as ``Race``."""
    Cache.enable_cache(tmp_path)
    files = small_race(CARS, order=ORDER)

    def download(url: str) -> bytes:
        name = url.rsplit("/", 1)[1]
        return files.classification if "Classification" in name else files.analysis

    monkeypatch.setattr(client, "download", download)

    def publish(
        label: str = "Race",
        *names: str,
        start: str = "202406011400",
        event: str = "01_Lake",
    ) -> None:
        folder = f"Results/13_2024/{event}/267_FIA WEC/{start}_{label}"
        paths = names or ("23_Analysis_Race.CSV", RESULT)
        mock_manifests([f"{folder}/{name}" for name in paths], seasons=("13_2024",))

    return publish


def _race(**options: Any) -> Session:
    session = ep.get_session(2024, "WEC", "Lake", "Race")
    session.load(**options)
    return session


def _close(monkeypatch: pytest.MonkeyPatch) -> None:
    def closed(*args: object, **kwargs: object) -> None:
        raise SessionNotAvailableError("closed")

    monkeypatch.setattr(client, "download_json", closed)
    monkeypatch.setattr(client, "download", closed)


@pytest.mark.parametrize("label", ["Pre-Race", "Race 1 Qualifying"])
def test_another_session_found_as_race_is_refused(
    archive: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    label: str,
) -> None:
    archive(label)
    for _ in range(2):  # the second one comes from the parsed cache
        with pytest.raises(ValueError, match=f"only covers races.*'{label}'"):
            ep.report(_race(), tmp_path / "race.html")
        _close(monkeypatch)
    output = tmp_path / "command.html"
    assert main(["report", "2024", "WEC", "Lake", "-o", str(output)]) == 1
    error = capsys.readouterr().err
    assert repr(label) in error and "not a race" in error and "Traceback" not in error
    assert not output.exists()


@pytest.mark.parametrize(
    ("label", "file"),
    [
        ("Race (Provisional)", RESULT),
        ("Race", "03_Classification_Provisional.CSV"),
        ("Race", "03_Classification_Race_Unofficial.CSV"),
    ],
)
def test_a_provisional_result_of_the_archive_has_no_winner(
    archive: Any, write: Any, monkeypatch: pytest.MonkeyPatch, label: str, file: str
) -> None:
    archive(label, "23_Analysis_Race.CSV", file)
    for _ in range(2):
        page = write(_race())
        assert "Winner" not in page.header
        assert ("Provisional" in page.header) or ("Unofficial" in page.header)
        assert "so no winner is announced" in page.header
        assert "which is not the final one" in page.text
        _close(monkeypatch)


@pytest.mark.parametrize("label", ["Race", "Race 1"])
def test_a_final_race_of_the_archive_has_its_winner(
    archive: Any, write: Any, monkeypatch: pytest.MonkeyPatch, label: str
) -> None:
    archive(label)
    first = write(_race())
    _close(monkeypatch)
    again = write(_race())
    assert "Winner, GT 2" in first.header
    assert again.header == first.header and again.tables == first.tables


def test_new_weather_does_not_hide_the_name_of_the_session(
    archive: Any, tmp_path: Path
) -> None:
    archive("Pre-Race")
    session = _race(weather=False)
    session.load(laps=False, weather_source=b"TIME_UTC_SECONDS;AIR_TEMP;\n1;20;")
    with pytest.raises(ValueError, match="'Pre-Race'"):
        ep.report(session, tmp_path / "race.html")
    session.load(source=small_race(CARS).analysis)  # another race altogether
    ep.report(session, tmp_path / "race.html")


def test_a_snapshot_without_the_name_of_the_file_is_read_again(
    archive: Any, monkeypatch: pytest.MonkeyPatch, write: Any
) -> None:
    archive("Race", "23_Analysis_Race.CSV", "03_Classification_Provisional.CSV")
    save = Cache.save_metadata

    def older(key: str, info: dict[str, Any]) -> Path | None:
        info.pop("classification_file", None)
        return save(key, info)

    with monkeypatch.context() as patch:
        patch.setattr(Cache, "save_metadata", older)
        _race()
    assert "Winner" not in write(_race()).header


def test_a_given_provisional_file_has_no_winner(write: Any, tmp_path: Path) -> None:
    race = small_race(CARS, order=ORDER)
    for name, final in (("03_Classification_Provisional.CSV", False), (RESULT, True)):
        path = tmp_path / name
        path.write_bytes(race.classification)
        page = write(_load(race, results_source=path))
        assert ("Winner, GT 2" in page.header) is final


# --- the date, whatever the file --------------------------------------------
def test_a_result_of_today_without_laps_may_change(archive: Any, write: Any) -> None:
    today = dt.date.today()
    archive("Race", RESULT, start=f"{today:%Y%m%d}0000")
    page = write(_race())
    assert "Winner" not in page.header and "may not be over" in page.header
    assert "day unknown" not in page.header and "start time unknown" in page.header
    assert f"Championship {today.year}" in page.header

    archive("Race", RESULT, start="202306011400")
    page = write(_race())
    assert "Winner, GT 2" in page.header
    assert "1 June 2023, start time unknown" in page.header
    assert "Championship 2023" in page.header


# --- a race stopped, then resumed -------------------------------------------
def test_a_race_resumed_behind_the_safety_car_is_not_counted_back(write: Any) -> None:
    cars = {
        "007": [(100, GF), (200, RF), (310, SC), (450, FF)],
        "7": [(105, GF), (205, RF), (320, SC), (440, FF)],
    }
    order = ["1;007;GT;Classified;2;200", "2;7;GT;Classified;2;205"]
    page = write(_load(small_race(cars, order=order)))
    assert "Winner" not in page.header
    assert "raced on after the lap and time" in page.header


@pytest.mark.parametrize("last", [SC, FF, GF, FCY, "XX", ""])
def test_any_flag_after_the_red_one_means_a_restart(write: Any, last: str) -> None:
    cars = {
        "1": [(100, GF), (200, RF), (420, last)],
        "2": [(105, GF), (207, RF), (410, last)],
    }
    order = ["1;1;GT;Classified;2;200", "2;2;GT;Classified;2;207"]
    race = small_race(cars, order=order)
    assert "Winner" not in write(_load(race)).header
    # Without times, the laps of each car still tell the order.
    source = without_column(race.analysis, "ELAPSED")
    assert "Winner" not in write(_load(race, source=source)).header


# --- cars that the classification forgets -----------------------------------
def test_a_forgotten_car_that_was_ahead_leaves_no_winner(write: Any) -> None:
    cars = {"007": [(100, GF), (200, FF)], "7": [(105, GF), (205, FF)]}
    page = write(_load(small_race(cars, order=["1;7;GT;Classified;2;205"])))
    assert "Winner" not in page.header
    assert "car 007 is missing from the classification and could have won" in (
        page.header
    )
    assert "does not list car 007" in " ".join(page.notes)
    assert "Cars 2 cars: 2 GT. 1 missing from the classification" in page.header


@pytest.mark.parametrize(
    ("laps", "won"),
    [
        ([(100, GF), (206, FF)], True),
        ([(100, GF)], True),  # retired
        ([(100, GF), (205, FF)], False),
        ([(90, GF), (180, GF), (270, FF)], False),
    ],
)
def test_a_forgotten_car_only_matters_ahead(
    write: Any, laps: list[tuple[float, str]], won: bool
) -> None:
    cars = {"7": [(105, GF), (205, FF)], "9": laps}
    page = write(_load(small_race(cars, order=["1;7;GT;Classified;2;205"])))
    assert ("Winner, GT 7" in page.header) is won
    assert "does not list car 9" in " ".join(page.notes)


def test_a_forgotten_car_is_compared_without_the_published_times(write: Any) -> None:
    for seconds, won in ((200, False), (206, True)):
        cars = {"7": [(105, GF), (205, FF)], "9": [(100, GF), (seconds, FF)]}
        race = small_race(cars, order=["1;7;GT;Classified;2;205"])
        results = without_column(race.classification, "TOTAL_TIME")
        page = write(_load(race, results_source=results))
        assert ("Winner, GT 7" in page.header) is won


def test_laps_that_stop_too_early_do_not_clear_a_forgotten_car(write: Any) -> None:
    order = ["1;7;GT;Classified;20;2000"]
    long = [(100 * n, GF) for n in range(1, 11)]
    for laps, won in ((long[:9], False), (long[:3], True)):
        page = write(_load(small_race({"7": long, "9": laps}, order=order)))
        assert ("Winner, GT 7" in page.header) is won


def test_a_forgotten_car_only_doubts_its_class(write: Any) -> None:
    cars = {
        "7": [(100, GF), (200, FF)],
        "8": [(90, GF), (190, FF)],
        "20": [(110, GF), (220, FF)],
    }
    order = ["1;7;LMP;Classified;2;200", "2;20;GT;Classified;2;220"]
    for known, winners in (("LMP", ["GT 20"]), ("", [])):
        classes = {"7": "LMP", "8": known}
        page = write(_load(small_race(cars, classes=classes, order=order)))
        found = [w for w in ("LMP 7", "GT 20") if f"Winner, {w}" in page.header]
        assert found == winners


def test_a_forgotten_class_has_no_winner(write: Any) -> None:
    cars = {"7": [(100, GF), (200, FF)], "20": [(110, GF), (220, FF)]}
    order = ["1;7;LMP;Classified;2;200"]
    page = write(_load(small_race(cars, classes={"7": "LMP"}, order=order)))
    assert "Winner, LMP 7" in page.header
    assert "GT No winner named: no car is classified" in page.header


def test_a_forgotten_car_behind_a_result_counted_back(write: Any) -> None:
    cars = {
        "1": [(100, GF), (200, GF), (420, RF)],
        "2": [(105, GF), (207, GF), (410, RF)],
    }
    page = write(_load(small_race(cars, order=["1;1;GT;Classified;2;200"])))
    assert "Winner, GT 1" in page.header
    page = write(_load(small_race(cars, order=["1;2;GT;Classified;2;207"])))
    assert "Winner" not in page.header


# --- laps and times that are missing ----------------------------------------
def test_an_unknown_number_of_laps_proves_nothing(write: Any) -> None:
    race = small_race(CARS, order=["1;2;GT;Classified;;205", "2;1;GT;Classified;;220"])
    page = write(_load(race))  # the time is the one of the last lap
    assert "Winner, GT 2" in page.header
    page = write(_load(race, source=None))
    assert "Winner" not in page.header
    assert "the number of laps of the car in first place is unknown" in page.header

    early = ["1;1;GT;Classified;;100", "2;2;GT;Classified;;105"]
    page = write(_load(small_race(CARS, order=early)))
    assert "Winner" not in page.header and "intermediate one" in page.header


def _without_times(race: Files) -> bytes:
    return without_column(race.analysis, "ELAPSED")


def test_a_snapshot_is_doubtful_without_times(write: Any) -> None:
    race = small_race(
        CARS, order=["1;1;GT;Classified;1;100", "2;2;GT;Classified;1;105"]
    )
    page = write(_load(race, source=_without_times(race)))
    assert "Winner" not in page.header
    assert "the cars have later laps, and no times to compare" in page.header


@pytest.mark.parametrize(
    "order",
    [
        ORDER,
        ["1;2;GT;Classified;2;205", "2;1;GT;Classified;1;220"],  # a lap for car 1
        ["1;2;GT;Classified;1;205", "2;1;GT;Classified;2;220"],  # a lap for car 2
    ],
)
def test_a_race_without_times_keeps_its_winner(write: Any, order: list[str]) -> None:
    race = small_race(CARS, order=order)
    page = write(_load(race, source=_without_times(race)))
    assert "Winner, GT 2" in page.header


# --- laps after the chequered flag ------------------------------------------
def test_laps_after_the_flag_are_not_part_of_the_race(write: Any) -> None:
    cars = {"7": [(100, GF), (200, FF), (1200, FF)]}
    order = ["1;7;GT;Classified;2;200"]
    session = _load(small_race(cars, order=order))
    before = session.laps.copy(), session.track_status.copy()
    page = write(session)
    assert "Duration 3 min" in page.header and "Winner, GT 7" in page.header
    assert page.table("Laps led, GT")[1][2] == "2"
    pd.testing.assert_frame_equal(session.laps, before[0])
    pd.testing.assert_frame_equal(session.track_status, before[1])
    assert session.observed_duration == pd.Timedelta(seconds=1200)


def test_an_estimated_order_stops_at_the_flag(write: Any) -> None:
    cars = {**CARS, "1": [*CARS["1"], (900, FF)]}
    page = write(_load(small_race(cars), results_source=None))
    rows = page.table("Estimated order, GT")
    assert [row[1:2] + row[3:4] for row in rows[1:]] == [["2", "2"], ["1", "2"]]


@pytest.mark.parametrize("date", ["2021-06-12", None])
def test_the_duration_when_the_session_clock_stopped(
    write: Any, date: str | None
) -> None:
    # The clock loses an hour on lap 2, as the time of day shows.
    rows = [
        "7;1;1:40.000;1:40.000;GT;A;GF;14:01:40.000;",
        "7;2;1:01:40.000;3:20.000;GT;A;GF;15:03:20.000;",
        "7;3;1:40.000;5:00.000;GT;A;FF;15:05:00.000;",
        "7;4;30:00.000;35:00.000;GT;A;FF;15:35:00.000;",
    ]
    header = "NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;CLASS;DRIVER_NAME;FLAG_AT_FL;HOUR;"
    race = small_race({}, order=["1;7;GT;Classified;3;300"])
    source = "\n".join([header, *rows]).encode()
    page = write(_load(race, source=source, date=date))
    assert ("Duration 1 h 05 min" if date else "Duration Unknown") in page.header


# --- neutralisations without a time -----------------------------------------
def _blank_times(race: Files, flag: str) -> bytes:
    """The laps without the elapsed time of the crossings under ``flag``."""
    header, *rows = race.analysis.decode().split("\n")
    lines = [header]
    for row in rows:
        cells = row.split(";")
        lines.append(
            ";".join([*cells[:3], "", *cells[4:]] if cells[6] == flag else cells)
        )
    return "\n".join(lines).encode()


def test_every_neutralisation_is_named(write: Any) -> None:
    laps = [(100, GF), (200, SC), (320, GF), (400, FCY), (460, RF), (800, GF)]
    cars = {"1": [*laps, (900, FF)], "2": [(t + 5, f) for t, f in [*laps, (900, FF)]]}
    race = small_race(cars, order=["1;1;GT;Classified;7;900"])
    page = write(_load(race, source=_blank_times(race, RF)))
    assert "Red flag (number and duration unknown)" in page.header
    assert "Safety car × 1 (2 min)" in page.header
    assert "Full course yellow × 1 (duration unknown)" in page.header


def test_a_time_missing_for_one_car_changes_nothing(write: Any) -> None:
    cars = {
        "1": [(100, GF), (200, SC), (300, SC), (420, GF), (500, FF)],
        "2": [(105, GF), (205, SC), (305, SC), (425, GF), (505, FF)],
    }
    race = small_race(cars, order=["1;1;GT;Classified;5;500"])
    whole = write(_load(race)).header
    source = race.analysis.replace(b";0:05:05.000;", b";;")
    assert source != race.analysis
    page = write(_load(race, source=source))
    assert "Safety car × 1 (4 min)" in whole and "Safety car × 1 (4 min)" in page.header


# --- the folder of an event -------------------------------------------------
def test_a_folder_that_does_not_exist_is_not_replaced(
    archive: Any, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    archive()
    assert main(["report", "2024", "WEC", "02_Lake", "-o", str(tmp_path / "a.html")])
    assert "No event matches '02_Lake'. Available events: '01_Lake'" in (
        capsys.readouterr().err
    )
    path = tmp_path / "b.html"
    assert main(["report", "2024", "WEC", "01_LAKE", "-o", str(path)]) == 0
    assert "Winner, GT 2" in Page(path.read_text(encoding="utf-8")).header
