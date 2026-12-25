"""Championship chart: every point is a row of the standings after that round."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy import PointsScheme, compute_standings, plotting
from endurancepy.plotting import (
    get_car_style,
    get_class_color,
    get_manufacturer_color,
    get_team_color,
    plot_standings_evolution,
)

pytest.importorskip("plotly")

_FIXTURE = Path(__file__).parent / "fixtures" / "classification_race_sample.csv"

#: Car -> class, manufacturer, team. Ferrari races in both classes.
_CARS = {
    "7": ("HYPERCAR", "Toyota", "Toyota Gazoo Racing"),
    "8": ("HYPERCAR", "Toyota", "Toyota Gazoo Racing"),
    "50": ("HYPERCAR", "Ferrari", "Ferrari AF Corse"),
    "54": ("LMGT3", "Ferrari", "Vista AF Corse"),
    "92": ("LMGT3", "Porsche", "Manthey PureRxcing"),
    "91": ("LMGT3", "Porsche", "Manthey EMA"),
}


def _round(*order: str, name: str | None = None) -> pd.DataFrame:
    """Results of the cars in finishing order, with half points as the source's."""
    frame = pd.DataFrame(
        [(car, *_CARS[car]) for car in order],
        columns=["CarNumber", "Class", "Manufacturer", "TeamName"],
    ).astype("string")
    frame["Position"] = pd.array(range(1, len(order) + 1), dtype="Int64")
    frame["PositionInClass"] = frame.groupby("Class").cumcount() + 1
    frame["Points"] = [10.5 / place for place in range(1, len(order) + 1)]
    if name is not None:
        frame["EventName"] = name
    return frame


@pytest.fixture
def rounds() -> list[pd.DataFrame]:
    """Four rounds: 91 joins at round 3, and 8 misses rounds 2 and 4."""
    return [
        _round("7", "8", "50", "92", "54"),
        _round("50", "7", "54", "92"),
        _round("8", "50", "7", "91", "92", "54"),
        _round("50", "7", "91", "54", "92"),
    ]


def _lines(fig: Any, per_class: bool = False) -> dict[Any, Any]:
    lines = {(t.name, t.legendgroup if per_class else None): t for t in fig.data}
    assert len(lines) == len(fig.data)
    return lines


def _assert_matches(
    fig: Any, tables: list[pd.DataFrame], numbers: list[int], by: str, column: str
) -> None:
    """Each line is exactly its entrant's rows of ``tables``, one per round."""
    per_class = "Class" in tables[-1]
    expected: dict[Any, list[tuple[int, Any]]] = {}
    for number, table in zip(numbers, tables, strict=True):
        for row in table.to_dict("records"):
            key = (row[by], row["Class"] if per_class else None)
            expected.setdefault(key, []).append((number, row[column]))
    drawn = {
        key: list(zip(line.x, line.y, strict=True))
        for key, line in _lines(fig, per_class).items()
    }
    assert drawn == expected


@pytest.mark.parametrize("metric", ["points", "position"])
@pytest.mark.parametrize(
    "options",
    [
        {},
        {"points": [10, 6, 4]},
        {"points": {1: 9, 3: 2}},
        {"points": "wec_2024", "per_class": True},
        {"points": PointsScheme([10, 6, 4, 1], drop=1)},
        {"points": PointsScheme([10, 6, 4, 1], drop=2, countback=True)},
        {"points": PointsScheme([10, 6, 4], drop=1), "per_class": True},
        {"by": "Manufacturer"},
        {"by": "Manufacturer", "best_only": True},
        {"by": "Manufacturer", "best_only": True, "per_class": True},
        {"by": "TeamName"},
        {"use_source_points": True},
        {"round_names": ["Qatar", "Imola", "Le Mans", "Bahrain"], "points": "wec_2024"},
    ],
    ids=str,
)
def test_every_point_equals_the_standings_after_that_round(
    rounds: list[pd.DataFrame], options: dict[str, Any], metric: str
) -> None:
    names = options.get("round_names")
    tables = [
        compute_standings(
            rounds[:done], **{**options, "round_names": names and names[:done]}
        )
        for done in range(1, 5)
    ]
    fig = plot_standings_evolution(rounds, metric=metric, **options)
    by = options.get("by", "CarNumber")
    _assert_matches(fig, tables, [1, 2, 3, 4], by, metric.capitalize())

    final = compute_standings(rounds, **options)
    per_class = options.get("per_class", False)
    last = {key: line.y[-1] for key, line in _lines(fig, per_class).items()}
    classes = final["Class"] if per_class else [None] * len(final)
    assert last == {
        (entrant, klass): value
        for entrant, klass, value in zip(
            final[by], classes, final[metric.capitalize()], strict=True
        )
    }


