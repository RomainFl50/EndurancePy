# Save and reload tables

Al Kamel Systems owns its timing data. Use exports for **personal and research
use only**. Do not redistribute them without permission from Al Kamel Systems.
EndurancePy is unofficial and unaffiliated with Al Kamel Systems, the FIA, the
ACO or the championships.

With a loaded `session`, choose a file suffix for one table or a directory for
the whole session. Run this example from a **private folder outside Git**.
The relative paths below save files in the current folder.

```python
import endurancepy as ep

ep.export(session.laps.pick_cars("007"), "car.csv")
ep.export(ep.pit_stops(session), "stops.parquet")
ep.export(session, "race", format="parquet")  # defaults to CSV

laps = ep.read_export("car.csv")
results = ep.read_export("race/results.parquet")
```

`export` returns the file or directory as a `Path`. For a session, use a directory
name without a `.csv` or `.parquet` suffix. Laps can supply estimated results and
track status. Missing tables are skipped. A session with none raises `ValueError`.
Read one file at a time.

Existing files raise `FileExistsError` unless you pass `overwrite=True`. This
includes `NOTICE.txt`, which gives the data notice, EndurancePy version and files
from the **latest** export. With overwrite, a session export also removes the other
tables of the export before it: those in another format, or that the new session does
not have. It recognises them by their exact content, from the digests in `NOTICE.txt`.
Any other file stays: a table that you changed, a read-only one, a link, or those of
0.8.1 and before, which have no digest. The log then names the tables that are not from this
export. A table of the same name and format is always replaced. A fresh directory for
each session is still simpler. If a write fails, EndurancePy rolls back the changes. If recovery fails too, the
error names the backup of each file to restore and each new file to remove. If you stop
the recovery itself (Ctrl+C twice), the log names the folder of the backups.

## What survives

Both formats preserve rows, column order, values, missing data and pandas dtypes
when read with `read_export`, even for empty tables. Filtered rows keep their
order and get a new index starting at zero. The result is a plain DataFrame.
The session link, subclass methods and extra attributes such as qualifying
issues are lost. Check those issues before exporting.

Text comes back as the pandas `string` dtype. How pandas **stores** that text, with
Python objects or PyArrow, is not part of the file: it follows the pandas settings
(`pd.options.mode.string_storage`) and version that read it. The values and missing
data are the same, but a strict dtype comparison between two storages fails.

For classifications with FIA licences, an extra `DriverCategories` field stores
each car's driver codes as JSON. The reader moves it to
`results.attrs["driver_categories"]`, keyed by car number then normalised driver
name. Use `ep.entry_metadata(results, level="driver")` for a visible `Category` column.

Laps exported by 0.8.0 or 0.8.1 have more columns. Eight were always empty: `Compound`,
`TyreLife`, `FreshTyre`, `SpeedI1`, `SpeedI2`, `SpeedFL`, `Deleted` and
`DeletedReason`. The ninth, `Generated`, was always `False`. `read_export` leaves them
out, except one that you filled yourself: save it elsewhere and drop it before a new
export.

The file format may change until 1.0.0. Keep the EndurancePy version with your files.

## If a Parquet file won't open

If you see `Expected schema dtype string for CarNumber, got str` with an older
EndurancePy release, try reading the original file with EndurancePy 0.9.1 or
later. This also applies if you can open a cached session but cannot export it.

PyArrow 19.0.0 has a separate problem reading some non-empty files written
by newer versions, including 24.0.0 and 27.0.0. It can report
`Repetition level histogram size mismatch` or make a cached session appear
unavailable offline. Keep the original file or cache. Try a copy in a separate
environment with PyArrow 19.0.1, which read the affected files in our tests.
There is no need to clear the cache to try this.

## Supported tables

Both functions recognise a complete schema. Today `kind="laps"` or another key
below is an optional check. Keep all original columns
and dtypes. Remove added columns first. Championship standings, tables
with variable round columns, Series and custom schemas are unsupported.

| Source | Kind (also the filename stem for a session) |
|---|---|
| Session laps, results, weather_data, track_status | `laps`, `results`, `weather`, `track_status` |
| Strategy functions | `pit_stops`, `stint_summary`, `driver_summary`, `lead_changes`, `battles`, `time_lost` |
| Gaps and stops | `track_intervals`, `pit_stop_cost`, `undercuts` |
| Driver analyses | `day_night_pace`, `best_worst_stints`, `driver_pace` |
| `manufacturer_pace` by round or with `by_round=False` | `manufacturer_pace`, `manufacturer_summary` |
| `qualifying_order` | `qualifying_order` |
| `entry_metadata` by car or driver | `entry_cars`, `entry_drivers` |
| `Season.results()` | `season_results` |
| `season_form` by CarNumber, Crew or Manufacturer | `season_form`, `season_form_crew`, `season_form_manufacturer` |
| `qualifying_vs_race` | `qualifying_vs_race` |

## CSV in Excel and pandas

Use **Data → From Text/CSV**, choose UTF-8 and comma, and disable automatic type
detection. Import as **Text** before converting selected numeric columns. This
keeps `007` separate from `7` and avoids interpreting text as formulas. Avoid
opening untrusted files directly. A spreadsheet can change values on save, so
the guarantee applies only to the original export.

Durations use hours, minutes and seconds, for example `0:01:52.345` or
`-26:00:00.000000001`. Sort after conversion to durations, since hours can exceed
24 and fractional seconds have three to nine digits. Missing cells are blank.
An empty string is `\E`. The writer prefixes possible formula text (`=`, `+`, `-`,
`@` or leading tabs or line breaks) and literal leading backslashes with a
backslash. The reader removes this escape.

`read_export` returns ready-made durations: prefer it to `pd.to_timedelta`, which
pandas 3.0 can misread when a column mixes milliseconds and nanoseconds.

To inspect the cells as text, including `007`, `NA` and the escapes, use

```python
import pandas as pd

raw = pd.read_csv("car.csv", dtype="string", keep_default_na=False)
```

Keep the final newline. The reader rejects an incomplete last line. CSV fields
over 131,072 characters and embedded NULs are outside the guarantee.
