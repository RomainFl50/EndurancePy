"""On-track intervals at individual timing lines, using synthetic laps."""

from pathlib import Path

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.exceptions import DataNotLoadedError


def _opening_lap() -> pd.DataFrame:
    # The GT car passes #10 between S1 and S2. Duplicate indices are deliberate.
    return pd.DataFrame(
        {
            "CarNumber": ["10", "2", "07"],
            "LapNumber": [1, 1, 1],
            "Class": ["H", "H", "GT"],
            "Sector1SessionTime": pd.to_timedelta([32, 30, 33], unit="s"),
            "Sector2SessionTime": pd.to_timedelta([65, 60, 63], unit="s"),
            "Time": pd.to_timedelta([97.123, 90, 95], unit="s"),
        },
        index=[1, 1, 0],
    )


def test_opening_lap_and_output_filter() -> None:
    laps = _opening_lap()
    before = laps.copy(deep=True)
    all_cars = ep.track_intervals(laps)
    assert len(all_cars) == 6
    assert all_cars["Time"].is_monotonic_increasing
    rows = ep.track_intervals(laps, cars=10)
    assert rows["Line"].tolist() == ["S1", "S2", "Finish"]
    assert rows["CarAhead"].tolist() == ["2", "07", "07"]
    assert rows["Interval"].tolist() == pd.to_timedelta(["2s", "2s", "2.123s"]).tolist()
    assert rows["LapDifference"].eq(0).all()
    assert rows["Time"].iloc[1] == pd.Timedelta("65s")
    assert rows["Class"].eq("H").all()
    pd.testing.assert_frame_equal(ep.track_intervals(laps, cars=["07", 10]), all_cars)
    pd.testing.assert_frame_equal(laps, before)


def test_pair_and_class_restrict_the_field() -> None:
    laps = _opening_lap()
    pair = ep.track_intervals(laps, pair=("10", 2))
    assert pair["CarAhead"].tolist() == ["2"] * 3
    assert pair["Interval"].iloc[-1] == pd.Timedelta("7.123s")
    pd.testing.assert_frame_equal(pair, ep.track_intervals(laps, in_class=True))
    assert ep.track_intervals(laps, pair=(2, "07"), in_class=True).empty
    assert ep.track_intervals(laps, cars=7).empty  # "07" is distinct


@pytest.mark.parametrize(
    "pair", ["78", b"78", bytearray(b"78"), 78, (), [7], [7, 8, 9], (7, "7")]
)
def test_invalid_pair_even_without_laps(pair: object) -> None:
    with pytest.raises(ValueError, match="pair"):
        ep.track_intervals(pd.DataFrame(), pair=pair)


def test_unloaded_session() -> None:
    with pytest.raises(DataNotLoadedError):
        ep.track_intervals(ep.get_session(2024, "WEC", "Spa", "Race"))


def test_pair_changes_order_between_sector_lines() -> None:
    laps = _opening_lap().assign(LapNumber=[3, 3, 1])
    rows = ep.track_intervals(laps, pair=["07", 10])
    assert rows["Line"].tolist() == ["S1", "S2", "Finish"]
    assert rows["CarNumber"].tolist() == ["07", "10", "10"]
    assert rows["Class"].tolist() == ["GT", "H", "H"]
    assert rows["CarAhead"].tolist() == ["10", "07", "07"]
    assert rows["LapDifference"].tolist() == [2, -2, -2]


def test_interleaved_classes_exclude_unknown_class() -> None:
    laps = pd.DataFrame(
        {
            "CarNumber": [1, 2, 3, 4, 5, 6],
            "LapNumber": 1,
            "Class": ["H", "GT", None, "H", None, "GT"],
            "Time": pd.to_timedelta([90, 91, 92, 93, 94, 95], unit="s"),
        }
    )
    rows = ep.track_intervals(laps, in_class=True)
    assert rows["CarNumber"].tolist() == ["4", "6"]
    assert rows["CarAhead"].tolist() == ["1", "2"]
    assert rows["Interval"].tolist() == [pd.Timedelta("3s"), pd.Timedelta("4s")]


def test_lapped_traffic_between_same_lap_finishers() -> None:
    laps = pd.DataFrame(
        {
            "CarNumber": ["8", "7", "83"],
            "LapNumber": [100, 100, 90],
            "Time": pd.to_timedelta([9005, 9000, 9004], unit="s"),
        }
    )
    traffic = ep.track_intervals(laps, cars="8").iloc[0]
    assert traffic["CarAhead"] == "83"
    assert traffic["LapDifference"] == -10
    assert traffic["Interval"] == pd.Timedelta("1s")
    finish = ep.track_intervals(laps, pair=(7, 8), cars="8").iloc[0]
    assert finish["CarAhead"] == "7"
    assert finish["LapDifference"] == 0
    assert finish["Interval"] == pd.Timedelta("5s")


