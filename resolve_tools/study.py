"""Study a reference video: how it is cut, paced, spoken, titled and mixed.

    resolve-editor study clip.mp4                         a video file
    resolve-editor study https://...                      a YouTube, Instagram or other public link
    resolve-editor study --timeline "NAME"                a timeline in the open Resolve project

Writes study.json (numbers), study.md (a readable beat sheet) and picture sheets to
<cache>/studies/<slug>/. The reference is only read. A timeline is read through the scripting
API and never changed.
"""

from __future__ import annotations

import re
import statistics
import subprocess
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from resolve_tools import cache
from resolve_tools.media import MediaError, contact_sheets, ffmpeg, grab_frame, is_image, loudness, probe, tool

MAX_MINUTES = 30
CUT_SCORE = 10.0      # ffmpeg scdet score, 0-100; 10 is its documented default
SHORTEST_SHOT = 0.12  # seconds; anything closer is a flash or a whip, not a new shot
WHISPER_MLX = "mlx-community/whisper-large-v3-turbo"


# ---------------------------------------------------------------- getting the video

def is_link(source: str) -> bool:
    return urlsplit(source).scheme in ("http", "https")


def download(link: str, folder: Path, height: int = 1920, minutes: int = MAX_MINUTES) -> tuple[Path, dict[str, Any]]:
    """Fetch a public video for study. Never signs in and never uses browser cookies."""
    try:
        import yt_dlp
    except ImportError as exc:
        raise MediaError("Links need yt-dlp. Install it with: pip install 'claude-video-editor[standalone]'") from exc

    def too_long(info, *, incomplete=False):
        if (info.get("duration") or 0) > minutes * 60:
            return f"longer than {minutes} minutes"
        return None

    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("source.*"):
        old.unlink()
    options = {"format": f"bv*[height<={height}]+ba/b[height<={height}]/b", "merge_output_format": "mp4", "noplaylist": True,
               "outtmpl": str(folder / "source.%(ext)s"), "quiet": True, "no_warnings": True, "noprogress": True,
               "match_filter": too_long, "ffmpeg_location": str(Path(tool("ffmpeg")).parent)}
    try:
        with yt_dlp.YoutubeDL(options) as loader:
            info = loader.extract_info(link, download=True)
    except yt_dlp.utils.DownloadError as exc:
        reason = re.sub(r"\x1b\[[0-9;]*m", "", str(exc)).splitlines()[0]
        raise MediaError(f"Could not fetch the link: {reason}\nIf the site wants a sign-in, save the video yourself "
                         "and study the file instead.") from exc
    files = [p for p in folder.glob("source.*") if p.suffix not in (".part", ".ytdl")]
    if not files:
        raise MediaError(f"Nothing was downloaded. The video may be private, live, or longer than {minutes} minutes.")
    return files[0], {"title": info.get("title"), "by": info.get("uploader"), "link": info.get("webpage_url") or link}


# ---------------------------------------------------------------- picture

def scan(path: Path) -> tuple[list[float], dict[str, float]]:
    """One pass over the picture: cut times, and average brightness and colour on a 0-100 scale."""
    command = [tool("ffmpeg"), "-nostdin", "-v", "error", "-i", str(path), "-an", "-vf",
               f"scale=320:-2,format=yuv420p,scdet=threshold={CUT_SCORE},signalstats,metadata=mode=print:file=-",
               "-f", "null", "-"]
    cuts: list[float] = []
    sums: Counter = Counter()
    frames = 0
    with tempfile.TemporaryFile() as log:
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=log, text=True) as running:
            for line in running.stdout:
                key, _, value = line.strip().partition("=")
                if key == "lavfi.scd.time":
                    cuts.append(float(value))
                elif key in ("lavfi.signalstats.YAVG", "lavfi.signalstats.YLOW", "lavfi.signalstats.YHIGH", "lavfi.signalstats.SATAVG"):
                    sums[key.rsplit(".", 1)[1]] += float(value)
                    frames += key.endswith("YAVG")
        if running.returncode:
            log.seek(0)
            raise MediaError("Could not read the picture: " + log.read().decode(errors="replace")[-400:])
    level = lambda k: round((sums[k] / max(frames, 1) - 16) / 2.19, 1)  # noqa: E731 - video range to percent
    return cuts, {"brightness": level("YAVG"), "darkest": level("YLOW"), "brightest": level("YHIGH"),
                  "saturation": round(sums["SATAVG"] / max(frames, 1) / 1.81, 1)}


