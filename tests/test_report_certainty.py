"""A report announces nothing that its data does not prove.

Each test is a race where one file is provisional, incomplete or contradicted by the
other. The race that is only unusual keeps its winner.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path, PurePosixPath
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy._cli import main
from endurancepy.alkamel import client
from endurancepy.cache import Cache
from endurancepy.core import Session, _file_name
from endurancepy.exceptions import SessionNotAvailableError
from endurancepy.reporting._real_time import _Evidence, _follow, _Lap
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


@pytest.mark.parametrize(
    ("query", "secret"),
    [("?token=FAKE123", "FAKE123"), ("?ref=a/FAKE456#a/b", "FAKE456")],
)
def test_the_address_of_a_file_is_not_its_name(
    write: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, query: str, secret: str
) -> None:
    Cache.enable_cache(tmp_path)
    race = small_race(CARS, order=ORDER)
    monkeypatch.setattr(client, "download", lambda url: race.classification)
    url = f"https://user:pw@example.test/a%20b/Class_Provisional%20%231.CSV{query}"
    session = _load(race, results_source=url)
    assert session._classification_file == "Class_Provisional #1.CSV"
    page = write(session)
    assert "Winner" not in page.header and "Class_Provisional #1.CSV" in page.header
    assert secret not in page.source
    assert not list(tmp_path.rglob("*.json"))  # a given file is not stored


@pytest.mark.parametrize("name", ["100%23_Provisional#1.CSV", "a%2Fb_Provisional.CSV"])
def test_a_local_name_is_kept_as_it_is(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.write_bytes(small_race(CARS, order=ORDER).classification)
    for given in (path, str(path)):
        session = _load(small_race(CARS), results_source=given)
        assert session._classification_file == name
    assert _file_name(b"raw") is None
    assert _file_name(PurePosixPath("/tmp/a?b#c.CSV")) == "a?b#c.CSV"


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


def test_the_date_of_the_archive_survives_the_cache(
    write: Any, tmp_path: Path, publish: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    Cache.enable_cache(tmp_path)
    race = small_race(CARS, order=ORDER)
    source = without_column(race.analysis, "ELAPSED", "HOUR")
    where = {"season": "10_2021", "event": "01_LAC D'AMBRE"}
    publish(source, race.classification, session="202106121300_Race", **where)
    session = ep.get_session(2021, "WEC", "Lac d'Ambre", "Race")
    session.load()
    first = write(session)
    monkeypatch.delattr("endurancepy.core.Session._load_via_discovery")
    again = ep.get_session(2021, "WEC", "Lac d'Ambre", "Race")
    again.load()
    assert "12 June 2021, start time unknown" in first.header
    assert write(again).header == first.header


def test_a_class_that_has_finished_does_not_speak_for_another(write: Any) -> None:
    cars = {
        "7": [(90, GF), (180, GF), (270, GF)],
        "8": [(91, GF), (182, GF), (273, GF)],
        "20": [(110, GF), (221, FF)],
        "21": [(111, GF), (223, GF)],  # behind the winner, on its last lap
    }
    order = ["1;7;LMP;Classified;3;270", "2;8;LMP;Classified;3;273"]
    order += ["3;20;GT;Classified;2;221", "4;21;GT;Classified;2;223"]
    race = small_race(cars, classes={"7": "LMP", "8": "LMP"}, order=order)
    today = f"{dt.date.today():%Y-%m-%d}"
    page = write(_load(race, date=today))
    assert "Winner, GT 20" in page.header and "Winner, LMP" not in page.header
    assert "LMP No winner named: the race may not be over" in page.header
    assert "the first car of LMP has not taken the chequered flag" in page.header
    assert "over the line, so far" in page.header
    page = write(_load(race))
    assert "Winner, GT 20" in page.header and "Winner, LMP 7" in page.header


@pytest.mark.parametrize("second", ["205", "0"])
def test_one_car_that_raced_on_can_have_won(write: Any, second: str) -> None:
    cars = {
        "1": [(100, GF), (200, GF)],
        "2": [(105, GF), (205, GF), (310, FF)],
        "9": [(90, GF), (180, GF), (300, FF)],
    }
    order = [
        "1;9;LMP;Classified;3;300",
        "2;1;GT;Classified;2;200",
        f"3;2;GT;Classified;2;{second}",
    ]
    race = small_race(cars, classes={"9": "LMP"}, order=order)
    results = race.classification.replace(b";0:00:00.000;", b";;")
    page = write(_load(race, results_source=results))
    assert "Winner, GT" not in page.header and "Winner, LMP 9" in page.header
    assert "car 2 is classified on an earlier lap and could have won" in page.header


def test_a_car_that_raced_on_and_stayed_behind_changes_nothing(write: Any) -> None:
    cars = {"1": [(100, GF), (200, FF)], "2": [(105, GF), (205, FF)]}
    order = ["1;1;GT;Classified;2;200", "2;2;GT;Classified;1;105"]
    assert "Winner, GT 1" in write(_load(small_race(cars, order=order))).header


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


def _blank_time(race: Files, *laps: tuple[str, int]) -> bytes:
    """The laps with no clock for these ones, given as car and number."""
    header, *rows = race.analysis.decode().split("\n")
    cells = [row.split(";") for row in rows]
    lines = [
        [*c[:2], "", "", *c[4:7], "", *c[8:]] if (c[0], int(c[1])) in laps else c
        for c in cells
    ]
    return "\n".join([header, *(";".join(line) for line in lines)]).encode()


def test_a_red_flag_without_a_time_does_not_end_the_race(write: Any) -> None:
    cars = {
        "1": [(100, GF), (200, RF)],
        "2": [(105, GF), (310, SC), (450, FF)],
    }
    order = ["1;1;GT;Classified;1;100", "2;2;GT;Classified;1;105"]
    race = small_race(cars, order=order)
    for source in (_blank_time(race, ("1", 2)), _without_times(race)):
        assert "Winner" not in write(_load(race, source=source)).header


@pytest.mark.parametrize("lap", [1, 2])
def test_a_time_missing_before_the_red_flag_changes_nothing(
    write: Any, lap: int
) -> None:
    cars = {
        "1": [(100, GF), (200, GF), (420, RF)],
        "2": [(105, GF), (207, GF), (410, RF)],
        "3": [(110, GF), (215, GF), (330, GF)],  # out
    }
    order = ["1;1;GT;Classified;2;200", "2;2;GT;Classified;2;207"]
    race = small_race(cars, order=[*order, "3;3;GT;Retired;3;330"])
    page = write(_load(race, source=_blank_time(race, ("3", lap), ("2", 1))))
    assert "Winner, GT 1" in page.header


def test_a_session_clock_set_back_does_not_hide_a_restart(write: Any) -> None:
    cars = {
        "1": [(100, GF), (300, RF), (290, SC), (400, FF)],
        "2": [(105, GF), (310, RF), (295, SC), (405, FF)],
    }
    order = ["1;1;GT;Classified;2;300", "2;2;GT;Classified;2;310"]
    race = small_race({k: [(t, f) for t, f in v] for k, v in cars.items()}, order=order)
    assert "Winner" not in write(_load(race)).header


def _stopped_clock(race: Files, after: float, lost: float) -> bytes:
    """The laps when the session clock lost ``lost`` seconds at that real time."""
    header, *rows = race.analysis.decode().split("\n")
    lines = []
    for row in rows:
        cells = row.split(";")
        real = pd.Timedelta(cells[3])
        if real.total_seconds() > after:
            cells[3] = str(real - pd.Timedelta(seconds=lost)).split()[-1]
        lines.append(";".join(cells))
    return "\n".join([header, *lines]).encode()


@pytest.mark.parametrize("date", ["2021-06-12", None])
def test_a_clock_set_back_does_not_put_another_car_before_the_red_flag(
    write: Any, date: str | None
) -> None:
    cars = {
        "1": [(100, GF), (300, RF)],
        "2": [(105, GF), (3805, SC), (3890, FF)],
    }
    order = ["1;1;GT;Classified;1;100", "2;2;GT;Classified;1;105"]
    race = small_race(cars, order=order)
    source = _stopped_clock(race, 300, 3600)
    assert b";00:03:25;" in source
    assert "Winner" not in write(_load(race, source=source, date=date)).header


@pytest.mark.parametrize("date", ["2021-06-12", None])
def test_neutralisations_are_counted_in_real_time(write: Any, date: str | None) -> None:
    # After the stop, the session clock gives the times of the first safety car again.
    laps = [(100, GF), (200, SC), (320, SC), (440, RF), (4000, SC), (4120, GF)]
    cars = {
        car: [(t + late, f) for t, f in [*laps, (4240, GF), (4360, FF)]]
        for car, late in (("1", 0), ("2", 5))
    }
    race = small_race(cars, order=["1;1;GT;Classified;8;4360"])
    source = _stopped_clock(race, 1000, 3700)
    page = write(_load(race, source=source, date=date))
    assert "Red flag × 1, Safety car × 2 (6 min)" in page.header
    assert "Safety car × 2" in write(_load(race)).header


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


def test_the_number_of_cars_is_the_sum_of_the_classes(write: Any) -> None:
    cars = {"7": [(100, GF), (200, FF)], "9": [(110, GF), (220, FF)]}
    order = ["1;7;GT;Classified;2;200", "2;;LMP;Classified;2;210"]
    page = write(_load(small_race(cars, order=order)))
    assert "Cars 3 cars: 2 GT, 1 LMP. 1 missing" in page.header
    order = ["1;7;GT;Classified;2;200", "2;;GT;Classified;2;220"]
    page = write(_load(small_race(cars, order=order)))
    assert "Cars 2 cars: 2 GT. 1 missing" in page.header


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


def test_a_penalty_of_many_laps_keeps_the_winner(write: Any) -> None:
    laps = [(100 * n, GF) for n in range(1, 10)]
    cars = {"7": [*laps, (1000, FF)], "8": [*laps[:3], (1010, FF)]}
    page = write(
        _load(
            small_race(
                cars, order=["1;7;GT;Classified;5;1000", "2;8;GT;Classified;4;1010"]
            )
        )
    )
    assert "Winner, GT 7" in page.header
    # The time of lap 5 is an earlier classification.
    page = write(
        _load(
            small_race(
                cars, order=["1;7;GT;Classified;5;500", "2;8;GT;Classified;4;1010"]
            )
        )
    )
    assert "Winner" not in page.header


def test_laps_led_need_a_known_leader(write: Any) -> None:
    cars = {
        "1": [(100, GF), (200, GF), (300, GF), (400, FF)],
        "2": [(105, GF), (205, GF), (305, GF), (405, FF)],
        "3": [(150, GF), (320, GF), (490, FF)],
    }
    race = small_race(cars, order=["1;1;GT;Classified;4;400"])
    page = write(_load(race, source=_blank_time(race, ("1", 2), ("3", 2))))
    assert page.table("Laps led, GT")[1:] == [["1", "Team", "3", "100%"]]
    assert "2 laps have no elapsed time" in " ".join(page.notes)
    # Car 3 ended its second lap after the leader ended the third one.
    page = write(_load(race, source=_blank_time(race, ("3", 3))))
    assert page.table("Laps led, GT")[1][2] == "4"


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
    assert "Duration 1 h 05 min" in page.header


@pytest.mark.parametrize("missing", ["", "1:01:40.000"])
def test_the_duration_needs_a_proof_of_what_the_clock_lost(
    write: Any, missing: str
) -> None:
    # The clock loses an hour on lap 2, then restarts behind. There is no time of day.
    rows = [
        "7;1;1:40.000;1:40.000;GT;A;GF;",
        f"7;2;{missing};1:30.000;GT;A;GF;",
        "7;3;1:40.000;3:10.000;GT;A;FF;",
    ]
    header = "NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;CLASS;DRIVER_NAME;FLAG_AT_FL;"
    race = small_race({}, order=["1;7;GT;Classified;3;190"])
    page = write(_load(race, source="\n".join([header, *rows]).encode()))
    assert ("Duration 1 h 05 min" if missing else "Duration Unknown") in page.header


def _one_car(*laps: tuple[str, str, str]) -> tuple[Files, bytes]:
    """One car without a time of day: lap time, elapsed time and flag of each lap."""
    header = "NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;CLASS;DRIVER_NAME;FLAG_AT_FL;"
    rows = [
        f"7;{lap};{time};{elapsed};GT;A;{flag};"
        for lap, (time, elapsed, flag) in enumerate(laps, 1)
    ]
    race = small_race({}, order=[f"1;7;GT;Classified;{len(laps)};190"])
    return race, "\n".join([header, *rows]).encode()


def test_a_lap_time_longer_than_the_race_hides_the_duration(write: Any) -> None:
    # The clock stopped, or that lap time is wrong: nothing tells which.
    laps = [("1:40.000", "1:40.000", GF), ("1:01:40.000", "", SC)]
    for last in ("1:40.000", ""):
        race, source = _one_car(*laps, (last, "3:10", FF))
        assert "Duration Unknown" in write(_load(race, source=source)).header


def test_a_wrong_lap_time_while_the_clock_is_stopped(write: Any) -> None:
    # The time of day and the next lap time tell when that lap ended.
    laps = [(100, GF), (200, RF), (300, RF), (400, RF), (500, RF), (600, RF)]
    cars = {"1": [*laps, (700, FF)], "2": [(t + 5, f) for t, f in [*laps, (700, FF)]]}
    order = ["1;1;GT;Classified;7;205", "2;2;GT;Classified;7;205"]
    race = small_race(cars, order=order)
    source = race.analysis
    for extra in (0, 5):
        for lap in range(3, 8):
            minutes, seconds = divmod(lap * 100 + extra, 60)
            old = f";0:{minutes:02}:{seconds:02}.000;GT;"
            assert old.encode() in source
            source = source.replace(old.encode(), b";0:03:25.000;GT;")
    for time in ("0:01:10.000", ""):
        damaged = source.replace(b"1;3;0:01:40.000;", f"1;3;{time};".encode())
        assert damaged != source
        header = write(_load(race, source=damaged)).header
        assert "Duration 12 min" in header and "Red flag × 1" in header


def test_a_first_lap_timed_from_the_line_without_a_time_of_day(write: Any) -> None:
    laps = [("1:30.000", "1:40.000", RF), ("1:40.000", "3:20.000", GF)]
    race, source = _one_car(*laps, ("1:40.000", "5:00.000", FF))
    header = write(_load(race, source=source)).header
    assert "Duration 5 min" in header and "Red flag × 1" in header


def test_the_next_lap_tells_which_clock_was_right_without_a_time_of_day(
    write: Any,
) -> None:
    first, last = ("1:40.000", "1:40.000", GF), ("1:40.000", "5:00.000", FF)
    race, source = _one_car(first, ("1:40.000", "4:20.000", SC), last)
    header = write(_load(race, source=source)).header
    assert "Duration 5 min" in header and "Safety car × 1 (2 min)" in header
    # Here, the clock may have lost a minute as well.
    race, source = _one_car(first, ("2:40.000", "3:20.000", SC), last)
    assert "Duration Unknown" in write(_load(race, source=source)).header


def test_a_wrong_value_without_a_time_of_day_nor_a_stoppage(write: Any) -> None:
    # The other cars show that the session clock has never stopped.
    laps = [(100, GF), (200, SC), (300, GF), (400, GF), (500, FF)]
    cars = {car: [(t + 5 * i, f) for t, f in laps] for i, car in enumerate("123")}
    order = [f"{car};{car};GT;Classified;5;{cars[car][-1][0]}" for car in cars]
    race = small_race(cars, order=order)
    intact = without_column(race.analysis, "HOUR")
    for old, new in (
        (b"1;2;0:01:40.000;", b"1;2;0:02:10.000;"),
        (b"3;2;0:01:40.000;", b"3;2;0:01:10.000;"),
        (b";0:03:20.000;GT", b";0:03:50.000;GT"),
    ):
        source = intact.replace(old, new)
        assert source != intact
        header = write(_load(race, source=source)).header
        assert "Duration 8 min" in header and "Safety car × 1" in header
    # Nothing confirms the last elapsed time of the race.
    source = intact.replace(b";0:08:30.000;GT", b";0:09:00.000;GT")
    assert source != intact
    assert "Duration Unknown" in write(_load(race, source=source)).header


def test_a_stoppage_that_a_single_car_has_seen_without_a_time_of_day(
    write: Any,
) -> None:
    # The other car has stopped before: it does not show that the clock went on.
    cars = {
        "1": [(100, GF), (200, GF), (3900, GF), (4000, GF), (4100, FF)],
        "2": [(105, GF), (205, GF)],
    }
    order = ["1;1;GT;Classified;5;500", "2;2;GT;Retired;2;205"]
    race = small_race(cars, order=order)
    source = without_column(_stopped_clock(race, 205, 3600), "HOUR")
    assert "Duration Unknown" in write(_load(race, source=source)).header


def test_one_time_of_day_with_seconds_among_whole_minutes(write: Any) -> None:
    laps = [(100, GF), (200, RF), (300, SC), (400, GF), (500, FF)]
    cars = {car: [(t + 5 * i, f) for t, f in laps] for i, car in enumerate("123")}
    order = [f"{car};{car};GT;Classified;5;{cars[car][-1][0]}" for car in cars]
    race = small_race(cars, order=order)
    source = re.sub(rb"(14:\d\d):\d\d\.000;", rb"\1;", race.analysis)
    assert source.count(b";14:05;") == 3
    source = source.replace(b";14:05;", b";14:05:42;", 1)
    header = write(_load(race, source=source)).header
    assert "Duration 8 min" in header and "Red flag × 1" in header


def test_a_missing_lap_does_not_shift_the_next_ones() -> None:
    clocks = _Evidence(36000, 1, losses=(), can_stop=True, steady=0)
    times = _follow([_Lap(1, 100, 100, 36100), _Lap(3, 100, 300, 36300)], clocks)
    assert times == [100, 300]
    nan = float("nan")
    times = _follow([_Lap(1, 100, 100, nan), _Lap(3, 100, nan, nan)], clocks)
    assert times[0] == 100 and pd.isna(times[1])


def test_a_loss_of_the_clock_that_matches_by_chance_is_corrected() -> None:
    # The second lap time is wrong, and gives the loss that other cars had elsewhere.
    clocks = _Evidence(36000, 1, losses=(130,), can_stop=True, steady=0)
    laps = [_Lap(1, 100, 100, 36100), _Lap(2, 130, 100, 36200)]
    assert _follow([*laps, _Lap(3, 100, 100, 36300)], clocks) == [100, 200, 300]


def test_a_time_of_day_that_goes_back_does_not_hide_the_lap_time() -> None:
    clocks = _Evidence(36000, 1, losses=(), can_stop=True, steady=0)
    laps = [_Lap(1, 100, 100, 36100), _Lap(2, 100, float("nan"), 36050)]
    assert _follow(laps, clocks) == [100, 200]


def test_the_two_closest_clocks_give_the_time(write: Any) -> None:
    cars = {
        "1": [(100, GF), (200, SC), (300, SC), (400, FF)],
        "2": [(105, GF), (200.4, GF), (365, GF), (405, FF)],
    }
    race = small_race(cars, order=WHOLE_ORDER)
    source = race.analysis.replace(b";0:03:20.000;GT", b";0:03:20.800;GT")
    assert source != race.analysis
    assert "Safety car × 2" in write(_load(race, source=source)).header


def test_a_short_stoppage_with_times_of_day_to_the_minute(write: Any) -> None:
    header = "NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;CLASS;DRIVER_NAME;FLAG_AT_FL;HOUR;"
    rows = [
        "1;1;1:40.000;1:40.000;GT;A;;14:01;",
        "1;2;1:40.000;2:50.000;GT;A;;14:03;",
        "2;1;1:45.000;1:45.000;GT;B;;14:01;",
        "2;2;1:50.000;3:05.000;GT;B;;14:03;",
    ]
    order = ["1;1;GT;Classified;2;170", "2;2;GT;Classified;2;185"]
    source = "\n".join([header, *rows]).encode()
    page = write(_load(small_race({}, order=order), source=source))
    assert "Duration 4 min" in page.header


def test_a_clock_that_goes_back_around_a_missing_time_has_stopped(write: Any) -> None:
    laps = [("1:40.000", "1:40.000", GF), ("", "", SC), ("", "0:50.000", SC)]
    race, source = _one_car(*laps, ("", "3:10.000", FF))
    assert "Duration Unknown" in write(_load(race, source=source)).header
    race, source = _one_car(*laps[:2], ("", "2:50.000", SC), ("", "3:10.000", FF))
    assert "Duration 3 min" in write(_load(race, source=source)).header


def test_a_red_flag_without_any_other_clock_hides_the_duration(write: Any) -> None:
    laps = [("1:40.000", "1:40.000", GF), ("", "", RF), ("1:40.000", "5:10.000", FF)]
    race, source = _one_car(*laps)
    assert "Duration Unknown" in write(_load(race, source=source)).header
    race, source = _one_car(laps[0], ("", "", GF), laps[2])
    assert "Duration 5 min" in write(_load(race, source=source)).header


def test_a_retired_car_with_a_later_published_time_hides_the_duration(
    write: Any,
) -> None:
    cars = {**WHOLE, "3": [(110, GF), (210, SC)]}
    order = [*WHOLE_ORDER, "3;3;GT;Retired;3;460"]
    assert "Duration Unknown" in write(_load(small_race(cars, order=order))).header


def test_one_missing_time_of_day_does_not_stop_the_clock(write: Any) -> None:
    cars = {"1": WHOLE["1"], "2": [(105, GF)]}
    race = small_race(cars, order=[WHOLE_ORDER[0], "2;2;GT;Retired;1;105"])
    source = race.analysis.replace(b"14:01:45.000;", b";")
    assert source != race.analysis
    page = write(_load(race, source=source))
    assert "Safety car × 1 (2 min)" in page.header
    assert "clock may have stopped" not in " ".join(page.notes)


@pytest.mark.parametrize("status", ["Disqualified", "Retired", "Not classified"])
def test_a_later_published_time_without_a_lap_count_hides_the_duration(
    write: Any, status: str
) -> None:
    cars = {**WHOLE, "2": WHOLE["2"][:3]}
    race = small_race(cars, order=[WHOLE_ORDER[0], f"2;2;GT;{status};;500"])
    assert "Duration Unknown" in write(_load(race)).header


def test_a_retired_car_with_an_untimed_last_lap_can_be_the_last_one(write: Any) -> None:
    cars = {"1": WHOLE["1"], "2": [*WHOLE["2"][:3], (500, GF)]}
    race = small_race(cars, order=[WHOLE_ORDER[0], "2;2;GT;Retired;4;500"])
    assert "Duration 8 min" in write(_load(race)).header
    header, *rows = _blank_time(race, ("2", 4)).decode().split("\n")
    names = header.split(";")
    last = next(i for i, row in enumerate(rows) if row.startswith("2;4;"))
    cells = dict(zip(names, rows[last].split(";"), strict=True))
    cells |= {"LAP_TIME": "", "FLAG_AT_FL": ""}
    rows[last] = ";".join(cells.values())
    page = write(_load(race, source="\n".join([header, *rows]).encode()))
    assert "Duration Unknown" in page.header


def test_a_clock_set_back_can_hide_a_safety_car(write: Any) -> None:
    race, source = _one_car(
        ("1:40.000", "1:40.000", SC),
        ("1:40.000", "3:20.000", RF),
        ("", "3:10.000", SC),
        ("1:40.000", "4:50.000", FF),
    )
    page = write(_load(race, source=source))
    assert "the session clock stopped" in page.header and " × " not in page.header


def test_a_retired_car_can_be_the_last_one_after_a_red_flag(write: Any) -> None:
    cars = {
        "1": [(100, GF), (200, GF), (300, RF)],
        "2": [(110, GF), (220, GF), (350, RF)],
    }
    order = ["1;1;GT;Classified;2;200", "2;2;GT;Retired;2;220"]
    race = small_race(cars, order=order)
    assert "Duration 6 min" in write(_load(race)).header
    source = _blank_time(race, ("2", 3))
    assert "Duration Unknown" in write(_load(race, source=source)).header


def test_a_disqualified_car_can_be_the_last_one(write: Any) -> None:
    cars = {**WHOLE, "2": WHOLE["2"][:3]}
    order = [WHOLE_ORDER[0], "2;2;GT;Disqualified;4;480"]
    assert "Duration Unknown" in write(_load(small_race(cars, order=order))).header
    order = [WHOLE_ORDER[0], "2;2;GT;Did not start;0;0"]
    cars = {"1": WHOLE["1"]}
    assert "Duration 7 min" in write(_load(small_race(cars, order=order))).header


def test_intermediate_results_alone_do_not_give_the_duration(write: Any) -> None:
    race = small_race({}, order=["1;1;GT;Classified;35;3560"])
    page = write(_load(race, source=None, name="Race 1 Hour 1"))
    assert "Duration Unknown. The last known crossing is after 59 min" in page.header
    session = _load(race, source=None, name="Race 1 Hour 1")
    session._start_hint = dt.datetime.now() - dt.timedelta(hours=1)
    assert "Duration Unknown. The last known" in write(session).header
    assert "Duration 59 min Cars" in write(_load(race, source=None)).header


@pytest.mark.parametrize("after", [[], [(1300, FF)]])
def test_the_duration_needs_the_time_of_the_last_lap(write: Any, after: Any) -> None:
    race = small_race(
        {"7": [(100, GF), (400, FF), *after]}, order=["1;7;GT;Classified;2;400"]
    )
    page = write(_load(race, source=_blank_time(race, ("7", 2))))
    assert "Duration Unknown" in page.header


def test_a_retired_car_does_not_hide_the_duration(write: Any) -> None:
    cars = {**CARS, "3": [(110, GF), (190, GF)]}
    race = small_race(cars, order=ORDER)
    page = write(_load(race, source=_blank_time(race, ("3", 2))))
    assert "Duration 4 min" in page.header
    # Without a flag, that lap could be the last one of the race.
    source = _blank_time(race, ("3", 2)).replace(b";Driver 3;GF;", b";Driver 3;;")
    assert "Duration Unknown" in write(_load(race, source=source)).header


def test_the_duration_needs_every_published_time(write: Any) -> None:
    race = small_race({}, order=["1;1;GT;Classified;2;600", "2;2;GT;Classified;2;0"])
    results = race.classification.replace(b";0:00:00.000;", b";;")
    page = write(_load(race, source=None, results_source=results))
    assert "Duration Unknown" in page.header and "Winner, GT 1" in page.header


#: Car 1 wins after four laps, and car 2 a little later.
WHOLE = {
    "1": [(100, GF), (200, SC), (300, GF), (400, FF)],
    "2": [(105, GF), (205, SC), (305, GF), (405, FF)],
}
WHOLE_ORDER = ["1;1;GT;Classified;4;400", "2;2;GT;Classified;4;405"]


def _cut(cars: dict[str, Any], laps: int) -> dict[str, Any]:
    return {car: rows[:laps] for car, rows in cars.items()}


def test_laps_that_stop_early_do_not_give_the_duration(write: Any) -> None:
    whole = small_race(WHOLE, order=WHOLE_ORDER)
    assert "Duration 7 min" in write(_load(whole)).header
    page = write(_load(small_race(_cut(WHOLE, 3), order=WHOLE_ORDER)))
    assert "Duration Unknown. The last known crossing is after 5 min" in page.header
    # Other safety cars can have come later.
    assert "Up to the last known lap: Safety car × 1" in page.header


def test_a_quiet_race_that_stops_early_is_not_said_quiet(write: Any) -> None:
    cars = {car: [(t, GF) for t, _ in rows[:3]] for car, rows in WHOLE.items()}
    page = write(_load(small_race(cars, order=WHOLE_ORDER)))
    assert "Up to the last known lap: None recorded" in page.header


def test_one_car_that_stops_early_is_enough_for_a_doubt(write: Any) -> None:
    cars = {**WHOLE, "2": WHOLE["2"][:3]}
    late = [WHOLE_ORDER[0], "2;2;GT;Classified;4;520"]
    assert "Duration Unknown" in write(_load(small_race(cars, order=late))).header
    # Its published time shows that it was not the last one over the line.
    early = [WHOLE_ORDER[0], "2;2;GT;Classified;4;399"]
    assert "Duration 7 min" in write(_load(small_race(cars, order=early))).header


@pytest.mark.parametrize("status", ["Retired", "Not classified"])
def test_a_car_that_is_not_classified_does_not_hide_the_duration(
    write: Any, status: str
) -> None:
    cars = {**WHOLE, "3": [(110, GF), (210, SC)]}
    order = [*WHOLE_ORDER, f"3;3;GT;{status};3;320"]
    assert "Duration 7 min" in write(_load(small_race(cars, order=order))).header


def test_a_retired_car_can_miss_the_time_and_flag_of_its_last_lap(write: Any) -> None:
    cars = {**WHOLE, "3": [(110, GF), (210, SC)]}
    race = small_race(cars, order=[*WHOLE_ORDER, "3;3;GT;Retired;2;210"])
    source = _blank_time(race, ("3", 2)).replace(b";Driver 3;SC;", b";Driver 3;;")
    page = write(_load(race, source=source))
    assert "Duration 7 min" in page.header
    assert "Safety car × 1 (2 min)" in page.header


def test_without_a_classification_the_flag_tells_the_end(write: Any) -> None:
    race = small_race(WHOLE)
    assert "Duration 7 min" in write(_load(race, results_source=None)).header
    race = small_race(_cut(WHOLE, 3))
    page = write(_load(race, results_source=None))
    assert "Duration Unknown" in page.header


def test_an_early_classification_does_not_tell_the_end(
    archive: Any, write: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    order = ["1;1;GT;Classified;3;300", "2;2;GT;Classified;3;305"]
    files = small_race(_cut(WHOLE, 3), order=order)
    monkeypatch.setattr(
        client,
        "download",
        lambda url: files.classification if "Class" in url else files.analysis,
    )
    archive("Race (Interim)")
    assert "Duration Unknown" in write(_race(weather=False)).header


def test_a_result_counted_back_keeps_the_duration(write: Any) -> None:
    cars = {
        "1": [(100, GF), (200, GF), (300, RF)],
        "2": [(105, GF), (205, GF), (305, RF)],
    }
    order = ["1;1;GT;Classified;2;200", "2;2;GT;Classified;2;205"]
    assert "Duration 5 min" in write(_load(small_race(cars, order=order))).header


# --- which clock to believe --------------------------------------------------
def _without_cells(source: bytes, lap: tuple[str, int], *names: str) -> bytes:
    """The laps without some cells of one of them."""
    header, *rows = source.decode().split("\n")
    places = [header.split(";").index(name) for name in names]
    lines = []
    for row in rows:
        cells = row.split(";")
        if (cells[0], int(cells[1])) == lap:
            cells = ["" if i in places else cell for i, cell in enumerate(cells)]
        lines.append(";".join(cells))
    return "\n".join([header, *lines]).encode()


#: The clock stops for 3780 s after the red flag.
STOPPED = {
    "1": [(100, GF), (200, SC), (300, RF), (3900, SC), (4000, FF)],
    "2": [(105, GF), (205, SC), (305, RF), (3905, SC), (4070, FF)],
}


@pytest.mark.parametrize("published", ["290", "4070", ""])
def test_a_retired_car_does_not_shorten_a_race_that_was_stopped(
    write: Any, published: str
) -> None:
    order = ["1;1;GT;Classified;5;220", f"2;2;GT;Retired;5;{published or 0}"]
    race = small_race(STOPPED, order=order)
    results = race.classification
    if not published:
        results = results.replace(b";0:00:00.000;", b";;")
    cells = ["LAP_TIME", "ELAPSED", "FLAG_AT_FL"]
    source = _stopped_clock(race, 305, 3780)
    # The time of day tells when that car crossed the line. Else nothing does.
    for lost, text in ((cells, "1 h 08 min"), ([*cells, "HOUR"], "Unknown")):
        laps = _without_cells(source, ("2", 5), *lost)
        page = write(_load(race, source=laps, results_source=results))
        assert f"Duration {text}" in page.header


def test_a_missing_last_lap_can_be_later_than_its_published_time(write: Any) -> None:
    order = ["1;1;GT;Classified;5;220", "2;2;GT;Classified;5;290"]
    race = small_race({**STOPPED, "2": STOPPED["2"][:4]}, order=order)
    page = write(_load(race, source=_stopped_clock(race, 305, 3780)))
    assert "Duration Unknown" in page.header


def test_a_retired_car_without_a_published_time_hides_the_duration(write: Any) -> None:
    cars = {"1": WHOLE["1"], "2": [*WHOLE["2"][:3], (500, GF)]}
    race = small_race(cars, order=[WHOLE_ORDER[0], "2;2;GT;Retired;4;0"])
    results = race.classification.replace(b";0:00:00.000;", b";;")
    source = _without_cells(_blank_time(race, ("2", 4)), ("2", 4), "FLAG_AT_FL")
    page = write(_load(race, source=source, results_source=results))
    assert "Duration Unknown" in page.header


def test_a_retired_car_with_real_published_times_keeps_the_duration(write: Any) -> None:
    order = ["1;1;GT;Classified;5;4000", "2;2;GT;Retired;4;3905"]
    race = small_race({**STOPPED, "2": STOPPED["2"][:4]}, order=order)
    page = write(_load(race, source=_stopped_clock(race, 305, 3780)))
    assert "Duration 1 h 07 min" in page.header


def test_the_lap_times_tell_a_stoppage_that_the_time_of_day_misses(write: Any) -> None:
    cars = {"1": [(100, SC), (200, RF)], "2": [(3900, SC), (4000, FF)]}
    order = ["1;2;GT;Classified;2;4000", "2;1;GT;Retired;2;200"]
    race = small_race(cars, order=order)
    source = _without_cells(_stopped_clock(race, 200, 3710), ("2", 1), "HOUR")
    page = write(_load(race, source=source))
    assert "Safety car × 2" in page.header and "Duration 1 h 07 min" in page.header


def test_the_time_of_day_replaces_missing_lap_times(write: Any) -> None:
    cars = {car: laps[1:4] for car, laps in STOPPED.items()}
    race = small_race(cars, order=["1;1;GT;Classified;3;190", "2;2;GT;Retired;3;195"])
    source = _stopped_clock(race, 305, 3710)
    for car in cars:
        source = _without_cells(source, (car, 3), "LAP_TIME")
    page = write(_load(race, source=source))
    assert "Duration 1 h 05 min" in page.header and "Safety car × 2" in page.header


@pytest.mark.parametrize("lost", ["HOUR", "LAP_TIME"])
def test_the_other_clocks_give_a_missing_elapsed_time(write: Any, lost: str) -> None:
    cars = {
        "1": [(100, GF), (200, SC), (380, SC), (470, GF), (570, FF)],
        "2": [(105, GF), (260, GF), (360, SC), (475, GF), (575, FF)],
    }
    race = small_race(cars, order=["1;1;GT;Classified;5;570", "2;2;GT;Retired;5;575"])
    source = race.analysis
    for lap in (2, 3):
        source = _without_cells(source, ("2", lap), "ELAPSED", lost)
    assert "Safety car × 2 (3 min)" in write(_load(race, source=source)).header


def test_one_wrong_lap_time_changes_nothing(write: Any) -> None:
    race = small_race(WHOLE, order=WHOLE_ORDER)
    lap = b"2;4;0:01:40.000;"
    source = race.analysis.replace(lap, b"2;4;0:11:40.000;")
    assert source != race.analysis
    page = write(_load(race, source=source))
    assert "Duration 7 min" in page.header and "Safety car × 1" in page.header

    race = small_race({**WHOLE, "3": [(205, SC)]}, order=WHOLE_ORDER)
    source = race.analysis.replace(b"3;1;0:03:25.000;", b"3;1;0:05:45.000;")
    assert source != race.analysis
    page = write(_load(race, source=source))
    assert "Duration 7 min" in page.header and "Safety car × 1" in page.header


def test_one_wrong_elapsed_time_changes_nothing(write: Any) -> None:
    race = small_race(WHOLE, order=WHOLE_ORDER)
    for lap, right in ((1, b"0:01:45"), (2, b"0:03:25"), (4, b"0:06:45")):
        for wrong in (b"0:02:25", b"0:17:00", b"1:07:00"):
            cell = b";" + right + b".000;GT"
            source = race.analysis.replace(cell, b";" + wrong + b".000;GT")
            assert source != race.analysis, lap
            header = write(_load(race, source=source)).header
            assert "Duration 7 min" in header and "Safety car × 1" in header


def test_a_wrong_elapsed_time_does_not_hide_a_safety_car(write: Any) -> None:
    cars = {
        "1": [(100, GF), (200, SC), (300, GF), (400, FF)],
        "2": [(105, GF), (210, GF), (250, SC), (330, GF)],
    }
    race = small_race(cars, order=["1;1;GT;Classified;4;400", "2;2;GT;Retired;4;330"])
    for date in ("2021-06-12", None):
        source = race.analysis.replace(b";0:03:20.000;GT", b";0:03:40.000;GT")
        assert source != race.analysis
        assert "Safety car × 2" in write(_load(race, source=source, date=date)).header


def test_a_stoppage_before_the_first_crossing(write: Any) -> None:
    flags = [RF, SC, GF, FF]
    cars = {
        car: [(t + 3600, f) for (t, _), f in zip(laps, flags, strict=True)]
        for car, laps in WHOLE.items()
    }
    order = ["1;1;GT;Classified;4;400", "2;2;GT;Classified;4;405"]
    race = small_race(cars, order=order)
    source = _stopped_clock(race, 0, 3600)
    header = write(_load(race, source=source)).header
    assert "Duration 1 h 07 min" in header
    assert "Red flag × 1, Safety car × 1" in header
    source = _without_cells(source, ("1", 1), "LAP_TIME")
    assert "Duration Unknown" in write(_load(race, source=source)).header


def test_a_wrong_lap_time_without_a_time_of_day_after_a_stoppage(write: Any) -> None:
    order = ["1;1;GT;Classified;5;220", "2;2;GT;Classified;5;290"]
    race = small_race(STOPPED, order=order)
    source = without_column(_stopped_clock(race, 305, 3780), "HOUR")
    header = write(_load(race, source=source)).header
    assert "Duration 1 h 08 min" in header and "Safety car × 2" in header
    source = source.replace(b"1;3;0:01:40.000;", b"1;3;0:16:40.000;")
    header = write(_load(race, source=source)).header
    assert "Duration Unknown" in header and " × " not in header


def test_a_time_of_day_that_goes_back_is_not_the_next_day(write: Any) -> None:
    race = small_race(WHOLE, order=WHOLE_ORDER)
    source = _without_cells(race.analysis, ("2", 4), "ELAPSED", "LAP_TIME")
    source = source.replace(b";14:06:45.000;", b";14:03:45.000;")
    assert "Duration Unknown" in write(_load(race, source=source)).header


def test_a_stoppage_without_any_elapsed_time_after_it(write: Any) -> None:
    cars = {
        "1": [(100, GF), (200, RF), (3900, FF)],
        "2": [(105, GF), (205, RF), (4000, FF)],
    }
    order = ["1;1;GT;Classified;3;190", "2;2;GT;Retired;3;290"]
    race = small_race(cars, order=order)
    source = _stopped_clock(race, 205, 3710)
    for car in cars:
        source = _without_cells(source, (car, 3), "ELAPSED")
    assert "Duration 1 h 07 min" in write(_load(race, source=source)).header
    source = _without_cells(source, ("2", 3), "HOUR", "LAP_TIME", "FLAG_AT_FL")
    assert "Duration Unknown" in write(_load(race, source=source)).header


def test_the_time_of_day_completes_the_lap_times(write: Any) -> None:
    cars = {
        "1": [(100, SC), (300, SC), (400, GF), (500, FF)],
        "2": [(200, GF), (505, FF)],
    }
    race = small_race(cars, order=["1;1;GT;Classified;4;500", "2;2;GT;Retired;2;505"])
    source = _without_cells(_without_times(race), ("2", 1), "LAP_TIME")
    page = write(_load(race, source=source))
    assert "Duration 8 min" in page.header and "Safety car × 2 (3 min)" in page.header


def test_two_clocks_with_different_holes_complete_each_other(write: Any) -> None:
    order = ["1;1;GT;Classified;5;220", "2;2;GT;Classified;5;290"]
    race = small_race(STOPPED, order=order)
    source = _without_cells(_stopped_clock(race, 305, 3780), ("2", 1), "HOUR")
    source = _without_cells(source, ("1", 3), "LAP_TIME")
    page = write(_load(race, source=source))
    assert "Duration 1 h 08 min" in page.header and "Safety car × 2" in page.header


def test_laps_longer_than_the_race_show_that_its_start_is_missing(write: Any) -> None:
    order = ["1;1;GT;Classified;5;220", "2;2;GT;Classified;5;290"]
    race = small_race(STOPPED, order=order)
    header, *rows = _stopped_clock(race, 305, 3780).decode().split("\n")
    rows = [row for row in rows if row.split(";")[1] in "45"]
    page = write(_load(race, source="\n".join([header, *rows]).encode()))
    assert "Duration Unknown" in page.header


def test_two_wrong_times_of_day_give_no_number(write: Any) -> None:
    cars = {
        "1": [(100, GF), (200, SC), (300, GF), (400, FF)],
        "2": [(105, GF), (210, GF), (250, SC), (330, FF)],
    }
    race = small_race(cars, order=["1;1;GT;Classified;4;400", "2;2;GT;Retired;4;330"])
    source = race.analysis
    for right, wrong in ((b"14:03:20", b"14:04:20"), (b"14:05:00", b"14:06:00")):
        assert right in source
        source = source.replace(right, wrong)
    header = write(_load(race, source=source)).header
    assert " × " not in header and "Duration Unknown" in header


def test_one_wrong_time_of_day_is_ignored(write: Any) -> None:
    race = small_race(WHOLE, order=WHOLE_ORDER)
    source = race.analysis.replace(b"14:03:25.000", b"14:09:25.000")
    assert source != race.analysis
    header = write(_load(race, source=source)).header
    assert "Safety car × 1 (2 min)" in header and "Duration 7 min" in header


@pytest.mark.parametrize("hour", [b"08", b"14", b"15", b"17"])
def test_a_time_of_day_to_the_minute_does_not_give_a_crossing(
    write: Any, hour: bytes
) -> None:
    race = small_race(WHOLE, order=WHOLE_ORDER)
    source = re.sub(rb";14:(\d\d):\d\d\.000;", rb";" + hour + rb":\1;", race.analysis)
    assert "Duration 7 min" in write(_load(race, source=source)).header
    source = _without_cells(source, ("2", 4), "ELAPSED", "LAP_TIME")
    assert "Duration Unknown" in write(_load(race, source=source)).header


def test_a_result_with_fewer_laps_does_not_time_the_last_one(write: Any) -> None:
    cars = {**WHOLE, "2": [*WHOLE["2"][:3], (500, GF)]}
    race = small_race(cars, order=[WHOLE_ORDER[0], "2;2;GT;Retired;3;305"])
    source = _without_cells(_blank_time(race, ("2", 4)), ("2", 4), "FLAG_AT_FL")
    assert "Duration Unknown" in write(_load(race, source=source)).header


def test_a_late_time_of_a_classified_car_can_be_a_penalty(write: Any) -> None:
    race = small_race(WHOLE, order=[WHOLE_ORDER[0], "2;2;GT;Classified;4;435"])
    assert "Duration 7 min" in write(_load(race)).header


def test_clocks_that_disagree_do_not_give_a_time(write: Any) -> None:
    race = small_race(WHOLE, order=WHOLE_ORDER)
    source = _without_cells(race.analysis, ("2", 4), "ELAPSED")
    assert "Duration 7 min" in write(_load(race, source=source)).header
    source = source.replace(b";14:06:45.000;", b";14:09:45.000;")
    assert "Duration Unknown" in write(_load(race, source=source)).header


# --- neutralisations without a time -----------------------------------------
@pytest.mark.parametrize("flag", [RF, GF, FCY, "XX"])
def test_a_lap_without_a_time_can_split_a_neutralisation(write: Any, flag: str) -> None:
    race = small_race(
        {"7": [(100, SC), (200, flag), (300, SC), (400, FF)]},
        order=["1;7;GT;Classified;4;400"],
    )
    page = write(_load(race, source=_blank_time(race, ("7", 2))))
    assert "Safety car (number and duration unknown)" in page.header
    assert " × " not in page.header and " min)" not in page.header


@pytest.mark.parametrize("flag", [SC, FF])
def test_the_end_of_the_last_neutralisation_needs_a_time(write: Any, flag: str) -> None:
    race = small_race(
        {"7": [(100, FCY), (200, GF), (300, SC), (400, SC), (700, flag)]},
        order=["1;7;GT;Classified;5;700"],
    )
    page = write(_load(race, source=_blank_time(race, ("7", 5))))
    assert "Safety car (number and duration unknown)" in page.header
    assert "Full course yellow × 1 (2 min)" in page.header


def test_two_laps_without_a_time_keep_their_order(write: Any) -> None:
    # Car 2 saw green, then a safety car again: there were two of them.
    cars = {
        "1": [(100, SC), (200, SC), (300, GF), (400, GF), (500, FF)],
        "2": [(105, SC), (190, GF), (250, SC), (405, GF), (505, FF)],
    }
    order = ["1;1;GT;Classified;5;500", "2;2;GT;Classified;5;505"]
    race = small_race(cars, order=order)
    source = _blank_time(race, ("2", 2), ("2", 3))
    page = write(_load(race, source=source))
    assert "Safety car (number and duration unknown)" in page.header
    assert " × " not in page.header


def test_two_laps_without_a_time_can_follow_the_known_periods(write: Any) -> None:
    cars = {
        "1": [(100, GF), (200, SC), (300, GF), (400, GF), (500, FF)],
        "2": [(105, GF), (205, SC), (305, GF), (405, GF), (505, FF)],
    }
    order = ["1;1;GT;Classified;5;500", "2;2;GT;Classified;5;505"]
    race = small_race(cars, order=order)
    page = write(_load(race, source=_blank_time(race, ("2", 2), ("2", 3))))
    assert "Safety car × 1 (2 min)" in page.header


def test_every_neutralisation_is_named(write: Any) -> None:
    laps = [(100, GF), (200, SC), (320, GF), (400, FCY), (460, RF), (800, GF)]
    cars = {"1": [*laps, (900, FF)], "2": [(t + 5, f) for t, f in [*laps, (900, FF)]]}
    race = small_race(cars, order=["1;1;GT;Classified;7;900"])
    page = write(_load(race, source=_blank_time(race, ("1", 5), ("2", 5))))
    assert "Red flag (number and duration unknown)" in page.header
    assert "Safety car × 1 (2 min)" in page.header
    assert "Full course yellow (number and duration unknown)" in page.header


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
