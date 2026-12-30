# Usage guide

A quick tour of what EndurancePy can do today. The API mirrors
[FastF1](https://github.com/theOehrly/Fast-F1) with an added **series** axis.

There is **no car telemetry** for endurance racing (no public source).

## Install

```bash
pip install "endurancepy[interactive,plot]"
```

The charts need the `interactive` extra (Plotly), and the matplotlib styling needs the
`plot` extra. Both are optional. Python 3.11 to 3.14.

(enable-the-cache)=
## Cache location

The cache reuses downloads and, for older races, parsed sessions. It is
especially useful for a 24-hour race with tens of thousands of laps.

Caching is on by default in `~/.cache/endurancepy`. To change the location,
set `ENDURANCEPY_CACHE` to an absolute path outside your checkout or pass
an existing private directory to `ep.Cache.enable_cache()`.

```python
import endurancepy as ep
```

## See the warnings

Missing or contradictory data is logged, and the log is silent by default. Turn it on
to see why a table is empty or incomplete:

```python
ep.set_log_level("WARNING")
```

## Load a session

```python
session = ep.get_session(2025, series="WEC", event="Spa", session="Race")
session.load()
```

`load()` finds the files on the public portal, downloads and parses them. Later
calls can reuse the tables already in memory or on disk.

Event names are those people use (`"COTA"`, `"Spa"`, `"6 Hours of Fuji"`), a round
number or a folder name. A folder name such as `"02_IMOLA"` is exact: it never stands
for another folder. A name that matches nothing, or several things, raises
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
weekend = ep.get_event(2019, "WEC", "Le Mans", season="08_2018-2019")
session = weekend.get_race()
session.load()
```

### A race in progress

An open session can keep its original results even after a correction. Parsed
sessions less than three days old are not saved to disk, but downloads can still
be reused for 12 hours. To check for a new publication, create a **new session**
with caching disabled. The event above remembers the season ID even though
this race took place in the second calendar year.

```python
with ep.Cache.disabled():
    fresh = weekend.get_race()
    fresh.load()

print(fresh.results[["Position", "CarNumber"]].head())
```

Use `fresh` for the new analysis. This one-off read leaves the open session
and its cached copy unchanged. During a race, results can still be estimated
from laps if no classification is available.

For a season, create a new calendar inside the same kind of block. An existing
season reuses successful rounds. Request only published classifications and
check the loaded rounds before calculating points.

```python
with ep.Cache.disabled():
    updated = ep.get_season(2018, "WEC", season="08_2018-2019")
    updated.load(laps=False)

loaded = updated.races()
scheduled = updated.schedule["RoundNumber"].dropna().astype(int)
missing = sorted(set(scheduled) - set(loaded))
print("Loaded rounds", sorted(loaded))
print("Rounds to check", missing)
```

Compare the loaded rounds with the **official calendar**. The archive only
lists events with published files. A round missing from the archive will
also be absent from `missing`. This example looks for sessions called `Race`
and skips unnumbered events in the comparison. Check for tests, double
headers and unreadable classifications. A loaded classification can be an
interim result during the race or change after an appeal.

For a double header, keep caching disabled while listing sessions with
`weekend.get_sessions()` and loading **both starts** separately with `load()`.
A saved session called `Race` can still point to the
first start if it was the only one listed when you loaded it. For numbered
races, select each one explicitly with `weekend.get_session("Race 1")` and
`weekend.get_session("Race 2")`. If both are called `Race`, loading that name
without the cache lists the two dated identifiers in the ambiguity error.
Pass each full identifier to `weekend.get_session(...)` and load the sessions
separately. A calendar round number alone cannot distinguish the two starts.

To reopen the earlier saved copy offline, use the **original cache directory**
and the event from the first example. If you switched directories, pass the
original path to `ep.Cache.enable_cache` before running this block. This can
show the **old** classification.
Without a saved parsed session, offline loading depends on the cached
downloads. It can fail if any are missing or have expired after 12 hours.

```python
was_offline = ep.Cache.is_offline()
ep.Cache.offline_mode(True)
try:
    saved = weekend.get_race()
    saved.load()
finally:
    ep.Cache.offline_mode(was_offline)
```

To keep a new copy as well, enable caching in a new, empty directory and load
a new session online. Alternatively, `ep.Cache.clear_cache(deep=True)` removes
**all** parsed sessions and downloads in the active cache before you reload.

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

These files only serve the session that loads them, and they are not kept in the parsed
cache. A new session with the same name finds the real one again, so give your files
to each new session:

```python
session.load()  # same session: still your files
again = ep.get_session(2024, series="WEC", event="Le Mans", session="Race")
again.load()  # the real race
```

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
laps.pick_drivers("Jane DOE")  # by driver (name or number)
laps.pick_stints(2)  # by stint
laps.pick_wo_box()  # exclude in/out laps
laps.pick_accurate()  # only clean, green-flag laps
laps.pick_track_status("FCY")  # laps under full-course yellow
laps.pick_track_status("SF,SC", how="any")  # either safety-car flag

fastest = laps.pick_classes("HYPERCAR").pick_fastest()  # a single Lap, or None
```

`pick_fastest` returns the official best lap. Officials mark one per car, so a
selection without a marked lap, such as one stint, gives `None`. Use
`pick_fastest(only_by_time=True)` for the lowest time, which may be a deleted lap.

You can also parse a file directly, without a `Session`:

```python
laps = ep.read_analysis("path/to/23_Analysis_Race.CSV")
```

### Positions and gaps

`Position` ranks the car as it crosses the line. `GapToLeader` measures the time
since the first car completed **that same lap**. The first car has a gap of
zero. `PositionInClass` and `GapToLeaderInClass` use only cars in the same class.

A red flag can stop the session clock. When the time of day establishes the
order of the crossings, positions follow that order, even without a session
date. A gap is missing (`NaT`) if the leader completed the lap before the stop
and the car completed it after the restart. The class gap can still be known
if both cars in that comparison crossed after the restart.

If the laps suggest a stoppage but cannot establish the order, EndurancePy
keeps the session clock order and logs a warning on load, including from the
cache. The tables, the charts and the report log it too when laps edited after the load
no longer establish the order. A stop that leaves no evidence in the laps can go undetected.

Estimated results, `battles`, the flag and night bands and the order of the
highlighted cars follow the same rule. If the stoppage is proven, two cars
that crossed the line on either side of it are not in a battle. Pass a session or
its laps rather than a plain `DataFrame`: some of the laps alone can lack the proof.

### Dates and duration

`LapStartDate` is the date and local time, without a time zone, at which each lap
started. The session itself has a start and a duration, taken from its laps:

```python
session = ep.get_session(2024, "WEC", "Spa", "Race")
session.load()
session.start  # a few seconds or minutes after the scheduled time
session.observed_duration  # longer than 6 hours: this race was stopped
session.laps["LapStartDate"]
```

`observed_duration` is the time on the wall clock from the start to the last
crossing of the line. It differs from the scheduled `Duration` of
`event.get_sessions()` when a race is stopped, as this one was. The session
clock (`laps["Time"]`) stood still meanwhile, and was even set back a little at the
restart, so `session.start + laps["Time"]` is not always a real time. Use
`LapStartDate`.

A local file does not contain its date, so `LapStartDate` and `start` are `NaT`
unless you give the day on which the session started:

```python
session.load(source="23_Analysis_Race.CSV", date="2024-05-11")
laps = ep.read_analysis("23_Analysis_Race.CSV", date="2024-05-11")
```

A start time to within 12 hours works too, for a session around midnight. A
`datetime` or `Timestamp` at 00:00 is refused, because it can mean the day or
midnight: pass its `.date()` for the day, or `"2024-06-15 00:00"` for midnight.

Files up to 2015 give the time of day to the minute, so their dates can be off by up
to a minute. A lap without a lap time, session time or time of day has no date.

## Classification & track status

`Session.results` is the official classification. When none is published it is
estimated from the laps, without a `Status`: penalties and retirements are then
unknown.

If a published classification omits a car's class, its overall position is
preserved but `PositionInClass` and `ClassifiedPositionInClass` are missing.
Older versions with pandas 2.x could show `-9223372036854775808` instead.
Loading a cached session corrects this in memory. To update an old export,
export the session again to a new file.

`Session.track_status` records the first finish-line crossing observed under
each new status. Both `SF` and `SC` mean `SafetyCar`. Switching between the two
codes keeps the same timeline row. Its `Message` retains the first crossing's
raw flag, and `laps["TrackStatus"]` retains the flag on each lap. The exact
time of a flag change can fall between crossings.

A red flag can stop the session clock, which then gives the same times again. Rows
still follow the real order of the crossings when the time of day of the laps proves it,
as in the published files that have flags. Otherwise they follow the session clock, and
a warning is logged if their order is doubtful.

`Time` is the session time, to find the lap in `session.laps`. After such a stoppage it
can decrease from one row to the next, so the difference between two rows is not always
a duration.

```python
results = session.results  # one row per car/crew
results.pick_classes("LMGT3")  # filter to a class

session.cars  # car numbers in finishing order
session.get_car("7")  # a single CarResult

session.track_status  # green / FCY / SC / code 60 / red timeline
```

`SessionResults` columns include `Position`, `PositionInClass`,
`ClassifiedPosition`, `Laps`, `Time`, `BestLapTime`, `Class`, `Manufacturer`,
`Vehicle`, `Tyres`, `TeamName` and `Crew` (the car's drivers). `Vehicle` is the
published model. `Tyres` preserves the supplier code from `TYRES` or `TIRES`
(for example, `M` or `G`). Neither field describes tyre changes or compounds.

### Entry metadata

Use `entry_metadata` for one meeting. With an event it downloads only the
classification CSVs, starting with the race, then practice, qualifying and
Hyperpole, newest first within each group. This lets a race with no driver
licences borrow them from a practice classification.

```python
event = ep.get_event(2024, "WEC", "Le Mans")
cars = ep.entry_metadata(event)
drivers = ep.entry_metadata(event, level="driver")

race = event.get_race()
race.load()
grades = drivers[["CarNumber", "Driver", "Category"]]
summary = ep.driver_summary(race).merge(
    grades, on=["CarNumber", "Driver"], how="left", validate="many_to_one"
)
categories = drivers.set_index("Driver")["Category"].to_dict()
pace = ep.driver_pace([race], categories=categories)
```

The car table has `CarNumber`, `Class`, `TeamName`, `Manufacturer`, `Vehicle`,
`Tyres` and `Crew`. At driver level, `Driver` and `Category` replace `Crew`.
The codes are `P` (Platinum), `G` (Gold), `S` (Silver) and `B` (Bronze).
Blank or unknown licences stay missing. A driver without a recorded lap can
still appear in the entry list.

To work offline, pass loaded sessions, their results, classification paths or
CSV bytes in order of preference. Plain results DataFrames need `CarNumber`
and use `Crew` for semicolon-separated driver names. Pass sessions or results
as separate arguments to preserve licence data that `pd.concat` can drop.
Each car keeps its first non-empty value for each field, including the crew
as a whole. Categories match by car number
and driver name, ignoring case, accents, hyphens and word order. A reserve
listed only in practice cannot displace a race driver.

```python
drivers = ep.entry_metadata(
    "race.csv",
    "practice.csv",
    level="driver",
    overrides={"007": {"Vehicle": "Acme GT", "Tyres": "M"}},
    categories={"Alex Example": "Gold"},
)
```

Overrides take precedence without modifying the inputs. Use exact car numbers
(`"007"` and `7` differ) and non-empty strings for `Class`, `TeamName`,
`Manufacturer`, `Vehicle` or `Tyres`. A category override applies to the named
driver and accepts a code or full label. Missing category values are ignored,
so you can reuse a mapping from a partially classified field. Unmatched car
numbers and driver names produce a log warning. Invalid mappings raise `ValueError`.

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

### On-track intervals

```python
traffic = ep.track_intervals(session, cars="7")  # keep all traffic ahead of #7
same_class = ep.track_intervals(session, in_class=True)
pair = ep.track_intervals(session, pair=("7", "8"))  # ignore intervening cars
pair[(pair["Line"] == "Finish") & (pair["LapDifference"] == 0)]
```

At S1, S2 and Finish, `CarAhead` is the previous car recorded at that line.
`Interval` measures the time between crossings. `LapDifference` is the lap
of `CarAhead` minus the following car's lap. If a car on lap 98 crosses just
before one on lap 100, the difference is −2. Missing crossings are skipped.
`PitCrossing` and `AheadPitCrossing` flag finish-line crossings in the pits.
The pair includes both directions, so filter for zero lap difference to
compare finishers on the same lap even when other cars crossed between them.
The intervals use recorded crossings and exclude any time adjustments in
the official classification.

`Time` keeps the original session timestamp for joining back to the laps.
The row order and `Interval` use a corrected clock, so an interval spanning
a stoppage includes the pause. For each car, when `LapTime` exceeds the
elapsed time between consecutive finishes by more than one second, the
table adds the difference to that lap's crossings and all later ones.
Lap 1 uses session time zero as its start. A missing lap or lap time at the
stoppage can hide the shift and leave later comparisons unreliable.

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

### Undercuts and overcuts

```python
exchanges = ep.undercuts(session, max_laps=3, max_gap="30s")
swaps = exchanges[exchanges["Adjacent"] & exchanges["OrderChanged"]]
```

By default, same-class rivals must be on the same lap, less than 30 seconds
apart before the first stop, and pit one to three laps apart. A stop can appear
against many rivals, once per rival. `Adjacent` selects pairs with no other
car of their class between them at the opening line at equal lap count.

Same-lap stops, incomplete windows and windows with another stop by either
car are excluded. At both the opening and closing lines, a pair is excluded
if one car has already completed the next lap when the other crosses.
When the earlier finisher's next crossing is missing, lapping cannot be
confirmed there and the exchange is kept.

If a car's `LapTime` exceeds the elapsed time between consecutive crossings
by more than one second, that difference is added back to its clock from
then on. Missing laps or lap times can hide a reset. Pairs are excluded
when the two crossings used for either gap straddle a shared clock reset.

`GapBefore` and `GapAfter` subtract `SecondCar`'s elapsed time from `FirstCar`'s
on laps `FirstLap - 1` and `SecondLap + 1`. A positive gap means the first
stopper trails. A change from +4 s to −2 s gives that car 6 s in `TimeGained`
and reverses the order. `GainedBy` is missing for an unchanged gap.

Traffic, stop length and neutralisations also affect the gap. `Neutralised`
marks a neutralisation recorded at the line by any car during the exchange.
It is false when only green or chequered flags were observed. Without flags
in the window, or with unknown codes and no confirmed neutralisation, it is
missing. Use the full session to include all observations and rivals.

`plotting.plot_race_trace(session, undercuts=True)` marks the adjacent swaps on
the [race trace](plotting.md#undercuts-on-the-race-trace). Pass it `exchanges`, or
any selection of its rows, to mark others.

### Driver day/night pace and stint extremes

For long races, two driver-level tables build on the same clean/green lap
selection:

```python
ep.day_night_pace(session)  # day vs night lap counts, medians and delta
ep.day_night_pace(session, night_start=21.0, night_end=5.5)  # custom night window
ep.best_worst_stints(session)  # best and worst eligible stints (default min_laps=5)
```

`day_night_pace` uses `Hour` — the clock time at the finish line, so each lap
belongs to the period in which it ends — with the same half-open
`[night_start % 24, night_end % 24)` convention as `plotting.add_day_night`
(wrapping across midnight). It leaves a period missing (`<NA>` / `NaT`) when a
driver has no counted laps in it. `best_worst_stints` drops stints with fewer
than `min_laps` counted laps (default `5`) and leaves `Worst*` missing when a
driver has only one eligible stint. Neither table corrects for weather or
traffic, so check `BestLaps` / `WorstLaps` (and `DayLaps` / `NightLaps`) when
interpreting the figures.

### Manufacturer pace within a class

```python
season = ep.get_season(2024, "WEC")
season.load()  # include race laps
rounds = ep.manufacturer_pace(season, classes=["HYPERCAR", "LMGT3"])
rounds[rounds["Class"] == "HYPERCAR"].pivot(
    index="Round", columns="Manufacturer", values="GapPct"
)
summary = ep.manufacturer_pace(season, classes="HYPERCAR", by_round=False)
```

Season labels (`R1`, `R2`, …) preserve the original round numbers. You can also
pass a mapping such as `{"Spa": spa, "Le Mans": le_mans}` or a sequence of
sessions, `Laps` or DataFrames with optional `round_names` in the same order.
Class and manufacturer names are matched without regard to case, accents or
surrounding spaces. Both views use the latest spelling in input order, so
`ENSO` and `Enso` share one column in the pivot. Laps missing a class,
manufacturer, car number, lap number or positive lap time are skipped.
Unloaded races and rounds with no eligible laps are skipped with a warning.
Nearly all the lap files until 2014 give no manufacturer, so those races are
skipped, and a season without any returns an empty table. `season_form` works there, because it uses the results.

Each car contributes its median lap time. `MedianLap` is the median of those
car medians, so a car that ran longer gets the same weight as a car that retired
early. Check `Cars` and `Laps` for the number of contributors and counted laps.
`BestLap` is the raw minimum among counted laps and can include a deleted time.

Lap 1 is always excluded. By default, laps must have no pit entry or exit and
both the previous and current crossing must be green. When a race records no
flags, the clean laps count and a warning is logged. With `green_only=False`,
neutralised laps count and a car with no clean laps uses all its timed laps
after lap 1. To compare the faster laps, pass e.g. `top_pct=20` to keep each
car's quickest fifth, rounded up, before computing the medians and counts.

`GapToFastest` measures the difference from the quickest manufacturer median in
that class and round. `GapPct` divides that gap by the reference time and
multiplies by 100. A one-second gap is 1% on a 100-second lap and 0.5% on a
200-second lap. With `by_round=False`, `MeanGapPct` weights each of the
manufacturer's counted `Rounds` equally. If a class has only one manufacturer
in a round, that round counts towards `Rounds` and contributes 0% to
`MeanGapPct`. `FastestRounds` counts all zero gaps, including ties and
uncontested rounds.

These are observed lap times. They cannot tell us how much of a gap came from
Balance of Performance, tyres, weather, traffic or strategy.

## Qualifying order

`qualifying_order` combines the qualifying and Hyperpole sessions of a round, often
split by class, into one order per class.

```python
event = ep.get_event(2024, "WEC", "Bahrain")
order = ep.qualifying_order(event)
order[order.QualifyingPositionInClass == 1]  # the poles
order.issues  # missing or contradictory sessions, () if none
```

A round with two races needs `race=1` or `race=2`. See the
[rules, the inputs and the checks](qualifying.md).

## Season trends

Follow a car through the loaded races, keeping the original calendar numbers.

```python
season = ep.get_season(2024, "WEC")
season.load()
cars = ep.season_form(season)
cars.loc[
    cars.CarNumber == "6",
    [
        "RoundNumber",
        "EventName",
        "FinishPositionInClass",
        "FinishChangeInClass",
        "RaceMedianLap",
        "ClassPaceGapPct",
    ],
]

makes = ep.season_form(season, by="Manufacturer")
crews = ep.season_form(season, by="Crew")
comparison = ep.qualifying_vs_race(season)  # downloads qualifying orders
comparison.loc[
    comparison.CarNumber == "7",
    [
        "EventName",
        "QualifyingPositionInClass",
        "FinishPositionInClass",
        "PlacesGainedInClass",
        "QualifyingBestLap",
        "RaceToQualifyingDelta",
        "RaceToQualifyingPct",
    ],
]
```

In `season_form`, a positive `FinishChangeInClass` means a better class finish
than in the previous calendar round. A missing round breaks the comparison.
Classes and manufacturers ignore case, accents and surrounding whitespace.
Crews also ignore driver order and word order within each driver's name.
The latest spelling is used throughout. Entries without the
requested name are omitted. `Cars` counts all entries in the group. The best
classified car supplies the finish and status. When none finishes, the first
entry supplies the status. Pace gives each timed car one vote, taking the
median of car medians, including cars that retired. `ClassPaceGap` measures
the difference to the fastest **car median** in that round and class.
`ClassPaceGapPct` expresses it as a percentage of that median.

`season_form(by="Manufacturer")` uses the results' `Manufacturer` column.
It can give a shorter name than the laps, such as `Aston` for `Aston Martin`.

In `qualifying_vs_race`, `PlacesGainedInClass` subtracts the class finish from
the qualifying place. The overall equivalent, `PlacesGained`, needs a published
overall qualifying position. Grid drops and penalties can change the starting
order. A missing qualifying position leaves the gain unknown. Retired and
other unclassified cars have no finish or gain, even with a numeric result
order. Results derived from laps alone cannot identify retirements.

Both tables use positive lap times and exclude pit entries and exits.
By default, laps must start and end under green, excluding lap one.
With no flags, all clean laps after lap one count.
`green_only=False` includes the opening lap and neutralisations and
falls back to timed laps for cars with no clean laps. `RaceBestLap` is the
minimum of the selected laps, which may include deleted times. Loading with
`laps=False` keeps the results and leaves race pace missing.

`RaceToQualifyingDelta` is `RaceMedianLap - QualifyingBestLap`, using the
time from [the qualifying order](qualifying.md). `RaceToQualifyingPct` divides
that gap by the qualifying time and multiplies by 100. For example, a car that
qualifies sixth in class and wins gains 5 places. A race median of 1:44 is
4 seconds (+4%) slower than a qualifying time of 1:40.
Weather, traffic, safety cars and strategy can all affect this comparison.

### Offline and double-header comparisons

Both functions also accept a sequence of loaded sessions or results tables
(numbered from one), or a mapping keyed by round number or event name.
Use numeric keys to preserve gaps and supply optional `round_names` in
increasing round order. A named mapping is numbered from one in insertion
order. A plain results table supplies finishes only.
For these inputs, pass one qualifying order per round, keyed the same way
or in the same order. Use `None` for a missing order. Supplying orders also
prevents downloads for a `Season`. Otherwise unavailable orders are logged
and their race rows kept.

```python
event = ep.get_event(2025, "ASLMS", "Sepang")
# race1 and race2 are loaded sessions from this event
orders = [ep.qualifying_order(event, race=i) for i in (1, 2)]
weekend = ep.qualifying_vs_race(
    [race1, race2], orders, round_names=["Race 1", "Race 2"]
)
```

## Seasons, charts and data limits

- [Season loading and championship standings](standings.md)
- [Charts, colours and styles](plotting.md)
- [Coverage by season](coverage.md): laps, flags, weather and driver categories
- [Availability of the public archives](alkamel-public-manifests.md)

There is no public source for telemetry (speed, throttle, GPS), and live timing is
not implemented.
