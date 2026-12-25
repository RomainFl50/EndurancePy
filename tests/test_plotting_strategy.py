"""Stop durations on ``plot_strategy`` and undercuts on ``plot_race_trace``."""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd
import pytest

import endurancepy as ep
from endurancepy import plotting

pytest.importorskip("plotly.graph_objects")


def _car(
    number: str,
    times: list[float],
    stops: dict[int, float | None],
    *,
    klass: str = "GT",
    drivers: tuple[str, ...] = ("A",),
) -> pd.DataFrame:
    """One car from its crossings and its stops (in-lap -> seconds in the pits)."""
    elapsed = pd.Series(pd.to_timedelta(times, unit="s"))
    lap = pd.Series(range(1, len(times) + 1), dtype="float64")
    in_lap = lap.isin(stops)
    stint = in_lap.shift(fill_value=False).cumsum() + 1
    return pd.DataFrame(
        {
            "CarNumber": number,
            "Class": klass,
            "Driver": [drivers[(s - 1) % len(drivers)] for s in stint],
            "LapNumber": lap,
            "LapTime": elapsed.diff().fillna(elapsed),
            "Time": elapsed,
            "Stint": stint.astype("float64"),
            "TrackStatus": "GF",
            "PitInTime": elapsed.where(in_lap),
            "PitTime": pd.to_timedelta(lap.map(stops).astype("float64"), unit="s"),
        }
    )


def _race() -> pd.DataFrame:
    """Car 7 stops first and jumps car 8; car 9 stays behind both."""
    return pd.concat(
        [
            _car("8", [100, 200, 300, 400, 510, 640], {5: 70.0}, drivers=("A", "B")),
            _car("7", [105, 204, 315, 440, 540, 638], {3: 64.5}),
            _car("9", [115, 215, 317, 425, 560, 660], {4: None}),
        ],
        ignore_index=True,
    )


def _stints(fig: Any) -> dict[tuple[str, int], tuple[str, str]]:
    """``(car, stint) -> (label, stop line of the hover)`` of every bar."""
    found = {}
    for trace in fig.data:
        if trace.type != "bar":
            continue
        labels = trace.text if trace.text is not None else [""] * len(trace.y)
        for car, label, data in zip(trace.y, labels, trace.customdata, strict=True):
            found[car, data[0]] = (label.strip("\u00a0"), data[5])
    return found


def _marks(fig: Any) -> list[Any]:
    return [t for t in fig.data if t.mode == "markers"]


def _lines(fig: Any) -> dict[str, dict[int, float]]:
    return {
        t.name: dict(zip(t.x.tolist(), t.y, strict=True))
        for t in fig.data
        if t.mode != "markers"
    }


# ---------------------------------------------------------------------------
# plot_strategy: stop durations
# ---------------------------------------------------------------------------


def test_stop_durations_belong_to_the_stint_they_end() -> None:
    stints = _stints(plotting.plot_strategy(_race(), show_stop_durations=True))
    assert stints["7", 1] == ("1:04", "<br>Pit stop on lap 3: 1:04.500")
    assert stints["8", 1] == ("1:10", "<br>Pit stop on lap 5: 1:10.000")
    # A stop of unknown length is still a stop, and gets no label.
    assert stints["9", 1] == ("", "<br>Pit stop on lap 4: N/A")
    # The last stint did not end in the pits.
    assert {stints[car, 2] for car in "789"} == {("", "")}


def test_stop_durations_are_only_in_the_hover_by_default() -> None:
    fig = plotting.plot_strategy(_race())
    assert all(t.text is None for t in fig.data)
    assert fig.layout.uniformtext.mode is None
    assert _stints(fig)["7", 1][1] == "<br>Pit stop on lap 3: 1:04.500"
    assert "%{customdata[5]}" in fig.data[0].hovertemplate