def test_dropped_scores_are_not_a_running_total() -> None:
    rounds = [_round("7", "50"), _round("50", "7"), _round("50", "7")]
    fig = plot_standings_evolution(rounds, points=PointsScheme([10, 6], drop=1))
    lines = _lines(fig)
    assert lines["7", None].y == (0, 10, 16)  # not 10, 16, 22
    assert lines["50", None].y == (0, 10, 20)
    # Label, points, scored in the round, position, wins, dropped, class.
    assert [tuple(row) for row in lines["7", None].customdata] == [
        ("R1", 0, 10, 1, 1, 10, "HYPERCAR"),
        ("R2", 10, 6, 2, 1, 6, "HYPERCAR"),
        ("R3", 16, 6, 2, 1, 6, "HYPERCAR"),
    ]
    assert "Dropped" in lines["7", None].hovertemplate


def test_ties_are_broken_again_after_each_round() -> None:
    # Level on points and wins after round 2, and the earliest best result is ahead.
    rounds = [_round("50", "7"), _round("7", "50"), _round("7", "50")]
    scheme = PointsScheme([10, 6], countback=True)
    lines = _lines(plot_standings_evolution(rounds, points=scheme, metric="position"))
    assert lines["50", None].y == (1, 1, 2)
    assert lines["7", None].y == (2, 2, 1)


@pytest.mark.parametrize("metric", ["points", "position"])
def test_late_entrant_starts_at_its_first_round(
    rounds: list[pd.DataFrame], metric: str
) -> None:
    lines = _lines(plot_standings_evolution(rounds, metric=metric))
    assert lines["91", None].x == (3, 4)
    # Missing a round afterwards does not end the line.
    assert lines["8", None].x == (1, 2, 3, 4)
    if metric == "points":
        assert lines["8", None].y == (18, 18, 43, 43)
        assert lines["8", None].customdata[1][2] == 0


def test_top_uses_the_final_standings(rounds: list[pd.DataFrame]) -> None:
    final = compute_standings(rounds)
    fig = plot_standings_evolution(rounds, top=2)
    assert [t.name for t in fig.data] == final["CarNumber"].tolist()[:2]
    assert len(plot_standings_evolution(rounds, top=99).data) == len(final)

    final = compute_standings(rounds, per_class=True)
    fig = plot_standings_evolution(rounds, top=2, per_class=True, metric="position")
    kept = final[final["Position"] <= 2]
    assert set(_lines(fig, True)) == set(
        zip(kept["CarNumber"], kept["Class"], strict=True)
    )
    assert sorted(t.y[-1] for t in fig.data) == [1, 1, 2, 2]


def test_legend_click_toggles_a_class_or_a_single_entrant(
    rounds: list[pd.DataFrame],
) -> None:
    fig = plot_standings_evolution(rounds, per_class=True)
    assert {t.legendgroup for t in fig.data} == {"HYPERCAR", "LMGT3"}
    assert fig.layout.legend.title.text == "Class"

    # Entrants are not grouped with one class: hiding it would empty the chart.
    hypercar = [race[race["Class"] == "HYPERCAR"] for race in rounds]
    fig = plot_standings_evolution(hypercar, per_class=True)
    assert {t.legendgroup for t in fig.data} == {None}
    assert fig.layout.legend.title.text == "HYPERCAR"


