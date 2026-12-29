# API reference

The public functions and classes, from their docstrings. The
[usage guide](../usage.md) shows how the parts work together.

- [Loading and data objects](data.md): sessions, laps, results, calendars, race report, exports, cache,
  errors
- [Analysis](analysis.md): strategy, pace, qualifying, trends and standings
- [Plotting](plotting.md): charts, overlays, colours and matplotlib helpers
- [Guaranteed API](guaranteed.md): every name, argument and column that a release keeps

`Laps`, `SessionResults`, `EventSchedule`, `QualifyingOrder` and `Standings` are pandas
`DataFrame` subclasses. `Lap`, `CarResult` and `Event` are `Series` subclasses. All the
pandas methods work on them. Only the methods added by EndurancePy are listed here.

```{toctree}
:hidden:

data
analysis
plotting
guaranteed
```
