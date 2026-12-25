# Usage guide

A quick tour of what EndurancePy can do today. The API mirrors
[FastF1](https://github.com/theOehrly/Fast-F1) with an added **series** axis.

There is **no car telemetry** for endurance racing (no public source).

## Install

See the [README](../README.md#install). The charts need the `interactive` extra
(Plotly), and the matplotlib styling needs the `plot` extra.

## Enable the cache

The cache stores downloads and parsed sessions, so a session is only fetched and
parsed once. It is strongly recommended (a 24h race is tens of thousands of laps).

```python
import endurancepy as ep

ep.Cache.enable_cache("./endurancepy-cache")  # directory must exist
```

## Load a session

```python
session = ep.get_session(2025, series="WEC", event="Spa", session="Race")
session.load()
```

`load()` finds the files on the public portal, downloads and parses them. Later
calls read the cache, and give the same laps, classification and weather.

Event names are those people use (`"COTA"`, `"Spa"`, `"6 Hours of Fuji"`), a round
number or a folder name. A name that matches nothing, or several things, raises
`SessionNotAvailableError` with the available choices. Browse a season with:

```python
schedule = ep.get_event_schedule(2025, "WEC")
event = schedule.get_event_by_name("Fuji")
event.get_sessions()  # name, start time, duration
event.get_session("Hyperpole LMGT3").load()
```

A season belongs to the year it starts in: `ep.get_event_schedule(2018, "WEC")` is
the 2018-2019 superseason. For its 2019 races, name the season:

```python
session = ep.get_session(2019, "WEC", "Le Mans", "Race")
session.load(season="08_2018-2019")
```

### A race in progress

A session that started less than 3 days ago is never kept parsed, so an
incomplete race cannot stay in the cache for good. Downloads are still reused for
12 hours. To read the very latest files before that:

```python
with ep.Cache.disabled():
    session.load()
```

Results corrected later than that (an appeal, for example) need
`ep.Cache.clear_cache(deep=True)`, which empties the cache.

### Local files

`load` also accepts files: a path, raw bytes, or an `http(s)` URL.

```python
session = ep.get_session(2024, series="WEC", event="Le Mans", session="Race")
session.load(
    source="23_Analysis_Race.CSV",
    results_source="05_Classification_Race.CSV",  # optional
    weather_source="26_Weather_Race.CSV",  # optional
)
```

Supported series: `WEC`, `ELMS`, `ASLMS` and `LMC`. `IMSA` has no public manifest,
so only its local files can be read.

## Work with laps

`Session.laps` is a `Laps` object — a pandas `DataFrame` with endurance-aware
helpers. Columns include `CarNumber`, `Driver`, `LapNumber`, `LapTime`,
`Sector1/2/3Time`, `Stint`, `PitInTime`/`PitOutTime`, `Class`, `Manufacturer`,
`Position`, `PositionInClass`, `LapAvgSpeed` (km/h), `SpeedST` (speed trap),
`TrackStatus`, `IsAccurate`, `IsPersonalBest`, …

```python
laps = session.laps

laps.pick_cars(["7", "8"])  # by car number
laps.pick_classes("HYPERCAR")  # by class
laps.pick_manufacturers("Toyota")  # by manufacturer
laps.pick_drivers("Kamui KOBAYASHI")  # by driver (name or number)
laps.pick_stints(2)  # by stint
laps.pick_wo_box()  # exclude in/out laps
laps.pick_accurate()  # only clean, green-flag laps
laps.pick_track_status("FCY")  # laps under full-course yellow

fastest = laps.pick_classes("HYPERCAR").pick_fastest()  # a single Lap, or None
```

`pick_fastest` returns the official best lap. Officials mark one per car, so a
selection without a marked lap, such as one stint, gives `None`. Use
`pick_fastest(only_by_time=True)` for the lowest time, which may be a deleted lap.

You can also parse a file directly, without a `Session`:

```python
laps = ep.read_analysis("path/to/23_Analysis_Race.CSV")
```

## Classification & track status

`Session.results` is the official classification. When none is published it is
estimated from the laps, without a `Status`: penalties and retirements are then
unknown. `Session.track_status` is derived from the laps.

```python
results = session.results  # one row per car/crew
results.pick_classes("LMGT3")  # filter to a class

session.cars  # car numbers in finishing order
session.get_car("7")  # a single CarResult

session.track_status  # green / FCY / SC / code 60 / red timeline
```

`SessionResults` columns include `Position`, `PositionInClass`,
`ClassifiedPosition`, `Laps`, `Time`, `BestLapTime`, `Class`, `Manufacturer`,
`TeamName`, and `Crew` (the car's drivers).

## Strategy and pace

```python
ep.pit_stops(session)  # one row per visit to the pits
ep.pit_stop_cost(session)  # estimated time lost per visit
ep.stint_summary(session)  # pace and degradation per stint
ep.driver_summary(session)  # pace and consistency per driver
ep.lead_changes(session)
ep.battles(session, within=1.0)  # seconds
ep.time_lost(session)  # per car, against its own pace
ep.driver_pace([session])  # one session per race
```

Pace figures use laps that started and ended under green, without the opening lap.
Pass `green_only=False` to `stint_summary` or `driver_summary` to include laps under
safety car or full-course yellow, which can dominate the figures.

### Cost of a pit stop

`PitTime` is the time spent in the pits, not the time lost. `pit_stop_cost`
estimates the loss: in-lap plus out-lap, minus two reference laps of the same car.

```python
costs = ep.pit_stop_cost(session, window=5)
green = costs[costs["Neutralised"].eq(False).fillna(False)]
green.groupby("Class")["Cost"].median()
```

- `Reference` is the median of the car's clean green laps within `window` laps of the
  visit (`ReferenceScope` is `"near"`). With fewer than 3 of them, it uses all those of
  the race (`"race"`), whatever the weather then. `ReferenceLaps` counts them.
- `Cost` covers everything that happened on the two laps: repairs, penalties, traffic
  and mistakes too. Prefer a median over several stops to a single figure.
- `Cost` is missing for an incomplete visit: retirement in the pits, unknown lap time,
  in-lap on lap 1, or two in-laps in a row. It is also missing when the race was
  stopped during the two laps (red flag, or a lap time that disagrees with the session
  clock). A long repair keeps its cost.
- The laps need `Time` and `TrackStatus` to recognise a stopped race (older seasons have
  no flags). Without them, a visit during a stoppage can keep a cost that contains all of
  it, and a valid visit after it can lose its own.
- `Neutralised` tells whether any car recorded a neutralisation during the two laps, so
  pass the whole field. It is missing, not false, when the source has no flags. Flags
  are only sampled at the finish line, so the start of a neutralisation can still read
  as green.

## Seasons, charts and data limits

- [Season loading and championship standings](standings.md)
- [Charts, colours and styles](plotting.md)
- [Availability of the public archives](alkamel-public-manifests.md)

There is no public source for telemetry (speed, throttle, GPS), and live timing is
not implemented.
