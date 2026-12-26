"""The desk: what the app shows of a film, and the only way it changes one.

    resolve-editor desk films                      every film, as JSON
    resolve-editor desk show FILM                  its sources, timeline, words, notes and problems, as JSON
    resolve-editor desk change FILM [--save]       try (or save) changes given as a JSON list on standard input
    resolve-editor desk brief FILM                 the same for Claude: sources, open notes and what the user changed

A film is a folder in <cache>/edits. A long film has plan.json, a reel has edit.json; before either exists,
sources.json alone makes it a film. Changes are small named steps ("trim", "cover", "drop-part" ...), not a whole
file, so they still apply when Claude has rewritten the plan in the meantime. The file before each save is kept
in history/. Pictures and previews go to <cache>/desk and can be deleted at any time.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import time
import uuid
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from resolve_tools import activity, cache, color, edit, youtube
from resolve_tools.edit import EditError
from resolve_tools.media import EXTRA_FOLDERS, MediaError, ffmpeg, grab_frame, is_image, probe

KINDS = {"reference": "Reference video", "footage": "Footage", "voice": "Voice-over", "music": "Music", "effect": "Sound effect",
         "script": "Script or transcript"}
PURPOSES = ("follow", "inspire")                # follow its format closely, or take ideas only
WIDTH, HEIGHT = 960, 540                        # the box a preview fits in
SHORTEST = 0.5                                  # seconds; what trimming leaves of a cutaway must be longer
AROUND = 12.0                                   # seconds of words shown on each side of a part
LONGEST = 180.0                                 # seconds in one preview


# ---------------------------------------------------------------- films

def folder_of(film: str) -> Path:
    return cache.cache_root() / "edits" / cache.slugify(film)


def shelf(film: str) -> Path:
    return cache.cache_root() / "desk" / cache.slugify(film)


def _need(film: str) -> Path:
    folder = folder_of(film)
    if not folder.is_dir():
        raise EditError(f"No film called {film!r}. See: resolve-editor desk films")
    return folder


def plan_file(folder: Path) -> tuple[str, Path | None]:
    """'long' with its plan.json, 'reel' with its edit.json, or the kind asked for when there is no plan yet."""
    for kind, name in (("long", "plan.json"), ("reel", "edit.json")):
        if (folder / name).is_file():
            return kind, folder / name
    return (cache.read_json(folder / "sources.json") or {}).get("kind", "long"), None


def _title(file: Path | None) -> str | None:
    try:
        return (cache.read_json(file) or {}).get("title") if file else None
    except (ValueError, AttributeError):        # half written, or not a plan at all
        return None


def films() -> list[dict[str, Any]]:
    out, base = [], cache.cache_root() / "edits"
    for folder in sorted(base.iterdir()) if base.is_dir() else []:
        kind, file = plan_file(folder)
        about = folder / "sources.json"
        if not file and not about.is_file():
            continue
        out.append({"film": folder.name, "title": _title(file or about) or folder.name, "kind": kind, "planned": bool(file),
                    "changed": max(p.stat().st_mtime for p in (file, about) if p and p.is_file())})
    return sorted(out, key=lambda f: -f["changed"])


def create(title: str, kind: str = "long") -> Path:
    folder = folder_of(title)
    if folder.exists():
        raise EditError(f"There is already a film called {folder.name!r}")
    cache.ensure_root()
    cache.write_json(folder / "sources.json", {"title": title, "kind": kind, "items": []})
    activity.write("saved", f"New film: {title}", folder.name)
    return folder


# ---------------------------------------------------------------- what the user supplies

def _swap(path: Path, data: Any) -> None:
    """Write next to the file, then swap, so nobody ever reads half of it."""
    cache.write_json(path.with_name(path.name + ".part"), data).replace(path)


def _sources(folder: Path) -> dict[str, Any]:
    kind, file = plan_file(folder)
    return cache.read_json(folder / "sources.json") or {"title": _title(file) or folder.name, "kind": kind, "items": []}


def add_source(film: str, kind: str, value: str | None = None, text: str | None = None, note: str = "", purpose: str | None = None) -> dict[str, Any]:
    """Remember a file, folder or link. Nothing is copied, except text that was pasted."""
    from resolve_tools.study import is_link
    folder = _need(film)
    if kind not in KINDS:
        raise EditError(f"A source is one of: {', '.join(KINDS)}")
    if bool(value) == bool(text and text.strip()):
        raise EditError("Give a file or link, or some text.")
    item: dict[str, Any] = {"id": uuid.uuid4().hex[:6], "kind": kind, "note": note, "added": round(time.time())}
    if text:
        if kind != "script":
            raise EditError("Only a script or transcript can be pasted as text.")
        path = folder / "sources" / f"script-{item['id']}.txt"
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
        item["path"] = str(path)
    elif is_link(value):
        if kind != "reference":
            raise EditError("Only a reference can be a link. Save the file on this computer first.")
        item["link"] = value
    else:
        path = Path(value).expanduser()
        if not path.exists():
            raise EditError(f"Not found: {path}")
        if path.is_dir() and kind != "footage":
            raise EditError("Only footage can be a whole folder.")
        item["path"] = str(path.resolve())
    if kind == "reference":
        item["purpose"] = purpose if purpose in PURPOSES else "follow"
    if kind == "music":
        item["use"] = False                     # supplying music is not yet asking for it
    data = _sources(folder)
    if any(i["kind"] == kind and i.get("path", i.get("link")) == item.get("path", item.get("link")) for i in data["items"]):
        raise EditError("That is already on the list.")
    data["items"].append(item)
    _swap(folder / "sources.json", data)
    activity.write("saved", f"Added {KINDS[kind].lower()}: {_label(item)}", folder.name)
    return item


def set_source(film: str, which: str, **changes: Any) -> dict[str, Any]:
    folder = _need(film)
    data = _sources(folder)
    item = next((i for i in data["items"] if i["id"] == which), None)
    if not item:
        raise EditError(f"No source {which!r}")
    if changes.get("purpose") not in (None, *PURPOSES):
        raise EditError(f"purpose is one of: {', '.join(PURPOSES)}")
    if changes.get("use") is not None and item["kind"] != "music":
        raise EditError("Only music is switched on and off.")
    item.update({k: v for k, v in changes.items() if v is not None})
    _swap(folder / "sources.json", data)
    if changes.get("use") is not None:
        activity.write("saved", f"Music {'may be used' if item['use'] else 'is off'}: {_label(item)}", folder.name)
    return item


def remove_source(film: str, which: str) -> None:
    """Take it off the list. The file itself stays where it is."""
    folder = _need(film)
    data = _sources(folder)
    keep = [i for i in data["items"] if i["id"] != which]
    if len(keep) == len(data["items"]):
        raise EditError(f"No source {which!r}")
    gone = next(i for i in data["items"] if i["id"] == which)
    _swap(folder / "sources.json", {**data, "items": keep})
    activity.write("saved", f"Removed {KINDS[gone['kind']].lower()}: {_label(gone)}", folder.name)


def _label(item: dict[str, Any]) -> str:
    return item.get("link") or Path(item["path"]).name


def _index_name(film: str, item: dict[str, Any]) -> str:
    return f"{cache.slugify(film)}-{item['id']}"


def read_source(film: str, which: str) -> list[str]:
    """Study a reference, or index footage, under a name that belongs to this film."""
    folder = _need(film)
    item = next((i for i in _sources(folder)["items"] if i["id"] == which), None)
    if not item or item["kind"] not in ("reference", "footage"):
        raise EditError("Only a reference or footage can be read ahead.")
    name = _index_name(folder.name, item)
    os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH", ""), *EXTRA_FOLDERS])        # an app opened from the Dock does not know where ffmpeg is
    if item["kind"] == "reference":
        from resolve_tools import study
        done = study.run(item.get("link") or item["path"], None, name)
        return [f"Beat sheet: {done['folder'] / 'study.md'}", *(f"Pictures:   {p}" for p in done["study"]["sheets"])]
    from resolve_tools import footage
    done = footage.scan([item["path"]], name)
    return [f"{len(done['clips'])} clips known. List: {done['folder'] / 'footage.md'}", *(f"Pictures:   {p}" for p in done["sheets"])]


def _seen_sources(folder: Path) -> list[dict[str, Any]]:
    out = []
    for item in _sources(folder)["items"]:
        name = _index_name(folder.name, item)
        made = cache.cache_root() / ("studies" if item["kind"] == "reference" else "footage") / name
        file = made / ("study.md" if item["kind"] == "reference" else "footage.md")
        row = {**item, "label": _label(item), "online": "link" in item or Path(item["path"]).exists()}
        if item["kind"] in ("reference", "footage"):
            row.update(read=file.is_file(), index=name, sheets=[str(p) for p in sorted(made.glob("*.jpg"))][:12])
        if item["kind"] == "script" and row["online"] and Path(item["path"]).suffix.lower() in (".txt", ".md", ".srt", ".vtt"):
            row["text"] = Path(item["path"]).read_text(encoding="utf-8", errors="replace")[:20000]
        out.append(row)
    return out


# ---------------------------------------------------------------- notes from the user

def notes(folder: Path) -> list[dict[str, Any]]:
    return cache.read_json(folder / "notes.json") or []


def add_note(film: str, text: str, part: str | None = None) -> dict[str, Any]:
    folder = _need(film)
    if not text.strip():
        raise EditError("The note is empty.")
    note = {"id": uuid.uuid4().hex[:6], "part": part, "text": text.strip(), "done": False, "added": round(time.time())}
    _swap(folder / "notes.json", [*notes(folder), note])
    activity.write("saved", f"Note on {part or 'the film'}: {note['text']}", folder.name, part=part)
    return note


def finish_note(film: str, which: str, done: bool = True, answer: str = "") -> None:
    folder = _need(film)
    found = notes(folder)
    note = next((n for n in found if n["id"] == which), None)
    if not note:
        raise EditError(f"No note {which!r}")
    note.update(done=done, **({"answer": answer} if answer else {}))
    _swap(folder / "notes.json", found)
    activity.write("say", f"{'Done' if done else 'Reopened'}: {note['text']}" + (f" ({answer})" if answer else ""), folder.name, part=note["part"])


# ---------------------------------------------------------------- pictures

def _known_frames() -> dict[str, list[tuple[float, str]]]:
    """Frames taken while indexing shoots, by the file they came from. They stand in while a drive is away."""
    found: dict[str, list[tuple[float, str]]] = {}
    for keys in (cache.cache_root() / "footage").glob("*/keys.json"):
        try:
            named = {k: v if isinstance(v, str) else v.get("path") for k, v in cache.read_json(keys).items()}
        except (ValueError, AttributeError):
            continue
        for frame in (keys.parent / "frames").glob("*@*.jpg"):
            key, _, at = frame.stem.rpartition("@")
            try:
                if named.get(key):
                    found.setdefault(named[key], []).append((float(at), str(frame)))
            except ValueError:
                continue
    return {path: sorted(frames) for path, frames in found.items()}


class Pictures:
    def __init__(self, film: str):
        self.folder, self.known = shelf(film) / "frames", _known_frames()
        self.have = {p.name for p in self.folder.glob("*.jpg")} if self.folder.is_dir() else set()

    def name(self, path: Path, at: float) -> str:
        return f"{hashlib.sha1(str(path).encode()).hexdigest()[:10]}@{at:.1f}.jpg"

    def find(self, path: Path, at: float) -> dict[str, Any] | None:
        """The exact frame, else the nearest one known, marked as such."""
        if self.name(path, at) in self.have:
            return {"path": str(self.folder / self.name(path, at)), "exact": True}
        near = self.known.get(str(path))
        if not near:
            return None
        i = bisect_left(near, (at, ""))
        when, frame = min(near[max(i - 1, 0):i + 1], key=lambda f: abs(f[0] - at))
        return {"path": frame, "exact": abs(when - at) < 0.3}


def _tone(kind: str | None, grade: dict[str, Any] | None, folder: Path) -> str:
    """The filter that makes a clip look on an ordinary screen as it will in the film."""
    step = color.chain(kind, False, grade or None)
    return f"format=gbrp10le,lut3d='{color.cube(step[0], folder, convert=step[1])}':interp=tetrahedral" if step else ""


def make_pictures(film: str, log=print) -> dict[str, int]:
    """A real frame for every part, cutaway and clip in the plan. Those already made are kept."""
    data = show(film)
    shots, folder = Pictures(film), shelf(film) / "frames"
    folder.mkdir(parents=True, exist_ok=True)
    wanted = {(row["file"], row["look"]) for part in data["parts"] for row in (part, *part["covers"]) if row.get("file")}
    wanted |= {(m["file"], 1.0) for m in data["media"].values()}
    jobs = sorted((f, at) for f, at in wanted if shots.name(Path(f), at) not in shots.have and Path(f).is_file())
    away = len({f for f, _ in wanted if not Path(f).is_file()})
    looks: dict[str | None, str] = {}
    for file in dict.fromkeys(f for f, _ in jobs):
        kind = None if is_image(file) else probe(file).get("hdr")
        looks[file] = _tone(kind, None, cache.cache_root() / "desk" / "luts")

    def grab(job: tuple[str, float]) -> bool:
        try:
            part = folder / f"part-{uuid.uuid4().hex[:8]}.jpg"
            grab_frame(job[0], job[1], part, 270, looks[job[0]]).replace(folder / shots.name(Path(job[0]), job[1]))
            return True
        except MediaError:
            return False
    made = 0
    with ThreadPoolExecutor(3) as pool:
        for n, good in enumerate(pool.map(grab, jobs), 1):
            made += good
            if n % 10 == 0 or n == len(jobs):
                log(f"  {n}/{len(jobs)} pictures")
    return {"made": made, "failed": len(jobs) - made, "away": away}


# ---------------------------------------------------------------- what the app shows

def show(film: str, changes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Everything about a film. With `changes`, as it would be after them; nothing is written."""
    folder = _need(film)
    kind, file = plan_file(folder)
    about = _sources(folder)
    out: dict[str, Any] = {"film": folder.name, "folder": str(folder), "title": about["title"], "kind": kind, "file": str(file) if file else None,
                           "revision": None, "fps": 30, "seconds": 0, "size": [3840, 2160], "parts": [], "media": {}, "lists": [], "labels": [],
                           "lines": [], "problems": [], "warnings": [], "offline": [], "applied": [], "refused": [],
                           "sources": _seen_sources(folder), "notes": notes(folder)}
    if not file:
        return out
    raw = file.read_bytes()
    out["revision"] = hashlib.sha1(raw).hexdigest()[:12]
    try:
        plan = json.loads(raw)
        if not isinstance(plan, dict):
            raise ValueError("it is not a plan")
    except ValueError as exc:
        return {**out, "problems": [f"{file.name} is being written, or is not valid JSON: {exc}"]}
    plan, out["applied"], out["refused"] = apply(plan, kind, changes or [])
    plan["_folder"] = str(folder)
    out.update(title=plan.get("title") or out["title"], fps=float(plan.get("fps", 30)))
    try:
        (_show_long if kind == "long" else _show_reel)(plan, out, Pictures(film))
    except EditError as exc:
        out["problems"] = str(exc).splitlines()
    except (KeyError, TypeError, IndexError, ValueError) as exc:        # a plan cut short, or one with a field of the wrong kind
        out["problems"] = [f"The plan cannot be read: {type(exc).__name__}: {exc}"]
    return out


