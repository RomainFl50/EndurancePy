# Guaranteed API

<!-- Written by tools/public_api.py: do not edit. -->

The guarantees introduced in 0.9.0 apply to subsequent 0.x releases,
1.0.0 and every 1.x release. The
[stability page](../stability.md) gives the rules and what is not covered. This list is
written from the code, and a test fails when the two differ.

## Functions

In `endurancepy`.

```text
battles(source, *, within='1s', min_laps=3, in_class=True) -> pd.DataFrame
best_worst_stints(source, *, min_laps=5, green_only=True) -> pd.DataFrame
compute_standings(results, *, points=None, by='CarNumber', per_class=False, round_names=None, use_source_points=False, best_only=False) -> Standings
day_night_pace(source, *, night_start=20.0, night_end=6.0, green_only=True) -> pd.DataFrame
driver_pace(races, *, categories=None, min_laps=10, top_fraction=0.2, accurate_only=True) -> pd.DataFrame
driver_summary(source, *, green_only=True) -> pd.DataFrame
enable_console_logging(level=None) -> None
entry_metadata(source, *additional, level='car', overrides=None, categories=None) -> pd.DataFrame
export(data, path, *, format=None, kind=None, overwrite=False) -> Path
format_laptime(value, *, millis=True) -> str
format_timedelta(value, *, millis=True) -> str
fuel_corrected(source, *, rate) -> pd.Series
get_event(year, series, event, *, season=None) -> Event
get_event_schedule(year, series, *, season=None) -> EventSchedule
get_season(year, series, *, season=None) -> Season
get_session(year, series, event, session) -> Session
lead_changes(source, *, in_class=False) -> pd.DataFrame
list_seasons(series) -> list[str]
manufacturer_pace(source, *, round_names=None, classes=None, green_only=True, top_pct=100, by_round=True) -> pd.DataFrame
pit_stop_cost(source, *, window=5) -> pd.DataFrame
pit_stops(source, *, settle=2) -> pd.DataFrame
qualifying_order(source, *, race=None, laps=False) -> QualifyingOrder
qualifying_vs_race(races, qualifying=None, *, round_names=None, green_only=True) -> pd.DataFrame
read_analysis(source, *, session=None, date=None) -> Laps
read_classification(source, *, session=None) -> SessionResults
read_export(path, *, kind=None) -> pd.DataFrame
read_weather(source) -> pd.DataFrame
report(session, path, *, sections=None, overwrite=False) -> Path
season_form(races, *, by='CarNumber', round_names=None, green_only=True) -> pd.DataFrame
set_log_level(level, *, console=True) -> None
stint_summary(source, *, green_only=True) -> pd.DataFrame
time_lost(source, *, threshold='0s') -> pd.DataFrame
track_intervals(source, *, cars=None, pair=None, in_class=False) -> pd.DataFrame
undercuts(source, *, max_laps=3, max_gap='30s') -> pd.DataFrame
```

## Charts

In `endurancepy.plotting`.

```text
add_day_night(fig, source, *, night_start=20.0, night_end=6.0) -> go.Figure
add_track_status(fig, source) -> go.Figure
format_time_axis(ax, axis='y') -> Any
get_car_style(car, class_name=None) -> dict[str, str]
get_class_color(class_name) -> str
get_manufacturer_color(name) -> str
get_team_color(name) -> str
laptime_formatter() -> Any
list_classes() -> list[str]
list_manufacturers() -> list[str]
list_teams() -> list[str]
plot_driver_comparison(source, car, *, kind='box', title=None) -> go.Figure
plot_fastest_laps(source, *, title='Fastest lap per car') -> go.Figure
plot_gap(source, *, in_class=False, title=None, highlight=False) -> go.Figure
plot_lap_evolution(source, *, title='Lap-time evolution', highlight=False) -> go.Figure
plot_pace(source, *, kind='box', title='Pace by class') -> go.Figure
plot_pit_stops(source, *, title='Pit stops') -> go.Figure
plot_position_evolution(source, *, in_class=False, title=None, highlight=False) -> go.Figure
plot_race_trace(source, *, title='Race trace', undercuts=False, highlight=False) -> go.Figure
plot_standings_evolution(source, *, points=None, by='CarNumber', per_class=False, round_names=None, use_source_points=False, best_only=False, metric='points', top=None, title=None) -> go.Figure
plot_stint_pace(source, *, car=None, title=None) -> go.Figure
plot_strategy(source, *, title='Race strategy', show_driver_changes=True, show_stop_durations=False, highlight=False) -> go.Figure
plot_top_speeds(source, *, title='Top speed by class') -> go.Figure
setup_mpl(theme='light') -> None
```

