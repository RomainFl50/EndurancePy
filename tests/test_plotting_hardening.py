"""Hardening and regression tests for ``endurancepy.plotting``.

Covers hostile/partial inputs, duration/gap formatting, overlay alignment,
colour contrast & determinism, matplotlib state restoration, missing optional
dependencies, data fidelity, and the one-visit pit-stop / stint contract.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from endurancepy import plotting
from endurancepy.alkamel.analysis import read_analysis
from endurancepy.core import Laps

FIXTURE = Path(__file__).parent / "fixtures" / "analysis_sample.csv"


def _contrast_ratio(hex_a: str, hex_b: str) -> float:
    def lum(h: str) -> float:
        h = h.lstrip("#")
        rgb = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    la, lb = lum(hex_a), lum(hex_b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _make_contract_race(
    *,
    n_laps_hypercar: int = 30,
    n_cars_per_class: int = 4,
    start_hour: float = 19.5,
) -> Laps:
    """Synthetic multi-class race following the one-visit pit/stint contract.

    One pit visit = one in-lap carrying ``PitInTime`` and ``PitTime``; the
    following lap is the out-lap carrying ``PitOutTime`` and ``Stint += 1``.
    """
    rows: list[dict[str, Any]] = []
    class_specs = [
        ("HYPERCAR", 110.0, 325.0, 10),
        ("LMP2", 122.0, 305.0, 10),
        ("LMGT3", 138.0, 275.0, 12),
    ]
    # Neutralisations in race elapsed time: FCY at 1000..1350s, RF at 2400..2750s.
    neutrals = [(1000.0, 1350.0, "FCY"), (2400.0, 2750.0, "RF")]
    max_elapsed = n_laps_hypercar * 115.0

    car_id = 1
    for cls, pace, speed, stint_len in class_specs:
        for i in range(n_cars_per_class):
            car = str(car_id)
            car_id += 1
            drivers = [f"Drv {car}A", f"Drv {car}B"]
            elapsed = float(i) * 1.5
            lap = 0
            stint = 1
            lis = 0
            drv = 0
            while elapsed < max_elapsed:
                lap += 1
                lis += 1
                flag = "GF"
                extra = 0.0
                for ns, ne, code in neutrals:
                    if ns <= elapsed <= ne:
                        flag = code
                        extra = 25.0
                        break
                lt = pace + i * 0.4 + 0.05 * lis + extra
                pit_in = lis == stint_len
                pit_time = pd.Timedelta(seconds=42.0 + i * 3.0) if pit_in else pd.NaT
                if pit_in:
                    lt += float(pit_time.total_seconds())
                elapsed += lt
                rows.append(
                    {
                        "CarNumber": car,
                        "DriverNumber": str(drv + 1),
                        "Driver": drivers[drv],
                        "Team": f"Team {car}",
                        "Class": cls,
                        "Manufacturer": "Toyota" if cls == "HYPERCAR" else "Porsche",
                        "LapNumber": float(lap),
                        "LapTime": pd.Timedelta(seconds=lt),
                        "Time": pd.Timedelta(seconds=elapsed),
                        "Hour": (start_hour + elapsed / 3600.0) % 24.0,
                        "SpeedST": speed - i * 1.5,
                        "TrackStatus": flag,
                        "Stint": float(stint),
                        "PitInTime": pd.Timedelta(seconds=elapsed)
                        if pit_in
                        else pd.NaT,
                        "PitOutTime": pd.Timedelta(seconds=elapsed - lt)
                        if (lis == 1 and stint > 1)
                        else pd.NaT,
                        "PitTime": pit_time,
                    }
                )
                if pit_in:
                    stint += 1
                    lis = 0
                    drv = (drv + 1) % 2

    df = pd.DataFrame(rows).sort_values(["LapNumber", "Time"]).reset_index(drop=True)
    df["Position"] = df.groupby("LapNumber")["Time"].rank(method="first")
    df["PositionInClass"] = df.groupby(["LapNumber", "Class"])["Time"].rank(
        method="first"
    )
    df["GapToLeader"] = df["Time"] - df.groupby("LapNumber")["Time"].transform("min")
    df["GapToLeaderInClass"] = df["Time"] - df.groupby(["LapNumber", "Class"])[
        "Time"
    ].transform("min")
    return Laps(df)


# ---------------------------------------------------------------------------
# Colours: contrast, missing values, cross-process determinism
# ---------------------------------------------------------------------------


def test_color_lookups_handle_none_na_and_blank() -> None:
    for bad in (None, "", "   ", float("nan"), pd.NA):
        assert plotting.get_class_color(bad) == plotting.DEFAULT_COLOR  # type: ignore[arg-type]
        assert plotting.get_manufacturer_color(bad) == plotting.DEFAULT_COLOR  # type: ignore[arg-type]
        assert plotting.get_team_color(bad) == plotting.DEFAULT_COLOR  # type: ignore[arg-type]
    assert plotting.get_car_style("7", None)["color"] == plotting.DEFAULT_COLOR


def test_class_colors_meet_contrast_on_light_and_dark() -> None:
    for name, color in plotting.CLASS_COLORS.items():
        assert _contrast_ratio(color, "#FFFFFF") >= 3.0, f"{name} ({color}) low light"
        assert _contrast_ratio(color, "#111418") >= 3.0, f"{name} ({color}) low dark"


def test_get_car_style_deterministic_across_hash_seeds() -> None:
    src = str(Path(__file__).parents[1] / "src")
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); "
        "from endurancepy.plotting import get_car_style; "
        "print(get_car_style('7A', 'HYPERCAR'))"
    )
    runs = [
        subprocess.Popen(
            [sys.executable, "-c", code, src],
            env={**os.environ, "PYTHONHASHSEED": seed},
            stdout=subprocess.PIPE,
            text=True,
        )
        for seed in ("1", "42")
    ]
    first, second = (run.communicate(timeout=120)[0].strip() for run in runs)
    assert first and first == second


# ---------------------------------------------------------------------------
# Matplotlib styling & state restoration
# ---------------------------------------------------------------------------


def test_setup_mpl_light_restores_after_dark() -> None:
    plt = pytest.importorskip("matplotlib.pyplot")
    saved = dict(plt.rcParams)
    try:
        plotting.setup_mpl("dark")
        assert plt.rcParams["figure.facecolor"] == "#111418"
        assert plt.rcParams["text.color"] == "#EEEEEE"

        plotting.setup_mpl("light")
        assert plt.rcParams["figure.facecolor"] == "white"
        assert plt.rcParams["axes.facecolor"] == "white"
        assert plt.rcParams["text.color"] == "#111111"
    finally:
        plt.rcParams.update(saved)


@pytest.mark.parametrize("name", ["setup_mpl", "laptime_formatter"])
def test_without_matplotlib_the_error_gives_the_command(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    for module in ("matplotlib", "matplotlib.pyplot", "matplotlib.ticker"):
        monkeypatch.setitem(sys.modules, module, None)
    with pytest.raises(ImportError) as error:
        getattr(plotting, name)()
    assert str(error.value) == (
        f"matplotlib is required for {name}(). Install it with: "
        'pip install "endurancepy[plot]"'
    )


def test_setup_mpl_and_format_time_axis_validate_arguments() -> None:
    plt = pytest.importorskip("matplotlib.pyplot")
    with pytest.raises(ValueError, match="theme"):
        plotting.setup_mpl("sepia")
    _, ax = plt.subplots()
    try:
        with pytest.raises(ValueError, match="axis"):
            plotting.format_time_axis(ax, "z")
    finally:
        plt.close("all")


def test_laptime_formatter_handles_over_hour_negative_and_nonfinite() -> None:
    pytest.importorskip("matplotlib")
    fmt = plotting.laptime_formatter()
    assert fmt(3661.5, None) == "1:01:01.500"
    assert fmt(-5.2, None) == "-0:05.200"
    assert fmt(float("nan"), None) == ""
    assert fmt(float("inf"), None) == ""
    assert fmt(float("-inf"), None) == ""


# ---------------------------------------------------------------------------
# Clear ImportError when optional dependencies are absent
# ---------------------------------------------------------------------------


def test_missing_plotly_raises_clear_import_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "plotly", None)
    monkeypatch.setitem(sys.modules, "plotly.graph_objects", None)
    df = pd.DataFrame()
    for call in (
        lambda: plotting.plot_strategy(df),
        lambda: plotting.plot_lap_evolution(df),
        lambda: plotting.plot_pace(df),
        lambda: plotting.plot_position_evolution(df),
        lambda: plotting.plot_gap(df),
        lambda: plotting.plot_race_trace(df),
        lambda: plotting.plot_fastest_laps(df),
        lambda: plotting.plot_stint_pace(df),
        lambda: plotting.plot_driver_comparison(df, "7"),
        lambda: plotting.plot_pit_stops(df),
        lambda: plotting.plot_top_speeds(df),
    ):
        with pytest.raises(ImportError, match=r"endurancepy\[interactive\]"):
            call()


def test_missing_matplotlib_raises_clear_import_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    monkeypatch.setitem(sys.modules, "matplotlib.pyplot", None)
    monkeypatch.setitem(sys.modules, "matplotlib.ticker", None)
    with pytest.raises(ImportError, match=r"endurancepy\[plot\]"):
        plotting.setup_mpl()
    with pytest.raises(ImportError, match=r"endurancepy\[plot\]"):
        plotting.laptime_formatter()


# ---------------------------------------------------------------------------
# Hostile, empty, partial, NaT, single-car, NA-class & immutability tests
# ---------------------------------------------------------------------------


def test_all_charts_survive_hostile_inputs_without_mutating() -> None:
    go = pytest.importorskip("plotly.graph_objects")
    fixture = read_analysis(FIXTURE)

    all_nat = fixture.copy()
    for col in (
        "LapTime",
        "Time",
        "GapToLeader",
        "GapToLeaderInClass",
        "PitInTime",
        "PitTime",
    ):
        all_nat[col] = pd.NaT
    for col in ("Position", "PositionInClass", "SpeedST", "Stint"):
        all_nat[col] = np.nan

    single_lap = fixture.iloc[[0]].copy()
    numeric_car = fixture.copy()
    numeric_car["CarNumber"] = numeric_car["CarNumber"].astype(int)
    na_class = fixture.copy()
    na_class["Class"] = pd.Series([pd.NA] * len(na_class), dtype="string")
    no_hour_status = fixture.drop(columns=["Hour", "TrackStatus"])
    partial = pd.DataFrame({"CarNumber": ["7", "8"], "LapNumber": [1.0, 1.0]})

    cases = [
        ("empty", pd.DataFrame()),
        ("partial", partial),
        ("all_nat", all_nat),
        ("single_lap", single_lap),
        ("numeric_car", numeric_car),
        ("na_class", na_class),
        ("no_hour_status", no_hour_status),
    ]
    calls = [
        ("plot_strategy", lambda d: plotting.plot_strategy(d)),
        (
            "plot_strategy_stop_durations",
            lambda d: plotting.plot_strategy(d, show_stop_durations=True),
        ),
        ("plot_lap_evolution", lambda d: plotting.plot_lap_evolution(d)),
        ("plot_pace", lambda d: plotting.plot_pace(d)),
        ("plot_pace_violin", lambda d: plotting.plot_pace(d, kind="violin")),
        ("plot_position_evolution", lambda d: plotting.plot_position_evolution(d)),
        (
            "plot_position_in_class",
            lambda d: plotting.plot_position_evolution(d, in_class=True),
        ),
        ("plot_gap", lambda d: plotting.plot_gap(d)),
        ("plot_gap_in_class", lambda d: plotting.plot_gap(d, in_class=True)),
        ("plot_race_trace", lambda d: plotting.plot_race_trace(d)),
        (
            "plot_race_trace_undercuts",
            lambda d: plotting.plot_race_trace(d, undercuts=True),
        ),
        ("plot_fastest_laps", lambda d: plotting.plot_fastest_laps(d)),
        ("plot_stint_pace", lambda d: plotting.plot_stint_pace(d)),
        ("plot_stint_pace_car", lambda d: plotting.plot_stint_pace(d, car="7")),
        (
            "plot_driver_comparison",
            lambda d: plotting.plot_driver_comparison(d, car="7"),
        ),
        ("plot_pit_stops", lambda d: plotting.plot_pit_stops(d)),
        ("plot_top_speeds", lambda d: plotting.plot_top_speeds(d)),
        (
            "add_track_status",
            lambda d: plotting.add_track_status(go.Figure(), d),
        ),
        (
            "add_day_night",
            lambda d: plotting.add_day_night(go.Figure(), d),
        ),
    ]

    for case_name, df in cases:
        snapshot = df.copy(deep=True)
        for fn_name, fn in calls:
            fig = fn(df)
            assert isinstance(fig, go.Figure), f"{fn_name} on {case_name}"
            pd.testing.assert_frame_equal(df, snapshot)
            if case_name == "na_class" and fn_name.startswith("plot_"):
                assert len(fig.data) > 0, f"{fn_name} dropped NA-class rows"


def test_invalid_distribution_kind_raises() -> None:
    pytest.importorskip("plotly.graph_objects")
    laps = read_analysis(FIXTURE)
    with pytest.raises(ValueError, match="kind"):
        plotting.plot_pace(laps, kind="hist")
    with pytest.raises(ValueError, match="kind"):
        plotting.plot_driver_comparison(laps, "7", kind="hist")


# ---------------------------------------------------------------------------
# Formatting: >1h durations, negative gaps, stint pace, position & pit axes
# ---------------------------------------------------------------------------


def test_over_hour_duration_switches_to_hms_and_hover_preserves_hours() -> None:
    pytest.importorskip("plotly.graph_objects")
    laps = read_analysis(FIXTURE).copy()
    laps.loc[laps.index[0], "LapTime"] = pd.Timedelta(hours=1, minutes=12, seconds=0.5)

    for fig in (
        plotting.plot_lap_evolution(laps),
        plotting.plot_pace(laps),
        plotting.plot_stint_pace(laps, car="7"),
        plotting.plot_driver_comparison(laps, "7"),
    ):
        assert "%H" in str(fig.layout.yaxis.tickformat)

    evo = plotting.plot_lap_evolution(laps)
    car7 = next(t for t in evo.data if t.name == "7")
    assert "%H:%M:%S" in car7.hovertemplate


def test_negative_duration_falls_back_to_seconds_axis() -> None:
    pytest.importorskip("plotly.graph_objects")
    laps = read_analysis(FIXTURE).copy()
    laps.loc[laps.index[0], "LapTime"] = pd.Timedelta(seconds=-5.0)
    fig = plotting.plot_lap_evolution(laps)
    assert fig.layout.yaxis.ticksuffix == "s"
    car7 = next(t for t in fig.data if t.name == "7")
    assert car7.customdata[0][0] == "-0:05.000"


def test_negative_and_large_gaps_format_cleanly() -> None:
    pytest.importorskip("plotly.graph_objects")
    laps = read_analysis(FIXTURE).copy()
    laps["GapToLeader"] = pd.to_timedelta(
        [-5.2, 0.0, 3.4, 3725.5, 0.0, 1.0, 2.0, 3.0, 10.0, 12.0, 15.0], unit="s"
    )
    fig = plotting.plot_gap(laps)
    car7 = next(t for t in fig.data if t.name == "7")
    # Uses d3 signed format (+%{y} -> +-5.2s bug is gone)
    assert "%{y:+.1f}s" in car7.hovertemplate
    assert "+%{y" not in car7.hovertemplate
    assert list(car7.y) == pytest.approx([-5.2, 0.0, 3.4, 3725.5])


def test_stint_pace_hover_no_double_hash_and_distinct_single_car_styles() -> None:
    pytest.importorskip("plotly.graph_objects")
    laps = read_analysis(FIXTURE)
    fig = plotting.plot_stint_pace(laps, car="7")
    assert len(fig.data) == 2
    for trace in fig.data:
        assert not trace.hovertemplate.startswith("#%{fullData.name}")
    assert fig.data[0].line.color != fig.data[1].line.color


def test_stint_pace_groups_large_field_per_car() -> None:
    pytest.importorskip("plotly.graph_objects")
    # 20 cars x 6 stints = 120 stints > threshold -> grouped to 20 car traces.
    rows = [
        {
            "CarNumber": str(car),
            "Class": "HYPERCAR" if car <= 10 else "LMGT3",
            "LapNumber": float((stint - 1) * 3 + lis),
            "Stint": float(stint),
            "LapTime": pd.Timedelta(seconds=115.0 + 0.2 * lis),
        }
        for car in range(1, 21)
        for stint in range(1, 7)
        for lis in range(1, 4)
    ]
    fig = plotting.plot_stint_pace(pd.DataFrame(rows))
    assert len(fig.data) == 20
    # NaN separators keep stints disconnected inside each car's trace
    assert any(pd.isna(v) for v in fig.data[0].x)


def test_position_evolution_axis_bounds_and_large_field_ticks() -> None:
    pytest.importorskip("plotly.graph_objects")
    rows = [
        {
            "CarNumber": str(i),
            "Class": "HYPERCAR",
            "LapNumber": float(lap),
            "Position": float(i),
        }
        for i in range(1, 36)
        for lap in (1, 2)
    ]
    fig = plotting.plot_position_evolution(pd.DataFrame(rows))
    # Reversed range from 35.5 down to 0.5 -> no phantom 0 or -1 position
    assert list(fig.layout.yaxis.range) == [35.5, 0.5]
    assert fig.layout.yaxis.dtick is None


def test_pit_stops_categorical_y_axis_and_nat_pittime() -> None:
    pytest.importorskip("plotly.graph_objects")
    laps = read_analysis(FIXTURE).copy()
    laps.loc[laps["PitInTime"].notna(), "PitTime"] = pd.NaT
    fig = plotting.plot_pit_stops(laps)
    assert fig.layout.yaxis.type == "category"
    assert fig.layout.yaxis.autorange == "reversed"
    assert list(fig.data[0].customdata) == ["N/A"]


# ---------------------------------------------------------------------------
# PR #29 pit-stop / stint contract & data fidelity
# ---------------------------------------------------------------------------


def test_one_visit_contract_across_strategy_stint_pace_and_pit_stops() -> None:
    pytest.importorskip("plotly.graph_objects")
    race = _make_contract_race(n_laps_hypercar=25, n_cars_per_class=2)
    car1 = race[race["CarNumber"] == "1"].sort_values("LapNumber")
    in_laps = car1[car1["PitInTime"].notna()]["LapNumber"].astype(int).tolist()
    n_stints = int(car1["Stint"].nunique())
    assert n_stints == len(in_laps) + 1

    # Strategy: exact stint bar count, start lap and length for car 1
    strat = plotting.plot_strategy(race)
    hyp_bar = next(t for t in strat.data if t.type == "bar" and t.name == "HYPERCAR")
    car1_bars = sorted(
        (int(base), int(length))
        for c, base, length in zip(hyp_bar.y, hyp_bar.base, hyp_bar.x, strict=True)
        if c == "1"
    )
    expected_bars = [
        (
            int(g["LapNumber"].min()),
            int(g["LapNumber"].max() - g["LapNumber"].min() + 1),
        )
        for _, g in car1.groupby("Stint", sort=True)
    ]
    assert car1_bars == expected_bars

    # Stint pace: one trace per stint for car 1, starting at lap-in-stint 1
    sp = plotting.plot_stint_pace(race, car="1")
    assert len(sp.data) == n_stints
    for trace in sp.data:
        assert int(trace.x[0]) == 1

    # Pit stops: exactly one bubble per visit at the in-lap for car 1
    pits = plotting.plot_pit_stops(race)
    hyp_pits = next(t for t in pits.data if t.name == "HYPERCAR")
    car1_pit_laps = sorted(
        int(x) for x, y in zip(hyp_pits.x, hyp_pits.y, strict=True) if y == "1"
    )
    assert car1_pit_laps == in_laps


def test_plotted_values_equal_source_data() -> None:
    pytest.importorskip("plotly.graph_objects")
    laps = read_analysis(FIXTURE)
    car7 = laps[laps["CarNumber"] == "7"].sort_values("LapNumber")

    # plot_lap_evolution
    evo = plotting.plot_lap_evolution(laps)
    t7 = next(t for t in evo.data if t.name == "7")
    assert list(t7.x) == car7["LapNumber"].astype(int).tolist()
    expected_ms = (pd.Timestamp(0) + car7["LapTime"]).dt.round("ms")
    assert list(pd.to_datetime(t7.y)) == list(expected_ms)

    # plot_position_evolution
    pos = plotting.plot_position_evolution(laps)
    p7 = next(t for t in pos.data if t.name == "7")
    assert list(p7.y) == car7["Position"].astype(int).tolist()

    # plot_gap
    gap = plotting.plot_gap(laps)
    g7 = next(t for t in gap.data if t.name == "7")
    assert list(g7.y) == pytest.approx(car7["GapToLeader"].dt.total_seconds().tolist())

    # plot_race_trace
    rt = plotting.plot_race_trace(laps)
    r7 = next(t for t in rt.data if t.name == "7")
    ref_s = laps["LapTime"].median().total_seconds()
    expected_trace = (
        car7["LapNumber"] * ref_s - car7["Time"].dt.total_seconds()
    ).tolist()
    assert list(r7.y) == pytest.approx(expected_trace)

    # plot_fastest_laps (uses IsPersonalBest when available, fallback to raw min)
    fl = plotting.plot_fastest_laps(laps)
    pb_laps = laps[laps["IsPersonalBest"].fillna(False)]
    overall_best = pb_laps["LapTime"].min()
    hyp = next(t for t in fl.data if t.name == "HYPERCAR")
    for car, delta in zip(hyp.y, hyp.x, strict=True):
        car_pb = pb_laps.loc[pb_laps["CarNumber"] == car, "LapTime"]
        best = (
            car_pb.min()
            if len(car_pb)
            else laps.loc[laps["CarNumber"] == car, "LapTime"].min()
        )
        assert delta == pytest.approx((best - overall_best).total_seconds())

    # plot_top_speeds
    ts = plotting.plot_top_speeds(laps)
    hyp_ts = next(t for t in ts.data if t.name == "HYPERCAR")
    assert sorted(hyp_ts.y) == pytest.approx(
        sorted(laps.loc[laps["Class"] == "HYPERCAR", "SpeedST"].tolist())
    )


def test_plot_fastest_laps_uses_official_best_laps() -> None:
    pytest.importorskip("plotly.graph_objects")
    df = pd.DataFrame(
        {
            "CarNumber": ["7", "7", "8", "8", "9", "9"],
            "Class": ["HYPERCAR"] * 6,
            "LapNumber": [1.0, 2.0, 1.0, 2.0, 1.0, 2.0],
            # Car 7: faster unmarked (deleted/shortcut) lap 1:30, official PB 1:35
            # Car 8: official PB 1:36, slower unmarked 1:38
            # Car 9: no marked lap -> no official best lap, no bar
            "LapTime": pd.to_timedelta([90.0, 95.0, 96.0, 98.0, 97.0, 99.0], unit="s"),
            "IsPersonalBest": [False, True, True, False, False, False],
        }
    )
    fig = plotting.plot_fastest_laps(df)
    assert fig.layout.yaxis.categoryarray == ("7", "8")
    bars = dict(zip(fig.data[0].y, fig.data[0].x, strict=True))
    assert bars["7"] == pytest.approx(0.0)
    assert bars["8"] == pytest.approx(1.0)
    abs_times = dict(zip(fig.data[0].y, fig.data[0].customdata, strict=True))
    assert abs_times["7"] == "1:35.000"
    assert abs_times["8"] == "1:36.000"

    # Without IsPersonalBest column at all -> falls back to raw minimum per car.
    fig_no_pb = plotting.plot_fastest_laps(df.drop(columns=["IsPersonalBest"]))
    bars_raw = dict(zip(fig_no_pb.data[0].y, fig_no_pb.data[0].x, strict=True))
    assert bars_raw["7"] == pytest.approx(0.0)
    assert bars_raw["8"] == pytest.approx(6.0)
    assert bars_raw["9"] == pytest.approx(7.0)


# ---------------------------------------------------------------------------
# Overlay alignment: track status & day/night
# ---------------------------------------------------------------------------


def test_add_track_status_aligns_multiclass_and_splits_gaps() -> None:
    go = pytest.importorskip("plotly.graph_objects")
    race = _make_contract_race(n_laps_hypercar=30, n_cars_per_class=4)
    fig = plotting.add_track_status(go.Figure(), race)

    # Both FCY and RF (red flag) must be detected on the leader's laps.
    colors = [s.fillcolor for s in fig.layout.shapes]
    assert "#F1C40F" in colors  # FCY
    assert "#E74C3C" in colors  # RF

    # Non-contiguous laps (1-2 and 10-11) must stay two separate bands.
    gapped = pd.DataFrame(
        {
            "LapNumber": [1.0, 2.0, 10.0, 11.0],
            "TrackStatus": ["FCY", "FCY", "FCY", "FCY"],
        }
    )
    fig_gap = plotting.add_track_status(go.Figure(), gapped)
    assert [(s.x0, s.x1) for s in fig_gap.layout.shapes] == [(0.5, 2.5), (9.5, 11.5)]


def test_add_day_night_handles_midnight_wrap_and_multiclass_alignment() -> None:
    go = pytest.importorskip("plotly.graph_objects")

    # Across midnight: 23.96..0.04 must stay ONE continuous night band (not noon!).
    midnight = pd.DataFrame(
        {
            "LapNumber": [1.0] * 4 + [2.0] * 4 + [3.0] * 4,
            "Hour": [
                23.8,
                23.85,
                23.9,
                23.95,
                23.96,
                23.98,
                0.02,
                0.04,
                0.1,
                0.15,
                0.2,
                0.25,
            ],
        }
    )
    fig_mid = plotting.add_day_night(go.Figure(), midnight)
    assert [(s.x0, s.x1) for s in fig_mid.layout.shapes] == [(0.5, 3.5)]

    # Non-contiguous night windows must not merge across missing laps.
    gapped = pd.DataFrame(
        {"LapNumber": [1.0, 2.0, 8.0, 9.0], "Hour": [22.0, 23.0, 1.0, 2.0]}
    )
    fig_gap = plotting.add_day_night(go.Figure(), gapped)
    assert [(s.x0, s.x1) for s in fig_gap.layout.shapes] == [(0.5, 2.5), (7.5, 9.5)]

    # Multi-class race starting at 19:30 -> night starts right at leader's 20:00 lap.
    race = _make_contract_race(n_laps_hypercar=30, n_cars_per_class=4, start_hour=19.5)
    leader = race.loc[race.groupby("LapNumber")["Time"].idxmin()].sort_values(
        "LapNumber"
    )
    expected_night = leader[leader["Hour"] >= 20.0]["LapNumber"]
    fig_race = plotting.add_day_night(go.Figure(), race)
    assert len(fig_race.layout.shapes) == 1
    band = fig_race.layout.shapes[0]
    assert abs(band.x0 - (expected_night.min() - 0.5)) <= 1.0
    assert abs(band.x1 - (expected_night.max() + 0.5)) <= 1.0
