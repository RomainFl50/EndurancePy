# Race report

`report` turns a loaded race into one HTML file: results, race story, gaps, strategy, pit
stops and pace, class by class, with interactive charts. It opens in any browser without
a network, on a phone too, and prints on paper. The [gallery](gallery.md) has an example,
on an invented race.

> **Read this before you share a report.** Its charts have one point per lap and per car.
> That is timing data of **Al Kamel Systems**, which warns against redistribution without
> its consent. Reports are for **personal and research use only**. The notice is at the
> top and at the bottom of each one.

```bash
pip install "endurancepy[interactive]"
```

## From the command line

Run these commands from a **private folder outside Git**. By default the
report goes in the current folder. Use `--output` to choose another location.

```bash
endurancepy report 2024 WEC "Le Mans"
```

Open `2024-WEC-Le-Mans-Race.html` in the current folder. The first run needs a
connection to load the race. Once written, the file works offline.

Use `endurancepy report YEAR SERIES EVENT [options]`. Quote names with spaces.
Choose WEC, ELMS, ASLMS or LMC and give an event name, folder or round number.
A folder name such as `02_IMOLA` must exist as written, in upper or lower case.
The session defaults to `Race`. If several names match, use one of the choices
printed by the command, for example `--session "Race 2"` for a double-header. For IMSA,
use [Python with local files](#from-python).

```bash
endurancepy report 2024 WEC "Le Mans" -o short.html --sections results,pace
endurancepy report 2019 WEC Spa --season 08_2018-2019 --cache ./cache --overwrite
```

| Option | Effect |
|---|---|
| `--session NAME` | Select a race by name. The default is `Race`. |
| `-o FILE`, `--output FILE` | Write an `.html` or `.htm` file in an existing folder. Both output and cache paths accept `~` for your home folder. |
| `--sections LIST` | Choose [section names](#what-is-in-it) separated by commas. You can also repeat the option. `--sections results --sections pace` gives the same page as `--sections "results, pace"`. The default is all six. |
| `--season ID` | Select a season explicitly, such as `08_2018-2019`. The season must include `YEAR`. |
| `--cache DIR` | Use an existing cache folder. Caching is on by default, using `ENDURANCEPY_CACHE` when set or `.cache/endurancepy` in your home folder. |
| `--overwrite` | Replace an existing report. Without this option the command stops before loading the race. |

The default name is `YEAR-SERIES-EVENT-SESSION.html`, using your input and the
uppercase series code. In event and session names, runs of spaces or punctuation
become hyphens, leading and trailing hyphens are removed and each part is limited
to 80 UTF-8 bytes. Accents and combining marks are kept. Use `-o` if two names
give the same file.

**Seasons that span two years.** By default, `YEAR` selects the season starting
in that year. With `--season`, give the year of the race to distinguish two visits
to a circuit. Check the event, season and date printed after loading. The report
title and heading use the year the race started when known. The default filename
keeps the year you typed.

**Cache.** A normal run can reuse a saved, parsed session. Passing `--season`
skips that lookup and asks the archive for the selected season, still using the
HTTP cache. HTTP responses expire after 12 hours, so a later run may need a
connection. The saved HTML file always opens offline.

The first line on standard output is the absolute file path. The next line gives
the data notice, including that EndurancePy is unofficial and has no affiliation
with Al Kamel Systems, the FIA, the ACO, IMSA or any championship. Progress,
warnings and errors go to standard error. The exit code is `0` for success, `1`
if the report could not be made or you interrupted it, and `2` for incorrect usage.

Use `endurancepy report --help` for options and `endurancepy --version` for the
installed version. If the command is outside your PATH, replace `endurancepy`
with `python -m endurancepy`.

## From Python

The file names below are relative to the current working directory. Start
Python in a private folder outside Git or pass absolute paths to `ep.report`.

```python
import endurancepy as ep

session = ep.get_session(2025, series="WEC", event="Spa", session="Race")
session.load()

ep.report(session, "spa.html")
ep.report(session, "spa-short.html", sections=["results", "pace"])
ep.report(session, "spa-stops.html", sections="stops")
```

The file name ends with `.html` or `.htm`. `sections` takes one name or a list.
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

Only races are covered, and the name of the session tells them. For your own files, you
choose it in `get_session`:

| Name | Report |
|---|---|
| `Race`, `R`, `Race 1`, `Race2`, `Road to Le Mans Race 1`, `Race (Final)`, `Race Results` | Yes |
| `Race (Provisional)`, `Race 1 Unofficial`, `Race 1 Hour 3`, `Race after 3 hours` | Yes, without a winner. `Interim`, `Intermediate` and `Partial` work the same way |
| `Pre-Race`, `Race 1 & Race 2`, `Race 1 Qualifying`, `Practice`, any other name | `ValueError` |

For a race of the archive, the name that the archive gives counts too. `Race` can find
`Pre-Race` alone, which is refused, or `Race (Provisional)`, which has no winner.

## What is in it

The header gives the date, the duration, the cars, the winner of each class, the
neutralisations and the weather. The race of a car stops at its first chequered flag:
its later laps are not in the report. Then come the sections, always in this order:

| Name | Content |
|---|---|
| `results` | Crew, laps, gap, best lap and status of every car, retirements included |
| `story` | All the classes on one chart, then the race of each class |
| `gaps` | Gap to the leader of the class, lap by lap |
| `strategy` | The stints of every car and its driver changes |
| `stops` | Number of stops and time in the pits per car, median cost of a green-flag stop per class |
| `pace` | Lap times of the classes, fastest laps, ten best drivers per class, laps led |

- On the `story` and `gaps` charts, the first five cars of a class are drawn. Choose
  another one in the legend to add it, with the mouse, a finger, or the keyboard (Tab,
  then Enter or Space). See
  [one class of a large field](plotting.md#one-class-of-a-large-field).
- On the `gaps` charts, the line breaks where the gap is unknown. This includes
  laps where the session clock stopped between the leader's crossing and the
  car's crossing. See [positions and gaps](usage.md#positions-and-gaps).
- On the `story` charts, a line shows the time of a car against an imaginary car on a
  steady pace. In a class, that car takes the median time of the class on every lap, and
  it starts and finishes level with the first car. With all the classes, it repeats the
  median lap of the field.
- A car that spent hours in the pits would squash the other lines of the chart of all
  the classes. The chart then starts without it, the text names it, and a button shows
  every car.
- The coloured bands are the neutralisations, by the flag shown as the first car of the
  chart completes each lap. A short one between two of its crossings has no band. The
  header counts those that any car saw, so it can give more. Durations are estimated from
  the crossings of the line.
- Night is from 20:00 to 06:00 local time, by the clock: it can still be daylight.
- Drivers are ranked by median lap, with at least 10 clean laps: no pit entry or exit,
  started and ended under green, without the opening lap. The table gives the number of
  these laps, and the day and night medians when the race has both.
- The best official lap of a driver is the best one that the officials marked. They mark
  the best lap of each car, so most drivers have a dash. So does everyone when the source
  has no such marks.
- The figures are those of [`pit_stops`, `pit_stop_cost`, `driver_summary` and
  `lead_changes`](usage.md), so you can compute them again yourself.

## What it does not know

The report says what is missing instead of filling it in.

| Missing | What the reader sees |
|---|---|
| Published classification, or one that names no car | "Order estimated from the laps", and no winner |
| Flags, or flag codes that are not known | "Neutralisations unknown", and why |
| Elapsed time, and the lap times that replace it | The flags that were recorded, without their number or duration |
| Real time of the laps, after the session clock stopped | The same, and "Unknown" for the duration. The time of day of the laps proves it, or their lap times |
| Proof of the order of the laps, after the session clock stopped | "Positions and gaps may be wrong around the stoppage", and no laps led |
| The end of the race, in the laps | "Unknown" for the duration, with the last known crossing if its time is certain. The neutralisations are given "up to the last known lap" |
| Elapsed time of some laps | Their number. If the time of day or the lap times do not replace it: "Number and duration unknown" for a neutralisation that they can change, "Unknown" for the duration of the race if one of them can be the last, and no leader for the laps that they can have led |
| A car in the classification that has laps | Its number, and "missing from the classification" |
| Names of the drivers | "Driver data unavailable" |
| Duration of the stops | The number of stops, and "duration unknown" |
| Class of a car in one of the two files | The class that the other file gives |
| Classes, in both files | One order and one set of charts for the whole field |
| Laps | The header and the results only |
| Weather, or the date | "Weather unknown", or "day unknown" |

A section without data is left out and named in the header. If nothing can be shown,
`report` raises `ValueError` and writes no file.

## When no winner is named

A finished race with a complete classification has its winners. When the data leaves a
doubt, the report names none and says why. For the whole race:

- there is no published classification, so the order is estimated;
- the classification is an earlier snapshot. The cars raced on after the lap **and** the
  time that it gives. A penalty changes only one of the two, and a result counted back
  when a red flag ends the race is expected, so neither counts as a snapshot. If the
  race went on after the red flag, even behind the safety car, nothing is counted back;
- the race started less than 3 days ago and no car has taken the chequered flag in the
  data. The `date` that you give, or the one of the archive, is enough to know it;
- the name of the session, typed or in the archive, says that the result is provisional or
  intermediate. So does the name of the classification file, such as
  `03_Classification_Provisional.CSV`.

For one class, or for a race without classes:

- no car is classified, or several cars share the first place;
- the first car has no number or no laps, or their number is missing and its time is not
  the one of a lap either;
- a place ahead of it is missing from the classification;
- a car that finished ahead of it, or level with it, has no known class;
- the race started less than 3 days ago and the first car of that class has not taken the
  chequered flag, while another class has finished;
- most cars of the class raced on after the lap and time of the classification, or one
  did and could have won;
- the first car and most of the others have later laps, and no elapsed times to tell why;
- a car that has laps is missing from the classification, and it was ahead of the first
  car or level with it. A missing car that was behind is only named.

The table of that class then shows the published overall places, without gaps: second
place is never promoted.

The report cannot see that a race is unfinished if both files stop at the same moment and
nothing gives the date. Load local files with a `date`.

## Size and speed

A file weighs about 5 MB, because it contains the chart library, plus the data of the
race. An invented 24-hour race with 62 cars and 21,000 laps gives a file of 6.6 MB in
a few seconds. The page opens in about a second, and the charts are drawn as you scroll.
