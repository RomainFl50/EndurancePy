"""Synthetic edge cases for the Al Kamel CSV parsers."""

from __future__ import annotations

import pandas as pd
import pytest

from endurancepy._types import (
    LAPS_COLUMNS,
    LAPS_COMPAT_COLUMNS,
    RESULTS_COLUMNS,
    WEATHER_COLUMNS,
)
from endurancepy.alkamel.analysis import read_analysis
from endurancepy.alkamel.classification import read_classification
from endurancepy.alkamel.headers import read_alkamel_csv
from endurancepy.alkamel.timeparse import parse_duration, parse_elapsed
from endurancepy.alkamel.weather import read_weather


def test_exact_durations() -> None:
    assert parse_duration("262.143") == pd.Timedelta(milliseconds=262143)
    assert parse_duration(" -1:02,030 ") == -pd.Timedelta(milliseconds=62030)
    assert parse_elapsed("25:10:01.123456789") == pd.Timedelta(
        hours=25, minutes=10, seconds=1, nanoseconds=123456789
    )


@pytest.mark.parametrize(
    "value",
    [
        None,
        pd.NA,
        float("nan"),
        "",
        "inf",
        "1e20",
        "9" * 5000,
        "1:-5",
        "--1",
        "1:60",
        "1:60:00",
        "1.5:02",
        "1:02:03:04",
        "bad",
    ],
)
def test_invalid_duration(value: object) -> None:
    assert pd.isna(parse_duration(value))


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "cp1252"])
@pytest.mark.parametrize("sep", [";", ",", "\t"])
def test_csv_dialects(encoding: str, sep: str) -> None:
    data = (
        f' Team{sep} number\n "Caf\u00e9{sep} ""GT"""{sep}007{sep}\n'
        f'"multi\nline"{sep}7A\n'
    ).encode(encoding)
    frame = read_alkamel_csv(data)
    assert frame["NUMBER"].tolist() == ["007", "7A"]
    assert frame["TEAM"].tolist() == [f'Caf\u00e9{sep} "GT"', "multi\nline"]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"\xef\xbb\xbf  <!doctype html>\n<html>", "HTML"),
        (b"<html>\n<body>Oops</body>", "HTML"),
        (b"NUMBER; number\n7;8", "NUMBER"),
        (b"NUMBER;NUMBER\n7;8", "NUMBER"),
        (b"NUMBER;TEAM\n007;GT;unexpected", "line 2"),
        (b'NUMBER;TEAM\n007;"cut off', "line 2"),
        (b"NUMBER;TEAM\n007;A\x00B", "NUL"),
    ],
)
def test_invalid_csv(data: bytes, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        read_alkamel_csv(data)


def test_no_header() -> None:
    with pytest.raises(pd.errors.EmptyDataError):
        read_alkamel_csv(b"\xef\xbb\xbf \n")


@pytest.mark.parametrize("row", [b"", b"007;"])
def test_typed_empty_or_partial_input(row: bytes) -> None:
    for frame, schema in [
        (read_classification(b"NUMBER;FL_TIME;TOTAL_TIME\n" + row), RESULTS_COLUMNS),
        (
            read_analysis(b"NUMBER;LAP_TIME;PIT_TIME\n" + row),
            {**LAPS_COLUMNS, **LAPS_COMPAT_COLUMNS},
        ),
        (read_weather(b"TIME_UTC_SECONDS;AIR_TEMP\n" + row), WEATHER_COLUMNS),
    ]:
        assert len(frame) == int(bool(row))
        assert frame.dtypes.astype(str).to_dict() == schema


def test_missing_identity_does_not_change_the_leader() -> None:
    laps = read_analysis(
        b"NUMBER;LAP_NUMBER;ELAPSED;CLASS\n"
        b";1;10;GT\n7;1;90;GT\n007;1;89;\n7A;1;91;GT\n8;;92;GT\n9;0;0;GT"
    ).set_index("CarNumber")
    assert laps.loc["7", "Position"] == 2
    assert laps.loc["7", "GapToLeader"] == pd.Timedelta(seconds=1)
    assert laps.loc["7", "GapToLeaderInClass"] == pd.Timedelta(0)
    assert laps.loc["7A", "PositionInClass"] == 2
    assert pd.isna(laps.loc["007", "PositionInClass"])
    assert laps["Position"].isna().sum() == 3
    assert laps["GapToLeader"].isna().sum() == 3


def test_tied_retired_and_lapped_cars_at_midnight() -> None:
    laps = read_analysis(
        b"NUMBER;LAP_NUMBER;ELAPSED;HOUR\n"
        b"007;1;23:59:59;23:59:59\n7;1;23:59:59;23:59:59\n"
        b"007;2;24:01:00;00:01:00\n7A;1;24:02:00;24:02:00"
    )
    assert laps["Position"].tolist() == [1, 1, 1, 3]
    assert laps["PositionInClass"].isna().all()
    assert laps["Hour"].iloc[1] == pytest.approx(1 / 60)
    assert laps["Hour"].iloc[-1] == pytest.approx(2 / 60)
    assert laps["Time"].iloc[-1] == pd.Timedelta(hours=24, minutes=2)
    assert laps["GapToLeader"].iloc[-1] == pd.Timedelta(seconds=121)


def test_repeated_pit_lap_and_missing_out_lap() -> None:
    laps = read_analysis(
        b"NUMBER;LAP_NUMBER;ELAPSED;LAP_TIME;CROSSING_FINISH_LINE_IN_PIT;"
        b"PIT_TIME;FLAG_AT_FL\n"
        b"7;1;90;90;B;;GF\n7;1;90;90;B;;GF\n7;3;270;90;;;GF\n"
        b"7;4;;90;B;;GF\n7;5;450;90;;5;GF"
    )
    assert laps["Stint"].tolist() == [1, 2, 2, 3]
    assert laps["PitOutTime"].isna().tolist() == [True, True, True, False]
    assert laps["IsAccurate"].tolist() == [False, True, False, False]


def test_conflicting_laps_are_ambiguous() -> None:
    with pytest.raises(ValueError, match="duplicate|Duplicate"):
        read_analysis(b"NUMBER;LAP_NUMBER;ELAPSED\n007;1;90\n007;1;91")


def test_sector_fallback_and_decimal_comma() -> None:
    laps = read_analysis(
        b"NUMBER;S1;S1_SECONDS;KPH;S2_SECONDS;S3_SECONDS\n"
        b"7;28.5;;172,5;28,7;inf\n8;27;27.1;165;30;31"
    )
    assert laps["Sector1Time"].tolist() == [
        pd.Timedelta(milliseconds=28500),
        pd.Timedelta(milliseconds=27100),
    ]
    assert laps["LapAvgSpeed"].iloc[0] == 172.5
    assert laps["Sector2Time"].iloc[0] == pd.Timedelta(milliseconds=28700)
    assert pd.isna(laps["Sector3Time"].iloc[0])


def test_classification_ties_and_unplaced_cars() -> None:
    results = read_classification(
        b"NUMBER;POS;CLASS;LAPS;STATUS;TIME\n"
        b"007;1;GT;4;;1'20,123\n7;1;GT;4;;\n7A;3;GT;3;;\n"
        b"8;;GT;0;DNS;\n9;DNF;GT;1;Retired;"
    )
    assert results["CarNumber"].tolist() == ["007", "7", "7A", "8", "9"]
    assert results["PositionInClass"].iloc[:3].tolist() == [1, 1, 3]
    assert results["ClassifiedPositionInClass"].iloc[3:].isna().all()
    assert results["BestLapTime"].iloc[0] == pd.Timedelta(milliseconds=80123)


def test_invalid_classification_counters() -> None:
    results = read_classification(
        b"NUMBER;POSITION;LAPS\n7;1.5;2.5\n8;inf;-1\n9;0;1e30"
    )
    assert results[["Position", "Laps"]].isna().all().all()


def test_weather_invalid_epoch_and_decimal_comma() -> None:
    weather = read_weather(b"TIME_UTC_SECONDS;AIR_TEMP\n10;6,1\ninf;8\n1e30;inf\n70;9")
    assert weather["Time"].iloc[3] == pd.Timedelta(seconds=60)
    assert weather["Time"].iloc[1:3].isna().all()
    assert weather["AirTemp"].iloc[0] == 6.1
    assert pd.isna(weather["AirTemp"].iloc[2])


def test_quoted_header_and_unnamed_first_field() -> None:
    data = b'NUMBER,"unused;field",TEAM\n007,X,GT'
    assert read_alkamel_csv(data)["NUMBER"].tolist() == ["007"]
    data = b"\tNUMBER\tTEAM\n\t007\tGT"
    assert read_alkamel_csv(data)["NUMBER"].tolist() == ["007"]


def test_invalid_racing_times_do_not_count_as_fast_laps() -> None:
    laps = read_analysis(
        b"NUMBER;LAP_TIME;FLAG_AT_FL;S1;S2;S3\n"
        b"7;-123;GF;;;\n8;0;GF;;;\n"
        b"9;90;GF;9000000000;9000000000;9000000000"
    )
    assert laps["LapTime"].iloc[:2].isna().all()
    assert not laps["IsAccurate"].iloc[:2].any()
    assert laps["Sector1Time"].isna().all()


def test_unrepresentable_weather_interval() -> None:
    weather = read_weather(b"TIME_UTC_SECONDS\n-9000000000\n9000000000")
    assert weather["Time"].iloc[0] == pd.Timedelta(0)
    assert pd.isna(weather["Time"].iloc[1])


def test_pit_crossings_and_following_durations() -> None:
    laps = read_analysis(
        b"NUMBER;LAP_NUMBER;ELAPSED;LAP_TIME;CROSSING_FINISH_LINE_IN_PIT;PIT_TIME\n"
        b"007;4;400;100;;31\n007;1;100;100;;5\n007;3;300;100;B;24\n"
        b"007;2;200;100;B;\n007;5;500;100;B;\n007;6;600;100;;\n"
        b"007;7;700;100;B;\n7;1;100;100;;9"
    )
    # Initial outing, consecutive B crossings, a crossing with no reported
    # duration and a retirement. After sorting, car 7 cannot supply 007's time.
    assert laps["Stint"].tolist() == [1, 1, 2, 3, 3, 4, 4, 1]
    assert laps["PitInTime"].dropna().dt.total_seconds().tolist() == [
        200,
        300,
        500,
        700,
    ]
    assert laps["PitTime"].dropna().index.tolist() == [1, 2]
    assert laps["PitTime"].dropna().dt.total_seconds().tolist() == [24, 31]
    assert laps["PitOutTime"].dropna().index.tolist() == [0, 2, 3, 5, 7]


def test_unpaired_pit_time_is_only_an_outing_when_crossings_are_recorded() -> None:
    laps = read_analysis(
        b"NUMBER;LAP_NUMBER;ELAPSED;LAP_TIME;CROSSING_FINISH_LINE_IN_PIT;PIT_TIME\n"
        b"7;1;90;90;;\n7;2;180;90;;25\n7;3;270;90;B;30\n7;4;360;90;;"
    )
    assert laps["PitInTime"].dropna().index.tolist() == [2]
    assert laps["PitTime"].iloc[2] == pd.Timedelta(seconds=30)
    assert laps["PitOutTime"].dropna().index.tolist() == [1, 3]


def test_pit_duration_without_crossing_column_requires_adjacent_laps() -> None:
    laps = read_analysis(
        b"NUMBER;LAP_NUMBER;ELAPSED;LAP_TIME;PIT_TIME\n"
        b"7;1;90;90;5\n7;2;180;90;25\n7;4;360;90;30"
    )
    assert laps["PitInTime"].dropna().index.tolist() == [0]
    assert laps["PitTime"].iloc[0] == pd.Timedelta(seconds=25)
    assert laps["Stint"].tolist() == [1, 2, 2]


def test_best_lap_respects_source_markers_including_session_best() -> None:
    laps = read_analysis(
        b"NUMBER;LAP_NUMBER;LAP_TIME;LAP_IMPROVEMENT\n"
        b"7;1;90;3\n7;2;89;0\n8;1;93;2\n9;1;95;0"
    )
    assert laps["IsPersonalBest"].tolist() == [True, False, True, False]
    assert laps.pick_fastest()["LapNumber"] == 1
    assert laps.pick_fastest(only_by_time=True)["LapNumber"] == 2


@pytest.mark.parametrize("markers", [False, True])
def test_missing_markers_differ_from_a_session_without_valid_lap(markers: bool) -> None:
    data = b"NUMBER;LAP_NUMBER;LAP_TIME"
    if markers:
        data += b";LAP_IMPROVEMENT"
    for row in [b"7;1;95", b"7;2;90", b"8;1;93", b"9;1;"]:
        data += b"\n" + row + (b";0" if markers else b"")
    best = read_analysis(data)["IsPersonalBest"]
    assert best.eq(False).all() if markers else best.isna().all()


def test_wide_classification_crew_in_numeric_slot_order() -> None:
    result = read_classification(
        b"POS;NUMBER;DRIVER2_SECONDNAME;DRIVER1_FIRSTNAME;DRIVER1_SECONDNAME;"
        b"DRIVER6_FIRSTNAME;DRIVER1_SHORTNAME;DRIVER2_FIRSTNAME\n"
        b"1;007;TWO;A;ONE;C;ONE;B\n2;7;THREE;;;;;"
    )
    assert result["Crew"].tolist() == ["A ONE; B TWO; C", "THREE"]


def test_entirely_empty_pit_time_still_counts_crossing() -> None:
    laps = read_analysis(
        b"NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;CROSSING_FINISH_LINE_IN_PIT;PIT_TIME\n"
        b"7;1;90;90;B;\n7;2;90;180;;\n"
    )
    assert str(laps["PitTime"].dtype) == "timedelta64[ns]"
    assert laps["PitTime"].isna().all()
    assert (
        laps["PitInTime"].iloc[0]
        == laps["PitOutTime"].iloc[1]
        == pd.Timedelta(seconds=90)
    )
    assert laps["Stint"].tolist() == [1, 2]


def test_unclassified_retirement_has_no_class_position() -> None:
    results = read_classification(
        b"NUMBER;POSITION;CLASS;LAPS;STATUS\n7;1;GT;4;Classified\n8;;GT;3;Retired"
    )
    retired = results.iloc[1]
    assert retired["Status"] == "Retired"
    assert retired["Laps"] == 3
    assert pd.isna(retired["Position"])
    assert pd.isna(retired["PositionInClass"])
    assert pd.isna(retired["ClassifiedPositionInClass"])


@pytest.mark.parametrize(
    "status",
    ["Retired", "Not classified", "Excluded", "Not started", "DNF", "DNS", "DSQ"],
)
def test_numeric_result_order_does_not_invent_a_class_rank(status: str) -> None:
    results = read_classification(
        (
            "NUMBER;POSITION;CLASS;STATUS\n7;1;GT;Classified\n"
            f"8;2;GT;{status}\n9;3;GT;Classified"
        ).encode()
    )
    assert results["Position"].tolist() == [1, 2, 3]
    assert pd.isna(results.loc[1, "PositionInClass"])
    assert pd.isna(results.loc[1, "ClassifiedPositionInClass"])
    assert results.loc[2, "PositionInClass"] == 2
