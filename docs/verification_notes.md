# Verification notes

For maintainers. This page is **not published** on the documentation site, because it
quotes real results. It keeps the evidence behind statements of the public guides.

## Figures behind the guides

- **Manufacturers' title, WEC 2025** ([standings](standings.md#scoring)): the published
  totals (Ferrari 245, Toyota 171) are those of all the entered cars. `best_only=True`
  gives 171 and 115. The pole of the private No. 83 at COTA gave no point to Ferrari.
- **Manufacturers' title, WEC 2024** (0.7.0): before the fix of `best_only=True`, Toyota,
  Porsche and Ferrari were one or two points short.
- **Pit stops** (0.5.0): WEC Monza 2026 has 240 stops instead of 475, which is the number
  of crossings in the pits.
- **Session dates** ([usage](usage.md#dates-and-duration)): WEC Spa 2024 starts at
  2024-05-11 13:01:04.011, scheduled at 13:00, and lasts 7:56:26.580 for a race of 6
  hours. It was stopped for almost two hours.
- **Qualifying against race** ([usage](usage.md#season-trends)): at Imola in 2024, car 7
  qualified sixth in class and won (+5). Its median of 1:34.073 was 3.663 seconds
  (+4.05%) slower than its qualifying time of 1:30.410.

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
  The WEC 2024 text was read in full, the WEC 2025 one was not available.
- IMSA 2024: the race scale from 350 down to 90 points and the qualifying scale
  match the [official points after Indianapolis](https://imsa.results.alkamelcloud.com/Results/24_2024/17_Tire%20Rack.com%20Battle%20On%20The%20Bricks/01_IMSA%20WeatherTech%20SportsCar%20Championship/00_Championship%20Points%20-%20Official.pdf).
  There Matt Campbell and Colton Herta share 706 points, one win and one third
  place, and the first to win ranks ahead, as with this preset. The regulation
  text itself was not read at source.
