"""Tests for the track-status timeline derived from laps."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.alkamel.analysis import read_analysis
from endurancepy.core import Laps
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
