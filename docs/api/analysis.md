# Analysis

The strategy and pace tables accept a loaded `Session`, a `Laps` table or a plain
`DataFrame`. They return an empty table when the input has nothing to say.

## Strategy

```{eval-rst}
.. autofunction:: endurancepy.pit_stops
.. autofunction:: endurancepy.pit_stop_cost
.. autofunction:: endurancepy.undercuts
.. autofunction:: endurancepy.stint_summary
.. autofunction:: endurancepy.lead_changes
.. autofunction:: endurancepy.battles
.. autofunction:: endurancepy.track_intervals
.. autofunction:: endurancepy.time_lost
.. autofunction:: endurancepy.fuel_corrected
```

## Drivers and pace

```{eval-rst}
.. autofunction:: endurancepy.driver_summary
.. autofunction:: endurancepy.driver_pace
.. autofunction:: endurancepy.day_night_pace
.. autofunction:: endurancepy.best_worst_stints
.. autofunction:: endurancepy.manufacturer_pace
```

## Qualifying and season trends

```{eval-rst}
.. autofunction:: endurancepy.qualifying_order
.. autoclass:: endurancepy.QualifyingOrder
.. autoclass:: endurancepy.QualifyingSession
.. autofunction:: endurancepy.season_form
.. autofunction:: endurancepy.qualifying_vs_race
```

## Standings

```{eval-rst}
.. autofunction:: endurancepy.compute_standings
.. autoclass:: endurancepy.PointsScheme
.. autoclass:: endurancepy.Standings
.. py:data:: endurancepy.POINTS_PRESETS
   :type: dict[str, PointsScheme]

   Ready-made scales by name, for the ``points`` argument: ``wec_2024``, ``wec_2025``,
   ``elms_2026`` and ``imsa_2024``.
```
