"""The race report: one HTML file that opens without a network.

:func:`report` is the only public name. The facts come from ``_race``, each section
from ``_sections``, its charts from ``_charts`` and the HTML from ``_page``.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path

from endurancepy.core import Session
from endurancepy.exports import _staged
from endurancepy.plotting._common import _import_go

__all__ = ["report"]

#: Names and titles of the sections, in the order of the page.
_SECTIONS = {
    "results": "Results",
    "story": "Race story",
    "gaps": "Gaps",
    "strategy": "Strategy",
    "stops": "Pit stops",
    "pace": "Pace",
}


def report(
    session: Session,
    path: str | os.PathLike[str],
    *,
    sections: str | Iterable[str] | None = None,
    overwrite: bool = False,
) -> Path:
    """Write a report of a loaded race as one HTML file, and return its path.

    The page opens in any browser without a network. It holds the results, the race
    story, the gaps, the strategy, the pit stops and the pace, class by class, with
    interactive charts. It needs Plotly: ``pip install "endurancepy[interactive]"``.

    **The charts contain timing data of Al Kamel Systems.** Keep the report for
    personal and research use, and do not redistribute it without their consent.

    Nothing is downloaded: the report uses what ``session.load()`` or your own files
    gave. A section without data is left out and named in the page. When the
    classification is not published, the order is estimated from the laps.

    A finished race has its winners. **No winner is named when the data leaves a
    doubt**, and the page says why: an estimated order, a race that may not be over, a
    provisional or incomplete classification, laps that contradict it, or a first
    place that is not certain.

    Parameters
    ----------
    session:
        A loaded race, named ``Race`` or ``Race 1``. Other sessions are refused.
        ``Race (Provisional)`` or ``Race 1 Hour 3`` gives a report without a winner.
    path:
        The ``.html`` or ``.htm`` file to write. Missing folders are created.
    sections:
        The sections to include, among ``results``, ``story``, ``gaps``,
        ``strategy``, ``stops`` and ``pace``: a name or a list. All of them by
        default. The header is always there, and the order of the page does not change.
    overwrite:
        Replace an existing file. A failed write leaves it as it was.

    Raises
    ------
    ValueError
        If the session is not a race, or if the archive gave another one under that
        name, if there is no data for the report, or for an
        unknown section or another file suffix.
    DataNotLoadedError
        If the session is not loaded.
    FileExistsError
        If the file exists and ``overwrite`` is false.
    ImportError
        If Plotly is not installed.
    """
    if not isinstance(overwrite, bool):
        raise TypeError("overwrite must be True or False")
    if not isinstance(session, Session):
        raise TypeError("report() expects a loaded Session")
    target = Path(path)
    wanted = _check_report(session, target, sections, overwrite)
    page = _build(session, wanted).encode("utf-8")
    with _staged(target.parent, [target.name], overwrite) as staging:
        (staging / target.name).write_bytes(page)
    return target


def _check_report(
    session: Session, target: Path, sections: object, overwrite: bool
) -> list[str]:
    """Checks that the command can also run before loading the session."""
    from endurancepy.reporting._race import archive_name, is_race

    wanted = _checked_sections(sections)
    if not is_race(session):
        found = archive_name(session) or session.name
        raise ValueError(
            f"report() only covers races, and this session is {found!r}. "
            "A race is named 'Race' or 'Race 1', with words before it if you like."
        )
    if target.suffix.lower() not in (".html", ".htm"):
        raise ValueError("Expected a .html file")
    if not overwrite and (target.exists() or target.is_symlink()):
        raise FileExistsError(target)
    _import_go()
    return wanted


def _checked_sections(sections: object) -> list[str]:
    """The chosen sections in the order of the page, or ``ValueError``."""
    if sections is None:
        return list(_SECTIONS)
    named = [sections] if isinstance(sections, str) else sections
    chosen = list(named) if isinstance(named, Iterable) else []
    if not chosen or any(name not in _SECTIONS for name in chosen):
        raise ValueError(
            f"sections must be some of {', '.join(_SECTIONS)}, not {sections!r}"
        )
    return [name for name in _SECTIONS if name in chosen]


def _build(session: Session, wanted: list[str]) -> str:
    """The HTML of the report."""
    from plotly.offline import get_plotlyjs

    from endurancepy import __version__
    from endurancepy.reporting import _header, _page, _sections
    from endurancepy.reporting._race import _NoReportData, read_race

    race = read_race(session)
    built = {name: getattr(_sections, name)(race) for name in wanted}
    missing = [name for name in wanted if not built[name]]
    if missing == wanted:
        raise _NoReportData(f"The session has no data for: {', '.join(missing)}.")

    body = "".join(built.values())
    left_out = [_SECTIONS[name] for name in missing]
    return _page.document(
        title=_header.title(race),
        overline=_header.overline(race),
        heading=_header.heading(race),
        header=_header.html(race, left_out),
        contents={name: _SECTIONS[name] for name in wanted if built[name]},
        body=body,
        version=__version__,
        plotlyjs=get_plotlyjs() if '<div class="chart"' in body else None,
    )
