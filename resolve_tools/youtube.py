"""Long presenter-led videos for YouTube: map how one is built, and build a new one from a plan.

    resolve-editor youtube outline --timeline NAME     map a finished film: chapters, tracks, text, sound (read-only)
    resolve-editor youtube check PLAN                  find mistakes in a plan, without Resolve
    resolve-editor youtube build PLAN --yes            build the plan as a new timeline

A plan is a JSON file: the presenter's takes in order (`parts`), the pictures laid over them (`covers`),
chapters, lists and labels. Every moment is given in the clip's own seconds, so trimming a part never
shifts anything else. The format is described in skills/youtube-longform-editor/reference/plan-format.md.

The build never adds music, and says so if a plan asks for it.
"""

from __future__ import annotations

import json
import re
import statistics
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from resolve_tools import cache, mics
from resolve_tools.connect import ResolveConnectionError, connect
from resolve_tools.edit import EditError
from resolve_tools.media import is_image, loudness, need_pillow, probe

CHAPTER_TITLE, CONTACT_TITLE = "Draw On 2 Lines Lower Third", "Clean and Simple"      # titles that come with Resolve
CHAPTER_LINE = {"DrawOn2Lines_LowerThird": {"Input19": 1.0, "Input20": 1.0, "Input21": 1.0}}      # the drawn line, white
CONTACT_PLACE = {"Transform1": {"Center": {1: 0.046, 2: 0.929}}}                                  # top left, as in the finished films
CHAPTER_SECONDS = 5.0
FLASH_SECONDS = 0.6          # a shorter glimpse of the presenter looks like a mistake
VOICE_LUFS, VOICE_PEAK, MAX_GAIN = -18.0, -2.0, 30.0
TRACKS = {"presenter": 1, "cutaways": 2, "graphics": 3, "shade": 4, "text": 5, "text 2": 6, "text 3": 7, "text 4": 8,
          "chapter shade": 9, "chapters": 10, "contact shade": 11, "contact": 12, "logo": 13}
SOUNDS = {"voice": 1, "cutaway sound": 2, "intro": 3, "effects": 4}
CUT_WORDS = re.compile(r"[.?!]$")


# ---------------------------------------------------------------- mapping a finished film

def _texts(item) -> list[Any]:
    found = []
    for n in range(1, (item.GetFusionCompCount() or 0) + 1):
        comp = item.GetFusionCompByIndex(n)
        found += [t for t in (comp.GetToolList(False) or {}).values() if t.GetAttrs().get("TOOLS_RegID") == "TextPlus"] if comp else []
    return found


def outline(timeline: Any) -> dict[str, Any]:
    """Tracks, chapters, text looks, pacing and microphone settings of a timeline. Read-only calls only."""
    fps, origin = float(timeline.GetSetting("timelineFrameRate")), timeline.GetStartFrame()
    sec = lambda frame: round((frame - origin) / fps, 1)      # noqa: E731
    tracks, texts, routing, offline = [], [], Counter(), set()
    length = 0.0
    for kind in ("video", "audio", "subtitle"):
        for n in range(1, (timeline.GetTrackCount(kind) or 0) + 1):
            items = timeline.GetItemListInTrack(kind, n) or []
            if not items:
                continue
            spans, names, volumes = [], Counter(), []
            for item in items:
                start, end = sec(item.GetStart()), sec(item.GetEnd())
                spans.append(end - start)
                media = item.GetMediaPoolItem() if kind != "subtitle" else None
                path = str(media.GetClipProperty("File Path") or "") if media else ""
                if path and not Path(path).exists():
                    offline.add(path)
                names[item.GetName() if kind != "subtitle" else "subtitle"] += 1
                if kind == "video":
                    length = max(length, end)
                    tools = _texts(item)
                    lines = [" ".join(str(t.GetInput("StyledText") or "").split()) for t in tools]
                    if any(lines):
                        texts.append({"track": n, "start": start, "end": end, "preset": item.GetName(), "lines": [x for x in lines if x],
                                      "fonts": sorted({f"{t.GetInput('Font')} {t.GetInput('Style')} {round(float(t.GetInput('Size') or 0), 4)}" for t in tools})})
                elif kind == "audio":
                    volumes.append(round(float((item.GetProperty() or {}).get("AudioVolume") or 0), 1))
                    channels = mics.channels_of(item)
                    if channels:
                        routing[f"A{n} plays source channels {channels}"] += 1
            tracks.append({"track": f"{kind[0].upper()}{n}", "name": timeline.GetTrackName(kind, n), "items": len(items),
                           "typical_seconds": round(statistics.median(spans), 1), "total_seconds": round(sum(spans), 1),
                           "mostly": [f"{name} x{count}" for name, count in names.most_common(4)],
                           **({"volume_db": [min(volumes), max(volumes)]} if volumes else {})})
    chapters = [{"start": t["start"], "title": t["lines"][0], "project": t["lines"][1] if len(t["lines"]) > 1 else ""}
                for t in sorted(texts, key=lambda t: t["start"]) if "lower third" in t["preset"].lower()]
    for a, b in zip(chapters, [*chapters[1:], {"start": length}]):
        a["seconds"] = round(b["start"] - a["start"], 1)
    return {"kind": "outline", "name": timeline.GetName(), "seconds": length, "fps": fps,
            "size": [int(timeline.GetSetting("timelineResolutionWidth")), int(timeline.GetSetting("timelineResolutionHeight"))],
            "chapters": chapters, "tracks": tracks, "texts": texts, "microphones": dict(routing), "offline": sorted(offline)}


