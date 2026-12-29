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
  the previous export, if you have not changed them. Use another folder to keep them.

## Figures that can change

- In a race where the session clock stopped, positions, gaps, `battles` and estimated
  results follow the real order of the cars. A gap across a stoppage is empty.
- `Rainfall` is `True` when the rain gauge shows rain, and missing otherwise. It does not
  prove that a session was dry.
- A temperature, humidity or pressure of exactly 0 is a broken sensor, and is now missing.
- Some ELMS races of 2012 and 2013 gave the classification after one hour. They now give
  the final one.
- The laps of 2012 to 2014 have a class and a team.
- The race report says "Unknown" where the data does not prove a duration or a
  neutralisation.

So do not mix figures saved with 0.8 and new ones without comparing them.

## What stays from now on

The [stability page](stability.md) says what no longer changes before the next major
version, and how a removal is announced.
