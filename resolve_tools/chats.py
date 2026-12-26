"""Follow a Claude Code chat in the app: what it says, thinks, does and looks at.

    resolve-editor desk chats          recent chats about this project, as JSON
    resolve-editor desk chat ID        what is in one, as JSON; give the "marks" of the last answer on standard input for only what is new

Claude Code keeps each chat as a file of JSON lines in ~/.claude/projects, one folder per folder it was started in.
These are only read, never changed. Pictures inside a chat are copied to <cache>/desk/_chats so the app can show them.
The format is Claude Code's own and can change, so anything not understood is skipped.
"""

from __future__ import annotations

import base64
import hashlib
import json
import mmap
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from resolve_tools import cache
from resolve_tools.media import IMAGE_SUFFIXES, MediaError, grab_frame

RECENT = 14 * 86400         # seconds; older chats are not listed, and their copied pictures are deleted
TAIL = 60_000_000           # bytes read of a long chat when it is first opened
MOST = 400                  # events in one answer
SHOWN = 60                  # pictures and videos listed
WORDS = 6000                # characters kept of one message or thought
OUTPUT = 3000               # characters kept of a command or its output
VIDEOS = {".mp4", ".mov", ".m4v"}
WANTED = (b'"type":"assistant"', b'"type":"user"', b'"queued_command"')
MADE_IN = re.compile(r"\b(studies|footage|edits)/([a-z0-9][a-z0-9-]*)")
MEDIA = re.compile(r"/[^\s'\"`<>|*?$(){}\[\]:,]+?\.(?:jpe?g|png|webp|mp4|mov|m4v)\b", re.I)
LINK = re.compile(r"https?://[^\s<>\"')]+")
NOT_THE_USERS = re.compile(r"<(system-reminder|ide_[a-z_]+)\b.*?</\1>", re.S)
SAFE = re.compile(r"[A-Za-z0-9-]{8,64}")


def store() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser() / "projects"


def _files() -> list[tuple[Path, bool]]:
    """Every recent chat started in this project or in a folder above it, and whether it was in the project."""
    root, home, found = cache.find_project_root().resolve(), Path.home().resolve(), []
    named = lambda path: re.sub(r"[^A-Za-z0-9]", "-", str(path))
    folders = [(store() / named(root), True), *((p, True) for p in store().glob(named(root) + "--*")),
               *((store() / named(p), False) for p in root.parents if p != home and p.is_relative_to(home))]
    for folder, ours in folders:
        for file in folder.glob("*.jsonl") if folder.is_dir() else ():
            if SAFE.fullmatch(file.stem) and time.time() - file.stat().st_mtime < RECENT:
                found.append((file, ours))
    return sorted(found, key=lambda f: -f[0].stat().st_mtime)


def _open(file: Path) -> mmap.mmap | bytes:
    with file.open("rb") as f:
        return mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) if file.stat().st_size else b""


def _title(data: mmap.mmap | bytes) -> str:
    for kind, key in ((b'"type":"custom-title"', "customTitle"), (b'"type":"ai-title"', "aiTitle")):
        at = data.rfind(kind)
        if at >= 0:
            stop = data.find(b"\n", at)
            try:
                return str(json.loads(data[data.rfind(b"\n", 0, at) + 1:stop if stop >= 0 else len(data)])[key])
            except (ValueError, KeyError):
                pass
    return "Untitled chat"


def listing(limit: int = 15) -> list[dict[str, Any]]:
    """Recent chats about this project, the latest first. A chat from a folder above counts only if it names this one."""
    name, found = cache.find_project_root().name.encode(), []
    for file, ours in _files():
        data = _open(file)
        if data and (ours or data.find(name) >= 0):
            found.append({"chat": file.stem, "title": _title(data), "file": str(file), "at": file.stat().st_mtime})
        if len(found) == limit:
            break
    return found


# ---------------------------------------------------------------- one chat

def _short(text: str, most: int) -> str:
    text = text.strip()
    return text if len(text) <= most else text[:most].rstrip() + " ..."