def test_colours_and_class_legend(rounds: list[pd.DataFrame]) -> None:
    for per_class in (False, True):
        fig = plot_standings_evolution(rounds, per_class=per_class)
        for line in fig.data:
            style = get_car_style(line.name, _CARS[line.name][0])
            assert (line.line.color, line.line.dash) == (style["color"], style["dash"])
            assert line.marker.symbol == style["symbol"]

    fig = plot_standings_evolution(rounds, per_class=True)
    groups = [t.legendgroup for t in fig.data]
    assert groups == ["HYPERCAR"] * 3 + ["LMGT3"] * 3
    titles = [t.legendgrouptitle.text for t in fig.data]
    assert titles == ["HYPERCAR", None, None, "LMGT3", None, None]
    final = compute_standings(rounds, per_class=True)
    in_order = [
        c for k in ("HYPERCAR", "LMGT3") for c in final[final.Class == k]["CarNumber"]
    ]
    assert [t.name for t in fig.data] == in_order

    fig = plot_standings_evolution(rounds, by="Manufacturer", per_class=True)
    ferraris = [t for t in fig.data if t.name == "Ferrari"]
    assert {t.line.color for t in ferraris} == {get_manufacturer_color("Ferrari")}
    assert len({(t.line.dash, t.marker.symbol) for t in ferraris}) == 2

    for line in plot_standings_evolution(rounds, by="TeamName").data:
        assert line.line.color == get_team_color(line.name)

    crews = [frame.assign(Crew="Crew " + frame["CarNumber"]) for frame in rounds]
    for line in plot_standings_evolution(crews, by="Crew").data:
        klass = _CARS[line.name.removeprefix("Crew ")][0]
        assert line.line.color == get_class_color(klass)


def test_hover_and_axes(rounds: list[pd.DataFrame]) -> None:
    fig = plot_standings_evolution(rounds, round_names=["A", "B", "C", "D"])
    assert fig.layout.xaxis.tickvals == (1, 2, 3, 4)
    assert fig.layout.xaxis.ticktext == ("R1 · A", "R2 · B", "R3 · C", "R4 · D")
    assert fig.layout.xaxis.tickangle == 0
    assert fig.data[0].customdata[0][0] == "R1 · A"
    assert fig.data[0].hovertemplate.startswith("Car %{fullData.name}<br>")
    assert "Dropped" not in fig.data[0].hovertemplate
    assert "customdata[6]" not in fig.data[0].hovertemplate
    assert fig.layout.title.text == "Championship points after each round"

    fig = plot_standings_evolution(
        rounds, by="Manufacturer", per_class=True, metric="position", title="Mine"
    )
    assert fig.data[0].hovertemplate.startswith("%{fullData.name} · %{customdata[6]}")
    assert fig.data[0].customdata[0][6] == "HYPERCAR"
    assert fig.layout.title.text == "Mine"
    assert fig.layout.yaxis.range == (2.5, 0.5)  # P1 at the top

    long_names = [f"Circuit number {n} of the season" for n in range(4)]
    fig = plot_standings_evolution(rounds, round_names=long_names)
    assert fig.layout.xaxis.tickangle == -35  # or Plotly hides the last label

    field = [pd.DataFrame({"CarNumber": range(30), "Position": range(1, 31)})]
    fig = plot_standings_evolution(field, metric="position")
    assert fig.layout.yaxis.range == (30.5, 0.5)
    assert fig.layout.yaxis.dtick is None


def test_round_labels_come_from_event_names() -> None:
    mixed = _round("7", "8")
    mixed["EventName"] = ["Imola", "Spa"]
    rounds = [_round("7", "8", name="Imola"), _round("8", "7"), mixed]
    fig = plot_standings_evolution(rounds)
    assert fig.layout.xaxis.ticktext == ("R1 · Imola", "R2", "R3")
    # They select the points scale too, as in compute_standings.
    fig = plot_standings_evolution(
        [_round("7", "8", name="Le Mans")], points="wec_2024"
    )
    assert [t.y for t in fig.data] == [(50,), (36,)]


