"""Match user-typed event and session names against the portal's folder names.

Al Kamel names events after the *circuit* (``06_CIRCUIT OF THE AMERICAS``) while
people type the city, the race title or an abbreviation. The rule here is to
never guess: a query that fits nothing, or several things equally well, returns
zero or several candidates, and the caller reports the available choices.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Sequence

from rapidfuzz import fuzz

#: Similarity (0-100) from which a word counts as a typo of another one.
_TYPO_RATIO = 80
#: Shorter words are too ambiguous to be typo-corrected or matched by prefix.
_MIN_TYPO_LENGTH = 4
_MIN_PREFIX_LENGTH = 3

#: Words that never identify an event on their own.
_GENERIC_WORDS = frozenset(
    "the of de di do da du des la le hour hours heures mile miles km round race "
    "circuit circuito international speedway raceway autodromo autodrome nazionale "
    "official test collective day days session prologue".split()
)

#: Championship names typed as part of an event; they do not name a circuit.
_CHAMPIONSHIPS = (
    "european le mans series",
    "asian le mans series",
    "michelin le mans cup",
    "le mans cup",
    "le mans series",
)

#: Usual names (city, country, race title) of circuits listed under another one.
_CIRCUIT_ALIASES = {
    "lone star le mans": "circuit of the americas",
    "cota": "circuit of the americas",
    "austin": "circuit of the americas",
    "portimao": "algarve",
    "qatar": "losail",
    "lusail": "losail",
    "interlagos": "sao paulo",
    "le castellet": "paul ricard",
    "castellet": "paul ricard",
    "abu dhabi": "yas marina",
    "mexico city": "hermanos rodriguez",
    "mexico": "hermanos rodriguez",
}

_SESSION_ABBREVIATIONS = {
    "fp": "free practice",
    "p": "practice",
    "q": "qualifying",
    "quali": "qualifying",
    "qualy": "qualifying",
    "hp": "hyperpole",
    "r": "race",
    "wu": "warm up",
    "wup": "warm up",
    "warmup": "warm up",
}
_NUMBERED_WORD_RE = re.compile(
    r"\b(fp|p|q|quali|qualy|qualifying|hp|hyperpole|r|race|practice|session)(\d+)\b"
)
#: "Qualifying Practice", "Qualifying Session 1" and "Qualifying Results" are the
#: portal's variants of plain "Qualifying".
_QUALIFYING_VARIANT_RE = re.compile(r"\bqualifying (?:practice|session|results)\b")


def _normalize(text: str) -> str:
    """Lower-case, strip accents and reduce punctuation to single spaces."""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", plain.casefold()))


def _normalize_session(text: str) -> str:
    split = _NUMBERED_WORD_RE.sub(r"\1 \2", _normalize(text))
    words = " ".join(_SESSION_ABBREVIATIONS.get(w, w) for w in split.split())
    return _QUALIFYING_VARIANT_RE.sub("qualifying", words)


def _same_word(word: str, other: str) -> bool:
    """Equal, or a prefix (``barcel``); numbers must be equal (1 is not 10)."""
    return word == other or (
        len(word) >= _MIN_PREFIX_LENGTH and word.isalpha() and other.startswith(word)
    )


def _similar_word(word: str, other: str) -> bool:
    return _same_word(word, other) or (
        min(len(word), len(other)) >= _MIN_TYPO_LENGTH
        and word.isalpha()
        and fuzz.ratio(word, other) >= _TYPO_RATIO
    )


def _narrow(indexes: list[int], labels: Sequence[str]) -> list[int]:
    """Keep the most general labels when they are contained in all the others.

    ``BARCELONA-CATALUNYA`` wins over ``OFFICIAL TEST - BARCELONA-CATALUNYA``,
    but ``Hyperpole LMGT3`` does not win over ``Hyperpole HYPERCAR``.
    """
    words = {i: set(labels[i].split()) for i in indexes}
    general = [i for i in indexes if all(words[i] <= words[j] for j in indexes)]
    return general or indexes


def _match_all_words(
    query: str, labels: Sequence[str], same: Callable[[str, str], bool]
) -> list[int]:
    """Labels that contain every word of the query."""
    words = query.split()
    hits = [
        i
        for i, label in enumerate(labels)
        if words and all(any(same(w, o) for o in label.split()) for w in words)
    ]
    return _narrow(hits, labels)


def _match_most_words(
    query: str, labels: Sequence[str], same: Callable[[str, str], bool]
) -> list[int]:
    """Labels sharing the most words with a query full of sponsors and distances.

    At least one shared word must really identify the event.
    """
    scores: dict[int, int] = {}
    for i, label in enumerate(labels):
        shared = [w for w in query.split() if any(same(w, o) for o in label.split())]
        if any(w not in _GENERIC_WORDS and not w.isdigit() for w in shared):
            scores[i] = len(shared)
    best = [i for i, score in scores.items() if score == max(scores.values())]
    return _narrow(best, labels)


def _replace_phrases(text: str, phrases: dict[str, str]) -> str:
    for phrase, replacement in phrases.items():
        text = re.sub(rf"\b{re.escape(phrase)}\b", replacement, text)
    return " ".join(text.split())


def match_event(query: str, names: Sequence[str]) -> list[int]:
    """Indexes of the event ``names`` that ``query`` designates.

    Exactly one index is a safe match. None means the event is not in the list;
    several mean the query is ambiguous.
    """
    labels = [_normalize(name) for name in names]
    needle = _normalize(query)
    exact = [i for i, label in enumerate(labels) if label == needle]
    if exact:
        return exact
    needle = _replace_phrases(needle, dict.fromkeys(_CHAMPIONSHIPS, " "))
    literal = _match_all_words(needle, labels, _same_word)
    if literal:
        return literal
    needle = _replace_phrases(needle, _CIRCUIT_ALIASES)
    for same in (_same_word, _similar_word):
        hits = _match_most_words(needle, labels, same)
        if hits:
            return hits
    joined = needle.replace(" ", "")  # "LeMans", "SpaFrancorchamps"
    return [i for i, label in enumerate(labels) if label.replace(" ", "") == joined]


def match_session(query: str, names: Sequence[str]) -> list[int]:
    """Indexes of the session ``names`` that ``query`` designates.

    Understands the usual abbreviations (``FP1``, ``Q``, ``R``). Unlike events,
    every word counts: ``FP4`` must not fall back to another practice session.
    """
    labels = [_normalize_session(name) for name in names]
    needle = _normalize_session(query)
    exact = [i for i, label in enumerate(labels) if label == needle]
    if exact:
        return exact
    return _match_all_words(needle, labels, _same_word) or _match_all_words(
        needle, labels, _similar_word
    )