def shots_from_cuts(cuts: list[float], duration: float) -> list[dict[str, Any]]:
    edges = [0.0]
    for cut in sorted(cuts):
        if cut - edges[-1] >= SHORTEST_SHOT and duration - cut >= SHORTEST_SHOT:
            edges.append(cut)
    edges.append(duration)
    return [{"n": i, "start": round(a, 2), "end": round(b, 2), "seconds": round(b - a, 2)}
            for i, (a, b) in enumerate(zip(edges, edges[1:]), 1)]


def pace(shots: list[dict[str, Any]], duration: float) -> dict[str, Any]:
    lengths = [s["seconds"] for s in shots]
    third = duration / 3
    part = lambda a, b: round(sum(a < s["start"] <= b for s in shots) / max(b - a, 0.01) * 10, 1)  # noqa: E731
    return {"shots": len(shots), "average_shot": round(statistics.mean(lengths), 2), "median_shot": round(statistics.median(lengths), 2),
            "shortest": min(lengths), "longest": max(lengths), "cuts_in_first_3s": sum(0 < s["start"] <= 3 for s in shots),
            "cuts_per_10s": {"start": part(0, third), "middle": part(third, 2 * third), "end": part(2 * third, duration)}}


# ---------------------------------------------------------------- speech

def transcribe(path: Path, language: str | None = None) -> dict[str, Any] | None:
    """Words with times, from whichever Whisper package is installed. None when there is none."""
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "speech.wav"
        ffmpeg("-v", "error", "-i", path, "-vn", "-ac", 1, "-ar", 16000, wav)
        common = {"word_timestamps": True, "language": language, "condition_on_previous_text": False}
        try:
            import mlx_whisper
            model = cache.load_settings().get("whisper_model") or WHISPER_MLX
            found = mlx_whisper.transcribe(str(wav), path_or_hf_repo=model, **common)
        except ImportError:
            try:
                from faster_whisper import WhisperModel
                segments, about = WhisperModel(cache.load_settings().get("whisper_model") or "large-v3").transcribe(str(wav), **common)
                found = {"language": about.language, "segments": [
                    {"text": s.text, "words": [{"word": w.word, "start": w.start, "end": w.end} for w in s.words or []]}
                    for s in segments]}
            except ImportError:
                return None
    words = [[w["word"].strip(), round(float(w["start"]), 2), round(float(w["end"]), 2)]
             for s in found["segments"] for w in s.get("words", []) if w["word"].strip()]
    return {"language": found.get("language"), "text": " ".join(s["text"].strip() for s in found["segments"]), "words": words}


def attach_speech(shots: list[dict[str, Any]], words: list[list]) -> None:
    for shot in shots:
        said = [w[0] for w in words if shot["start"] <= (w[1] + w[2]) / 2 < shot["end"]]
        shot["said"] = " ".join(said)


def speech_summary(speech: dict[str, Any], duration: float) -> dict[str, Any]:
    words = speech["words"]
    if not words:
        return {**speech, "words_per_minute": 0, "hook": "", "ending": "", "first_word_at": None}
    talking = sum(min(b[1] - a[1], 1.0) for a, b in zip(words, words[1:])) + 0.3
    return {**speech, "words_per_minute": round(len(words) / talking * 60), "first_word_at": words[0][1],
            "hook": " ".join(w[0] for w in words if w[1] < words[0][1] + 3.5),
            "ending": " ".join(w[0] for w in words if w[1] >= duration - 9)}


# ---------------------------------------------------------------- a Resolve timeline

def _text_tools(item) -> list[Any]:
    found = []
    for i in range(1, (item.GetFusionCompCount() or 0) + 1):
        comp = item.GetFusionCompByIndex(i)
        found += [t for t in (comp.GetToolList(False) or {}).values() if t.GetAttrs().get("TOOLS_RegID") == "TextPlus"]
    return found