## Objects

Their own members. Those that are a pandas object also have the pandas methods.

### CarResult

In `endurancepy.core`, a pandas `Series`.

```text
CarResult.session
```

### Lap

In `endurancepy.core`, a pandas `Series`.

```text
Lap.session
```

### Laps

In `endurancepy.core`, a pandas `DataFrame`.

```text
Laps.session
Laps.QUICKLAP_THRESHOLD = 1.07
Laps.pick_drivers(identifiers) -> Laps
Laps.pick_teams(names) -> Laps
Laps.pick_laps(lap_numbers) -> Laps
Laps.pick_fastest(only_by_time=False) -> Lap | None
Laps.pick_quicklaps(threshold=None) -> Laps
Laps.pick_track_status(status, how='equals') -> Laps
Laps.pick_wo_box() -> Laps
Laps.pick_box_laps(which='both') -> Laps
Laps.pick_accurate() -> Laps
Laps.pick_cars(numbers) -> Laps
Laps.pick_classes(classes) -> Laps
Laps.pick_manufacturers(names) -> Laps
Laps.pick_stints(numbers) -> Laps
```

### Session

In `endurancepy.core`.

```text
Session.year
Session.series
Session.event
Session.name
Session.load(*, laps=True, weather=True, source=None, weather_source=None, results_source=None, season=None, date=None) -> None
Session.laps
Session.start
Session.observed_duration
Session.results
Session.weather_data
Session.track_status
Session.cars
Session.get_car(number) -> CarResult
```

### SessionResults

In `endurancepy.core`, a pandas `DataFrame`.

```text
SessionResults.session
SessionResults.pick_classes(classes) -> SessionResults
```

### Cache

In `endurancepy`.

```text
Cache.enable_cache(cache_dir) -> None  # on the class
Cache.get_cache_info() -> tuple[Path | None, int | None]  # on the class
Cache.clear_cache(cache_dir=None, deep=False) -> None  # on the class
Cache.set_disabled() -> None  # on the class
Cache.set_enabled() -> None  # on the class
Cache.disabled() -> context manager  # on the class
Cache.offline_mode(enabled) -> None  # on the class
Cache.is_offline() -> bool  # on the class
```

### Event

In `endurancepy`, a pandas `Series`.

```text
Event.year
Event.series
Event.season
Event.get_session(identifier) -> Session
Event.get_race() -> Session
Event.get_sessions() -> pd.DataFrame
Event.get_dates() -> tuple[dt.date, dt.date] | None
```

### EventSchedule

In `endurancepy`, a pandas `DataFrame`.

```text
EventSchedule.year
EventSchedule.series
EventSchedule.season
EventSchedule.get_event_by_round(round_number) -> Event
EventSchedule.get_event_by_name(name) -> Event
```

### PointsScheme

In `endurancepy`.

```text
PointsScheme(points, pole_bonus=0.0, fastest_lap_bonus=0.0, drop=0, round_multipliers={}, round_tables={}, tail_points=0.0, qualifying_fraction=0.0, countback=False)
PointsScheme.points
PointsScheme.pole_bonus
PointsScheme.fastest_lap_bonus
PointsScheme.drop
PointsScheme.round_multipliers
PointsScheme.round_tables
PointsScheme.tail_points
PointsScheme.qualifying_fraction
PointsScheme.countback
```

### QualifyingOrder

In `endurancepy`, a pandas `DataFrame`.

```text
QualifyingOrder.sessions
QualifyingOrder.issues
```

### QualifyingSession

In `endurancepy`.

```text
QualifyingSession.name
QualifyingSession.stage
QualifyingSession.published
QualifyingSession.used
QualifyingSession.classes
QualifyingSession.cars
QualifyingSession.timed
QualifyingSession.note
```

### Season

In `endurancepy`.

