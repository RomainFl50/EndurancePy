"""Tests for the configurable championship standings calculator."""

from __future__ import annotations

import pandas as pd
import pytest

from endurancepy.standings import Standings, compute_standings


def _round(positions: dict[str, int]) -> pd.DataFrame:
    """Build a minimal results frame: car number -> overall position."""
    return pd.DataFrame(
        {
            "CarNumber": list(positions),
            "Position": list(positions.values()),
            "Class": ["LMP1"] * len(positions),
            "PositionInClass": list(positions.values()),
        }
    )


def test_points_accumulate_and_rank() -> None:
    rounds = [_round({"7": 1, "8": 2, "9": 3}), _round({"8": 1, "7": 2, "9": 3})]
    table = compute_standings(rounds, by="CarNumber")
    assert isinstance(table, Standings)
    points = dict(zip(table["CarNumber"], table["Points"], strict=True))
    assert points["7"] == 25 + 18  # P1 + P2
    assert points["8"] == 18 + 25
    assert points["9"] == 15 + 15
    # tie on points (43) broken by wins (1 each) then car number -> 7 ahead of 8
    assert list(table["Position"]) == [1, 2, 3]
    assert table.iloc[0]["CarNumber"] == "7"
    assert dict(zip(table["CarNumber"], table["Wins"], strict=True)) == {
        "7": 1,
        "8": 1,
        "9": 0,
    }


def test_custom_points_sequence() -> None:
    rounds = [_round({"7": 1, "8": 2})]
    table = compute_standings(rounds, by="CarNumber", points=[10, 5])
    points = dict(zip(table["CarNumber"], table["Points"], strict=True))
    assert points == {"7": 10.0, "8": 5.0}


def test_per_class_standings() -> None:
    frame = pd.DataFrame(
        {
            "CarNumber": ["7", "8", "83"],
            "Position": [1, 2, 3],
            "Class": ["HYPERCAR", "HYPERCAR", "LMGT3"],
            "PositionInClass": [1, 2, 1],
        }
    )
    table = compute_standings([frame], by="CarNumber", per_class=True)
    gt3 = table[table["Class"] == "LMGT3"].iloc[0]
    assert gt3["CarNumber"] == "83"
    assert gt3["Position"] == 1  # class winner despite 3rd overall
    assert gt3["Points"] == 25


def test_legacy_columns_and_registry_precedence(monkeypatch) -> None:
    from endurancepy.standings import POINTS_SYSTEMS

    monkeypatch.setitem(POINTS_SYSTEMS, "wec_2024", [3])
    for points in ("wec_2024", {1: 3.0}, [3]):
        table = compute_standings([_round({"a": 1})], points=points)
        assert list(table) == ["CarNumber", "Points", "Wins", "Events", "Position"]
        assert table.Points.tolist() == [3]


def test_wec_scales_and_pole() -> None:
    frame = _round({str(i): i for i in range(1, 12)})
    frame["GridPosition"] = frame.Position
    names = ["QATAR", "24 Hours of Le Mans", "Lone Star Le Mans", "Bahrain"]
    table = compute_standings(
        (frame for _ in names), points="wec_2024", round_names=names
    )
    assert table.R1.tolist() == [39, 27, 23, 18, 15, 12, 9, 6, 3, 2, 0]
    assert table.R2.tolist() == [51, 36, 30, 24, 20, 16, 12, 8, 4, 2, 0]
    assert table.R3.tolist() == [26, 18, 15, 12, 10, 8, 6, 4, 2, 1, 0]
    assert table.R4.equals(table.R1)


def test_elms_class_pole_and_missing_positions() -> None:
    frame = _round({"a": 1, "b": 2, "c": 3, "d": 4})
    frame["Class"] = ["P", "P", "G", "G"]
    frame["PositionInClass"] = [1, 2, 1, 2]
    frame["GridPosition"] = [2, 1, 3, 4]
    frame.loc[3, "Position"] = None  # class rank can exist even for a DNF
    table = compute_standings([frame], points="elms_2026", per_class=True)
    assert table.set_index("CarNumber").Points.to_dict() == {
        "a": 25,
        "b": 19,
        "c": 26,
        "d": 0,
    }


