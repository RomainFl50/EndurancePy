"""Estimates made from the laps when a red flag stops the session clock."""

from __future__ import annotations

import pandas as pd
import pytest

import endurancepy as ep
from endurancepy._clock import real_order
from endurancepy.alkamel.analysis import read_analysis
from endurancepy.core import Session
from endurancepy.reporting import _sections
from endurancepy.reporting._crossings import with_known_leaders
from endurancepy.reporting._race import read_race
from endurancepy.results import from_laps
from test_order_of_the_laps import CARS, STOPS, _csv, _warnings

#: The race ends on lap 3. On the reset clock, car 3 ends it at 290 seconds, "before"
#: car 1 (300) and car 2 (320), and car 4 at 318.
SHORT = {
    "1": ("H", (100, 200, 300)),
    "2": ("H", (110, 210, 320)),
    "3": ("H", (150, 280, 3970)),
    "4": ("G", (155, 295, 3998)),
}


def _load(**options: object) -> Session:
    session = ep.get_session(2024, "WEC", "Lac d'Ambre", "Race")
    session.load(source=_csv(**{"cars": SHORT, **options}))  # type: ignore[arg-type]
    return session


# -- the estimated results ----------------------------------------------------
def test_the_estimated_order_is_the_real_one(caplog: pytest.LogCaptureFixture) -> None:
    results = _load().results
    assert results["CarNumber"].tolist() == ["1", "2", "3", "4"]
    assert results["PositionInClass"].tolist() == [1, 2, 3, 1]
    # The time stays the one of the session clock.
    assert results["Time"].dt.total_seconds().tolist() == [300, 320, 290, 318]
    assert not _warnings(caplog)


def test_a_plain_table_of_laps_proves_its_own_order() -> None:
    laps = pd.DataFrame(read_analysis(_csv(SHORT)))
    assert from_laps(laps)["CarNumber"].tolist() == ["1", "2", "3", "4"]


