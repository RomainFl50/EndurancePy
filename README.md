<h1 align="center">EndurancePy</h1>

<p align="center">
  <b>Access endurance racing timing & results data in Python — the way
  <a href="https://github.com/theOehrly/Fast-F1">FastF1</a> does it for Formula 1.</b>
</p>

<p align="center">
  <a href="#status"><img alt="Status" src="https://img.shields.io/badge/status-alpha-yellow"></a>
  <a href="https://github.com/RomainFl50/EndurancePy/blob/main/LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg"></a>
  <img alt="Python" src="https://img.shields.io/badge/python-3.11%2B-blue">
</p>

<p align="center">
  <a href="https://romainfl50.github.io/EndurancePy/"><b>Documentation</b></a> ·
  <a href="https://romainfl50.github.io/EndurancePy/gallery.html"><b>Gallery</b></a>
</p>

---

## What is EndurancePy?

**EndurancePy** is a Python package that aims to make endurance racing data as
easy to analyse as FastF1 made Formula 1 data. It loads and exposes **timing and
results data** — lap times, sector times, stints, pit stops, classifications,
positions (overall *and* per class), weather and flag/track status — as
convenient, **pandas-based** objects, primarily from the publicly available
**Al Kamel Systems** timing archives.

> **Inspired by [FastF1](https://github.com/theOehrly/Fast-F1).** EndurancePy
> deliberately mirrors FastF1's design and API surface (`get_session()`,
> `Session.load()`, `Session.laps`, `Session.results`, `pick_*` filters, an
> on-disk cache, a `plotting` helper module, …) so that anyone familiar with
> FastF1 feels at home. EndurancePy is an independent project and is **not**
> affiliated with FastF1, the FIA, the ACO, IMSA, Al Kamel Systems, or any
> championship.

## Target championships

| Series | Full name | Timing source |
|---|---|---|
| **WEC** | FIA World Endurance Championship | Al Kamel |
| **ELMS** | European Le Mans Series | Al Kamel |
| **AsLMS** | Asian Le Mans Series | Al Kamel |
| **LMC** | (Michelin) Le Mans Cup | Al Kamel |
| **IMSA** | IMSA SportsCar Championship | Al Kamel (`imsa.results.alkamelcloud.com`) |

> Good news for the implementation: **all of these series are timed by Al Kamel**,
> so a single parser can cover them all — only the base host and minor URL
> details differ.

## Status

