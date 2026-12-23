"""Colour conversion between SDR and HDR, and an optional light grade.

HDR edits use HLG (BT.2100, 1000 nits, BT.2020 colours), the format iPhones record and play.
The conversions follow the published standards, so ungraded footage keeps the look the camera
recorded. A grade is applied only when the edit file asks for one. Results are written as .cube files for ffmpeg.

SDR white sits at 203 nits, which is 75% HLG signal (ITU-R BT.2408).
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Callable

Rgb = tuple[float, float, float]
PEAK, WHITE, GAMMA = 1000.0, 203.0, 1.2
LUMA_2020 = (0.2627, 0.6780, 0.0593)
LUMA_709 = (0.2126, 0.7152, 0.0722)
TO_2020 = ((0.6274, 0.3293, 0.0433), (0.0691, 0.9195, 0.0114), (0.0164, 0.0880, 0.8956))
TO_709 = ((1.6605, -0.5876, -0.0728), (-0.1246, 1.1329, -0.0083), (-0.0182, -0.1006, 1.1187))
EXPOSURE, KNEE = 0.80, 0.35  # SDR version: overall level, and where highlights start to ease off


def _matrix(m, rgb: Rgb) -> Rgb:
    return tuple(sum(a * b for a, b in zip(row, rgb)) for row in m)  # type: ignore[return-value]


def _luma(rgb: Rgb) -> float:
    return sum(a * b for a, b in zip(LUMA_2020, rgb))


def pq_to_nits(v: float) -> float:
    m1, m2, c1, c2, c3 = 2610 / 16384, 2523 / 32, 3424 / 4096, 2413 / 128, 2392 / 128
    p = max(v, 0.0) ** (1 / m2)
    return 10000 * (max(p - c1, 0.0) / (c2 - c3 * p)) ** (1 / m1)


def _hlg_curve(e: float) -> float:
    e = min(max(e, 0.0), 1.0)
    return math.sqrt(3 * e) if e <= 1 / 12 else 0.17883277 * math.log(12 * e - 0.28466892) + 0.55991073


def _hlg_inverse(v: float) -> float:
    return v * v / 3 if v <= 0.5 else (math.exp((v - 0.55991073) / 0.17883277) + 0.28466892) / 12


def nits_to_hlg(nits: Rgb) -> Rgb:
    """BT.2020 light on a 1000-nit display -> HLG signal."""
    y = max(_luma(nits) / PEAK, 1e-9) ** ((1 - GAMMA) / GAMMA)
    return tuple(_hlg_curve(c / PEAK * y) for c in nits)  # type: ignore[return-value]


def hlg_to_nits(signal: Rgb) -> Rgb:
    scene = tuple(_hlg_inverse(c) for c in signal)
    y = max(_luma(scene), 1e-9) ** (GAMMA - 1)  # type: ignore[arg-type]
    return tuple(PEAK * c * y for c in scene)  # type: ignore[return-value]


def pq_to_hlg(signal: Rgb) -> Rgb:
    return nits_to_hlg(tuple(pq_to_nits(c) for c in signal))  # type: ignore[arg-type]


def sdr_to_hlg(signal: Rgb) -> Rgb:
    return nits_to_hlg(_matrix(TO_2020, tuple(WHITE * max(c, 0.0) ** 2.4 for c in signal)))  # type: ignore[arg-type]


def _ease(x: float) -> float:
    """Straight up to KNEE, then a smooth curve that reaches 1 at the HDR peak."""
    limit = EXPOSURE * PEAK / WHITE
    if x <= KNEE:
        return x
    t, slope = min((x - KNEE) / (limit - KNEE), 1.0), (limit - KNEE) / (1 - KNEE)
    return KNEE + (1 - KNEE) * slope * t / (1 + (slope - 1) * t)


def hlg_to_sdr(signal: Rgb) -> Rgb:
    """Tone-map for ordinary screens. Highlights ease into white and lose colour as they do,
    because the curve works on each BT.2020 channel, so bright areas never look over-saturated."""
    rgb = _matrix(TO_709, tuple(_ease(EXPOSURE * c / WHITE) for c in hlg_to_nits(signal)))  # type: ignore[arg-type]
    grey = sum(a * b for a, b in zip(LUMA_709, rgb))
    low = min(rgb)
    if low < 0 < grey:  # outside Rec.709: pull towards grey just enough to fit
        keep = grey / (grey - low)
        rgb = tuple(grey + (c - grey) * keep for c in rgb)  # type: ignore[assignment]
    return tuple(min(max(c, 0.0), 1.0) ** (1 / 2.4) for c in rgb)  # type: ignore[return-value]


def pq_to_sdr(signal: Rgb) -> Rgb:
    return hlg_to_sdr(pq_to_hlg(signal))


CONVERSIONS: dict[str, Callable[[Rgb], Rgb]] = {
    "pq_to_hlg": pq_to_hlg, "sdr_to_hlg": sdr_to_hlg, "hlg_to_sdr": hlg_to_sdr, "pq_to_sdr": pq_to_sdr,
}


# ---------------------------------------------------------------- grading

GRADE_LIMITS = {"exposure": (-1, 1), "contrast": (0.7, 1.3), "saturation": (0, 1.5), "correct": (0, 1)}
GRADE_KEYS = {"exposure": 0.0, "contrast": 1.0, "saturation": 1.0, "white": None, "correct": 0.6}


def grade_light(rgb: Rgb, grade: dict[str, Any], luma: tuple[float, float, float], peak: float) -> Rgb:
    """Grade light where 1.0 is paper white and `peak` is the brightest value the format holds.

    Balance first, then brightness and contrast on luminance alone so hues do not shift. Both fade out
    towards the peak, so highlights keep their detail. Saturation acts least on colours already strong.
    """
    look = {**GRADE_KEYS, **grade}
    if look["white"]:                       # what a white object measured: pull it towards neutral
        gains = [(1 / max(c, 0.05)) ** look["correct"] for c in look["white"]]
        level = 1 / sum(a * b * c for a, b, c in zip(luma, gains, look["white"])) * sum(a * b for a, b in zip(luma, look["white"]))
        rgb = tuple(c * g * level for c, g in zip(rgb, gains))  # type: ignore[assignment]
    y = sum(a * b for a, b in zip(luma, rgb))
    if y <= 1e-7:
        return rgb
    ease = min(max(math.log(y / 0.2) / math.log(peak / 0.2), 0.0), 1.0)   # a long fade keeps the order of tones
    ease = ease * ease * (3 - 2 * ease)
    bend = (look["contrast"] - 1) * math.log(y / 0.2)
    if bend < 0:                            # shadows deepen a little, but dark clothes keep their detail
        bend = 0.28 * math.tanh(bend / 0.28)
    y2 = y * math.exp((1 - ease) * (look["exposure"] * math.log(2) + bend))
    top, low = max(rgb), min(rgb)
    strong = (top - max(low, 0.0)) / top if top > 0 else 0.0
    sat = 1 + (look["saturation"] - 1) * (1 - 0.6 * strong)
    return tuple(max(y2 * (1 + (c / y - 1) * sat), 0.0) for c in rgb)  # type: ignore[return-value]


def grade_hlg(signal: Rgb, grade: dict[str, Any]) -> Rgb:
    light = tuple(c / WHITE for c in hlg_to_nits(signal))
    return nits_to_hlg(tuple(WHITE * c for c in grade_light(light, grade, LUMA_2020, PEAK / WHITE)))  # type: ignore[arg-type]


def grade_sdr(signal: Rgb, grade: dict[str, Any]) -> Rgb:
    light = grade_light(tuple(max(c, 0.0) ** 2.4 for c in signal), grade, LUMA_709, 1.0)  # type: ignore[arg-type]
    return tuple(min(c, 1.0) ** (1 / 2.4) for c in light)  # type: ignore[return-value]


def chain(kind: str | None, hdr: bool, grade: dict[str, Any] | None) -> tuple[str, Callable[[Rgb], Rgb]] | None:
    """The one conversion that takes a clip (HDR PQ, HDR HLG or None for SDR) to the edit's space, graded."""
    first = {("HDR PQ", True): "pq_to_hlg", ("HDR PQ", False): "pq_to_sdr", ("HDR HLG", False): "hlg_to_sdr",
             (None, True): "sdr_to_hlg"}.get((kind, hdr))
    if not grade:
        return (first, CONVERSIONS[first]) if first else None
    to_space = CONVERSIONS[first] if first else (lambda rgb: rgb)
    finish = grade_hlg if hdr else grade_sdr
    key = hashlib.sha1(json.dumps(grade, sort_keys=True).encode()).hexdigest()[:10]
    if kind and not hdr:                    # grade in HDR, then tone-map, so both versions match
        to_hlg = pq_to_hlg if kind == "HDR PQ" else (lambda rgb: rgb)
        return f"{first}-{key}", lambda rgb: hlg_to_sdr(grade_hlg(to_hlg(rgb), grade))
    return f"{first or ('hlg' if hdr else 'sdr')}-{key}", lambda rgb: finish(to_space(rgb), grade)


def cube(name: str, folder: Path, size: int = 49, convert: Callable[[Rgb], Rgb] | None = None) -> Path:
    """Write a conversion as a .cube file once, and return its path."""
    path = folder / f"{name}-v2.cube"
    if not path.exists():
        convert, steps = convert or CONVERSIONS[name], [i / (size - 1) for i in range(size)]
        rows = ("%.6f %.6f %.6f" % convert((r, g, b)) for b in steps for g in steps for r in steps)
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(f'TITLE "{name}"\nLUT_3D_SIZE {size}\n' + "\n".join(rows) + "\n", encoding="utf-8")
    return path


def hex_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def ink(value: str, hdr: bool) -> tuple[int, int, int]:
    """A text colour in the edit's own space, so white text is paper white in HDR and never glares."""
    rgb = hex_rgb(value)
    if not hdr:
        return rgb
    return tuple(round(255 * c) for c in sdr_to_hlg(tuple(c / 255 for c in rgb)))  # type: ignore
