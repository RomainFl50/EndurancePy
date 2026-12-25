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
  (`pip install endurancepy[plot]`); the core stays light.

---

## Where we are

**0.5.0 is published.** It loads calendars, sessions and whole seasons for WEC,
ELMS, Asian Le Mans Series and Le Mans Cup, and provides laps, results, weather,
track status, strategy tables, standings with year-specific points, and
interactive charts. Its figures were checked against official results.

What the source does not give shapes the plan below:

| Missing | Consequence |
|---|---|
| Grid, points and penalties in the classification files | Points are computed; the qualifying order stands in for the grid and is labelled as such |
| Tyre changes and compounds | No tyre-life model, only the pace trend within a stint |
| FIA driver categories in the timing files | Supplied by the caller, as in `driver_pace` |
| A public IMSA manifest | IMSA works from local CSV files only |

The order is: finish the race analysis, make it shareable, freeze the API, then
1.0.0. Live timing is a separate track that does not hold up 1.0.0.

---

## 0.6.0 — Race-craft, deeper

0.5.0 made pit stops, stints and green-flag laps reliable. This milestone builds
on them. In order of priority:

1. **Session dates** — fill `LapStartDate` from the session start and the time of
   day, including races that pass midnight. Expose the observed duration of
   sessions that are not races.
2. **Pit-stop cost** — time lost by a stop compared with the car's own green pace,
   in-lap and out-lap included. Stops under neutralisation are kept apart.
3. **Undercut / overcut** — compare pairs of cars of one class that stop within a
   few laps of each other: gap before, gap after, who gained. `PlacesGained`
   stays as the simple view.
4. **On-track intervals** — the gap between two cars when they cross the same
   line, whatever their lap count, next to today's gap at equal lap count.
   Precision is limited to the finish line and the three sectors.
5. **Drivers** — day and night pace, best and worst stint. Night hours are given
   by the caller, as in `add_day_night`.
6. **Charts** — stop durations on `plot_strategy`, undercuts on `plot_race_trace`.

Done when: a notebook tells the strategy of a 24-hour race and of a 6-hour race,
and a sample of its stops and intervals matches the official documents
(`docs/test_plan_0.6.0.md`).

## 0.7.0 — Season stories and sharing

Finish what 0.5.0 left open on seasons, and let people use the result without a
notebook.

- **Season trends** — form of a car, crew or manufacturer round by round;
  qualifying against race pace; qualifying order against finish.
- **Class comparison** — pace of each manufacturer within its class across
  rounds. It describes the gaps and does not attribute them to the Balance of
  Performance.
- **Entry metadata** — car model and tyre supplier, which the race classification
  already carries.
- **Championship chart** — `plot_standings_evolution`, points round by round.
- **Race report and CLI** — `endurancepy report 2024 WEC "Le Mans"` writes one
  HTML file that opens offline: strategy, race trace, gaps, pit stops, results.
  The CLI only wraps a `report(session)` function.
- **Exports** — CSV and Parquet for laps, results and strategy tables. Parquet
  keeps the types exactly; CSV comes with a reader that restores them.
- **Documentation site** — API reference, guides and gallery, built offline in CI.

Draft design for the report, exports and site:
[PR #26](https://github.com/RomainFl50/EndurancePy/pull/26). It predates 0.5.0 and
must be revised first.

Done when: the command above produces the report from a fresh install, exports
round-trip in the tests, and the site is online.

## 0.8.0 — Coverage and API freeze

No new theme. This is the release candidate for 1.0.0.

- **Coverage** — for each of the four series that load automatically, check a
  sample of races of every available season. Publish the result as a table, with
  known gaps. Every format quirk found becomes a synthetic fixture.
- **API review** — one pass over names, arguments and columns. Deprecate now what
  1.0.0 should not carry, including the `pdf` and `live` extras if nothing uses
  them by then.
- **Partial data** — every loader and table either returns a typed empty result or
  names the file and column at fault.
- **Performance** — set time and memory budgets for a full 24-hour race, report
  included, and test them.

Done when: the coverage table is published, and the public API is listed and
documented in full.

## 1.0.0 — Stable

0.8.x plus time in use. Semantic versioning then applies to the documented public
API: the `endurancepy` namespace, the data objects and their documented columns,
the `pick_*` filters, `plotting` and the CLI. `alkamel` internals and the cache
layout stay free to change.

Conditions:

- 0.8.x has been used over at least one race weekend without a corrective release;
- no known bug gives a wrong figure;
- the deprecation policy is written.

IMSA automatic loading and live timing are **not** conditions.

---

## Live timing — separate track

The protocol has not been verified, and access may be restricted. Start with a
short study, at any time after 0.6.0:

1. Is there a stream that is public, documented enough and allowed to be used,
   without login or bypassing a protection?
2. Can one session be recorded and replayed offline for the tests?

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
season form heatmap.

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

Decided and shipped in 0.3.0. Fields are large and races are long, so a chart of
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
