# Race report

`report` turns a loaded race into one HTML file: results, race story, gaps, strategy, pit
stops and pace, class by class, with interactive charts. It opens in any browser without
a network, on a phone too, and prints on paper.

> **Read this before you share a report.** Its charts have one point per lap and per car.
> That is timing data of **Al Kamel Systems**, which warns against redistribution without
> its consent. Reports are for **personal and research use only**. The notice is at the
> top and at the bottom of each one.

```bash
pip install "endurancepy[interactive]"
```

```python
import endurancepy as ep

session = ep.get_session(2025, series="WEC", event="Spa", session="Race")
session.load()

ep.report(session, "spa.html")
ep.report(session, "spa-short.html", sections=["results", "pace"])
```

`report` returns the path of the file. An existing file raises `FileExistsError` unless
you pass `overwrite=True`. A failed write leaves no partial file and keeps the old one.

Nothing is downloaded by `report`: it uses what the session holds. It therefore works
with local files, which is the only way for IMSA:

```python
session = ep.get_session(2025, series="IMSA", event="My race", session="Race")
session.load(
    source="analysis.csv",
    results_source="classification.csv",
    weather_source="weather.csv",
    date="2025-01-25",
)
ep.report(session, "my-race.html")
```

Only races are covered: `Race`, `Race 1`, `Race 2`… A practice or qualifying session
raises `ValueError`.

## What is in it

The header gives the date, the duration, the cars, the winner of each class, the
neutralisations and the weather. Then come the sections, always in this order:

| Name | Content |
|---|---|
| `results` | Crew, laps, gap, best lap and status of every car, retirements included |
| `story` | All the classes on one chart, then the race of each class |
| `gaps` | Gap to the leader of the class, lap by lap |
| `strategy` | The stints of every car and its driver changes |
| `stops` | Number of stops and time in the pits per car, median cost of a green-flag stop per class |
| `pace` | Lap times of the classes, fastest laps, ten best drivers per class, laps led |

- On the `story` and `gaps` charts, the first five cars of a class are drawn. Choose
  another one in the legend to add it. See
  [one class of a large field](plotting.md#one-class-of-a-large-field).
- Drivers are ranked by median lap, with at least 10 clean laps: no pit entry or exit,
  started and ended under green, without the opening lap. When the race has both, the
  table also gives the day and night medians (night is from 20:00 to 06:00).
- The figures are those of [`pit_stops`, `pit_stop_cost`, `driver_summary` and
  `lead_changes`](usage.md), so you can compute them again yourself.

## What it does not know

The report says what is missing instead of filling it in.

| Missing | What the reader sees |
|---|---|
| Published classification, or one that names no car | "Order estimated from the laps", and no winner |
| A classified car in a class, or the class of a car that finished ahead of it | No winner for that class |
| Flags | "Neutralisations unknown" |
| Duration of the stops | The number of stops, and "duration unknown" |
| Classes | One order and one set of charts for the whole field |
| Laps | The header and the results only |
| Weather, or the date | "Weather unknown", or "day unknown" |

A section without data is left out and named in the header. If nothing can be shown,
`report` raises `ValueError` and writes no file.

A race may also be unfinished. The report then announces no winner:

- when the race started less than 3 days ago and no car has taken the chequered flag in
  the data;
- when the classification stops well before the laps. It is then an intermediate one, and
  the order is estimated instead.

It cannot tell for a local file loaded without a `date`, if both files stop at the same
hour.

## Size and speed

A file weighs about 5 MB, because it contains the chart library, plus the data of the
race. An invented 24-hour race with 62 cars and 21,000 laps gives a file of 6.6 MB in
a few seconds. The page opens in about a second, and the charts are drawn as you scroll.
