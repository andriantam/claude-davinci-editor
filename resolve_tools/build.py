"""Rebuild an edit file as a new timeline in the open DaVinci Resolve project.

Adds one bin, the media the edit uses, and one new timeline. Never touches an existing timeline,
never saves the project and never renders. The command line asks for --yes first.

Tracks: V1 scenes, V2 cutaways, V3 shade, then titles; A1 voice, A2 music, A3 and up effects.
Voice, music and effects go in as levelled WAV copies, because this tool
does not set clip volume in Resolve. The timeline is an ordinary (SDR) one: HDR clips get a neutral
conversion LUT, placed in the "resolve-editor" folder of Resolve's own LUT folder.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from resolve_tools import cache, color
from resolve_tools.connect import ResolveConnectionError, connect, resolve_paths
from resolve_tools.edit import Plan, canvas, media_file, plan
from resolve_tools.media import ffmpeg, is_image, probe
from resolve_tools.render import VOICE_CHAIN, Titles, _pick, voice_gain

TEXT_SCALE = 0.00105     # Text+ size for one pixel of type on a 1080-wide canvas. An estimate: check sizes by eye


def _walk(folder):
    yield from folder.GetClipList() or []
    for sub in folder.GetSubFolderList() or []:
        yield from _walk(sub)


def _by_path(folder) -> dict[str, Any]:
    return {str(c.GetClipProperty("File Path")): c for c in folder.GetClipList() or [] if c.GetClipProperty("File Path")}


def prepare_sound(edit: dict[str, Any], placed: Plan, folder: Path) -> dict[str, Path]:
    """Levelled copies: one voice file per clip at full length, so scenes can still be slipped in Resolve."""
    folder.mkdir(parents=True, exist_ok=True)
    made: dict[str, Path] = {}
    for clip in dict.fromkeys(s["clip"] for s in edit["scenes"] if not s.get("mute")):
        path = media_file(edit, edit["media"][clip]["path"])
        if is_image(path) or not probe(path)["has_audio"]:
            continue
        spans = [(s["in"], s["out"]) for s in edit["scenes"] if s["clip"] == clip]
        low, high = min(a for a, _ in spans), max(b for _, b in spans)
        clean = "," + VOICE_CHAIN if edit.get("audio", {}).get("clean_voice", True) else ""
        out = folder / f"voice-{cache.slugify(clip)}.wav"
        ffmpeg("-v", "error", "-i", path, "-vn", "-af",
               f"{_pick(edit['media'][clip].get('voice', {}))},aresample=48000,volume={voice_gain(edit, clip, low, high - low)}dB"
               f"{clean},alimiter=limit=0.8,pan=stereo|c0=c0|c1=c0", "-c:a", "pcm_s24le", out)
        made[f"voice:{clip}"] = out
    audio, seconds = edit.get("audio", {}), placed.total / placed.fps
    if audio.get("music"):
        music, out = audio["music"], folder / "music.wav"
        ffmpeg("-v", "error", "-ss", music.get("in", 0), "-i", media_file(edit, music["path"]), "-af",
               f"volume={music.get('gain_db', -12) - 4}dB,apad=whole_dur={seconds + 0.2:.2f},atrim=0:{seconds + 0.2:.2f}",
               "-ar", 48000, "-c:a", "pcm_s24le", out)       # 4 dB lower: Resolve has no ducking here
        made["music"] = out
    if audio.get("voiceover"):
        over, out = audio["voiceover"], folder / "voiceover.wav"
        ffmpeg("-v", "error", "-i", media_file(edit, over["path"]), "-af", f"volume={over.get('gain_db', 0)}dB", "-ar", 48000,
               "-c:a", "pcm_s24le", out)
        made["voiceover"] = out
    for i, effect in enumerate(audio.get("sfx", [])):
        out = folder / f"effect-{i + 1}.wav"
        ffmpeg("-v", "error", "-t", effect.get("seconds", 2.5), "-i", media_file(edit, effect["path"]), "-af",
               f"volume={effect.get('gain_db', -20)}dB", "-ar", 48000, "-c:a", "pcm_s24le", out)
        made[f"effect:{i}"] = out
    return made


def lanes(spans: list[tuple[int, int]]) -> list[int]:
    """Give each (start, end) the first track where it does not overlap. Returned in the order given."""
    free: list[int] = []
    out = [0] * len(spans)
    for i in sorted(range(len(spans)), key=lambda i: spans[i]):
        start, end = spans[i]
        lane = next((k for k, busy in enumerate(free) if busy <= start), len(free))
        if lane == len(free):
            free.append(0)
        free[lane], out[i] = end, lane
    return out


def framing(info: dict[str, Any], size: tuple[int, int], zoom: float, center) -> dict[str, float]:
    """Resolve's zoom and pan for the same crop the renderer makes, counted from the whole clip fitted inside the frame.

    Scaling 2 is "fit". Without it a project set to fill the frame has already cropped the clip, and the zoom would crop it again.
    """
    fit = min(size[0] / info["width"], size[1] / info["height"])
    fill = max(size[0] / info["width"], size[1] / info["height"])
    scale = fill * max(zoom, 1.0)
    width, height = info["width"] * scale, info["height"] * scale
    limit = lambda value, over: max(-over / 2, min(value, over / 2))  # noqa: E731
    factor = round(scale / fit, 4)
    return {"Scaling": 2, "ZoomX": factor, "ZoomY": factor, "Pan": round(limit((0.5 - center[0]) * width, width - size[0]), 2),
            "Tilt": round(limit((center[1] - 0.5) * height, height - size[1]), 2)}


def install_look(kind: str | None, grade: dict[str, Any]) -> str | None:
    """Put a clip's HDR-to-SDR conversion and grade where Resolve looks for LUTs. None when that is not possible."""
    luts, step = resolve_paths()[0].parent.parent / "LUT", color.chain(kind, False, grade)
    try:
        return f"resolve-editor/{color.cube(step[0], luts / 'resolve-editor', convert=step[1]).name}" if step and luts.is_dir() else None
    except OSError:
        return None