def test_labels_that_do_not_fit_are_hidden_not_squeezed() -> None:
    fig = plotting.plot_strategy(_race(), show_stop_durations=True)
    assert fig.layout.uniformtext.mode == "hide"
    assert fig.data[0].textposition == "inside"
    # Rows must be tall enough for the text, or every label would be hidden.
    cars = [_car(str(n), [100, 200, 300], {2: 60.0}) for n in range(1, 41)]
    field = pd.concat(cars, ignore_index=True)
    plain = plotting.plot_strategy(field).layout.height
    assert plotting.plot_strategy(field, show_stop_durations=True).layout.height > plain


def test_labels_keep_clear_of_the_driver_change_caret() -> None:
    fig = plotting.plot_strategy(_race(), show_stop_durations=True)
    labels = [text for text in fig.data[0].text if text]
    assert labels
    assert all(text[0] == text[-1] == "\u00a0" for text in labels)


def test_stop_durations_leave_driver_changes_and_bars_alone() -> None:
    plain = plotting.plot_strategy(_race())
    fig = plotting.plot_strategy(_race(), show_stop_durations=True)
    assert [t.name for t in fig.data] == [t.name for t in plain.data]
    assert list(fig.data[0].x) == list(plain.data[0].x)
    assert list(fig.data[0].base) == list(plain.data[0].base)
    (change,) = [t for t in fig.data if t.name == "Driver change"]
    assert (list(change.x), list(change.y)) == ([6], ["8"])


def test_long_repair_and_retirement_in_the_pits() -> None:
    laps = pd.concat(
        [
            _car("1", [100, 200, 63_100, 63_200], {2: 62_846.277}),
            _car("2", [101, 201], {2: None}),
            _car("3", [102, 202, 302], {}),
        ]
    )
    stints = _stints(plotting.plot_strategy(laps, show_stop_durations=True))
    assert stints["1", 1] == ("17:27:26", "<br>Pit stop on lap 2: 17:27:26.277")
    assert stints["2", 1] == ("", "<br>Pit stop on lap 2: N/A")
    assert stints["3", 1] == ("", "")


def test_stop_durations_match_the_pit_stop_table() -> None:
    laps = _race()
    stints = _stints(plotting.plot_strategy(laps, show_stop_durations=True))
    drawn = {key: hover for key, (_, hover) in stints.items() if hover}
    assert drawn == {
        (row.CarNumber, row.Stint): f"<br>Pit stop on lap {row.Lap}: "
        + (ep.format_timedelta(row.PitTime) or "N/A")
        for row in ep.strategy.pit_stops(laps).itertuples()
    }


def test_several_stops_in_one_stint_are_all_listed() -> None:
    laps = _car("7", [100, 200, 300, 400], {2: 60.0, 4: 90.0}).assign(Stint=1.0)
    stints = _stints(plotting.plot_strategy(laps, show_stop_durations=True))
    hover = "<br>Pit stop on lap 2: 1:00.000<br>Pit stop on lap 4: 1:30.000"
    assert stints["7", 1] == ("1:00 + 1:30", hover)


@pytest.mark.parametrize("column", ["PitInTime", "PitTime"])
@pytest.mark.parametrize("missing", ["dropped", "NaT", "None"])
def test_strategy_without_pit_data(column: str, missing: str) -> None:
    laps = _race()
    if missing == "dropped":
        laps = laps.drop(columns=column)
    else:
        laps[column] = pd.NaT if missing == "NaT" else None
    fig = plotting.plot_strategy(laps, show_stop_durations=True)
    stints = _stints(fig)
    assert len(stints) == 6
    assert {label for label, _ in stints.values()} == {""}
    # Without in-laps there is no stop; without durations the stop remains.
    assert bool(stints["7", 1][1]) == (column == "PitTime")


@pytest.mark.parametrize("blank", ["", "NaT", None])
def test_blank_pit_in_times_are_not_stops(blank: str | None) -> None:
    laps = _race()
    text = laps["PitInTime"].astype(str).astype("object")
    laps["PitInTime"] = text.where(laps["PitInTime"].notna(), blank)
    stints = _stints(plotting.plot_strategy(laps, show_stop_durations=True))
    drawn = {key for key, (_, hover) in stints.items() if hover}
    assert drawn == {("7", 1), ("8", 1), ("9", 1)}
    assert all(hover.count("Pit stop") <= 1 for _, hover in stints.values())
    if blank != "":  # pit_stops() may refuse an empty string
        table = ep.strategy.pit_stops(laps)
        assert drawn == set(zip(table["CarNumber"], table["Stint"], strict=True))


