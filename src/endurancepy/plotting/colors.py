"""Colour registries for plotting, organised by **class** and **manufacturer**.

For endurance racing, colours are keyed by racing class (Hypercar / LMP2 /
LMGT3…) and by manufacturer rather than by driver. These lookups are pure
functions returning hex strings and need no plotting backend.
"""

from __future__ import annotations

import math
import zlib

__all__ = [
    "DEFAULT_COLOR",
    "get_car_style",
    "get_class_color",
    "get_manufacturer_color",
    "get_team_color",
    "list_classes",
    "list_manufacturers",
    "list_teams",
]

#: Line dashes / marker symbols cycled to tell apart cars sharing a class colour.
_DASHES = ("solid", "dash", "dot", "dashdot")
_SYMBOLS = ("circle", "square", "diamond", "triangle-up", "x", "star", "hexagon")

#: Colours of the cars that stand out in a class, in order. Every pair stays apart
#: with normal and red-green deficient vision (OKLab distance x 100 >= 9.9), and each
#: has >= 3:1 contrast on white, on #111418 and on the backgrounds of the default and
#: dark Plotly templates. No yellow or orange: the flag bands of ``add_track_status``
#: use them.
_HIGHLIGHT_COLORS = ("#2F8ADC", "#FD2E1C", "#269143", "#7332FD", "#F81CB7", "#376C79")

#: Fallback colour for unknown classes/manufacturers (readable on light & dark).
DEFAULT_COLOR = "#777777"

#: Colour per racing class (keys are upper-cased on lookup).
#: Chosen for >= 3:1 graphical contrast on both light (#FFFFFF) and dark
#: (#111418) backgrounds and colour-blind distinction between co-racing classes.
CLASS_COLORS: dict[str, str] = {
    "HYPERCAR": "#E10600",
    "LMH": "#E10600",
    "LMDH": "#E10600",
    "GTP": "#CC2936",
    "LMP1": "#1F6FB2",
    "LMP2": "#0077BB",
    "LMP3": "#A63A9C",
    "LMGT3": "#1B9E55",
    "GT3": "#1B9E55",
    "GTD": "#1B9E55",
    "GTD PRO": "#D55E00",
    "GT": "#1B9E55",
    "LMGTE PRO": "#D55E00",
    "LMGTE AM": "#B58500",
    "DPI": "#8E44AD",
}

#: Colour per manufacturer (keys are upper-cased on lookup).
MANUFACTURER_COLORS: dict[str, str] = {
    "TOYOTA": "#EB0A1E",
    "FERRARI": "#DC0000",
    "PORSCHE": "#B08814",
    "CADILLAC": "#C0292F",
    "BMW": "#0066B1",
    "PEUGEOT": "#2E669E",
    "ALPINE": "#1F6FB2",
    "ASTON MARTIN": "#007A6E",
    "LAMBORGHINI": "#B58900",
    "ACURA": "#C8102E",
    "MCLAREN": "#D96B00",
    "MERCEDES": "#1F8A8A",
    "MERCEDES-AMG": "#1F8A8A",
    "AUDI": "#BB0A30",
    "CHEVROLET": "#9E8B22",
    "CORVETTE": "#9E8B22",
    "FORD": "#2264B8",
    "LEXUS": "#666666",
}


def _clean_key(value: object) -> str:
    """Normalise a lookup key; missing/NA values return the empty string."""
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    text = str(value).strip()
    if not text or text in ("<NA>", "nan", "NaN", "None"):
        return ""
    return text.upper()


def get_class_color(class_name: str | None) -> str:
    """Return the hex colour for a racing class (case-insensitive)."""
    key = _clean_key(class_name)
    return CLASS_COLORS.get(key, DEFAULT_COLOR) if key else DEFAULT_COLOR


def get_manufacturer_color(name: str | None) -> str:
    """Return the hex colour for a manufacturer (case-insensitive)."""
    key = _clean_key(name)
    return MANUFACTURER_COLORS.get(key, DEFAULT_COLOR) if key else DEFAULT_COLOR


def list_classes() -> list[str]:
    """Return the known class names."""
    return list(CLASS_COLORS)


def list_manufacturers() -> list[str]:
    """Return the known manufacturer names."""
    return list(MANUFACTURER_COLORS)


#: Colour per team, keyed by a distinctive **substring** of the entrant name
#: (entrant names vary a lot — "Ferrari AF Corse #51", "AF Corse" — so a
#: containment match is more robust than an exact one). Insertion order matters
#: when several keys could match.
TEAM_COLORS: dict[str, str] = {
    "TOYOTA GAZOO": "#EB0A1E",
    "AF CORSE": "#DC0000",
    "PORSCHE PENSKE": "#B08814",
    "PENSKE": "#B08814",
    "JOTA": "#1D942A",
    "CADILLAC": "#C0292F",
    "BMW M TEAM WRT": "#0066B1",
    "WRT": "#0066B1",
    "PEUGEOT": "#2E669E",
    "ALPINE": "#0068C2",
    "ASTON MARTIN": "#007A6E",
    "LAMBORGHINI": "#B58900",
    "UNITED AUTOSPORTS": "#D96B00",
    "IRON DAMES": "#D64272",
    "IRON LYNX": "#666666",
    "CORVETTE": "#9E8B22",
    "PROTON": "#E2001A",
}


def get_team_color(name: str | None) -> str:
    """Return the hex colour for a team (matched on a distinctive substring).

    Case-insensitive; returns :data:`DEFAULT_COLOR` when nothing matches.
    """
    upper = _clean_key(name)
    if not upper:
        return DEFAULT_COLOR
    for key, color in TEAM_COLORS.items():
        if key in upper:
            return color
    return DEFAULT_COLOR


def list_teams() -> list[str]:
    """Return the known team keys."""
    return list(TEAM_COLORS)


def get_car_style(car: str, class_name: str | None = None) -> dict[str, str]:
    """Return a per-car plotting style: ``{"color", "dash", "symbol"}``.

    The colour comes from the car's class (so a class reads as one colour); the
    dash and marker symbol are cycled deterministically from the car number, so
    the several cars sharing a class colour stay distinguishable (and readable in
    black & white). Stable across calls and runs.
    """
    color = get_class_color(class_name) if class_name is not None else DEFAULT_COLOR
    text = str(car).strip()
    key = int(text) if text.isdigit() else zlib.crc32(text.encode("utf-8"))
    return {
        "color": color,
        "dash": _DASHES[key % len(_DASHES)],
        "symbol": _SYMBOLS[key % len(_SYMBOLS)],
    }
