# Qualifying order

`qualifying_order` combines the qualifying and Hyperpole sessions of a round into
one order per class.

```python
import endurancepy as ep

event = ep.get_event(2025, "WEC", "Le Mans")
order = ep.qualifying_order(event)

order[order.Class == "HYPERCAR"].head(3)  # best first
order.issues  # what was missing or contradictory, () if nothing
order.sessions  # the sessions looked at, and whether each one was used
```

| Column | Meaning |
| --- | --- |
| `CarNumber`, `Class`, `TeamName`, `Manufacturer`, `Crew` | As in `SessionResults` |
| `QualifyingPositionInClass` | Place in the class |
| `QualifyingPosition` | Place among all the classes, only where a source gives it |
| `Session`, `BestLapTime` | The last stage the car took part in, and its time there. When the published order corrects or replaces the sessions, its own name and times |
| `Status` | Published status. `Not classified` for a withdrawn result without one |

## Rules

1. The cars of the latest stage come first, in its order, then those eliminated in
   the stage before. A slower time in Hyperpole 2 still beats one in Hyperpole 1.
2. A car without a time follows the timed cars of its stage. It stays ahead of the
   cars eliminated earlier.
3. A car with a time but no position had its result withdrawn. It comes last,
   without a position, and so does a car whose status is unclassified.
4. Numbered qualifying sessions of a single race count together, best time first
   (Le Mans until 2019).
5. A session that is empty, unusable or without any time for a class does not say who
   took part. Unless an order was published, only the cars of the later stages then
   have a position in that class.
6. When the timekeeper publishes the combined order, it has the last word, because
   it includes the late corrections. A change among the timed cars is reported, and
   so are the cars it does not list. They come last, without a position. If it leaves
   out a whole class, the sessions of that class decide, and this is reported.

`QualifyingPosition` stays empty for sessions split by class without a published
order: the series do not rank their classes against each other in the same way. It is
not made from class positions or lap times either.

## Missing results

Each problem is logged as a warning and listed in `order.issues`.

- A session without a classification, damaged, empty or without any time. If no
  published order replaces it, rule 5 applies: with a lost Hyperpole, the qualifying
  order alone would name a wrong pole.
- A class without the stage that another class had, or with a Hyperpole only.
- A session that is absent from the archive for every class cannot be noticed.

Sessions with laps only are reported as missing. `laps=True` ranks them by best lap,
but **do not use it for WEC before 2020**: the order was then set by the mean of two
drivers' best laps. This was checked on Silverstone 2018.

`SessionNotAvailableError` is raised when a round has no usable qualifying result.

## Rounds with two races

Pass `race=`, by number or by name. Without it, the error lists the choices.

```python
sepang = ep.get_event(2025, "ASLMS", "Sepang")
ep.qualifying_order(sepang, race=2)
```

## Results already loaded

Pass sessions, `SessionResults`, or a mapping of session names to tables. The names
give the stages. Without names, give the first stage first.

```python
ep.qualifying_order({"Qualifying LMGT3": first, "Hyperpole LMGT3": second})
ep.qualifying_order([first, second])
```

Two sessions that claim the same stage of a class raise a `ValueError`.

## Pole and qualifying points

```python
race = event.get_race()
race.load(laps=False)
columns = ["CarNumber", "QualifyingPositionInClass"]
scored = race.results.merge(order[columns], on="CarNumber", how="left")
ep.compute_standings(
    [scored], points="wec_2025", per_class=True, round_names=["Le Mans"]
)
```

Remove the cars that are not eligible, and rank the others again, first
(see [standings](standings.md#scoring)).

## Names seen in the archives

Read from the public manifests on 2026-12-25.

| Rounds | Sessions |
| --- | --- |
| WEC 2024 to 2026 | `Qualifying LMGT3`, `Hyperpole LMGT3`, `Qualifying HYPERCAR`, `Hyperpole HYPERCAR`, and the published `Qualifying` |
| Le Mans 2020 to 2024 | `Qualifying Practice`, `Hyperpole`, and the published `Qualifying - after Hyperpole` |
| Le Mans 2025 and 2026 | `Qualifying LMP2-LMGT3`, `Qualifying HYPERCAR`, then `Hyperpole 1` and `Hyperpole 2` for each. No published order |
| Le Mans 2012 to 2019 | `Qualifying Practice 1` to `3` |
| ELMS 2023 to 2026 | `Qualifying Practice - LMGT3` (`LMGTE` in 2023), `- LMP3`, `- LMP2 Pro-Am`, `- LMP2`, and the published `Qualifying` |
| Le Mans Cup | `Qualifying Practice - GT3`, `- LMP3`, and the published `Qualifying Results` |

How the sessions are paired with the races of a double-header:

| Rounds | Race 1 | Race 2 |
| --- | --- | --- |
| Asian Le Mans Series 2022 and 2026-2027 | `Qualifying ... Race 1` | `Qualifying ... Race 2` |
| Asian Le Mans Series 2023 to 2025-2026 | `Qualifying GT`, `Qualifying LMP2`... | `Qualifying 2nd Best Lap` |
| Road to Le Mans until 2025 | `Qualifying Session 1` | `Qualifying Session 2` |
| ELMS Algarve 2023 (two rounds in one event) | Sessions before the first race | Sessions between the races |

The times printed on the starting grids confirm this pairing for the Asian Le Mans
Series, for ELMS Algarve 2023 and for Road to Le Mans 2023 and 2024 (race 1). The
archive has no usable times for race 2 of Road to Le Mans 2024. For 2025 it has four
times, for race 2, and they are not those of the grid.

## Checks

- Every archived round of the four series was combined. In the 147 orders where both
  the sessions and a published order could be used without a remark, the positions of
  all the timed cars agree. In six other classes the published order differs, twice
  only between equal times. All six are reported.
- Le Mans 2025 has no published order. The 32 rows of its starting grid match.
- With these orders, the 2024 LMGT3 teams trophy comes out as in
  [the worked example](../examples/season_example.py): 18 ranks and totals of 18.