def _words(folder: Path, path: str | None, fixes: list[list[str]] | None = None) -> list[list[Any]]:
    file = folder / path if path else None
    if not file or not file.is_file():
        return []
    raw = json.loads(file.read_text(encoding="utf-8"))
    return youtube.corrected(raw["words"] if isinstance(raw, dict) else raw, fixes or [])


def _window(words: list[list[Any]], start: float, stop: float) -> list[list[Any]]:
    return [[w[0], round(w[1], 2), round(w[2], 2)] for w in words if start - AROUND <= w[1] < stop + AROUND]


def _row(out: dict[str, Any], shots: Pictures, file: Path, look: float) -> dict[str, Any]:
    look = round(look, 1)
    return {"file": str(file), "look": look, "picture": shots.find(file, look), "online": str(file) not in out["offline"]}


def _show_long(plan: dict[str, Any], out: dict[str, Any], shots: Pictures) -> None:
    for part in plan.get("parts", []):
        for n, cover in enumerate(part.get("covers", [])):
            cover["_n"] = n
    placed = youtube.lay_out(plan, out["offline"])
    fps, clock = placed.fps, lambda frame: round(frame / placed.fps, 3)
    files = {k: youtube._file(plan, v) for k, v in plan["media"].items()}
    speech = {k: _words(Path(plan["_folder"]), v, plan.get("fixes")) for k, v in plan.get("words", {}).items()}
    host = plan.get("host", {})
    for part in placed.parts:
        file = youtube._file(plan, plan["brand"]["intro"]["path"]) if part.get("intro") else files[part["clip"]]
        covers = [c for c in placed.covers if c["part"] == part["id"]]
        size = part["out"] - part["in"]
        out["parts"].append({
            "id": part["id"], "chapter": part.get("chapter"), "intro": bool(part.get("intro")), "clip": part.get("clip"), "in": part["in"], "out": part["out"],
            "start": clock(part["start"]), "end": clock(part["end"]), "mic": part.get("mic"), "host_mic": host.get("mic"), "tour": bool(part.get("tour")),
            "zoom": part.get("zoom", 1.0), "center": list(part.get("center", (0.5, 0.5))), "frames": len(part.get("frames") or []),
            "looks": [{"start": clock(s["start"]), "zoom": s["zoom"], "center": list(s["center"])} for s in youtube.shots(part, fps)],
            "words": _window(speech.get(part.get("clip"), []), part["in"], part["out"]), **_row(out, shots, file, part["in"] + min(1.0, size / 2)),
            "covers": [{"n": c["_n"], "clip": c["clip"], "at": c.get("at", part["in"]), "in": c["in"], "seconds": c.get("seconds", 3.0),
                        "start": clock(c["start"]), "end": clock(c["end"]), "sound": bool(c.get("sound")), "zoom": c.get("zoom", 1.0), "center": list(c.get("center", (0.5, 0.5))),
                        **_row(out, shots, files[c["clip"]], c["in"] + c.get("seconds", 3.0) / 2)} for c in covers]})
    out.update(seconds=clock(placed.total), size=list(plan.get("size", (3840, 2160))), warnings=placed.warnings,
               media={k: {"name": f.name, **_row(out, shots, f, 1.0)} for k, f in files.items()},
               lists=[{"heading": x["heading"], "start": clock(x["start"]), "end": clock(x["end"]), "rows": [r["text"] for r in x["rows"]]} for x in placed.lists],
               labels=[{"lines": x["lines"], "start": clock(x["start"]), "end": clock(x["end"])} for x in placed.labels],
               lines=[[round(a, 2), round(b, 2), text] for a, b, text in youtube.subtitles({**plan, "words": {k: v for k, v in plan.get("words", {}).items() if speech.get(k)}}, placed)],
               host=host.get("name"))


