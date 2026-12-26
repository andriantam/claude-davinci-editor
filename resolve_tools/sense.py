"""What pictures show and what sounds are, worked out on this Mac by Apple's Vision and SoundAnalysis (see sense.swift).

Nothing is installed or sent anywhere. The helper is compiled once into <cache>/tools/. On other systems, or without
the Swift compiler, `ready()` is False and everything here returns nothing: names, speech and looking still work.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any

from resolve_tools import cache
from resolve_tools.media import MediaError, ffmpeg

SOURCE = Path(__file__).with_name("sense.swift")


@lru_cache(maxsize=4)
def _helper(root: Path) -> Path | None:
    if sys.platform != "darwin" or not shutil.which("swiftc"):
        return None
    made = root / "tools" / f"sense-{hashlib.sha1(SOURCE.read_bytes()).hexdigest()[:10]}"
    if not made.exists():
        made.parent.mkdir(parents=True, exist_ok=True)
        part = made.with_name(f"{made.name}.{os.getpid()}")
        done = subprocess.run(["swiftc", "-O", str(SOURCE), "-o", str(part)], capture_output=True, text=True)
        if done.returncode:                             # an old system without these frameworks
            return None
        part.replace(made)
    return made


def ready() -> bool:
    return _helper(cache.cache_root()) is not None


def _ask(*args: str, given: str | None = None) -> list[dict[str, Any]]:
    helper = _helper(cache.cache_root())
    if helper is None:
        return []
    done = subprocess.run([str(helper), *args], input=given, capture_output=True, text=True, errors="replace")
    if done.returncode:
        raise MediaError(f"The picture and sound helper failed: {done.stderr.strip()[-300:]}")
    return [json.loads(line) for line in done.stdout.splitlines() if line]


def look(pictures: list[Path]) -> list[dict[str, Any]]:
    """For every picture: `labels` (the whole view), `parts` (small things, often wrong), `faces`, `people`, `text`, `beauty`."""
    return _ask("look", given="\n".join(map(str, pictures))) if pictures else []


def hear(path: str | Path) -> list[dict[str, float]]:
    """The sounds in each second of a film or sound file, with how sure the listener is."""
    if not ready():
        return []
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "sound.wav"
        ffmpeg("-v", "error", "-i", path, "-vn", "-ac", 1, "-ar", 48000, wav)
        return [second["sounds"] for second in _ask("hear", str(wav))]


@lru_cache(maxsize=1)
def vocabulary() -> frozenset[str]:
    """Every picture label there is, so that "no picture of a bus" can be told from "cannot know"."""
    found = _ask("words")
    return frozenset(found[0]["look"]) if found else frozenset()