# ---------------------------------------------------------------------------
# plot_race_trace: undercuts
# ---------------------------------------------------------------------------


def test_undercuts_are_off_by_default() -> None:
    assert not _marks(plotting.plot_race_trace(_race()))


def test_undercut_sits_on_the_line_of_the_car_that_gained() -> None:
    laps = _race()
    fig = plotting.plot_race_trace(laps, undercuts=True)
    (mark,) = _marks(fig)
    assert mark.name == "First stopper gained"
    assert mark.legendgroup == "GT"  # hiding a class also hides its marks
    assert list(mark.x) == [6]  # the lap after the second stop
    assert mark.y[0] == _lines(fig)["7"][6]
    assert mark.customdata[0] == (
        "#7 (in on lap 3) vs #8 (in on lap 5)"
        "<br>Gap of #7: +4.000s → -2.000s (+ is behind)"
        "<br>#7 gained 6.000s, order changed"
        "<br>Not neutralised"
    )


def test_second_stopper_gaining_has_its_own_mark() -> None:
    laps = _race()
    laps = laps[laps["CarNumber"] != "9"]
    # Car 7 starts 4 s ahead instead, and comes out behind.
    first = (laps["CarNumber"] == "7") & (laps["LapNumber"] <= 2)
    laps.loc[first, "Time"] -= pd.Timedelta("8s")
    laps.loc[(laps["CarNumber"] == "7") & (laps["LapNumber"] == 6), "Time"] = (
        pd.Timedelta("643s")
    )
    fig = plotting.plot_race_trace(laps, undercuts=True)
    (mark,) = _marks(fig)
    assert mark.name == "Second stopper gained"
    assert mark.y[0] == _lines(fig)["8"][6]
    assert "<br>#8 gained 7.000s, order changed" in mark.customdata[0]


def test_only_adjacent_swaps_are_marked_unless_a_table_is_given() -> None:
    laps = _race()
    table = ep.undercuts(laps)
    swaps = table["Adjacent"] & table["OrderChanged"]
    assert 0 < swaps.sum() < len(table)

    def exchanges(fig: Any) -> int:
        return sum(text.count(" vs ") for m in _marks(fig) for text in m.customdata)

    assert exchanges(plotting.plot_race_trace(laps, undercuts=True)) == swaps.sum()
    everything = plotting.plot_race_trace(laps, undercuts=table)
    assert exchanges(everything) == len(table)
    assert any("same order" in t for m in _marks(everything) for t in m.customdata)
    assert any("not adjacent" in t for m in _marks(everything) for t in m.customdata)
    # Every point is on a car's line, and no two marks of a trace overlap.
    lines = _lines(everything)
    for mark in _marks(everything):
        points = list(zip(mark.x.tolist(), mark.y, strict=True))
        assert len(points) == len(set(points))
        for lap, y in points:
            assert any(line.get(lap) == y for line in lines.values())


def test_exchanges_ending_at_one_point_share_a_mark() -> None:
    laps = _race()
    row = ep.undercuts(laps).query("FirstCar == '7' and SecondCar == '8'")
    table = pd.concat([row, row.assign(SecondCar="9")])
    (mark,) = _marks(plotting.plot_race_trace(laps, undercuts=table))
    assert len(mark.x) == 1
    assert "vs #8" in mark.customdata[0] and "vs #9" in mark.customdata[0]