def _show_reel(plan: dict[str, Any], out: dict[str, Any], shots: Pictures) -> None:
    placed = edit.plan(plan, out["offline"])
    fps, frames = placed.fps, lambda seconds: int(round(seconds * placed.fps))
    files = {k: edit.media_file(plan, v["path"]) for k, v in plan["media"].items()}
    speech = {k: _words(Path(plan["_folder"]), v.get("words")) for k, v in plan["media"].items()}
    for scene in plan["scenes"]:
        start, length = placed.scenes[scene["id"]]
        shift, covers = start - frames(scene["in"]), []
        for n, cut in enumerate(scene.get("cutaways", [])):
            at, to = cut.get("from", scene["in"]), min(cut.get("to", scene["out"]), scene["out"])
            covers.append({"n": n, "clip": cut["clip"], "at": at, "in": cut.get("in", 0.0), "seconds": round(to - at, 3), "start": (frames(at) + shift) / fps,
                           "end": (frames(to) + shift) / fps, "sound": False, "zoom": cut.get("zoom", 1.0), "center": list(cut.get("center", (0.5, 0.5))), **_row(out, shots, files[cut["clip"]], cut.get("in", 0.0) + (to - at) / 2)})
        out["parts"].append({
            "id": scene["id"], "chapter": None, "intro": False, "clip": scene["clip"], "in": scene["in"], "out": scene["out"], "start": start / fps,
            "end": (start + length) / fps, "mic": None, "host_mic": None, "tour": False, "zoom": scene.get("zoom", 1.0),
            "center": list(scene.get("center", (0.5, 0.5))), "frames": 0, "looks": [], "words": _window(speech[scene["clip"]], scene["in"], scene["out"]),
            **_row(out, shots, files[scene["clip"]], scene["in"] + (scene["out"] - scene["in"]) / 2), "covers": sorted(covers, key=lambda c: c["start"])})
    out.update(seconds=placed.total / fps, size=list(edit.canvas(plan)), warnings=placed.warnings,
               media={k: {"name": f.name, **_row(out, shots, f, 1.0)} for k, f in files.items()},
               labels=[{"lines": [" ".join(w.text for w in t.words if w.line == i) for i in range(len(t.lines))], "start": t.start / fps, "end": t.end / fps}
                       for t in placed.titles])


