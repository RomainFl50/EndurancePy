"""EndurancePy — endurance racing timing & results data in Python.

Inspired by `FastF1 <https://github.com/theOehrly/Fast-F1>`_, EndurancePy
provides convenient, pandas-based access to timing and results data for endurance
racing series (WEC, ELMS, Asian Le Mans Series, Le Mans Cup, IMSA), built on top
of the publicly available Al Kamel Systems archives.

Quick start::

    import endurancepy as ep

    ep.Cache.enable_cache("./cache")
    session = ep.get_session(2019, "WEC", "Spa", "Race")
    session.load(season="08_2018-2019")   # discover + download automatically
    session.laps, session.results, session.weather_data

Or parse a local Analysis CSV directly with :func:`read_analysis`.
"""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

from endurancepy.alkamel.analysis import read_analysis
from endurancepy.alkamel.classification import read_classification
from endurancepy.alkamel.weather import read_weather
from endurancepy.cache import Cache
from endurancepy.comparison import manufacturer_pace
from endurancepy.drivers import best_worst_stints, day_night_pace
from endurancepy.entries import entry_metadata
from endurancepy.events import (
    Event,
    EventSchedule,
    Series,
    get_event,
    get_event_schedule,
    get_session,
    list_seasons,
)
from endurancepy.exports import export, read_export
from endurancepy.intervals import track_intervals
from endurancepy.logger import enable_console_logging, set_log_level
from endurancepy.pace import driver_pace
from endurancepy.pit_cost import pit_stop_cost
from endurancepy.qualifying import (
    QualifyingOrder,
    QualifyingSession,
    qualifying_order,
)
from endurancepy.reporting import report
from endurancepy.season import Season, get_season
from endurancepy.standings import (
    POINTS_PRESETS,
    PointsScheme,
    Standings,
    compute_standings,
)
from endurancepy.strategy import (
    battles,
    driver_summary,
    fuel_corrected,
    lead_changes,
    pit_stops,
    stint_summary,
    time_lost,
)
from endurancepy.trends import qualifying_vs_race, season_form
from endurancepy.undercut import undercuts
from endurancepy.utils import format_laptime, format_timedelta

try:
    __version__ = version("endurancepy")
except PackageNotFoundError:  # pragma: no cover - not installed (e.g. source tree)
    __version__ = "0.0.0"

__all__ = [
    "POINTS_PRESETS",
    "Cache",
    "Event",
    "EventSchedule",
    "PointsScheme",
    "QualifyingOrder",
    "QualifyingSession",
    "Season",
    "Series",
    "Standings",
    "__version__",
    "battles",
    "best_worst_stints",
    "compute_standings",
    "day_night_pace",
    "driver_pace",
    "driver_summary",
    "enable_console_logging",
    "entry_metadata",
    "export",
    "format_laptime",
    "format_timedelta",
    "fuel_corrected",
    "get_event",
    "get_event_schedule",
    "get_season",
    "get_session",
    "lead_changes",
    "list_seasons",
    "manufacturer_pace",
    "pit_stop_cost",
    "pit_stops",
    "qualifying_order",
    "qualifying_vs_race",
    "read_analysis",
    "read_classification",
    "read_export",
    "read_weather",
    "report",
    "season_form",
    "set_log_level",
    "stint_summary",
    "time_lost",
    "track_intervals",
    "undercuts",
]
