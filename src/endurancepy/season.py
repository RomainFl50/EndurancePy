"""Sequential loading and scoring across an Al Kamel calendar."""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

from endurancepy._types import RESULTS_COLUMNS
from endurancepy.alkamel import discovery
from endurancepy.core import Session
from endurancepy.events import Series, get_event_schedule
from endurancepy.exceptions import ParsingError, SessionNotAvailableError
from endurancepy.logger import LOGGER
from endurancepy.standings import PointsInput, Standings, compute_standings

__all__ = ["Season", "get_season"]

_SEASON_RESULTS = {"RoundNumber": "Int64", "EventName": "string", **RESULTS_COLUMNS}


class Season:
    """A discovered schedule and its successfully loaded sessions."""

    def __init__(self, year: int, series: str | Series, *, season: str | None = None):
        self.year = year
        self.series = Series.coerce(series)
        self.schedule = get_event_schedule(year, self.series, season=season)
        self._sessions: dict[tuple[int, str], Session] = {}

    def load(self, *, sessions: Sequence[str] = ("Race",), laps: bool = True) -> None:
        """Load exact session labels sequentially, skipping unavailable rounds.

        Set laps=False to fetch only Classification CSVs. The default also
        loads Analysis when available and can derive missing classifications.
        Repeating a call retries failures and reuses successful sessions.
        """
        if isinstance(sessions, str):
            sessions = (sessions,)
        if self.schedule.empty or not sessions:
            return

        # Resolve one manifest per load. Never fuzzy-match an absent race to
        # practice, a support series, or another weekend.
        records = discovery.fetch_index(self.series.host, str(self.schedule.season))
        by_event: dict[tuple[str, str], list[discovery.ResultFile]] = {}
        for file in discovery._series_records(records, self.series.keyword):
            label = discovery._session_label(file.session).casefold()
            by_event.setdefault((file.event, label), []).append(file)

        for idx in range(len(self.schedule)):
            event = self.schedule.iloc[idx]
            folder = str(event["EventFolder"])
            if pd.isna(event["RoundNumber"]):
                LOGGER.warning("Skipping unnumbered event %s", folder)
                continue
            number = int(event["RoundNumber"])
            for name in sessions:
                key = (number, name.casefold())
                pool = by_event.get((folder, key[1]), [])
                try:
                    files = discovery.resolve_session_files(
                        pool, event=folder, session=name
                    )
                    if "classification" not in files and not (
                        laps and "analysis" in files
                    ):
                        raise SessionNotAvailableError("No results available")
                    loaded = self._sessions.get(key)
                    if loaded is not None and not (
                        laps and "analysis" in files and loaded._laps is None
                    ):
                        continue
                    session = event.get_session(name)
                    session._load_files(files, laps=laps, weather=False)
                    results = session.results
                    if (
                        results.empty
                        or results["CarNumber"].isna().all()
                        or (
                            results["Position"].isna().all()
                            and results["Status"].isna().all()
                        )
                    ):
                        raise ParsingError("No usable classification")
                    self._sessions[key] = session
                except (
                    SessionNotAvailableError,
                    ParsingError,
                    # pandas raises ValueError or TypeError when parsing
                    # malformed CSVs or casting invalid nullable positions.
                    ValueError,
                    TypeError,
                    OverflowError,
                ) as exc:
                    LOGGER.warning("Skipping %s %s: %s", folder, name, exc)

    def _loaded(self, name: str) -> dict[int, Session]:
        return {
            number: session
            for (number, label), session in sorted(self._sessions.items())
            if label == name.casefold()
        }

    def races(self) -> dict[int, Session]:
        """Loaded races keyed by their original round numbers."""
        return self._loaded("Race")

    def results(self, session: str = "Race") -> pd.DataFrame:
        """Concatenate results without changing the individual sessions."""
        frames = []
        for number, loaded in self._loaded(session).items():
            event = self.schedule.get_event_by_round(number)
            frame = pd.DataFrame(loaded.results).copy()
            frame.insert(0, "RoundNumber", number)
            frame.insert(1, "EventName", event["EventName"])
            frames.append(frame)
        types = _SEASON_RESULTS
        if not frames:
            return pd.DataFrame(columns=list(types)).astype(types)
        return pd.concat(frames, ignore_index=True).astype(types)

    def standings(
        self,
        *,
        points: PointsInput = None,
        by: str = "CarNumber",
        per_class: bool = False,
        use_source_points: bool = False,
        best_only: bool = False,
    ) -> Standings:
        """Score loaded races with event names and preserve calendar gaps.

        The options are those of :func:`~endurancepy.compute_standings`.
        """
        races = self.races()
        names = [str(self.schedule.get_event_by_round(n)["EventName"]) for n in races]
        table = compute_standings(
            (race.results for race in races.values()),
            points=points,
            by=by,
            per_class=per_class,
            round_names=names,
            use_source_points=use_source_points,
            best_only=best_only,
        )
        return table.rename(columns={f"R{i}": f"R{n}" for i, n in enumerate(races, 1)})


def get_season(year: int, series: str | Series, *, season: str | None = None) -> Season:
    """Discover the calendar now. Call Season.load() to download session data."""
    return Season(year, series, season=season)