# ---------------------------------------------------------------- changing the plan

class Refused(ValueError):
    """One change that no longer fits the plan."""


def _number(change: dict[str, Any], key: str, low: float = 0.0, high: float = 1e6) -> float:
    value = change.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise Refused(f"{key} must be a number from {low:g} to {high:g}")
    return round(float(value), 3)


class _Plan:
    """The same changes for both kinds of plan. A cutaway is always (at, seconds) here, whatever the file calls it."""

    def __init__(self, plan: dict[str, Any], kind: str):
        self.plan, self.long = plan, kind == "long"
        self.parts: list[dict[str, Any]] = plan.setdefault("parts" if self.long else "scenes", [])
        self.key = "covers" if self.long else "cutaways"

    def part(self, change: dict[str, Any]) -> dict[str, Any]:
        found = next((p for p in self.parts if p.get("id") == change.get("part")), None)
        if found is None:
            raise Refused(f"part {change.get('part')!r} is no longer in the plan")
        return found

    def span(self, part: dict[str, Any], cover: dict[str, Any]) -> tuple[float, float]:
        if self.long:
            return cover.get("at", part["in"]), cover.get("seconds", 3.0)
        at = cover.get("from", part["in"])
        return at, cover.get("to", part["out"]) - at

    def place(self, cover: dict[str, Any], at: float, seconds: float) -> None:
        a, b = ("at", "seconds") if self.long else ("from", "to")
        cover[a], cover[b] = round(at, 3), round(seconds if self.long else at + seconds, 3)

    def cover(self, change: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        part, n = self.part(change), change.get("n")
        covers = part.get(self.key, [])
        if not isinstance(n, int) or not 0 <= n < len(covers) or covers[n].get("clip") != change.get("clip"):
            raise Refused(f"the cutaway {change.get('clip')!r} in {part['id']} was changed in the meantime")
        return part, covers[n]

    def clip(self, key: Any) -> str:
        if key not in self.plan.get("media", {}):
            raise Refused(f"there is no clip {key!r} in this film")
        return key

    # each change returns one line that says what it did

    def trim(self, change: dict[str, Any]) -> str:
        part, start, stop = self.part(change), _number(change, "in"), _number(change, "out")
        if part.get("intro"):
            raise Refused("the logo film is set under brand.intro")
        if stop - start < SHORTEST:
            raise Refused(f"{part['id']} would be shorter than {SHORTEST:g} s")
        was, keep, lost = (part["in"], part["out"]), [], []
        for cover in part.get(self.key, []):
            at, seconds = self.span(part, cover)
            late = max(start - at, 0.0)
            if at >= stop or seconds - late < SHORTEST and late:
                lost.append(cover["clip"])
                continue
            if late:
                cover["in"] = round(cover.get("in", 0.0) + late, 3)
            length = seconds - late
            self.place(cover, at + late, length if self.long else min(length, stop - at - late))
            keep.append(cover)
        if self.key in part:
            part[self.key] = keep
        if part.get("frames"):                  # a framing that began in the part cut away still holds
            before = [f for f in sorted(part["frames"], key=lambda f: f.get("at", was[0])) if f.get("at", was[0]) <= start]
            if before:
                part.update(zoom=before[-1].get("zoom", 1.0), center=before[-1].get("center", [0.5, 0.5]))
            part["frames"] = [f for f in part["frames"] if start < f.get("at", was[0]) < stop]
        part["in"], part["out"] = start, stop
        return f"Trimmed {part['id']} from {was[0]:g}-{was[1]:g} to {start:g}-{stop:g} s" + (f", which drops the cutaway {', '.join(lost)}" if lost else "")

    def order(self, change: dict[str, Any]) -> str:
        part, to = self.part(change), int(_number(change, "to", 0, max(len(self.parts) - 1, 0)))
        self.parts.remove(part)
        self.parts.insert(to, part)
        return f"Moved {part['id']} to place {to + 1}"

    def drop_part(self, change: dict[str, Any]) -> str:
        part = self.part(change)
        self.parts.remove(part)
        return f"Removed the part {part['id']}"

    def set(self, change: dict[str, Any]) -> str:
        part, said = self.part(change), []
        if "chapter" in change:
            title = str(change["chapter"] or "").strip()
            part.pop("chapter", None)
            if title:
                part["chapter"] = title
            said.append(f"chapter {title!r}" if title else "no chapter")
        if "mic" in change:
            if change["mic"] not in (None, "left", "right", "both"):
                raise Refused("mic is left, right or both")
            part.pop("mic", None)
            if change["mic"]:
                part["mic"] = change["mic"]
            said.append(f"microphone {change['mic'] or 'as the host'}")
        if "zoom" in change or "center" in change:
            if part.get("frames"):
                raise Refused(f"{part['id']} has several framings; ask Claude to change them")
            x, y = change.get("center", part.get("center", (0.5, 0.5)))
            part.update(zoom=_number({"zoom": change.get("zoom", part.get("zoom", 1.0))}, "zoom", 1, 4),
                        center=[_number({"x": x}, "x", 0, 1), _number({"y": y}, "y", 0, 1)])
            said.append(f"framing {part['zoom']:g}x at {part['center'][0]:g}, {part['center'][1]:g}")
        if not said:
            raise Refused("nothing to set")
        return f"Set {part['id']}: {', '.join(said)}"

    def cover_change(self, change: dict[str, Any]) -> str:
        part, cover = self.cover(change)
        at, seconds = self.span(part, cover)
        said = cover["clip"]
        if change.get("use"):
            cover["clip"], cover["in"] = self.clip(change["use"]), 0.0
            for old in ("zoom", "center", "grade", "stabilize"):            # they were chosen for the other picture
                cover.pop(old, None)
            said += f" for {cover['clip']}"
        if "in" in change:
            cover["in"] = _number(change, "in")
        self.place(cover, _number({"at": change.get("at", at)}, "at"), _number({"seconds": change.get("seconds", seconds)}, "seconds", 0.2, 600))
        return f"Changed the cutaway {said} in {part['id']}"

    def drop_cover(self, change: dict[str, Any]) -> str:
        part, cover = self.cover(change)
        part[self.key].remove(cover)
        return f"Removed the cutaway {cover['clip']} from {part['id']}"

    def add_cover(self, change: dict[str, Any]) -> str:
        part = self.part(change)
        cover = {"clip": self.clip(change.get("clip")), "in": _number({"in": change.get("in", 0.0)}, "in")}
        self.place(cover, _number(change, "at"), _number(change, "seconds", 0.2, 600))
        part.setdefault(self.key, []).append(cover)
        return f"Added the cutaway {cover['clip']} to {part['id']}"


STEPS = {"trim": _Plan.trim, "order": _Plan.order, "drop-part": _Plan.drop_part, "set": _Plan.set, "cover": _Plan.cover_change,
         "drop-cover": _Plan.drop_cover, "add-cover": _Plan.add_cover}


def apply(plan: dict[str, Any], kind: str, changes: list[dict[str, Any]]) -> tuple[dict[str, Any], list[str], list[dict[str, Any]]]:
    """The plan after the changes, what each did, and which no longer fit (by place in the list) and why. The plan given is not touched."""
    plan, done, refused = copy.deepcopy(plan), [], []
    for n, change in enumerate(changes):
        step = STEPS.get(change.get("do", "")) if isinstance(change, dict) else None
        try:
            if not step:
                raise Refused(f"unknown change {change!r}")
            done.append(step(_Plan(plan, kind), change))
        except (Refused, KeyError, TypeError) as exc:
            refused.append({"n": n, "why": str(exc)})
    return plan, done, refused


def save(film: str, changes: list[dict[str, Any]]) -> dict[str, Any]:
    """Apply changes to the file as it is now. All of them, or none, and only when the film can still be built."""
    folder = _need(film)
    kind, file = plan_file(folder)
    if not file:
        raise EditError("There is no plan to change yet.")
    if not changes:
        return show(film)
    before = show(film)
    after = show(film, changes)
    if after["refused"]:
        raise EditError("Not saved: " + "; ".join(r["why"] for r in after["refused"]))
    new = [p for p in after["problems"] if p not in before["problems"]]
    if new:
        raise EditError("Not saved, because the film could not be built:\n" + "\n".join(new))
    raw = file.read_bytes()
    if hashlib.sha1(raw).hexdigest()[:12] != after["revision"]:
        raise EditError("Not saved: the plan was changed at the same moment. Try again.")
    plan, said, _ = apply(json.loads(raw), kind, changes)
    past = folder / "history"
    past.mkdir(exist_ok=True)
    (past / f"{file.stem}-{datetime.now():%Y%m%d-%H%M%S-%f}.json").write_bytes(raw)
    _swap(file, plan)
    log = folder / "changes.jsonl"
    with log.open("a", encoding="utf-8") as out:
        for change, text in zip(changes, said):
            out.write(json.dumps({"t": round(time.time()), "text": text, "change": change}, ensure_ascii=False) + "\n")
    for text in said:
        activity.write("saved", text, folder.name)
    return {**show(film), "applied": said}


# ---------------------------------------------------------------- previews in motion

def _piece(path: Path, source: float, frames: int, fps: float, box: tuple[int, int], look: str, zoom: float, center: Any, out: Path) -> Path:
    """One stretch of picture, small, silent and in ordinary colour. Kept, so changing one cutaway makes only that one again."""
    from resolve_tools.render import crop_box, has_encoder
    info = probe(path)
    w, h, x, y = crop_box(info, box, zoom, center)
    chain = ",".join(s for s in (f"fps={fps:g}", f"crop={w}:{h}:{x}:{y}", f"scale={box[0]}:{box[1]}", look, "format=yuv420p", "setsar=1",
                                 "tpad=stop_mode=clone:stop_duration=2", f"trim=end_frame={frames}", "setpts=PTS-STARTPTS") if s)
    name = hashlib.sha1(json.dumps([str(path), path.stat().st_mtime, round(source, 3), frames, chain]).encode()).hexdigest()[:16]
    file = out / f"{name}.mp4"
    if file.exists():
        return file
    start = ["-loop", "1", "-framerate", f"{fps:g}"] if is_image(path) else ["-ss", f"{source:.3f}", "-t", f"{frames / fps + 1:.3f}"]
    speed = ["-hwaccel", "videotoolbox"] if has_encoder("hevc_videotoolbox") and not is_image(path) else []
    coder = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "27"] if has_encoder("libx264") else ["-c:v", "h264_videotoolbox", "-b:v", "1500k"]
    part = file.with_name(f"{name}-{uuid.uuid4().hex[:6]}.part.mp4")
    ffmpeg("-v", "error", *speed, *start, "-i", path, "-an", "-vf", chain, "-frames:v", frames, *coder, "-video_track_timescale", "90000", part)
    part.replace(file)
    return file


