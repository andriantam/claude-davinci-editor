"""Look before rendering, measure white, and check a finished video against its plan.

    resolve-editor edit stills NAME [--at 3.5 12] [--compare]      graded frames with their text, in seconds
    resolve-editor edit white NAME CLIP --at 4 --box .4 .5 .1 .1   what a white object measures, for the grade
    resolve-editor edit verify NAME [--speech]                     timing, edges, shake, format, loudness, words
"""

from __future__ import annotations

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from resolve_tools import color, render, stabilize
from resolve_tools.edit import EditError, Piece, Plan, canvas, edit_path, media_file, plan
from resolve_tools.media import MediaError, contact_sheets, ffmpeg, is_image, loudness, need_pillow, on_the_clock, probe, tool


def uses_hdr(edit: dict[str, Any], placed: Plan) -> bool:
    mode = edit.get("color", "auto")
    return mode == "hdr" or (mode == "auto" and any(
        probe(media_file(edit, edit["media"][c]["path"])).get("hdr") and not edit["media"][c].get("lut") for c in {p.clip for p in placed.pieces}))


def _frame(edit: dict[str, Any], piece: Piece, at: float, size: tuple[int, int], hdr: bool, luts: Path, out: Path, show: bool) -> None:
    """One frame of a clip in the edit's colour; `show` adds the step to an ordinary screen."""
    path = media_file(edit, edit["media"][piece.clip]["path"])
    info = probe(path)
    w, h, x, y = render.crop_box(info, size, piece.zoom, piece.center)
    still = is_image(path)
    matrix = "" if still else f":in_color_matrix={info['matrix']}:in_range={'pc' if info['full_range'] else 'tv'}"
    chain = [f"crop={w}:{h}:{x}:{y}", f"scale={size[0]}:{size[1]}:flags=area{matrix}", "format=gbrp10le",
             *render.to_edit_colour(edit, piece, info, hdr, luts)]
    if hdr and show:
        chain.append(render._lut(color.cube("hlg_to_sdr", luts)))
    ffmpeg("-v", "error", *([] if still else ["-ss", f"{max(at, 0):.3f}"]), "-i", path, "-frames:v", 1, "-vf",
           ",".join([*chain, "format=rgb24" if show else "format=rgb48be"]), out)
    if not out.exists():
        raise MediaError(f"No picture at {at:.2f}s in {path}")