def test_gain_and_unchanged_gap_at_one_point_share_a_mark() -> None:
    laps = _race()
    row = ep.undercuts(laps).query("FirstCar == '7' and SecondCar == '8'")
    level = row.assign(
        SecondCar="9",
        GapAfter=row["GapBefore"],
        TimeGained=pd.Timedelta(0),
        GainedBy=pd.NA,
        OrderChanged=False,
    )
    for table in (pd.concat([row, level]), pd.concat([level, row])):
        (mark,) = _marks(plotting.plot_race_trace(laps, undercuts=table))
        assert mark.name == "First stopper gained"  # the gain decides the symbol
        assert list(mark.x) == [6]
        assert "#7 gained 6.000s" in mark.customdata[0]
        assert "No time gained" in mark.customdata[0]


def test_unchanged_gap_and_unknown_flags() -> None:
    laps = _race()
    table = ep.undercuts(laps).query("FirstCar == '7' and SecondCar == '8'")
    table = table.assign(
        GapAfter=table["GapBefore"],
        TimeGained=pd.Timedelta(0),
        GainedBy=pd.NA,
        OrderChanged=False,
        Neutralised=pd.NA,
    )
    fig = plotting.plot_race_trace(laps, undercuts=table)
    (mark,) = _marks(fig)
    assert mark.name == "No time gained"
    assert mark.y[0] == _lines(fig)["7"][6]
    assert "<br>No time gained, same order" in mark.customdata[0]
    assert mark.customdata[0].endswith("<br>Neutralisation unknown")
    neutral = plotting.plot_race_trace(laps, undercuts=table.assign(Neutralised=True))
    assert _marks(neutral)[0].customdata[0].endswith("<br>Neutralised")


def test_marks_follow_the_plotted_line_through_a_clock_reset() -> None:
    laps = _race()
    # The clock omits 1000 s that the lap times of lap 2 do include.
    second = laps["LapNumber"] == 2
    laps.loc[second, "LapTime"] += pd.Timedelta("1000s")
    fig = plotting.plot_race_trace(laps, undercuts=True)
    (mark,) = _marks(fig)
    assert mark.y[0] == _lines(fig)["7"][6]


def test_only_the_car_that_gained_must_be_drawn() -> None:
    laps = _race()
    table = ep.undercuts(laps).query("FirstCar == '7' and SecondCar == '8'")
    assert table["GainedBy"].tolist() == ["7"]
    # The hover tells the whole exchange, so the rival may be absent.
    winner = plotting.plot_race_trace(laps[laps["CarNumber"] == "7"], undercuts=table)
    (mark,) = _marks(winner)
    assert mark.y[0] == _lines(winner)["7"][6]
    assert "vs #8" in mark.customdata[0]
    loser = plotting.plot_race_trace(laps[laps["CarNumber"] == "8"], undercuts=table)
    assert not _marks(loser)
    early = laps[laps["LapNumber"] <= 3]
    assert not _marks(plotting.plot_race_trace(early, undercuts=table))


@pytest.mark.parametrize("column", ["PitInTime", "Class", "TrackStatus"])
def test_race_without_the_column(column: str) -> None:
    fig = plotting.plot_race_trace(_race().drop(columns=column), undercuts=True)
    assert len(_lines(fig)) == 3
    assert len(_marks(fig)) == (1 if column == "TrackStatus" else 0)


def test_race_without_undercuts() -> None:
    laps = _car("7", [100, 200, 300], {2: 60.0})
    assert not _marks(plotting.plot_race_trace(laps, undercuts=True))
    empty = ep.undercuts(laps)
    assert not _marks(plotting.plot_race_trace(_race(), undercuts=empty))


def test_padded_car_numbers_still_match() -> None:
    laps = _race()
    laps["CarNumber"] = " " + laps["CarNumber"]
    (mark,) = _marks(plotting.plot_race_trace(laps, undercuts=True))
    assert mark.customdata[0].startswith("#7 (in on lap 3) vs #8")


# ---------------------------------------------------------------------------
# Arguments
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", [None, "yes", 1, 0, []])
@pytest.mark.parametrize("laps", [_race(), pd.DataFrame()], ids=["race", "empty"])
def test_invalid_options_raise(value: Any, laps: pd.DataFrame) -> None:
    with pytest.raises(ValueError, match="show_stop_durations"):
        plotting.plot_strategy(laps, show_stop_durations=value)
    with pytest.raises(ValueError, match="undercuts"):
        plotting.plot_race_trace(laps, undercuts=value)


