"""The live log: what the tools are doing now, one JSON object per line, for the desk app to follow.

`recorded()` wraps a command, so its printed lines reach the log as well as the terminal. A log that
cannot be written never stops the command. The file is <cache>/activity.jsonl and trims itself.

    {"t": 1766640000.1, "run": "a1b2c3", "kind": "start", "film": "demo", "text": "edit render demo --draft"}

Kinds: start, line, picture, video, end (with "code"), say (a message from Claude), saved (the user's own changes).
"""

from __future__ import annotations

import json
import re
import signal
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from resolve_tools import cache
from resolve_tools.media import IMAGE_SUFFIXES

BIGGEST = 2_000_000         # bytes; past this the older half is dropped
MADE = re.compile(r"^\s*(?:Pictures|Video|Check|Measured):\s+(/.+?|[A-Za-z]:\\.+?)(?:\s{2,}\(.*\))?$")


def log_file() -> Path:
    return cache.cache_root() / "activity.jsonl"


def write(kind: str, text: str = "", film: str | None = None, run: str | None = None, **more: Any) -> None:
    file = log_file()
    if not file.parent.is_dir():            # nothing has been made here yet, so there is nothing to follow
        return
    entry = {"t": round(time.time(), 2), "run": run, "kind": kind, "film": film, "text": text, **more}
    try:
        if file.exists() and file.stat().st_size > BIGGEST:
            lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
            spare = file.with_name("activity.part")
            spare.write_text("\n".join(lines[len(lines) // 2:]) + "\n", encoding="utf-8")
            spare.replace(file)
        with file.open("a", encoding="utf-8") as out:
            out.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def read(last: int = 200) -> list[dict[str, Any]]:
    if not log_file().is_file():
        return []
    found = []
    for line in log_file().read_text(encoding="utf-8", errors="replace").splitlines()[-last:]:
        try:
            found.append(json.loads(line))
        except ValueError:                  # a line cut short by a crash
            continue
    return found


class _Both:
    """A text stream that also hands every finished line to the log."""

    def __init__(self, stream: Any, film: str | None, run: str):
        self.stream, self.film, self.run, self.rest = stream, film, run, ""

    def write(self, text: str) -> int:
        self.stream.write(text)
        self.rest += text
        while "\n" in self.rest:
            line, self.rest = self.rest.split("\n", 1)
            self._keep(line)
        return len(text)

    def _keep(self, line: str) -> None:
        if not line.strip():
            return
        made = MADE.match(line)
        if made:
            kind = "picture" if Path(made[1]).suffix.lower() in IMAGE_SUFFIXES else "video"
            write(kind, Path(made[1]).name, self.film, self.run, path=made[1])
        else:
            write("line", line.strip()[:400], self.film, self.run)

    def flush(self) -> None:
        self.stream.flush()

    def __getattr__(self, name: str) -> Any:
        return getattr(self.stream, name)


@contextmanager
def recorded(command: str, film: str | None = None) -> Iterator[dict[str, Any]]:
    """Log a command from start to end. Put its exit code in the dictionary this gives you."""
    run, done, out, err = uuid.uuid4().hex[:8], {"code": 1}, sys.stdout, sys.stderr
    if threading.current_thread() is threading.main_thread():      # stopped from the app: leave through the end below, not in the middle
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    write("start", command, film, run)
    sys.stdout, sys.stderr = _Both(out, film, run), _Both(err, film, run)
    try:
        yield done
    except (KeyboardInterrupt, SystemExit):
        done["code"] = 130
        raise
    finally:
        sys.stdout, sys.stderr = out, err
        write("end", command, film, run, code=done["code"])
