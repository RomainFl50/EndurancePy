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


def test_stoppage_in_sector_three_does_not_change_earlier_neighbours() -> None:
    # Elapsed time excludes the stoppage, while S3 and the lap time include it.
    laps = ep.read_analysis(
        b"NUMBER;LAP_NUMBER;LAP_TIME;ELAPSED;S2_SECONDS;S3_SECONDS\n"
        b"1;1;90;90;30;30\n1;2;90;180;30;30\n1;3;90;270;30;30\n"
        b"2;1;91;91;30;30\n2;2;90;181;30;30\n2;3;1090;271;30;1030\n"
    )
    rows = ep.track_intervals(laps)
    assert rows["Time"].min() == pd.Timedelta("31s")
    assert rows.loc[rows["CarNumber"] == "2", "Interval"].eq(pd.Timedelta("1s")).all()
    assert rows.loc[rows["LapNumber"] == 3, "Line"].tolist() == [
        "S1",
        "S2",
        "Finish",
        "Finish",
    ]


def test_clock_mismatch_only_on_adjacent_laps_and_over_one_second() -> None:
    # Even plausible positive sector times are suspect on a stopped clock.
    laps = pd.DataFrame(
        {
            "CarNumber": [1, 2, 3, 4] * 2,
            "LapNumber": [1, 1, 1, 1, 2, 2, 2, 3],
            "Time": pd.to_timedelta([90, 91, 92, 93, 180, 181, 182, 273], unit="s"),
            "LapTime": pd.to_timedelta([90, 91, 92, 93, 90, 92, 89, 90], unit="s"),
            "Sector1SessionTime": pd.to_timedelta(
                [None] * 4 + [120, 121, 122, 213], unit="s"
            ),
            "Sector2SessionTime": pd.to_timedelta(
                [None] * 4 + [150, 151, 152, 243], unit="s"
            ),
        }
    )
    rows = ep.track_intervals(laps)
    for line in ["S1", "S2"]:
        sectors = rows[rows["Line"] == line]
        assert sectors["CarNumber"].tolist() == ["3", "4"]
        assert sectors["CarAhead"].tolist() == ["1", "3"]


def test_invalid_sector_before_previous_finish_without_lap_times() -> None:
    laps = pd.DataFrame(
        {
            "CarNumber": [1, 2, 1, 2],
            "LapNumber": [1, 1, 2, 2],
            "Time": pd.to_timedelta([90, 91, 180, 181], unit="s"),
            "Sector1SessionTime": pd.to_timedelta([30, -1, 120, 91], unit="s"),
            "Sector2SessionTime": pd.to_timedelta([60, 61, 150, 89], unit="s"),
        }
    )
    rows = ep.track_intervals(laps)
    assert rows.loc[rows["Line"] != "Finish", "Time"].tolist() == [
        pd.Timedelta("61s"),
        pd.Timedelta("150s"),
    ]


def test_finish_skips_clock_jumps_but_keeps_midnight_and_unknown_hours() -> None:
    laps = pd.DataFrame(
        {
            "CarNumber": [1, 2, 3, 4, 5, 6],
            "LapNumber": 1,
            "Time": pd.to_timedelta([90, 92, 93, 94, 95, 96], unit="s"),
            "Hour": [
                23 + 3599 / 3600,
                1 / 3600,
                1 + 2 / 3600,
                3 / 3600,
                4 / 3600,
                None,
            ],
        }
    )
    rows = ep.track_intervals(laps)
    assert rows["CarNumber"].tolist() == ["2", "5", "6"]
    assert rows["CarAhead"].tolist() == ["1", "4", "5"]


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
