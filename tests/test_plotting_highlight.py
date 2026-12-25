"""``highlight``: a few cars that stand out on the race charts of a large class."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from endurancepy import plotting
from endurancepy._types import LAPS_COLUMNS, RESULTS_COLUMNS
from endurancepy.core import Laps, Session, SessionResults
from endurancepy.plotting import plot_gap, plot_race_trace, plot_strategy

pytest.importorskip("plotly.graph_objects")

LINES = [plot_race_trace, plot_gap]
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
        frame[column] = frame["Time"] - frame.groupby(keys)["Time"].transform("min")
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
    assert {t.legendgroup for t in fig.data} == {None}
    assert fig.layout.legend.title.text == "HYPERCAR"


@pytest.mark.parametrize("chart", CHARTS)
def test_charts_do_not_change_by_default(chart: Any) -> None:
    fig = chart(_session())
    assert fig == chart(_session(), highlight=False)
    colours = set(_colours(fig).values())
    assert colours == {plotting.get_class_color("HYPERCAR")}
    assert {t.visible for t in fig.data} == {None}
    assert {t.legendgroup for t in fig.data} == {"HYPERCAR"}


def test_colours_are_the_same_on_the_three_charts() -> None:
    session = _session()
    trace, gap, strategy = (_colours(c(session, highlight=True)) for c in CHARTS)
    assert trace == gap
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
    assert {t.legendgroup for t in fig.data} == {None}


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


def test_undercuts_are_marked_on_the_highlighted_cars_only() -> None:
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
    (mark,) = [t for t in fig.data if t.mode == "markers"]
    # The mark of car 8, whose line is hidden, would float and stretch the axis.
    assert len(mark.x) == 1
    assert mark.legendgroup is None
    line = next(t for t in fig.data if t.name == "7")
    assert mark.y[0] == line.y[list(line.x).index(mark.x[0])]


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


def test_undercuts_can_be_found_with_highlighted_cars() -> None:
    laps = _laps()
    marked = plot_race_trace(laps, undercuts=True, highlight=2)
    assert _shown(marked)[:2] == ["7", "007"]


@pytest.mark.parametrize("background", ["#FFFFFF", "#111418"])
def test_highlight_colours_are_readable(background: str) -> None:
    def luminance(colour: str) -> float:
        rgb = np.array([int(colour[i : i + 2], 16) for i in (1, 3, 5)]) / 255
        linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
        return float(linear @ [0.2126, 0.7152, 0.0722])

    fig = plot_gap(_session(), highlight=6)
    for line in fig.data[:6]:
        pair = sorted((luminance(line.line.color), luminance(background)))
        assert (pair[1] + 0.05) / (pair[0] + 0.05) >= 3
