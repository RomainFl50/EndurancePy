"""Synthetic exchanges at the finish line."""

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.core import Laps


def _car(number, stop, seconds, klass="GT"):
    times = pd.to_timedelta(seconds, unit="s")
    laps = pd.DataFrame(
        {
            "CarNumber": number,
            "Class": klass,
            "LapNumber": range(1, len(times) + 1),
            "Time": times,
            "TrackStatus": "GF",
        }
    )
    laps["PitInTime"] = laps["Time"].where(laps["LapNumber"].isin(stop))
    return laps


def _race():
    return pd.concat(
        [
            _car("8", [5], [100, 200, 300, 400, 510, 640]),
            _car("7", [3], [105, 204, 315, 440, 540, 638]),
        ]
    )


def test_undercut_at_equal_lap_count():
    laps = Laps(_race().iloc[::-1])  # unsorted with repeated index labels
    original = laps.copy()
    table = ep.undercuts(laps, max_laps=2)
    pd.testing.assert_frame_equal(laps, original)
    assert len(table) == 1
    first = table.iloc[0]
    assert (first.Class, first.FirstCar, first.SecondCar) == ("GT", "7", "8")
    assert (first.FirstLap, first.SecondLap) == (3, 5)
    assert first.GapBefore == pd.Timedelta("4s")
    assert first.GapAfter == pd.Timedelta("-2s")
    assert first.TimeGained == pd.Timedelta("6s")
    assert first.GainedBy == "7"
    assert first.OrderChanged
    assert not first.Neutralised


@pytest.mark.parametrize(
    "before,after,winner,changed",
    [(-2, 4, "8", True), (2, 5, "8", False), (2, 2, None, False), (2, 0, "7", False)],
)
def test_gain_is_distinct_from_a_pass(before, after, winner, changed):
    laps = _race()
    for lap, time in [(2, 200 + before), (6, 640 + after)]:
        laps.loc[(laps.CarNumber == "7") & (laps.LapNumber == lap), "Time"] = (
            pd.Timedelta(seconds=time)
        )
    row = ep.undercuts(laps).iloc[0]
    assert row.TimeGained == pd.Timedelta(seconds=abs(before - after))
    assert pd.isna(row.GainedBy) if winner is None else row.GainedBy == winner
    assert row.OrderChanged == changed


def test_pair_selection():
    laps = _race()
    assert ep.undercuts(laps, max_laps=1).empty
    assert ep.undercuts(laps, max_gap=4).empty
    assert len(ep.undercuts(laps, max_gap="4.01s")) == 1
    laps.loc[laps.CarNumber == "7", "Class"] = "P"
    assert ep.undercuts(laps).empty
    laps = _race()
    laps.loc[(laps.CarNumber == "7") & (laps.LapNumber == 2), "Time"] = pd.Timedelta(
        "301s"
    )
    assert ep.undercuts(laps, max_gap="120s").empty  # 8 already completed lap 3


def test_same_lap_stops_excluded_but_both_can_face_a_third_car():
    laps = pd.concat([_race(), _car("9", [3], [100, 201, 309, 450, 546, 645])])
    table = ep.undercuts(laps)
    assert set(zip(table.FirstCar, table.SecondCar, strict=True)) == {
        ("7", "8"),
        ("9", "8"),
    }


def test_in_lap_numbers_disagree_with_actual_pit_order():
    laps = pd.concat(
        [
            _car("7", [2], [101, 320, 450, 550]),
            _car("8", [3], [100, 200, 300, 440]),
        ]
    )
    assert ep.undercuts(laps).empty


def test_do_not_reuse_visit_for_same_pair():
    laps = pd.concat(
        [
            _car("7", [2, 6], range(100, 901, 100)),
            _car("8", [4, 8], range(101, 902, 100)),
        ]
    )
    assert ep.undercuts(laps).FirstLap.tolist() == [2, 6]


@pytest.mark.parametrize("lap", [2, 3, 4, 6])
def test_missing_crossing_or_retirement(lap):
    laps = _race()
    missing = (laps.CarNumber == "7") & (laps.LapNumber == lap)
    assert ep.undercuts(laps[~missing]).empty
    laps.loc[missing, "Time"] = pd.NaT
    assert ep.undercuts(laps).empty


def test_additional_stop_in_window():
    laps = _race()
    extra = (laps.CarNumber == "7") & (laps.LapNumber == 4)
    laps.loc[extra, "PitInTime"] = laps.loc[extra, "Time"]
    assert ep.undercuts(laps).empty


@pytest.mark.parametrize(
    "time,flag,expected",
    [
        (199, "SC", False),
        (200, "FCY", True),
        (450, "sf", True),
        (640, "SC", True),
        (641, "SC", False),
        (600, "FF", False),
    ],
)
def test_flags_from_any_car_by_elapsed_time(time, flag, expected):
    other = _car("1", [], [time], klass="P").assign(TrackStatus=flag)
    assert ep.undercuts(pd.concat([other, _race()])).Neutralised.iloc[0] == expected


def test_no_flags():
    for laps in [
        _race().drop(columns="TrackStatus"),
        _race().assign(TrackStatus=pd.NA),
    ]:
        table = ep.undercuts(laps)
        assert table.Neutralised.dtype == "boolean"
        assert pd.isna(table.Neutralised.iloc[0])


def test_typed_empty():
    laps = _race()
    expected = ep.undercuts(laps).iloc[:0]
    assert expected.FirstLap.dtype == "Int64"
    assert expected.FirstCar.dtype == "string"
    assert expected.GapBefore.dtype == "timedelta64[ns]"
    assert expected.OrderChanged.dtype == "boolean"
    for empty in [
        pd.DataFrame(),
        laps.iloc[:0],
        laps.drop(columns="Class"),
        laps.drop(columns="PitInTime"),
        laps.assign(PitInTime=pd.NaT),
    ]:
        pd.testing.assert_frame_equal(ep.undercuts(empty), expected)
