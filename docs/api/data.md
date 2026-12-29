# Loading and data objects

## Sessions and events

```{eval-rst}
.. autofunction:: endurancepy.get_session
.. autofunction:: endurancepy.get_event
.. autofunction:: endurancepy.get_event_schedule
.. autofunction:: endurancepy.list_seasons
.. autofunction:: endurancepy.get_season
.. autoclass:: endurancepy.Season
.. autoclass:: endurancepy.EventSchedule
.. autoclass:: endurancepy.Event
.. autoclass:: endurancepy.Series
   :undoc-members:
   :exclude-members: host, keyword
```

## Session data

```{eval-rst}
.. autoclass:: endurancepy.core.Session
   :exclude-members: default_season
.. autoclass:: endurancepy.core.Laps
.. autoclass:: endurancepy.core.Lap
.. autoclass:: endurancepy.core.SessionResults
.. autoclass:: endurancepy.core.CarResult
.. autofunction:: endurancepy.entry_metadata
```

## Local files

```{eval-rst}
.. autofunction:: endurancepy.read_analysis
.. autofunction:: endurancepy.read_classification
.. autofunction:: endurancepy.read_weather
```

## Race report

```{eval-rst}
.. autofunction:: endurancepy.report
```

## Exports

```{eval-rst}
.. autofunction:: endurancepy.export
.. autofunction:: endurancepy.read_export
```

## Cache

```{eval-rst}
.. autoclass:: endurancepy.Cache
   :exclude-members: requests_session, forget_response, save_dataframe, load_dataframe, save_metadata, load_metadata
```

## Logs, formatting and version

```{eval-rst}
.. autofunction:: endurancepy.set_log_level
.. autofunction:: endurancepy.enable_console_logging
.. autofunction:: endurancepy.format_laptime
.. autofunction:: endurancepy.format_timedelta
.. py:data:: endurancepy.__version__
   :type: str

   The installed version of the package.
```

## Exceptions

```{eval-rst}
.. autoexception:: endurancepy.exceptions.EndurancePyError
.. autoexception:: endurancepy.exceptions.DataNotLoadedError
.. autoexception:: endurancepy.exceptions.SessionNotAvailableError
.. autoexception:: endurancepy.exceptions.SeriesNotSupportedError
.. autoexception:: endurancepy.exceptions.ParsingError
```