def outline_report(data: dict[str, Any]) -> str:
    """The outline as a page to read. A chapter that names another project is pointed out."""
    usual = Counter(c["project"] for c in data["chapters"]).most_common(1)
    rows = [f"# {data['name']}", "", f"{data['seconds'] / 60:.1f} min, {data['size'][0]}x{data['size'][1]}, {data['fps']:g} fps", "",
            "## Chapters", "", "| Starts | Lasts | Chapter | Line 2 |", "|---|---|---|---|"]
    if data["chapters"]:
        rows.append(f"| 0:00 | {data['chapters'][0]['start']:.0f} s | (hook, intro, welcome) | |")
    for c in data["chapters"]:
        odd = "  <- differs from the others" if usual and c["project"] != usual[0][0] else ""
        rows.append(f"| {int(c['start'] // 60)}:{int(c['start'] % 60):02d} | {c['seconds']:.0f} s | {c['title']} | {c['project']}{odd} |")
    rows += ["", "## Tracks", "", "| Track | Items | Typical | Share of film | Mostly |", "|---|---|---|---|---|"]
    for t in data["tracks"]:
        volume = f"; {t['volume_db'][0]:g} to {t['volume_db'][1]:g} dB" if "volume_db" in t else ""
        rows.append(f"| {t['track']} {t['name']} | {t['items']} | {t['typical_seconds']} s | {t['total_seconds'] / max(data['seconds'], 1):.0%} "
                    f"| {', '.join(t['mostly'])}{volume} |")
    looks: dict[tuple[str, str], list[str]] = {}
    for t in data["texts"]:
        for font in t["fonts"]:
            looks.setdefault((t["preset"], font), []).append(" / ".join(t["lines"])[:60])
    rows += ["", "## Text", "", "| Preset | Font, size | Used | Example |", "|---|---|---|---|"]
    rows += [f"| {p} | {f} | {len(v)} | {v[0]} |" for (p, f), v in looks.items()]
    rows += ["", "## Microphones", ""] + [f"- {k}: {v} clips" for k, v in data["microphones"].items()]
    if data["offline"]:
        rows += ["", f"## Offline media: {len(data['offline'])} files", "", "Their pictures cannot be studied. Do not relink the user's project; ask."]
    return "\n".join(rows) + "\n"


def study(name: str, times: list[float] | None = None) -> dict[str, Any]:
    """Outline a timeline of the open project into the cache, with a frame for each moment asked for (or each chapter)."""
    project = connect().GetProjectManager().GetCurrentProject()
    if project is None:
        raise ResolveConnectionError("No project is open in DaVinci Resolve.")
    timeline = _timeline(project, name)
    data = outline(timeline)
    folder = cache.ensure_root() / "studies" / cache.slugify(f"{project.GetName()} {name}")
    folder.mkdir(parents=True, exist_ok=True)
    cache.write_json(folder / "outline.json", data)
    (folder / "outline.md").write_text(outline_report(data), encoding="utf-8")
    moments = times or sorted({1.0, *(c["start"] + 2.5 for c in data["chapters"]), max(data["seconds"] - 5, 0)})
    return {"folder": folder, "data": data, "frames": frames(timeline, moments, folder / "frames")}


def _timeline(project, name: str):
    for i in range(1, (project.GetTimelineCount() or 0) + 1):
        timeline = project.GetTimelineByIndex(i)
        if timeline and timeline.GetName() == name:
            return timeline
    raise ResolveConnectionError(f"No timeline called {name!r} in {project.GetName()!r}.")


def frames(timeline, times: list[float], folder: Path, seconds: float = 25) -> list[Path]:
    """Finished frames, with titles and colour. Resolve gives black pictures until its viewer wakes up, so dark ones are asked for again."""
    image, *_ = need_pillow()
    folder.mkdir(parents=True, exist_ok=True)
    fps, made, until = float(timeline.GetSetting("timelineFrameRate")), [], time.time() + seconds
    for at in times:
        out = folder / f"{at:07.1f}.jpg"
        for _ in range(12):
            timeline.ExportFrame(round(at * fps), {"outputType": "file", "filePath": str(out), "maxDimension": 960, "quality": 85})
            if out.exists() and image.open(out).convert("L").getextrema()[1] > 12 or time.time() > until:
                break
            time.sleep(0.7)
        if out.exists():
            made.append(out)
    return made


# ---------------------------------------------------------------- a plan

@dataclass
class Placed:
    """Where every part sits, in timeline frames, and what goes on top of it."""
    fps: float
    total: int
    parts: list[dict[str, Any]]
    covers: list[dict[str, Any]] = field(default_factory=list)
    chapters: list[dict[str, Any]] = field(default_factory=list)
    lists: list[dict[str, Any]] = field(default_factory=list)
    labels: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def at(self, part_id: str, moment: float | None, default: str = "in") -> int:
        """The timeline frame of a moment given in a part's own clip seconds."""
        part = next(p for p in self.parts if p["id"] == part_id)
        if moment is None:
            return part["start"] if default == "in" else part["end"]
        return part["start"] + round((moment - part.get("in", 0)) * self.fps)


