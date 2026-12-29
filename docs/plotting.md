# Plotting

EndurancePy's `plotting` module mirrors `fastf1.plotting`, adapted to endurance:
colours are keyed by **class / manufacturer / team** (not driver), and the
signature charts are **interactive** because a 50-car, 24-hour race is unreadable
as a static image.

The [gallery](gallery.md) shows every interactive chart, drawn from an invented race.

Two backends, behind optional extras:

```bash
pip install "endurancepy[interactive]"   # plotly — the interactive charts
pip install "endurancepy[plot]"          # matplotlib — static styling helpers
```

Every chart helper takes a loaded `Session` **or** a `Laps` table (without
mutating it), except `plot_standings_evolution`, which takes a `Season` or a list
of results. All return the native figure (a `plotly.graph_objects.Figure`), so
you can keep customising it (e.g. `fig.update_layout(template="plotly_dark")`)
and then `fig.show()` / `fig.write_html("out.html")`.

```python
from pathlib import Path

import endurancepy as ep
from endurancepy import plotting

Path("endurancepy-cache").mkdir(exist_ok=True)
ep.Cache.enable_cache("endurancepy-cache")
session = ep.get_session(2025, "WEC", "Spa", "Race")
session.load()
```

## Interactive charts (Plotly)

| Function | What it shows |
|---|---|
| `plot_strategy(session, show_stop_durations=False, highlight=False)` | Stint/strategy Gantt — one bar per stint per car; borders mark pit stops; driver changes marked; the hover gives the duration of the stop that ended the stint. |
| `plot_pit_stops(session)` | A bubble per pit stop (x = in-lap, y = car, size = time in the pits). |
| `plot_lap_evolution(session, highlight=False)` | Lap time vs lap, one line per car (clock axis; switches to `H:MM:SS` when laps exceed one hour). |
| `plot_pace(session, kind="box"\|"violin")` | Lap-time distribution per class. |
| `plot_stint_pace(session, car=...)` | Lap time vs lap-in-stint — tyre/fuel degradation (pass `car` to isolate and distinguish each stint). |
| `plot_position_evolution(session, in_class=False, highlight=False)` | Position lap-by-lap (P1 on top). |
| `plot_gap(session, in_class=False, highlight=False)` | Gap to the overall or class leader at equal lap count, with the leader on top. A missing gap breaks the line. An isolated value appears as a point. |
| `plot_race_trace(session, undercuts=False, highlight=False)` | Cumulative delta to a constant reference pace, with undercuts and overcuts marked on request. |
| `plot_fastest_laps(session)` | Each car's official best lap as a bar (delta to overall best); a car without one is left out. |
| `plot_driver_comparison(session, car, kind="box"\|"violin")` | Pace distribution per driver in a crew. |
| `plot_top_speeds(session)` | Top-speed (km/h) distribution per class. |
| `plot_standings_evolution(season, metric="points"\|"position")` | Championship points or position after each round, one line per car, team or manufacturer. |
| `add_track_status(fig, session)` | Shade FCY, safety car, Code 60, yellow, red and chequered flags at the leader's finish-line crossings. Consecutive `SF` and `SC` laps share one orange “Safety car” band. |
| `add_day_night(fig, session)` | Shade the night-time lap windows (uses `Hour`, aligned to the leader's timeline) — for 24h races. |

```python
plotting.plot_strategy(session).show()

# Race trace with neutralisations and night windows shaded in
fig = plotting.plot_race_trace(session)
plotting.add_track_status(fig, session)
plotting.add_day_night(fig, session)
fig.write_html("race_trace.html")
```

### One class of a large field

Cars take the colour of their class, so 23 Hypercars look alike. Plot one class and
bring out a few cars with `highlight`:

```python
hypercars = session.laps.pick_classes("HYPERCAR")

fig = plotting.plot_race_trace(hypercars, highlight=True)  # the first five
plotting.add_track_status(fig, hypercars)  # the laps of the class, not the session
fig.show()

plotting.plot_gap(hypercars, in_class=True, highlight=3).show()  # the first three
plotting.plot_position_evolution(hypercars, in_class=True, highlight=3).show()
plotting.plot_lap_evolution(hypercars, highlight=3).show()
plotting.plot_strategy(hypercars, highlight=["7", "007"]).show()  # these two cars
```

Each highlighted car has its own colour, the same on the five charts for the same
laps and the same `highlight`. There are six colours: from the seventh car on, they
come back with another dash, or a pattern on the bars. After 24 cars, the whole style
repeats. On the charts with lines, the
other cars are grey and hidden: click one in the legend to show it, and the axis
adapts. The axis of the positions always has room for all of them. A double-click shows one car alone, and a second one shows every car. On the
strategy chart, the other cars stay in grey and the rows are in finishing order. A
highlighted car that a chart cannot draw is named above it.

For the chart of one class, pass the laps of that class to `add_track_status` and
`add_day_night` too, not the session: the bands are counted in the laps of the leader,
so on a slower class those of the session are drawn several laps too late.

- **Finishing order.** It comes from the published classification, when the session
  holds one. Cars that are not classified, such as a leader that retired, come last.
  Otherwise, it comes from the laps you pass: distance, then elapsed time. A plain
  `DataFrame` has no session, so its laps decide.
- **Reference of the trace.** A constant pace would lose hours behind the safety car
  and crush the gaps. With `highlight`, the reference takes the median time of the cars
  you pass from one lap to the next, plus the same amount on every lap so that it
  starts and finishes level with the best placed one.
- **Distance between two lines.** It is the difference between the recorded elapsed
  times. When the clock of a car stopped, that is not the gap on track: use
  [`track_intervals`](usage.md#on-track-intervals).
- **Undercuts and driver changes** are shown and hidden with their car. The title of the
  lap axis explains their symbols.
- **Several classes** count as one field, in overall order. If the laps hold a car
  number twice, in two classes, `highlight` raises `ValueError`: pass one class. It also
  does so when you name a car without laps. If there are no laps at all, the figure is
  empty.

### Stop durations on the strategy chart

```python
plotting.plot_strategy(session, show_stop_durations=True).show()
```

This writes the time in the pits (`PitTime`) at the end of the stint that the stop
closes, on taller rows. A label too wide for its bar is hidden rather than
squeezed: zoom in to see it. The hover always gives the exact time, or `N/A` when
the source has none.

### Undercuts on the race trace

```python
plotting.plot_race_trace(session, undercuts=True).show()

# Or choose the exchanges yourself
exchanges = ep.undercuts(session, max_gap="10s")
green = exchanges[exchanges["OrderChanged"] & exchanges["Neutralised"].eq(False)]
gt3 = session.laps.pick_classes("LMGT3")
plotting.plot_race_trace(gt3, undercuts=green).show()
```

`True` keeps the [exchanges](usage.md#undercuts-and-overcuts) where two adjacent
cars of a class swapped places. A triangle means that the first stopper gained
time (an undercut), a diamond that the second did (an overcut). Each mark is on
the line of the car that gained, on the lap after the second stop, where the gap
is measured again. The hover gives both in-laps, the gaps before and after, the
gain and whether a neutralisation was recorded.

Build the table from the full session, as above, before you plot one class: rivals
and flags come from every car. An exchange is skipped when the car that gained is
not plotted on that lap; its rival may be absent. A table with missing or invalid
values raises `ValueError`. The marks follow the plotted line, which uses the raw session clock. The
gaps in the hover also correct for time that this clock omits during a stoppage.

### Championship round by round

```python
season = ep.get_season(2024, "WEC")
season.load(laps=False)

plotting.plot_standings_evolution(
    season, points="wec_2024", per_class=True, top=5
).show()

# Manufacturers by position, from one results table per round
races = season.results()
hypercar = races[races["Class"] == "HYPERCAR"]
rounds = [race for _, race in hypercar.groupby("RoundNumber")]
plotting.plot_standings_evolution(
    rounds,
    points="wec_2024",
    by="Manufacturer",
    per_class=True,
    best_only=True,
    metric="position",
).show()
```

The scoring options are those of [`compute_standings`](standings.md#scoring), and
the [same eligibility rules](standings.md#scoring) apply: filter guest entries out
first. The standings are computed again after each round, never added up, so the
last point always equals the final `Points` or `Position`.

- **Late entrants.** A line starts at the first round that the entrant took part
  in, with both metrics: before it, the entrant is not in the standings. The rounds
  missed still count as zero scores. An entrant that stops racing keeps its points,
  and its line goes on to the last round.
- **Dropped scores.** `PointsScheme(drop=...)` applies from the first round. With
  `drop=1`, everyone has 0 points after round 1.
- **Rounds.** A `Season` uses its own event names and round numbers, and a race
  that is not loaded leaves a gap on the axis. For a list, pass `round_names` or
  include `EventName`.
- **`top=5`** keeps the first five of the final standings, of each class with
  `per_class=True`.
- **Several classes** share one axis. Click a class in the legend to hide it, or
  double-click to see it alone. For positions, plotting one class is clearer: a
  click then acts on a single entrant.
- **Colours** follow the manufacturer with `by="Manufacturer"`, the team with
  `by="TeamName"`, and the class otherwise. The dash and marker tell apart
  entrants that share a colour.

The hover gives the points, the score of the round, the position, the wins so far
and, with `drop`, the points dropped.

## Colours & styles

| Function | Returns |
|---|---|
| `get_class_color(name)` | Hex colour for a racing class (Hypercar / LMP2 / LMGT3 / GTP / GTD…). |
| `get_manufacturer_color(name)` | Hex colour for a manufacturer. |
| `get_team_color(name)` | Hex colour for a team (matched on a distinctive substring of the entrant). |
| `get_car_style(car, class)` | `{"color", "dash", "symbol"}` — class colour + a deterministic per-car dash/marker so cars sharing a class colour stay distinguishable. |

The registries `CLASS_COLORS` / `MANUFACTURER_COLORS` / `TEAM_COLORS` (and
`list_classes()` / `list_manufacturers()` / `list_teams()`) are public, chosen
for contrast on both light and dark themes and colour-blind distinction across
co-racing classes; unknown or missing names fall back to `DEFAULT_COLOR`.

## Static path (matplotlib / seaborn)

For publication / PDF figures and statistical plots. This example also needs seaborn
(`pip install seaborn`), which no extra installs:

```python
plotting.setup_mpl(theme="dark")  # or "light" (restores light rcParams)

import seaborn as sns

ax = sns.boxplot(...)  # y = LapTime.dt.total_seconds()
plotting.format_time_axis(ax, "y")  # ticks read M:SS.mmm (or H:MM:SS.mmm past 1h)
```

`laptime_formatter()` returns the underlying `matplotlib` tick formatter if you
want to apply it yourself. (FastF1 uses the external *Timple* package for the same
job; it is matplotlib-only and unrelated to the Plotly path.)

## Examples

Runnable scripts in [`examples/`](../examples): `plot_strategy.py` and
`plot_race_trace.py` write standalone interactive HTML; `plot_lap_evolution.py`
and `plot_pace_by_class.py` write static PNGs using matplotlib; the
[`quickstart.ipynb`](../examples/quickstart.ipynb) notebook has an interactive
plotting section. See also the [ROADMAP](../ROADMAP.md) for what's next.