def test_some_of_the_laps_keep_the_order_of_the_session(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Car 3 alone, after the restart, would prove nothing.
    laps = _load().laps.pick_cars(["1", "3"])
    assert from_laps(laps)["CarNumber"].tolist() == ["1", "3"]
    battles = ep.battles(laps, within=15, min_laps=1)
    assert battles.empty
    assert not _warnings(caplog)


def test_a_timed_session_does_not_need_the_order(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session = ep.get_session(2024, "WEC", "Lac d'Ambre", "Qualifying")
    session.load(source=_csv(SHORT, hour=""))
    caplog.clear()
    assert session.results["CarNumber"].tolist()[0] == "1"
    assert not _warnings(caplog)


# -- battles ------------------------------------------------------------------
def test_cars_apart_by_a_stoppage_do_not_fight() -> None:
    table = ep.battles(_load(), within=11, min_laps=1)
    pairs = table[["CarA", "CarB", "FromLap", "ToLap"]].to_numpy().tolist()
    # On the reset clock, cars 1 and 3 are 10 seconds apart on lap 3.
    assert pairs == [["1", "2", 1, 2]]


def test_a_battle_after_the_restart_counts() -> None:
    table = ep.battles(_load(cars=CARS), within=6, min_laps=3)
    assert table[["CarA", "CarB", "FromLap", "ToLap"]].to_numpy().tolist() == [
        ["3", "4", 1, 3]
    ]


# -- without a proof ----------------------------------------------------------
def test_without_a_proof_the_clock_decides_and_the_load_has_warned(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session = _load(hour="")
    assert _warnings(caplog) == 1
    assert session.results["CarNumber"].tolist() == ["3", "1", "4", "2"]
    ep.battles(session)
    assert _warnings(caplog) == 1


def test_a_plain_table_without_a_proof_warns(caplog: pytest.LogCaptureFixture) -> None:
    laps = pd.DataFrame(read_analysis(_csv(SHORT))).drop(columns="Hour")
    assert not _warnings(caplog)
    assert from_laps(laps)["CarNumber"].tolist() == ["3", "1", "4", "2"]
    assert _warnings(caplog) == 1


def test_edited_laps_warn_once(caplog: pytest.LogCaptureFixture) -> None:
    session = _load()
    session._laps = session.laps.drop(columns="Hour")
    ep.battles(session)
    ep.battles(session)
    assert _warnings(caplog) == 1


def test_laps_edited_in_place_change_the_order() -> None:
    session = _load()
    assert ep.battles(session, within=11, min_laps=1)["ToLap"].tolist() == [2]
    # Car 2 now ends lap 3 ten seconds after car 1.
    second = session.laps["CarNumber"].eq("2") & session.laps["LapNumber"].eq(3)
    earlier = pd.Timedelta(seconds=10)
    session.laps.loc[second, ["Time", "LapTime"]] -= earlier
    session.laps.loc[second, "Hour"] -= 10 / 3600
    assert ep.battles(session, within=11, min_laps=1)["ToLap"].tolist() == [3]


# -- any table can be passed --------------------------------------------------
@pytest.mark.parametrize("plain", [False, True])
def test_a_repeated_index_changes_nothing(plain: bool) -> None:
    laps = _load(stops=()).laps.pick_laps(3).copy()
    laps.loc[laps["CarNumber"] == "1", "Time"] = pd.NaT
    laps.index = pd.Index([1, 1, 3, 4])
    table = pd.DataFrame(laps) if plain else laps
    assert from_laps(table)["CarNumber"].tolist() == ["2", "3", "4", "1"]


def test_a_session_can_have_a_repeated_index() -> None:
    session = _load()
    session.laps.index = pd.Index([0] * len(session.laps))
    assert session.results["CarNumber"].tolist() == ["1", "2", "3", "4"]
    assert ep.battles(session, within=11, min_laps=1)["ToLap"].tolist() == [2]
    assert read_race(session).results["CarNumber"].tolist() == ["1", "2", "3", "4"]


def test_a_copy_keeps_its_own_order_after_a_reload() -> None:
    ordinary = {
        **SHORT,
        "3": ("H", (150, 280, 290)),
        "4": ("G", (155, 295, 318)),
    }
    session = _load(cars=ordinary, stops=())
    old = session.laps.copy()
    expected = ["3", "1", "4", "2"]
    assert from_laps(old)["CarNumber"].tolist() == expected
    session.load(source=_csv(SHORT))
    assert from_laps(old)["CarNumber"].tolist() == expected
    assert session.results["CarNumber"].tolist() == ["1", "2", "3", "4"]


def test_a_lap_without_a_class_still_proves_the_order(
    caplog: pytest.LogCaptureFixture,
) -> None:
    laps = pd.DataFrame(_load().laps)
    laps.loc[laps["CarNumber"].eq("4"), "Class"] = pd.NA
    table = ep.battles(laps, within=15, min_laps=1)
    assert table[["CarA", "CarB", "ToLap"]].to_numpy().tolist() == [["1", "2", 2]]
    assert not _warnings(caplog)


@pytest.mark.parametrize(
    "columns",
    [
        {"Hour": pd.NaT},
        {"Hour": "bad"},
        {"Hour": 1e300},
        {"LapTime": "bad"},
        {"LapTime": pd.Timedelta.min},
        {"LapTime": float("inf")},
    ],
    ids=str,
)
def test_an_unusable_column_proves_nothing(columns: dict[str, object]) -> None:
    laps = pd.DataFrame(_load(stops=()).laps).assign(**columns)
    if "LapTime" not in columns:
        assert from_laps(laps)["CarNumber"].tolist() == ["1", "2", "3", "4"]
    assert len(ep.battles(laps, within=11, min_laps=1)) == 1


@pytest.mark.parametrize("name", ["Hour", "LapTime"])
def test_a_repeated_column_changes_nothing(name: str) -> None:
    laps = pd.DataFrame(_load().laps)
    table = pd.concat([laps, laps[[name]]], axis=1)
    assert ep.battles(table, within=11, min_laps=1)["ToLap"].tolist() == [2]


def test_an_impossible_time_changes_nothing() -> None:
    laps = pd.DataFrame(_load(stops=()).laps)
    laps.loc[laps["LapNumber"].eq(1), "Time"] = pd.Timedelta.min
    assert from_laps(laps)["CarNumber"].tolist() == ["1", "2", "3", "4"]


def test_two_sessions_have_a_clock_each(caplog: pytest.LogCaptureFixture) -> None:
    first = _load(cars={"1": SHORT["1"], "2": SHORT["2"]}, stops=())
    later = {"2": ("H", (3800, 3900, 4090)), "3": ("H", (3810, 3910, 4110))}
    # The second session starts an hour and more later: its clock starts again.
    second = _load(cars=later, stops=((0, 3800),))
    tables = [pd.DataFrame(s.laps.pick_laps(3)) for s in (first, second)]
    caplog.clear()
    both = pd.concat(tables, ignore_index=True)
    assert both["Time"].dt.total_seconds().tolist() == [300, 320, 290, 310]
    # Nothing tells them from a stoppage: the clock decides, with a warning.
    assert from_laps(both)["CarNumber"].tolist() == ["2", "1", "3"]
    assert _warnings(caplog) == 1


@pytest.mark.parametrize("laps", [[3], [2, 3], [1, 2, 3]])
def test_two_sessions_without_a_common_car(laps: list[int]) -> None:
    first = _load(cars={"1": SHORT["1"], "2": SHORT["2"]}, stops=())
    cars = {"4": ("H", (100, 195, 290)), "3": ("H", (110, 205, 310))}
    second = pd.DataFrame(_load(cars=cars, stops=()).laps)
    second["Hour"] += 1
    both = pd.concat([pd.DataFrame(first.laps), second])
    both = both[both["LapNumber"].isin(laps)]
    assert from_laps(both)["CarNumber"].tolist() == ["4", "1", "3", "2"]


def test_two_stoppages_are_confirmed_one_by_one() -> None:
    cars = {
        "1": ("H", (100, 200, 300, 3990, 4100, 9000)),
        "2": ("H", (110, 210, 320, 4000, 4110, 9010)),
        "3": ("H", (150, 290, 3995, 4115, 9005, 9150)),
    }
    laps = pd.DataFrame(_load(cars=cars, stops=((330, 3680), (4120, 4900))).laps)
    assert from_laps(laps)["CarNumber"].tolist() == ["1", "2", "3"]


def test_a_lap_through_two_stoppages_confirms_them_with_another() -> None:
    cars = {
        "1": ("H", (3720, 3830)),
        "2": ("H", (3725, 8710)),
        "3": ("H", (100, 8740)),
        "4": ("H", (105, 8745)),
    }
    laps = pd.DataFrame(_load(cars=cars, stops=((110, 3600), (3850, 4900))).laps)
    assert from_laps(laps)["CarNumber"].tolist() == ["1", "2", "3", "4"]


@pytest.mark.parametrize("value", [float("inf"), True, pd.Timestamp("2024-05-11")])
def test_one_unusable_time_does_not_remove_the_others(value: object) -> None:
    cars = {"1": ("H", (100, 210)), "2": ("H", (110, 200))}
    laps = pd.DataFrame(_load(cars=cars, stops=()).laps)
    laps["Time"] = [value, *laps["Time"].astype("object").iloc[1:]]
    order = real_order(laps, laps)[0]
    assert order.isna().tolist() == [True, False, False, False]
    assert order.iloc[1] > order.iloc[3]


def test_one_too_long_duration_does_not_remove_the_others() -> None:
    cars = {"1": ("H", (100, 210)), "2": ("H", (110, 200))}
    laps = pd.DataFrame(_load(cars=cars, stops=()).laps)
    times = laps["Time"].astype("timedelta64[s]").to_numpy().copy()
    times[0] = 10**10
    laps["Time"] = times
    order = real_order(laps, laps)[0]
    assert order.isna().tolist() == [True, False, False, False]


@pytest.mark.parametrize("name", ["session", "_laps", "_order_from"])
def test_a_column_can_have_any_name(name: str) -> None:
    laps = pd.DataFrame(_load().laps).assign(**{name: "a"})
    assert from_laps(laps, session=None)["CarNumber"].tolist()[0] == "1"
    assert ep.battles(laps, within=11, min_laps=1)["ToLap"].tolist() == [2]


def test_a_repeated_lap_zero_changes_nothing() -> None:
    zero = ("1;H;0;;00:00:01;13:00:01;GF", "1;H;0;;00:00:02;13:00:02;GF")
    laps = pd.DataFrame(_load(extra=zero).laps)
    assert from_laps(laps)["CarNumber"].tolist() == ["1", "2", "3", "4"]


@pytest.mark.parametrize("dtype", ["Float64", "Float32", "object"])
def test_an_infinite_lap_time_is_ignored(dtype: str) -> None:
    laps = pd.DataFrame(_load(stops=()).laps)
    values = [float("inf"), *[None] * (len(laps) - 1)]
    laps["LapTime"] = pd.Series(values, index=laps.index, dtype=dtype)
    assert ep.battles(laps, within=11, min_laps=1)["ToLap"].tolist() == [2]


def test_a_session_given_with_a_plain_table_proves_its_order(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session = _load()
    table = pd.DataFrame(session.laps.pick_cars(["1", "3"]))
    results = from_laps(table, session=session)
    assert results["CarNumber"].tolist() == ["1", "3"]
    assert not _warnings(caplog)


def test_new_results_do_not_repeat_the_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session = _load()
    session.laps["Hour"] = float("nan")
    ep.battles(session)
    session.load(laps=False, results_source=b"POSITION;NUMBER;CLASS\n1;3;H")
    ep.battles(session)
    assert _warnings(caplog) == 1


def test_lap_numbers_can_be_texts() -> None:
    session = _load()
    session._laps = session.laps.assign(LapNumber=session.laps["LapNumber"].astype(str))
    assert from_laps(session.laps)["CarNumber"].tolist() == ["1", "2", "3", "4"]


def test_a_changed_selection_does_not_repeat_the_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    laps = _load(hour="").laps.pick_classes("H")
    laps.loc[laps["CarNumber"].eq("1"), "CarNumber"] = "11"
    from_laps(laps)
    ep.battles(laps)
    assert _warnings(caplog) == 1


# -- the charts ---------------------------------------------------------------
def test_the_bands_follow_the_real_leader() -> None:
    go = pytest.importorskip("plotly.graph_objects")
    from endurancepy.plotting import add_day_night, add_track_status

    flags = {("3", 3): "SC", ("4", 3): "SC"}
    session = _load(flags=flags)
    assert not add_track_status(go.Figure(), session).layout.shapes
    # The leader ends lap 3 at 13:05, cars 3 and 4 after 14:06.
    night = add_day_night(go.Figure(), session, night_start=14, night_end=15)
    assert not night.layout.shapes


def test_a_crossing_without_a_car_has_no_place_after_a_stoppage() -> None:
    go = pytest.importorskip("plotly.graph_objects")
    from endurancepy.plotting import add_track_status

    # It comes after the restart, at 291 seconds on the reset clock.
    unnamed = ";H;3;01:02:00;00:04:51;14:06:11;SC"
    figure = add_track_status(go.Figure(), _load(extra=(unnamed,)))
    assert not figure.layout.shapes


def test_the_highlighted_cars_are_the_first_ones() -> None:
    pytest.importorskip("plotly")
    from endurancepy.plotting import plot_race_trace

    figure = plot_race_trace(_load(), highlight=2)
    shown = [t.name for t in figure.data if t.visible != "legendonly"]
    assert shown[:2] == ["1", "2"]
    assert "3" not in shown


# -- the report ---------------------------------------------------------------
def test_the_report_estimates_the_real_order() -> None:
    race = read_race(_load())
    assert race.results["CarNumber"].tolist() == ["1", "2", "3", "4"]
    page = _sections.results(race)
    assert "+0:20.000" in page  # car 2
    assert page.count("+") == 1  # no gap across the stoppage
    assert not any("clock" in note for note in race.notes)


def test_an_untimed_lap_is_compared_in_real_time() -> None:
    session = _load(cars={**SHORT, "5": ("G", (155, 296, 3999))})
    untimed = session.laps["CarNumber"].eq("4") & session.laps["LapNumber"].eq(3)
    session.laps.loc[untimed, "Time"] = pd.NaT
    # Car 4 ended lap 2 at 295: after 290, the reset time of car 3, but before 300.
    race = read_race(session).laps
    laps = with_known_leaders(race, in_class=False)
    assert laps.loc[laps["LapNumber"].eq(3), "Position"].isna().all()
    assert laps.loc[laps["LapNumber"].lt(3), "Position"].notna().all()
    pd.testing.assert_series_equal(laps["Time"], race["Time"])


@pytest.mark.parametrize("escaped", [False, True])
def test_the_charts_of_the_report_use_the_laps_after_the_flag(
    escaped: bool,
    caplog: pytest.LogCaptureFixture,
) -> None:
    go = pytest.importorskip("plotly.graph_objects")
    from endurancepy.plotting import add_track_status
    from endurancepy.plotting._common import _prep
    from endurancepy.plotting._highlight import _finishing_order
    from endurancepy.reporting._charts import chart_laps

    first = "A&B" if escaped else "1"
    cars = {first if car == "1" else car: laps for car, laps in SHORT.items()}
    race = read_race(_load(cars=cars, flags={("4", 2): "FF", ("3", 3): "SC"}))
    charts = chart_laps(race)
    first = "A&amp;B" if escaped else "1"
    assert _finishing_order(charts, _prep(charts))[:2] == [first, "2"]
    assert not add_track_status(
        go.Figure(), charts[charts["LapNumber"].eq(3)]
    ).layout.shapes
    assert not _warnings(caplog)


def test_the_report_does_not_count_the_laps_led_without_a_proof() -> None:
    proven = read_race(_load())
    assert "Laps led" in _sections.pace(proven)
    race = read_race(_load(hour=""))
    assert "Laps led" not in _sections.pace(race)
    assert sum("laps led are unknown" in note for note in race.notes) == 1


def test_a_race_without_a_stoppage_does_not_change() -> None:
    session = _load(cars=CARS, stops=())
    assert session.results["CarNumber"].tolist() == ["1", "2", "3", "4"]
    assert STOPS  # the other tests have one
    assert "Laps led" in _sections.pace(read_race(session))
