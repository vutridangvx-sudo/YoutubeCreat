#!/usr/bin/env python3
"""
Unified Editorial Motion & Visual Design Tokens (`motion_tokens.py`)

Single Source of Truth for physics-based easing curves, archetype color systems,
and broadcast film-finish parameters shared across `web_graphics.py`,
`doc_renderer.py`, `remotion_renderer.py`, `hyperframes_renderer.py`, and
`depth_parallax.py`.
"""

from __future__ import annotations

import math
import re
from typing import Any


SPRING_PRESETS: dict[str, dict[str, float]] = {
    "broadcast_snappy": {"stiffness": 240.0, "damping": 26.0, "mass": 1.0},
    "editorial_calm": {"stiffness": 140.0, "damping": 22.0, "mass": 1.0},
    "cosmos_drift": {"stiffness": 70.0, "damping": 18.0, "mass": 1.2},
    "counter_pop": {"stiffness": 310.0, "damping": 24.0, "mass": 0.9},
}

CSS_EASINGS: dict[str, str] = {
    "editorial_out": "cubic-bezier(0.16, 1, 0.3, 1)",
    "broadcast_in_out": "cubic-bezier(0.65, 0, 0.35, 1)",
    "cosmos_gentle": "cubic-bezier(0.22, 1, 0.36, 1)",
}

ARCHETYPE_TOKENS: dict[str, dict[str, Any]] = {
    "editorial_commentary": {
        "bg": "#F3EEE4",
        "surface": "#FBF8F1",
        "text": "#18181B",
        "muted": "#57534E",
        "accent": "#9A5B13",
        "danger": "#B91C1C",
        "positive": "#1F5C43",
        "spring": "broadcast_snappy",
        "film_grain_opacity": 0.03,
    },
    "map_motion_doc": {
        "bg": "#F3EEE4",
        "surface": "#FBF8F1",
        "text": "#18181B",
        "muted": "#57534E",
        "accent": "#1E3A5F",
        "danger": "#B91C1C",
        "positive": "#1F5C43",
        "spring": "editorial_calm",
        "film_grain_opacity": 0.03,
    },
    "explainer_motion_2d": {
        "bg": "#F3EEE4",
        "surface": "#FBF8F1",
        "text": "#18181B",
        "muted": "#57534E",
        "accent": "#1E3A5F",
        "danger": "#B91C1C",
        "positive": "#1F5C43",
        "spring": "cosmos_drift",
        "film_grain_opacity": 0.025,
    },
    "documentary_broll": {
        "bg": "#F3EEE4",
        "surface": "#FBF8F1",
        "text": "#18181B",
        "muted": "#57534E",
        "accent": "#9A5B13",
        "danger": "#B91C1C",
        "positive": "#1F5C43",
        "spring": "editorial_calm",
        "film_grain_opacity": 0.035,
    },
    "illustrated_storytelling": {
        "bg": "#F3EEE4",
        "surface": "#FBF8F1",
        "text": "#18181B",
        "muted": "#57534E",
        "accent": "#9A5B13",
        "danger": "#B91C1C",
        "positive": "#1F5C43",
        "spring": "editorial_calm",
        "film_grain_opacity": 0.04,
    },
}


def spring_ease(t: float, preset: str = "editorial_calm") -> float:
    """Evaluate a critically/under-damped spring curve mapped cleanly to [0.0, 1.0]."""
    x = max(0.0, min(1.0, float(t)))
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    cfg = SPRING_PRESETS.get(preset, SPRING_PRESETS["editorial_calm"])
    omega = math.sqrt(cfg["stiffness"] / cfg["mass"])
    zeta = cfg["damping"] / (2.0 * math.sqrt(cfg["stiffness"] * cfg["mass"]))
    # Normalize over a 1.0s physical horizon
    tau = x * 1.15
    if zeta < 1.0:
        wd = omega * math.sqrt(1.0 - zeta * zeta)
        val = 1.0 - math.exp(-zeta * omega * tau) * (
            math.cos(wd * tau) + (zeta / math.sqrt(1.0 - zeta * zeta)) * math.sin(wd * tau)
        )
    else:
        val = 1.0 - math.exp(-omega * tau) * (1.0 + omega * tau)
    return max(0.0, min(1.05, val))


# "2004年" is a date, "2,000年間 / 1,200年前" is a quantity.
_CALENDAR_YEAR_SUFFIX_RE = re.compile(r"^\s*年(?!間|前|後|分|以上|以下|未満|ぶり|超|もの|の歴史|連続)")
_CALENDAR_YEAR_PREFIX_RE = re.compile(r"(?:^|\s)(?:năm|西暦|anno|rok|jahr)\s*$", re.IGNORECASE)


def is_calendar_year(value: Any, decimals: int = 0, prefix: str = "", suffix: str = "") -> bool:
    """True when a counter value is a calendar year: no thousands separator, no 0→2004 roll-up."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(num) or num != int(num) or not 1000 <= num <= 2999:
        return False
    return bool(
        _CALENDAR_YEAR_SUFFIX_RE.match(str(suffix or ""))
        or _CALENDAR_YEAR_PREFIX_RE.search(str(prefix or ""))
    )


def smoothstep_ease(t: float) -> float:
    x = max(0.0, min(1.0, float(t)))
    return x * x * (3.0 - 2.0 * x)


def get_archetype_tokens(archetype: str) -> dict[str, Any]:
    key = (archetype or "editorial_commentary").strip().lower()
    base = dict(ARCHETYPE_TOKENS.get(key, ARCHETYPE_TOKENS["editorial_commentary"]))
    base["archetype"] = key if key in ARCHETYPE_TOKENS else "editorial_commentary"
    base["css_easings"] = dict(CSS_EASINGS)
    return base


def export_css_tokens(archetype: str = "editorial_commentary") -> str:
    tk = get_archetype_tokens(archetype)
    return "\n".join(
        [
            ":root {",
            f"  --svp-bg: {tk['bg']};",
            f"  --svp-surface: {tk['surface']};",
            f"  --svp-text: {tk['text']};",
            f"  --svp-muted: {tk['muted']};",
            f"  --svp-accent: {tk['accent']};",
            f"  --svp-danger: {tk['danger']};",
            f"  --svp-positive: {tk['positive']};",
            f"  --svp-grain-opacity: {tk['film_grain_opacity']};",
            f"  --svp-ease-out: {CSS_EASINGS['editorial_out']};",
            "}",
        ]
    )