def _when(entry: dict[str, Any]) -> float:
    try:
        return datetime.fromisoformat(str(entry.get("timestamp")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _step(name: str, given: dict[str, Any]) -> tuple[str, str]:
    """A tool call in plain words, and what was asked in full."""
    base = lambda key: Path(str(given.get(key, ""))).name
    if name == "Read":
        return f"Reading {base('file_path')}", str(given.get("file_path", ""))
    known = {"Write": f"Writing {base('file_path')}", "Edit": f"Changing {base('file_path')}", "NotebookEdit": f"Changing {base('notebook_path')}",
             "Skill": f"Using the skill {given.get('skill', '')}", "WebSearch": f"Searching the web: {given.get('query', '')}", "WebFetch": f"Reading {given.get('url', '')}",
             "Grep": f"Searching for {given.get('pattern', '')}", "Glob": f"Looking for {given.get('pattern', '')}", "ToolSearch": "Loading tools", "AskUserQuestion": "Asking you a question",
             "Agent": f"Helper: {given.get('description', '')}", "Task": f"Helper: {given.get('description', '')}", "Bash": given.get("description") or "Running a command"}
    text = known.get(name) or str(given.get("description") or given.get("intro") or name.split("__")[-1].replace("_", " ").capitalize())
    if name == "AskUserQuestion":
        asked = [q for q in given.get("questions") or [] if isinstance(q, dict)]
        return text, "\n\n".join("\n".join([str(q.get("question", "")), *(f"- {o.get('label', '')}" for o in q.get("options") or [] if isinstance(o, dict))]) for q in asked)
    full = given.get("command") or given.get("content") or given.get("new_string") or given.get("prompt") or (json.dumps(given, ensure_ascii=False, indent=1) if given else "")
    return _short(text, 300), _short(str(full), OUTPUT)


class _Reader:
    def __init__(self, chat: str, marks: dict[str, Any]):
        self.shelf = cache.cache_root() / "desk" / "_chats" / chat
        self.marks = {"at": dict(marks.get("at") or {}), "folders": list(marks.get("folders") or []), "links": list(marks.get("links") or []), "loose": list(marks.get("loose") or []),
                      "reading": dict(marks.get("reading") or {})}
        self.events: list[dict[str, Any]] = []

    def lines(self, file: Path) -> list[bytes]:
        """The whole lines added since last time. A line still being written waits for the next call."""
        size, start = file.stat().st_size, self.marks["at"].get(file.name)
        fresh = not isinstance(start, int) or not 0 <= start <= size
        if fresh:
            start = max(0, size - TAIL)
        with file.open("rb") as f:
            f.seek(start)
            data = f.read()
        stop = data.rfind(b"\n") + 1
        self.marks["at"][file.name] = start + stop
        return data[:stop].split(b"\n")[1 if fresh and start else 0:]

    def notice(self, text: str) -> None:
        """Remember what this chat works on: folders of this project, and pictures and videos anywhere."""
        for kind, slug in MADE_IN.findall(text):
            if f"{kind}/{slug}" not in self.marks["folders"] and (cache.cache_root() / kind / slug).is_dir():
                self.marks["folders"].append(f"{kind}/{slug}")
        for path in MEDIA.findall(text):
            if path not in self.marks["loose"] and os.path.isfile(path):
                self.marks["loose"] = [*self.marks["loose"], path][-SHOWN:]

    def picture(self, block: dict[str, Any], name: str, t: float = 0.0, original: str | None = None) -> str | None:
        """The file Claude opened if it has not changed since, or else a copy of what it saw."""
        if original and os.path.isfile(original) and os.path.getmtime(original) <= t + 1:
            return original
        source = block.get("source") or {}
        if source.get("type") != "base64":
            return None
        file = self.shelf / f"{re.sub(r'[^A-Za-z0-9_-]', '', name)}.{'png' if source.get('media_type') == 'image/png' else 'jpg'}"
        try:
            if not file.exists():
                self.shelf.mkdir(parents=True, exist_ok=True)
                file.write_bytes(base64.b64decode(source["data"]))
                os.utime(file, (t, t)) if t else None
        except (OSError, ValueError, KeyError):
            return None
        return str(file)

    def read(self, file: Path, helper: str | None = None) -> None:
        for line in self.lines(file):
            if not any(w in line for w in WANTED):
                continue
            try:
                self.entry(json.loads(line), helper)
            except (ValueError, TypeError, AttributeError, KeyError):
                continue

    def entry(self, e: dict[str, Any], helper: str | None) -> None:
        t, key = _when(e), str(e.get("uuid") or "")
        add = lambda kind, n=0, **more: self.events.append({"id": f"{key}-{n}", "t": t, "kind": kind, **({"helper": helper} if helper else {}), **more})
        if e.get("type") == "attachment":                           # a message sent while Claude was working
            sent = e.get("attachment") or {}
            if sent.get("type") == "queued_command" and (sent.get("origin") or {}).get("kind") == "human":
                self.user(sent.get("prompt"), add, key, t)
            return
        message = e.get("message") or {}
        content = message.get("content")
        if e.get("type") == "user":
            results = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"] if isinstance(content, list) else []
            for n, block in enumerate(results):
                inside = block.get("content")
                inside = [{"type": "text", "text": inside}] if isinstance(inside, str) else [b for b in inside or [] if isinstance(b, dict)]
                text = "\n".join(str(b.get("text", "")) for b in inside if b.get("type") == "text")
                self.notice(text)
                original = self.marks["reading"].pop(str(block.get("tool_use_id")), None)
                shown = [p for i, b in enumerate(inside) if b.get("type") == "image" and (p := self.picture(b, f"{block.get('tool_use_id', key)}-{i}", t, original))]
                add("result", n, step=block.get("tool_use_id"), text=_short(NOT_THE_USERS.sub("", text), OUTPUT), bad=bool(block.get("is_error")), pictures=shown)
            if not results and not helper and not e.get("isMeta") and not e.get("isCompactSummary"):
                stopped = isinstance(content, list) and any(str(b.get("text", "")).startswith("[Request interrupted") for b in content if isinstance(b, dict))
                if stopped:
                    add("rest", text="You stopped it")
                elif (e.get("origin") or {}).get("kind") == "human":
                    self.user(content, add, key, t)
        elif e.get("type") == "assistant":
            for n, block in enumerate(b for b in content or [] if isinstance(b, dict)):
                if block.get("type") == "text" and block["text"].strip():
                    self.notice(block["text"])
                    add("say", n, text=_short(block["text"], WORDS))
                elif block.get("type") == "thinking" and str(block.get("thinking", "")).strip():
                    add("think", n, text=_short(block["thinking"], WORDS))
                elif block.get("type") == "tool_use":
                    given = block.get("input") if isinstance(block.get("input"), dict) else {}
                    self.notice(json.dumps(given, ensure_ascii=False))
                    if Path(str(given.get("file_path", ""))).suffix.lower() in IMAGE_SUFFIXES:
                        self.marks["reading"][str(block.get("id"))] = given["file_path"]
                    text, full = _step(str(block.get("name")), given)
                    add("do", n, step=block.get("id"), tool=block.get("name"), text=text, full=full)
            if message.get("stop_reason") == "end_turn" and not helper:
                add("rest", 99, text="Finished its turn")

    def user(self, content: Any, add: Any, key: str, t: float) -> None:
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else [b for b in content or [] if isinstance(b, dict)]
        text = NOT_THE_USERS.sub("", "\n".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")).strip()
        shown = [p for i, b in enumerate(blocks) if b.get("type") == "image" and (p := self.picture(b, f"{key}-{i}", t))]
        for link in (found.rstrip(".,;:!?") for found in LINK.findall(text)):
            if link not in self.marks["links"]:
                self.marks["links"].append(link)
        if text or shown:
            add("you", text=_short(text, WORDS), pictures=shown)

    def media(self, since: float) -> list[dict[str, Any]]:
        """What the chat made or looked at, the newest first, then the videos it studies."""
        root, seen, studied = cache.cache_root(), {}, {}
        for where in self.marks["folders"]:
            for path in (root / where).rglob("*") if MADE_IN.fullmatch(where) else ():
                kind = "video" if path.suffix.lower() in VIDEOS else "picture" if path.suffix.lower() in IMAGE_SUFFIXES else None
                if not kind or ".part" in path.name or not path.is_file():
                    continue
                if kind == "video" and where.startswith("studies/") and path.stem == "source":
                    studied[str(path)] = {"path": str(path), "kind": kind, "t": path.stat().st_mtime, "reference": True, "label": "Reference video"}
                elif path.stat().st_mtime >= since:
                    seen[str(path)] = (path, kind)
        for given in self.marks["loose"]:
            path = Path(given)
            if given not in studied and path.is_file():
                seen[given] = (path, "video" if path.suffix.lower() in VIDEOS else "picture")
        for path in self.shelf.glob("*.*") if self.shelf.is_dir() else ():
            seen[str(path)] = (path, "picture")
        rows = [{"path": p, "kind": kind, "t": path.stat().st_mtime, "label": "Looked at by Claude" if path.parent == self.shelf else path.name} for p, (path, kind) in seen.items()]
        rows = [*studied.values(), *sorted(rows, key=lambda r: -r["t"])[:SHOWN]]
        for row in [r for r in rows if r["kind"] == "video"][:12]:
            row["poster"] = self.poster(Path(row["path"]))
        return rows

    def poster(self, video: Path) -> str | None:
        out = self.shelf / "posters" / f"{hashlib.sha1(f'{video}{video.stat().st_mtime_ns}'.encode()).hexdigest()[:16]}.jpg"
        if not out.exists():
            out.parent.mkdir(parents=True, exist_ok=True)
            try:
                grab_frame(video, 1.0, out, 240)
            except (MediaError, OSError):           # still being written, or shorter than that
                return None
        return str(out)


def _began(file: Path) -> float:
    """When the chat started."""
    with file.open("rb") as f:
        for line in f.readlines(400_000):
            try:
                at = _when(json.loads(line))
            except ValueError:
                continue
            if at:
                return at
    return 0.0


def _opening(file: Path, chat: str) -> tuple[list[dict[str, Any]], list[str]]:
    """The user's first request and its links, however long the chat has become."""
    reader = _Reader(chat, {})
    with file.open("rb") as f:
        for line in f.readlines(2_000_000):
            if b'"type":"user"' in line:
                try:
                    reader.entry(json.loads(line), None)
                except (ValueError, TypeError, AttributeError, KeyError):
                    continue
                if asked := [e for e in reader.events if e["kind"] == "you"]:
                    return asked[:1], reader.marks["links"]
    return [], []


def follow(chat: str, marks: dict[str, Any] | None = None) -> dict[str, Any]:
    """The events since those marks, oldest first, and everything there is to look at."""
    file = next((f for f, _ in _files() if f.stem == chat), None)
    if file is None:
        raise ValueError(f"No recent chat {chat!r}. See: resolve-editor desk chats")
    reader = _Reader(chat, marks or {})
    first, links = ([], []) if marks else _opening(file, chat)
    reader.marks["links"] += [link for link in links if link not in reader.marks["links"]]
    reader.read(file)
    for helper in sorted((file.with_suffix("") / "subagents").glob("agent-*.jsonl")):
        reader.read(helper, helper.stem)
    reader.events.sort(key=lambda e: e["t"])
    events = reader.events[-MOST:]
    events = [e for e in first if all(e["id"] != other["id"] for other in events)] + events
    return {"chat": chat, "title": _title(_open(file)), "at": file.stat().st_mtime, "events": events, "media": reader.media(_began(file)), "links": reader.marks["links"],
            "marks": reader.marks}


def tidy() -> None:
    """Delete pictures copied from chats that are no longer listed. The chats themselves are never touched."""
    shelf = cache.cache_root() / "desk" / "_chats"
    for folder in shelf.iterdir() if shelf.is_dir() else ():
        if folder.is_dir() and SAFE.fullmatch(folder.name) and time.time() - folder.stat().st_mtime > RECENT:
            shutil.rmtree(folder, ignore_errors=True)
