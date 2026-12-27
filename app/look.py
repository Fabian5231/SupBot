"""Aussehen der Pillen: Form und Farben je Supplement.

Gespeichert wird nur, was jemand selbst gewaehlt hat (supplements.shape/color/color2).
Ist ein Feld leer, raet look() aus Name und Einheit - neue Supplemente sehen damit
sofort sinnvoll aus. Gezeichnet wird in static/pillen.js (3D) und templates/_pille.html (SVG).
"""
from __future__ import annotations

import re

SHAPES = [
    ("kapsel", "Kapsel"),
    ("softgel", "Softgel"),
    ("tablette", "Tablette rund"),
    ("oblong", "Tablette länglich"),
    ("tropfen", "Tropfen"),
    ("pulver", "Pulver"),
]
SHAPE_KEYS = {key for key, _ in SHAPES}
COLOR_RE = re.compile(r"^#[0-9a-f]{6}$")

UNIT_SHAPES = {
    "Kapsel": "kapsel", "Softgel": "softgel", "Tablette": "oblong", "Tropfen": "tropfen",
    "ml": "tropfen", "Messlöffel": "pulver", "Gramm": "pulver", "Beutel": "pulver",
}

# (Suchmuster im Namen, Form oder None, Farbe 1, Farbe 2) - der erste Treffer gilt
KNOWN = [
    (r"omega|fisch|krill|algen", "softgel", "#e8961e", "#f6c767"),
    (r"creatin|kreatin", None, "#f3efe6", "#e4ddcf"),
    (r"hyaluron|kollagen|collagen", None, "#ecd6cf", "#f3e5de"),
    (r"daily", "softgel", "#e8641b", "#ff9d45"),
    (r"multi|vitamins|vitamine\b", None, "#e76631", "#ffd27a"),
    (r"\bd3|vitamin d", None, "#f2b134", "#fff1c9"),
    (r"\bk2|\bb12|b-komplex|vitamin b", None, "#c43d55", "#f7d3d6"),
    (r"vitamin c|ascorbin", None, "#f08a24", "#ffe3b8"),
    (r"magnes", None, "#6fa58a", "#eef4ea"),
    (r"zink|zinc", None, "#7f93a6", "#e8edf1"),
    (r"eisen|iron", None, "#8d3b2f", "#d98a6c"),
    (r"ashwa|kurkuma|curcum|ingwer", None, "#b9822f", "#ecd9a8"),
    (r"melatonin|schlaf|gaba|theanin", None, "#5a5fa8", "#d9daf0"),
]
FALLBACK = [
    ("#e76631", "#fbeee0"), ("#4785ad", "#e6eff4"), ("#659468", "#edf3e6"),
    ("#c95771", "#f9e6e6"), ("#efa12f", "#fff3da"), ("#7a68a6", "#ece8f4"),
]
# Diese Formen haben nur eine Farbe
SINGLE = {"softgel", "tablette", "oblong", "tropfen"}


def look(sup: dict) -> dict:
    """{"shape", "color", "color2"} fuer eine Zeile aus supplements (mit id, name, unit)."""
    name = (sup.get("name") or "").lower()
    shape = UNIT_SHAPES.get(sup.get("unit") or "", "kapsel")
    color, color2 = FALLBACK[(sup.get("id") or 0) % len(FALLBACK)]
    for pattern, known_shape, first, second in KNOWN:
        if re.search(pattern, name):
            shape, color, color2 = known_shape or shape, first, second
            break
    return {
        "shape": sup["shape"] if sup.get("shape") in SHAPE_KEYS else shape,
        "color": sup["color"] if COLOR_RE.match(sup.get("color") or "") else color,
        "color2": sup["color2"] if COLOR_RE.match(sup.get("color2") or "") else color2,
    }


def pieces(amount: float, unit: str) -> int:
    """So viele Pillen liegen fuer eine Einnahme in der Schale (5 g Pulver = 1 Loeffel)."""
    if unit in ("Gramm", "ml", "Messlöffel", "Beutel"):
        return 1
    return max(1, min(6, round(amount)))


def clean(shape: str, color: str, color2: str) -> tuple[str, str, str]:
    """Formularwerte pruefen; Ungueltiges wird leer (= automatisch)."""
    color, color2 = color.strip().lower(), color2.strip().lower()
    return (
        shape if shape in SHAPE_KEYS else "",
        color if COLOR_RE.match(color) else "",
        color2 if COLOR_RE.match(color2) else "",
    )
