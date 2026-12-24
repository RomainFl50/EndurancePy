# Season standings

```python
import endurancepy as ep

season = ep.get_season(2024, "WEC")
season.load(laps=False)
print(season.standings(points="wec_2024", per_class=True))
```

This first view scores the race classifications as published. For the actual
LMGT3 trophy, see the [worked example](../examples/season_example.py) below.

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
  (overall mode uses `QualifyingPosition`). For pole only, the calculator
  falls back to `GridPositionInClass` or the best grid spot in each class,
  and to `GridPosition` overall. A grid can differ from qualifying. Absent
  data awards no bonus. The current race parser leaves grid and points empty.
- Filter guest entries and re-rank eligible finishers before scoring. Presets
  and legacy scales ignore missing or non-positive positions and common
  non-classified statuses for finish points, wins and countback. Pole points remain independent. Adjust eligibility, penalties and
  shortened races yourself. A round multiplier of 0.5 halves finish points.
  WEC and ELMS compare finishes, then the earliest best finish. Other
  presets use wins, then entrant identifier.
- `by` groups exact identifiers. A car retains its score across driver
  changes. A number change creates a new entry unless you supply a stable
  identifier column. `Crew` groups the entire string, including order.
  For driver standings, supply one row per eligible driver and car with
  a driver column. Multiple cars for one driver in a round contribute
  all their scores before discards. Filter to one if the rules require it.
  `Events` counts result rows. Missing grouping columns, missing classes
  in class mode and fractional positions raise `ValueError`.
- For custom rules try `ep.PointsScheme([10, 6, 4], fastest_lap_bonus=1,
  round_multipliers={"Final": 2}, drop=1)`. The fastest timed rows share
  the distinction and each earns the bonus. Multipliers affect finish points
  only. `R1`, `R2`, … show gross scores. Absences score zero. `Dropped`
  sums the lowest round totals before subtraction. Wins count every round.
- `use_source_points=True` requires complete finite numeric `Points` and skips
  finish and bonus calculations. Legacy names, lists and position mappings
  keep their existing output columns unless round names or source mode
  are requested.

## Check against the 2024 FIA Endurance Trophy for LMGT3 Teams

Run `python examples/season_example.py` and compare against the
[official final classification after Bahrain](https://files.alkamelcloud.com/wec/results/13_2024/08_BAHRAIN%20INTERNATIONAL%20CIRCUIT/575_FIA%20WEC/Final%20Championships/05_2024_FIA_Endurance_Trophy_LMGT3_Teams_After_Bahrain.pdf).
All eight races and the corresponding Hyperpole classifications were checked.
The example reproduced **all 18 totals and ranks**.

1. Race results alone gave car 92 135 points. Five additional entries at
   Le Mans affected the finishing order. For this season the opening LMGT3
   field matches the championship entry list. Filtering both classifications
   to that field and re-ranking under art. 15.3.3 gave car 92 137 points.
2. The eight poles supplied the remaining eight points across six cars.
   Car 92 earned two, reaching 139. Cars 91 and 55 followed on 105 and 97.
3. Cars 81 and 777 tied on 50 points. The former's second place beats the
   latter's third on countback. Sorting by car identifier alone reverses them.


## Cross-checks against published points

- The six-hour scale awards 25, 18, 15, 12, 10, 8, 6, 4, 2 and 1.
  Qatar and Bahrain award 38, 27, 23, 18, 15, 12, 9, 6, 3 and 2.
  For the [2025 LMGT3 final](https://files.alkamelcloud.com/wec/results/14_2025/08_BAHRAIN%20INTERNATIONAL%20CIRCUIT/635_FIA%20WEC/Final%20Championships/05_2025_FIA_Endurance_Trophy__for_LMGT3_Teams_After_Bahrain.pdf),
  the 2024 procedure with `wec_2025` and `Hyperpole 2 LMP2-LMGT3` at
  Le Mans reproduced all 18 ranks and totals, including car 92 on 123.
- The [2026 ELMS LMP2 final](https://files.alkamelcloud.com/elms/results/21_2026/06_AUTODROMO%20DO%20ALGARVE/683_European%20Le%20Mans%20Series/zz_Championships/2026_ELMS_LMP2_TEAMS_CHAMPIONSHIP_AFTER_PORTIMAO_FINAL.pdf)
  matched all 11 ranks and totals using six races and the class order from
  `Qualifying Practice - LMP2`. Cars 28 and 24 both earned 35 points.
  Car 28 finished second at Silverstone and ranks ninth ahead of car 24.
- These checks cover the published results. They do not establish the
  last tie-break for identical finishes, shortened-race rules or every
  eligibility condition. The regulation links above are references.
  Their full text and the IMSA scale were not independently verified
  in this archive check.
