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
    [
        (-2, 4, "8", True),
        (2, 5, "8", False),
        (2, 2, None, False),
        (2, 0, "7", False),
        (0, 3, "8", False),
    ],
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


@pytest.mark.parametrize("car", ["7", "8"])
@pytest.mark.parametrize("lap", [2, 3, 4, 5, 6])
def test_missing_crossing_or_retirement(car, lap):
    laps = _race()
    missing = (laps.CarNumber == car) & (laps.LapNumber == lap)
    assert ep.undercuts(laps[~missing]).empty
    laps.loc[missing, "Time"] = pd.NaT
    assert ep.undercuts(laps).empty


@pytest.mark.parametrize("car", ["7", "8"])
@pytest.mark.parametrize("lap", [2, 4, 6])
def test_additional_stop_in_window(car, lap):
    laps = _race()
    extra = (laps.CarNumber == car) & (laps.LapNumber == lap)
    laps.loc[extra, "PitInTime"] = laps.loc[extra, "Time"]
    table = ep.undercuts(laps)
    if car == "8" and lap == 2:
        # A separate, complete exchange on laps 2 and 3 remains eligible.
        assert table[["FirstLap", "SecondLap"]].values.tolist() == [[2, 3]]
    else:
        assert table.empty


@pytest.mark.parametrize(
    "time,flag,expected",
    [
        (199, "SC", False),
        (200, "FCY", True),
        (450, "sf", True),
        (640, "SC", True),
        (641, "SC", False),
        (600, "FF", False),
        (450, "sc/FCY", True),
        (450, "GF, sf FF", True),
        (450, "VSC", True),
        (450, "GF/FF", False),
    ],
)
def test_flags_from_any_car_by_elapsed_time(time, flag, expected):
    other = _car("1", [], [time], klass="P").assign(TrackStatus=flag)
    assert ep.undercuts(pd.concat([other, _race()])).Neutralised.iloc[0] == expected


@pytest.mark.parametrize("number", [float("nan"), 0, 3.5])
def test_flag_needs_time_but_no_valid_lap_number(number):
    other = _car("1", [], [450]).assign(LapNumber=number, TrackStatus="SC")
    assert ep.undercuts(pd.concat([_race(), other])).Neutralised.iloc[0]


def test_no_flags():
    for laps in [
        _race().drop(columns="TrackStatus"),
        _race().assign(TrackStatus=pd.NA),
    ]:
        table = ep.undercuts(laps)
        assert table.Neutralised.dtype == "boolean"
        assert pd.isna(table.Neutralised.iloc[0])


@pytest.mark.parametrize("flag", ["GF", "FF", "SC"])
def test_flags_only_outside_the_window(flag):
    laps = _race().assign(TrackStatus=pd.NA)
    laps.loc[laps.LapNumber == 1, "TrackStatus"] = flag
    assert pd.isna(ep.undercuts(laps).Neutralised.iloc[0])


@pytest.mark.parametrize("flag", ["GF/SCX", "???"])
def test_unknown_code_is_neither_green_nor_a_substring_match(flag):
    laps = _race()
    laps.loc[laps.LapNumber == 4, "TrackStatus"] = flag
    assert pd.isna(ep.undercuts(laps).Neutralised.iloc[0])
    laps.loc[laps.LapNumber == 3, "TrackStatus"] = "SC"
    assert ep.undercuts(laps).Neutralised.iloc[0]


@pytest.mark.parametrize("leader", ["7", "8"])
def test_lapped_at_the_closing_line(leader):
    laps = _race()
    laps.loc[(laps.CarNumber != leader) & (laps.LapNumber == 6), "Time"] = pd.Timedelta(
        "800s"
    )
    # Without the leader's next crossing the cars might still be on the same lap.
    assert len(ep.undercuts(laps)) == 1
    for seconds in (750, 800, 801):
        extra = _car(leader, [], [seconds]).assign(LapNumber=7)
        assert len(ep.undercuts(pd.concat([laps, extra]))) == int(seconds > 800)


def test_clock_reset_splits_closing_crossings_despite_overlapping_laps():
    # Car 7 finishes lap 6 before the stoppage, car 8 after it. Car 7's
    # lap 7 finishes later than both crossings, even on the corrected clock.
    a = _car("7", [3], [100, 200, 320, 440, 540, 650, 750])
    b = _car("8", [5], [104, 204, 304, 404, 510, 640])
    a["LapTime"] = a.Time.diff()
    b["LapTime"] = b.Time.diff()
    a.loc[6, "LapTime"] += pd.Timedelta("1h")
    b.loc[5, "LapTime"] += pd.Timedelta("1h")
    laps = pd.concat([a, b])
    assert ep.undercuts(laps).empty
    assert ep.undercuts(laps.drop(columns="LapTime")).OrderChanged.iloc[0]


def test_car_stops_running_before_rival_crosses_after_reset():
    laps = _race()
    laps["LapTime"] = laps.groupby("CarNumber").Time.diff()
    # Car 7 never completes lap 7. Only car 8 records the reset on lap 6.
    restart = (laps.CarNumber == "8") & (laps.LapNumber == 6)
    laps.loc[restart, "LapTime"] += pd.Timedelta("1h")
    assert ep.undercuts(laps).empty


def test_clock_correction_accumulates_and_moves_flags_and_rivals():
    # Both cars have already seen two clock resets on their opening lap.
    laps = _race()
    laps["LapNumber"] += 1
    laps = pd.concat([_car("7", [], [5]), _car("8", [], [4]), laps])
    laps["LapTime"] = laps.groupby("CarNumber").Time.diff()
    laps.loc[laps.LapNumber.isin([2, 3]), "LapTime"] += pd.Timedelta("100s")
    # A crossing on the old clock no longer sits between them or in the window.
    other = _car("9", [], [50, 100, 202, 350]).assign(TrackStatus="SC")
    row = ep.undercuts(pd.concat([laps, other])).iloc[0]
    assert row.Adjacent
    assert not row.Neutralised
    assert row.GapBefore == pd.Timedelta("4s")
    assert row.GapAfter == pd.Timedelta("-2s")


