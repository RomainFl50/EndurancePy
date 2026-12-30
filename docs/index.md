# EndurancePy

Endurance racing timing and results in Python, the way
[FastF1](https://github.com/theOehrly/Fast-F1) does it for Formula 1.

EndurancePy loads laps, stints, pit stops, classifications, weather and flags from the
public Al Kamel Systems archives, as pandas tables. It adds strategy and pace tables,
qualifying orders, championship standings and interactive charts. WEC, ELMS, Asian Le
Mans Series and Le Mans Cup load automatically. IMSA works from local files only.

> **About the data.** Timing data belongs to **Al Kamel Systems**, which warns against
> redistribution without its consent. EndurancePy downloads it for **personal and
> research use only**, and republishes none of it. Please do the same.
>
> This is an **unofficial** project. It is not affiliated with, endorsed by or
> associated with Al Kamel Systems, the FIA, the ACO, IMSA or any championship. Names,
> logos and data remain the property of their owners.

## Start

```bash
pip install "endurancepy[interactive,plot]"
```

```python
from pathlib import Path

import endurancepy as ep
from endurancepy import plotting

Path("endurancepy-cache").mkdir(exist_ok=True)
ep.Cache.enable_cache("endurancepy-cache")

session = ep.get_session(2025, series="WEC", event="Spa", session="Race")
session.load()

session.results.pick_classes("HYPERCAR")
session.laps.pick_cars("7").pick_fastest()
ep.pit_stops(session)
plotting.plot_strategy(session).show()
```

## Guides

- [Usage guide](usage.md): sessions, laps, results, strategy, pace and season trends
- [Gallery](gallery.md): every chart and an example report, on an invented race
- [Plotting](plotting.md): interactive charts, colours and styles
- [Qualifying order](qualifying.md): one order per class from several sessions
- [Season standings](standings.md): load a season and score it
- [Race report](report.md): one HTML file that opens without a network
- [Save and reload tables](exports.md): CSV and Parquet files
- [Coverage](coverage.md): what each season has, for 288 races

## Reference

- [API reference](api/index.md): every public function and class
- [Stability](stability.md): what is guaranteed, and how a removal is announced
- [Move from 0.8 to 0.9](migration.md): what to change in your code
- [Release notes](release_notes.md)
- [Source code, examples and issues](https://github.com/RomainFl50/EndurancePy)

```{toctree}
:hidden:
:caption: Guides

usage
gallery
plotting
qualifying
standings
report
exports
coverage
```

```{toctree}
:hidden:
:caption: Reference

api/index
stability
migration
release_notes
GitHub <https://github.com/RomainFl50/EndurancePy>
```
