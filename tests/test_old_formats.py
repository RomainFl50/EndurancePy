"""Files of the archive that do not follow the usual names or columns."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.alkamel.discovery import ResultFile, _parse_path
from endurancepy.alkamel.discovery import resolve_session_files as resolve
from endurancepy.alkamel.weather import read_weather
from endurancepy.exceptions import SessionNotAvailableError
from invented_race import small_race, without_column

_EVENT = "Results/08_2013/03_LAC VERT"
_RACE = f"{_EVENT}/35_ELMS/201307201630_Race"


def _files(*paths: str, session: str = "Race") -> dict[str, str]:
    records = [record for path in paths if (record := _parse_path(path))]
    assert len(records) == len(paths)
    found = resolve(records, event="Lac Vert", session=session)
    return {kind: file.path.removeprefix(f"{_RACE}/") for kind, file in found.items()}


# --- names --------------------------------------------------------------------
@pytest.mark.parametrize(
    "hours",
    [("1 Hour", "2 Hours", "3 Hours"), ("1H", "2H", "3H"), ("9 hours", "10h", "11 H")],
)
def test_the_last_hour_is_chosen_however_it_is_written(hours: tuple[str, ...]) -> None:
    names = [f"{hour}/05_Classification_Race_{hour}.CSV" for hour in hours]
    paths = [f"{_RACE}/{name}" for name in names]
    laps = f"{_RACE}/{hours[-1]}/23_Analysis_Race_ELMS.CSV"

    assert _files(*paths, laps)["classification"] == names[-1]


def test_an_early_classification_is_still_left_out() -> None:
    files = _files(
        f"{_RACE}/1 Hour/05_Classification_Race_1 Hour.CSV",
        f"{_RACE}/3 Hours/23_Analysis_Race_ELMS.CSV",
    )

    assert set(files) == {"analysis"}


def test_the_length_in_the_name_of_a_test_is_not_an_hour() -> None:
    name = "24_Classification_6 Hours Endurance Test Simulation.CSV"
    record = _parse_path(f"{_EVENT}/35_ELMS/201307201630_Test/{name}")

    assert isinstance(record, ResultFile)
    assert record.hour is None


def test_the_misspelt_analysis_is_found() -> None:
    assert _files(f"{_RACE}/23_Analsysis_Race.CSV") == {
        "analysis": "23_Analsysis_Race.CSV"
    }


def test_the_usual_name_is_preferred_to_the_misspelt_one() -> None:
    files = _files(f"{_RACE}/23_Analsysis_Race.CSV", f"{_RACE}/23_Analysis_Race.CSV")

    assert files == {"analysis": "23_Analysis_Race.CSV"}


def test_two_races_with_one_name_are_told_apart_by_their_date() -> None:
    paths = [
        f"{_EVENT}/{series}/{day}1400_Race/23_Analysis_Race.CSV"
        for series, day in (("509_ELMS", "20131020"), ("510_ELMS", "20131022"))
    ]

    with pytest.raises(SessionNotAvailableError) as error:
        _files(*paths)

    assert "'201310201400_Race' (2013-10-20 14:00)" in str(error.value)
    assert "with its date" in str(error.value)
    found = _files(*paths, session="201310221400_Race")
    assert "201310221400_Race" in found["analysis"]


# --- class and team -------------------------------------------------------------
_CROSSINGS = {
    "7": [(100.0, "GF"), (200.0, "GF")],
    "8": [(101.0, "GF"), (202.0, "GF")],
    "50": [(110.0, "GF"), (220.0, "GF")],
}
_ORDER = ["1;7;P1;Classified;2;200", "2;8;P1;Classified;2;202"]


def _laps(publish: Any, *blank: str) -> pd.DataFrame:
    files = small_race(_CROSSINGS, classes=dict.fromkeys(_CROSSINGS, "X"), order=_ORDER)
    publish(without_column(files.analysis, *blank), files.classification)
    session = ep.get_session(2024, "WEC", "Le Mans", "Race")
    session.load()
    return pd.DataFrame(session.laps)


def test_laps_without_a_class_take_the_one_of_the_classification(publish: Any) -> None:
    laps = _laps(publish, "CLASS")
    second = laps[laps["CarNumber"] == "8"].iloc[-1]

    assert second["Class"] == "P1"
    assert second["Team"] == "Team"
    assert second["PositionInClass"] == 2
    assert second["GapToLeaderInClass"] == pd.Timedelta(seconds=2)
    # The classification does not list this car: nothing is guessed.
    unlisted = laps[laps["CarNumber"] == "50"]
    assert unlisted[["Class", "Team", "PositionInClass"]].isna().all(axis=None)
    assert laps["Manufacturer"].isna().all()


def test_the_class_of_the_laps_is_kept(publish: Any) -> None:
    assert _laps(publish)["Class"].eq("X").all()


@pytest.mark.parametrize("restored", [False, True])
def test_new_results_change_the_class_they_gave(publish: Any, restored: bool) -> None:
    files = small_race(_CROSSINGS, order=_ORDER)
    publish(without_column(files.analysis, "CLASS"), files.classification)
    session = ep.get_session(2024, "WEC", "Le Mans", "Race")
    session.load()
    if restored:
        session = ep.get_session(2024, "WEC", "Le Mans", "Race")
        session.load()
    order = ["1;7;P2;Classified;2;200", "2;8;P1;Classified;2;202"]
    final = small_race(_CROSSINGS, order=order).classification
    session.load(laps=False, weather=False, results_source=final)
    second = session.laps[session.laps["CarNumber"] == "8"].iloc[-1]

    assert set(session.laps.pick_cars("7")["Class"]) == {"P2"}
    assert second["PositionInClass"] == 1
    assert second["GapToLeaderInClass"] == pd.Timedelta(0)


def test_a_car_listed_twice_with_two_classes_gets_none(publish: Any) -> None:
    files = small_race(_CROSSINGS, order=[*_ORDER, "3;8;P2;Classified;2;202"])
    publish(without_column(files.analysis, "CLASS"), files.classification)
    session = ep.get_session(2024, "WEC", "Le Mans", "Race")
    session.load()
    laps = session.laps

    assert laps.loc[laps["CarNumber"] == "7", "Class"].eq("P1").all()
    assert laps.loc[laps["CarNumber"] == "8", "Class"].isna().all()


# --- weather --------------------------------------------------------------------
def _weather(column: str, *values: str) -> pd.DataFrame:
    rows = [f"{1900000000 + 60 * i};{value};" for i, value in enumerate(values)]
    return read_weather("\n".join([f"TIME_UTC_SECONDS;{column};", *rows]).encode())


def test_rain_is_read_when_the_gauge_measures_it() -> None:
    rain = _weather("RAIN", "0", "0,06", "0.1", "7,5", "-1", "")["Rainfall"]

    assert rain.isna().tolist() == [False, True, False, False, True, True]
    assert rain.dropna().tolist() == [False, True, True]


@pytest.mark.parametrize(
    "values",
    [("-999", "-999"), ("0", "0", "0"), ("0", "0.06", "0.02"), ("0", "0.2", "0")],
)
def test_a_gauge_that_never_shows_rain_does_not_prove_a_dry_race(
    values: tuple[str, ...],
) -> None:
    assert _weather("RAIN", *values)["Rainfall"].isna().all()


@pytest.mark.parametrize(
    ("source", "column"),
    [
        ("AIR_TEMP", "AirTemp"),
        ("TRACK_TEMP", "TrackTemp"),
        ("HUMIDITY", "Humidity"),
        ("PRESSURE", "Pressure"),
    ],
)
def test_a_sensor_at_zero_gives_no_value(source: str, column: str) -> None:
    values = _weather(source, "0", "21.5", "0.0")[column]

    assert values.isna().tolist() == [True, False, True]


def test_no_wind_is_a_value() -> None:
    assert _weather("WIND_SPEED", "0", "3")["WindSpeed"].tolist() == [0, 3]


def test_the_report_gives_the_rain_without_the_other_sensors(tmp_path: Path) -> None:
    files = small_race(_CROSSINGS, order=_ORDER)
    weather = "TIME_UTC_SECONDS;AIR_TEMP;RAIN;\n1900000000;0;1;\n1900000060;0;1;"
    session = ep.get_session(2024, "WEC", "Le Mans", "Race")
    session.load(
        source=files.analysis,
        results_source=files.classification,
        weather_source=weather.encode(),
    )
    page = tmp_path / "race.html"
    ep.report(session, page)

    text = page.read_text(encoding="utf-8")
    assert "Rain recorded" in text
    assert "Weather unknown" not in text