def _box(size: list[int]) -> tuple[int, int]:
    scale = min(WIDTH / max(size), HEIGHT / min(size))
    return round(size[0] * scale / 2) * 2, round(size[1] * scale / 2) * 2


def preview_part(film: str, part_id: str, changes: list[dict[str, Any]] | None = None, log=print) -> Path:
    """A part as it is cut: framing, cutaways and the presenter's microphone. Titles, music and cutaway sound are left out."""
    folder = _need(film)
    kind, file = plan_file(folder)
    if not file:
        raise EditError("There is no plan yet.")
    plan, _, _ = apply(json.loads(file.read_text(encoding="utf-8")), kind, changes or [])
    plan["_folder"] = str(folder)
    voice: tuple[Path, float, float, str | None] | None = None
    pieces: list[tuple[Path, float, int, float, Any]] = []
    grades: dict[Path, dict[str, Any]] = {}
    if kind == "long":
        placed = youtube.lay_out(plan, [])
        part = next((p for p in placed.parts if p["id"] == part_id), None)
        if not part:
            raise EditError(f"No part called {part_id!r}")
        fps, box = placed.fps, _box(plan.get("size", (3840, 2160)))
        files = {k: youtube._file(plan, v) for k, v in plan["media"].items()}
        main = youtube._file(plan, plan["brand"]["intro"]["path"]) if part.get("intro") else files[part["clip"]]
        under = youtube.shots(part, fps)
        at = part["start"]
        over = [c for c in placed.covers if c["start"] < part["end"] and c["end"] > part["start"]]

        def presenter(start: int, stop: int) -> None:
            for shot in under:
                a, b = max(start, shot["start"]), min(stop, shot["end"])
                if b > a:
                    pieces.append((main, shot["in"] + (a - shot["start"]) / fps, b - a, shot["zoom"], shot["center"]))
        for cover in over:
            start, stop = max(cover["start"], part["start"]), min(cover["end"], part["end"])
            presenter(at, start)
            pieces.append((files[cover["clip"]], cover["in"] + (start - cover["start"]) / fps, stop - start, cover.get("zoom", 1.0), cover.get("center", (0.5, 0.5))))
            at = stop
        presenter(at, part["end"])
        frames = part["end"] - part["start"]
        if not part.get("intro"):               # a logo film has music in its sound, and stays silent here as in the build
            voice = (main, part["in"], frames / fps, part.get("mic") or plan.get("host", {}).get("mic"))
        shot_in = {probe(files[p["clip"]]).get("hdr") for p in [part] if p.get("clip") and files[p["clip"]].is_file()}
        for path, *_ in pieces:                 # the grade is for the shoot, not for stock in another format
            if path.is_file():
                grades[path] = plan.get("grade", {}) if probe(path).get("hdr") and probe(path).get("hdr") in shot_in else {}
    else:
        placed_reel = edit.plan(plan, [])
        if part_id not in placed_reel.scenes:
            raise EditError(f"No scene called {part_id!r}")
        fps, box, (start, frames) = placed_reel.fps, _box(list(edit.canvas(plan))), placed_reel.scenes[part_id]
        scene = next(s for s in plan["scenes"] if s["id"] == part_id)
        for piece in placed_reel.pieces:
            if start <= piece.start < start + frames:
                path = edit.media_file(plan, plan["media"][piece.clip]["path"])
                pieces.append((path, piece.source, piece.frames, piece.zoom, piece.center))
                grades[path] = piece.grade
        if not scene.get("mute"):
            voice = (edit.media_file(plan, plan["media"][scene["clip"]]["path"]), scene["in"], frames / fps, plan["media"][scene["clip"]].get("channel"))
    if frames / fps > LONGEST:
        raise EditError(f"{part_id} is {frames / fps:.0f} s long; previews stop at {LONGEST:.0f} s. Preview its clips instead.")
    missing = sorted({p.name for p, *_ in pieces if not p.is_file()})
    if missing:
        raise EditError("Connect the drive to preview this part. Not found: " + ", ".join(missing[:4]) + (f" and {len(missing) - 4} more" if len(missing) > 4 else ""))
    return _join(film, pieces, voice, grades, fps, box, frames, log)