```text
Season.year
Season.series
Season.schedule
Season.load(*, sessions=('Race',), laps=True) -> None
Season.races() -> dict[int, Session]
Season.results(session='Race') -> pd.DataFrame
Season.standings(*, points=None, by='CarNumber', per_class=False, use_source_points=False, best_only=False) -> Standings
```

### Series

In `endurancepy`.

```text
Series.coerce(series) -> Series  # on the class
Series.WEC
Series.ELMS
Series.ASLMS
Series.LMC
Series.IMSA
```

### Standings

In `endurancepy`, a pandas `DataFrame`.

## Errors

In `endurancepy.exceptions`.

```text
DataNotLoadedError(EndurancePyError)
EndurancePyError(Exception)
ParsingError(EndurancePyError)
SeriesNotSupportedError(EndurancePyError)
SessionNotAvailableError(EndurancePyError)
```

## Names and values

- `endurancepy`: `POINTS_PRESETS`, `__version__`.
- `endurancepy.plotting`: `CLASS_COLORS`, `DEFAULT_COLOR`, `MANUFACTURER_COLORS`, `TEAM_COLORS`.
- Names for `points`: `wec_2024`, `wec_2025`, `elms_2026`, `imsa_2024`, `default`, `fia_top10`.
- Names for `report(sections=)`: `results`, `story`, `gaps`, `strategy`, `stops`, `pace`.
- `Laps.pick_track_status(how=)`: `equals`, `contains`, `excludes`, `any`, `none`.
- `Laps.pick_box_laps(which=)`: `both`, `in`, `out`.
- `entry_metadata(level=)`: `car`, `driver`.
- `export(format=)`: `csv`, `parquet`.
- `season_form(by=)`: `CarNumber`, `Crew`, `Manufacturer`.
- `plot_pace(kind=)`: `box`, `violin`.
- `plot_driver_comparison(kind=)`: `box`, `violin`.
- `plot_standings_evolution(metric=)`: `points`, `position`.
- `setup_mpl(theme=)`: `light`, `dark`.
- `format_time_axis(axis=)`: `y`, `x`.
- Environment variable of the cache folder: `ENDURANCEPY_CACHE`.

## Command

`endurancepy`, or `python -m endurancepy`.

- `endurancepy -h, --help`: optional
- `endurancepy --version`: optional
- `endurancepy report -h, --help`: optional
- `endurancepy report YEAR`: required
- `endurancepy report SERIES`: required
- `endurancepy report EVENT`: required
- `endurancepy report --session NAME`: optional, default Race
- `endurancepy report -o, --output FILE`: optional
- `endurancepy report --sections LIST`: optional, repeatable
- `endurancepy report --season ID`: optional
- `endurancepy report --cache DIR`: optional
- `endurancepy report --overwrite`: optional

The exit code is `0` for success, `1` if there is no report and `2` for incorrect usage.

## Extras

`plot`, `interactive`.

## Columns