def test_imsa_tail_and_qualifying_order() -> None:
    frame = _round({"a": 1, "b": 2, "c": 29, "d": 30, "e": 32})
    frame["QualifyingPosition"] = [2, 1, 30, 31, None]
    table = compute_standings([frame], points="imsa_2024")
    assert table.Points.tolist() == [382, 355, 21, 11, 10]


def test_custom_scheme_and_drops() -> None:
    from endurancepy import PointsScheme

    scores = [10, 3]
    scheme = PointsScheme(
        scores, fastest_lap_bonus=1, drop=1, round_multipliers={"special": 2}
    )
    scores[0] = 100
    race = _round({"a": 1, "b": 2, "c": 3})
    race["BestLapTime"] = pd.to_timedelta([None, 4, 4], unit="s")
    race["Class"] = ["P", "P", "G"]
    race.loc[2, "PositionInClass"] = 1
    table = compute_standings(
        [race, race.iloc[:2]],
        points=scheme,
        per_class=True,
        round_names=["Special", "two"],
    )
    assert table.Points.tolist() == [21, 20, 7]
    assert table.Dropped.tolist() == [0, 10, 4]
    assert table.R1.tolist() == [21, 20, 7]
    assert table.R2.tolist() == [0, 10, 4]
    assert table.Wins.tolist() == [1, 2, 0]


def test_drop_combines_team_cars_before_discarding() -> None:
    from endurancepy import PointsScheme

    race = _round({"a": 1, "b": 2}).assign(TeamName="team")
    for n, expected in [(1, 43), (3, 0)]:
        scheme = PointsScheme([25, 18], drop=n)
        row = compute_standings([race, race], by="TeamName", points=scheme).iloc[0]
        assert row.Points == expected
        assert row.Dropped == 86 - expected


def test_source_points_and_invalid_inputs() -> None:
    import pytest

    from endurancepy import PointsScheme

    race = _round({"a": 1, "b": 2})
    with pytest.raises(ValueError, match="Points"):
        compute_standings([race], use_source_points=True)
    race["Points"] = [0.5, None]
    with pytest.raises(ValueError, match="Points"):
        compute_standings([race], use_source_points=True)
    race["Points"] = [0.5, 1]
    result = compute_standings([race], use_source_points=True)
    assert result.R1.tolist() == [1, 0.5]
    for names in [[], ["one", "two"]]:
        with pytest.raises(ValueError, match="round_names"):
            compute_standings([race], round_names=names)
    with pytest.raises(ValueError, match="drop"):
        PointsScheme([], drop=-1)
    with pytest.raises(KeyError):
        compute_standings([race], points="made_up")


def test_wec_countback_uses_finishes_not_car_numbers() -> None:
    # P2 + P8 and P4 + P5 both yield 22. P2 wins the countback.
    races = [_round({"1": 4, "2": 2}), _round({"1": 5, "2": 8})]
    assert compute_standings(races).CarNumber.tolist() == ["1", "2"]
    for preset in ("wec_2024", "wec_2025"):
        assert compute_standings(races, points=preset).CarNumber.tolist() == ["2", "1"]


def test_wec_qualifying_is_independent_of_finish_and_grid() -> None:
    race = _round({"a": 1, "b": 2})
    race["Status"] = ["Retired", "Classified"]
    race["QualifyingPositionInClass"] = [1, 2]
    race["GridPosition"] = [2, 1]
    result = compute_standings(
        [race], points="wec_2024", per_class=True, round_names=["LOSAIL"]
    )
    assert result.Points.tolist() == [27, 1]
    assert result.Wins.tolist() == [0, 0]


@pytest.mark.parametrize("status", ["DQ", "EXC", "DSQ"])
def test_a_disqualified_car_scores_nothing(status: str) -> None:
    race = _round({"a": 1, "b": 2})
    race["Status"] = [status, "Classified"]
    result = compute_standings([race]).set_index("CarNumber")
    assert result.Points.to_dict() == {"b": 18, "a": 0}
    assert result.Wins.to_dict() == {"b": 0, "a": 0}


