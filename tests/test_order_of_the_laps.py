"""Positions and gaps when a red flag stops the session clock (invented laps)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy.alkamel.analysis import read_analysis
from endurancepy.cache import Cache
from endurancepy.core import Laps
from endurancepy.reporting._race import read_race

#: Class of each car, and the real seconds of its crossings.
CARS = {
    "1": ("H", (100, 200, 300, 3990, 4100)),
    "2": ("H", (110, 210, 320, 4000, 4110)),
    "3": ("G", (150, 290, 3995, 4140, 4290)),  # ends its lap 3 after the restart
    "4": ("G", (155, 295, 3998, 4150, 4300)),
}
#: When the clock stops, and the seconds that it loses: it restarts 80 s behind.
STOPS = ((330, 3680),)
HEADER = "NUMBER;CLASS;LAP_NUMBER;LAP_TIME;ELAPSED;HOUR;FLAG_AT_FL"
WARNING = "positions and gaps may be wrong"


def _text(seconds: float) -> str:
    return str(pd.Timedelta(seconds=seconds)).replace("0 days ", "")


def _csv(
    cars: dict[str, tuple[str, tuple[int, ...]]] = CARS,
    stops: tuple[tuple[int, int], ...] = STOPS,
    *,
    hour: str = "%H:%M:%S",
    skip: tuple[tuple[str, int], ...] = (),
    no_hour: tuple[tuple[str, int], ...] = (),
    flags: dict[tuple[str, int], str] | None = None,
    extra: tuple[str, ...] = (),
) -> bytes:
    rows = [HEADER, *extra]
    for car, (klass, crossings) in cars.items():
        before = 0
        for lap, real in enumerate(crossings, 1):
            elapsed = real - sum(lost for at, lost in stops if real > at)
            now = pd.Timestamp("2024-05-11 13:00") + pd.Timedelta(seconds=real)
            clock = "" if (car, lap) in no_hour else now.strftime(hour)
            flag = (flags or {}).get((car, lap), "GF")
            if (car, lap) not in skip:
                rows.append(
                    f"{car};{klass};{lap};{_text(real - before)};{_text(elapsed)};"
                    f"{clock};{flag}"
                )
            before = real
    return "\n".join(rows).encode()


def _by_lap(laps: Laps, column: str) -> dict[str, list[float | None]]:
    """The values of a column by car, in seconds for the gaps."""
    values = laps[column]
    if column.startswith("Gap"):
        values = values.dt.total_seconds()
    values = values.astype("object").where(values.notna(), None)
    return {
        str(car): values.loc[rows].tolist()
        for car, rows in laps.groupby("CarNumber").groups.items()
    }


def _warnings(caplog: pytest.LogCaptureFixture) -> int:
    return sum(WARNING in record.getMessage() for record in caplog.records)


def test_positions_follow_the_real_order(caplog: pytest.LogCaptureFixture) -> None:
    laps = read_analysis(_csv())
    assert _by_lap(laps, "Position") == {
        "1": [1, 1, 1, 1, 1],
        "2": [2, 2, 2, 2, 2],
        "3": [3, 3, 3, 3, 3],
        "4": [4, 4, 4, 4, 4],
    }
    assert _by_lap(laps, "PositionInClass")["3"] == [1, 1, 1, 1, 1]
    assert _by_lap(laps, "PositionInClass")["4"] == [2, 2, 2, 2, 2]
    assert not _warnings(caplog)


def test_a_gap_across_the_stoppage_is_empty() -> None:
    laps = read_analysis(_csv())
    assert _by_lap(laps, "GapToLeader") == {
        "1": [0, 0, 0, 0, 0],
        "2": [10, 10, 20, 10, 10],
        "3": [50, 90, None, 150, 190],
        "4": [55, 95, None, 160, 200],
    }
    # Both cars of the class ended that lap after the restart.
    assert _by_lap(laps, "GapToLeaderInClass")["4"] == [5, 5, 3, 10, 10]


def test_a_smaller_session_time_after_the_restart_does_not_take_the_lead() -> None:
    # Car 3 crosses at 290 on the reset clock, ten seconds "ahead" of car 1.
    cars = {**CARS, "3": ("H", (150, 280, 3970, 4140, 4290))}
    laps = read_analysis(_csv(cars))
    for column in ("Position", "PositionInClass"):
        assert _by_lap(laps, column)["3"][2] == 3
    for column in ("GapToLeader", "GapToLeaderInClass"):
        gaps = _by_lap(laps, column)
        assert [gaps[car][2] for car in ("1", "2", "3")] == [0, 20, None]


def test_the_session_time_does_not_change() -> None:
    laps = read_analysis(_csv())
    third = laps[laps["CarNumber"].eq("3") & laps["LapNumber"].eq(3)]
    assert third["Time"].tolist() == [pd.Timedelta(seconds=315)]


def test_two_stoppages_and_missing_laps(caplog: pytest.LogCaptureFixture) -> None:
    cars = {
        "1": ("H", (100, 200, 300, 3990, 4100, 9000)),
        "2": ("H", (110, 210, 320, 4000, 4110, 9010)),
        "3": ("G", (150, 290, 3995, 4115, 9005, 9150)),
        "4": ("G", (155, 295, 3998, 4118, 9008, 9160)),
    }
    stops = ((330, 3680), (4120, 4900))
    laps = read_analysis(_csv(cars, stops, skip=(("2", 2), ("4", 4))))
    gaps = _by_lap(laps, "GapToLeader")
    assert gaps["2"] == [10, 20, 10, 10, 10]
    assert gaps["3"] == [50, 90, None, 125, None, 150]
    assert gaps["4"] == [55, 95, None, None, 160]
    # The lap 2 of car 2 is missing: it still counts for one lap by then.
    assert _by_lap(laps, "Position")["3"] == [3, 2, 3, 3, 3, 3]
    assert not _warnings(caplog)


def test_a_race_without_a_stoppage_is_ranked_by_its_clock(
    caplog: pytest.LogCaptureFixture,
) -> None:
    laps = read_analysis(_csv(stops=()))
    third = laps["LapNumber"].eq(3)
    gaps = laps.loc[third, "GapToLeader"].dt.total_seconds()
    assert gaps.tolist() == [0, 20, 3695, 3698]
    assert not _warnings(caplog)


def test_a_minute_of_the_day_is_enough_without_a_stoppage(
    caplog: pytest.LogCaptureFixture,
) -> None:
    read_analysis(_csv(stops=(), hour="%H:%M"))
    assert not _warnings(caplog)


@pytest.mark.parametrize(
    "options",
    [
        {"hour": ""},
        {"hour": "%H:%M"},
        {"no_hour": (("1", 3),)},  # the leader's last crossing before the stop
        {"no_hour": (("3", 3),)},  # its first crossing after the restart
    ],
    ids=["no time of day", "to the minute", "missing leader", "missing at restart"],
)
def test_without_a_proof_the_clock_decides_and_a_warning_tells(
    options: dict[str, object], caplog: pytest.LogCaptureFixture
) -> None:
    laps = read_analysis(_csv(**options))  # type: ignore[arg-type]
    assert _by_lap(laps, "Position")["3"][2] == 2  # as in 0.8.1
    assert _by_lap(laps, "GapToLeader")["3"][2] == 15
    assert _warnings(caplog) == 1


@pytest.mark.parametrize(
    "extra",
    [
        ";H;3;00:01:50;00:05:10;01:00:00;GF",  # no car, and a wrong time of day
        "9;H;0;00:01:50;00:05:10;01:00:00;GF",  # not a lap
        "9;H;1;00:01:50;;01:00:00;GF",  # never crossed the line
    ],
)
def test_an_unusable_row_changes_nothing(
    extra: str, caplog: pytest.LogCaptureFixture
) -> None:
    laps = read_analysis(_csv(extra=(extra,)))
    known = laps[laps["CarNumber"].isin(list(CARS))]
    expected = read_analysis(_csv())
    for column in ("Position", "GapToLeader"):
        assert _by_lap(known, column) == _by_lap(expected, column)
    assert not _warnings(caplog)


def test_a_row_without_a_car_proves_nothing(caplog: pytest.LogCaptureFixture) -> None:
    # One car alone after the restart: a second one must confirm its time of day.
    cars = {
        "1": ("H", (100, 200, 300)),
        "2": ("H", (110, 210, 320)),
        "3": ("G", (150, 290, 3995)),
    }
    alone = ";H;9;00:01:50;00:05:18;14:06:38;GF"
    laps = read_analysis(_csv(cars, extra=(alone,)))
    assert _by_lap(laps, "GapToLeader")["3"][2] == 15
    assert _warnings(caplog) == 1


def test_a_car_without_a_class_counts_overall() -> None:
    cars = {**CARS, "3": ("", CARS["3"][1])}
    laps = read_analysis(_csv(cars))
    assert _by_lap(laps, "Position")["3"] == [3, 3, 3, 3, 3]
    assert _by_lap(laps, "PositionInClass")["3"] == [None] * 5
    assert _by_lap(laps, "GapToLeaderInClass")["3"] == [None] * 5


def test_the_warning_comes_back_with_the_cache(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    publish: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    Cache.enable_cache(tmp_path)
    publish(_csv(hour=""), event="03_LAC D'AMBRE", session="202405111300_Race")
    ep.get_session(2024, "WEC", "Lac d'Ambre", "Race").load()
    monkeypatch.delattr("endurancepy.core.Session._load_via_discovery")
    assert _warnings(caplog) == 1
    caplog.clear()
    session = ep.get_session(2024, "WEC", "Lac d'Ambre", "Race")
    session.load()
    assert len(session.laps) == 20
    assert _warnings(caplog) == 1
    caplog.clear()
    session.load()  # now from memory
    assert _warnings(caplog) == 1


@pytest.mark.parametrize("refreshed", [False, True])
def test_only_the_laps_kept_after_a_weather_refresh_can_warn(
    mock_manifests: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    refreshed: bool,
) -> None:
    folder = "Results/13_2024/01_LAC DAMBRE/267_FIA WEC/202405111300_Race"
    mock_manifests([f"{folder}/23_Analysis_Race.CSV"], seasons=("13_2024",))
    data = _csv(hour="")
    monkeypatch.setattr("endurancepy.alkamel.client.download", lambda url: data)
    ep.get_session(2024, "WEC", 1, "Race").load(weather=False)
    assert _warnings(caplog) == 1
    caplog.clear()
    if refreshed:
        data = _csv()
    session = ep.get_session(2024, "WEC", 1, "Race")
    session.load()
    assert session.laps["Hour"].notna().all() == refreshed
    assert _warnings(caplog) == (0 if refreshed else 1)


# -- the report computes the positions again ----------------------------------
def test_the_report_keeps_the_real_order(caplog: pytest.LogCaptureFixture) -> None:
    session = ep.get_session(2024, "WEC", "Lac d'Ambre", "Race")
    session.load(source=_csv(), results_source=b"POSITION;NUMBER;CLASS\n1;3;g")
    renamed = read_race(session).laps
    assert set(renamed["Class"]) == {"H", "g"}
    for column in ("Position", "PositionInClass", "GapToLeader", "GapToLeaderInClass"):
        pd.testing.assert_series_equal(renamed[column], session.laps[column])
    assert not _warnings(caplog)


def test_the_laps_after_the_flag_still_prove_the_order() -> None:
    # Without its last lap, the second car of the restart proves nothing any more.
    cars = {
        "1": ("H", (100, 200, 300)),
        "2": ("H", (110, 210, 320, 3997)),
        "3": ("G", (150, 290, 3995)),
    }
    session = ep.get_session(2024, "WEC", "Lac d'Ambre", "Race")
    session.load(
        source=_csv(cars, flags={("2", 3): "FF"}),
        results_source=b"POSITION;NUMBER;CLASS\n1;3;g",
    )
    race = read_race(session).laps
    assert len(race) == 9
    assert len(session.laps) == 10
    assert set(race["Class"]) == {"H", "g"}
    assert _by_lap(race, "Position")["3"] == [3, 3, 3]
    assert _by_lap(race, "GapToLeader")["3"] == [50, 90, None]


def test_the_laps_after_the_flag_do_not_count() -> None:
    cars = {"1": ("H", (100, 200, 300, 420)), "2": ("H", (110, 210, 290, 400))}
    session = ep.get_session(2024, "WEC", "Lac d'Ambre", "Race")
    session.load(source=_csv(cars, (), flags={("2", 3): "FF"}))
    race = read_race(session).laps
    assert _by_lap(session.laps, "Position")["1"] == [1, 1, 2, 2]
    assert _by_lap(race, "Position")["1"] == [1, 1, 2, 1]
    assert _by_lap(race, "GapToLeader")["1"] == [0, 0, 10, 0]


@pytest.mark.parametrize("edited", ["no time of day", "too few laps"])
def test_the_report_warns_when_edited_laps_lose_the_proof(
    edited: str, caplog: pytest.LogCaptureFixture
) -> None:
    session = ep.get_session(2024, "WEC", "Lac d'Ambre", "Race")
    session.load(source=_csv(), results_source=b"POSITION;NUMBER;CLASS\n1;3;g")
    laps = session.laps
    session._laps = (
        laps.drop(columns="Hour")
        if edited == "no time of day"
        else laps[laps["LapNumber"].le(3) & laps["CarNumber"].ne("4")]
    )
    assert not _warnings(caplog)
    read_race(session)
    assert _warnings(caplog) == 1


def test_the_report_does_not_repeat_the_warning_of_the_load(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session = ep.get_session(2024, "WEC", "Lac d'Ambre", "Race")
    session.load(source=_csv(hour=""), results_source=b"POSITION;NUMBER;CLASS\n1;3;g")
    read_race(session)
    assert _warnings(caplog) == 1


# -- the chart of the gaps ----------------------------------------------------
@pytest.mark.parametrize("highlight", [False, True])
@pytest.mark.parametrize("in_class", [False, True])
def test_the_line_of_a_gap_stops_at_the_stoppage(
    highlight: bool, in_class: bool
) -> None:
    pytest.importorskip("plotly")
    from endurancepy.plotting import plot_gap

    cars = {**CARS, "3": ("H", CARS["3"][1])}
    laps = read_analysis(_csv(cars)).pick_classes("H")
    figure = plot_gap(laps, in_class=in_class, highlight=highlight)
    third = next(trace for trace in figure.data if trace.name == "3")
    assert list(third.x) == [1, 2, 3, 4, 5]
    assert pd.isna(third.y[2])
    assert not third.connectgaps
    assert third.mode == "lines"


def test_a_gap_between_two_empty_ones_is_a_point() -> None:
    pytest.importorskip("plotly")
    from endurancepy.plotting import plot_gap

    laps = read_analysis(_csv(stops=()))
    rows = laps["CarNumber"].eq("3") & laps["LapNumber"].isin([2, 4])
    laps.loc[rows, "GapToLeader"] = pd.NaT
    third = next(t for t in plot_gap(laps).data if t.name == "3")
    assert third.mode == "lines+markers"
    assert [size > 0 for size in third.marker.size] == [True, False, True, False, True]


def test_a_car_without_any_gap_has_no_line() -> None:
    pytest.importorskip("plotly")
    from endurancepy.plotting import plot_gap

    laps = read_analysis(_csv())
    laps.loc[laps["CarNumber"].eq("3"), "GapToLeader"] = pd.NaT
    assert [trace.name for trace in plot_gap(laps).data] == ["4", "1", "2"]