def stills(edit: dict[str, Any], moments: list[float] | None = None, compare: bool = False) -> list[Path]:
    """Sheets of single frames as they will look, in a few seconds. `compare` puts the ungraded frame first."""
    Image, *_ = need_pillow()
    placed = plan(edit)
    hdr, size, work = uses_hdr(edit, placed), canvas(edit), Path(edit["_folder"]) / "work"
    titles = render.Titles(edit, placed, False)
    folder = work / "stills"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*"):
        old.unlink()
    if moments:
        frames = [min(max(round(m * placed.fps), 0), placed.total - 1) for m in moments]
    else:                                            # every shot once, with as much text showing as possible
        frames = [min(p.start + p.frames - 5, p.start + p.frames * 3 // 4) for p in placed.pieces]
        frames = [max(n, p.start) for n, p in zip(frames, placed.pieces)]
    small = (size[0] // 4 * 2, size[1] // 4 * 2)
    chosen = [(n, next(p for p in reversed(placed.pieces) if p.start <= n)) for n in frames]
    for _, piece in chosen:                          # look-up tables first, so parallel frames never race for one
        for look in ({}, piece.grade) if compare else (piece.grade,):
            render.to_edit_colour(edit, Piece(**{**piece.__dict__, "grade": look}), probe(media_file(edit, edit["media"][piece.clip]["path"])), hdr, work / "luts")
    if hdr:
        color.cube("hlg_to_sdr", work / "luts")
    text = {n: titles.draw(titles.state(n)).resize(small) for n in set(frames)}

    def one(job):
        i, (n, piece, graded) = job
        out = folder / f"{i:04d}.png"
        look = piece if graded else Piece(**{**piece.__dict__, "grade": {}})
        _frame(edit, look, piece.source + (n - piece.start) / placed.fps, small, hdr, work / "luts", out, True)
        picture = Image.open(out).convert("RGBA")
        if graded:
            picture.alpha_composite(text[n])
        picture.convert("RGB").resize((small[0] * 420 // small[1], 420)).save(out)
        return out, f"{n / placed.fps:.1f}s {piece.clip[:12]}" + ("" if graded else " as filmed")

    jobs = [(n, p, g) for n, p in chosen for g in ((False, True) if compare else (True,))]
    with ThreadPoolExecutor(3) as pool:
        return contact_sheets(list(pool.map(one, enumerate(jobs))), folder / "stills.jpg")


def white(name: str, clip: str, at: float, box: tuple[float, float, float, float], save: bool = False) -> dict[str, Any]:
    """Measure something that should be white, such as a shirt or a wall, for the `white` setting of a grade.

    `box` is x, y, width and height as shares of the whole upright picture.
    """
    Image, Draw, *_ = need_pillow()
    from resolve_tools.edit import load
    from resolve_tools import cache
    edit = load(name)
    if clip not in edit.get("media", {}):
        raise EditError(f"clip {clip!r} is not listed in media")
    x, y, w, h = box
    if min(w, h) <= 0 or min(x, y) < 0 or x + w > 1 or y + h > 1:
        raise EditError("--box needs x, y, width and height between 0 and 1, inside the picture")
    np = stabilize.need_numpy()
    info = probe(media_file(edit, edit["media"][clip]["path"]))
    hdr = uses_hdr(edit, plan(edit)) if edit.get("scenes") else bool(info["hdr"])
    work = Path(edit["_folder"]) / "work"
    (work / "white").mkdir(parents=True, exist_ok=True)
    share = 960 / max(info["width"], info["height"])
    size = (round(info["width"] * share / 2) * 2, round(info["height"] * share / 2) * 2)
    signal = work / "white" / f"{clip}.ppm"
    _frame(edit, Piece(clip, at, 1, 1.0, (0.5, 0.5)), at, size, hdr, work / "luts", signal, False)
    raw = signal.read_bytes()
    pixels = np.frombuffer(raw[len(raw) - size[0] * size[1] * 6:], ">u2").reshape(size[1], size[0], 3) / 65535
    signal.unlink()
    left, top, right, low = int(x * size[0]), int(y * size[1]), max(int((x + w) * size[0]), int(x * size[0]) + 1), max(int((y + h) * size[1]), int(y * size[1]) + 1)
    patch = np.median(pixels[top:low, left:right].reshape(-1, 3), 0)
    light = color.hlg_to_nits(tuple(map(float, patch))) if hdr else tuple(float(c) ** 2.4 for c in patch)
    if light[1] < 1e-4 * (1000 if hdr else 1) or max(patch) > 0.985:
        raise EditError("That area is too dark or burnt out to measure. Choose a plainly lit white area.")
    found = [round(c / light[1], 3) for c in light]
    seen = work / "white" / f"{clip}.png"
    _frame(edit, Piece(clip, at, 1, 1.0, (0.5, 0.5)), at, size, hdr, work / "luts", seen, True)
    picture = Image.open(seen).convert("RGB")
    Draw.Draw(picture).rectangle([left, top, right, low], outline=(255, 0, 0), width=3)
    picture.save(seen)
    if save:
        path = edit_path(name)
        data = json.loads(path.read_text(encoding="utf-8"))
        data["media"][clip].setdefault("grade", {})["white"] = found
        cache.write_json(path, data)
    return {"white": found, "picture": seen}


# ---------------------------------------------------------------- checking a finished video

def _grey(path: Path, size: tuple[int, int], seek: float = 0, frames: int | None = None, fps: float | None = None, crop: str = ""):
    np = stabilize.need_numpy()
    chain = ",".join(filter(None, [on_the_clock(fps, 0) if fps else "", crop, f"scale={size[0]}:{size[1]}:flags=area", "format=gray"]))
    speed = ["-hwaccel", "videotoolbox"] if render.has_encoder("hevc_videotoolbox") else []
    done = subprocess.run([tool("ffmpeg"), "-nostdin", "-v", "error", *speed, "-ss", f"{seek:.4f}", "-i", str(path), "-an", "-vf", chain,
                           *(["-frames:v", str(frames)] if frames else []), "-f", "rawvideo", "-"], capture_output=True)
    if done.returncode:
        raise MediaError(f"could not read {path}")
    return np.frombuffer(done.stdout, "u1").reshape(-1, size[1], size[0])


def finished_file(edit: dict[str, Any], hdr: bool) -> Path:
    stem = Path(edit["_folder"]) / edit.get("title", "edit").replace("/", "-")
    path = stem.with_name(stem.name + (" HLG.mp4" if hdr else ".mp4"))
    if not path.is_file():
        raise EditError(f"No finished video at {path}. Render it first, or give --file.")
    return path


def verify(edit: dict[str, Any], video: Path | None = None, speech: bool = False, language: str | None = None) -> list[tuple[bool, str]]:
    """Each check as (passed, what was found). It reads the finished file, not the plan's intentions."""
    np = stabilize.need_numpy()
    placed = plan(edit)
    hdr, size = uses_hdr(edit, placed), canvas(edit)
    video = video or finished_file(edit, hdr)
    info, out = probe(video), []
    out.append(((info["width"], info["height"]) == size and bool(info["hdr"]) == hdr,
                f"format: {info['width']}x{info['height']}, {info['hdr'] or 'SDR'}, {info['duration']:.1f} s"))
    if (info["width"], info["height"]) != size:
        return out
    shape = (270, round(270 * size[1] / size[0] / 2) * 2) if size[0] < size[1] else (round(270 * size[0] / size[1] / 2) * 2, 270)
    film = _grey(video, shape)
    out.append((len(film) == placed.total, f"length: {len(film)} frames, {placed.total} planned"))
    if len(film) < placed.total:
        return out

    step = np.abs(np.diff(film[:, ::4, ::4].astype("f4"), axis=0)).mean((1, 2))
    late, seen = [], 0
    for piece in placed.pieces[1:]:
        s = piece.start
        near = step[max(s - 4, 0):s + 4]
        k = int(near.argmax()) + max(s - 4, 0) + 1    # first frame of the new shot
        if near.max() > 4 * np.median(step[max(0, s - 12):s + 12]) + 1:
            seen += 1
            if k != s:
                late.append(f"{s / placed.fps:.1f}s by {k - s:+d}")
    out.append((not late, f"cuts: {seen} of {len(placed.pieces) - 1} can be seen, " + ("all on time" if not late else "off: " + ", ".join(late))))

    dark = []
    for piece in placed.pieces:
        if piece.layer == "end":
            continue
        shot = film[piece.start:piece.start + piece.frames].astype("f4")
        inner = shot[:, shape[1] // 10:-shape[1] // 10, shape[0] // 10:-shape[0] // 10].mean((1, 2))
        edges = np.stack([shot[:, :, 0].max(1), shot[:, :, -1].max(1), shot[:, 0].max(1), shot[:, -1].max(1)])
        if ((edges < 18).any(0) & (inner > 45)).any():
            dark.append(f"{piece.start / placed.fps:.1f}s {piece.clip}")
    out.append((not dark, "edges: " + ("no black borders" if not dark else "black border in " + ", ".join(dark))))

    def jerk(frames) -> float | None:                # the whole picture: a part of it may be a plain wall
        if len(frames) < 10:
            return None
        moves, trust = stabilize.track(np.array(frames).astype("f4"), (shape[0] / 2, shape[1] / 2))
        if np.median(trust) < 0.15:
            return None
        return stabilize.shake(np.vstack([np.zeros(4), np.cumsum(np.array(moves), 0)]), placed.fps, size[0] / shape[0])

    def pair(piece: Piece):
        path = media_file(edit, edit["media"][piece.clip]["path"])
        about = probe(path)
        w, h, x, y = render.crop_box(about, size, piece.zoom, piece.center)
        raw = _grey(path, shape, piece.source, piece.frames, placed.fps, f"crop={w}:{h}:{x}:{y}")
        return piece, jerk(raw), jerk(film[piece.start:piece.start + piece.frames])

    wanted = [p for p in placed.pieces if p.stabilize and p.layer != "end" and not is_image(media_file(edit, edit["media"][p.clip]["path"]))]
    if wanted:
        with ThreadPoolExecutor(3) as pool:
            pairs = [r for r in pool.map(pair, wanted) if r[1] is not None and r[2] is not None]
        worse = [f"{p.start / placed.fps:.1f}s {p.clip} {a:.1f} to {b:.1f}" for p, a, b in pairs if b > a * 1.25 + 0.25]
        if pairs:
            middle = lambda k: float(np.median([r[k] for r in pairs]))                 # noqa: E731
            out.append((not worse, f"steadiness: a typical shot shakes {middle(2):.1f} pixels, {middle(1):.1f} as filmed" + (", worse in " + ", ".join(worse) if worse else "")))

    sound = loudness(video)
    goal = edit.get("audio", {}).get("loudness", -15)
    out.append((abs(sound["lufs"] - goal) <= 2.5 and sound["true_peak"] <= -0.5, f"sound: {sound['lufs']} LUFS (asked for {goal}), peak {sound['true_peak']} dBTP"))
    if speech:
        out.append(_said(edit, placed, video, language))
    return out


def _said(edit: dict[str, Any], placed: Plan, video: Path, language: str | None) -> tuple[bool, str]:
    """Is every scene's speech still there, whole, in the finished file?"""
    from resolve_tools.study import transcribe
    heard = transcribe(video, language)
    if heard is None:
        return True, "words: not checked, no Whisper package is installed"
    expected: list[str] = []
    for scene in edit["scenes"]:
        source = edit["media"][scene["clip"]].get("words")
        if source and not scene.get("mute"):
            raw = json.loads(media_file(edit, source).read_text(encoding="utf-8"))
            words = raw if isinstance(raw, list) else raw.get("words") or []
            expected += [w[0] for w in words if scene["in"] - 0.05 <= (w[1] + w[2]) / 2 < scene["out"]]
    if not expected:
        return True, "words: not checked, the scenes have no transcripts"
    from difflib import SequenceMatcher
    from resolve_tools.footage import spoken, tokens
    a = [t.plain for t in tokens(spoken([[w, 0, 0] for w in expected])[0])]
    b = [t.plain for t in tokens(spoken(heard["words"])[0])]
    same = sum(m.size for m in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()) / max(len(a), 1)
    return same >= 0.85, f"words: {same:.0%} of the planned speech is heard in the finished video"
