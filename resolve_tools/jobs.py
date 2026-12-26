"""Requests sent from the Film desk page: the parts a Claude Code chat on this computer needs a command for.

    resolve-editor desk computer               this computer, this folder and where its footage lies, as files for the page
    resolve-editor desk receive ID --video PIECE...   put a video from the phone together again
    resolve-editor desk deliver ID FILE        a copy of a finished video that is small enough for a phone
    resolve-editor desk glance CHAT            what another chat on this computer is doing, for the page to show

The page and the chat reach each other through the artifact, not through here (see skills/film-desk). What belongs to a
request is kept in <cache>/desk/_jobs/ID.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from resolve_tools import cache, chats, desk
from resolve_tools.edit import EditError
from resolve_tools.footage import VIDEO_SUFFIXES
from resolve_tools.media import MediaError, ffmpeg, grab_frame, probe

ID = re.compile(r"[a-z0-9]{6,40}")
BIGGEST = 28_000_000        # bytes of a phone copy; the page can store files up to 32 MiB
GLANCES = 4                 # pictures shown of another chat
SETTLED = 15                # seconds a film must have been left alone to count as finished
LISTED = 1200               # folders of one drive offered on the page
PACKAGES = {".app", ".fcpbundle", ".photoslibrary", ".dra", ".bundle"}      # folders that are really one file
CROWDED = {"node_modules", "site-packages", "__pycache__", "Pods", "Time Machine Backups", "Backups.backupdb"}


def home(job: str) -> Path:
    if not ID.fullmatch(job or ""):
        raise EditError(f"Not a request: {job!r}")
    return cache.cache_root() / "desk" / "_jobs" / job


def _results(job: str) -> list[dict[str, Any]]:
    return cache.read_json(home(job) / "results.json") or []


def computer(seconds: float = 20) -> dict[str, Any]:
    """This computer for the page, as two files ready to be stored in the artifact: who it is, and where its footage lies."""
    root = cache.find_project_root()
    try:
        name = subprocess.run(["/usr/sbin/scutil", "--get", "ComputerName"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        name = ""
    me = {"name": name or os.uname().nodename.split(".")[0], "folder": root.name, "path": str(root), "seen": int(time.time() * 1000)}
    shelf, footage = cache.cache_root() / "desk" / "_page", places(seconds)
    cache.ensure_root()
    cache.write_json(shelf / "computer.json", me)
    cache.write_json(shelf / "footage.json", footage)
    return {**me, "project": (root / "resolve_tools" / "jobs.py").is_file(), "store": {"link/computer": str(shelf / "computer.json"), "link/footage": str(shelf / "footage.json")},
            "drives": [{"name": d["name"], "folders": len(d["folders"]), "whole": d["whole"]} for d in footage["drives"]]}


# ---------------------------------------------------------------- where footage lies

def _drives() -> list[Path]:
    shelf = Path("/Volumes")
    return sorted(p for p in shelf.iterdir() if p.is_dir() and not p.is_symlink() and not p.name.startswith(".")) if shelf.is_dir() else []


def _look(top: Path, until: float) -> dict[str, Any]:
    """Every folder with videos in or below it, and how many. The nearest folders first, for when the time runs out."""
    counts: dict[str, int] = {}
    waiting = deque([top])
    while waiting and time.monotonic() < until:
        folder, videos = waiting.popleft(), 0
        try:
            with os.scandir(folder) as rows:
                for row in rows:
                    if row.name.startswith((".", "$")) or row.name == "System Volume Information":
                        continue
                    suffix = Path(row.name).suffix.lower()
                    if row.is_dir(follow_symlinks=False):
                        if suffix not in PACKAGES and row.name not in CROWDED:
                            waiting.append(Path(row.path))
                    elif suffix in VIDEO_SUFFIXES:
                        videos += 1
        except OSError:
            continue
        if videos:
            inside = folder.relative_to(top)
            for place in [inside, *inside.parents]:
                counts[place.as_posix()] = counts.get(place.as_posix(), 0) + videos
    kept = sorted(counts, key=lambda p: (p.count("/"), p.lower()))[:LISTED]
    return {"name": top.name, "path": str(top), "whole": not waiting and len(kept) == len(counts), "folders": {p: counts[p] for p in kept}}


def places(seconds: float = 20) -> dict[str, Any]:
    """The shoots read before, and every folder with videos on the connected drives."""
    known = []
    for file in sorted((cache.cache_root() / "footage").glob("*/footage.json"), key=lambda f: -f.stat().st_mtime):
        data = cache.read_json(file) or {}
        paths = [str(Path(c["path"]).parent) for c in data.get("clips") or [] if isinstance(c, dict) and c.get("path")]
        if paths:
            top = os.path.commonpath(paths)
            known.append({"name": data.get("name") or file.parent.name, "path": top, "videos": len(paths), "here": Path(top).is_dir()})
    tops, until = [*_drives(), *(p for p in [Path.home() / "Movies"] if p.is_dir())], time.monotonic() + seconds
    with ThreadPoolExecutor(max(1, len(tops))) as pool:
        return {"known": known, "drives": [d for d in pool.map(lambda p: _look(p, until), tops) if d["folders"]]}


# ---------------------------------------------------------------- a video from the phone

def _join(parts: list[Path], out: Path) -> Path:
    """A long video comes from the phone in pieces, each a video of its own."""
    if len(parts) == 1:
        return parts[0].replace(out)
    listed = out.with_suffix(".txt")
    listed.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    ffmpeg("-f", "concat", "-safe", "0", "-i", listed, "-c", "copy", out)
    for spare in (listed, *parts):
        spare.unlink()
    return out


def receive(job: str, videos: list[list[str]], sums: list[str] | None = None) -> dict[str, Any]:
    """Each video is given as the pieces it was downloaded in, in order. The pieces are left where they are."""
    folder = home(job)
    if not videos or (sums and len(sums) != len(videos)):
        raise EditError("Give every video with --video, and one --sha for each or none.")
    folder.mkdir(parents=True, exist_ok=True)
    cache.ensure_root()
    parts = []
    for n, pieces in enumerate(videos):
        part, seen = folder / f"part-{n:02d}.mp4", hashlib.sha256()
        with part.open("wb") as out:
            for piece in pieces:
                data = Path(piece).expanduser().read_bytes()
                seen.update(data)
                out.write(data)
        parts.append(part)
        if sums and seen.hexdigest() != sums[n]:
            for spare in parts:
                spare.unlink()
            raise EditError(f"Video {n + 1} did not arrive whole. Download its pieces again.")
    video = _join(parts, folder / "reference.mp4")
    info = probe(video)
    return {"video": str(video), "seconds": round(info["duration"], 1), "width": info["width"], "height": info["height"]}


# ---------------------------------------------------------------- the finished video

def deliver(job: str, path: str, note: str = "") -> dict[str, Any]:
    """Keep the finished file where it is and make the copy the phone gets."""
    folder, file, results = home(job), Path(path).expanduser().resolve(), _results(job)
    info = probe(file)
    if not info["has_video"]:
        raise EditError(f"{file.name} has no picture.")
    folder.mkdir(parents=True, exist_ok=True)
    cache.ensure_root()
    number = len(results) + 1
    out = folder / f"result-{number}.mp4"
    seconds = max(info["duration"], 0.5)
    rate = min(8_000_000, int((BIGGEST * 0.94 - seconds * 16_000) * 8 / seconds))
    if rate < 250_000:
        raise EditError("This video is too long to send to a phone in one piece. Deliver a shorter part, and say where the full file is.")
    long = 1920 if rate >= 3_500_000 else 1280 if rate >= 1_200_000 else 854
    size = f"scale='if(gte(iw,ih),min({long},iw),-2)':'if(gte(iw,ih),-2,min({long},ih))'"
    look = desk._tone(info["hdr"], None, folder)
    for attempt in (1.0, 0.7):
        ffmpeg("-i", file, "-map", "0:v:0", "-map", "0:a:0?", "-vf", ",".join(f for f in (size, look, "format=yuv420p") if f), "-c:v", "libx264", "-preset", "veryfast",
               "-b:v", int(rate * attempt), "-maxrate", int(rate * attempt * 1.3), "-bufsize", int(rate * attempt * 2), "-color_primaries", "bt709", "-color_trc", "bt709",
               "-colorspace", "bt709", "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", out)
        if out.stat().st_size <= BIGGEST * 1.1:
            break
    results.append({"path": str(out), "full": str(file), "name": file.name, "seconds": round(seconds, 1), "note": note.strip()[:300], "t": time.time()})
    cache.write_json(folder / "results.json", results)
    return {"upload": str(out), "result": {"name": file.name, "seconds": round(seconds, 1), "note": note.strip()[:300], "full": str(file)}, "megabytes": round(out.stat().st_size / 1e6, 1)}


# ---------------------------------------------------------------- another chat on this computer

def _films(media: list[dict[str, Any]]) -> list[Path]:
    """The newest video a chat made: whole films, not the pieces in a work folder, a small copy, or one still being written."""
    found, made = [], cache.ensure_root()
    for m in media:
        file = Path(m["path"])
        inside = file.parts[len(made.parts):] if file.is_relative_to(made) else ()
        if m["kind"] != "video" or not inside or {"studies", "desk", "work"} & set(inside) or file.stem.endswith("-phone"):
            continue
        try:
            if time.time() - file.stat().st_mtime > SETTLED and probe(file)["has_video"]:
                found.append(file)
        except (OSError, MediaError):
            continue
    return sorted(found, key=lambda f: -f.stat().st_mtime)[:1]


def _plain(text: str) -> str:
    """The page shows plain words, so a chat's own marks and links to files on the computer are taken out."""
    text = re.sub(r"\[([^\]\n]+)\]\([^)\n]+\)", r"\1", text)
    return re.sub(r"(?m)^(```.*|#+ )|\*\*|`", "", text).strip()


