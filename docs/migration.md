# Move from 0.8 to 0.9

Most scripts work without a change. This page says what to check. The
[release notes](release_notes.md) give every correction.

## Before you install

- **Python 3.11 or later** and NumPy 1.23.2 or later. On Python 3.10, pip keeps
  installing 0.8.1.
- Remove the `pdf` and `live` extras from your requirements: EndurancePy never used
  them. If your own code needs `pdfplumber` or `python-socketio`, install them directly.
- Plan a connection for the first load of each race: the tables cached by 0.8 are parsed
  again. For a local file, give it to `load` again.

## What was removed

| In 0.8 | In 0.9 |
|---|---|
| `session.load(messages=...)` | Delete the argument. It did nothing, and is now a `TypeError` |
| `Compound`, `TyreLife`, `FreshTyre`, `SpeedI1`, `SpeedI2`, `SpeedFL`, `Deleted`, `DeletedReason` in the laps | Delete them from your code. They were always empty. For the top speed, use `SpeedST` |
| `Generated` in the laps | Delete it from your code. It was always `False`: every lap comes from the timing |
| `endurancepy.alkamel.timecards` | Nothing: this module did not work |

`read_export` still reads the laps exported by 0.8.

## What behaves differently

- **Local files.** Files given to `session.load` only serve that session. Give them again
  to each new session. Without them, `load()` looks in the archive.

  ```python
  import endurancepy as ep

  session = ep.get_session(2025, "IMSA", "Daytona", "Race")
  session.load(source="23_Analysis_Race.CSV")
  ```

- **Exports.** `export(session, folder, overwrite=True)` also removes the other tables of
  a previous export made by 0.9, if you have not changed them. Those made by 0.8 stay
  next to the new ones: use a new folder.

## Figures that can change

- If the time of day proves that the session clock stopped, positions, gaps, `battles`
  and estimated results follow the real order of the cars. A gap across a stoppage is
  empty. If the order is doubtful, a warning is logged and the session clock is used.
- `Rainfall` was always missing. It is now filled if the rain gauge shows rain at least
  twice in the session: `True` for these readings, and `False` where it shows 0. It stays
  missing for the other sessions, which does not prove that they were dry.
- A temperature, humidity or pressure of exactly 0 is a broken sensor, and is now missing.
- Some ELMS races of 2012 and 2013 gave the classification after one hour. They now give
  the final one.
- When the lap file gives no class or team, as in most races of 2011 to 2014,
  `session.laps` takes them from the classification, and has the position and gap in
  class.
- The race report says "Unknown" where the data does not prove a duration or a
  neutralisation.

So do not mix figures saved with 0.8 and new ones without comparing them.

## What stays from now on

The [stability page](stability.md) lists the guarantees for the rest of 0.x
and all of 1.x. It explains how a removal is announced.