def test_season_keeps_the_calendar_gap(
    mock_manifests: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = "Results/13_2024/{}/267_FIA WEC/202405041330_{}/01_Classification.CSV"
    mock_manifests(
        [
            base.format("01_LOSAIL", "Race"),
            base.format("02_IMOLA", "Free Practice"),
            base.format("03_LE MANS", "Race"),
        ],
        seasons=("13_2024",),
    )
    monkeypatch.setattr(
        "endurancepy.alkamel.client.download", lambda url: _FIXTURE.read_bytes()
    )
    season = ep.get_season(2024, "WEC")
    empty = plot_standings_evolution(season)
    assert len(empty.data) == 0 and empty.layout.title.text

    season.load(laps=False)
    options: dict[str, Any] = {"points": "wec_2024", "per_class": True}
    fig = plot_standings_evolution(season, **options)
    assert fig.layout.xaxis.tickvals == (1, 3)
    assert fig.layout.xaxis.ticktext == ("R1 · LOSAIL", "R3 · LE MANS")
    final = season.standings(**options)
    lines = _lines(fig, True)
    assert len(lines) == len(final) == 4
    for row in final.itertuples():
        line = lines[row.CarNumber, row.Class]
        assert line.x == (1, 3)
        assert line.y == (row.R1, row.Points)
        assert [point[2] for point in line.customdata] == [row.R1, row.R3]
    assert lines["8", "LMP1"].y == (38, 88)  # Qatar's table, then double at Le Mans

    with pytest.raises(ValueError, match="round_names"):
        plot_standings_evolution(season, round_names=["Losail", "Le Mans"])


def test_nothing_to_score_gives_an_empty_titled_figure() -> None:
    no_entry = _round("7", "8").iloc[:0]
    no_car = _round("7", "8").assign(CarNumber=pd.NA)
    for source in ([], iter([]), [pd.DataFrame()], [no_entry, no_entry], [no_car]):
        for metric in ("points", "position"):
            fig = plot_standings_evolution(source, metric=metric, title="Nothing")
            assert len(fig.data) == 0
            assert fig.layout.title.text == "Nothing"


def test_accepts_a_generator_and_an_empty_round_and_keeps_inputs() -> None:
    rounds = [_round("7", "50"), pd.DataFrame(), _round("50", "7")]
    before = [frame.copy(deep=True) for frame in rounds]

    def generate() -> Iterator[pd.DataFrame]:
        yield from rounds

    fig = plot_standings_evolution(generate(), points=PointsScheme([10, 6], drop=1))
    assert {t.name: t.y for t in fig.data} == {"50": (0, 6, 16), "7": (0, 10, 16)}
    for frame, copy in zip(rounds, before, strict=True):
        pd.testing.assert_frame_equal(frame, copy)


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"metric": "wins"}, "metric"),
        ({"metric": None}, "metric"),
        ({"metric": []}, "metric"),
        ({"top": 0}, "top"),
        ({"top": -1}, "top"),
        ({"top": 2.5}, "top"),
        ({"top": True}, "top"),
        ({"top": "3"}, "top"),
        ({"round_names": ["only one"]}, "round_names"),
        ({"by": "Nobody"}, "Nobody"),
    ],
)
def test_invalid_options_raise(
    rounds: list[pd.DataFrame], options: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        plot_standings_evolution(rounds, **options)
    if "by" not in options:  # checked even when there is nothing to draw
        with pytest.raises(ValueError, match=message):
            plot_standings_evolution([], **options)


@pytest.mark.parametrize(
    "source", [None, 3, "2024", _round("7", "8"), {1: "Imola"}, [None]]
)
def test_invalid_source_raises(source: Any) -> None:
    with pytest.raises(ValueError, match="source must be a Season"):
        plot_standings_evolution(source)


def test_unknown_points_system_raises_like_compute_standings() -> None:
    with pytest.raises(KeyError, match="nope"):
        plot_standings_evolution([], points="nope")


def test_missing_plotly_raises_clear_import_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "plotly", None)
    monkeypatch.setitem(sys.modules, "plotly.graph_objects", None)
    with pytest.raises(ImportError, match=r"endurancepy\[interactive\]"):
        plotting.plot_standings_evolution([])
