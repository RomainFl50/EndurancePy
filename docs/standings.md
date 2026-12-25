# Season standings

```python
import endurancepy as ep

season = ep.get_season(2024, "WEC")
season.load(laps=False)
print(season.standings(points="wec_2024", per_class=True))
```

This first view scores the race classifications as published. For the actual
LMGT3 trophy, see the [worked example](#checks) below.

## Loading

`get_season` discovers the calendar via `get_event_schedule`. Pass an explicit
`season=` for a superseason. Access restrictions and missing manifests propagate
as discovery errors. A scoring preset does not imply archive availability.

- `load()` reads races sequentially through the existing HTTP cache. It loads
  laps when available, writes the usual parsed lap cache and falls back to lap
  order when a classification is missing. Weather is omitted. Use
  `load(laps=False)` for classifications only.
- `load(sessions=("Race", "Qualifying"))` selects exact session labels,
  ignoring case. Check `event.get_sessions()` for split sessions. Missing
  sessions and empty or malformed classifications are logged and skipped. A repeat call retries unavailable sessions
  and retains loaded ones.
- `races()` maps original round numbers to loaded sessions. With lap data,
  pass `season.races().values()` to `ep.driver_pace`. `results("Race")`
  concatenates results with `RoundNumber` and `EventName`. `standings()`
  automatically supplies event names and preserves gaps in round numbers.
  If round 2 fails, only R1 and R3 enter a three-round calculation. The
  missing race does not consume a discard. For double-headers load the
  exact labels, e.g. `Race 1` and `Race 2`, and pass each race separately
  to `compute_standings`. The convenience methods select only `Race`.

## Scoring

The following full-distance presets are in `ep.POINTS_PRESETS`.

| Preset | Official sporting regulations | Scope |
| --- | --- | --- |
| `wec_2024`, `wec_2025` | FIA WEC [2024](https://www.fia.com/sites/default/files/2024_fia_world_endurance_championship_sporting_regulations_marked-v1.9.pdf) and [2025](https://api.fia.com/sites/default/files/2025_fia_world_endurance_championship_sporting_regulations_clean_v1.1.pdf), arts. 15.3 and 15.4.2 | Six-hour base, separate table for Qatar and Bahrain, double finish points at Le Mans, one point for pole. Count back finishes, then earliest best result. |
| `elms_2026` | [ELMS 2026 V2](https://storage.googleapis.com/doc-prod/2URVPfEJu1jCNtykAhLdeKde.pdf#page=102), arts. 15.3.1–2 | Top ten and one point for pole. Count back finishes on ties. |
| `imsa_2024` | [IMSA WeatherTech 2024](https://www.imsa.com/wp-content/uploads/sites/32/2024/09/16/2024-IMSA-SPORTING-REGULATIONS-and-SSR-IWSC-Blackline-091624.pdf), arts. 12.20 and 40.6 | Class finish points including 10 from P30 onward, plus 10% of the scale for qualifying. |

Pass one results frame per round in calendar order to `ep.compute_standings`.
Use `per_class=True` for class titles. Supply `round_names` or a single
`EventName` per frame for event-specific scales. WEC recognises Losail, Lusail, Qatar, 1812, Bahrain and Le Mans.
Lone Star Le Mans uses the six-hour scale. Unnamed and unmatched rounds
use the base table.

- Provide the eligible qualifying order in `QualifyingPositionInClass`
  (overall mode uses `QualifyingPosition`).
  [`qualifying_order`](qualifying.md#pole-and-qualifying-points) builds it from the
  sessions of a round. For pole only, the calculator
  falls back to `GridPositionInClass` or the best grid spot in each class,
  and to `GridPosition` overall. A grid can differ from qualifying. Absent
  data awards no bonus. The current race parser leaves grid and points empty.
- Filter guest entries and re-rank eligible finishers before scoring. Presets
  and legacy scales ignore missing or non-positive positions and common
  non-classified statuses for finish points, wins and countback. Pole points remain independent. Adjust eligibility, penalties and
  shortened races yourself. A round multiplier of 0.5 halves finish points.
  All presets compare finishes (wins, then second places, and so on), then the
  earliest best finish. Generic scales use wins, then entrant identifier.
- `by` groups exact identifiers. A car retains its score across driver
  changes. A number change creates a new entry unless you supply a stable
  identifier column. `Crew` groups the entire string, including order.
  For driver standings, supply one row per eligible driver and car with
  a driver column. Multiple cars for one driver in a round contribute
  all their scores before discards. Filter to one if the rules require it.
  `Events` counts result rows. Missing grouping columns, missing classes
  in class mode and fractional positions raise `ValueError`.
- **Manufacturers.** Every row of an entrant scores, so `by="Manufacturer"` adds
  up all its cars, with every preset. The rule of the FIA WEC manufacturers'
  title depends on the season. **In 2024**, art. 15.2.2 counts "the best placed car
  of that Manufacturer" in each round, among the cars entered for it. Pass
  `best_only=True` for that rule:

  ```python
  season.standings(points="wec_2024", by="Manufacturer", per_class=True, best_only=True)
  ```

  Say make A finishes first and make B second and third in a six-hour race. The
  default gives B 33 points to A's 25, and `best_only=True` gives A 25 to 18. Each bonus
  still counts once, whichever car earned it: art. 15.3.2 gives the pole point
  whatever the result of the race.

  **For 2025, keep the default**: the published totals are those of all the entered
  cars. The 2026 documents also show more points per round than one car can score.

  In every season, cars that are not entered for the title must be filtered out
  first, and the finishers ranked again. Do not rank the qualifying order again in
  2025: in the published totals, the pole of a private car gave its make no point.
- For custom rules try `ep.PointsScheme([10, 6, 4], fastest_lap_bonus=1,
  round_multipliers={"Final": 2}, drop=1)`. The fastest timed rows share
  the distinction and each earns the bonus. Multipliers affect finish points
  only. `R1`, `R2`, … show gross scores. Absences score zero. `Dropped`
  sums the lowest round totals before subtraction. Wins count every round.
- `use_source_points=True` requires complete finite numeric `Points` and skips
  finish and bonus calculations. Legacy names, lists and position mappings
  keep their existing output columns unless round names or source mode
  are requested.

## Round by round

`plotting.plot_standings_evolution(season, points="wec_2024", per_class=True)`
draws the points, or the position with `metric="position"`, after each round. It
takes the options above and computes the standings again for every round, so its
last point equals the table. See [Plotting](plotting.md#championship-round-by-round).

## Checks

The points of these presets were compared with the published ones.

| Championship | Compared with | Outcome |
| --- | --- | --- |
| WEC 2024 and 2025, LMGT3 teams | Final classification | Every rank and total |
| ELMS 2026, LMP2 teams | Final classification | Every rank and total |
| IMSA 2024 | Official points after Indianapolis | Race and qualifying scales, one tie |

[`season_example.py`](../examples/season_example.py) rebuilds the 2024 LMGT3 title:

1. **Filter and rank again.** Extra entries at Le Mans take places from the cars of the
   championship. Keep the championship entries in both the race and the Hyperpole
   classifications, then rank them again (art. 15.3.3).
2. **Add the poles.** `Hyperpole LMGT3`, or `Hyperpole` at Le Mans in 2024 and
   `Hyperpole 2 LMP2-LMGT3` in 2025, give the point for pole.
3. **Break ties by countback.** Sorting equal totals by car number can reverse them.

The checks do not establish the last tie-break for identical finishes, shortened-race
rules or every eligibility condition. The regulation links above are references. The WEC
2024 text was read in full. The WEC 2025 and IMSA ones were not read at source.
