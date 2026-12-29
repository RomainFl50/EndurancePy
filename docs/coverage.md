# Coverage

What the public archives hold for each season, and what EndurancePy reads from them.
All the 288 races that it finds were loaded on 29 December 2026 with the code of 0.9.0:
110 WEC, 82 ELMS, 27 Asian Le Mans Series (ASLMS) and 69 Le Mans Cup (LMC) races. Every one of them
loads, and the strategy tables, the driver tables and the race report run on it.

The table says what is **available**. It does not hold any result.

- **yes**: the data is there. A few isolated values can still be missing, such as the
  sector time of 1 lap in 100, or the best lap of a car that stopped early.
- **partial**: some of it is missing at the source. The rest can be used.
- **absent**: the source does not give it.

A number in brackets counts races: `yes (3), partial (5)` means three complete races and
five partial ones. A race still in progress, or a season under way, can change.

| Series | Season | Races | Laps | Classification | Flags | Weather | Rain measured | Driver categories |
|---|---|---|---|---|---|---|---|---|
| WEC | 2011 | 1 | partial | yes | absent | absent | absent | absent |
| WEC | 2012 | 8 | partial | yes | absent | yes (7), absent (1) | absent | absent |
| WEC | 2013 | 8 | partial | yes | absent | yes | absent | absent |
| WEC | 2014 | 8 | yes (3), partial (5) | yes | absent | yes (6), partial (2) | absent | absent |
| WEC | 2015 | 8 | yes (7), partial (1) | yes | absent | yes (6), partial (1), absent (1) | absent | absent |
| WEC | 2016 | 9 | yes | yes | absent | yes (8), partial (1) | absent | absent |
| WEC | 2017 | 9 | yes (8), partial (1) | yes | absent | yes | absent | absent |
| WEC | 2018-2019 | 8 | yes | yes | absent | yes | absent | absent |
| WEC | 2019-2020 | 8 | yes | yes | absent | yes (7), partial (1) | yes (3), absent (5) | absent |
| WEC | 2021 | 6 | yes | yes | absent | yes | yes (1), absent (5) | absent |
| WEC | 2022 | 6 | yes | yes | yes | yes | yes (1), absent (5) | absent |
| WEC | 2023 | 7 | yes | yes | yes | yes | absent | absent |
| WEC | 2024 | 8 | yes | yes | yes | yes | yes (2), absent (6) | yes (1), absent (7) |
| WEC | 2025 | 8 | yes | yes | yes | yes | yes (1), absent (7) | absent |
| WEC | 2026 | 8 | yes | yes | yes | yes | absent | absent |
| ELMS | 2012 | 2 | partial | yes | absent | absent | absent | absent |
| ELMS | 2013 | 5 | partial | yes | absent | absent | absent | absent |
| ELMS | 2014 | 5 | partial | yes | absent | absent | absent | absent |
| ELMS | 2015 | 5 | yes | yes | absent | absent | absent | absent |
| ELMS | 2016 | 6 | yes (5), partial (1) | yes | absent | yes (4), absent (2) | absent | absent |
| ELMS | 2017 | 6 | yes | yes | absent | yes (5), partial (1) | absent | absent |
| ELMS | 2018 | 6 | yes | yes | absent | yes | absent | absent |
| ELMS | 2019 | 6 | yes | yes | absent | yes (4), partial (2) | yes (1), absent (5) | absent |
| ELMS | 2020 | 5 | yes | yes | absent | yes | absent | absent |
| ELMS | 2021 | 6 | yes | yes | yes (2), absent (4) | yes | absent | absent |
| ELMS | 2022 | 6 | yes | yes | yes | yes (5), partial (1) | absent | absent |
| ELMS | 2023 | 6 | yes | yes | yes | yes | absent | absent |
| ELMS | 2024 | 6 | yes | yes | yes | yes | absent | absent |
| ELMS | 2025 | 6 | yes | yes | yes | yes | absent | absent |
| ELMS | 2026 | 6 | yes | yes | yes | yes | absent | absent |
| ASLMS | 2022 | 4 | yes | yes | yes | absent | absent | yes (1), absent (3) |
| ASLMS | 2023 | 4 | yes | yes | yes | absent | absent | absent |
| ASLMS | 2023-2024 | 5 | yes | yes | yes | absent | absent | absent |
| ASLMS | 2024-2025 | 6 | yes | yes | yes | yes | absent | absent |
| ASLMS | 2025-2026 | 6 | yes | yes | yes | yes | absent | absent |
| ASLMS | 2026-2027 | 2 | yes | yes | yes | yes | absent | yes |
| LMC | 2017 | 7 | yes (6), partial (1) | yes | absent | yes | absent | absent |
| LMC | 2018 | 7 | yes | yes | absent | yes | absent | absent |
| LMC | 2019 | 7 | yes | yes | absent | yes (6), partial (1) | absent | absent |
| LMC | 2020 | 7 | yes (6), partial (1) | yes | absent | yes | yes (1), absent (6) | absent |
| LMC | 2021 | 7 | yes | yes | yes (2), absent (5) | yes | absent | partial (2), absent (5) |
| LMC | 2022 | 7 | yes (3), partial (4) | yes | yes | yes | absent | yes (2), absent (5) |
| LMC | 2023 | 7 | yes (6), partial (1) | yes | yes | yes | absent | absent |
| LMC | 2024 | 7 | yes | yes | yes | yes | absent | yes |
| LMC | 2025 | 7 | yes (6), partial (1) | yes | yes | yes | absent | yes (5), absent (2) |
| LMC | 2026 | 6 | yes | yes | yes | yes | absent | yes |

## What is missing, and where

- **Laps.** In nearly all the races until 2014 the source does not give the manufacturer,
  so `Manufacturer` is empty in the laps. In the later partial races, a few sector times or
  manufacturers are missing. WEC Shanghai 2015 lacks some laps of one car.
- **Flags.** WEC gives them from 2022. The other series give them from the end of 2021 or
  2022. Without them, `track_status` is empty, and the report says that the
  neutralisations are unknown.
- **Weather.** In partial races, some readings are missing or come from a broken sensor, or
  the station stopped for a while.
- **Rain measured.** `yes` means that the rain gauge measured rain at least twice.
  `absent` does **not** mean that the race was dry: many gauges stay at 0.
- **Driver categories.** The classification rarely gives the FIA category (Platinum,
  Gold, Silver, Bronze). You can add them yourself, see
  [Entry metadata](usage.md#entry-metadata).

Positions, pit stops and stints are computed from the laps, so they exist for every race.

## Not in the table

- **IMSA** has no public manifest, so EndurancePy cannot find its races. It reads the CSV
  files that you give it.
- **Practice and qualifying** use the same files. They were not all checked.
- **Le Mans Series and other races of 2011** that the package does not list.
