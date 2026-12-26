"""The edit file: one JSON document that describes a finished video.

All times inside a scene are seconds in that scene's own clip, the same clock a transcript uses.
Trimming a scene therefore never moves its text or cutaways off the words. The full format is
documented in skills/standalone-video-editor/reference/edit-format.md.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from resolve_tools import cache
from resolve_tools.color import GRADE_KEYS, GRADE_LIMITS
from resolve_tools.media import MediaError, is_image, probe

DEFAULT_STYLE = {"font": None, "size": 96, "color": "#FFFFFF", "y": 0.72, "tracking": 0, "reveal": "words", "shadow": 0.9}
REVEALS = ("words", "fade", "none")
NUMBER = re.compile(r"^(\D*)(\d[\d,]*)(\D*)$")


class EditError(ValueError):
    """Raised when an edit file cannot be used. The message lists every problem found."""


@dataclass
class Word:
    text: str
    style: str
    line: int
    frame: int
    count: int = 0       # frames spent counting up, 0 for ordinary words


@dataclass
class Title:
    start: int
    end: int
    lines: list[dict[str, Any]]
    words: list[Word] = field(default_factory=list)


@dataclass
class Piece:
    clip: str
    source: float
    frames: int
    zoom: float
    center: tuple[float, float]
    start: int = 0
    layer: str = "scene"
    grade: dict[str, Any] = field(default_factory=dict)
    stabilize: float = 0.0


@dataclass
class Plan:
    fps: float
    total: int
    end_card_at: int
    pieces: list[Piece]
    titles: list[Title]
    scenes: dict[str, tuple[int, int]]      # id -> (first frame, frames)
    warnings: list[str]


# ---------------------------------------------------------------- loading

def edit_path(name_or_path: str) -> Path:
    """An existing file or folder wins; anything else is the name of an edit in the cache."""
    path = Path(name_or_path).expanduser()
    if path.is_dir():
        path = path / "edit.json"
    if path.is_file():
        return path.resolve()
    return cache.cache_root() / "edits" / cache.slugify(name_or_path) / "edit.json"


def load(name_or_path: str) -> dict[str, Any]:
    path = edit_path(name_or_path)
    if not path.is_file():
        raise EditError(f"No edit file at {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EditError(f"{path} is not valid JSON: {exc}") from exc
    data["_folder"] = str(path.parent)
    return data


def media_file(edit: dict[str, Any], value: str) -> Path:
    path = Path(os.path.expandvars(value)).expanduser()
    return path if path.is_absolute() else Path(edit["_folder"]) / path


def style_of(edit: dict[str, Any], name: str) -> dict[str, Any]:
    return {**DEFAULT_STYLE, **edit.get("styles", {}).get(name, {})}


def canvas(edit: dict[str, Any]) -> tuple[int, int]:
    width, height = edit.get("canvas", [1080, 1920])
    return int(width), int(height)


# ---------------------------------------------------------------- matching text to speech

def _plain(text: str) -> str:
    return re.sub(r"[^\w]+", "", text.lower())


def spoken_times(tokens: list[str], words: list[list], begin: float, end: float) -> list[tuple[float, float] | None]:
    """When each token is said, looking only between `begin` and `end` and only forwards.

    Speech tools split numbers ("1", ",109"), so up to four neighbours may join to make one token.
    """
    heard = [(_plain(w[0]), float(w[1]), float(w[2])) for w in words if begin - 0.3 <= float(w[1]) < end]
    found: list[tuple[float, float] | None] = []
    here = 0
    for token in map(_plain, tokens):
        hit = None
        for i in range(here, len(heard)):
            for size in range(1, 5):
                if token and i + size <= len(heard) and "".join(h[0] for h in heard[i:i + size]) == token:
                    hit = (heard[i][1], heard[i + size - 1][2])
                    here = i + size
                    break
            if hit:
                break
        found.append(hit)
    return found


def _fill_gaps(times: list[tuple[float, float] | None], begin: float, end: float) -> list[tuple[float, float]]:
    """Words that were not heard (shown but not said) come in with, or just after, their neighbour."""
    out: list[tuple[float, float]] = []
    for i, time in enumerate(times):
        if time is None:
            later = next((t for t in times[i + 1:] if t), None)
            start = out[-1][0] + 0.12 if out else (max(begin, later[0] - 0.25) if later else begin)
            if later:
                start = min(start, later[0])
            time = (min(start, end), min(start + 0.3, end))
        out.append(time)
    return out


# ---------------------------------------------------------------- laying out the timeline

def plan(edit: dict[str, Any], offline: list[str] | None = None) -> Plan:
    """Check the edit and place everything on whole frames. Raises EditError listing every problem.

    Give a list as `offline` to look at an edit while its drive is away: missing files are added to it instead of refused.
    """
    errors: list[str] = []
    warnings: list[str] = []
    fps = float(edit.get("fps", 30))
    to_frames = lambda seconds: int(round(seconds * fps))  # noqa: E731
    media = edit.get("media", {})
    info: dict[str, dict[str, Any]] = {}
    for key, item in media.items():
        path = media_file(edit, item["path"])
        try:
            info[key] = probe(path)
        except MediaError as exc:
            if offline is None or path.is_file():
                errors.append(f"media {key!r}: {exc}")
            else:
                offline.append(str(path))

    def clip_ok(where: str, clip: str, source: float, seconds: float) -> bool:
        if clip not in media:
            errors.append(f"{where}: clip {clip!r} is not listed in media")
            return False
        have = info.get(clip)
        if have and not have["has_video"]:
            errors.append(f"{where}: {clip!r} has no picture")
        if have and not is_image(have["path"]) and source + seconds > have["duration"] + 0.05:
            errors.append(f"{where}: needs {clip!r} up to {source + seconds:.2f}s, but it is {have['duration']:.2f}s long")
        return True

    def graded(where: str, clip: str, own: dict[str, Any]) -> dict[str, Any]:
        """The whole edit's grade, then the clip's, then this scene's or cutaway's. The nearest wins."""
        grade = {**edit.get("grade", {}), **media.get(clip, {}).get("grade", {}), **own.get("grade", {})}
        unknown = set(grade) - set(GRADE_KEYS)
        if unknown:
            errors.append(f"{where}: unknown grade setting {', '.join(sorted(unknown))}")
        for key, (low, high) in GRADE_LIMITS.items():
            if grade.get(key) is not None and not low <= grade[key] <= high:
                errors.append(f"{where}: grade {key} must be between {low} and {high}")
        if grade.get("white") and (len(grade["white"]) != 3 or min(grade["white"]) <= 0):
            errors.append(f"{where}: grade white needs three numbers above 0")
        return {k: v for k, v in grade.items() if v is not None}

    def steadied(where: str, clip: str, own: dict[str, Any]) -> float:
        """How much to stabilise, 0 to 1. The nearest setting wins, as with the grade."""
        value = own.get("stabilize", media.get(clip, {}).get("stabilize", edit.get("stabilize", 0)))
        if not isinstance(value, (int, float)) or not 0 <= value <= 1:
            errors.append(f"{where}: stabilize must be between 0 and 1")
            return 0.0
        return float(value)

    scenes: dict[str, tuple[int, int]] = {}
    pieces: list[Piece] = []
    clock = 0
    for scene in edit.get("scenes", []):
        name = scene.get("id")
        if not name or name in scenes:
            errors.append(f"scene ids must be present and unique: {name!r}")
            continue
        first, last = float(scene["in"]), float(scene["out"])
        frames = to_frames(last) - to_frames(first)
        if frames < 1:
            errors.append(f"scene {name!r}: out must be after in")
            continue
        clip_ok(f"scene {name!r}", scene["clip"], first, last - first)
        scenes[name] = (clock, frames)
        look = (float(scene.get("zoom", 1)), tuple(scene.get("center", (0.5, 0.5))))
        colour = graded(f"scene {name!r}", scene["clip"], scene)
        steady = steadied(f"scene {name!r}", scene["clip"], scene)
        done = 0
        for cut in sorted(scene.get("cutaways", []), key=lambda c: c.get("from", first)):
            where = f"cutaway {cut['clip']!r} in scene {name!r}"
            at = to_frames(cut.get("from", first)) - to_frames(first)
            stop = min(to_frames(cut.get("to", last)) - to_frames(first), frames)
            if at < done or stop <= at:
                errors.append(f"{where}: overlaps another cutaway, or falls outside the scene")
                continue
            clip_ok(where, cut["clip"], float(cut.get("in", 0)), (stop - at) / fps)
            if at > done:
                pieces.append(Piece(scene["clip"], first + done / fps, at - done, *look, start=clock + done, grade=colour, stabilize=steady))
            pieces.append(Piece(cut["clip"], float(cut.get("in", 0)), stop - at, float(cut.get("zoom", 1)),
                                tuple(cut.get("center", (0.5, 0.5))), start=clock + at, layer="cutaway", grade=graded(where, cut["clip"], cut),
                                stabilize=steadied(where, cut["clip"], cut)))
            done = stop
        if done < frames:
            pieces.append(Piece(scene["clip"], first + done / fps, frames - done, *look, start=clock + done, grade=colour, stabilize=steady))
        clock += frames
    if not scenes:
        errors.append("the edit has no scenes")
    by_id = {s.get("id"): s for s in edit.get("scenes", [])}

    transcripts: dict[str, list] = {}
    for key, item in media.items():
        if item.get("words"):
            path = media_file(edit, item["words"])
            if path.is_file():
                raw = json.loads(path.read_text(encoding="utf-8"))
                transcripts[key] = raw if isinstance(raw, list) else raw.get("words") or raw.get("w") or []
            else:
                errors.append(f"media {key!r}: transcript not found: {path}")

    titles: list[Title] = []
    for number, entry in enumerate(edit.get("text", []), 1):
        where = f"text {number}"
        if entry.get("scene") not in scenes:
            errors.append(f"{where}: unknown scene {entry.get('scene')!r}")
            continue
        scene = by_id[entry["scene"]]
        offset = scenes[entry["scene"]][0] - to_frames(scene["in"])
        begin = float(entry.get("from", scene["in"]))
        if entry.get("to_scene"):
            if entry["to_scene"] not in scenes:
                errors.append(f"{where}: unknown scene {entry['to_scene']!r}")
                continue
            hold = scenes[entry["to_scene"]]
            other = by_id[entry["to_scene"]]
            stop = hold[0] + to_frames(entry["to"]) - to_frames(other["in"]) if "to" in entry else sum(hold)
        else:
            stop = to_frames(entry["to"]) + offset if "to" in entry else sum(scenes[entry["scene"]])
        lines = entry.get("lines") or [{k: entry[k] for k in ("text", "style", "y", "times", "reveal") if k in entry}]
        title = Title(to_frames(begin) + offset, stop, [])
        tokens: list[tuple[str, int]] = []
        for i, line in enumerate(lines):
            if line.get("style") and line["style"] not in edit.get("styles", {}):
                errors.append(f"{where}: unknown style {line['style']!r}")
            style = {**style_of(edit, line.get("style", "")), **{k: v for k, v in line.items() if k in DEFAULT_STYLE}}
            if style["reveal"] not in REVEALS:
                errors.append(f"{where}: reveal must be one of {', '.join(REVEALS)}")
            title.lines.append({**style, "text": line["text"]})
            tokens += [(t, i) for t in line["text"].split()]
        if title.end <= title.start:
            errors.append(f"{where}: ends before it starts")
            continue
        until = (stop - offset) / fps
        # Words in a title that crosses a cut may be timed by a later scene's clip. Bring them all onto this one's clock.
        names = [s["id"] for s in edit["scenes"]]
        first = names.index(entry["scene"])
        chain = [by_id[n] for n in names[first:max(first, names.index(entry.get("to_scene", entry["scene"]))) + 1]]
        shift = [0.0] + [(scenes[s["id"]][0] - offset) / fps - float(s["in"]) for s in chain[1:]]
        heard = list(transcripts.get(scene["clip"], []))
        if len(chain) > 1:
            heard = [[w[0], float(w[1]) + by, float(w[2]) + by] for s, by in zip(chain, shift)
                     for w in transcripts.get(s["clip"], []) if s["in"] - (0.05 if s is not scene else 0.3) <= float(w[1]) < s["out"]]
        times = spoken_times([t for t, _ in tokens], heard, begin, until)
        given = [t for line in lines for t in (line.get("times") or [None] * len(line["text"].split()))]
        if len(given) != len(tokens):
            errors.append(f"{where}: give one time per word")
            continue
        at = 0
        for n, moment in enumerate(given):
            if moment is None:
                continue
            at = next((i for i in range(at, len(chain)) if chain[i]["in"] - 0.1 <= moment < chain[i]["out"]), at)
            times[n] = (float(moment) + shift[at], float(moment) + shift[at] + 0.6)
            if times[n][0] >= until:
                warnings.append(f"{where}: {tokens[n][0]!r} is timed after its title has gone, so it will not be seen")
        spoken = [title.lines[i]["reveal"] == "words" for _, i in tokens]
        missed = [t for (t, _), time, w in zip(tokens, times, spoken) if w and time is None]
        if missed and scene["clip"] in transcripts:
            warnings.append(f"{where}: not heard in the speech, so timed by position: {' '.join(missed)}")
        for (token, i), (said, ended) in zip(tokens, _fill_gaps(times, begin, until)):
            line = title.lines[i]
            word = Word(token, "", i, title.start)
            if line["reveal"] == "words":
                word.frame = min(max(to_frames(said - 0.03) + offset, title.start), title.end - 1)
            number_in = NUMBER.match(token)
            if line.get("count", True) and line["reveal"] == "words" and number_in \
                    and int(number_in[2].replace(",", "")) >= 100:
                word.count = min(to_frames(min(max(ended - said, 0.6), 1.3)), title.end - word.frame - 2)
            title.words.append(word)
        titles.append(title)

    end_at, card = clock, edit.get("end_card")
    if card:
        frames = to_frames(card.get("seconds", 2.8))
        if clip_ok("end card", card["clip"], float(card.get("in", 0)), frames / fps):
            pieces.append(Piece(card["clip"], float(card.get("in", 0)), frames, float(card.get("zoom", 1)),
                                tuple(card.get("center", (0.5, 0.5))), start=clock, layer="end", grade=graded("end card", card["clip"], card),
                                stabilize=steadied("end card", card["clip"], card)))
        for line in card.get("lines", []):
            if line.get("style") and line["style"] not in edit.get("styles", {}):
                errors.append(f"end card: unknown style {line['style']!r}")
        clock += frames

    for effect in edit.get("audio", {}).get("sfx", []):
        if effect.get("scene") not in {*scenes, "end"}:
            errors.append(f"sound effect: unknown scene {effect.get('scene')!r}")
    for label, item in [("music", edit.get("audio", {}).get("music"))] + \
                       [("sound effect", e) for e in edit.get("audio", {}).get("sfx", [])] + \
                       [("voiceover", edit.get("audio", {}).get("voiceover"))]:
        if item and not media_file(edit, item["path"]).is_file():
            if offline is None:
                errors.append(f"{label}: file not found: {item['path']}")
            else:
                offline.append(str(media_file(edit, item["path"])))
    if edit.get("audio", {}).get("music"):
        warnings.append("music is on: keep it only if the user has asked for music in this video")
    if errors:
        raise EditError("\n".join(errors))
    return Plan(fps, clock, end_at, pieces, titles, scenes, warnings)


# ---------------------------------------------------------------- starting and preparing an edit

FONTS = {"serif": ("AppleGaramond-Light", "CormorantGaramond-Light", "Baskerville", "Georgia", "DejaVuSerif"),
         "sans": ("Montserrat-Medium", "Avenir Next", "HelveticaNeue", "Arial", "DejaVuSans"),
         "cjk": ("Songti", "Hiragino Sans GB", "NotoSerifCJK-Regular", "NotoSansCJK-Regular", "msyh")}


def first_font(kind: str) -> dict[str, Any]:
    """The first of the house fonts that is installed. Without one, the renderer uses its own plain font."""
    from resolve_tools.render import find_font
    for font in FONTS[kind]:
        try:
            find_font(font)
            return {"font": font, "face": 6} if font == "Songti" else {"font": font}
        except EditError:
            continue
    return {}


def create(name: str, study: str | None = None, script: str | None = None, footage: str | None = None,
           takes: dict[int, str] | None = None, style: str | None = None) -> Path:
    """Write a new edit file with the canvas, frame rate and targets of a study. Never overwrites one.

    `style` is a studied format (see formats.py): the shape most of its videos have, and their middle figures as the target.
    With a script and a scanned shoot it is already a first cut: the best take of every line, in order, captioned.
    """
    if study and style:
        raise EditError("Give --study or --format, not both.")
    if bool(script) != bool(footage):
        raise EditError("Give both --script and --footage, or neither.")
    folder = cache.ensure_root() / "edits" / cache.slugify(name)
    path = folder / "edit.json"
    if path.exists():
        raise EditError(f"There is already an edit at {path}")
    size, fps, notes = [1080, 1920], 30, {}
    if study:
        learned = cache.read_json(cache.cache_root() / "studies" / cache.slugify(study) / "study.json")
        if not learned:
            raise EditError(f"No study called {study!r}. Run: resolve-editor study SOURCE --name {study!r}")
        shape, pace = learned["format"], learned["pace"]
        upright = shape["height"] > shape["width"]
        size = [1080, 1920] if upright else [1080, 1080] if shape["height"] == shape["width"] else [1920, 1080]
        fps = min((24, 25, 30, 50, 60), key=lambda rate: abs(rate - shape["fps"]))
        notes = {"study": study, "seconds": round(shape["duration"], 1), "average_shot": pace["average_shot"],
                 "cuts_in_first_3s": pace["cuts_in_first_3s"],
                 "words_per_minute": (learned.get("speech") or {}).get("words_per_minute")}
    if style:
        from resolve_tools import formats
        learned = formats.load(style)
        shapes = [cache.read_json(cache.cache_root() / "studies" / cache.slugify(v["study"]) / "study.json")["format"] for v in learned["videos"]]
        upright = sum(s["height"] > s["width"] for s in shapes) * 2 > len(shapes)
        size = [1080, 1920] if upright else [1920, 1080]
        rates = [min((24, 25, 30, 50, 60), key=lambda rate: abs(rate - s["fps"])) for s in shapes]
        fps = max(rates, key=rates.count)
        notes = {"format": style, **{k: s["middle"] for k, s in learned["shared"].items()}}
    cut: dict[str, Any] = {"media": {}, "scenes": [], "text": []}
    if script and footage:
        from resolve_tools import footage as shoot
        source = Path(script).expanduser()
        if not source.is_file():
            raise EditError(f"No script at {source}")
        words, data = source.read_text(encoding="utf-8"), shoot.load(footage)
        cut = shoot.arrange(data, shoot.match(data, shoot.script_lines(words), takes))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "script.txt").write_text(words, encoding="utf-8")
    serif, sans = first_font("serif"), first_font("sans")
    if re.search("[\u3040-\u30ff\u3400-\u9fff]", "".join(line["text"] for t in cut["text"] for line in t["lines"])):
        serif = sans = first_font("cjk")             # Latin fonts have no such characters
    looks = {"main": {**serif, "size": 118, "y": 1385, "color": "#FAF7F0"},
             "label": {**sans, "size": 36, "y": 1286, "color": "#FAF7F0", "tracking": 7},
             "number": {**serif, "size": 250, "y": 1300, "color": "#FAF7F0"},
             "unit": {**serif, "size": 96, "y": 1435, "color": "#FAF7F0"},
             "note": {**sans, "size": 26, "y": 1590, "color": "#FAF7F0", "reveal": "fade"}}
    shade = {"y": 1370, "height": 430, "opacity": 0.34}
    if size[0] >= size[1]:                           # lengths are counted on a height of 1080 here, so the upright places would be below the picture
        for look, (big, at) in {"main": (84, 912), "label": (28, 838), "number": (170, 850), "unit": (68, 946), "note": (24, 1012)}.items():
            looks[look].update(size=big, y=at)
        shade = {"y": 900, "height": 320, "opacity": 0.34}
        for line in (line for entry in cut["text"] for line in entry["lines"] if "y" in line):
            line["y"] = 752                          # the label above a large number
    return cache.write_json(path, {
        "title": name, "canvas": size, "fps": fps, "color": "auto", "target": notes,
        "grade": {"contrast": 1.16, "saturation": 1.3, "correct": 0.6}, "stabilize": 1, "media": cut.pop("media"),
        "styles": looks, "shade": shade,
        **cut, "audio": {"loudness": -15}})


def add_words(name_or_path: str, only: list[str] | None = None, language: str | None = None) -> list[str]:
    """Transcribe the clips that scenes use, and point the edit file at the results."""
    from resolve_tools.study import transcribe
    edit = load(name_or_path)
    folder = Path(edit.pop("_folder"))
    keys = only or list(dict.fromkeys(s["clip"] for s in edit.get("scenes", []) if not s.get("mute"))) or list(edit["media"])
    report = []
    for key in keys:
        if key not in edit["media"]:
            raise EditError(f"{key!r} is not listed in media")
        item = edit["media"][key]
        if item.get("words") and not only:
            report.append(f"{key}: already has a transcript")
            continue
        path = Path(os.path.expandvars(item["path"])).expanduser()
        path = path if path.is_absolute() else folder / path
        if not probe(path)["has_audio"]:
            report.append(f"{key}: no sound")
            continue
        heard = transcribe(path, language)
        if heard is None:
            raise MediaError("No Whisper package is installed. Install one with: pip install 'claude-video-editor[standalone]'")
        cache.write_json(folder / "words" / f"{cache.slugify(key)}.json", heard)
        item["words"] = f"words/{cache.slugify(key)}.json"
        report.append(f"{key}: {heard['text']}")
    cache.write_json(folder / edit_path(name_or_path).name, edit)
    return report