def test_difference_uses_crossing_laps_in_both_directions() -> None:
    laps = pd.DataFrame(
        {
            "CarNumber": ["2", "10", "2", "2"],
            "LapNumber": [4, 2, 5, 6],
            "Time": pd.to_timedelta([400, 402, 500, 600], unit="s"),
        }
    )
    rows = ep.track_intervals(laps)
    assert rows["CarNumber"].tolist() == ["10", "2"]
    assert rows["CarAhead"].tolist() == ["2", "10"]
    assert rows["LapNumber"].tolist() == [2, 5]
    assert rows["LapAhead"].tolist() == [4, 2]
    assert rows["LapDifference"].tolist() == [2, -3]
    assert rows["Interval"].tolist() == pd.to_timedelta([2, 98], unit="s").tolist()


def test_missing_lines_and_ties() -> None:
    laps = _opening_lap().drop(columns="Time")
    laps["Sector1SessionTime"] = pd.Timedelta("30s")
    laps["Sector2SessionTime"] = [pd.Timedelta("63s"), pd.NaT, pd.Timedelta("61s")]
    rows = ep.track_intervals(laps)
    assert rows["Line"].tolist() == ["S1", "S1", "S2"]
    assert rows["CarNumber"].tolist() == ["07", "10", "10"]
    assert rows["CarAhead"].tolist() == ["2", "07", "07"]
    assert rows["Interval"].tolist() == pd.to_timedelta([0, 0, 2], unit="s").tolist()


def test_stoppage_on_different_laps_keeps_the_neighbour_after_restart() -> None:
    laps = ep.read_analysis(
        b"NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;S1_SECONDS;S2_SECONDS;S3_SECONDS\n"
        b"1;1;100;100;40;30;30\n1;2;1100;200;1040;30;30\n"
        b"3;1;1101;101;41;30;1030\n3;2;100;201;40;30;30\n"
    )
    rows = ep.track_intervals(laps, cars="3")
    assert rows["Line"].tolist() == ["S1", "S2", "Finish"] * 2
    assert rows["CarAhead"].eq("1").all()
    assert rows["LapDifference"].eq(0).all()
    assert (
        rows["Interval"].tolist()
        == pd.to_timedelta([1, 1, 1001, 1, 1, 1], unit="s").tolist()
    )
    assert (
        rows["Time"].tolist()
        == pd.to_timedelta([-959, -929, 101, 141, 171, 201], unit="s").tolist()
    )


@pytest.mark.parametrize("sector", [1, 2, 3])
def test_stoppage_only_lengthens_intervals_after_its_sector(sector: int) -> None:
    sectors = [30, 30, 30]
    sectors[sector - 1] += 1000
    durations = ";".join(map(str, sectors))
    laps = ep.read_analysis(
        b"NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;S1_SECONDS;S2_SECONDS;S3_SECONDS\n"
        b"1;1;90;90;30;30;30\n1;2;90;180;30;30;30\n"
        b"2;1;91;91;31;30;30\n" + f"2;2;1090;181;{durations}\n".encode()
    )
    rows = ep.track_intervals(laps, cars=2)
    second = rows[rows["LapNumber"] == 2]
    assert second["Line"].tolist() == ["S1", "S2", "Finish"]
    assert second["Interval"].dt.total_seconds().tolist() == [
        1 if line < sector else 1001 for line in (1, 2, 3)
    ]
    source = laps[(laps["CarNumber"] == "2") & (laps["LapNumber"] == 2)].iloc[0]
    assert second["Time"].tolist() == [
        source["Sector1SessionTime"],
        source["Sector2SessionTime"],
        source["Time"],
    ]


def test_clock_set_back_orders_finishes_by_corrected_time() -> None:
    # The first restart crossing at 80s really follows the pre-stop 101s.
    laps = pd.DataFrame(
        {
            "CarNumber": [1, 2, 1, 2],
            "LapNumber": [1, 1, 2, 2],
            "Time": pd.to_timedelta([100, 101, 80, 82], unit="s"),
            "LapTime": pd.to_timedelta([100, 101, 1080, 1081], unit="s"),
        }
    )
    rows = ep.track_intervals(laps.iloc[::-1])
    assert rows["Time"].dt.total_seconds().tolist() == [101, 80, 82]
    assert rows["CarAhead"].tolist() == ["1", "2", "1"]
    assert rows["Interval"].dt.total_seconds().tolist() == [1, 1079, 2]


