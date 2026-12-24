"""Regression cases for season loading and scoring across rounds."""

from __future__ import annotations

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.exceptions import SessionNotAvailableError


def test_elms_countback_after_six_rounds() -> None:
    # Equal points, no wins. The second place beats the fourth place.
    rounds = [
        pd.DataFrame({"CarNumber": ["24", "28"], "Position": [a, b]})
        for a, b in [(7, 10), (10, 3), (5, 11), (8, 10), (4, 2), (9, 11)]
    ]
    table = ep.compute_standings(rounds, points="elms_2026")
    assert table.Points.tolist() == [35, 35]
    assert table.CarNumber.tolist() == ["28", "24"]


@pytest.mark.parametrize("points", [None, "fia_top10", [10], {1: 10}, "wec_2024"])
def test_non_finishers_do_not_score_or_win(points) -> None:
    statuses = ["DSQ", "Not classified", "Not started", "DNC", "DIS", "DNR", "DNF"]
    race = pd.DataFrame({"CarNumber": statuses, "Status": statuses, "Position": 1})
    table = ep.compute_standings([race], points=points)
    assert table.Points.sum() == table.Wins.sum() == 0
    source = ep.compute_standings([race.assign(Points=1)], use_source_points=True)
    assert source.Points.sum() == len(statuses)
    assert source.Wins.sum() == 0


def test_invalid_overall_positions_do_not_create_class_wins_or_poles() -> None:
    race = pd.DataFrame(
        {
            "CarNumber": ["1", "2"],
            "Position": [0, 2],
            "Class": "GT",
            "PositionInClass": [1, 2],
            "GridPosition": [0, 3],
        }
    )
    table = ep.compute_standings([race], points="wec_2024", per_class=True)
    assert table.set_index("CarNumber").Points.to_dict() == {"1": 0, "2": 19}
    assert table.Wins.sum() == 0


@pytest.mark.parametrize("value", ["nan", float("inf"), "-inf", "unknown"])
def test_invalid_source_points(value) -> None:
    race = pd.DataFrame({"CarNumber": ["A"], "Points": [value]})
    with pytest.raises(ValueError, match="Points"):
        ep.compute_standings([race], use_source_points=True)


def test_missing_identity_or_fractional_position() -> None:
    race = pd.DataFrame({"CarNumber": ["1"], "Position": [1.9]})
    with pytest.raises(ValueError, match="Driver"):
        ep.compute_standings([race], by="Driver")
    with pytest.raises(ValueError, match="Position"):
        ep.compute_standings([race])
    with pytest.raises(ValueError, match="Class"):
        ep.compute_standings([race.assign(PositionInClass=1)], per_class=True)


def test_empty_round_is_zero_and_missing_source_is_not_silently_zero() -> None:
    frame = pd.DataFrame({"CarNumber": ["1"], "Points": [12.5]})
    table = ep.compute_standings(
        [frame, pd.DataFrame()],
        points=ep.PointsScheme([25], drop=1),
        use_source_points=True,
    )
    assert (table.iloc[0].Points, table.iloc[0].R2, table.iloc[0].Dropped) == (
        12.5,
        0,
        0,
    )


def test_car_crew_and_driver_identity_and_dropped_scores() -> None:
    races = [
        pd.DataFrame(
            {
                "CarNumber": ["01", "9"],
                "Driver": ["A", "A"],
                "Crew": ["A; B", "A; C"],
                "Position": [1, 2],
            }
        ),
        pd.DataFrame(
            {"CarNumber": ["9"], "Driver": ["A"], "Crew": ["A; D"], "Position": [1]}
        ),
    ]
    scheme = ep.PointsScheme(
        [20, 10], drop=1, round_multipliers={"Short": 0.5, "Long": 2}
    )

    def score(by):
        return ep.compute_standings(
            races, points=scheme, by=by, round_names=["Short", "Long"]
        )

    row = score("Driver").iloc[0]
    assert (row.Points, row.Events, row.R1, row.R2, row.Dropped) == (40, 3, 15, 40, 15)
    assert len(score("Crew")) == 3
    assert score("CarNumber").set_index("CarNumber").Points.to_dict() == {
        "01": 10,
        "9": 40,
    }


@pytest.mark.parametrize(
    "broken",
    [b"POSITION;NUMBER;LAPS\n", b"NUMBER;LAPS\n1;4", b"POSITION;NUMBER;LAPS\n1.5;2;3"],
)
def test_bad_csv_does_not_block_later_rounds_or_retries(
    mock_manifests, monkeypatch, broken
) -> None:
    paths = [
        f"Results/13_2024/0{i}_R{i}/123_FIA WEC/202401011200_Race/01_Classification.CSV"
        for i in (1, 2)
    ]
    mock_manifests(paths, seasons=("13_2024",))
    valid = b"POSITION;NUMBER;LAPS\n1;7;3"
    attempts = []

    def download(url):
        attempts.append(url)
        return broken if len(attempts) == 1 else valid

    monkeypatch.setattr("endurancepy.alkamel.client.download", download)
    season = ep.get_season(2024, "WEC")
    season.load(laps=False)
    assert list(season.races()) == [2]
    season.load(laps=False)
    assert list(season.races()) == [1, 2]
    assert len(attempts) == 3


def test_unknown_year_and_preset(mock_manifests) -> None:
    mock_manifests([], seasons=("13_2024",))
    with pytest.raises(SessionNotAvailableError, match="2099"):
        ep.get_season(2099, "WEC")
    with pytest.raises(KeyError, match="wec_2099"):
        ep.compute_standings([], points="wec_2099")
