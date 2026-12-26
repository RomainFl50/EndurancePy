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
such data, but the report of a real race does: read [the notice](report.md) before you
share one. From a terminal, one command loads a real race and writes its report:

```bash
endurancepy report 2024 WEC Fuji
```

## How did the race unfold?

**Race trace.** Each line is a car, against an imaginary car on a steady pace. A line that
goes up is gaining time, a drop is a stop, and the distance between two lines is the gap
between the cars. `highlight` gives the first five their own colours. The other cars are a
click away in the legend. The bands show the neutralisations and the night.

```{chart} Race trace of the Hypercars
hypercars = session.laps.pick_classes("HYPERCAR")

fig = plotting.plot_race_trace(hypercars, highlight=True)
plotting.add_track_status(fig, hypercars)
plotting.add_day_night(fig, hypercars)
```

**Positions.** The leader is at the top. A short dip is a pit stop, and a line that
ends early is a retirement. A few cars at a time are easier to read than a whole class.

```{chart} The podium of a class, lap by lap
podium = session.results.pick_classes("LMGT3")["CarNumber"].head(3)

fig = plotting.plot_position_evolution(session.laps.pick_cars(podium), in_class=True)
```

**Lap times.** Each line is a car. The tall peaks are pit stops, and a plateau shared by
all the cars is a neutralisation. Zoom in on the base to compare the pace.

```{chart} Lap times of the two class winners
results = session.results
winners = results[results["PositionInClass"].eq(1)]["CarNumber"]

fig = plotting.plot_lap_evolution(session.laps.pick_cars(winners))
```

## How close was it?

**Gap to the leader.** The leader of the class is at 0, at the top. The lower a line, the
further behind the car. A sudden drop is a stop, and the line climbs back when the others
stop in turn.

```{chart} Gap to the leader of the class
gt3 = session.laps.pick_classes("LMGT3")

fig = plotting.plot_gap(gt3, in_class=True, highlight=3)
plotting.add_track_status(fig, gt3)
```

**Undercuts.** A triangle marks a car that gained a place because it stopped before
its rival, a diamond one that gained it by stopping later. Hover over a mark to read the
two stops and the gaps before and after. See
[undercuts on the race trace](plotting.md#undercuts-on-the-race-trace).

```{chart} Places won in the pits
exchanges = ep.undercuts(session)
swaps = exchanges[exchanges["OrderChanged"].eq(True)]

fig = plotting.plot_race_trace(
    session.laps.pick_classes("HYPERCAR"), highlight=True, undercuts=swaps
)
```

## Who stopped when?

**Stints.** Each row is a car and each bar a stint, so the borders are the pit stops. The
figure is the time in the pits, and a small triangle marks a change of driver. The cars are in finishing order.

```{chart} Stints of the Hypercars
fig = plotting.plot_strategy(
    session.laps.pick_classes("HYPERCAR"), highlight=True, show_stop_durations=True
)
```

**Pit stops.** A bubble is a stop, and its size is the time in the pits. A large one is a
repair. Bubbles in a column show cars that stopped together, often behind the safety car.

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

**Within a stint.** Each line is a stint, from its first lap. A line that goes up shows tyres
that wear out, one that goes down a car that gets lighter as it burns its fuel.

```{chart} Lap times of the winner, stint by stint
winner = session.results.pick_classes("HYPERCAR")["CarNumber"].iloc[0]
quick = session.laps.pick_quicklaps(1.25)

fig = plotting.plot_stint_pace(quick, car=winner)
```

**Top speeds.** The speed-trap figures of each class, as published.

```{chart} Top speed by class
fig = plotting.plot_top_speeds(session)
```

## How is the season going?

**Championship.** Each line is a manufacturer, and each point its total after a round.
Where two lines cross, one passed the other in the standings. Here, `races` holds the five
races of the invented season. For a real one, pass a [`Season`](standings.md) instead of
the list. The package knows the colours of the real manufacturers. These do not exist, so
the code gives them some.

```{chart} Manufacturers' title in the Hypercar class
hypercars = [race.results.pick_classes("HYPERCAR") for race in races]

fig = plotting.plot_standings_evolution(hypercars, by="Manufacturer", best_only=True)
colors = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#7A5C00", "#56B4E9"]
for line, color in zip(fig.data, colors):
    line.update(line_color=color, marker_color=color)
```
