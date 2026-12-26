"""Turns a font file and a size in pixels into the numbers Fusion's Text+ wants. Measured on Resolve 21.2.1. Needs Pillow."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

EM = 0.8        # Text+ draws a line as tall as 0.8 x Size x frame width, whatever the font


@lru_cache(None)
def _face(path: str):
    from PIL import ImageFont

    font = ImageFont.truetype(path, 1000)
    return font, font.getname(), sum(font.getmetrics()) / 1000


def fit(path: str, pixels: float, width: int, gap: float = 0.0) -> dict[str, Any]:
    """Size and spacing for type of `pixels` on a frame `width` wide. `gap` is extra space between letters, in pixels."""
    _, name, line = _face(path)
    size = pixels * line / EM / width
    return {"size": round(size, 6), "font": name, "tracking": round(1 + gap / (size * width), 4)}


def length(path: str, text: str, pixels: float, gap: float = 0.0) -> float:
    return _face(path)[0].getlength(text) * pixels / 1000 + gap * max(len(text) - 1, 0)


def rise(path: str, text: str, pixels: float) -> float:
    """How far the middle of these letters sits below the middle of a capital, in pixels. Text+ lines up on capitals."""
    font = _face(path)[0]
    a, b = font.getbbox(text or "H"), font.getbbox("H")
    return ((a[1] + a[3]) - (b[1] + b[3])) / 2 * pixels / 1000


def middle(path: str, pixels: float, y: float, anchor: str) -> float:
    """Pillow's way of placing a line ("m" its middle, "s" its baseline) turned into the middle of its capitals."""
    font = _face(path)[0]
    up, down = font.getmetrics()
    top, bottom = font.getbbox("H")[1::2]
    line = {"m": (up + down) / 2, "s": up}[anchor]
    return y + ((top + bottom) / 2 - line) * pixels / 1000
