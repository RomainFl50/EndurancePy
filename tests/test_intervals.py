"""On-track intervals at individual timing lines, using synthetic laps."""

from pathlib import Path

import pandas as pd

import endurancepy as ep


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
        ep.track_intervals(ep.get_session(2024, "WEC", "Spa", "Race")),
        ep.track_intervals(laps.iloc[:0]),
        ep.track_intervals(laps.iloc[:1]),
        ep.track_intervals(laps.assign(LapNumber=[0, None, 1.5])),
        ep.track_intervals(laps[["CarNumber", "LapNumber"]]),
        ep.track_intervals(laps.assign(Class=None), in_class=True),
        ep.track_intervals(laps, pair=("10", "99")),
        ep.track_intervals(laps, cars=[]),
    ]:
        pd.testing.assert_frame_equal(result, empty)