def read_timeline(timeline, fps: float) -> dict[str, Any]:
    """Shots, titles and sounds of a timeline, in seconds from its start. Uses read-only calls only."""
    origin, end = timeline.GetStartFrame(), timeline.GetEndFrame()
    sec = lambda frames: round(frames / fps, 2)  # noqa: E731
    layers, titles, sounds, voice = [], [], [], []
    for track in range(1, (timeline.GetTrackCount("video") or 0) + 1):
        for item in timeline.GetItemListInTrack("video", track) or []:
            if item.GetClipEnabled() is False:
                continue
            start, stop, media = item.GetStart() - origin, item.GetEnd() - origin, item.GetMediaPoolItem()
            props = (media.GetClipProperty() or {}) if media else {}
            if props.get("File Path"):
                rate = float(str(props.get("FPS") or fps).split()[0])
                layers.append({"track": track, "start": start, "stop": stop, "name": item.GetName(), "path": props["File Path"],
                               "still": props.get("Type") == "Still" or is_image(props["File Path"]),
                               "source_in": round((item.GetSourceStartFrame() or 0) / rate, 2),
                               "zoom": item.GetProperty("ZoomX"), "lut": item.GetLUT(1) or None})
                continue
            for text in _text_tools(item):
                words = " ".join(str(text.GetInput("StyledText") or "").split())
                if not words:
                    continue
                rgb = [text.GetInput(f"{c}1") for c in ("Red", "Green", "Blue")]
                titles.append({"start": sec(start), "end": sec(stop), "text": words, "font": text.GetInput("Font"),
                               "face": text.GetInput("Style"), "size": round(float(text.GetInput("Size") or 0), 4),
                               "color": "#" + "".join(f"{round(255 * float(1 if c is None else c)):02X}" for c in rgb),
                               "preset": item.GetName(), "tilt": item.GetProperty("Tilt")})
    for track in range(1, (timeline.GetTrackCount("audio") or 0) + 1):
        for item in timeline.GetItemListInTrack("audio", track) or []:
            media = item.GetMediaPoolItem()
            props = (media.GetClipProperty() or {}) if media else {}
            if item.GetClipEnabled() is False or not props.get("File Path"):
                continue
            rate = float(str(props.get("FPS") or fps).split()[0])
            entry = {"start": sec(item.GetStart() - origin), "seconds": sec(item.GetDuration()), "name": item.GetName(),
                     "path": props["File Path"], "source_in": round((item.GetSourceStartFrame() or 0) / rate, 2)}
            (voice if str(props.get("Type", "")).startswith("Video") else sounds).append(entry)

    pictures = [x for x in layers if not x["still"]] or layers
    edges = sorted({f for x in pictures for f in (x["start"], x["stop"])})
    shots: list[dict[str, Any]] = []
    for a, b in zip(edges, edges[1:]):
        top = max((x for x in pictures if x["start"] <= a < x["stop"]), key=lambda x: x["track"], default=None)
        if top is None:
            continue
        if shots and shots[-1]["_top"] is top and shots[-1]["_stop"] == a:
            shots[-1]["_stop"] = b
        else:
            shots.append({"_top": top, "_start": a, "_stop": b})
    listed = [{"n": i, "start": sec(s["_start"]), "end": sec(s["_stop"]), "seconds": sec(s["_stop"] - s["_start"]),
               "clip": s["_top"]["name"], "path": s["_top"]["path"], "zoom": s["_top"]["zoom"], "lut": s["_top"]["lut"],
               "source_at": round(s["_top"]["source_in"] + sec(s["_start"] - s["_top"]["start"]), 2)}
              for i, s in enumerate(shots, 1)]
    return {"duration": sec(end - origin), "shots": listed, "titles": sorted(titles, key=lambda t: t["start"]),
            "voice": voice, "sounds": sounds}


def timeline_speech(voice: list[dict[str, Any]], out: Path) -> Path | None:
    """Rebuild the presenter's track from the camera files, so it can be transcribed."""
    voice = [v for v in voice if Path(v["path"]).is_file() and probe(v["path"])["has_audio"]]
    if not voice:
        return None
    inputs: list[Any] = []
    graph = []
    for i, v in enumerate(voice):
        inputs += ["-ss", v["source_in"], "-t", v["seconds"], "-i", v["path"]]
        graph.append(f"[{i}:a]aformat=channel_layouts=mono,aresample=16000,adelay={int(v['start'] * 1000)}:all=1[a{i}]")
    graph.append("".join(f"[a{i}]" for i in range(len(voice))) + f"amix=inputs={len(voice)}:normalize=0,dynaudnorm[o]")
    ffmpeg("-v", "error", *inputs, "-filter_complex", ";".join(graph), "-map", "[o]", out)
    return out