def build(edit: dict[str, Any], name: str, project_name: str | None = None) -> dict[str, Any]:
    placed = plan(edit)
    fps, size, folder = placed.fps, canvas(edit), Path(edit["_folder"]) / "work" / "resolve"
    project = connect().GetProjectManager().GetCurrentProject()
    if project is None:
        raise ResolveConnectionError("No project is open in DaVinci Resolve. Open the project and run again.")
    if project_name and project.GetName() != project_name:
        raise ResolveConnectionError(f"The open project is {project.GetName()!r}, not {project_name!r}. Nothing was changed.")
    existing = [project.GetTimelineByIndex(i).GetName() for i in range(1, (project.GetTimelineCount() or 0) + 1)]
    if name in existing:
        raise ResolveConnectionError(f"There is already a timeline called {name!r}. Choose another name with --timeline.")

    sound = prepare_sound(edit, placed, folder)
    drawn = Titles(edit, placed, False)
    pool = project.GetMediaPool()
    root = pool.GetRootFolder()
    pool.SetCurrentFolder(root)
    timeline = pool.CreateEmptyTimeline(name)
    if not timeline:
        raise ResolveConnectionError("Resolve refused to create the timeline. Look for an open message in Resolve, such as "
                                     "'Failed to save project', close it, and check that the project can be saved. Nothing was changed.")
    project.SetCurrentTimeline(timeline)
    timeline.SetSetting("useCustomSettings", "1")
    for key, value in (("timelineResolutionWidth", size[0]), ("timelineResolutionHeight", size[1])):
        timeline.SetSetting(key, str(value))
    origin = timeline.GetStartFrame()
    warnings = list(placed.warnings)

    media = {clip: media_file(edit, edit["media"][clip]["path"]) for clip in dict.fromkeys(p.clip for p in placed.pieces)}
    pictures: dict[str, Path] = {}
    if drawn.shade:
        pictures["shade"] = folder / "shade.png"
        drawn.shade.save(pictures["shade"])
    preset_name = edit.get("resolve", {}).get("title_clip")
    preset = next((c for c in _walk(root) if c.GetName() == preset_name), None) if preset_name else None
    if preset_name and preset is None:
        warnings.append(f"title clip {preset_name!r} is not in the media pool, so titles are pictures")
    if preset is None:                      # still pictures: exact look, not editable as text
        for i, title in enumerate(placed.titles):
            last = tuple((i, j, 7, w.count, 3) for j, (w, *_) in enumerate(drawn.placed[i]))
            shade, drawn.shade = drawn.shade, None
            pictures[f"title:{i}"] = folder / f"title-{i + 1:02d}.png"
            drawn.draw(("text", *last)).save(pictures[f"title:{i}"])
            drawn.shade = shade
    if drawn.card is not None:
        pictures["card"] = folder / "end-card.png"
        drawn.card.save(pictures["card"])

    bin_ = pool.AddSubFolder(root, name)
    pool.SetCurrentFolder(bin_)
    wanted = [str(p) for p in dict.fromkeys([*media.values(), *sound.values(), *pictures.values()])]
    pool.ImportMedia(wanted)
    clips = _by_path(bin_)
    missing = [w for w in wanted if w not in clips]
    if missing:
        raise ResolveConnectionError(f"Resolve could not import: {', '.join(missing)}. The new timeline {name!r} was left empty.")

    info = {clip: probe(path) for clip, path in media.items()}
    looks = [None if edit["media"][p.clip].get("lut") else install_look(info[p.clip].get("hdr"), p.grade) for p in placed.pieces]
    project.RefreshLUTList()
    counts: dict[str, int] = {}

    def put(kind: str, track: int, clip, start: int, frames: int, source: float = 0.0):
        while (timeline.GetTrackCount(kind) or 0) < track:
            timeline.AddTrack(kind, "stereo") if kind == "audio" else timeline.AddTrack(kind)
        rate = float(str(clip.GetClipProperty("FPS") or fps).split()[0])
        first = round(source * rate)
        pool.AppendToTimeline([{"mediaPoolItem": clip, "startFrame": first, "endFrame": first + max(1, round(frames / fps * rate)) - 1,
                                "trackIndex": track, "recordFrame": origin + start, "mediaType": 1 if kind == "video" else 2}])
        label = f"{kind[0].upper()}{track}"
        item = next((x for x in timeline.GetItemListInTrack(kind, track) or [] if x.GetStart() == origin + start), None)
        if item is None:
            warnings.append(f"{label} at {start / fps:.2f}s was not placed")
            return None
        if item.GetDuration() != frames:
            item.SetEnd(origin + start + frames)
        if abs(item.GetDuration() - frames) > 1:
            warnings.append(f"{label} at {start / fps:.2f}s is {item.GetDuration()} frames, not {frames}")
        counts[label] = counts.get(label, 0) + 1
        return item

    for piece, look in zip(placed.pieces, looks):
        item = put("video", 2 if piece.layer == "cutaway" else 1, clips[str(media[piece.clip])], piece.start, piece.frames, piece.source)
        if item:
            for key, value in framing(info[piece.clip], size, piece.zoom, piece.center).items():
                item.SetProperty(key, value)
            lut, hdr = edit["media"][piece.clip].get("lut"), info[piece.clip].get("hdr")
            wanted_lut = (edit.get("resolve", {}).get("luts", {}).get(lut) or str(media_file(edit, edit.get("luts", {}).get(lut, lut)))) \
                if lut else look
            if (lut or hdr or piece.grade) and not (wanted_lut and item.SetLUT(1, wanted_lut)):
                warnings.append(f"set the {lut or 'colour'} LUT on {piece.clip!r} by hand")
            if piece.stabilize and not (hasattr(item, "Stabilize") and item.Stabilize()):
                warnings.append(f"stabilise {piece.clip!r} at {piece.start / fps:.2f}s by hand, in the Inspector")
    if "shade" in pictures:
        put("video", 3, clips[str(pictures["shade"])], 0, placed.end_card_at)
    if "card" in pictures:
        put("video", 3, clips[str(pictures["card"])], placed.end_card_at, placed.total - placed.end_card_at)

    if preset is None:
        rows = [(t.start, t.end, clips[str(pictures[f"title:{i}"])], None) for i, t in enumerate(placed.titles)]
    else:
        rows = [(min(w.frame for w in t.words if w.line == i), t.end, preset, line) for t in placed.titles for i, line in enumerate(t.lines)]
    for (start, end, clip, line), lane in zip(rows, lanes([(r[0], r[1]) for r in rows])):
        item = put("video", 4 + lane, clip, start, end - start)
        if item and line:
            fill_title(item, line, drawn, size, warnings)

    for scene in edit["scenes"]:
        if f"voice:{scene['clip']}" in sound and not scene.get("mute"):
            start, frames = placed.scenes[scene["id"]]
            put("audio", 1, clips[str(sound[f"voice:{scene['clip']}"])], start, frames, scene["in"])
    if "music" in sound:
        put("audio", 2, clips[str(sound["music"])], 0, placed.total)
    extra = []
    if "voiceover" in sound:
        at = round(edit["audio"]["voiceover"].get("at", 0) * fps)
        extra.append((at, min(placed.total, at + int(probe(sound["voiceover"])["duration"] * fps)), "voiceover"))
    for i, effect in enumerate(edit.get("audio", {}).get("sfx", [])):
        if effect["scene"] == "end":
            at = placed.end_card_at + round(effect.get("at", 0) * fps)
        else:
            scene = next(s for s in edit["scenes"] if s["id"] == effect["scene"])
            at = placed.scenes[scene["id"]][0] + round((effect.get("at", scene["in"]) - scene["in"]) * fps)
        at = max(at, 0)
        extra.append((at, min(placed.total, at + int(probe(sound[f"effect:{i}"])["duration"] * fps)), f"effect:{i}"))
    for (start, end, key), lane in zip(extra, lanes([e[:2] for e in extra])):
        put("audio", 3 + lane, clips[str(sound[key])], start, end - start)
    return {"project": project.GetName(), "items": counts, "warnings": warnings}


def fill_title(item, line: dict[str, Any], drawn: Titles, size: tuple[int, int], warnings: list[str]) -> None:
    """Put one line of text into a Text+ title clip. The words stay editable in Resolve."""
    comp = item.GetFusionCompByIndex(1)
    tools = [t for t in (comp.GetToolList(False) or {}).values() if t.GetAttrs().get("TOOLS_RegID") == "TextPlus"] if comp else []
    if not tools:
        warnings.append(f"no Text+ found in the title clip for {line['text']!r}")
        return
    red, green, blue = (int(line["color"].lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4))
    values: dict[str, Any] = {"StyledText": line["text"], "Size": round(line["size"] * drawn.unit * TEXT_SCALE * 1080 / size[0], 4),
                              "Red1": red, "Green1": green, "Blue1": blue}
    if line.get("font"):
        values["Font"], values["Style"] = drawn.font(line).getname()
    for tool in tools:
        for key, value in values.items():
            tool.SetInput(key, value)
    item.SetProperty("Tilt", round(size[1] / 2 - drawn._y(line["y"]), 2))