def test_event_name_fallback_and_explicit_override() -> None:
    race = _round({"a": 1}).assign(EventName="LE MANS")
    assert compute_standings([race], points="wec_2024").Points.tolist() == [50]
    explicit = compute_standings([race], points="wec_2024", round_names=["Fuji"])
    assert explicit.Points.tolist() == [25]


def test_empty_round_and_earliest_finish_countback() -> None:
    races = [_round({}), _round({"1": 2, "2": 1}), _round({"1": 1, "2": 2})]
    result = compute_standings(races, points="wec_2024")
    assert result.R1.tolist() == [0, 0]
    assert result.CarNumber.tolist() == ["2", "1"]


@pytest.mark.parametrize("empty", [False, True])
@pytest.mark.parametrize("dtype", ["string", "Int64", "category"])
def test_standings_preserve_key_dtypes(dtype: str, empty: bool) -> None:
    entrants = pd.Series(["2", "1"], dtype=dtype)
    if dtype == "category":
        entrants = entrants.cat.set_categories(["2", "1", "3"], ordered=True)
    race = pd.DataFrame(
        {
            "Manufacturer": entrants,
            "Class": pd.Categorical(["GT", "GT"], categories=["P", "GT"]),
            "PositionInClass": [1, 1],
        }
    )
    if empty:
        race = race.iloc[:0]
    table = compute_standings(
        iter([pd.DataFrame(), race]), by="Manufacturer", per_class=True
    )
    assert isinstance(table, Standings)
    assert table.Manufacturer.dtype == entrants.dtype
    assert table.Class.dtype == race.Class.dtype
    assert table.Manufacturer.tolist() == race.Manufacturer.tolist()[::-1]
    assert table.Position.tolist() == ([] if empty else [1, 2])


@pytest.mark.parametrize("points", [None, "wec_2024"])
def test_mixed_keys_keep_exact_values_and_tie_order(points: str | None) -> None:
    large = 2**53 + 1
    lower = float(2**53)
    rounds = [
        pd.DataFrame({"CarNumber": [value], "Class": [value]}).convert_dtypes(
            convert_integer=isinstance(value, int)
        )
        for value in (large, lower, "7", 7)
    ]
    table = compute_standings(rounds, per_class=True, points=points)
    for key in ("CarNumber", "Class"):
        assert table[key].dtype == object
        assert table[key].tolist() == [7, lower, large, "7"]
        assert int(table[key].iloc[2]) == large
        assert table[key].iloc[1] != table[key].iloc[2]
        assert (table[key] == lower).tolist() == [False, True, False, False]
    assert table.Position.tolist() == [1, 1, 1, 1]


def test_empty_round_does_not_override_present_keys() -> None:
    race = _round({"7": 1}).astype({"CarNumber": "string", "Class": "string"})
    table = compute_standings([_round({}), race], per_class=True)
    assert table.CarNumber.dtype == race.CarNumber.dtype
    assert table.Class.dtype == race.Class.dtype
    assert table.Points.tolist() == [25.0]


def test_object_keys_keep_pandas_numeric_order() -> None:
    race = pd.DataFrame({"CarNumber": pd.Series([2 + 1j, 1], dtype=object)})
    table = compute_standings([race])
    assert table.CarNumber.tolist() == [1, 2 + 1j]
    assert table.CarNumber.dtype == object


def test_empty_standings_without_schema() -> None:
    table = compute_standings([], per_class=True)
    assert table.empty
    assert table.CarNumber.dtype == table.Class.dtype == object


@pytest.mark.parametrize("reverse", [False, True])
def test_mixed_numeric_keys_do_not_round_before_sorting(reverse: bool) -> None:
    large = 2**53 + 1
    lower = float(2**53)
    rounds = [
        pd.DataFrame({"CarNumber": [value], "Class": [value]})
        for value in (large, lower)
    ]
    if reverse:
        rounds.reverse()
    table = compute_standings(rounds, per_class=True)
    assert table.CarNumber.tolist() == [lower, large]
    assert table.Class.tolist() == [lower, large]
    assert table.Position.tolist() == [1, 1]
