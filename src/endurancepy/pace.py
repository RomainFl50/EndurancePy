"""Season-level driver pace, optionally grouped by FIA driver category.

This is the business logic behind a "best driver per grade" ranking: it takes
the race laps of several rounds and ranks drivers by how close their pace was to
the fastest driver of their class, averaged across the races they ran.

Method (per race, per ``(Class, CarNumber, Driver)``):

* keep only clean laps — timed, no pit in/out, not the opening lap, and (when
  the ``IsAccurate`` flag is present) accurate laps only, which drops laps run
  under a non-green track status. A race whose timing records no flag at all
  (older seasons) has no accurate lap by construction: its clean laps are used;
* require at least ``min_laps`` such laps;
* take the mean of the fastest ``top_fraction`` of them (a robust "representative
  pace", min. 5 laps);
* express it as a percentage gap to the fastest representative pace of the same
  class in that race.

Across races, a driver's figure is the mean of their per-race gaps. Spellings of
a name that differ by case, accents, hyphens or word order are one driver.

The reference is the fastest *driver of the race*, so the figure mixes driver and
car: compare crews of one car, or a class with balanced cars. Drivers are ranked
on the races they ran, which is only fair if those are broadly the same ones —
check ``Races`` before reading small differences.

FIA categories (Platinum / Gold / Silver / Bronze) are not in the lap files. Many
practice and qualifying classifications carry them. Pass the categories from
``entry_metadata(..., level="driver")`` or your own mapping of driver name to
category via ``categories``. The match tolerates case, accents and word
order. When no category is known the driver is still ranked; its ``Category`` is
left blank, so a caller can fall back to a per-class view.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

import pandas as pd

from endurancepy.logger import LOGGER

__all__ = ["driver_pace", "CATEGORY_LABELS"]

#: FIA category codes to human labels (French, matching the dashboard).
CATEGORY_LABELS = {"P": "Platinum", "G": "Gold", "S": "Silver", "B": "Bronze"}


def _category_code(value: str) -> str | None:
    """Recognise only a complete FIA label or its one-letter code."""
    text = value.strip().upper()
    for code, label in CATEGORY_LABELS.items():
        if text in (code, label.upper()):
            return code
    return None


_PACE_DTYPES = {
    "Driver": "string",
    "Category": "string",
    "Class": "string",
    "MeanGapPercent": "float64",
    "Races": "int64",
    "Laps": "int64",
}


#: Letters that Unicode does not decompose into a base letter and an accent.
_LETTERS = str.maketrans(
    {"ø": "o", "ł": "l", "đ": "d", "ð": "d", "ı": "i", "æ": "ae", "œ": "oe", "þ": "th"}
)


def _plain(name: Any) -> str:
    """Lowercased and unaccented (``"Sébastien BOURDAIS"`` -> ``"sebastien ..."``)."""
    if name is None or name is pd.NA:
        return ""
    text = unicodedata.normalize("NFKD", str(name)).casefold().translate(_LETTERS)
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _norm_name(name: Any) -> str:
    """Letters and digits only, lowercased and unaccented."""
    return "".join(ch for ch in _plain(name) if ch.isalnum())


def _name_key(name: Any) -> str:
    """Word-order-independent key: sorted lowercased words.

    Griiip entry lists and Al Kamel CSVs sometimes order a name differently
    (``"Will Stevens"`` vs ``"Stevens Will"``); this makes a category lookup
    survive that. Punctuation inside a word is dropped, not the word itself
    (``"O'Ward"`` -> ``"oward"``).
    """
    words = (_norm_name(word) for word in _plain(name).replace("-", " ").split())
    return " ".join(sorted(word for word in words if word))


def _build_category_index(categories: Mapping[str, str] | None) -> dict[str, str]:
    index: dict[str, str] = {}
    for name, cat in (categories or {}).items():
        if cat is pd.NA:
            continue
        code = str(cat or "").upper()[:1]
        if code in CATEGORY_LABELS:
            for key in (_norm_name(name), _name_key(name)):
                if key:  # an empty name would match every other one
                    index[key] = code
    return index


def _lookup_category(index: dict[str, str], driver: Any) -> str:
    return index.get(_norm_name(driver)) or index.get(_name_key(driver)) or ""


def _laps_frame(source: Any) -> pd.DataFrame:
    """Accept a Session (use its ``laps``), a Laps or a plain DataFrame."""
    laps = getattr(source, "laps", source)
    if isinstance(laps, pd.DataFrame):
        return laps
    return pd.DataFrame(laps)


def _sources(races: Any) -> list[Any]:
    """The lap sources as a list; a single Session/Laps/DataFrame is one race."""
    if isinstance(races, pd.DataFrame) or hasattr(races, "load"):
        return [races]
    return list(races)


def _clean_pace_laps(laps: pd.DataFrame, *, accurate_only: bool) -> pd.DataFrame:
    """Timed laps representative of pure pace (no pit in/out, no opening lap)."""
    mask = laps["LapTime"].notna()
    if "LapNumber" in laps:
        mask &= laps["LapNumber"].ne(1).fillna(True).astype(bool)
    if "PitInTime" in laps:
        mask &= laps["PitInTime"].isna()
    if "PitOutTime" in laps:
        mask &= laps["PitOutTime"].isna()
    if accurate_only and "IsAccurate" in laps:
        if "TrackStatus" in laps and laps["TrackStatus"].isna().all():
            LOGGER.warning(
                "No track status recorded: accurate laps are unknown, "
                "using every clean lap of this race."
            )
        else:
            mask &= laps["IsAccurate"].fillna(False).astype(bool)
    return laps[mask]


#: Columns a race needs to be ranked, and those that refine the lap selection.
_REQUIRED = ["Class", "CarNumber", "Driver", "LapTime"]
_OPTIONAL = ["LapNumber", "PitInTime", "PitOutTime", "IsAccurate", "TrackStatus"]


def _race_gaps(
    source: Any, *, min_laps: int, top_fraction: float, accurate_only: bool
) -> pd.DataFrame | None:
    """One row per ``(Class, _Key)`` driver of a race: name, % gap and clean laps."""
    frame = _laps_frame(source)
    missing = [name for name in _REQUIRED if name not in frame]
    if frame.empty or missing:
        LOGGER.warning(
            "Race skipped: %s.",
            f"no {', '.join(missing)} column" if missing else "it has no laps",
        )
        return None
    columns = [*_REQUIRED, *(name for name in _OPTIONAL if name in frame)]
    laps = pd.DataFrame({name: frame[name].array for name in columns})
    laps = _clean_pace_laps(laps, accurate_only=accurate_only)
    laps = laps.dropna(subset=["Class", "CarNumber", "Driver"])
    if laps.empty:
        return None

    names = laps["Driver"].astype(str)
    keys = {name: _name_key(name) or name for name in names.unique()}
    laps = pd.DataFrame(
        {
            "Class": laps["Class"].astype(str),
            "Car": laps["CarNumber"].astype(str),
            "_Key": names.map(keys),
            "Driver": names,
            "Seconds": laps["LapTime"].dt.total_seconds(),
        }
    ).sort_values("Seconds", kind="stable")
    laps = laps[laps["Seconds"] > 0]  # zero stands for an unknown time

    crew = laps.groupby(["Class", "Car", "_Key"])["Seconds"]
    count = crew.transform("size")
    fastest = crew.cumcount() < (count * top_fraction).astype(int).clip(lower=5)
    stats = (
        laps[fastest & (count >= min_laps)]
        .assign(Laps=count)
        .groupby(["Class", "Car", "_Key"])
        .agg(
            Driver=("Driver", "first"), Pace=("Seconds", "mean"), Laps=("Laps", "first")
        )
        .reset_index()
    )
    best = stats.groupby("Class")["Pace"].transform("min")
    stats["Gap"] = 100.0 * (stats["Pace"] / best - 1.0)
    # A driver who raced two cars of a class counts once, with both gaps averaged.
    return stats.groupby(["Class", "_Key"], as_index=False).agg(
        Driver=("Driver", "first"), Gap=("Gap", "mean"), Laps=("Laps", "sum")
    )


def _empty_pace() -> pd.DataFrame:
    return pd.DataFrame(
        {name: pd.Series(dtype=dt) for name, dt in _PACE_DTYPES.items()}
    )


def driver_pace(
    races: Iterable[Any] | Any,
    *,
    categories: Mapping[str, str] | None = None,
    min_laps: int = 10,
    top_fraction: float = 0.2,
    accurate_only: bool = True,
) -> pd.DataFrame:
    """Rank drivers by representative race pace, across several rounds.

    Parameters
    ----------
    races:
        One lap source per round — a :class:`~endurancepy.core.Session`, a
        :class:`~endurancepy.core.Laps`, or a plain ``DataFrame`` with at least
        ``CarNumber``, ``Driver``, ``Class`` and ``LapTime`` columns. A single
        source is taken as one round. Rounds without laps or without one of these
        columns are skipped, with a warning in the log.
    categories:
        Optional mapping of driver name to FIA category (``"P"``/``"G"``/``"S"``
        /``"B"``, or the full label). Used only to fill the ``Category`` column;
        matching is case/accent/word-order tolerant.
    min_laps:
        Minimum clean laps a driver must have, in one car, for a race to count.
    top_fraction:
        Fraction of fastest clean laps averaged into the representative pace
        (at least 5 laps); between 0 and 1.
    accurate_only:
        When ``True`` and an ``IsAccurate`` column is present, keep only accurate
        laps (drops laps under a non-green track status). Ignored for a race
        that records no track status at all.

    Returns
    -------
    DataFrame
        One row per ``(Class, Driver)``: ``Driver``, ``Category``, ``Class``,
        ``MeanGapPercent`` (mean % gap to the class's best pace across the
        driver's races), ``Races`` and ``Laps``. Sorted by ``MeanGapPercent``.
        ``Driver`` is spelled as in the driver's latest race.
    """
    if not 0 <= top_fraction <= 1:
        raise ValueError(f"top_fraction must be between 0 and 1, got {top_fraction!r}")
    gaps = [
        _race_gaps(
            source,
            min_laps=min_laps,
            top_fraction=top_fraction,
            accurate_only=accurate_only,
        )
        for source in _sources(races)
    ]
    ranked = [race for race in gaps if race is not None and not race.empty]
    if not ranked:
        return _empty_pace()

    table = (
        pd.concat(ranked, ignore_index=True)
        .groupby(["Class", "_Key"], as_index=False)
        .agg(
            Driver=("Driver", "last"),
            MeanGapPercent=("Gap", "mean"),
            Races=("Gap", "size"),
            Laps=("Laps", "sum"),
        )
    )
    cat_index = _build_category_index(categories)
    table["Category"] = [_lookup_category(cat_index, name) for name in table["Driver"]]
    table = table[list(_PACE_DTYPES)].astype(_PACE_DTYPES)
    return table.sort_values(["MeanGapPercent", "Driver", "Class"]).reset_index(
        drop=True
    )
