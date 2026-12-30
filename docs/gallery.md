# Gallery

> **Everything on this page is invented:** the race, the teams, the drivers and the
> results. A program made up a season of six-hour races to show the charts without
> publishing any real timing data. Any likeness to a real result is a coincidence.

Each chart is drawn by the code above it when this site is built. In that code, `session`
is the invented race. To draw the same charts for a real one, load it first:

```python
import endurancepy as ep
from endurancepy import plotting

session = ep.get_session(2024, "WEC", "Fuji", "Race")
session.load()
```

When using real data, run these examples from a **private folder outside Git**.
The chart and report examples save HTML files in the current folder.

End with `fig.show()` to open the chart, or `fig.write_html("chart.html")` to save it. Hover
over a chart to read the values, drag to zoom in, and double-click to zoom out. Click
a car or a class in the legend to hide it or bring it back. On this page, the charts take
the margins and the fonts of the [race report](report.md). The [plotting guide](plotting.md)
explains every option.

## A whole race in one file

The [race report](report.md) gathers the results, the main charts and the tables of a
race in one HTML file that opens without a network. This one covers the invented race:

```{example-report} example-report.html
ep.report(session, "example-report.html")
```

Its notice on the data of Al Kamel Systems is part of every report. This example holds no
such data: its footer and the name of its championship were changed to say so. The report
of a real race does hold some: read [the notice](report.md) before you share one. From a
terminal, one command loads a real race and writes its report:

```bash
endurancepy report 2024 WEC Fuji
```

## How did the race unfold?

**Race trace.** Each line is a car, against an imaginary one that takes the median time of
the class on every lap, adjusted to start and finish level with the winner. A line that
goes up gains time on it, and a line that goes down loses some, for example in the pits.
The distance between two lines is the gap between the cars. `highlight` gives the first
five their own colours, and the others are a click away in the legend. The bands show the
neutralisations and the night.

```{chart} Race trace of the Hypercars
hypercars = session.laps.pick_classes("HYPERCAR")

fig = plotting.plot_race_trace(hypercars, highlight=True)
plotting.add_track_status(fig, hypercars)
plotting.add_day_night(fig, hypercars)
```

**Positions.** The leader is at the top, and each step is a place won or lost. Many of them
come from pit stops, and are given back when the others stop. A few cars at a time are
easier to read than a whole class: `highlight` shows the first three here.

```{chart} The podium of a class, lap by lap
gt3 = session.laps.pick_classes("LMGT3")

fig = plotting.plot_position_evolution(gt3, in_class=True, highlight=3)
```

**Lap times.** Each line is a car. A single slow lap is often a pit stop. Several slow laps
in a row, for both cars at the same time of the race, suggest a neutralisation. Zoom in on
the base to compare the pace.

```{chart} Lap times of the two class winners
results = session.results
winners = results[results["PositionInClass"].eq(1)]["CarNumber"]

fig = plotting.plot_lap_evolution(session.laps.pick_cars(winners))
```

## How close was it?

**Gap to the leader.** The leader of the class is at 0, at the top. The lower a line, the
further behind the car. A sudden drop is often a stop, and the line climbs back when the
others stop in turn.

```{chart} Gap to the leader of the class
gt3 = session.laps.pick_classes("LMGT3")

fig = plotting.plot_gap(gt3, in_class=True, highlight=3)
plotting.add_track_status(fig, gt3)
```

**Undercuts.** Two rivals stopped a few laps apart, and their order changed between before
the first stop and after the second. A triangle marks a car that gained by stopping first,
a diamond one that gained by stopping second. The chart does not prove that the timing of
the stops was the cause: a slow stop or a neutralisation can do the same. Hover over a mark
to read both stops and the gaps. See
[undercuts on the race trace](plotting.md#undercuts-on-the-race-trace).

```{chart} Places that changed across the stops
exchanges = ep.undercuts(session)
swaps = exchanges[exchanges["OrderChanged"].eq(True)]

fig = plotting.plot_race_trace(
    session.laps.pick_classes("HYPERCAR"), highlight=True, undercuts=swaps
)
```

## Who stopped when?

**Stints.** Each row is a car and each bar a stint, so the borders are the pit stops. The
figure is the time in the pits, and a small triangle marks a change of driver. The cars
are in finishing order.

```{chart} Stints of the Hypercars
fig = plotting.plot_strategy(
    session.laps.pick_classes("HYPERCAR"), highlight=True, show_stop_durations=True
)
```

**Pit stops.** A bubble is a stop, and its size is the time in the pits. A large one can be
a repair, a penalty or anything else that took time: the chart does not tell. Bubbles in a
column are stops on the same lap number, which slower cars reach later in the race.

```{chart} Time in the pits, stop by stop
fig = plotting.plot_pit_stops(session)
```

## Who was fast?

**Pace of the classes.** The box holds the middle half of the laps, and its line is the
median. The points are unusual laps. Pit stops and neutralisations would squash the boxes:
`pick_quicklaps(1.25)` keeps the laps within 125% of the fastest one.

```{chart} Lap times by class
quick = session.laps.pick_quicklaps(1.25)

fig = plotting.plot_pace(quick)
```

**Best laps.** The bar is the gap to the fastest lap of the race. This only tells who was
quick once: the median tells who was quick all day.

```{chart} Best lap of each car
fig = plotting.plot_fastest_laps(session)
```

**Drivers of a crew.** The lower the box, the faster the driver, and the shorter it is, the
steadier. Conditions differ from one stint to the next, so a small gap says little.

```{chart} Pace of the winning crew, driver by driver
winner = session.results.pick_classes("HYPERCAR")["CarNumber"].iloc[0]
quick = session.laps.pick_quicklaps(1.25)

fig = plotting.plot_driver_comparison(quick, winner)
```

**Within a stint.** Each line is a stint, lap after lap, without the slow laps that
`pick_quicklaps` removes. A line that goes up is consistent with tyres that wear out, one
that goes down with a car that gets lighter. It proves neither: traffic, weather and the
driver count too.

```{chart} Lap times of the winner, stint by stint
winner = session.results.pick_classes("HYPERCAR")["CarNumber"].iloc[0]
quick = session.laps.pick_quicklaps(1.25)

fig = plotting.plot_stint_pace(quick, car=winner)
```

**Top speeds.** The highest speed of each lap, by class. Here, the figures are generated
like the rest. For a real race, they are those of the speed trap in the source.

```{chart} Top speed by class
fig = plotting.plot_top_speeds(session)
```

## How is the season going?

**Championship.** Each line is a manufacturer, and each point its total after a round.
Where two lines cross, one passed the other in the standings. `rounds` holds one table of
results per race. For a real season, load it and keep one class:

```python
season = ep.get_season(2024, "WEC")
season.load(laps=False)

results = season.results()
hypercars = results[results["Class"] == "HYPERCAR"]
rounds = [race for _, race in hypercars.groupby("RoundNumber")]
```

This scores every car. The official titles leave some out and count the pole: see
[season standings](standings.md#scoring). Below, `rounds` holds the five races of the
invented season, scored with the same call:

```{chart} Manufacturers' title in the Hypercar class
fig = plotting.plot_standings_evolution(
    rounds, points="wec_2024", by="Manufacturer", per_class=True, best_only=True
)

# Real manufacturers already have their colours. The invented ones need some.
colors = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#7A5C00", "#56B4E9"]
for line, color in zip(fig.data, colors):
    line.update(line_color=color, marker_color=color)
```