> 🟡 **Alpha.** The package works end to end with the public
> archives: calendars, sessions, laps, results, weather, track status, strategy
> tables, season standings and charts. From 0.9.0, the
> [stability page](https://romainfl50.github.io/EndurancePy/stability.html) lists what no
> longer changes.

| Series | Automatic loading | Checked in December 2026 |
|---|---|---|
| WEC | yes | the 110 races from 2011 to 2026 |
| ELMS | yes | the 82 races from 2012 to 2026 |
| Asian Le Mans Series, Le Mans Cup | yes | the 27 races from 2022 and the 69 from 2017 |
| IMSA | **no** | its portal has no public manifest. Local CSV files can be parsed |

The [coverage page](https://romainfl50.github.io/EndurancePy/coverage.html) says what each
season has: laps, classification, flags, weather and driver categories.

The first goal is explicit: **offer the same content as FastF1 wherever the
underlying data exists.** Two structural limitations are known up front:
endurance racing has **no public car telemetry** (no speed/RPM/gear/throttle/
brake/GPS streams) and **no normalised historical database** equivalent to
Ergast — everything else (calendars, sessions, classifications, laps/sectors/
stints/pit data, weather, flags) is within reach from the public timing
archives.

## Install

```bash
pip install "endurancepy[interactive,plot]"
```

Use 0.5.0 or later: older versions can no longer find the archives.

`interactive` (Plotly charts) and `plot` (matplotlib styling) are optional.

Python 3.11 to 3.14. If you use 0.8, read the
[migration guide](https://romainfl50.github.io/EndurancePy/migration.html) before upgrading.
To work on the package itself, see
[CONTRIBUTING.md](https://github.com/RomainFl50/EndurancePy/blob/main/CONTRIBUTING.md).

## Usage

The API mirrors FastF1, with an added **series** axis (several championships
coexist). `load()` finds and downloads the public files; the cache keeps them.

```python
import endurancepy as ep

session = ep.get_session(2025, series="WEC", event="Spa", session="Race")
session.load()  # or load(source="23_Analysis_Race.CSV") for a local file

# Classification (per car / per class)
session.results
session.results.pick_classes("HYPERCAR")
session.cars  # car numbers in finishing order

# Laps
laps = session.laps
laps.pick_cars(["7", "8"])
laps.pick_classes("LMGT3")
fastest = laps.pick_fastest()

# Strategy
ep.pit_stops(session)
ep.stint_summary(session)

# Side data
session.weather_data
session.track_status  # green / FCY / SC / code 60 / red
```

Use [`export` and `read_export`](https://romainfl50.github.io/EndurancePy/exports.html) to save and reload session
and analysis tables locally as CSV or Parquet for personal and research use.

Run the following examples from a **private folder outside Git**. They save
reports in the current folder.

`ep.report(session, "race.html")` writes a [race report](https://romainfl50.github.io/EndurancePy/report.html): results, race
story, gaps, strategy, stops and pace in one file that opens without a network. It
contains Al Kamel's timing data, so keep it for personal and research use.

You can also [write the report from a terminal](https://romainfl50.github.io/EndurancePy/report.html#from-the-command-line).
Open `2024-WEC-Le-Mans-Race.html` in the current folder. Do not redistribute
the report without Al Kamel Systems' consent.

```bash
pip install "endurancepy[interactive]"
endurancepy report 2024 WEC "Le Mans"
endurancepy report 2024 WEC "Le Mans" --sections results,pace -o short.html
```

For a double-header, add `--session "Race 2"` to select the second race.
The command prints the matched event and date so you can check the race.

See the **[documentation site](https://romainfl50.github.io/EndurancePy/)**, with its
**[gallery](https://romainfl50.github.io/EndurancePy/gallery.html)** of interactive charts,
and runnable **[examples/](https://github.com/RomainFl50/EndurancePy/tree/main/examples/)** (scripts + a Jupyter notebook) for more.

### Ask an agent

With [Claude Code](https://claude.com/claude-code), the
[`race-analyst`](https://github.com/RomainFl50/EndurancePy/blob/main/.claude/agents/race-analyst.md) agent writes and runs this code for
you. It is available when you open this repository. Elsewhere, copy the file into
`.claude/agents/` of your project, or `~/.claude/agents/` for all of them, then ask:

```bash
claude --agent race-analyst "Who won the 2025 WEC race at Spa in LMGT3, and why?"
```

## Roadmap

Available today:

- [x] Al Kamel client, discovery through the public manifests, two-stage cache
- [x] Calendars (`get_event_schedule`, `list_seasons`) and event sessions
- [x] `Laps` with `pick_*` filters, `SessionResults`, weather, track status
- [x] Strategy and race-craft: pit stops and costs, stints, on-track intervals,
  undercuts, day/night driver pace, lead changes, battles, time lost
- [x] Session dates (`LapStartDate`, `Session.start`, `Session.observed_duration`)
- [x] Interactive charts with stop durations, undercut markers, neutralisation
  and night overlays
- [x] [Season loading and standings](https://romainfl50.github.io/EndurancePy/standings.html) with year-specific points,
  and a chart of the championship round by round
- [x] [Qualifying orders](https://romainfl50.github.io/EndurancePy/qualifying.html), entry metadata (car, tyres, driver
  categories) and [season trends](https://romainfl50.github.io/EndurancePy/usage.html#season-trends)
- [x] [Race report](https://romainfl50.github.io/EndurancePy/report.html), in Python or from a terminal, and
  [CSV and Parquet exports](https://romainfl50.github.io/EndurancePy/exports.html)
- [x] [Documentation site](https://romainfl50.github.io/EndurancePy/) with a gallery
- [x] [Coverage by season](https://romainfl50.github.io/EndurancePy/coverage.html) and
  the [guaranteed API](https://romainfl50.github.io/EndurancePy/api/guaranteed.html)
- [x] Tests, typing, packaging and PyPI releases

Planned for 0.10.0:

- [ ] Choose one or two cars in Python or at the command line and follow them
  through the offline race report.
- [ ] See each selected crew and how many laps count towards each stint's pace.

Development continues in 0.x. We aim to test the library over a full season
across several series. There is no target date for 1.0.0.

See **[ROADMAP.md](https://github.com/RomainFl50/EndurancePy/blob/main/ROADMAP.md)** for the detailed plan and the plotting library
evaluation.

## How it relates to FastF1

| FastF1 | EndurancePy | Notes |
|---|---|---|
| `fastf1.get_session()` | `ep.get_session(..., series=...)` | + series axis |
| `Session.load()` | `Session.load()` | downloads & parses Al Kamel files |
| `Session.laps` (`Laps`) | `Session.laps` (`Laps`) | + `Class`, `CarNumber`, `Manufacturer`, `PositionInClass` |
| `Session.results` (`SessionResults`) | `Session.results` | per car/crew & per class |
| `Lap.get_telemetry()` (`Telemetry`) | — | **no public endurance telemetry** |
| `fastf1.Cache` | `ep.Cache` | on-disk cache (essential for 24h races) |
| `fastf1.plotting` | `endurancepy.plotting` | colours by class/team/manufacturer |
| `fastf1.ergast` | `ep.get_season` / `ep.compute_standings` | rebuilt from results |

## Contributing

EndurancePy is an open, community project and contributions are welcome —
whether it's code, documentation, test data, or simply reporting which series /
seasons you'd like to see supported.

Please read **[CONTRIBUTING.md](https://github.com/RomainFl50/EndurancePy/blob/main/CONTRIBUTING.md)** to get started, and note that
all participation is governed by our
**[Code of Conduct](https://github.com/RomainFl50/EndurancePy/blob/main/CODE_OF_CONDUCT.md)**.

A good first step is to open an issue describing what you'd like to work on.

## Data sources & legal note

EndurancePy is built around **publicly published** endurance timing archives
(Al Kamel Systems results portals; official championship sites such as
`fiawec.com`, `imsa.com`). It is an **unofficial, community project** for
analysis and research purposes.

- All championship names, logos and data remain the property of their respective
  owners (FIA, ACO, IMSA, the championships, and Al Kamel Systems).
- **Al Kamel Systems explicitly asserts ownership of its timing data** and warns
  against redistribution without consent. EndurancePy is therefore designed to
  **download and parse data for personal/research use only** — it does **not**
  bundle, ship, or republish any raw timing archives. Please do the same.
- Always respect the terms of service and `robots.txt` of any site you fetch
  from, and be considerate with request rates (the built-in cache exists partly
  for this reason).
- This project is **not** affiliated with, endorsed by, or associated with any of
  the above organisations.

## License

[MIT](https://github.com/RomainFl50/EndurancePy/blob/main/LICENSE) © 2026 Romain Flambard and the EndurancePy contributors —
the same permissive license as FastF1.

## Acknowledgements

- **[FastF1](https://github.com/theOehrly/Fast-F1)** by theOehrly & contributors,
  the inspiration and design reference for this project.
- **Al Kamel Systems**, whose public timing archives make endurance data
  analysis possible.