def shots(part: dict[str, Any], fps: float) -> list[dict[str, Any]]:
    """The presenter's picture in pieces, one for each framing in the part's `frames`. Without `frames` it is one piece."""
    marks = sorted(part.get("frames") or [], key=lambda f: f.get("at", part["in"]))
    looks = [{"zoom": part.get("zoom", 1.0), "center": part.get("center", (0.5, 0.5)), "start": part["start"]}]
    for mark in marks:
        start = part["start"] + max(0, round((mark.get("at", part["in"]) - part["in"]) * fps))
        look = {"zoom": mark.get("zoom", 1.0), "center": mark.get("center", (0.5, 0.5)), "start": start}
        looks = [*(x for x in looks if x["start"] < start), look]
    return [{**look, "end": end, "in": part["in"] + (look["start"] - part["start"]) / fps}
            for look, end in zip(looks, [*(x["start"] for x in looks[1:]), part["end"]])]


def load(path: str | Path) -> dict[str, Any]:
    file = Path(path).expanduser()
    if not file.is_file():
        raise EditError(f"No plan at {file}")
    try:
        plan = json.loads(file.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise EditError(f"{file.name} is not valid JSON: {exc}") from None
    plan["_folder"] = str(file.resolve().parent)
    return plan


def _file(plan: dict[str, Any], path: str) -> Path:
    found = Path(path).expanduser()
    return found if found.is_absolute() else Path(plan["_folder"]) / found


def lay_out(plan: dict[str, Any], offline: list[str] | None = None) -> Placed:
    """Work out every position and list every mistake at once.

    Give a list as `offline` to look at a plan while its drive is away: missing files are added to it instead of refused.
    """
    fps, media, errors, warnings = float(plan.get("fps", 30)), plan.get("media", {}), [], []
    for key in ("title", "project", "parts", "media"):
        if not plan.get(key):
            errors.append(f"the plan has no {key!r}")
    if errors:
        raise EditError("\n".join(errors))
    if plan.get("music"):
        errors.append("music: this format is built without music. Add it only after the user asks, by hand or in a later pass")
    lengths: dict[str, float] = {}
    for key, path in media.items():
        file = _file(plan, path)
        if not file.is_file():
            if offline is None:
                errors.append(f"media {key}: file not found: {file}")
            else:
                offline.append(str(file))
        else:
            lengths[key] = 1e9 if is_image(file) else probe(file)["duration"]
    intro = plan.get("brand", {}).get("intro")
    clock, parts, seen = 0, [], set()
    for part in plan["parts"]:
        part = dict(part)
        where = f"part {part.get('id')}"
        if part.get("mic", "left") not in ("left", "right", "both"):
            errors.append(f"{where}: mic must be left, right or both")
        if not part.get("id") or part["id"] in seen:
            errors.append(f"{where}: every part needs its own id")
        seen.add(part.get("id"))
        if part.get("intro"):
            if not intro or not _file(plan, intro["path"]).is_file():
                if intro and offline is not None and intro.get("seconds"):
                    offline.append(str(_file(plan, intro["path"])))
                else:
                    errors.append(f"{where}: brand.intro has no file")
                    continue
            part.update({"in": float(intro.get("in", 0))})
            part["out"] = part["in"] + float(intro.get("seconds") or probe(_file(plan, intro["path"]))["duration"] - part["in"])
        elif part.get("clip") not in media:
            errors.append(f"{where}: unknown clip {part.get('clip')!r}")
            continue
        elif not 0 <= part.get("in", -1) < part.get("out", -1) <= lengths.get(part["clip"], 1e9) + 0.05:
            errors.append(f"{where}: in and out must be inside the clip, which is {lengths.get(part['clip'], 0):.1f} s long")
            continue
        size = round((part["out"] - part["in"]) * fps)
        part.update(start=clock, end=clock + size)
        parts.append(part)
        clock += size
    placed = Placed(fps, clock, parts, warnings=warnings)
    known = {p["id"] for p in parts}
    for part in parts:
        last = None
        for cover in sorted(part.get("covers", []), key=lambda c: c.get("at", part["in"])):
            where, clip = f"cover {cover.get('clip')} in {part['id']}", cover.get("clip")
            at, seconds, source = cover.get("at", part["in"]), cover.get("seconds", 3.0), cover.get("in", 0.0)
            if clip not in media:
                errors.append(f"{where}: unknown clip")
                continue
            if source + seconds > lengths.get(clip, 1e9) + 0.05:
                errors.append(f"{where}: needs {source + seconds:.1f} s, but the clip is {lengths[clip]:.1f} s long")
            start = placed.at(part["id"], at)
            end = min(start + round(seconds * fps), clock)
            if start < part["start"] or at >= part["out"]:
                errors.append(f"{where}: at {at} is outside the part ({part['in']} to {part['out']})")
            if last is not None and start < last:
                errors.append(f"{where}: overlaps the cover before it")
            last = end
            placed.covers.append({**cover, "in": source, "start": start, "end": end, "part": part["id"]})
        for mark in part.get("frames", []):
            if not part["in"] <= mark.get("at", part["in"]) < part["out"]:
                errors.append(f"part {part['id']}: the framing at {mark['at']} is outside the part ({part['in']} to {part['out']})")
        if part.get("chapter"):
            placed.chapters.append({"title": part["chapter"], "start": part["start"], "end": min(part["start"] + round(CHAPTER_SECONDS * fps), clock)})
    placed.covers.sort(key=lambda c: c["start"])
    for a, b in zip(placed.covers, placed.covers[1:]):
        if b["start"] < a["end"]:                       # a cover may run into the next part, but not over its cover
            a["end"] = b["start"]
    for a, b in zip(placed.covers, placed.covers[1:] + [None]):         # rounding can leave a frame or two of the presenter
        stop = min(x for x in (b and b["start"], next(p["end"] for p in parts if p["id"] == a["part"]), clock) if x and x >= a["end"]) if a["end"] < clock else clock
        a["end"] = stop if stop - a["end"] <= 2 else a["end"]
    for entry in plan.get("lists", []):
        missing = [i.get("part") for i in entry.get("items", []) if i.get("part") not in known] + \
                  ([entry["to"]] if entry.get("to") not in known else [])
        if missing or not entry.get("items"):
            errors.append(f"list {entry.get('heading')!r}: unknown part {missing}" if missing else f"list {entry.get('heading')!r}: no items")
            continue
        end = placed.at(entry["to"], None, "out")
        rows = [{"text": i["text"], "start": placed.at(i["part"], i.get("at"))} for i in entry["items"]]
        begin = placed.at(entry["from"], entry.get("at")) if entry.get("from") in known else rows[0]["start"]
        placed.lists.append({"heading": entry["heading"], "start": min(begin, rows[0]["start"]), "end": end, "rows": rows})
    for label in plan.get("labels", []):
        if label.get("part") not in known:
            errors.append(f"label {label.get('lines')}: unknown part {label.get('part')!r}")
            continue
        start = placed.at(label["part"], label.get("at"))
        placed.labels.append({**label, "start": start, "end": min(start + round(label.get("seconds", 4) * fps), clock)})
    contact = plan.get("host", {}).get("from")
    if plan.get("host", {}).get("mic", "left") not in mics.CHANNEL:
        errors.append("host.mic must be left or right: the presenter's own microphone")
    if contact and contact not in known:
        errors.append(f"host.from: unknown part {contact!r}")
    if errors:
        raise EditError("\n".join(errors))
    talk = [p for p in parts if not p.get("intro")]
    covered = sum(c["end"] - c["start"] for c in placed.covers) / max(sum(p["end"] - p["start"] for p in talk), 1)
    if covered < 0.2:
        warnings.append(f"cutaways cover {covered:.0%} of the talking; the reference films cover 30 to 50%")
    for part in talk:
        busy = sorted((c["start"], c["end"]) for c in placed.covers if c["start"] < part["end"] and c["end"] > part["start"])
        edges = [part["start"], *[x for span in busy for x in span], part["end"]]
        bare = max(b - a for a, b in zip(edges[::2], edges[1::2])) / fps
        flashes = [f"{a / fps:.1f}s" for a, b in zip(edges[::2], edges[1::2]) if 0 < b - a < FLASH_SECONDS * fps]
        if part.get("mic") == "both":
            warnings.append(f"part {part['id']} plays both microphones: right only when two hosts are seen talking to each other")
        if flashes:
            warnings.append(f"part {part['id']}: the presenter flashes up between cutaways at {', '.join(flashes)}; make the cutaways meet")
        if bare > 30 and not part.get("tour"):
            warnings.append(f"part {part['id']}: {bare:.0f} s of the presenter without a cutaway")
    return placed


def corrected(words: list[list[Any]], fixes: list[list[str]]) -> list[list[Any]]:
    """Join split words ("semi" "-D") and swap misheard ones, also when they run over several words."""
    joined: list[list[Any]] = []
    for word in words:
        if joined and word[0].startswith("-"):
            joined[-1] = [joined[-1][0] + word[0], joined[-1][1], word[2]]
        else:
            joined.append(list(word))
    for wrong, right in fixes:
        parts, i = wrong.split(), 0
        while parts and i <= len(joined) - len(parts):
            run = joined[i:i + len(parts)]
            tail = re.fullmatch(rf"{re.escape(parts[-1])}(\W.*)?", run[-1][0], re.IGNORECASE)
            if tail and all(a.lower() == b[0].lower() for a, b in zip(parts[:-1], run)):
                joined[i:i + len(parts)] = [[right + (tail.group(1) or ""), run[0][1], run[-1][2]]]
            i += 1
    return joined


def subtitles(plan: dict[str, Any], placed: Placed, longest: int = 42) -> list[tuple[float, float, str]]:
    """Short lines from the transcripts, on the film's clock. `fixes` corrects words the transcript misheard."""
    out: list[tuple[float, float, str]] = []
    for part in placed.parts:
        path = plan.get("words", {}).get(part.get("clip"))
        if not path:
            continue
        data = json.loads(_file(plan, path).read_text(encoding="utf-8"))
        words = [w for w in (data["words"] if isinstance(data, dict) else data) if part["in"] - 0.15 <= w[1] and w[1] < part["out"] - 0.05]
        words = corrected(words, plan.get("fixes", []))
        shift, line = placed.at(part["id"], part["in"]) / placed.fps - part["in"], []
        for i, word in enumerate(words):
            line.append(word)
            text, after = " ".join(w[0] for w in line), words[i + 1] if i + 1 < len(words) else None
            full = after is not None and len(text) + len(after[0]) + 1 > longest
            if full and CUT_WORDS.search(after[0]) and len(after[0]) < 9:       # do not leave one short word for the next line
                full = False
            if after is None or CUT_WORDS.search(word[0]) or full or after[1] - word[2] > 0.7:
                out.append((max(line[0][1] + shift, part["start"] / placed.fps), min(word[2] + shift + 0.15, part["end"] / placed.fps), text))
                line = []
    for i in range(len(out) - 1):                        # never two at once, and never a flash
        start, end, text = out[i]
        out[i] = (start, min(max(end, start + 0.7), out[i + 1][0]), text)
    return [row for row in out if row[1] > row[0]]


def in_step(lines: list[Any], rows: list[tuple[float, float, str]], origin: int, fps: float) -> bool:
    """Whether the subtitle track has every line, and starts and ends where the words do."""
    return len(lines) == len(rows) > 0 and all(abs(lines[n].GetStart() - origin - rows[n][0] * fps) <= 3 for n in (0, -1))


def srt(rows: list[tuple[float, float, str]]) -> str:
    def clock(seconds: float) -> str:
        ms = round(seconds * 1000)
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    return "\n".join(f"{i}\n{clock(a)} --> {clock(b)}\n{text}\n" for i, (a, b, text) in enumerate(rows, 1))


# ---------------------------------------------------------------- building it

def shade(folder: Path, side: str, size: tuple[int, int]) -> Path:
    """A black gradient that keeps text readable: from the bottom for chapters, the right for lists, the top left corner for the contact."""
    image, *_ = need_pillow()
    out = folder / f"shade-{side}-{size[0]}x{size[1]}.png"
    if not out.exists():
        if side == "corner":
            glow = image.radial_gradient("L").crop((128, 128, 256, 256))          # dark at its top left, and gone before its edges
            rim = min(glow.getpixel((127, 0)), glow.getpixel((0, 127)))
            glow = glow.point(lambda v: round(255 * min(1.0, 1.4 * max(0.0, 1 - v / rim) ** 1.3)))
            ramp = image.new("L", size, 0)
            ramp.paste(glow.resize((round(size[0] * 0.45), round(size[1] * 0.4))), (0, 0))
        else:
            ramp = image.linear_gradient("L")             # black at the top, white at the bottom
            if side == "right":
                ramp = ramp.rotate(90)
            ramp = ramp.point(lambda v: max(0, int((v - 90) * 1.5)) if side == "right" else max(0, int((v - 120) * 1.7))).resize(size)
        picture = image.new("RGBA", size, (0, 0, 0, 0))
        picture.putalpha(ramp)
        picture.save(out)
    return out


def voice_level(path: Path, start: float, stop: float, play: str) -> float:
    """The clip volume that brings this stretch to speaking level without clipping."""
    pick = {"left": "pan=mono|c0=c0", "right": "pan=mono|c0=c1"}.get(play, "")
    heard = loudness(path, start, max(stop - start, 1.0), pick)
    if heard["lufs"] <= -65:
        return 0.0
    return round(max(-30.0, min(VOICE_LUFS - heard["lufs"], VOICE_PEAK - heard["true_peak"] + 6, MAX_GAIN)), 1)      # 6 dB for a limiter


def microphones(plan: dict[str, Any], placed: Placed) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """What every talking part plays: one microphone on both sides, the same one through the film, unless the plan says otherwise."""
    talk = {p["id"]: p for p in placed.parts if not p.get("intro")}
    found = {name: dict(mics.listen(_file(plan, plan["media"][p["clip"]]), p["in"], p["out"])) for name, p in talk.items()}
    by_hand = {name: found.pop(name) for name, p in talk.items() if p.get("mic")}
    notes = mics.settle(found, plan.get("host", {}).get("mic"))
    for name, heard in by_hand.items():
        found[name] = {**heard, "play": talk[name]["mic"], "why": "set by hand in the plan"}
    return {name: found[name] for name in talk}, notes


class Builder:
    def __init__(self, plan: dict[str, Any], placed: Placed, project, name: str):
        self.plan, self.placed, self.project = plan, placed, project
        self.size = tuple(plan.get("size", (3840, 2160)))
        self.pool, self.warnings, self.counts = project.GetMediaPool(), list(placed.warnings), Counter()
        self.folder = Path(plan["_folder"]) / "work"
        self.folder.mkdir(parents=True, exist_ok=True)
        root = self.pool.GetRootFolder()
        self.pool.SetCurrentFolder(root)
        self.timeline = self.pool.CreateEmptyTimeline(name)
        if not self.timeline:
            raise ResolveConnectionError(f"Resolve refused to create the timeline {name!r}. Is there an open message in Resolve, or a timeline of that name?")
        project.SetCurrentTimeline(self.timeline)
        self.bin = self.pool.AddSubFolder(root, f"{name} media")
        self.pool.SetCurrentFolder(self.bin)
        self.origin = self.timeline.GetStartFrame()
        for kind, wanted in (("video", TRACKS), ("audio", SOUNDS)):
            while (self.timeline.GetTrackCount(kind) or 0) < len(wanted):
                self.timeline.AddTrack(kind, "stereo") if kind == "audio" else self.timeline.AddTrack(kind)
            for label, n in wanted.items():
                self.timeline.SetTrackName(kind, n, label.capitalize())
        self.clips: dict[str, Any] = {}

    def bring_in(self, paths: list[Path]) -> None:
        wanted = [str(p) for p in dict.fromkeys(paths) if str(p) not in self.clips]
        self.pool.ImportMedia(wanted)
        self.clips.update({str(c.GetClipProperty("File Path")): c for c in self.bin.GetClipList() or []})
        missing = [w for w in wanted if w not in self.clips]
        if missing:
            raise ResolveConnectionError(f"Resolve could not import: {', '.join(missing)}")

    def put(self, kind: str, track: int, path: Path, start: int, end: int, source: float = 0.0):
        clip, frames_ = self.clips[str(path)], end - start
        rate = float(str(clip.GetClipProperty("FPS") or self.placed.fps).split()[0])
        first = 0 if is_image(path) else round(source * rate)
        self.pool.AppendToTimeline([{"mediaPoolItem": clip, "startFrame": first, "endFrame": first + max(1, round(frames_ / self.placed.fps * rate)) - 1,
                                     "trackIndex": track, "recordFrame": self.origin + start, "mediaType": 1 if kind == "video" else 2}])
        item = next((x for x in self.timeline.GetItemListInTrack(kind, track) or [] if x.GetStart() == self.origin + start), None)
        label = f"{kind[0].upper()}{track}"
        if item is None:
            self.warnings.append(f"{label} at {start / self.placed.fps:.1f}s ({path.name}) was not placed")
            return None
        if item.GetDuration() != frames_:
            item.SetEnd(self.origin + end)
        if abs(item.GetDuration() - frames_) > 1:
            self.warnings.append(f"{label} at {start / self.placed.fps:.1f}s is {item.GetDuration()} frames, not {frames_}")
        self.counts[label] += 1
        return item

    def go_to(self, frame: int) -> None:
        fps, frame = round(self.placed.fps), frame + self.origin
        self.timeline.SetCurrentTimecode(f"{frame // fps // 3600:02d}:{frame // fps // 60 % 60:02d}:{frame // fps % 60:02d}:{frame % fps:02d}")

    def subtitles(self, file: Path, rows: list[tuple[float, float, str]]) -> None:
        """A subtitle file lands at the playhead, whatever frame is asked for, so the playhead goes to the start first."""
        clip = next((c for c in self.pool.ImportMedia([str(file)]) or []), None)
        lines: list[Any] = []
        for attempt in range(3 if clip else 0):                # the playhead can still be on its way after the titles, so look where they landed
            self.go_to(0)
            self.pool.AppendToTimeline([{"mediaPoolItem": clip}])
            lines = self.timeline.GetItemListInTrack("subtitle", 1) or []
            if in_step(lines, rows, self.origin, self.placed.fps):
                break
            if lines and attempt < 2:
                self.timeline.DeleteClips(lines, False)
                time.sleep(1)
        else:
            self.warnings.append(f"the subtitles are missing or in the wrong place: {len(lines)} of {len(rows)} lines. The file is {file}")
        self.counts["S1"] = len(lines)

    def title(self, preset: str, track: int, start: int, end: int, values: list[dict[str, Any]], parts: dict[str, dict[str, Any]] | None = None):
        """Titles can only be inserted at the playhead, which would push everything aside. So: insert past the end, then move."""
        fps = round(self.placed.fps)
        self.go_to(self.placed.total + 60 * fps)
        item = self.timeline.InsertFusionTitleIntoTimeline(preset)
        if not item:
            self.warnings.append(f"Resolve has no title called {preset!r}")
            return None
        if not item.SetEnd(item.GetStart() + end - start) or not self.timeline.MoveItems([item], {"trackIndex": track, "startFrame": self.origin + start}):
            self.warnings.append(f"title {values[0].get('StyledText')!r} could not be placed")
            self.timeline.DeleteClips([item], False)
            return None
        for tool, inputs in zip(_texts(item), values):
            for key, value in inputs.items():
                tool.SetInput(key, value)
        for name, inputs in (parts or {}).items():       # the preset's own frame and lines
            tool = item.GetFusionCompByIndex(1).FindTool(name)
            for key, value in inputs.items() if tool else ():
                tool.SetInput(key, value)
        self.counts[f"V{track}"] += 1
        return item


def build(plan: dict[str, Any], name: str | None = None) -> dict[str, Any]:
    """Add the plan as a new timeline to the open project, which must be the plan's own project. Nothing is saved or overwritten."""
    placed = lay_out(plan)
    project = connect().GetProjectManager().GetCurrentProject()
    wanted = plan.get("resolve_project", plan["project"])
    if project is None or project.GetName() != wanted:
        raise ResolveConnectionError(f"The open project is {project and project.GetName()!r}, not {wanted!r}. Nothing was changed.")
    make = Builder(plan, placed, project, name or plan["title"])
    fps, media = placed.fps, {k: _file(plan, v) for k, v in plan["media"].items()}
    brand = {k: _file(plan, v["path"] if isinstance(v, dict) else v) for k, v in plan.get("brand", {}).items()}
    effects = {k: _file(plan, v) for k, v in plan.get("effects", {}).items()}
    bottom, right, corner = (shade(make.folder, side, make.size) for side in ("bottom", "right", "corner"))
    used = [media[p["clip"]] for p in placed.parts if p.get("clip")] + [media[c["clip"]] for c in placed.covers]
    make.bring_in([*used, *brand.values(), *effects.values(), bottom, right, corner])

    from resolve_tools.build import framing, install_look
    info = {path: probe(path) for path in dict.fromkeys(used)}
    shot = {info[media[p["clip"]]].get("hdr") for p in placed.parts if p.get("clip")}      # the grade is for the shoot, not for stock in another format
    looks = {path: install_look(i["hdr"], plan.get("grade", {}) if i["hdr"] in shot else {}) for path, i in info.items() if i.get("hdr")}
    project.RefreshLUTList()

    def dress(item, path: Path, piece: dict[str, Any]) -> None:
        for key, value in framing(info[path], make.size, piece.get("zoom", 1.0), piece.get("center", (0.5, 0.5))).items():
            item.SetProperty(key, value)
        if path in looks and not (looks[path] and item.SetLUT(1, looks[path])):
            make.warnings.append(f"{path.name}: set its HDR conversion by hand")

    sound_of, notes = microphones(plan, placed)
    make.warnings += notes
    for part in placed.parts:
        if part.get("intro"):
            make.put("video", TRACKS["graphics"], brand["intro"], part["start"], part["end"], part["in"])
            sound = make.put("audio", SOUNDS["intro"], brand["intro"], part["start"], part["end"], part["in"])
            if sound:
                sound.SetProperty("AudioVolume", float(plan["brand"]["intro"].get("gain_db", -10)))
                if not plan["brand"]["intro"].get("sound"):
                    sound.SetClipEnabled(False)
                    make.warnings.append("the intro's sound is on the timeline but switched off, because logo films often have music in them")
            continue
        path = media[part["clip"]]
        pictures = []
        for shot_ in shots(part, fps):
            picture = make.put("video", TRACKS["presenter"], path, shot_["start"], shot_["end"], shot_["in"])
            if picture:
                dress(picture, path, shot_)
                pictures.append(picture)
        voice = make.put("audio", SOUNDS["voice"], path, part["start"], part["end"], part["in"])
        if voice:
            play = sound_of[part["id"]]["play"]
            mics.assign(voice, play)
            voice.SetProperty("AudioVolume", voice_level(path, part["in"], part["out"], play))
        if pictures and voice:
            make.timeline.SetClipsLinked([*pictures, voice], True)
    for cover in placed.covers:
        path = media[cover["clip"]]
        item = make.put("video", TRACKS["cutaways"], path, cover["start"], cover["end"], cover["in"])
        if item:
            dress(item, path, cover)
        if cover.get("sound"):
            heard = make.put("audio", SOUNDS["cutaway sound"], path, cover["start"], cover["end"], cover["in"])
            if heard:
                heard.SetProperty("AudioVolume", float(cover["sound"]) if not isinstance(cover["sound"], bool) else -6.0)

    for chapter in placed.chapters:
        under = make.put("video", TRACKS["chapter shade"], bottom, chapter["start"], chapter["end"])
        if under:
            under.SetProperty("Opacity", 75.0)
        make.title(CHAPTER_TITLE, TRACKS["chapters"], chapter["start"], chapter["end"],
                   [{"StyledText": chapter["title"], "Font": "Open Sans", "Style": "Bold"}, {"StyledText": plan["project"], "Font": "Open Sans", "Style": "Light"}], CHAPTER_LINE)
        if "chapter" in effects:
            sound = make.put("audio", SOUNDS["effects"], effects["chapter"], chapter["start"], chapter["start"] + round(probe(effects["chapter"])["duration"] * fps))
            if sound:
                sound.SetProperty("AudioVolume", -10.0)
    look = {"Font": "Montserrat", "Red1": 1.0, "Green1": 1.0, "Blue1": 1.0, "HorizontalLeftCenterRight": 1.0}      # 1 = text ends at its centre point
    for entry in placed.lists:
        under = make.put("video", TRACKS["shade"], right, entry["start"], entry["end"])
        if under:
            under.SetProperty("Opacity", 85.0)
        make.title("Text+", TRACKS["text"], entry["start"], entry["end"], [{**look, "StyledText": entry["heading"], "Style": "SemiBold", "Size": 0.045, "Center": {1: 0.953, 2: 0.612}}])
        for n, row in enumerate(entry["rows"]):
            make.title("Text+", TRACKS["text 2"] + n, row["start"], entry["end"],
                       [{**look, "StyledText": row["text"], "Style": "Medium", "Size": 0.029, "Center": {1: 0.953, 2: 0.545 - 0.058 * n}}])
    for label in placed.labels:
        under = make.put("video", TRACKS["shade"], right, label["start"], label["end"])
        if under:
            under.SetProperty("Opacity", 75.0)
        make.title("Text+", TRACKS["text"], label["start"], label["end"],
                   [{**look, "StyledText": "\n".join(label["lines"]), "Style": "SemiBold", "Size": label.get("size", 0.05), "Center": {1: 0.953, 2: 0.5}}])
    host = plan.get("host", {})
    begin = placed.at(host["from"], None) if host.get("from") else 0
    if host.get("name"):
        under = make.put("video", TRACKS["contact shade"], corner, begin, placed.total)
        if under:
            under.SetProperty("Opacity", 45.0)
        make.title(CONTACT_TITLE, TRACKS["contact"], begin, placed.total,
                   [{"StyledText": "\n".join(x for x in (host["name"], host.get("contact")) if x), "Size": 0.0354}, {"StyledText": ""}], CONTACT_PLACE)
    if "logo" in brand:
        logo = make.put("video", TRACKS["logo"], brand["logo"], 0, placed.total)
        for key, value in plan["brand"]["logo"].items() if logo and isinstance(plan["brand"]["logo"], dict) else ():
            if key != "path":
                logo.SetProperty(key, value)
    rows = subtitles(plan, placed)
    file = make.folder / f"{cache.slugify(make.timeline.GetName())}.srt"
    if rows:
        file.write_text(srt(rows), encoding="utf-8")
        make.subtitles(file, rows)
    return {"project": project.GetName(), "timeline": make.timeline, "items": dict(make.counts), "microphones": sound_of, "warnings": make.warnings,
            "seconds": placed.total / fps, "subtitles": file if rows else None}


def verify(timeline, plan: dict[str, Any]) -> list[tuple[bool, str]]:
    """Read the built timeline back and compare it with the plan."""
    placed, found = lay_out(plan), outline(timeline)
    count = {t["track"]: t["items"] for t in found["tracks"]}
    talk = [p for p in placed.parts if not p.get("intro")]
    wanted = sum(len(shots(p, placed.fps)) for p in talk)
    results = [(abs(found["seconds"] - placed.total / placed.fps) < 0.2, f"length {found['seconds']} s, planned {placed.total / placed.fps:.1f} s"),
               (count.get("V1") == wanted and count.get("A1") == len(talk),
                f"{count.get('V1')} presenter clips and {count.get('A1')} voice clips, planned {wanted} and {len(talk)}"),
               (count.get("V2", 0) == len(placed.covers), f"{count.get('V2', 0)} cutaways, planned {len(placed.covers)}"),
               ([c["title"] for c in found["chapters"]] == [c["title"] for c in placed.chapters], f"{len(found['chapters'])} chapter titles, planned {len(placed.chapters)}"),
               (all(c["project"] == plan["project"] for c in found["chapters"]), f"every chapter names {plan['project']!r}"),
               (not found["offline"], f"{len(found['offline'])} files offline")]
    rows, lines = subtitles(plan, placed), timeline.GetItemListInTrack("subtitle", 1) or []
    if rows:
        results.append((in_step(lines, rows, timeline.GetStartFrame(), placed.fps), f"{len(lines)} subtitle lines, planned {len(rows)}, in step with the voice"))
    sound_of, wrong = microphones(plan, placed)[0], []
    for part, item in zip(talk, timeline.GetItemListInTrack("audio", 1) or []):
        play = sound_of[part["id"]]["play"]
        want = [mics.CHANNEL[play]] * 2 if play in mics.CHANNEL else [1, 2]
        if mics.channels_of(item) != want:
            wrong.append((False, f"part {part['id']} is set to channels {mics.channels_of(item)}, wanted {want}"))
    sides = Counter(s["play"] for s in sound_of.values())
    results += wrong or [(True, "microphone settings: " + ", ".join(f"{n} parts on {'both sides as recorded' if side == 'both' else f'the {side} one for both ears'}" for side, n in sides.items())
                          + ". A setting is not the sound: check an export with --sound")]
    for n in range(1, (timeline.GetTrackCount("audio") or 0) + 1):
        if "music" in timeline.GetTrackName("audio", n).lower() and timeline.GetItemListInTrack("audio", n):
            results.append((False, "there is music on the timeline; the user has to ask for it first"))
    return results


def listen_back(film: Path, plan: dict[str, Any]) -> list[tuple[bool, str]]:
    """Compare the sound of an exported film with the plan: which microphone is really heard in every talking part."""
    if not film.is_file():
        raise EditError(f"No film at {film}")
    placed, results = lay_out(plan), []
    sound_of = microphones(plan, placed)[0]
    for part in placed.parts:
        want = sound_of.get(part["id"])
        if want is None or want["case"] == "same":              # both sides carry one sound, so either is right
            continue
        heard = mics.played(film, part["start"] / placed.fps, _file(plan, plan["media"][part["clip"]]), part["in"], part["out"])
        clock = f"{int(part['start'] / placed.fps) // 60}:{int(part['start'] / placed.fps) % 60:02d}"
        results.append((heard["play"] == want["play"], f"{clock} part {part['id']}: {heard['why']}" + ("" if heard["play"] == want["play"] else f", wanted {want['play']}")))
    return results
