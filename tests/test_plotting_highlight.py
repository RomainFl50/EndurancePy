"""``highlight``: a few cars that stand out on the race charts of a large class."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from endurancepy import plotting
from endurancepy._types import LAPS_COLUMNS, RESULTS_COLUMNS
from endurancepy.core import Laps, Session, SessionResults
from endurancepy.plotting import (
    plot_gap,
    plot_lap_evolution,
    plot_position_evolution,
    plot_race_trace,
    plot_strategy,
)

pytest.importorskip("plotly.graph_objects")

LINES = [plot_race_trace, plot_gap, plot_position_evolution, plot_lap_evolution]
CHARTS = [*LINES, plot_strategy]

# On the road: 7 leads, then 007, 6, 22, 51, 8, 38. Car 99 led and retired.
_PACE = {"7": 100, "007": 101, "6": 102, "22": 103, "51": 104, "8": 105, "38": 106}
_ORDER = [*_PACE, "99"]


def _laps(klass: str = "HYPERCAR", pace: dict[str, float] | None = None) -> Laps:
    """Ten laps per car, and four quick ones for the car that retires."""
    cars = []
    for car, seconds in (pace or {**_PACE, "99": 90}).items():
        lap = np.arange(1, 5 if car == "99" else 11, dtype="float64")
        cars.append(
            pd.DataFrame(
                {
                    "CarNumber": car,
                    "Class": klass,
                    "Driver": f"Driver {car}",
                    "LapNumber": lap,
                    "Stint": np.where(lap <= 3, 1.0, 2.0),
                    "LapTime": pd.to_timedelta(seconds, unit="s"),
                    "Time": pd.to_timedelta(lap * seconds, unit="s"),
                    "TrackStatus": np.where(lap == 5, "FCY", "GF"),
                    "Hour": np.where(lap > 6, 22.0, 18.0),
                }
            )
        )
    frame = pd.concat(cars, ignore_index=True)
    for column, keys in (
        ("GapToLeader", ["LapNumber"]),
        ("GapToLeaderInClass", ["LapNumber", "Class"]),
    ):
        times = frame.groupby(keys)["Time"]
        frame[column] = frame["Time"] - times.transform("min")
        place = "Position" if column == "GapToLeader" else "PositionInClass"
        frame[place] = times.rank(method="first").astype("Int64")
    return Laps(frame.reindex(columns=list(LAPS_COLUMNS)))


def _session(results: pd.DataFrame | None = None, laps: Laps | None = None) -> Session:
    session = Session(2030, "WEC", "Nowhere", "Race")
    session._laps = _laps() if laps is None else laps
    session._laps.session = session
    if results is not None:
        columns = list(RESULTS_COLUMNS)
        session._results = SessionResults(
            results.reindex(columns=columns), session=session
        )
        session._results_published = True
    return session


def _published(cars: list[str], **columns: Any) -> pd.DataFrame:
    frame = pd.DataFrame({"CarNumber": cars, "Position": range(1, len(cars) + 1)})
    return frame.assign(**columns)


def _shown(fig: Any) -> list[str]:
    """Cars drawn at first, in the order of the legend."""
    return [t.name for t in fig.data if t.visible is None or t.visible is True]


def _colours(fig: Any) -> dict[str, str]:
    return {t.name: t.marker.color for t in fig.data}


@pytest.mark.parametrize("chart", LINES)
def test_the_five_leaders_stand_out_and_the_others_are_a_click_away(chart: Any) -> None:
    fig = chart(_session(), highlight=True)
    assert [t.name for t in fig.data] == _ORDER
    assert _shown(fig) == _ORDER[:5]
    assert {t.visible for t in fig.data[5:]} == {"legendonly"}

    leaders, others = fig.data[:5], fig.data[5:]
    assert len({t.line.color for t in leaders}) == 5
    assert {t.line.dash for t in leaders} == {"solid"}
    assert {t.line.color for t in others} == {plotting.DEFAULT_COLOR}
    assert max(t.line.width for t in others) < min(t.line.width for t in leaders)


@pytest.mark.parametrize("chart", LINES)
def test_a_legend_click_acts_on_a_single_car(chart: Any) -> None:
    fig = chart(_session(), highlight=True)
    assert [t.legendgroup for t in fig.data] == _ORDER
    assert fig.layout.legend.title.text == "HYPERCAR"
    assert fig.layout.legend.groupclick is None  # "toggleitem" breaks on 5.18


def test_the_lines_do_not_change_by_default() -> None:
    # Values recorded before ``highlight`` existed.
    dashes = ["dot", "dashdot", "dashdot", "solid", "dot", "dot", "dashdot", "dashdot"]
    trace, gap = plot_race_trace(_session()), plot_gap(_session())
    for fig in (trace, gap):
        assert [t.name for t in fig.data] == [
            "6",
            "007",
            "7",
            "8",
            "22",
            "38",
            "51",
            "99",
        ]
        assert {t.line.color for t in fig.data} == {"#E10600"}
        assert {t.line.width for t in fig.data} == {None}
        assert [t.line.dash for t in fig.data] == dashes
        assert {t.visible for t in fig.data} == {None}
        assert {t.legendgroup for t in fig.data} == {"HYPERCAR"}
        assert fig.layout.legend.title.text == "Class"
        assert fig.layout.legend.tracegroupgap is None
        assert fig.layout.xaxis.title.text == "Lap"
        assert not fig.layout.annotations
    last = {t.name: t.y[-1] for t in trace.data}
    assert last == {
        "6": 10,
        "7": 30,
        "007": 20,
        "8": -20,
        "22": 0,
        "38": -30,
        "51": -10,
        "99": 52,
    }
    assert trace.layout.yaxis.title.text == "Δ to 1:43.000 ref pace (s)"
    assert trace.data[0].hovertemplate == (
        "Car %{fullData.name}<br>Lap %{x} · Δ%{y:+.1f}s<extra></extra>"
    )
    last = {t.name: t.y[-1] for t in gap.data}
    assert last == {
        "6": 20,
        "7": 0,
        "007": 10,
        "8": 50,
        "22": 30,
        "38": 60,
        "51": 40,
        "99": 0,
    }


def test_positions_and_lap_times_do_not_change_by_default() -> None:
    # Values recorded before these two charts had ``highlight``.
    laps = _laps()
    cars = ["6", "007", "7", "8", "22", "38", "51", "99"]
    dashes = ["dot", "dashdot", "dashdot", "solid", "dot", "dot", "dashdot", "dashdot"]
    places = plot_position_evolution(laps)
    times = plot_lap_evolution(laps)
    for fig, label in ((places, "Position"), (times, "Lap time")):
        assert [t.name for t in fig.data] == cars
        assert {t.line.color for t in fig.data} == {"#E10600"}
        assert {t.line.width for t in fig.data} == {None}
        assert [t.line.dash for t in fig.data] == dashes
        assert {t.mode for t in fig.data} == {"lines+markers"}
        assert {t.visible for t in fig.data} == {None}
        assert {t.legendgroup for t in fig.data} == {"HYPERCAR"}
        assert fig.layout.legend.title.text == "Class"
        assert fig.layout.legend.tracegroupgap is None
        assert fig.layout.yaxis.title.text == label
        assert not fig.layout.annotations
    assert {t.name: t.y[-1] for t in places.data} == {
        **{car: place for place, car in enumerate(_PACE, 1)},
        "99": 1,
    }
    assert tuple(places.layout.yaxis.range) == (8.5, 0.5)


@pytest.mark.parametrize("in_class", [False, True])
def test_the_axis_of_the_positions_keeps_room_for_the_hidden_cars(
    in_class: bool,
) -> None:
    fig = plot_position_evolution(_session(), in_class=in_class, highlight=1)
    assert _shown(fig) == ["7"]
    assert tuple(fig.layout.yaxis.range) == (8.5, 0.5)


@pytest.mark.parametrize(
    ("chart", "options"),
    [
        (plot_lap_evolution, {}),
        (plot_position_evolution, {}),
        (plot_position_evolution, {"in_class": True}),
        (plot_gap, {}),
        (plot_gap, {"in_class": True}),
    ],
)
def test_highlight_does_not_move_the_points(
    chart: Any, options: dict[str, bool]
) -> None:
    laps = pd.concat([_laps(), _laps("LMGT3", {"92": 103.5, "46": 120})])
    laps = laps.reset_index(drop=True)
    laps["LapTime"] += pd.to_timedelta(laps["LapNumber"], unit="s")
    times = laps.groupby("LapNumber")["Time"]
    laps["GapToLeader"] = laps["Time"] - times.transform("min")
    laps["Position"] = times.rank(method="first").astype("Int64")

    def points(**highlight: Any) -> dict[str, Any]:
        fig = chart(laps, **options, **highlight)
        return {t.name: (list(t.x), list(t.y)) for t in fig.data}

    assert points(highlight=True) == points()


@pytest.mark.parametrize("chart", [plot_gap, plot_position_evolution])
def test_highlight_keeps_in_class(chart: Any) -> None:
    laps = pd.concat([_laps(), _laps("LMGT3", {"92": 103.5, "46": 120})])
    laps.loc[laps["Class"] == "LMGT3", ["Position", "GapToLeader"]] = [
        9,
        pd.Timedelta(9, "s"),
    ]
    last = {
        in_class: {
            t.name: t.y[-1] for t in chart(laps, in_class=in_class, highlight=9).data
        }
        for in_class in (False, True)
    }
    assert last[False]["92"] == last[False]["46"] == 9
    assert last[True]["92"] == (0 if chart is plot_gap else 1)


def test_lap_times_keep_their_driver_with_highlight() -> None:
    first = plot_lap_evolution(_session(), highlight=["007"]).data[0]
    assert first.name == "007"
    assert set(first.customdata) == {"Driver 007"}


def test_the_strategy_does_not_change_by_default() -> None:
    laps = _laps()
    laps["Driver"] = laps["Driver"] + laps["Stint"].map({1.0: "a", 2.0: "b"})
    bars, changes = plot_strategy(laps).data
    assert (bars.name, bars.legendgroup) == ("HYPERCAR", "HYPERCAR")
    assert bars.marker.color == "#E10600"
    assert bars.marker.pattern.shape is None
    assert tuple(bars.customdata[0]) == (1, "Driver 007a", 3, 1, 3, "")
    assert bars.hovertemplate.startswith("Car %{y} · %{fullData.name}<br>")
    assert (changes.name, changes.legendgroup) == ("Driver change", None)
    assert changes.showlegend is None and len(changes.x) == 8
    fig = plot_strategy(laps)
    assert fig.layout.xaxis.title.text == "Lap number"
    assert list(fig.layout.yaxis.categoryarray) == [
        "6",
        "007",
        "7",
        "8",
        "22",
        "38",
        "51",
        "99",
    ]


def test_colours_are_the_same_on_every_chart() -> None:
    session = _session()
    *lines, strategy = (_colours(c(session, highlight=True)) for c in CHARTS)
    trace = lines[0]
    assert all(colours == trace for colours in lines)
    for chart in LINES:
        fig = chart(session, highlight=True)
        assert {t.name: t.line.color for t in fig.data} == trace
    assert {car: strategy[car] for car in _ORDER[:5]} == {
        car: trace[car] for car in _ORDER[:5]
    }


def test_a_line_that_cannot_be_drawn_does_not_shift_the_colours() -> None:
    laps = _laps()
    laps.loc[laps["CarNumber"] == "7", "GapToLeaderInClass"] = pd.NaT
    trace = plot_race_trace(laps, highlight=True)
    gap = plot_gap(laps, in_class=True, highlight=True)
    assert _shown(gap) == _ORDER[1:5]
    assert _colours(gap).items() <= _colours(trace).items()
    # The place stays empty, so the chart says why.
    assert [a.text for a in gap.layout.annotations] == ["No data here for car 7"]
    assert not trace.layout.annotations


def test_every_chart_names_the_cars_it_cannot_draw() -> None:
    laps = _laps()
    gone = laps["CarNumber"].isin(["7", "007"])
    laps.loc[gone, ["Time", "GapToLeader", "LapTime"]] = pd.NaT
    laps.loc[gone, "Position"] = pd.NA
    laps.loc[gone, "Stint"] = np.nan
    for chart in CHARTS:
        fig = chart(laps, highlight=["7", "007"])
        (note,) = fig.layout.annotations
        assert note.text == "No data here for car 7, 007"


def test_a_missing_lap_time_keeps_the_crossing() -> None:
    laps = _laps()
    laps.loc[laps["CarNumber"] == "7", "LapTime"] = pd.NaT
    fig = plot_race_trace(laps, highlight=1)
    assert _shown(fig) == ["7"]
    assert len(fig.data[0].x) == 10
    assert _shown(plot_race_trace(laps.drop(columns="LapTime"), highlight=1)) == ["7"]


@pytest.mark.parametrize("chart", LINES)
@pytest.mark.parametrize("count", [1, 3, np.int64(7), 50])
def test_how_many_cars(chart: Any, count: int) -> None:
    fig = chart(_session(), highlight=count)
    assert _shown(fig) == _ORDER[: int(count)]
    # More cars than colours: the dash then tells them apart.
    shown = fig.data[: int(count)]
    assert len({(t.line.color, t.line.dash) for t in shown}) == len(shown)


@pytest.mark.parametrize("chart", LINES)
def test_which_cars(chart: Any) -> None:
    # 007 and 7 are two cars; a number is a car once it is in a list.
    assert _shown(chart(_session(), highlight=["38", "007"])) == ["38", "007"]
    assert _shown(chart(_session(), highlight=[7, " 8 ", "7"])) == ["7", "8"]
    assert _shown(chart(_session(), highlight="007")) == ["007"]
    chosen = pd.Series(["99"], dtype="string")
    assert _shown(chart(_session(), highlight=chosen)) == ["99"]


@pytest.mark.parametrize("chart", CHARTS)
@pytest.mark.parametrize(
    "value", [0, -1, 2.5, None, [], "", b"7", [None], np.timedelta64(5, "s"), object()]
)
def test_invalid_values_raise(chart: Any, value: Any) -> None:
    for source in (_session(), pd.DataFrame()):
        with pytest.raises(ValueError, match="highlight"):
            chart(source, highlight=value)


@pytest.mark.parametrize("chart", CHARTS)
def test_an_unknown_car_is_named(chart: Any) -> None:
    with pytest.raises(ValueError, match="no laps of car 0070, 5.*007"):
        chart(_session(), highlight=["7", "0070", "5"])


@pytest.mark.parametrize("chart", LINES)
def test_the_published_classification_decides(chart: Any) -> None:
    # A penalty after the flag puts 7 behind; 99 keeps a position but retired.
    order = ["99", "007", "7", "6", "8", "51", "22", "38"]
    status = ["Retired", *["Classified"] * 7]
    session = _session(_published(order, Status=status))
    expected = [*order[1:], "99"]
    assert [t.name for t in chart(session, highlight=True).data] == expected
    # Laps know their session, also once filtered.
    laps = session.laps.pick_classes("hypercar")
    assert _shown(chart(laps, highlight=True)) == expected[:5]
    # A plain table does not: the order comes from its laps.
    assert _shown(chart(pd.DataFrame(laps), highlight=True)) == _ORDER[:5]


def test_positions_missing_from_the_classification() -> None:
    results = _published(["38", "8"], Status="Classified")
    fig = plot_gap(_session(results), highlight=True)
    assert _shown(fig) == ["38", "8", "7", "007", "6"]
    results = _published(_ORDER[::-1]).assign(Position=pd.NA)
    fig = plot_gap(_session(results), highlight=True)
    assert _shown(fig) == _ORDER[:5]


@pytest.mark.parametrize("read_results", [False, True])
def test_an_estimated_classification_is_not_a_published_one(read_results: bool) -> None:
    session = _session()
    if read_results:  # derives the results from the laps and keeps them
        assert session.results["CarNumber"].iloc[0] == "7"
    # Car 99 leads after four laps, and then retires.
    laps = session.laps.pick_classes("hypercar").pick_laps([1, 2, 3, 4])
    for source in (laps, pd.DataFrame(laps)):
        assert _shown(plot_race_trace(source, highlight=1)) == ["99"]
    assert (session._results is not None) is read_results


def test_minimal_laps_of_a_session_are_enough() -> None:
    columns = ["CarNumber", "LapNumber", "Time", "LapTime"]
    session = _session(laps=Laps(_laps()[columns]))
    assert _shown(plot_race_trace(session, highlight=1)) == ["7"]


def test_a_number_used_in_two_classes() -> None:
    gt = _laps("LMGT3", {"7": 120, "8": 121})
    both = Laps(pd.concat([_laps(), gt], ignore_index=True))
    results = pd.DataFrame(
        {
            "CarNumber": ["7", "8", "8", "7"],
            "Class": ["HYPERCAR", "HYPERCAR", "LMGT3", "LMGT3"],
            "Position": [1, 2, 3, 4],
        }
    )
    session = _session(results, both)
    for chart in CHARTS:
        laps = session.laps.pick_classes("LMGT3")
        assert _shown(chart(laps, highlight=1))[0] == "8"
        assert (
            _shown(chart(session.laps.pick_classes("Hypercar"), highlight=1))[0] == "7"
        )
        with pytest.raises(ValueError, match="7, 8 .*several classes.*one class"):
            chart(session, highlight=True)
        chart(session)  # still drawn without it


def test_the_order_never_loads_anything() -> None:
    laps = _laps()
    laps.session = Session(2030, "WEC", "Nowhere", "Race")  # not loaded
    assert _shown(plot_race_trace(laps, highlight=True)) == _ORDER[:5]


@pytest.mark.parametrize("chart", LINES)
def test_fewer_than_five_cars(chart: Any) -> None:
    laps = _laps().pick_cars(["8", "7"])
    assert _shown(chart(laps, highlight=True)) == ["7", "8"]


@pytest.mark.parametrize("chart", CHARTS)
def test_missing_classes(chart: Any) -> None:
    for laps in (_laps().assign(Class=pd.NA), _laps().drop(columns="Class")):
        fig = chart(laps, highlight=2)
        assert _shown(fig)[:2] == ["7", "007"]
        assert fig.layout.legend.title.text == "Car"


@pytest.mark.parametrize("chart", LINES)
def test_several_classes_are_one_field(chart: Any) -> None:
    gt = _laps("LMGT3", {"92": 103.5, "46": 120})
    fig = chart(pd.concat([_laps(), gt], ignore_index=True), highlight=True)
    assert _shown(fig) == ["7", "007", "6", "22", "92"]
    assert fig.layout.legend.title.text == "Car"
    assert [t.legendgroup for t in fig.data] == [t.name for t in fig.data]


@pytest.mark.parametrize("chart", CHARTS)
def test_nothing_to_draw(chart: Any) -> None:
    empty = _laps().iloc[:0]
    for source in (_session(laps=empty), empty, pd.DataFrame()):
        for highlight in (True, 3, ["7"]):
            assert len(chart(source, highlight=highlight).data) == 0


@pytest.mark.parametrize("chart", CHARTS)
def test_text_durations_and_integer_numbers(chart: Any) -> None:
    pace = {car: s for car, s in _PACE.items() if car != "007"}
    frame = pd.DataFrame(_laps(pace=pace))
    frame["CarNumber"] = frame["CarNumber"].astype(int)
    for column in ("Time", "LapTime", "GapToLeader"):
        frame[column] = frame[column].astype(str)
    before = frame.copy(deep=True)
    assert _shown(chart(frame, highlight=2))[:2] == ["7", "6"]
    pd.testing.assert_frame_equal(frame, before)


@pytest.mark.parametrize("chart", CHARTS)
def test_bands_are_still_added(chart: Any) -> None:
    session = _session()
    fig = chart(session, highlight=True)
    plotting.add_track_status(fig, session)
    plotting.add_day_night(fig, session)
    assert [a.text for a in fig.layout.annotations] == ["FCY", "Night"]


def test_undercuts_follow_the_line_of_their_car() -> None:
    table = pd.DataFrame(
        {
            "FirstCar": ["8", "7"],
            "SecondCar": ["51", "007"],
            "FirstLap": [3, 3],
            "SecondLap": [4, 4],
            "GapBefore": pd.to_timedelta([1, 1], unit="s"),
            "GapAfter": pd.to_timedelta([-1, -1], unit="s"),
            "TimeGained": pd.to_timedelta([2, 2], unit="s"),
            "GainedBy": ["8", "7"],
            "OrderChanged": True,
            "Adjacent": True,
            "Neutralised": False,
        }
    )
    fig = plot_race_trace(_session(), undercuts=table, highlight=True)
    lines = {t.name: t for t in fig.data if t.mode == "lines"}
    marks = {t.legendgroup: t for t in fig.data if t.mode == "markers"}
    # A mark is shown and hidden with its line, by the same legend entry.
    assert set(marks) == {"7", "8"}
    for car, visible in (("7", True), ("8", "legendonly")):
        mark, line = marks[car], lines[car]
        assert mark.visible == line.visible == visible
        assert line.legendgroup == car
        assert mark.showlegend is False
        assert mark.y[0] == line.y[list(line.x).index(mark.x[0])]
    assert fig.layout.xaxis.title.text == "Lap (▲ first stopper gained)"


def test_strategy_rows_follow_the_finishing_order() -> None:
    fig = plot_strategy(_session(), highlight=True)
    assert list(fig.layout.yaxis.categoryarray) == _ORDER
    assert [t.name for t in fig.data] == [*_ORDER[:5], "Other cars"]
    # Every car keeps its row, so nothing is hidden.
    assert {t.visible for t in fig.data} == {None}
    assert set(fig.data[5].y) == set(_ORDER[5:])
    assert fig.data[5].marker.color == plotting.DEFAULT_COLOR
    assert {row[6] for t in fig.data[:6] for row in t.customdata} == {"HYPERCAR"}
    assert fig.layout.legend.title.text == "HYPERCAR"


def test_driver_changes_follow_the_bars_of_their_car() -> None:
    laps = _laps()
    laps["Driver"] = laps["Driver"] + laps["Stint"].map({1.0: "a", 2.0: "b"})
    fig = plot_strategy(laps, highlight=2)
    marks = [t for t in fig.data if t.type == "scatter"]
    assert [t.legendgroup for t in marks] == ["7", "007", "Other cars"]
    assert {t.showlegend for t in marks} == {False}
    assert set(marks[2].y) == set(_ORDER[2:])
    assert {t.legendgroup for t in fig.data} == {"7", "007", "Other cars"}
    assert fig.layout.xaxis.title.text == "Lap number (▼ driver change)"


def test_strategy_with_every_car_highlighted_has_no_others() -> None:
    fig = plot_strategy(_session(), highlight=len(_ORDER), show_stop_durations=True)
    assert [t.name for t in fig.data] == _ORDER
    # Bars have no dash: a pattern separates the cars that share a colour.
    looks = {(t.marker.color, t.marker.pattern.shape) for t in fig.data}
    assert len(looks) == len(_ORDER)


def _neutralised() -> Laps:
    """The same race with laps 5 to 7 four times slower for everybody."""
    laps = _laps()
    slow = laps["LapNumber"].between(5, 7)
    laps["LapTime"] = laps["LapTime"].where(~slow, laps["LapTime"] * 4)
    laps["Time"] = laps.groupby("CarNumber")["LapTime"].cumsum()
    return laps


def _trace(fig: Any) -> pd.DataFrame:
    """One column of y values per car, by lap."""
    return pd.DataFrame({t.name: pd.Series(t.y, index=t.x) for t in fig.data})


def test_a_neutralisation_does_not_crush_the_highlighted_trace() -> None:
    laps = _neutralised()
    lines = _trace(plot_race_trace(laps, highlight=True))
    assert lines["7"].iloc[[0, -1]].tolist() == pytest.approx([0, 0])

    elapsed = laps.pivot(index="LapNumber", columns="CarNumber", values="Time")
    elapsed = elapsed.apply(lambda times: times.dt.total_seconds())
    # Side by side, the lines still give the true gaps.
    for car in _ORDER:
        gaps = (elapsed[car] - elapsed["7"]).dropna()
        assert (lines["7"] - lines[car]).dropna().tolist() == pytest.approx(
            gaps.tolist()
        )

    def height(frame: pd.DataFrame) -> float:
        top = frame[_ORDER[:5]]
        return float(top.max().max() - top.min().min())

    assert height(lines) < height(_trace(plot_race_trace(laps))) / 5


def test_the_trace_does_not_depend_on_how_many_cars_stand_out() -> None:
    laps = _neutralised()
    five, one = (_trace(plot_race_trace(laps, highlight=h)) for h in (True, ["38"]))
    pd.testing.assert_frame_equal(five, one[five.columns])


def test_the_trace_of_a_few_laps_or_a_single_one() -> None:
    window = _neutralised().pick_laps(range(6, 10))
    lines = _trace(plot_race_trace(window, highlight=True))
    assert lines["7"].iloc[[0, -1]].tolist() == pytest.approx([0, 0])
    single = _trace(plot_race_trace(_laps().pick_laps(8), highlight=True))
    assert single["7"].tolist() == [0]


def _drive(laps: dict[str, dict[int, float]]) -> pd.DataFrame:
    """Laps from the elapsed seconds of each car at each lap."""
    rows = [(car, lap, t) for car, times in laps.items() for lap, t in times.items()]
    frame = pd.DataFrame(rows, columns=["CarNumber", "LapNumber", "Time"])
    frame["LapTime"] = pd.to_timedelta(100, unit="s")
    frame["Time"] = pd.to_timedelta(frame["Time"], unit="s")
    return frame


def _deltas(source: Any, highlight: Any = True) -> dict[str, list[float]]:
    fig = plot_race_trace(source, highlight=highlight)
    return {t.name: [round(float(y), 6) for y in t.y] for t in fig.data}


def test_reference_of_an_asymmetric_field() -> None:
    # Median of laps 2 and 3: 110 and 300 s, hence 110 and 410 s after
    # lap 1. Car 1 takes 400 s, so the reference is 5 s quicker on each lap.
    field = {
        "1": {1: 90, 2: 190, 3: 490},
        "2": {1: 100, 2: 210, 3: 510},
        "3": {1: 100, 2: 300, 3: 900},
    }
    assert _deltas(_drive(field)) == {
        "1": [0, 5, 0],
        "2": [-10, -15, -20],
        "3": [-10, -105, -410],
    }


def test_reference_with_missing_laps() -> None:
    pace = {"1": 100, "2": 101}
    # Lap 2 is missing for everybody, then for one car only.
    field = {car: {lap: lap * s for lap in (1, 3, 4)} for car, s in pace.items()}
    assert _deltas(_drive(field)) == {"1": [0, 0, 0], "2": [-1, -3, -4]}
    field["2"] = {lap: lap * 101 for lap in (1, 2, 3, 4)}
    assert _deltas(_drive(field)) == {"1": [0, 0, 0], "2": [-1, -2, -3, -4]}


def test_reference_when_the_clock_stops() -> None:
    # A stoppage of 600 s counts in the lap times but not in the elapsed times.
    field = {
        c: {lap: lap * s for lap in range(1, 5)} for c, s in (("1", 100), ("2", 101))
    }
    frame = _drive(field)
    frame.loc[frame["LapNumber"] == 2, "LapTime"] += pd.Timedelta(600, unit="s")
    assert _deltas(frame) == {"1": [0, 0, 0, 0], "2": [-1, -2, -3, -4]}


def test_the_trace_says_what_its_reference_is() -> None:
    fig = plot_race_trace(_session(), highlight=["38"])
    assert fig.layout.yaxis.title.text == (
        "Δ to the median pace, level with car 7 at both ends (s)"
    )
    assert "median pace" in fig.data[0].hovertemplate
    assert "car 7" in fig.data[0].hovertemplate


def test_undercuts_can_be_found_with_highlighted_cars() -> None:
    laps = _laps()
    marked = plot_race_trace(laps, undercuts=True, highlight=2)
    assert _shown(marked)[:2] == ["7", "007"]


@pytest.mark.parametrize("template", ["plotly", "plotly_white", "plotly_dark"])
def test_highlight_colours_are_readable(template: str) -> None:
    import plotly.io as pio

    background = pio.templates[template].layout.plot_bgcolor

    def luminance(colour: str) -> float:
        if colour.startswith("rgb("):
            values = [int(v) for v in colour[4:-1].split(",")]
        elif colour == "white":
            values = [255] * 3
        else:
            values = [int(colour[i : i + 2], 16) for i in (1, 3, 5)]
        rgb = np.array(values) / 255
        linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
        return float(linear @ [0.2126, 0.7152, 0.0722])

    fig = plot_gap(_session(), highlight=6)
    for line in fig.data[:6]:
        pair = sorted((luminance(line.line.color), luminance(background)))
        assert (pair[1] + 0.05) / (pair[0] + 0.05) >= 3


def _two_classes(results: pd.DataFrame) -> Session:
    """Cars 7 and 8 in Hypercar and car 83 in LMGT3, with these results."""
    field = [
        _laps("HYPERCAR", {"8": 100, "7": 101}),
        _laps("LMGT3", {"83": 120}),
    ]
    return _session(results, Laps(pd.concat(field, ignore_index=True)))


def test_a_classification_with_some_classes_missing() -> None:
    session = _two_classes(
        pd.DataFrame(
            {
                "CarNumber": ["8", "7", "83"],
                "Class": [pd.NA, pd.NA, "LMGT3"],
                "Position": [1, 2, 3],
                "Status": ["Retired", "Classified", "Classified"],
            }
        )
    )
    hypercars = session.laps.pick_classes("HYPERCAR")
    for chart in LINES:
        assert _shown(chart(hypercars, highlight=1)) == ["7"]
        assert [t.name for t in chart(session, highlight=1).data] == ["7", "83", "8"]


def test_a_number_alone_only_counts_when_it_is_unambiguous() -> None:
    # Two rows of car 7 without a class, then one that belongs to another class.
    for classes in ([pd.NA, pd.NA, "HYPERCAR"], ["LMP2", "LMP3", "HYPERCAR"]):
        results = pd.DataFrame(
            {"CarNumber": ["7", "7", "8"], "Class": classes, "Position": [1, 2, 3]}
        )
        laps = _two_classes(results).laps.pick_classes("HYPERCAR")
        assert _shown(plot_gap(laps, highlight=1)) == ["8"]
    # The exact class comes first.
    results["Class"] = ["HYPERCAR", pd.NA, "HYPERCAR"]
    laps = _two_classes(results).laps.pick_classes("HYPERCAR")
    assert _shown(plot_gap(laps, highlight=1)) == ["7"]


@pytest.mark.parametrize("chart", CHARTS)
def test_laps_that_a_chart_cannot_draw(chart: Any) -> None:
    bare = pd.DataFrame({"CarNumber": ["7"], "LapNumber": [1]})
    blank = bare.assign(Time=pd.NaT, LapTime=pd.NaT, GapToLeader=pd.NaT, Stint=np.nan)
    unplaced = blank.assign(Position=pd.NA)
    for source in (bare, blank, unplaced, blank.assign(Position="x")):
        for highlight in (["7"], True):
            fig = chart(source, highlight=highlight)
            assert not fig.data
            (note,) = fig.layout.annotations
            assert note.text == "No data here for car 7"
        with pytest.raises(ValueError, match="no laps of car 404"):
            chart(source, highlight=["404"])
        assert not chart(source).layout.annotations
    # Without laps, there is no car to look for.
    for source in (pd.DataFrame(), bare.iloc[:0], bare.drop(columns="LapNumber")):
        fig = chart(source, highlight=["404"])
        assert not fig.data and not fig.layout.annotations


def test_reference_between_laps_that_no_car_links() -> None:
    # The laps that are known take 100 and 101 s, so lap 3 takes 100.5 s.
    field = {"7": {1: 100, 2: 200}, "8": {3: 303, 4: 404}}
    assert _deltas(_drive(field)) == {"8": [0, 0], "7": [2.5, 2.5]}
    # No lap is known here: the times since the start give 100 s a lap.
    assert _deltas(_drive({"7": {1: 100}, "8": {3: 300}})) == {"8": [0], "7": [0]}