def glance(chat: str, state: str = "working", heard: int = 1, sent: dict[str, str] | None = None) -> dict[str, Any]:
    """Ask once for what to upload, then again with what each file was stored as: that writes the page's two documents."""
    news = chats.follow(chat, {})
    job = "chat" + re.sub(r"[^a-z0-9]", "", chat.lower())[:12]
    folder = home(job)
    folder.mkdir(parents=True, exist_ok=True)
    cache.ensure_root()
    kept = cache.read_json(folder / "glance.json") or {"at": int(time.time() * 1000), "stored": {}, "films": []}
    if sent is None:                                               # choose now, so that both steps speak of the same files
        kept["pictures"] = []
        for m in [m for m in news["media"] if m["kind"] == "picture"][:GLANCES]:
            try:
                out = folder / f"seen-{hashlib.sha256(Path(m['path']).read_bytes()).hexdigest()[:12]}.jpg"
                if not out.exists():
                    grab_frame(m["path"], 0, out, 720)
                if str(out) not in kept["pictures"]:
                    kept["pictures"].append(str(out))
            except (MediaError, OSError):
                continue
        for film in _films(news["media"]):
            mark = f"{film}|{film.stat().st_mtime_ns}"
            if not any(f["mark"] == mark for f in kept["films"]):
                made = deliver(job, str(film), "The newest version so far")
                kept["films"] = [*kept["films"], {"mark": mark, "upload": made["upload"], "result": made["result"]}][-3:]
        said = [e for e in news["events"] if e["kind"] in ("say", "do") and not e.get("helper")]
        words = [e["text"] for e in said if e["kind"] == "say"]
        kept["run"] = {"doing": next((e["text"][:80] for e in reversed(said) if e["kind"] == "do"), ""), "said": _plain(words[-1])[:3000] if words else "", "trouble": None,
                       "log": [{"kind": e["kind"], "text": _plain(e["text"])[:500]} for e in said[-40:]]}
    else:
        kept["stored"].update(sent)
    wanted = [*kept["pictures"], *(f["upload"] for f in kept["films"])]
    missing = [p for p in wanted if p not in kept["stored"]]
    drop = [a for p, a in kept["stored"].items() if p not in wanted] if not missing else []
    if not missing:
        kept["stored"] = {p: kept["stored"][p] for p in wanted}
        kept["run"] |= {"heard": heard, "state": state, "t": int(time.time() * 1000), "pictures": [kept["stored"][p] for p in reversed(kept["pictures"])],
                        "results": [{**f["result"], "asset": kept["stored"][f["upload"]], **({} if f is kept["films"][-1] else {"note": "An earlier version"})} for f in kept["films"]]}
        cache.write_json(folder / "job.json", {"at": kept["at"], "n": 1, "text": news["title"], "follow": chat})
        cache.write_json(folder / "run.json", kept["run"])
    cache.write_json(folder / "glance.json", kept)
    return {"id": job, "title": news["title"], "upload": missing, "drop": drop,
            "store": {} if missing else {f"jobs/{job}": str(folder / "job.json"), f"runs/{job}": str(folder / "run.json")}}
