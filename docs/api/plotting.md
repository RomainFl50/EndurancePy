# Plotting

The functions of `endurancepy.plotting`. The [plotting guide](../plotting.md) shows them
in use.

## Charts

These need the `interactive` extra (Plotly).

```{eval-rst}
.. autofunction:: endurancepy.plotting.plot_strategy
.. autofunction:: endurancepy.plotting.plot_pit_stops
.. autofunction:: endurancepy.plotting.plot_lap_evolution
.. autofunction:: endurancepy.plotting.plot_position_evolution
.. autofunction:: endurancepy.plotting.plot_gap
.. autofunction:: endurancepy.plotting.plot_race_trace
.. autofunction:: endurancepy.plotting.plot_pace
.. autofunction:: endurancepy.plotting.plot_stint_pace
.. autofunction:: endurancepy.plotting.plot_fastest_laps
.. autofunction:: endurancepy.plotting.plot_driver_comparison
.. autofunction:: endurancepy.plotting.plot_top_speeds
.. autofunction:: endurancepy.plotting.plot_standings_evolution
```

## Overlays

```{eval-rst}
.. autofunction:: endurancepy.plotting.add_track_status
.. autofunction:: endurancepy.plotting.add_day_night
```

## Colours

```{eval-rst}
.. autofunction:: endurancepy.plotting.get_class_color
.. autofunction:: endurancepy.plotting.get_manufacturer_color
.. autofunction:: endurancepy.plotting.get_team_color
.. autofunction:: endurancepy.plotting.get_car_style
.. autofunction:: endurancepy.plotting.list_classes
.. autofunction:: endurancepy.plotting.list_manufacturers
.. autofunction:: endurancepy.plotting.list_teams
.. py:data:: endurancepy.plotting.CLASS_COLORS
   :type: dict[str, str]

   Hex colour of each racing class.

.. py:data:: endurancepy.plotting.MANUFACTURER_COLORS
   :type: dict[str, str]

   Hex colour of each manufacturer.

.. py:data:: endurancepy.plotting.TEAM_COLORS
   :type: dict[str, str]

   Hex colour of each team, keyed by a distinctive part of its name.

.. py:data:: endurancepy.plotting.DEFAULT_COLOR
   :type: str

   Colour of an unknown class, manufacturer or team.
```

## matplotlib

These need the `plot` extra.

```{eval-rst}
.. autofunction:: endurancepy.plotting.setup_mpl
.. autofunction:: endurancepy.plotting.format_time_axis
.. autofunction:: endurancepy.plotting.laptime_formatter
```