def title_styles(titles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The looks used for text, most used first."""
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for t in titles:
        groups.setdefault((t["font"], t["face"], t["color"]), []).append(t)
    return [{"font": k[0], "face": k[1], "color": k[2], "used": len(v), "sizes": sorted({t["size"] for t in v}),
             "presets": [p for p, _ in Counter(t["preset"] for t in v).most_common(3)], "example": v[0]["text"]}
            for k, v in sorted(groups.items(), key=lambda g: -len(g[1]))]


# ---------------------------------------------------------------- writing it down

def sheets(shots: list[dict[str, Any]], folder: Path, video: Path | None, duration: float) -> list[Path]:
    """One frame per shot and, for a video file, one per second or so to catch text as it changes."""
    for old in folder.glob("*.jpg"):       # only sheets from an earlier study of the same reference
        old.unlink()
    jobs = []
    for shot in shots:
        middle = shot["seconds"] / 2
        path, at = (video, shot["start"] + middle) if video else (shot["path"], shot["source_at"] + middle)
        jobs.append((path, at, f"#{shot['n']}  {shot['start']:.1f}s", "shots"))
    if video:
        step = max(1.0, duration / 72)
        jobs += [(video, i * step + step / 2, f"{i * step + step / 2:.1f}s", "time") for i in range(int(duration / step))]
    with tempfile.TemporaryDirectory() as tmp:
        def grab(job):
            i, (path, at, label, kind) = job
            try:
                return kind, (grab_frame(path, at, Path(tmp) / f"{i:04d}.jpg", 400), label)
            except MediaError:
                return kind, None
        with ThreadPoolExecutor(3) as pool:
            frames = list(pool.map(grab, enumerate(jobs)))
        return [s for kind in ("shots", "time") if any(k == kind and f for k, f in frames)
                for s in contact_sheets([f for k, f in frames if k == kind and f], folder / f"{kind}.jpg")]


def beat_sheet(study: dict[str, Any]) -> str:
    """The study as a short document to plan from."""
    f, p, s = study["format"], study["pace"], study.get("speech")
    lines = [f"# Study: {study['source']['title']}", "",
             f"- Source: {study['source'].get('link') or study['source']['reference']}",
             f"- Format: {f['width']}x{f['height']}, {f['fps']:g} fps, {f['duration']:.1f} s",
             f"- Pace: {p['shots']} shots, {p['average_shot']} s average, {p['median_shot']} s median, "
             f"{p['cuts_in_first_3s']} cuts in the first 3 s",
             f"- Cuts per 10 s: {p['cuts_per_10s']['start']} at the start, {p['cuts_per_10s']['middle']} in the middle, {p['cuts_per_10s']['end']} at the end"]
    if study.get("picture"):
        g = study["picture"]
        lines.append(f"- Picture (0-100): brightness {g['brightness']}, darkest {g['darkest']}, brightest {g['brightest']}, saturation {g['saturation']}")
    if study.get("sound"):
        lines.append(f"- Sound: {study['sound']['lufs']} LUFS, peak {study['sound']['true_peak']} dBTP")
    if s:
        lines += [f"- Speech: {s['language']}, {s['words_per_minute']} words a minute, first word at {s['first_word_at']} s",
                  f"- Hook: {s['hook']}", f"- Ending: {s['ending']}"]
    else:
        lines.append("- Speech: not transcribed")
    if study.get("title_styles"):
        lines += ["", "## Text looks", "", "| Font | Face | Colour | Used | Sizes | Presets | Example |", "|---|---|---|---|---|---|---|"]
        lines += [f"| {t['font']} | {t['face']} | {t['color']} | {t['used']} | {min(t['sizes'])}-{max(t['sizes'])} | {', '.join(t['presets'])} | {t['example']} |"
                  for t in study["title_styles"]]
    if study.get("sounds"):
        names = Counter(x["name"] for x in study["sounds"])
        lines += ["", "## Music and effects", ""] + [f"- {n} x{c}" for n, c in names.most_common(12)]
    lines += ["", "## Beats", "", "| # | Starts | Length | Said | On screen |", "|---|---|---|---|---|"]
    for shot in study["shots"]:
        shown = " / ".join(t["text"] for t in study.get("titles", []) if t["start"] < shot["end"] and t["end"] > shot["start"])
        lines.append(f"| {shot['n']} | {shot['start']:.1f} | {shot['seconds']:.1f} | {shot.get('said', '')} | {shown} |".replace("\n", " "))
    if not study.get("titles"):
        lines += ["", "On-screen text is not read automatically. Look at the time sheets for fonts, colours and wording."]
    return "\n".join(lines) + "\n"


def study_file(path: Path, about: dict[str, Any], speech: bool, language: str | None) -> tuple[dict[str, Any], Path]:
    info = probe(path)
    if not info["has_video"] or is_image(path):
        raise MediaError(f"Not a video: {path}")
    with ThreadPoolExecutor(2) as pool:                # picture and sound are read while the speech is
        seen, level = pool.submit(scan, path), pool.submit(loudness, path) if info["has_audio"] else None
        heard = transcribe(path, language) if speech and info["has_audio"] else None
        (cuts, picture), sound = seen.result(), level.result() if level else None
    shots = shots_from_cuts(cuts, info["duration"])
    study = {"kind": "study", "source": about, "format": {k: info[k] for k in ("width", "height", "fps", "duration", "hdr")},
             "pace": pace(shots, info["duration"]), "picture": picture,
             "sound": sound, "speech": None, "shots": shots}
    if heard:
        study["speech"] = speech_summary(heard, info["duration"])
        attach_speech(shots, heard["words"])
    return study, path


def study_timeline(name: str, folder: Path, speech: bool, language: str | None) -> dict[str, Any]:
    from resolve_tools.connect import ResolveConnectionError, connect
    from resolve_tools.inspect_project import parse_fps
    project = connect().GetProjectManager().GetCurrentProject()
    if project is None:
        raise ResolveConnectionError("No project is open in DaVinci Resolve. Open the project and run again.")
    timelines = [project.GetTimelineByIndex(i) for i in range(1, (project.GetTimelineCount() or 0) + 1)]
    timeline = next((t for t in timelines if t.GetName() == name), None)
    if timeline is None:
        raise ResolveConnectionError(f"Timeline {name!r} not found. Available: " + ", ".join(repr(t.GetName()) for t in timelines))
    fps = parse_fps(timeline.GetSetting("timelineFrameRate"))
    read = read_timeline(timeline, fps)
    if not read["shots"]:
        raise MediaError(f"Timeline {name!r} has no picture from media files, so there is nothing to study.")
    study = {"kind": "study", "source": {"type": "resolve", "title": name, "reference": f"{project.GetName()} / {name}"},
             "format": {"width": int(timeline.GetSetting("timelineResolutionWidth")), "height": int(timeline.GetSetting("timelineResolutionHeight")),
                        "fps": fps, "duration": read["duration"], "hdr": None},
             "pace": pace(read["shots"], read["duration"]), "picture": None, "sound": None, "speech": None,
             "shots": read["shots"], "titles": read["titles"], "title_styles": title_styles(read["titles"]),
             "voice": read["voice"], "sounds": read["sounds"]}
    if speech:
        track = timeline_speech(read["voice"], folder / "voice.wav")
        heard = transcribe(track, language) if track else None
        if heard:
            study["speech"] = speech_summary(heard, read["duration"])
            attach_speech(study["shots"], heard["words"])
    return study


def study_folder(name: str) -> Path:
    return cache.cache_root() / "studies" / cache.slugify(name)


def run(source: str | None, timeline: str | None = None, name: str | None = None, speech: bool = True,
        language: str | None = None, log=print, ready: tuple[Path, dict[str, Any]] | None = None, every_shot: bool = True) -> dict[str, Any]:
    """`ready` is a link already fetched, with what is known about it. Without `every_shot`, only the sheets by time are made."""
    cache.ensure_root()
    video = None
    if timeline:
        folder = study_folder(name or timeline)
        folder.mkdir(parents=True, exist_ok=True)
        study = study_timeline(timeline, folder, speech, language)
    else:
        assert source
        if is_link(source):
            label = name or "-".join(x for x in (urlsplit(source).netloc.removeprefix("www."), urlsplit(source).path, urlsplit(source).query) if x)[:80]
            folder = study_folder(label)
            if not ready:
                log("Fetching the video")
            path, about = ready or download(source, folder)
            about = {"type": "link", "reference": source, **about}
        else:
            path = Path(source).expanduser().resolve()
            folder = study_folder(name or path.stem)
            folder.mkdir(parents=True, exist_ok=True)
            about = {"type": "file", "title": path.stem, "reference": str(path)}
        log("Reading picture, sound and speech")
        study, video = study_file(path, about, speech, language)
    if speech and study["speech"] is None:
        log("  note: no transcript (no speech track, or no Whisper package installed)")
    log("Making picture sheets")
    study["sheets"] = [str(p) for p in sheets(study["shots"] if every_shot else [], folder, video, study["format"]["duration"])]
    cache.write_json(folder / "study.json", study)
    (folder / "study.md").write_text(beat_sheet(study), encoding="utf-8")
    return {"folder": folder, "study": study}