def test_undercut_table_must_have_its_columns() -> None:
    table = ep.undercuts(_race()).drop(columns=["GapAfter", "GainedBy"])
    with pytest.raises(ValueError, match=re.escape("GapAfter, GainedBy")):
        plotting.plot_race_trace(_race(), undercuts=table)


@pytest.mark.parametrize("laps", [_race(), pd.DataFrame()], ids=["race", "empty"])
@pytest.mark.parametrize(
    "column,value,message",
    [
        ("SecondLap", pd.NA, "SecondLap"),
        ("SecondLap", 5.5, "SecondLap"),
        ("SecondLap", "soon", "SecondLap"),
        ("FirstCar", None, "FirstCar"),
        ("FirstCar", "   ", "FirstCar"),
        ("SecondCar", "", "SecondCar"),
        ("SecondLap", True, "SecondLap"),
        ("SecondLap", np.inf, "SecondLap"),
        ("GapBefore", pd.NaT, "GapBefore"),
        ("GapAfter", "far", "GapAfter"),
        ("TimeGained", 6.0, "TimeGained"),  # seconds would be read as nanoseconds
        ("TimeGained", "6", "TimeGained"),  # unitless string also becomes nanoseconds
        ("OrderChanged", pd.NA, "OrderChanged"),
        ("Neutralised", "maybe", "Neutralised"),
    ],
)
def test_undercut_table_with_bad_values(
    column: str, value: Any, message: str, laps: pd.DataFrame
) -> None:
    table = ep.undercuts(_race())
    # One bad row among good ones is enough.
    values = [value, *table[column].tolist()[1:]]
    table[column] = pd.Series(values, index=table.index, dtype="object")
    with pytest.raises(ValueError, match=message):
        plotting.plot_race_trace(laps, undercuts=table)


def test_only_one_of_the_two_cars_can_gain() -> None:
    laps = _race()  # car 9 is plotted, so its mark would look right
    table = ep.undercuts(laps).query("FirstCar == '7' and SecondCar == '8'")
    with pytest.raises(ValueError, match="GainedBy that is not one of its two cars"):
        plotting.plot_race_trace(laps, undercuts=table.assign(GainedBy="9"))


def test_missing_gained_by_requires_zero_gain() -> None:
    laps = _race()
    table = ep.undercuts(laps).query("FirstCar == '7' and SecondCar == '8'").copy()
    table["GainedBy"] = pd.Series([pd.NA], index=table.index, dtype="string")
    with pytest.raises(ValueError, match="missing GainedBy with non-zero TimeGained"):
        plotting.plot_race_trace(laps, undercuts=table)


def test_undercut_table_may_come_from_text() -> None:
    laps = _race()
    table = ep.undercuts(laps)
    text = table.astype("object").where(table.notna(), None)
    for column in ("GapBefore", "GapAfter", "TimeGained"):
        text[column] = table[column].astype(str).astype("object")
    marks, expected = (
        [(m.name, list(m.x), list(m.y), list(m.customdata)) for m in _marks(fig)]
        for fig in (
            plotting.plot_race_trace(laps, undercuts=text),
            plotting.plot_race_trace(laps, undercuts=table),
        )
    )
    assert marks == expected


def test_options_accept_numpy_booleans_and_do_not_mutate() -> None:
    laps, table = _race(), ep.undercuts(_race())
    before, table_before = laps.copy(deep=True), table.copy(deep=True)
    assert _marks(
        plotting.plot_race_trace(laps, undercuts=np.True_)  # type: ignore[arg-type]
    )
    plotting.plot_race_trace(laps, undercuts=table)
    plotting.plot_strategy(
        laps,
        show_stop_durations=np.True_,  # type: ignore[arg-type]
    )
    pd.testing.assert_frame_equal(laps, before)
    pd.testing.assert_frame_equal(table, table_before)