def _join(film: str, pieces: list[tuple[Path, float, int, float, Any]], voice: tuple[Path, float, float, str | None] | None,
          grades: dict[Path, dict[str, Any]], fps: float, box: tuple[int, int], frames: int, log=print) -> Path:
    out = shelf(film) / "clips"
    out.mkdir(parents=True, exist_ok=True)
    looks = {path: "" if is_image(path) else _tone(probe(path).get("hdr"), grades.get(path), cache.cache_root() / "desk" / "luts") for path in dict.fromkeys(p for p, *_ in pieces)}
    with ThreadPoolExecutor(2) as pool:
        made = []
        for file in pool.map(lambda p: _piece(p[0], p[1], p[2], fps, box, looks[p[0]], p[3], p[4], out), pieces):
            made.append(file)
            log(f"  {len(made)}/{len(pieces)} pieces")
    side = _side(*voice) if voice and probe(voice[0])["has_audio"] else None
    name = hashlib.sha1(json.dumps([[f.name for f in made], side and [str(voice[0]), *voice[1:3], side]]).encode()).hexdigest()[:16]
    done = out / f"cut-{name}.mp4"
    if done.exists():
        return done
    listing = out / f"cut-{name}.txt"
    listing.write_text("".join(f"file '{f.name}'\n" for f in made), encoding="utf-8")
    sound = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    chain = "anull"
    if side:
        sound = ["-ss", f"{voice[1]:.3f}", "-t", f"{voice[2]:.3f}", "-i", voice[0]]
        chain = {"left": "pan=stereo|c0=c0|c1=c0,", "right": "pan=stereo|c0=c1|c1=c1,"}.get(side, "") + "loudnorm=I=-16:TP=-2,aresample=48000,apad"
    part = out / f"cut-{name}.part.mp4"
    try:
        ffmpeg("-v", "error", "-f", "concat", "-safe", "0", "-i", listing, *sound, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-af", chain, "-c:a", "aac",
               "-b:a", "128k", "-ac", "2", "-t", f"{frames / fps:.3f}", "-movflags", "+faststart", part)
    finally:
        listing.unlink(missing_ok=True)
    return part.replace(done)


