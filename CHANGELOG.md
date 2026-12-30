# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- Championship standings retain the entrant and class column types from
  the results, including typed empty rounds. Mixed types use object columns
  to avoid rounding large integer identifiers.

### Changed

- Updated the roadmap for continued 0.x development and the planned
  personalised race report.
- Check public calls, command options and table schemas against the published
  0.9.1 contract as well as the current reference.

## [0.9.1] - 2026-12-30

The [examples and notebooks](https://github.com/RomainFl50/EndurancePy/tree/v0.9.1/examples)
are available on GitHub separately from the Python package.

### Added

- The usage guide now shows how to check for a revised classification without
  clearing the cache, identify missing rounds and reopen the saved copy offline.

### Fixed

- Parquet exports and cached sessions keep nullable text with pandas 3 and
  older PyArrow versions. This also fixes re-exporting a cached session
  and applies to pandas 2.3.3 with string inference enabled.
- Class positions stay missing for cars without a class on pandas 2.x.
  Reloading an older session also clears the invalid rank in memory.
  To correct an existing export, export the reloaded session to a new file.
- Reading laps with pit crossings now works on pandas 2.0 when strings use
  PyArrow storage. Counting stints no longer fails on the crossing markers.
- The example scripts and quickstart notebook use the library's default cache
  instead of creating one in the working directory. Each chart script prints
  the path to a new PNG or HTML file under `~/.endurancepy/examples/`
  unless you supply a path to `plot`.
- The quickstart notebook and both pace charts now use all non-pit laps only
  when the entire session lacks flags. They explain when no green flag was
  recorded for the selected non-pit laps.

### Security

- Local lap, classification, weather, entry and export readers now mask likely
  private addresses in file errors, including those supplied by path-like objects.
  Parquet exports are opened locally before being passed to pandas. Use
  `Session.load` for supported HTTP(S) downloads.
- Local file and export format errors also hide query assignments and fragments
  inside existing folders. Ambiguous names such as `a?b=c.csv` are hidden on
  failure. A space before a number sign, as in `race #1.csv`, keeps the
  numbered file recognizable in diagnostics. Extended
  Windows paths accept either slash style. A share path resembling an address
  with credentials or parameters can be refused before opening.

## [0.9.0] - 2026-12-30

### Added

- `highlight` on `plot_position_evolution` and `plot_lap_evolution`, as on the race trace:
  the first five cars of a class, or those you choose, have their own colour. The charts
  do not change without it.
- The API is frozen. The site now has the [list of what is guaranteed](docs/api/guaranteed.md),
  with every argument and column, the [rules of a removal](docs/stability.md), and a
  [guide to move from 0.8 to 0.9](docs/migration.md).
- A [coverage page](docs/coverage.md): what the archives hold for each season, from the 288
  races of WEC, ELMS, Asian Le Mans Series and Le Mans Cup, which all load.

### Changed

- Without matplotlib, `setup_mpl` and `laptime_formatter` now give the command that
  installs it.
- Files given to `Session.load` (`source`, `results_source`, `weather_source`) only
  serve that session. They no longer replace the real session in the cache, so a new
  session with the same name finds the real one again. Give your files to each new
  session: without them, `load()` looks in the archive, which has nothing for IMSA.
- `export` of a session with `overwrite=True` also removes the other tables of the
  previous export, in another format or that the new session does not have. A table
  that you changed stays, as do the tables of an export made by 0.8.1 or before.

### Removed

- Python 3.10, which has had no security fixes since October 2026. EndurancePy now needs
  Python 3.11 or later, and NumPy 1.23.2 or later. On Python 3.10, pip keeps installing
  0.8.1.
- The `pdf` and `live` extras. They installed packages that EndurancePy never used. Remove
  them from your requirements; with them, pip only shows a warning. If you relied on them
  for `pdfplumber` or `python-socketio`, install these directly.
- The source archive on PyPI only holds the package, without the tests, the internal
  documents or the examples. They are all on GitHub.
- The `messages` argument of `Session.load`, which did nothing. Passing it is now a
  `TypeError`.
- The module `endurancepy.alkamel.timecards`, which did not work.
- `Laps` no longer has `Compound`, `TyreLife`, `FreshTyre`, `SpeedI1`, `SpeedI2`,
  `SpeedFL`, `Deleted` and `DeletedReason`, which were always empty, nor `Generated`,
  which was always `False`: EndurancePy never adds a lap. They came from FastF1.
  `read_export` still reads the laps exported by 0.8.0 and 0.8.1.

### Fixed

- Lap positions and gaps, overall and in class, now follow the actual order at
  the line when the time of day confirms that the session clock stopped.
  A gap across a stoppage is left empty and breaks the line on the chart,
  including in the race report. `Time` still holds the official session time.
  If the order is doubtful, the session clock is used and a warning is logged.
- Estimated results, `battles`, the flag and night bands and the order of the
  highlighted cars follow the same rule. If the stoppage is proven, two cars on
  either side of it are not in a battle, and the estimated order of the race report
  gives no time gap between them.
- When the order is doubtful, the race report says so and no longer counts the
  laps led.
- The race report no longer gives the duration of a race whose laps stop before the
  end: it says "Unknown", with the last known crossing if its time is certain. The
  end is proven by the published classification, or by a chequered flag without one. The
  neutralisations are then given "up to the last known lap".
- The report now finds the real time of each crossing with one rule for the duration
  and the neutralisations. It compares the elapsed time, the lap times and the time of
  day, and keeps the time on which two of them agree, so one missing or wrong value
  does not change the result. If they do not prove the times, it says "Unknown".
- A retired car without a time or a flag on its last lap no longer hides the duration
  of the race, if its published time proves that it stopped earlier.
- ELMS 2012 Paul Ricard and ELMS 2013 Red Bull Ring, Hungaroring and Paul Ricard gave
  the classification after one hour, and two wrong winners. The final one is now used.
- The laps of Le Mans 2011 and 2012 are now found: the source misspells their files.
- When the lap file gives no class or team, as in most races of 2011 to 2014, `Laps` now
  takes them from the classification, and has the position and gap in class. The
  manufacturer stays empty.
- `weather_data["Rainfall"]` is now filled when the rain gauge of the source shows rain
  at least twice during the session. It stays missing for the other sessions: a gauge can stay at 0 in
  a wet race, so that does not prove that it was dry.
- `Dropped` in the standings is a number even when no car scored.
- A temperature, humidity or pressure of exactly 0 is a broken sensor and is now missing.
- When two sessions of a meeting have the same name, as the two races of ELMS Portimão
  2023, the error now gives the date of each one and says to use its full name.
- A session `export` with `overwrite=True` that fails or that you stop with Ctrl+C puts the
  previous files back, with their permissions. It could lose one of them.
- Sessions cached by earlier versions need to be parsed again. This may require
  a connection. For a local file, pass the source again.

## [0.8.1] - 2026-12-26

### Fixed

- `Session.track_status` no longer repeats a period when a red flag stopped the session
  clock. For WEC Spa 2024 it gave four safety cars and two red flags instead of three
  and one. Rows now follow the real order of the crossings when the time of day of the
  laps proves it, also in a local file without a date. A warning is logged when the order
  is doubtful.
  `Time` is still the session time, so it can decrease after such a stoppage. Positions
  and gaps around the red flag of that race are not corrected yet.

### Security

- `Session.load` and the downloads no longer show the query, the fragment or the
  credentials of an address in errors, warnings and logs. A failed download could print
  a token given in the URL of `Session.load(source=...)`. A secret inside the path itself
  is still shown.

## [0.8.0] - 2026-12-26

### Added

- [`endurancepy report 2024 WEC "Le Mans"`](docs/report.md#from-the-command-line)
  creates the same HTML report from a terminal. Select a race with `--session`
  and choose sections with `--sections results,pace` or repeated `--sections`.
  Choose the output file, season and cache folder. Pass `--overwrite` to replace
  an existing file.
- `report()` writes a [race report](docs/report.md): one HTML file with the results,
  race story, gaps, strategy, stops and pace of each class. It opens without a network
  and says what the data does not tell. A finished race has its winners. When the data
  leaves a doubt, no winner is named and the page says why. Its title has the year of
  the race, also in a season that spans two years.
- [CSV and Parquet exports](docs/exports.md) for sessions and fixed-schema
  analyses, with `read_export` to restore values and pandas dtypes.
- `race-analyst`, a Claude Code agent that answers questions about a race or a season
  with the package (`.claude/agents/race-analyst.md`). See the
  [README](README.md#ask-an-agent).
- `highlight` on `plot_race_trace`, `plot_gap` and `plot_strategy` makes one class of
  a large field readable: the first five cars, or those you choose, have their own
  colour, and the others are a click away. Charts do not change without it. See
  [the guide](docs/plotting.md#one-class-of-a-large-field).
- A [documentation site](https://romainfl50.github.io/EndurancePy/) with the guides, the
  API reference and these release notes, published with each version. Its
  [gallery](docs/gallery.md) shows every chart, the code that draws it and a complete
  example report, on an invented race.

### Fixed

- Malformed CSV fields, invalid quoting and conflicting duplicate laps now raise
  a subclass of both `ParsingError` and `ValueError`. Existing `ValueError`
  handlers still work.
- A car with the status `DQ` or `EXC` is no longer classified. It kept its place in its
  class in `results`, its points in `compute_standings`, and its finish in
  `season_form`. `DSQ`, `Disqualified` and `Excluded` were already right. Stored
  sessions are parsed again, once. This needs a connection. Load local files again with
  `source=`.
- An event folder is exact: `02_IMOLA` raises `SessionNotAvailableError` with the
  choices when it does not exist. It was read as a name, and gave `01_IMOLA`.
- The `date` given to `Session.load()` is kept with the stored session.
- The test files shipped with the sources held a few real timing lines. They are now
  invented, like the others.

### Security

- Require PyArrow 14.0.1 or later for the [Parquet reader security fix
  (CVE-2023-47248)](https://arrow.apache.org/blog/2023/11/09/14.0.1-release/).

## [0.7.0] - 2026-12-25

### Added

- `season_form()` tracks finishes and race pace by car, crew or manufacturer.
  `qualifying_vs_race()` compares qualifying order with finish and qualifying
  time with median race pace. Both preserve calendar gaps and work with
  classifications alone. See [season trends](docs/usage.md#season-trends).
- `qualifying_order()` combines the qualifying and Hyperpole sessions of a round into
  one order per class, from an event or from loaded results. It handles classes that
  qualify separately, two Hyperpole stages and rounds with two races (`race=`).
  Missing, empty or contradictory sessions are listed in `.issues` and never filled
  in. The columns feed the pole and qualifying points of `compute_standings()`. See
  [`docs/qualifying.md`](docs/qualifying.md).
- `Session.results` includes the vehicle model and tyre supplier code.
  `entry_metadata()` combines classifications into a car or driver table,
  including published FIA categories. Caller overrides take precedence.
- `manufacturer_pace()` compares manufacturers within each class by round,
  with time and percentage gaps to the fastest pace. Pass `by_round=False`
  for a season summary. Uncontested rounds count towards both `Rounds`
  and `FastestRounds` and contribute 0% to `MeanGapPct`.
- `plotting.plot_standings_evolution`: championship points or position after each
  round, for a `Season` or a list of results. The standings are computed again
  after every round, so dropped scores and ties are right at each point and the
  last one equals `compute_standings`.

### Changed

- **Parsed sessions in the cache are rebuilt once**, on first use of each session
  (`PARSER_VERSION = 4`), so cached results gain `Vehicle`, `Tyres` and the driver
  categories.

### Fixed

- `compute_standings(best_only=True)` no longer loses the pole point, or another
  bonus, earned by a car other than the best placed one. In the 2024 WEC
  manufacturers' title, some totals were one or two points short.
- The documentation presented `best_only=True` as the rule of the WEC manufacturers'
  title in every season. It is the 2024 rule: for 2025, keep the default.
- `VSC` is now mapped to `VirtualSafetyCar` in `FLAG_STATUS` and handled
  consistently across `Session.track_status`, `pit_stop_cost()`, `undercuts()`
  and `plotting.add_track_status()`.

## [0.6.0] - 2026-12-25

### Behaviour changes: what differs from 0.5.0

- **Breaking label change for `SF`.** Al Kamel `SF` now yields `SafetyCar`
  instead of `SlowZone` in `Session.track_status["Status"]` and
  `status_for_flag()`. Update filters on the derived status to use `SafetyCar`.
  Raw lap flags (`laps["TrackStatus"]`) and timeline `Message` keep their
  original codes. Charts show consecutive `SF` and `SC` laps as one orange
  safety-car band.
- **Parsed sessions in the cache are rebuilt once**, on first use of each
  session (`PARSER_VERSION = 3`), so cached sessions gain `LapStartDate` and
  the pre-2016 `Hour` fix.

### Added

- **Session dates.** `LapStartDate` is filled for sessions found in the archive,
  also over midnight and through a red flag that stops the session clock. For a
  local file, give the day: `load(source=..., date="2024-06-15")` or
  `read_analysis(..., date=...)`. `Session.start` and `Session.observed_duration`
  give the real start and length of a loaded session, as opposed to the scheduled
  ones of `Event.get_sessions()`.
- `track_intervals()` reports the time and signed lap difference to the car
  ahead at each sector end and the finish, with filters for cars, pairs and
  same-class traffic.
- `pit_stop_cost`: an estimate of the time each pit visit cost, as in-lap plus
  out-lap minus two representative clean laps of the same car. The reference lap is
  part of the table. Visits under a recorded neutralisation are marked. Incomplete
  visits, and those during which the race was stopped, get no estimate.
- `undercuts()` compares same-class rivals across staggered pit stops, showing
  who was adjacent, the gaps, who gained time, order changes and recorded
  neutralisations.
- `day_night_pace` and `best_worst_stints` (`endurancepy.drivers`): per-driver
  day vs night median pace and lap counts (using `Hour` with configurable night
  hours, matching `plotting.add_day_night`) and each driver's fastest and
  slowest eligible stints by median pace.
- `plot_strategy` gives the duration of the stop that ended each stint in its
  hover, and writes it on the bars with `show_stop_durations=True`.
- `plot_race_trace(undercuts=True)` marks the pit exchanges where two adjacent
  cars of a class swapped places. A filtered `undercuts()` table can be passed
  instead.

### Fixed

- **`Hour` in files up to 2015**, which give the time of day to the minute: `15:01`
  was read as 15 minutes past midnight, so `add_day_night` shaded those races
  as night from start to finish. An impossible time of day (`25:05:00`) is now
  missing instead of wrapped.
- On Linux, a script that ended just after loading a session from the cache could
  abort with `terminate called without an active exception` (exit code -6). It was
  seen with Python 3.10 and pandas 2.3. The loaded data was not affected.

## [0.5.0] - 2026-12-25

0.4.0 was tagged but never reached PyPI, because its deployment was not approved in
time. PyPI users go straight from 0.2.0 to this release.

### Behaviour changes: numbers and results that differ from 0.4.0

- **Pit stops and stints are about halved.** The archives mark a visit on the
  in-lap and give its duration on the next lap, and both were counted. The number
  of stops now equals the number of crossings in the pits. `PitTime` is on the
  in-lap, `PitOutTime` and the new `Stint` on the next.
- **Ambiguous or unknown event and session names raise**
  `SessionNotAvailableError` with the choices, instead of loading something else.
  `FP2` used to load Free Practice 1, and `"COTA"` used to give Imola. At an event
  with two races, ask for `"Race 1"` or `"Race 2"`.
- **Best laps follow the official markers.** `IsPersonalBest` now includes the
  session's best laps, and `pick_fastest`, `results` and `plot_fastest_laps` use
  it. A faster lap that officials did not count is no longer returned. A car or a
  selection without a marked lap has no best lap (`None` / `NaT`). The lowest time
  is used with `pick_fastest(only_by_time=True)`, or when the source has no
  markers.
- **Neutralised laps no longer count in pace figures.** `stint_summary` and
  `driver_summary` use only laps that started and ended under green, without the
  opening lap. Pass `green_only=False` for the previous figures. `time_lost` uses
  the same laps, so the start and restarts no longer weigh on it, and a car
  without such a lap is not listed.
- **Parsed laps in the cache are rebuilt once**, on first use of each session.
- Practice, qualifying and hyperpole estimated from laps rank by best lap, not by
  distance. Estimated results leave `Status` missing instead of `Finished`.
- Cars that retired, were excluded or did not start get no `PositionInClass`,
  points or wins, even when the source gives them a position.
- Event names that a season has twice (Spa and Le Mans in 2018-2019) follow the
  requested year, or give the last one with a warning.
- `pick_track_status(how="any" / "none")` compares whole flag codes: `"FCY"` no
  longer matches `"GF"` through its `F`.
- `driver_pace` includes races without recorded flags and merges the spellings of
  a driver. `battles(within=)` and `time_lost(threshold=)` read plain numbers as
  seconds.
- Invalid arguments raise `ValueError` in the plotting helpers, in `driver_pace`
  and in standings (fractional positions, missing entrant or class).

### Added

- `get_season` and `Season` load the sessions of a season, combine their results
  and compute standings with calendar round numbers. Use `laps=False` to load
  classifications only.
- `PointsScheme` and `POINTS_PRESETS` cover WEC 2024/2025, IMSA WeatherTech
  2024 and ELMS 2026. `compute_standings` accepts round names, qualifying
  data, bonuses, dropped scores and source points, breaks ties by countback, and
  with `best_only=True` counts the best car of an entrant, as the WEC
  manufacturers' title does. See the [regulations and
  checks](docs/standings.md).
- `driver_pace`: season-level driver pace ranking across several rounds, as a
  percentage gap to each class's best representative pace, optionally with FIA
  categories supplied by the caller.
- `stint_summary` and `driver_summary` have a `green_only` option, on by default.
- `EventSchedule` has an `EventDate` column.
- Python 3.13 and 3.14 are tested, and so are the lowest declared dependency
  versions.

### Changed

- A second `Session.load()` returns the same laps, official classification and
  weather as the first, without the network. Only laps were kept before, so
  penalties, retirements and weather were lost.
- A session that started less than 3 days ago is not kept parsed, so a race
  loaded while it runs does not stay incomplete. See the
  [usage guide](docs/usage.md#a-race-in-progress).
- `Session.load(laps=False)` without a season finds the classification instead of
  loading nothing.
- Transient download failures are retried, up to 3 attempts in all.
- Strategy tables are 8 to 120 times faster on a 24-hour race, except
  `pit_stops` (twice) and `lead_changes`; most charts are 2 to 7 times faster.
- Class, manufacturer and team colours have more contrast in light and dark
  themes and are easier to tell apart with colour blindness.
- `plot_stint_pace` draws one trace per car for a large field.
- The charts live in one module per family. Imports are unchanged.

### Fixed

- **Discovery.** Public archives are found again, through JSON settings and season
  manifests instead of the retired HTML menus, for WEC, ELMS, Asian Le Mans Series
  and Le Mans Cup. IMSA has no public manifest and cannot be loaded automatically.
  See [the verification notes](docs/alkamel-public-manifests.md).
- The final file of a race is used: the latest hour, or the complete file beside
  the hourly ones (Sebring 2022, ELMS 2013). An intermediate classification is
  never presented as final. Weather of WEC 2015, Road to Le Mans, ELMS Algarve
  2023 and WEC Le Mans 2016 can be loaded.
- **Parsing.** Shifted rows, blank columns, decimal commas, other encodings and
  delimiters, ties, partial rows, repeated records and files without a class
  column. Durations are exact to the millisecond. Crews are read from practice
  and qualifying classifications.
- **Cache.** Damaged, locked or unwritable caches no longer prevent loading, and a
  failed write does not repeat a request. Web pages, empty files and invalid JSON
  are never kept as data. `clear_cache(deep=True)` works on Windows and only
  deletes the cache's own database. Disabled and offline modes are fully obeyed.
- **Sessions.** A numeric round is matched exactly (1 no longer finds 10), a failed
  reload keeps the previous data, and pandas operations keep the session.
  Name filters ignore case and accents.
- **Standings.** Class poles, ELMS and IMSA tie order. Rounds that cannot be read
  are skipped with a warning.
- **Strategy tables** handle dead heats, unordered laps, and missing or empty
  columns; a car can no longer battle itself.
- **Charts.** Neutralisation and night bands follow the leader in multi-class
  races and across midnight. Durations above one hour, negative gaps, missing
  values and large fields display correctly. `setup_mpl("light")` undoes
  `"dark"`, and `get_car_style` no longer changes from one run to another.

## [0.4.0] - 2026-07-04

First version tagged since 0.2.0, but never uploaded to PyPI (see 0.5.0). It also
delivers everything under [0.3.0](#030---2026-06-19) below, which was never tagged or
published separately.

### Added

- **Strategy analysis.**
  - The Analysis parser now keeps the reported **`PitTime`** on each in-lap
    (previously discarded).
  - `endurancepy.pit_stops(session|laps, settle=)` — one row per stop (car,
    in-lap, stint that ended, time in the pits, class / manufacturer / team) plus
    the overall position before vs after the stop (`PosBefore` / `PosAfter` /
    `PlacesGained`) as a rough undercut/overcut outcome.
  - `endurancepy.fuel_corrected(session|laps, rate=)` — fuel-correct each lap to
    its stint-start fuel load (`rate` s/lap), so pace is comparable through a
    stint. Returns a `Timedelta` Series.
  - `endurancepy.stint_summary(session|laps)` — one row per `(car, stint)`:
    driver, lap span, best/median lap and a **degradation** slope (s/lap).
  - `endurancepy.driver_summary(session|laps)` — one row per `(car, driver)`:
    laps, time in car, best/median lap and consistency (lap-time std-dev).
  - `endurancepy.lead_changes(session|laps, in_class=False)` — leadership periods
    (who led, which laps, how long); the transitions are the lead changes.
  - `endurancepy.battles(session|laps, within=, min_laps=, in_class=)` — on-track
    battles: pairs of cars running within a gap for several consecutive laps
    (robust to position swaps), with the lap span and closest/mean gap.
  - `endurancepy.time_lost(session|laps, threshold=)` — per-car time lost vs the
    car's own clean (green) median pace, a rough traffic/mistakes proxy.
  - `plotting.plot_pit_stops` — a bubble per stop (x = lap, y = car, size = time
    in the pits), coloured by class.
  - The Analysis parser now fills **`Hour`** (time of day, decimal hours, from the
    CSV `HOUR` column) — enables a time axis and day/night analysis.
  - `plotting.add_day_night(fig, source)` — shade the night-time lap windows on any
    lap-axis chart (uses `Hour`), for 24h races.

## [0.3.0] - 2026-06-19

Merged to `main` on 2026-06-19 but never tagged or published to PyPI — these
features first shipped in [v0.4.0](#040---2026-07-04).

### Added

- **Interactive plotting.** A set of endurance-aware, interactive Plotly
  charts (zoom / hover / legend-toggle keep a large field readable). Each returns
  a native `plotly.graph_objects.Figure`. Plotly is the new optional `interactive`
  extra (`pip install endurancepy[interactive]`).
  - `plotting.plot_strategy` — stint/strategy Gantt (one bar per stint per car;
    gaps = pit stops; hover = driver + lap range).
  - `plotting.plot_lap_evolution` — lap time vs lap, one line per car, `M:SS.mmm`
    clock axis.
  - `plotting.plot_pace` — lap-time distribution box per class.
  - `plotting.plot_position_evolution` — position vs lap (overall or `in_class`).
  - `plotting.plot_gap` — gap to the (class) leader over the laps.
  - `plotting.plot_race_trace` — cumulative delta to a constant reference pace.
  - `plotting.plot_fastest_laps` — each car's best lap as a bar (delta to the
    overall best), sorted, by class.
  - `plotting.plot_stint_pace` — lap time vs lap-in-stint (degradation), one line
    per stint; `car=` to focus on one car.
  - `plotting.plot_driver_comparison(source, car)` — pace distribution per driver
    within a crew.
  - `plotting.plot_top_speeds` — top-speed (km/h) distribution per class.
  - `plot_pace(kind="violin")` — box (default) or violin distributions.
  - `plot_strategy` marks driver changes (`show_driver_changes=`).
  - `plotting.get_team_color` / `TEAM_COLORS` / `list_teams` — team colours.
  - `setup_mpl(theme="light"|"dark")`, plus `laptime_formatter()` /
    `format_time_axis(ax)` to render a seconds axis as `M:SS.mmm` on the
    matplotlib/seaborn path.
  - Documentation: a [plotting gallery](docs/plotting.md).
  - `plotting.add_track_status(fig, source)` — shade FCY / safety-car / code-60 /
    red-flag lap windows on any lap-axis chart.
  - `plotting.get_car_style(car, class)` — class colour + a per-car dash/marker so
    cars sharing a class colour stay distinguishable.
- Per-lap **`GapToLeader` / `GapToLeaderInClass`** are now computed by the
  Analysis parser (elapsed-time delta to the leader at equal lap count, overall
  and within the class) — previously left empty. They underpin `plot_gap` and the
  race trace.
- The `plotting` module is now a package (`colors` / `style` / `charts`); every
  existing name is re-exported unchanged. Examples:
  [`plot_strategy.py`](examples/plot_strategy.py),
  [`plot_race_trace.py`](examples/plot_race_trace.py).

## [0.2.0] - 2026-06-18

### Added

- `format_timedelta` / `format_laptime` render a duration as a readable
  `M:SS.mmm` (or `H:MM:SS.mmm`) instead of pandas' verbose
  `0 days 00:01:58.056000`. Lap/sector times stay `Timedelta` (FastF1 parity);
  formatting is a display concern. Used across the examples.
- `set_log_level` now also attaches a console (stderr) handler by default, so
  `ep.set_log_level("INFO")` actually surfaces logs; `enable_console_logging`
  exposes that directly. Loading/discovery now emit INFO logs (events found,
  event/session matched, files resolved, laps parsed, each download). All
  examples enable INFO logging so progress is visible.

### Fixed

- Pace / lap-evolution plots came out **empty** for older seasons (e.g.
  2018-2019), whose Analysis CSV has no per-lap flag column: green-flag
  filtering dropped every lap. The examples now fall back to all non-pit laps
  when no `GF` flag is present (and the pace plot trims to laps within 107% of
  each class best for a meaningful distribution).

- `get_event_schedule` now lists **all** events of a season (parsed from the
  season page's event menu), not just the last/expanded one. Loading a session
  fetches that event's own page (`&evvent=`), so any event of the season can be
  loaded — previously only the most recent event was discoverable.
- An event's session schedule is now populated on demand: `Event.get_sessions()`
  fetches the event's own page and returns a `DataFrame` (one row per session,
  chronological) with `Session`, `StartTime` (date **and** time of day) and
  `Duration` (the race length, derived from the portal's per-hour folders; `NaT`
  for practice/qualifying, whose length the file index does not encode). The
  schedule's `Sessions` column was empty because the calendar is built from the
  season's event *menu* (event names only); the sessions live on each event's
  page.
- `Event.get_dates()` (backed by `discovery.fetch_event_dates`) resolves the
  span of *dates* a weekend runs over — `(first_day, last_day)`, dates only, no
  time of day — on demand from the event's own page. Same rationale as
  `get_sessions()`: the dates aren't in the season's event menu.

### Added

- `list_seasons(series)` returns the available Al Kamel season ids (parsed from
  the portal's season selector), and `get_event_schedule(year, series)` now
  resolves the season id automatically from the year (the explicit `season=`
  argument remains as an override). Enables browsing events by year/series
  without knowing the internal season id.

### Changed

- Session results are now strictly **per car/crew**: the always-empty
  per-driver columns (`DriverNumber`, `Abbreviation`, `FirstName`, `LastName`,
  `FullName`) were removed — at the classification level the crew is what
  matters, and it is kept as `Crew` (drivers `"; "`-joined). Position/lap
  counters (`Position`, `PositionInClass`, `GridPosition`, `Laps`) are now
  nullable integers (`Int64`) instead of floats, so they read `2`, not `2.0`.
- The event schedule no longer carries the always-empty `EventDate`/`Sessions`
  columns. The calendar is built from the season's event *menu* (names only);
  an event's dates and session schedule each live on the event's own page, so
  they are fetched lazily via `Event.get_dates()` / `Event.get_sessions()`
  instead of forcing a per-event fetch when building the schedule.
- Examples now all load a real session over the network
  (`Session.load(season=...)` / `get_event_schedule`) instead of taking a local
  CSV path. CI still exercises them offline by faking the download layer (no
  bundled Al Kamel data).

## [0.1.0] - 2026-06-16

First release: load endurance racing timing & results data (WEC, ELMS, AsLMS,
Le Mans Cup, IMSA) from the Al Kamel archives, with a FastF1-style API.

### Fixed

- Discovery: decode (`unquote`) the portal's percent-encoded result paths so
  built URLs are encoded exactly once (no more `%2520`), and make event/session
  matching prefer substring containment then `partial_ratio` (short queries like
  `"Spa"` no longer mis-resolve). Verified end-to-end against the live portal.

### Added

- Championship standings (milestone 3.1): `compute_standings(results, ...)`
  aggregates points across rounds into a `Standings` table — configurable points
  system (named / sequence / mapping), `by` car/crew/team/manufacturer, overall
  or `per_class`. A generic calculator, not a replica of any series' exact rules.
  Exposed as `ep.compute_standings` / `ep.Standings`.
- Event schedule (milestone 3.0): `get_event_schedule(year, series, season=...)`
  builds an `EventSchedule` (one row per event: round, name, date, sessions)
  from a season's discovered files; `get_event(...)`, `EventSchedule`
  `get_event_by_round`/`get_event_by_name`, and `Event.get_session`/`get_race`
  (the returned session carries its season so `load()` needs no `season=`).
  `discovery.build_events` / `session_datetime` underpin it.
- Examples (`examples/`): `quickstart.py` and `quickstart.ipynb` (load a real
  session via `season=`), `lap_analysis.py` (offline analysis of a local
  Analysis CSV) and `plot_pace_by_class.py` (green-flag pace box plot). The
  offline examples are executed in the test suite so they don't rot.
- Top-level convenience re-exports: `read_analysis`, `read_classification`,
  `read_weather`.
- Project groundwork: MIT `LICENSE`, `README`, `.gitignore`.
- Design documentation:
  - `docs/analyse_fastf1.md` — exhaustive inventory of FastF1's content and its
    mapping onto endurance / Al Kamel data.
  - `docs/plan_implementation.md` — phase-2 implementation plan.
- Community health files: `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, GitHub issue
  templates and a pull request template.
- Continuous integration workflow (ruff, mypy, pytest).
- Package skeleton under `src/endurancepy/` (milestone 2.0): the public API
  surface (`get_session`, `get_event`, `get_event_schedule`, `Cache`, `Series`,
  `set_log_level`), data-object class stubs (`Session`, `Laps`/`Lap`,
  `SessionResults`/`CarResult`, `Event`/`EventSchedule`), the `Series` registry,
  reference column schemas, exceptions, logging, and the Al Kamel parser module
  layout (data loading not implemented yet). Project tooling (`pyproject.toml`
  with Hatchling, ruff, mypy, pytest) and a smoke-test suite.
- Cache and Al Kamel client (milestone 2.1):
  - `Cache`: two-stage on-disk cache — stage 1 raw HTTP via `requests-cache`
    (SQLite), stage 2 parsed `DataFrame`s as Parquet plus JSON metadata,
    namespaced by `PARSER_VERSION`. Includes `enable_cache`, `clear_cache`,
    `get_cache_info`, `set_disabled`/`set_enabled`, `disabled()` context
    manager, `offline_mode`, and dataframe/metadata save/load helpers.
  - `alkamel.client`: `build_results_url` (verified `Results/...` tree, URL
    encoding, optional `Hour N`) and a cache-aware `download`.
  - Offline tests covering URL building, Parquet round-trips and the
    download path.
- Analysis CSV parser (milestone 2.2 — the core):
  - `alkamel.timeparse`: tolerant duration parsing (`SS.mmm` / `M:SS.mmm` /
    `H:MM:SS.mmm`, including the >24h rollover).
  - `alkamel.headers.read_alkamel_csv`: tolerant CSV reading (BOM, leading-space
    headers, trailing separator, all values as stripped strings).
  - `alkamel.analysis.to_laps`/`read_analysis`: map the Analysis CSV to `Laps`
    and derive `Stint`, `PitInTime`/`PitOutTime`, `LapStartTime`, the cumulative
    `SectorNSessionTime`, overall and in-class `Position`, `IsPersonalBest`,
    `IsAccurate` and `DriverChange`. (Gaps, `Hour` and `LapStartDate` need
    session context and are filled later.)
  - `Laps.pick_*` filters implemented: `pick_cars`, `pick_classes`,
    `pick_manufacturers`, `pick_stints`, `pick_drivers`, `pick_teams`,
    `pick_laps`, `pick_fastest`, `pick_quicklaps`, `pick_track_status`,
    `pick_wo_box`, `pick_box_laps`, `pick_accurate`; plus
    `SessionResults.pick_classes`.
  - Synthetic Analysis-CSV fixture and tests (multi-class, multi-driver, a pit
    stop and an FCY lap).
- Session results from laps (milestone 2.3):
  - `results.from_laps`: reconstructs `SessionResults` (one row per car/crew)
    from the laps — final order by laps then total time, overall and per class,
    with each car's `Crew`, `BestLapTime`, lap count and total time. (The
    Classification-CSV parser is deferred until its format is verified.)
  - `Session.results` now derives from `laps` when available; `Session.cars`
    (finishing order) and `Session.get_car` implemented.
  - Added `Crew` and `BestLapTime` to the results schema; tests for the
    derivation and the session car helpers.
- Track-status timeline (milestone 2.4):
  - `track_status.from_laps`: reconstructs the session flag timeline (one row
    per change) from the laps' finish-line flags, with a flag registry mapping
    raw codes (GF/FCY/SC/SF/FF/Code60/…) to readable statuses.
  - `Session.track_status` now derives from `laps` when available.
  - (The Weather-CSV parser is deferred until its format is verified.)
- Session loading (milestone 2.5):
  - `Session.load(source=...)` reads an Analysis CSV from a path, bytes or
    `http(s)` URL into `Session.laps` (results and track status derive from it);
    parsed laps are cached as Parquet and reused on a subsequent `load()`.
  - Raises `SessionNotAvailableError` when no source is given and the laps are
    not cached. (Automatic discovery of remote files and the `Event`/
    `EventSchedule` layer remain to be implemented.)
- Automatic discovery in `Session.load` (milestone 2.9):
  - `Session.load(season="<NN_YYYY>")` downloads the portal `?season=` index,
    fuzzy-matches the event and session names, and downloads the Analysis,
    Classification and Weather CSVs automatically (latest hour for races).
  - `discovery.resolve_session_files` / `fetch_index`; `Series.keyword` to
    select the right series folder.
  - Offline tests for the resolution logic; a `network`-marked end-to-end
    integration test (self-skips when the portal is unreachable) plus a manual
    `integration` GitHub Actions workflow to run it on a networked runner.
- Race Classification parser (milestone 2.8):
  - `alkamel.classification.read_classification`/`to_results`: parse the race
    Classification CSV (`POSITION;NUMBER;TEAM;DRIVER_1..5;VEHICLE;CLASS;STATUS;
    LAPS;TOTAL_TIME;FL_TIME;...`) into `SessionResults`, handling the
    apostrophe time format (`5:44'41.101`) and deriving per-class positions and
    each car's crew/manufacturer. Tolerant of the wider practice/qualifying
    layouts (missing columns left empty).
  - `Session.load(results_source=...)` populates `results` from a Classification
    CSV (otherwise results are derived from the laps).
- Weather parser & file discovery (milestone 2.7), based on the **verified**
  real Al Kamel formats (captured via a one-off GitHub Actions probe, since the
  development sandbox cannot reach the portal):
  - `alkamel.weather.read_weather`/`to_weather`: parse the Weather CSV
    (`TIME_UTC_SECONDS;TIME_UTC_STR;AIR_TEMP;TRACK_TEMP;HUMIDITY;PRESSURE;
    WIND_SPEED;WIND_DIRECTION`) into FastF1-style `weather_data` (`Time`
    relative to the first sample; `Rainfall` not provided).
  - `alkamel.discovery`: parse a portal `?season=` page into structured
    `ResultFile` records (season/event/series/session/hour/kind + URL builder)
    by reading the embedded `Results/...CSV` paths.
  - `Session.load(weather_source=...)` populates `weather_data`.
  - Confirmed the Analysis CSV format (old & modern) and the Classification CSV
    headers (race `05_`, practice `03_`, qualifying `90_`) against real files.
- Plotting colour helpers (milestone 2.6):
  - `plotting.get_class_color` / `get_manufacturer_color` (pure functions
    returning hex colours, case-insensitive, with a default fallback) plus
    `list_classes`/`list_manufacturers` and `setup_mpl` (needs the `plot`
    extra). Colours are organised by class and manufacturer rather than driver.

[Unreleased]: https://github.com/RomainFl50/EndurancePy/compare/v0.9.1...HEAD
[0.9.1]: https://github.com/RomainFl50/EndurancePy/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/RomainFl50/EndurancePy/compare/v0.8.1...v0.9.0
[0.8.1]: https://github.com/RomainFl50/EndurancePy/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/RomainFl50/EndurancePy/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/RomainFl50/EndurancePy/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/RomainFl50/EndurancePy/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/RomainFl50/EndurancePy/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/RomainFl50/EndurancePy/compare/36c36a0...v0.4.0
[0.3.0]: https://github.com/RomainFl50/EndurancePy/compare/v0.2.0...36c36a0
[0.2.0]: https://github.com/RomainFl50/EndurancePy/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/RomainFl50/EndurancePy/releases/tag/v0.1.0
