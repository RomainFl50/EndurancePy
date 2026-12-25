# Plotting

EndurancePy's `plotting` module mirrors `fastf1.plotting`, adapted to endurance:
colours are keyed by **class / manufacturer / team** (not driver), and the
signature charts are **interactive** because a 50-car, 24-hour race is unreadable
as a static image.

Two backends, behind optional extras:

```bash
pip install "endurancepy[interactive]"   # plotly — the interactive charts
pip install "endurancepy[plot]"          # matplotlib — static styling helpers
```

Every chart helper takes a loaded `Session` **or** a `Laps` table (without
mutating it) and returns the native figure (a `plotly.graph_objects.Figure`), so
you can keep customising it (e.g. `fig.update_layout(template="plotly_dark")`)
and then `fig.show()` / `fig.write_html("out.html")`.

```python
import endurancepy as ep
from endurancepy import plotting

ep.Cache.enable_cache("./cache")
session = ep.get_session(2025, "WEC", "Spa", "Race")
session.load()
```

## Interactive charts (Plotly)

| Function | What it shows |
|---|---|
| `plot_strategy(session)` | Stint/strategy Gantt — one bar per stint per car; borders mark pit stops; driver changes marked. |
| `plot_pit_stops(session)` | A bubble per pit stop (x = in-lap, y = car, size = time in the pits). |
| `plot_lap_evolution(session)` | Lap time vs lap, one line per car (clock axis; switches to `H:MM:SS` when laps exceed one hour). |
| `plot_pace(session, kind="box"\|"violin")` | Lap-time distribution per class. |
| `plot_stint_pace(session, car=...)` | Lap time vs lap-in-stint — tyre/fuel degradation (pass `car` to isolate and distinguish each stint). |
| `plot_position_evolution(session, in_class=False)` | Position lap-by-lap (P1 on top). |
| `plot_gap(session, in_class=False)` | Gap to the (class) leader over the laps (leader on top). |
| `plot_race_trace(session)` | Cumulative delta to a constant reference pace. |
| `plot_fastest_laps(session)` | Each car's official best lap as a bar (delta to overall best); a car without one is left out. |
| `plot_driver_comparison(session, car, kind="box"\|"violin")` | Pace distribution per driver in a crew. |
| `plot_top_speeds(session)` | Top-speed (km/h) distribution per class. |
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

For publication / PDF figures and statistical plots:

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
