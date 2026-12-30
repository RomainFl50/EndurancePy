# EndurancePy roadmap

Where the project is heading. This is a direction, not a contract — items move,
merge or drop as we learn. For what has shipped, see [`CHANGELOG.md`](CHANGELOG.md).

Guiding principles:

- **FastF1-shaped, endurance-native.** Mirror FastF1's ergonomics where they fit,
  but model the *car/crew/class* (not the driver) — endurance has no per-driver
  telemetry and no per-driver colours.
- **pandas-first.** Data objects are `DataFrame`/`Series` subclasses; helpers
  return them (or `(fig, ax)`), so users can always compose.
- **Honest about the source.** We only expose what the Al Kamel archives actually
  contain; what we can't get cheaply is documented, not faked. (No car telemetry
  exists publicly for endurance — that is a permanent non-goal.)
- **Optional heavy deps.** Plotting/interactive backends live behind extras
  (`pip install "endurancepy[interactive,plot]"`); the core stays light.

---

## Where we are

**EndurancePy 0.9.1** loads calendars, sessions and whole seasons for WEC,
ELMS, Asian Le Mans Series and Le Mans Cup, and provides dated laps, results,
weather, track status, strategy and race-craft tables (pit stops and costs,
stints, on-track intervals, undercuts, day/night driver pace), qualifying orders,
entry metadata, season trends, standings with year-specific points, interactive
charts, a race report in one file (`endurancepy report`) and CSV and Parquet exports.
Samples of its figures were checked against official results,
pit-stop documents and the published 2024 WEC standings (see the
[README](README.md#status), [`docs/test_plan_0.6.0.md`](docs/test_plan_0.6.0.md),
[`docs/test_plan_0.7.0.md`](docs/test_plan_0.7.0.md) and
[`docs/test_plan_0.8.0.md`](docs/test_plan_0.8.0.md)).

What the source does not give shapes the plan below:

| Missing or partial | Consequence |
|---|---|
| Grid, points and penalty details in the classification CSV | Points are computed and `GridPosition` stays empty. Penalties already applied show in the final positions, without their reason |
| Flags in older files (sampled races before 2021 for ELMS and Le Mans Cup, 2022 for WEC) | Neutralised laps and stops cannot be identified there, and the tables must say so |
| Local slow zones | No separate finish-line flag has been confirmed for these. `SF` identifies a safety car in the WEC and ELMS races checked. |
| Tyre changes and compounds | No tyre-life model, only the pace trend within a stint |
| FIA driver categories in the lap files | `entry_metadata()` reads them from the practice and qualifying classifications that publish them. The caller supplies the others |
| A public IMSA manifest | No automatic discovery: IMSA files must be given explicitly |

Development continues in 0.x under the [stability guarantees](docs/stability.md)
introduced in 0.9.0. The next milestone is the [personalised race report](#0100--personalised-race-report).
There is no target date for 1.0.0. Moving to it will require a separate decision.

---

## 0.6.0 — Race-craft, deeper

0.5.0 made pit stops, stints and green-flag laps reliable. This milestone builds
on them. In order of priority:

1. **Session dates** — fill `LapStartDate` from the session date, the clock at the
   line and the lap time, including races that pass midnight. It has no time zone,
   and stays `NaT` for a local file unless a date is given. A loaded `Session`
   exposes its observed duration, kept apart from the scheduled one.
2. **On-track intervals** — a table with the time between two cars at the same
   timing line, and the number of laps between them. There are three lines per
   lap: the ends of sectors 1 and 2, and the finish. `battles()` and `plot_gap()`
   keep today's gap at equal lap count by default.
3. **Pit-stop cost** — an estimate: in-lap plus out-lap, minus two representative
   clean laps of the same car. Stops under a recorded neutralisation are kept
   apart; without flags that column is missing, not false. Incomplete visits get
   no estimate.
4. **Undercut / overcut** — pairs of cars of one class, on the same lap, that stop
   within a few laps of each other: gap before the first stop, gap after the
   second, who gained. It reports what happened, not why. `PlacesGained` stays as
   the simple view.
5. **Drivers** — day and night pace, best and worst stint. The caller can set the
   night hours, as in `add_day_night`.
6. **Charts** — stop durations on `plot_strategy`, undercuts on `plot_race_trace`.

Done when: a notebook tells the strategy of a 24-hour race and of a 6-hour race,
both with flags. A sample of stops matches the official pit-stop document, and
finish-line intervals match `GAP_PREVIOUS` for cars on the same lap. Lapped cars,
missing sectors and staggered stops are covered by synthetic tests
(`docs/test_plan_0.6.0.md`).

Status: shipped in 0.6.0. Verified with the [test plan](docs/test_plan_0.6.0.md)
and its [notebook](examples/test_plan_0_6_0.ipynb).

## 0.7.0 — Season stories

Finish what 0.5.0 left open on seasons.

1. **Qualifying order** — combine the qualifying and Hyperpole sessions of a round,
   often split by class, into one order per class. Missing or ambiguous sessions
   are reported. Double-header rounds are handled too. The next item needs this.
2. **Season trends** — form of a car, crew or manufacturer round by round;
   qualifying against race pace; qualifying order against finish.
3. **Entry metadata** — car model and tyre supplier, and driver categories where the
   practice and qualifying classifications give them. Values given by the caller
   take precedence.
4. **Class comparison** — pace of each manufacturer within its class across
   rounds. It describes the gaps and does not attribute them to the Balance of
   Performance.
5. **Championship chart** — `plot_standings_evolution`, the standings recomputed
   after each round, so that dropped scores are right and the last point equals
   `compute_standings`.

Done when: one notebook follows a title fight round by round, compares qualifying
and race pace for a class, and ends on the published standings
(`docs/test_plan_0.7.0.md`).

Status: shipped in 0.7.0. Verified on WEC 2024 with the
[test plan](docs/test_plan_0.7.0.md) and its
[notebook](examples/test_plan_0_7_0.ipynb).

## 0.8.0 — Sharing

Let people use the result without a notebook.

- **[Race report and CLI](docs/report.md)** — `endurancepy report 2024 WEC "Le Mans"` writes one
  HTML file that opens offline: strategy, race trace, gaps, pit stops, results.
  The CLI only wraps a `report(session)` function. The report holds charts and
  summary tables, not the full lap table, and credits the source.
  CI runs the installed command with and without the interactive extra.
- **[Exports](docs/exports.md)** — CSV and Parquet for session and
  fixed-schema analysis tables. Both formats have round-trip tests.
- **Documentation site** — API reference, guides and [gallery](docs/gallery.md), built offline
  in CI and published with each version.
- **Readable class charts** — `highlight` on the race trace, gap and strategy
  charts, for the report to draw one chart per class.

Done when: after `pip install "endurancepy[interactive]"` in a clean environment,
the command writes a report whose charts work without a network; without Plotly it
names the missing extra. Exports round-trip in the tests, and the site is online
(`docs/test_plan_0.8.0.md`).

Status: shipped in 0.8.0. Verified on real races, mainly Le Mans and Fuji 2024, with the
[test plan](docs/test_plan_0.8.0.md) and its [notebook](examples/test_plan_0_8_0.ipynb).

## 0.8.1 — Corrections

- **Track status in real order** — a red flag can stop the session clock. The timeline
  no longer repeats the periods around it (WEC Spa 2024).
- **Private addresses** — errors, warnings and logs never show the credentials or the
  query of a URL.

Positions, gaps and what depends on them have the same cause. They change the parsed
tables, so they are corrected together in 0.9.0.

Status: shipped in 0.8.1. The timeline was compared with 0.8.0 on 37 WEC and ELMS races:
only WEC Spa 2024 changes.

## 0.9.0 — Coverage and API freeze

This release established the [guaranteed public API](docs/api/guaranteed.md).

- **Stopped session clock** — lap positions, gaps, estimated results, battles and
  chart overlays now use the same ordering rule as track status. The gap chart and
  the report leave a break across a stoppage, and the report does not count the
  laps led when the order is doubtful.
- **Report without a proof** — the duration of a race whose laps stop early is
  unknown, and the count of its neutralisations is limited to the known laps.
- **Local files** — a given file only serves its own session and no longer takes the
  place of the real one in the cache.
- **Readable class charts** — the position and lap-time charts have `highlight` too.
- **Coverage** — `tools/check_coverage.py` loaded all 288 races across the four
  series. The [table](docs/coverage.md) shows which seasons have laps, classifications,
  flags, weather and driver categories. The checks led to fixes for first-hour
  classifications, misspelt files, laps without a class, rain and broken weather sensors.
- **API freeze** — the [guaranteed API](docs/api/guaranteed.md) and the
  [stability policy](docs/stability.md) apply from 0.9.0. The
  [migration guide](docs/migration.md) covers Python 3.11, the removed extras,
  module, argument and lap columns, and changes to local files and exports.
- **Partial data** — keep the usable rows, return a typed empty table when nothing
  can be computed, and name the file or field at fault where there is one.
- **Performance** — limits for Le Mans 2024, checked by `tools/check_performance.py`: 15 s
  to load without a download (2 to 5 s measured), 15 s for the report (3 to 8 s), 500 MB of
  memory (218 MB) and 10 MB for the file (6.2 MB).

The [test plan](docs/test_plan_0.9.0.md) and its
[notebook](examples/test_plan_0_9_0.ipynb) cover the changes on real races,
including Spa, Fuji and Le Mans 2024.

## 0.9.1 — Local files, examples and pandas compatibility

- [x] Protect private addresses in local readers' file errors.
- [x] Cover relative addresses with query parameters in existing directories.
- [x] Distinguish missing flags from a session without green laps in pace examples.
- [x] Explain how to read a revised classification and check season completeness.
- [x] Use the user cache and save example charts outside the checkout by default.
  Document how to keep reports private when using the CLI, which still writes
  to the current directory by default.
- [x] Count stints with PyArrow string storage on pandas 2.0.
- [x] Leave class positions missing when a classification has no class for a car.
- [x] Restore nullable text when reading Parquet exports and cached sessions
  with pandas string inference and older versions of PyArrow.

## 0.10.0 — Personalised race report

How did car 007 compare with car 7? A median based on three green laps can
tell a different story from one based on a whole stint. The aim is to let
readers check the lap range and the sample size behind each figure.

- [x] Check the public API against the latest release, starting with 0.9.1.
- [ ] Compare the default report with 0.9.1 when adding car selection.
- [ ] Let readers choose one or two car numbers in Python and at the command
  line. Keep leading zeros and the current report when no cars are selected.
- [ ] Highlight the selected cars without changing the field or class benchmarks.
  Use labels as well as colour.
- [ ] Show the crew and, for each stint, the first and last lap, the number
  of laps observed and how many count towards the median. Show the median
  even for a single eligible lap. The ten-clean-lap minimum still applies
  to the driver ranking. Explain missing flags and unavailable medians.
- [ ] Provide a beginner's guide, a fictional notebook example and a manual
  test plan. Check the report offline, on narrow screens, with a keyboard
  and in print.

Done when readers can find both 007 and 7 without relying on colour, verify
each stint's median from the example and reproduce the default report by
omitting the selection.

## Testing across race weekends

We aim to use EndurancePy throughout a season across several series. Compare
figures with official results, including revised classifications. Cover long
races, night running, rain, interruptions, qualifying and double-headers.
Track synthetic tests, archive checks, race-weekend use and reader feedback
separately. Keep race files and reports made from them out of Git and the site.
Investigate discrepancies against the source, reproduce confirmed calculation
errors with fictional data and fix them before building on the affected figures.

---

## Live timing — separate track

The protocol has not been verified, and access may be restricted. Start with a
short study, at any time after 0.6.0:

1. Is there a stream that is public, documented enough and allowed to be used,
   without login or bypassing a protection?
2. Can one session be recorded locally, outside Git, to check the protocol and
   write a synthetic replay for the offline tests?

If both answers are yes, ship an **experimental** client that fills the same
`Laps` columns, so that existing tables and charts work. Live charts and event
hooks (pit stop, lead change, neutralisation) come after. If not, record the
finding here and drop the item.

## Continuous

- Watch for format changes and new seasons; the network tests are the first alert.
- More verified points presets, each checked against a published final standing.
- Recheck whether IMSA advertises a public endpoint. Do not automate a login or
  bypass a protection.
- Class, team and manufacturer colours.

## Ideas, not scheduled

Static seaborn charts, animated position and gap charts, per-series palettes,
season form heatmap, traffic-adjusted pace once on-track intervals exist, and
the extra timing loops that some Le Mans files publish.

## Non-goals

- **Car telemetry / per-driver channels** — no public endurance source exists.
- **A track map** — no public GPS / positional source for these archives.
- **A tyre-life model** — tyre changes and compounds are not published, and fuel
  load hides the effect.
- **Replicating a championship's exact regulations** — EndurancePy stays a
  generic, configurable toolkit with presets, not a rules engine.
- **A hosted service** — the library writes files; it does not run servers.

---

## Appendix — plotting library evaluation

Decided in 0.3.0 and first published on PyPI in 0.5.0. Fields are large and races are long, so a chart of
the whole field needs zoom, hover and a legend that isolates a car or class.

| Library | Strengths | Trade-offs | Fit for EndurancePy |
|---|---|---|---|
| **Plotly** | Interactive by default (zoom/pan/hover, legend-toggle to isolate a car/class), notebook-native, standalone-HTML export, modern look | Heavier dep; large JSON for very long races (mitigated by `Scattergl`/WebGL) | **Primary/default backend** — the dense timelines (strategy, trace, gap, evolution) need it |
| **Seaborn** | Polished statistical charts (violin/box/KDE of pace) over matplotlib; great for print/PDF | Static; thin wrapper, so bespoke timelines still need raw matplotlib | **Static "pretty" path** — pace distributions & publication figures |
| **Matplotlib** | Total low-level control; what FastF1 uses; engine under seaborn | No interactivity; dated default style; weak timedelta axes (needs Timple) | The engine under seaborn / static fallback — not the user-facing default |
| **Bokeh** | Interactive, streaming/server, scales to large data | More verbose than Plotly; server model is overkill here | Later, only if a live/dashboard angle appears |
| **HoloViews + Datashader** | Renders millions of points, pixel-accurate, zoomable | Conceptual weight; another abstraction | Escalation only, if Plotly+WebGL hits a perf wall (full field × 24 h) |
| **Altair (Vega-Lite)** | Declarative grammar-of-graphics, faceting | Awkward for custom timelines (Gantt/trace); data-size limits | Not planned |
| **Timple** | matplotlib timedelta locators/formatters (by FastF1's author) | **matplotlib-only**; dormant (last release 0.1.6, May 2023) | Only on the seaborn/matplotlib path; otherwise superseded by our own formatter |

**Outcome:** Plotly is the default backend. Helpers return the native figure and
format durations with `format_timedelta`. Bokeh and HoloViews stay out unless a
real performance limit appears.