def _side(path: Path, start: float, seconds: float, asked: str | None) -> str:
    """The microphone to play: the one asked for, else the one the build would choose."""
    if probe(path)["channels"] != 2:
        return "both"
    if asked in ("left", "right", "both"):
        return asked
    from resolve_tools import footage, mics
    return mics.listen(path, start, start + seconds)["play"] if footage.HAS_NUMPY else "both"


def preview_file(film: str, path: str, start: float = 0.0, seconds: float = 20.0) -> Path:
    """A light copy of any clip, or of a finished render, that the app can play."""
    file = Path(path).expanduser()
    info = probe(file)
    if not info["has_video"]:
        raise EditError(f"{file.name} has no picture.")
    if not is_image(file):
        start = min(max(start, 0.0), max(info["duration"] - 0.5, 0.0))
        seconds = min(seconds, info["duration"] - start, LONGEST)
    fps = min(info["fps"] or 30, 30)
    frames = max(1, round(seconds * fps))
    voice = (file, start, frames / fps, "both") if info["has_audio"] else None
    return _join(film, [(file, start, frames, 1.0, (0.5, 0.5))], voice, {}, fps, _box([info["width"], info["height"]]), frames, lambda _: None)


# ---------------------------------------------------------------- for Claude

def brief(film: str) -> str:
    """What the user supplied and asked for, as a page for Claude to read before it works on the film."""
    data, folder = show(film), _need(film)
    rows = [f"# {data['title']}", "", f"{'Long film (YouTube)' if data['kind'] == 'long' else 'Reel'}. Plan: {data['file'] or 'none yet'}", "", "## Sources", ""]
    for item in data["sources"]:
        about = {"follow": " (follow its format)", "inspire": " (inspiration only)"}.get(item.get("purpose", ""), "")
        if item["kind"] == "music":
            about = " (the user asked for it in this film)" if item.get("use") else " (supplied, NOT asked for yet: do not use it)"
        away = "" if item["online"] else " [not connected]"
        kept = f"; already read, index {item['index']!r}" if item.get("read") else ""
        rows.append(f"- {KINDS[item['kind']]}{about}: {item.get('link') or item['path']}{away}{kept}" + (f". Note: {item['note']}" if item["note"] else ""))
    if not data["sources"]:
        rows.append("- none supplied")
    if not any(i["kind"] == "music" and i.get("use") for i in data["sources"]):
        rows += ["", "Music: none. The user has not asked for any."]
    todo = [n for n in data["notes"] if not n["done"]]
    rows += ["", f"## Open notes: {len(todo)}", ""] + [f"- [{n['id']}] {n['part'] or 'whole film'}: {n['text']}" for n in todo]
    log = folder / "changes.jsonl"
    if log.is_file():
        past = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
        rows += ["", "## Changed by the user in the app", "", "These are already in the plan. Keep them: edit the plan file itself, and do not generate it again from an older script.", ""]
        rows += [f"- {datetime.fromtimestamp(c['t']):%d %b %H:%M} {c['text']}" for c in past[-40:]]
    if data["problems"]:
        rows += ["", "## Problems in the plan", "", *(f"- {p}" for p in data["problems"])]
    rows += ["", f"While you work: `resolve-editor desk say {data['film']} \"what you are doing\" [--part ID] [--picture FILE]` shows it in the app.",
             f"When a note is dealt with: `resolve-editor desk done {data['film']} NOTE_ID [--answer \"...\"]`."]
    return "\n".join(rows) + "\n"


def tidy(film: str) -> int:
    """Delete a film's pictures and previews. They are made again when needed."""
    folder = shelf(film).resolve()
    if not folder.is_relative_to((cache.cache_root() / "desk").resolve()) or not folder.is_dir():
        return 0
    size = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
    shutil.rmtree(folder)
    return size


def film_of(value: str) -> str | None:
    """Which film a command is about, from an edit's name or a plan's path."""
    base = (cache.cache_root() / "edits").resolve()
    path = Path(os.path.expanduser(value)).resolve()
    if path.is_relative_to(base) and path != base:
        return path.relative_to(base).parts[0]
    return cache.slugify(value) if folder_of(value).is_dir() else None