A title is the `kind` of the table in [`export`](../exports.md#supported-tables), or the object that holds it.

### laps

`Time` timedelta64[ns],
`LapTime` timedelta64[ns],
`LapNumber` float64,
`Stint` float64,
`Sector1Time` timedelta64[ns],
`Sector2Time` timedelta64[ns],
`Sector3Time` timedelta64[ns],
`Sector1SessionTime` timedelta64[ns],
`Sector2SessionTime` timedelta64[ns],
`Sector3SessionTime` timedelta64[ns],
`PitInTime` timedelta64[ns],
`PitOutTime` timedelta64[ns],
`PitTime` timedelta64[ns],
`LapStartTime` timedelta64[ns],
`LapStartDate` datetime64[ns],
`SpeedST` float64,
`LapAvgSpeed` float64,
`CarNumber` string,
`Driver` string,
`DriverNumber` string,
`Team` string,
`Class` string,
`Manufacturer` string,
`Position` float64,
`PositionInClass` float64,
`GapToLeader` timedelta64[ns],
`GapToLeaderInClass` timedelta64[ns],
`TrackStatus` string,
`IsPersonalBest` boolean,
`IsAccurate` boolean,
`DriverChange` boolean,
`Hour` float64.

### results

`CarNumber` string,
`Class` string,
`Manufacturer` string,
`Vehicle` string,
`Tyres` string,
`TeamName` string,
`Crew` string,
`Position` Int64,
`PositionInClass` Int64,
`ClassifiedPosition` string,
`ClassifiedPositionInClass` string,
`GridPosition` Int64,
`Time` timedelta64[ns],
`BestLapTime` timedelta64[ns],
`Status` string,
`Points` float64,
`Laps` Int64.

### weather

`Time` timedelta64[ns],
`AirTemp` float64,
`TrackTemp` float64,
`Humidity` float64,
`Pressure` float64,
`Rainfall` boolean,
`WindSpeed` float64,
`WindDirection` float64.

### track_status

`Time` timedelta64[ns],
`Status` string,
`Message` string.

### pit_stops

`CarNumber` string,
`Lap` Int64,
`Stint` Int64,
`PitTime` timedelta64[ns],
`Class` string,
`Manufacturer` string,
`TeamName` string,
`PosBefore` Int64,
`PosAfter` Int64,
`PlacesGained` Int64.

### stint_summary

`CarNumber` string,
`Stint` Int64,
`Class` string,
`Driver` string,
`Laps` Int64,
`StartLap` Int64,
`EndLap` Int64,
`BestLap` timedelta64[ns],
`MedianLap` timedelta64[ns],
`Degradation` float64.

### driver_summary

`CarNumber` string,
`Driver` string,
`Class` string,
`Laps` Int64,
`TimeInCar` timedelta64[ns],
`BestLap` timedelta64[ns],
`MedianLap` timedelta64[ns],
`Consistency` float64.

### lead_changes

`Class` string,
`Leader` string,
`FromLap` Int64,
`ToLap` Int64,
`Laps` Int64.

### battles

`Class` string,
`CarA` string,
`CarB` string,
`FromLap` Int64,
`ToLap` Int64,
`Laps` Int64,
`MinGap` timedelta64[ns],
`MeanGap` timedelta64[ns].

### time_lost

`CarNumber` string,
`Class` string,
`Laps` Int64,
`Reference` timedelta64[ns],
`TimeLost` timedelta64[ns].

### track_intervals

`CarNumber` string,
`Class` string,
`LapNumber` Int64,
`Line` string,
`Time` timedelta64[ns],
`CarAhead` string,
`LapAhead` Int64,
`Interval` timedelta64[ns],
`LapDifference` Int64,
`PitCrossing` boolean,
`AheadPitCrossing` boolean.

### pit_stop_cost

`CarNumber` string,
`Lap` Int64,
`Stint` Int64,
`Class` string,
`PitTime` timedelta64[ns],
`InLapTime` timedelta64[ns],
`OutLapTime` timedelta64[ns],
`Reference` timedelta64[ns],
`ReferenceLaps` Int64,
`ReferenceScope` string,
`Cost` timedelta64[ns],
`Neutralised` boolean.

### undercuts

`Class` string,
`FirstCar` string,
`SecondCar` string,
`FirstLap` Int64,
`SecondLap` Int64,
`Adjacent` boolean,
`GapBefore` timedelta64[ns],
`GapAfter` timedelta64[ns],
`TimeGained` timedelta64[ns],
`GainedBy` string,
`OrderChanged` boolean,
`Neutralised` boolean.

### day_night_pace

`CarNumber` string,
`Driver` string,
`Class` string,
`DayLaps` Int64,
`DayMedianLap` timedelta64[ns],
`NightLaps` Int64,
`NightMedianLap` timedelta64[ns],
`NightDelta` timedelta64[ns].

### best_worst_stints

`CarNumber` string,
`Driver` string,
`Class` string,
`Stints` Int64,
`BestStint` Int64,
`BestStartLap` Int64,
`BestEndLap` Int64,
`BestLaps` Int64,
`BestMedianLap` timedelta64[ns],
`WorstStint` Int64,
`WorstStartLap` Int64,
`WorstEndLap` Int64,
`WorstLaps` Int64,
`WorstMedianLap` timedelta64[ns].

### driver_pace

`Driver` string,
`Category` string,
`Class` string,
`MeanGapPercent` float64,
`Races` int64,
`Laps` int64.

### manufacturer_pace

`Round` string,
`Class` string,
`Manufacturer` string,
`Cars` Int64,
`Laps` Int64,
`MedianLap` timedelta64[ns],
`BestLap` timedelta64[ns],
`GapToFastest` timedelta64[ns],
`GapPct` float64.

### manufacturer_summary

`Class` string,
`Manufacturer` string,
`Rounds` Int64,
`FastestRounds` Int64,
`MeanGapPct` float64.

### qualifying_order

`CarNumber` string,
`Class` string,
`QualifyingPositionInClass` Int64,
`QualifyingPosition` Int64,
`BestLapTime` timedelta64[ns],
`Session` string,
`Status` string,
`TeamName` string,
`Manufacturer` string,
`Crew` string.

### entry_cars

`CarNumber` string,
`Class` string,
`TeamName` string,
`Manufacturer` string,
`Vehicle` string,
`Tyres` string,
`Crew` string.

### entry_drivers

`CarNumber` string,
`Class` string,
`TeamName` string,
`Manufacturer` string,
`Vehicle` string,
`Tyres` string,
`Driver` string,
`Category` string.

### season_results

`RoundNumber` Int64,
`EventName` string,
`CarNumber` string,
`Class` string,
`Manufacturer` string,
`Vehicle` string,
`Tyres` string,
`TeamName` string,
`Crew` string,
`Position` Int64,
`PositionInClass` Int64,
`ClassifiedPosition` string,
`ClassifiedPositionInClass` string,
`GridPosition` Int64,
`Time` timedelta64[ns],
`BestLapTime` timedelta64[ns],
`Status` string,
`Points` float64,
`Laps` Int64.

### season_form

`RoundNumber` Int64,
`EventName` string,
`Class` string,
`CarNumber` string,
`Crew` string,
`Manufacturer` string,
`Cars` Int64,
`Status` string,
`Classified` boolean,
`FinishPosition` Int64,
`FinishPositionInClass` Int64,
`RaceMedianLap` timedelta64[ns],
`RaceBestLap` timedelta64[ns],
`ClassPaceGap` timedelta64[ns],
`ClassPaceGapPct` Float64,
`FinishChangeInClass` Int64.

### season_form_crew

`RoundNumber` Int64,
`EventName` string,
`Class` string,
`Crew` string,
`Cars` Int64,
`Status` string,
`Classified` boolean,
`FinishPosition` Int64,
`FinishPositionInClass` Int64,
`RaceMedianLap` timedelta64[ns],
`RaceBestLap` timedelta64[ns],
`ClassPaceGap` timedelta64[ns],
`ClassPaceGapPct` Float64,
`FinishChangeInClass` Int64.

### season_form_manufacturer

`RoundNumber` Int64,
`EventName` string,
`Class` string,
`Manufacturer` string,
`Cars` Int64,
`Status` string,
`Classified` boolean,
`FinishPosition` Int64,
`FinishPositionInClass` Int64,
`RaceMedianLap` timedelta64[ns],
`RaceBestLap` timedelta64[ns],
`ClassPaceGap` timedelta64[ns],
`ClassPaceGapPct` Float64,
`FinishChangeInClass` Int64.

### qualifying_vs_race

`RoundNumber` Int64,
`EventName` string,
`Class` string,
`CarNumber` string,
`Crew` string,
`Manufacturer` string,
`Status` string,
`Classified` boolean,
`FinishPosition` Int64,
`FinishPositionInClass` Int64,
`RaceMedianLap` timedelta64[ns],
`RaceBestLap` timedelta64[ns],
`QualifyingPosition` Int64,
`QualifyingPositionInClass` Int64,
`QualifyingBestLap` timedelta64[ns],
`PlacesGained` Int64,
`PlacesGainedInClass` Int64,
`RaceToQualifyingDelta` timedelta64[ns],
`RaceToQualifyingPct` Float64.

### EventSchedule

`RoundNumber` Int64,
`EventName` string,
`EventFolder` string,
`Series` string,
`Season` string,
`EventDate` datetime64[ns].

### Event.get_sessions

`Session` string,
`StartTime` datetime64[ns],
`Duration` timedelta64[ns].

### Standings

`CarNumber` as in the results,
`Class` as in the results,
`Points` float64,
`Wins` int64,
`Events` int64,
`R1` float64,
`R2` float64,
`Dropped` float64,
`Position` int64.

The first column has the name given to `by`. It and `Class` keep the type that they have in the results. Conflicting types for a column across populated rounds give `object`. Empty rounds supply types only if all rounds are empty. `Class`, the rounds `R1`, `R2`… and `Dropped` are only there when the options ask for them.