def test_two_stoppages_accumulate_per_car_and_carry_to_later_laps() -> None:
    laps = pd.DataFrame(
        {
            "CarNumber": [1, 2] * 4,
            "LapNumber": [1, 1, 2, 2, 3, 3, 4, 4],
            "Time": pd.to_timedelta([90, 91, 180, 181, 270, 271, 360, 361], unit="s"),
            "LapTime": pd.to_timedelta([90, 91, 90, 100, 90, 110, 90, 90], unit="s"),
        }
    )
    rows = ep.track_intervals(laps, cars=2)
    assert rows["Interval"].dt.total_seconds().tolist() == [1, 11, 31, 31]


def test_no_shift_for_missing_laps_small_or_negative_discrepancies() -> None:
    laps = pd.DataFrame(
        {
            "CarNumber": [1, 2, 3, 4] * 2,
            "LapNumber": [1, 1, 1, 1, 2, 2, 2, 3],
            "Time": pd.to_timedelta([90, 91, 92, 93, 180, 181, 182, 273], unit="s"),
            "LapTime": pd.to_timedelta([90, 91, 92, 93, 90, 91, 88, 1000], unit="s"),
        }
    )
    pd.testing.assert_frame_equal(
        ep.track_intervals(laps), ep.track_intervals(laps.drop(columns="LapTime"))
    )


def test_minute_only_hour_does_not_remove_crossings() -> None:
    laps = ep.read_analysis(
        b"NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;HOUR\n"
        b"1;1;90;90;12:01\n1;2;90;180;12:03\n"
        b"2;1;95;95;12:01\n2;2;90;185;12:03\n"
    )
    rows = ep.track_intervals(laps)
    assert rows["Interval"].dt.total_seconds().tolist() == [5, 85, 5]
    pd.testing.assert_frame_equal(rows, ep.track_intervals(laps.drop(columns="Hour")))


def test_uninterrupted_race_uses_original_crossing_times() -> None:
    laps = ep.read_analysis(Path(__file__).parent / "fixtures" / "analysis_sample.csv")
    pd.testing.assert_frame_equal(
        ep.track_intervals(laps), ep.track_intervals(laps.drop(columns="LapTime"))
    )


def test_pit_crossing_on_either_side_and_session_input(tmp_path: Path) -> None:
    ep.Cache.enable_cache(tmp_path)
    session = ep.get_session(2024, "WEC", "Spa", "Race")
    session.load(source=Path(__file__).parent / "fixtures" / "analysis_sample.csv")
    rows = ep.track_intervals(session)
    pd.testing.assert_frame_equal(rows, ep.track_intervals(session.laps))
    for flag, car, lap in [
        ("PitCrossing", "CarNumber", "LapNumber"),
        ("AheadPitCrossing", "CarAhead", "LapAhead"),
    ]:
        flagged = rows[rows[flag]]
        assert flagged[car].tolist() == ["7"]
        assert flagged[lap].tolist() == [2]
        assert flagged["Line"].tolist() == ["Finish"]


def test_empty_schema_and_unusable_inputs() -> None:
    empty = ep.track_intervals(pd.DataFrame())
    assert empty.empty
    assert empty.dtypes.astype(str).to_dict() == {
        "CarNumber": "string",
        "Class": "string",
        "LapNumber": "Int64",
        "Line": "string",
        "Time": "timedelta64[ns]",
        "CarAhead": "string",
        "LapAhead": "Int64",
        "Interval": "timedelta64[ns]",
        "LapDifference": "Int64",
        "PitCrossing": "boolean",
        "AheadPitCrossing": "boolean",
    }
    laps = _opening_lap()
    for result in [
        ep.track_intervals(laps.iloc[:2].assign(LapNumber=0)),
        ep.track_intervals(laps.iloc[:0]),
        ep.track_intervals(laps.iloc[:1]),
        ep.track_intervals(laps.assign(LapNumber=[0, None, 1.5])),
        ep.track_intervals(laps[["CarNumber", "LapNumber"]]),
        ep.track_intervals(laps.assign(Class=None), in_class=True),
        ep.track_intervals(laps, pair=("10", "99")),
        ep.track_intervals(laps, cars=[]),
    ]:
        pd.testing.assert_frame_equal(result, empty)