def test_corrected_flag_time_and_one_second_tolerance():
    other = _car("9", [], [10, 199.5]).assign(TrackStatus="SC")
    for lost, expected in [(1, False), (10, True)]:
        other["LapTime"] = other.Time.diff() + pd.Timedelta(seconds=lost)
        assert ep.undercuts(pd.concat([_race(), other])).Neutralised.iloc[0] == expected
    other.loc[1, "LapNumber"] = 3  # missing previous lap hides the correction
    assert not ep.undercuts(pd.concat([_race(), other])).Neutralised.iloc[0]


def test_reset_during_visit_restores_the_gap_and_checks_for_lapping():
    laps = _race()
    laps["LapTime"] = laps.groupby("CarNumber").Time.diff()
    laps.loc[(laps.CarNumber == "7") & (laps.LapNumber == 4), "LapTime"] += (
        pd.Timedelta("10s")
    )
    row = ep.undercuts(laps).iloc[0]
    assert row.GapAfter == pd.Timedelta("8s")
    assert not row.OrderChanged
    following = _car("8", [], [647]).assign(LapNumber=7)
    assert ep.undercuts(pd.concat([laps, following])).empty


def test_opening_lap_cannot_shift_a_cars_clock_even_with_lap_zero():
    laps = _race()
    laps["LapTime"] = laps.groupby("CarNumber").Time.diff()
    laps.loc[laps.LapNumber == 1, "LapTime"] = pd.Timedelta("150s")
    expected = ep.undercuts(_race())
    pd.testing.assert_frame_equal(ep.undercuts(laps), expected)
    zero = _car("8", [], [0]).assign(LapNumber=0)
    pd.testing.assert_frame_equal(ep.undercuts(pd.concat([laps, zero])), expected)


@pytest.mark.parametrize(
    "gap", [None, pd.NaT, "NaT", float("nan"), pd.NA, 0, -1, "-1s", "bad"]
)
def test_gap_must_be_positive(gap):
    with pytest.raises(ValueError, match="max_gap"):
        ep.undercuts(_race(), max_gap=gap)


@pytest.mark.parametrize("limit", [True, False, None, 0, -1, 2.5, "2", float("nan")])
def test_lap_limit_must_be_a_positive_integer(limit):
    with pytest.raises(ValueError, match="max_laps"):
        ep.undercuts(_race(), max_laps=limit)


@pytest.mark.parametrize("offset", [-3, -2, 0.5])
def test_non_racing_or_fractional_laps_cannot_open_an_exchange(offset):
    laps = _race()
    assert ep.undercuts(laps.assign(LapNumber=laps.LapNumber + offset)).empty


def test_conflicting_crossings_are_ambiguous():
    other = _car("7", [], [405]).assign(LapNumber=4)
    assert ep.undercuts(pd.concat([_race(), other])).empty


@pytest.mark.parametrize("gap", [-31, -30, 30, 31])
def test_default_gap_applies_in_both_directions(gap):
    laps = _race()
    laps.loc[(laps.CarNumber == "7") & (laps.LapNumber == 2), "Time"] = pd.Timedelta(
        seconds=200 + gap
    )
    assert ep.undercuts(laps).empty
    assert len(ep.undercuts(laps, max_gap=32)) == 1


def test_session_and_defaults_at_three_laps_and_just_under_thirty_seconds():
    laps = pd.concat(
        [
            _car("7", [2], range(100, 801, 100)),
            _car("8", [5], range(129, 830, 100)),
            _car("9", [6], range(128, 829, 100)),
        ]
    )
    session = ep.get_session(2024, "WEC", "Spa", "Race")
    session._laps = Laps(laps)
    assert ep.undercuts(session).SecondCar.tolist() == ["8", "9"]
    assert len(ep.undercuts(session, max_laps=4)) == 3


def test_adjacency_uses_only_opening_lap_in_class():
    laps = pd.concat(
        [
            _race(),
            _car("11", [], [101, 202], klass="P"),
            _car("12", [], [100, 199, 313]),
            _car("13", [], [103, 204]),
        ]
    )
    assert ep.undercuts(laps).Adjacent.iloc[0]
    middle = _car("9", [3], [101, 203, 312, 444, 543, 642])
    table = ep.undercuts(pd.concat([laps, middle])).set_index("FirstCar")
    assert table.Adjacent.dtype == "boolean"
    assert not table.loc["7", "Adjacent"]
    assert table.loc["9", "Adjacent"]


def test_tie_with_leader_does_not_break_adjacency():
    tied = _car("9", [], [102, 200])  # tied with 8, behind neither rival
    assert ep.undercuts(pd.concat([_race(), tied])).Adjacent.iloc[0]


def test_interleaved_classes_and_second_stopper_against_a_new_rival():
    laps = pd.concat(
        [
            _car("1", [2], range(100, 801, 100), "Z"),
            _car("2", [4], range(101, 802, 100), "Z"),
            _car("3", [6], range(102, 803, 100), "Z"),
            _race(),
        ]
    )
    table = ep.undercuts(laps)
    assert table[["Class", "FirstCar", "SecondCar", "FirstLap"]].values.tolist() == [
        ["Z", "1", "2", 2],
        ["GT", "7", "8", 3],
        ["Z", "2", "3", 4],
    ]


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
