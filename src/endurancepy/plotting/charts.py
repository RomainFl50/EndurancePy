"""Interactive chart builders (Plotly).

Endurance fields are large (30-60+ cars) and races are long (hundreds of laps),
so a static chart of the whole field quickly turns into spaghetti. These helpers
return interactive :class:`plotly.graph_objects.Figure` objects — zoom into a
stint, hover for the details, click the legend to isolate a class — instead of a
flat image.

Plotly is an optional dependency: ``pip install endurancepy[interactive]``. Each
helper returns the native Plotly figure so callers can keep customising it (then
``fig.show()`` / ``fig.write_html(...)``).
"""

from __future__ import annotations

from endurancepy.plotting.overlays import (
    add_day_night,
    add_track_status,
)
from endurancepy.plotting.pace import (
    plot_driver_comparison,
    plot_fastest_laps,
    plot_pace,
    plot_stint_pace,
    plot_top_speeds,
)
from endurancepy.plotting.race import (
    plot_gap,
    plot_lap_evolution,
    plot_position_evolution,
    plot_race_trace,
)
from endurancepy.plotting.standings import plot_standings_evolution
from endurancepy.plotting.strategy import (
    plot_pit_stops,
    plot_strategy,
)

__all__ = [
    "add_day_night",
    "add_track_status",
    "plot_driver_comparison",
    "plot_fastest_laps",
    "plot_gap",
    "plot_lap_evolution",
    "plot_pace",
    "plot_pit_stops",
    "plot_position_evolution",
    "plot_race_trace",
    "plot_standings_evolution",
    "plot_stint_pace",
    "plot_strategy",
    "plot_top_speeds",
]
