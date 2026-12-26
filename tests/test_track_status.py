"""Tests for the track-status timeline derived from laps."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.alkamel.analysis import read_analysis
from endurancepy.core import Laps
from endurancepy.reporting._header import _neutralisations
from endurancepy.reporting._race import read_race
from endurancepy.track_status import from_laps, status_for_flag

FIXTURE = Path(__file__).parent / "fixtures" / "analysis_sample.csv"


@pytest.fixture
def laps() -> Laps:
    return read_analysis(FIXTURE)


def test_status_for_flag_mapping() -> None:
    assert status_for_flag("GF") == "GreenFlag"
    assert status_for_flag("fcy") == "FullCourseYellow"
    assert status_for_flag(" sf ") == status_for_flag("SC") == "SafetyCar"
    assert status_for_flag("vsc") == "VirtualSafetyCar"
    assert status_for_flag("C60") == "Code60"
    assert status_for_flag("ZZ") == "ZZ"  # unknown passes through (upper-cased)


def test_safety_car_aliases_preserve_the_first_flag(laps: Laps) -> None:
    laps = laps.sort_values("Time").iloc[:4].copy()
    laps["TrackStatus"] = ["GF", "SF", "SC", "GF"]
    session = ep.get_session(2024, "WEC", "Le Mans", "Race")
    session._laps = laps
    ts = session.track_status
    assert ts["Status"].tolist() == ["GreenFlag", "SafetyCar", "GreenFlag"]
    assert ts["Message"].tolist() == ["GF", "SF", "GF"]
    assert session.laps.pick_track_status("SF").index.tolist() == [laps.index[1]]


def test_timeline_columns(laps: Laps) -> None:
    ts = from_laps(laps)
    assert list(ts.columns) == ["Time", "Status", "Message"]


def test_timeline_collapses_to_changes(laps: Laps) -> None:
    ts = from_laps(laps)
    # The fixture is green throughout except one FCY lap, so: GF -> FCY -> GF.
    assert list(ts["Status"]) == ["GreenFlag", "FullCourseYellow", "GreenFlag"]
    assert ts.iloc[1]["Message"] == "FCY"
    assert ts.iloc[1]["Time"] == pd.Timedelta(seconds=286.5)


def test_session_derives_track_status(laps: Laps) -> None:
    session = ep.get_session(2024, "WEC", "Le Mans", "Race")
    session._laps = laps  # injected until Session.load is implemented (2.5)
    ts = session.track_status
    assert list(ts["Status"]) == ["GreenFlag", "FullCourseYellow", "GreenFlag"]


# -- a session clock that stops under a red flag ------------------------------
#: Real seconds and flag of each crossing. The race is stopped at 330 s for 3600 s.
STOPPED = {
    "1": [(100, "GF"), (200, "SF"), (300, "RF"), (3990, "SF"), (4100, "GF")],
    "2": [(110, "GF"), (210, "SF"), (320, "RF"), (4000, "SF"), (4110, "FF")],
}
IN_ORDER = [
    *("GreenFlag", "SafetyCar", "RedFlag", "SafetyCar", "GreenFlag", "Chequered"),
]


def _stopped(*, hour: str = "%H:%M:%S", skip: tuple[tuple[str, int], ...] = ()) -> Laps:
    """The laps of ``STOPPED``, whose clock restarts 70 s before the last crossing.

    As at Spa in 2024, the first cars after the restart have a lower session time
    than the last ones before it.
    """
    rows = ["NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;HOUR;FLAG_AT_FL"]
    for car, crossings in STOPPED.items():
        before = 0
        for lap, (real, flag) in enumerate(crossings, 1):
            elapsed = real - 3680 if real > 330 else real
            now = pd.Timestamp("2024-05-11 13:00") + pd.Timedelta(seconds=real)
            clock = now.strftime(hour) if hour else ""
            if (car, lap) not in skip:
                rows.append(
                    f"{car};{lap};{pd.Timedelta(seconds=real - before)};"
                    f"{pd.Timedelta(seconds=elapsed)};{clock};{flag}".replace(
                        "0 days ", ""
                    )
                )
            before = real
    return read_analysis("\n".join(rows).encode())


def _laps(*rows: str) -> Laps:
    header = "NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;HOUR;FLAG_AT_FL"
    return read_analysis("\n".join([header, *rows]).encode())


def test_a_stopped_clock_does_not_split_the_periods() -> None:
    laps = _stopped()
    assert laps["LapStartDate"].isna().all()  # no date is needed
    ts = from_laps(laps)
    assert ts["Status"].tolist() == IN_ORDER


def test_time_stays_the_session_time_of_the_crossing() -> None:
    ts = from_laps(_stopped())
    assert ts["Time"].dt.total_seconds().tolist() == [100, 200, 300, 310, 420, 430]


def test_the_order_of_the_rows_does_not_matter() -> None:
    laps = _stopped().sample(frac=1, random_state=3)
    laps.index = [0] * len(laps)
    assert from_laps(laps)["Status"].tolist() == IN_ORDER


def test_lap_times_are_enough_without_the_time_of_day(
    caplog: pytest.LogCaptureFixture,
) -> None:
    laps = _stopped(hour="")
    assert laps["Hour"].isna().all()
    assert from_laps(laps)["Status"].tolist() == IN_ORDER
    assert not caplog.records


def test_the_time_of_day_places_a_car_whose_laps_are_missing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    laps = _stopped(skip=(("2", 4),))
    assert from_laps(laps)["Status"].tolist() == IN_ORDER
    assert not caplog.records


def test_an_order_that_cannot_be_known_is_reported(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from_laps(_stopped(hour="", skip=(("2", 4),)))
    assert "order of some flags is uncertain" in caplog.text


def test_a_warning_needs_a_flag(caplog: pytest.LogCaptureFixture) -> None:
    laps = _stopped(hour="", skip=(("2", 4),))
    assert from_laps(laps.assign(TrackStatus=pd.NA)).empty
    assert not caplog.records


def test_a_time_of_day_to_the_minute_cannot_place_a_car_after_missing_laps(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert from_laps(_stopped(hour="%H:%M"))["Status"].tolist() == IN_ORDER
    assert not caplog.records
    from_laps(_stopped(hour="%H:%M", skip=(("2", 4),)))
    assert "uncertain" in caplog.text


def test_a_few_laps_are_enough(caplog: pytest.LogCaptureFixture) -> None:
    laps = _stopped().iloc[[7, 3, 4]]  # one before the restart, two after it
    assert from_laps(laps)["Message"].tolist() == ["RF", "SF", "GF"]
    assert not caplog.records


def test_a_car_that_goes_back_in_time_is_reported(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rows = ["1;1;100;100;;GF", "1;2;100;200;;RF", "1;4;100;180;;SF"]
    from_laps(_laps(*rows))
    assert "uncertain" in caplog.text


@pytest.mark.parametrize("hours", [("16:01", "16:03"), ("", "")])
def test_one_wrong_lap_time_is_not_a_stopped_clock(
    hours: tuple[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    first, second = hours
    laps = _laps(
        f"1;1;100;100;{first};GF",
        f"1;2;130;200;{second};FCY",
        f"2;1;110;110;{first};GF",
        f"2;2;100;210;{second};FF",
    )
    assert from_laps(laps)["Message"].tolist() == ["GF", "FCY", "FF"]
    assert "uncertain" in caplog.text  # nothing else proves which one is right


@pytest.mark.parametrize("hour", ["15:00:00", ""])
def test_one_wrong_time_of_day_is_ignored(
    hour: str, caplog: pytest.LogCaptureFixture
) -> None:
    laps = _laps(
        "1;1;100;100;16:01:40;GF",
        f"1;2;100;200;{hour};FCY",
        "1;3;100;300;16:05:00;GF",
        "2;1;110;110;16:01:50;GF",
        "2;2;100;210;16:03:30;FCY",
    )
    assert from_laps(laps)["Message"].tolist() == ["GF", "FCY", "GF"]
    assert not caplog.records


@pytest.mark.parametrize("last", [3, 1])
def test_missing_times_of_day_do_not_hide_a_stop(
    last: int, caplog: pytest.LogCaptureFixture
) -> None:
    laps = _stopped()
    from_laps(laps.assign(Hour=laps["Hour"].where(laps["LapNumber"] <= last)))
    from_laps(laps.iloc[[2, 3, 7]].assign(Hour=laps["Hour"].mask(laps.index == 3)))
    assert caplog.text.count("uncertain") == 2


@pytest.mark.parametrize("lap", [0, 2, 3, 4])
def test_one_missing_time_of_day_follows_the_lap_times(
    lap: int, caplog: pytest.LogCaptureFixture
) -> None:
    laps = _stopped()
    ts = from_laps(laps.assign(Hour=laps["Hour"].mask(laps.index == lap)))
    assert ts["Status"].tolist() == IN_ORDER
    assert not caplog.records


def test_a_wrong_time_of_day_can_match_the_other_side_of_the_stop(
    caplog: pytest.LogCaptureFixture,
) -> None:
    laps = _stopped()
    wrong = laps["Hour"].mask(laps.index == 3, laps["Hour"] - 3680 / 3600)
    assert from_laps(laps.assign(Hour=wrong))["Status"].tolist() == IN_ORDER
    assert not caplog.records


def test_two_wrong_times_of_day_are_reported(caplog: pytest.LogCaptureFixture) -> None:
    laps = _stopped()
    wrong = laps["Hour"].mask(laps.index.isin([3, 4]), laps["Hour"] - 3680 / 3600)
    laps = laps.assign(Hour=wrong)
    assert from_laps(laps)["Status"].tolist() != IN_ORDER
    assert "uncertain" in caplog.text


@pytest.mark.parametrize("hour", ["", "%H:%M"])
def test_a_car_that_retires_under_the_red_flag_proves_nothing(
    hour: str, caplog: pytest.LogCaptureFixture
) -> None:
    from_laps(_stopped(hour=hour).iloc[:8])
    assert "uncertain" in caplog.text


def test_two_wrong_lap_times_at_other_moments_are_not_a_stop(
    caplog: pytest.LogCaptureFixture,
) -> None:
    laps = _laps(
        "1;1;100;100;;GF",
        "1;2;130;200;;FCY",
        "2;1;310;310;;GF",
        "2;2;130;410;;FF",
        "3;1;105;105;;GF",
        "3;2;115;220;;SC",
    )
    assert from_laps(laps)["Message"].tolist() == ["GF", "FCY", "SC", "GF", "FF"]
    assert "uncertain" in caplog.text


def test_a_stop_of_half_a_day_is_reported(caplog: pytest.LogCaptureFixture) -> None:
    laps = _laps(
        "1;3;100;320;13:05:20;RF",
        "2;4;100;310;2:05:10;SF",
        "2;5;110;420;2:07:00;GF",
    )
    from_laps(laps)
    assert "uncertain" in caplog.text


def test_no_lap_or_no_flag_gives_an_empty_timeline(
    caplog: pytest.LogCaptureFixture,
) -> None:
    blank = _stopped(hour="", skip=(("2", 4),)).assign(TrackStatus=" ")
    for laps in (Laps(), blank):
        ts = from_laps(laps)
        assert ts.empty and list(ts.columns) == ["Time", "Status", "Message"]
    assert not caplog.records


def test_the_clocks_can_pass_midnight() -> None:
    laps = _laps(
        "1;1;100;100;23:59:00;GF",
        "1;2;100;200;0:00:40;SC",
        "1;3;100;300;0:02:20;GF",
    )
    assert from_laps(laps)["Message"].tolist() == ["GF", "SC", "GF"]


@pytest.mark.parametrize("column", ["Hour", "LapNumber", "LapTime", "CarNumber"])
def test_an_empty_column_is_accepted(column: str) -> None:
    laps = _stopped()
    absent = from_laps(laps.drop(columns=column))  # type: ignore[arg-type]
    pd.testing.assert_frame_equal(from_laps(laps.assign(**{column: pd.NA})), absent)
    assert absent["Message"].iloc[0] == "GF"


def test_the_report_never_gives_a_negative_duration() -> None:
    session = ep.get_session(2024, "WEC", "Le Mans", "Race")
    session._laps = _laps(
        "1;1;100;100;;GF",
        "1;2;100;200;;SC",
        "1;3;220;150;;GF",
        "2;1;110;110;;GF",
        "2;6;100;500;;FF",
    )
    assert "-" not in _neutralisations(read_race(session))


def test_real_times_are_not_corrected_twice() -> None:
    laps = _stopped()
    real = laps["Time"].where(
        laps["LapNumber"] < 4, laps["Time"] + pd.Timedelta("3680s")
    )
    ts = from_laps(laps.assign(Time=real))
    assert ts["Status"].tolist() == IN_ORDER
    assert ts["Time"].dt.total_seconds().tolist() == [100, 200, 300, 3990, 4100, 4110]


def test_a_clock_that_never_stops_keeps_the_order_of_the_session(laps: Laps) -> None:
    wrong = laps.assign(
        LapTime=laps["LapTime"].mask(laps.index == 2, pd.Timedelta("1h"))
    )
    assert from_laps(wrong)["Time"].tolist() == from_laps(laps)["Time"].tolist()


def test_a_table_with_times_and_flags_alone_still_works() -> None:
    frame = pd.DataFrame(
        {
            "Time": pd.to_timedelta([3, 1, 2], unit="min"),
            "TrackStatus": ["GF", "GF", "FCY"],
        }
    )
    assert from_laps(frame)["Message"].tolist() == ["GF", "FCY", "GF"]  # type: ignore[arg-type]
