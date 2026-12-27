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
from endurancepy.track_status import changes, from_laps, status_for_flag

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


def test_missing_laps_do_not_matter(caplog: pytest.LogCaptureFixture) -> None:
    laps = _stopped(skip=(("2", 4),))
    assert from_laps(laps)["Status"].tolist() == IN_ORDER
    assert not caplog.records


def test_one_car_is_enough(caplog: pytest.LogCaptureFixture) -> None:
    assert from_laps(_stopped().pick_cars("1"))["Status"].tolist() == IN_ORDER[:5]
    assert not caplog.records


def _by_session_clock(laps: Laps) -> list[str]:
    return changes(laps, laps["Time"])["Message"].tolist()


def _hours(laps: Laps, rows: list[int], hours: float) -> Laps:
    """The laps with the time of day of some rows moved."""
    return laps.assign(
        Hour=laps["Hour"].mask(laps.index.isin(rows), laps["Hour"] + hours)
    )


@pytest.mark.parametrize(
    "laps",
    [
        pytest.param(_stopped(hour=""), id="no time of day"),
        pytest.param(_stopped(hour="%H:%M"), id="time of day to the minute"),
        pytest.param(_stopped(hour="", skip=(("2", 4),)), id="and a missing lap"),
        pytest.param(_stopped(hour="").iloc[:8], id="and a car retired under red"),
        pytest.param(_stopped().iloc[[7, 3, 4]], id="one car on each side"),
        pytest.param(_hours(_stopped(), [3, 4], float("nan")), id="partly missing"),
        pytest.param(_hours(_stopped(), [3], -3680 / 3600), id="other side"),
        pytest.param(_hours(_stopped(), [3, 4], -3680 / 3600), id="other side twice"),
        pytest.param(_hours(_stopped(), [3, 4, 8, 9], 7), id="very long stop"),
        pytest.param(
            _laps("1;1;100;100;;GF", "1;2;100;200;;RF", "1;4;100;180;;SF"),
            id="a car goes back in time",
        ),
        pytest.param(
            _laps(
                "1;1;100;100;;GF",
                "1;2;130;200;;FCY",
                "2;1;210;210;;SF",
                "2;2;130;310;;FF",
            ),
            id="the same wrong lap time twice",
        ),
        pytest.param(
            _laps(
                "1;1;100;100;;RF",
                "1;2;3710;210;;SF",
                "2;1;110;110;;RF",
                "2;2;3710;220;;SF",
                "3;1;3920;320;;FF",
            ),
            id="first lap after the stop",
        ),
        pytest.param(
            _laps(
                "1;1;100.1;100.1;13:01:40.1;GF",
                "1;2;100;200.1;13:03:20.1;FCY",
                "1;3;100;300.1;13:05:00.1;FF",
                "2;1;110.1;110.1;14:01:50.1;GF",
            ),
            id="a wrong time of day on a last lap",
        ),
        pytest.param(
            _laps(
                "1;1;100.1;100.1;13:01:40.1;RF",
                "1;2;3710;210.1;14:03:30.1;SF",
                "2;1;110.1;110.1;13:01:50.1;RF",
                "2;2;3710;220.1;14:03:40.1;SF",
                "3;1;3920.1;320.1;13:05:20.1;FF",
            ),
            id="a wrong time of day on a first lap",
        ),
        pytest.param(
            _laps(
                "1;1;101.1;101.1;13:01:41.1;RF",
                "1;2;10910;211.1;16:03:31.1;SF",
                "1;3;100;311.1;16:05:11.1;RF",
                "1;4;10900;411.1;19:06:51.1;SF",
                "2;1;102.1;102.1;13:01:42.1;RF",
                "2;2;10910;212.1;16:03:32.1;SF",
                "2;3;100;312.1;16:05:12.1;RF",
                "2;4;10900;412.1;19:06:52.1;SF",
                "3;1;22110.1;510.1;13:08:30.1;FF",
            ),
            id="a wrong time of day after two stops",
        ),
        pytest.param(
            _laps(
                "1;1;100;100;;GF",
                "1;3;3580;180;;SF",
                "2;1;100;100;;GF",
                "2;2;100;200;;RF",
            ),
            id="a lap longer than all the time since the last one",
        ),
    ],
)
def test_without_a_proof_nothing_moves_and_a_warning_tells(
    laps: Laps, caplog: pytest.LogCaptureFixture
) -> None:
    assert from_laps(laps)["Message"].tolist() == _by_session_clock(laps)
    assert "order of some flags is uncertain" in caplog.text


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


def test_the_clocks_can_pass_midnight(caplog: pytest.LogCaptureFixture) -> None:
    laps = _laps(
        "1;1;100;100;23:59:00;GF",
        "1;2;100;200;0:00:40;SC",
        "1;3;100;300;0:02:20;GF",
    )
    assert from_laps(laps)["Message"].tolist() == ["GF", "SC", "GF"]
    assert not caplog.records


def test_two_long_stops(caplog: pytest.LogCaptureFixture) -> None:
    laps = _laps(
        "1;1;100.1;100.1;13:01:40.1;RF",
        "1;2;10910;210.1;16:03:30.1;SF",
        "1;3;100;310.1;16:05:10.1;RF",
        "1;4;10805;315.1;19:05:15.1;SF",
        "2;1;110.1;110.1;13:01:50.1;RF",
        "2;2;10910;220.1;16:03:40.1;SF",
        "2;3;100;320.1;16:05:20.1;RF",
        "2;4;10805;325.1;19:05:25.1;SF",
    )
    assert from_laps(laps)["Message"].tolist() == ["RF", "SF", "RF", "SF"]
    assert not caplog.records


def test_absurd_session_times_are_accepted() -> None:
    laps = _laps("1;1;100;9223372036;;GF", "1;2;100;90;;SC")
    assert from_laps(laps)["Message"].tolist() == ["SC", "GF"]


def test_absurd_lap_times_are_accepted() -> None:
    laps = _laps("1;1;100;100;;GF", "1;2;9223372036;90;;SC", "1;3;100;190;;GF")
    assert from_laps(laps)["Message"].tolist() == ["SC", "GF"]


@pytest.mark.parametrize("column", ["Hour", "LapNumber", "LapTime", "CarNumber"])
def test_an_empty_column_is_accepted(column: str) -> None:
    laps = _stopped()
    absent = from_laps(laps.drop(columns=column))  # type: ignore[arg-type]
    pd.testing.assert_frame_equal(from_laps(laps.assign(**{column: pd.NA})), absent)
    assert absent["Message"].iloc[0] == "GF"


def test_no_lap_or_no_flag_gives_an_empty_timeline(
    caplog: pytest.LogCaptureFixture,
) -> None:
    laps = _stopped(hour="")
    caplog.clear()  # the positions are doubtful
    for empty in (
        Laps(),
        laps.assign(TrackStatus=" "),
        laps.assign(TrackStatus=pd.NA),
    ):
        ts = from_laps(empty)
        assert ts.empty and list(ts.columns) == ["Time", "Status", "Message"]
    assert not caplog.records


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
