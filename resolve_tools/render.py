"""Render an edit file to finished video with ffmpeg and Pillow. DaVinci Resolve is not needed.

An edit with "color": "hdr" gives one HDR file: HEVC 10-bit HLG, the format iPhones record. HLG is
backward compatible, so the same file also plays on ordinary screens. `sdr_copy` adds a separate
tone-mapped H.264 file for places that refuse HDR. "color": "sdr" gives one H.264 file.
Footage is converted between formats, and graded only when the edit has a "grade" or a clip has a LUT.
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any

from resolve_tools import color, stabilize
from resolve_tools.edit import EditError, Piece, Plan, canvas, media_file, plan, style_of
from resolve_tools.media import (MediaError, contact_sheets, ffmpeg, grab_frame, is_image, loudness, need_pillow,
                                 on_the_clock, probe, tool)

FONT_FOLDERS = ("~/Library/Fonts", "/Library/Fonts", "/System/Library/Fonts", "/System/Library/Fonts/Supplemental",
                "~/.fonts", "~/.local/share/fonts", "/usr/share/fonts", "/usr/local/share/fonts", "C:/Windows/Fonts")
HDR_TAGS = "setparams=color_primaries=bt2020:color_trc=arib-std-b67:colorspace=bt2020nc:range=tv"
SDR_TAGS = "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"
REVEAL_FRAMES = 7
VOICE_CHAIN = ("highpass=f=80,afftdn=nr=8:nf=-45,acompressor=threshold=-19dB:ratio=2.8:attack=8:release=120,"
               "equalizer=f=3200:t=q:w=1:g=2")


# ---------------------------------------------------------------- picture

@lru_cache(maxsize=None)
def has_encoder(name: str) -> bool:
    """True when the encoder is not just listed but really works on this machine."""
    done = subprocess.run([tool("ffmpeg"), "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=s=640x640:d=0.1",
                           "-c:v", name, "-f", "null", "-"], capture_output=True)
    return done.returncode == 0


def encoder(hdr: bool, kbps: int) -> list[str]:
    rate = ["-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.4)}k", "-bufsize", f"{kbps * 2}k"]
    if hdr:
        if has_encoder("hevc_videotoolbox"):
            return ["-c:v", "hevc_videotoolbox", "-profile:v", "main10", "-tag:v", "hvc1", *rate]
        return ["-c:v", "libx265", "-preset", "medium", "-tag:v", "hvc1", *rate, "-x265-params",
                "log-level=error:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc:range=limited"]
    if has_encoder("h264_videotoolbox"):
        return ["-c:v", "h264_videotoolbox", "-profile:v", "high", *rate]
    return ["-c:v", "libx264", "-preset", "medium", "-profile:v", "high", *rate]


def _escape(path: Path) -> str:
    return str(path).replace("\\", "/").replace("'", r"'\\\''").replace(":", r"\:")


def _lut(path: Path) -> str:
    return f"lut3d='{_escape(path)}':interp=tetrahedral"


def to_edit_colour(edit: dict[str, Any], piece: Piece, info: dict[str, Any], hdr: bool, cubes: Path) -> list[str]:
    """Filters that bring one clip, already RGB, into the edit's colour space, with its grade."""
    lut = edit["media"][piece.clip].get("lut")
    if lut:                                    # the user's own LUT; its result is ordinary Rec.709
        steps, kind = [_lut(media_file(edit, edit.get("luts", {}).get(lut, lut)))], None
    else:
        steps, kind = [], info.get("hdr")
    step = color.chain(kind, hdr, piece.grade)
    return steps + ([_lut(color.cube(step[0], cubes, convert=step[1]))] if step else [])


def crop_box(info: dict[str, Any], size: tuple[int, int], zoom: float, center) -> tuple[int, int, int, int]:
    """The largest box of the canvas shape inside the clip, divided by `zoom`, kept inside the picture."""
    shape = size[0] / size[1]
    height = min(info["height"], info["width"] / shape) / max(zoom, 1.0)
    w, h = int(height * shape) // 2 * 2, int(height) // 2 * 2
    x = int(min(max(center[0] * info["width"] - w / 2, 0), info["width"] - w))
    y = int(min(max(center[1] * info["height"] - h / 2, 0), info["height"] - h))
    return w, h, x, y


def steady_filters(steady: stabilize.Steady, width: int, size: tuple[int, int], info: dict[str, Any], fps: float):
    """The filters that re-aim every frame, and the list of turns they read."""
    w, h, x, y = steady.box
    # keep a little more detail than the output needs, so turning a frame does not soften it
    scale = min(1.0, 1.25 * size[0] * steady.zoom / width)
    in_h, in_v, out_h, out_v = steady.view
    filters = [on_the_clock(fps, steady.skip), f"crop={w}:{h}:{x}:{y}",
               f"scale={round(w * scale / 2) * 2}:{round(h * scale / 2) * 2}:flags=lanczos+accurate_rnd"
               f":in_color_matrix={info['matrix']}:in_range={'pc' if info['full_range'] else 'tv'}", "format=gbrp12le",
               "sendcmd=f='COMMANDS'",
               f"v360@steady=input=flat:output=flat:ih_fov={in_h:.5f}:iv_fov={in_v:.5f}:h_fov={out_h:.5f}:v_fov={out_v:.5f}"
               f":w={size[0]}:h={size[1]}:interp=cubic:reset_rot=1"]
    lines = [f"{max(0, n - 0.5) / fps:.5f} v360@steady yaw {a:.5f}, v360@steady pitch {b:.5f}, v360@steady roll {c:.5f};"
             for n, (a, b, c) in enumerate(steady.turns)]
    return filters, "\n".join(lines) + "\n"


def render_piece(edit: dict[str, Any], piece: Piece, fps: float, size: tuple[int, int], hdr: bool, work: Path) -> Path:
    path = media_file(edit, edit["media"][piece.clip]["path"])
    info = probe(path)
    w, h, x, y = crop_box(info, size, piece.zoom, piece.center)
    fmt = "yuv420p10le" if hdr else "yuv420p"
    early = 0 if is_image(path) else min(6, int(piece.source * fps + 1e-6))
    chain = [on_the_clock(fps, early), f"crop={w}:{h}:{x}:{y}",
             f"scale={size[0]}:{size[1]}:flags=lanczos+accurate_rnd:in_color_matrix={info['matrix']}"
             f":in_range={'pc' if info['full_range'] else 'tv'}", "format=gbrp10le",
             *to_edit_colour(edit, piece, info, hdr, work / "luts"),
             f"scale=out_color_matrix={'bt2020' if hdr else 'bt709'}:out_range=tv", f"format={fmt}",
             HDR_TAGS if hdr else SDR_TAGS]
    seek, steady = piece.source - early / fps, None
    if is_image(path):
        chain[2] = f"scale={size[0]}:{size[1]}:flags=lanczos+accurate_rnd"
    elif piece.stabilize:
        steady = stabilize.steady(path, info, piece.source, piece.frames, fps, (w, h, x, y), size[1], piece.stabilize, work)
        if steady.before < stabilize.STEADY_ENOUGH:
            steady = None
        else:
            seek, aim = steady.seek, steady_filters(steady, w, size, info, fps)
            chain[:4] = aim[0]
    key = hashlib.sha1(json.dumps([str(path), path.stat().st_mtime, seek, piece.frames, chain, steady and steady.turns]).encode()).hexdigest()
    out = work / "pieces" / f"{key[:16]}.mov"
    if out.exists():
        return out
    if steady:                              # one turn per frame, handed to ffmpeg as a command list
        listing = out.with_suffix(".cmd")
        listing.write_text(aim[1], encoding="utf-8")
        chain = [step.replace("COMMANDS", _escape(listing)) for step in chain]
    start = ["-loop", "1", "-framerate", f"{fps:g}"] if is_image(path) else ["-ss", f"{seek:.3f}"]
    speed = ["-hwaccel", "videotoolbox"] if has_encoder("hevc_videotoolbox") and not is_image(path) else []
    part = out.with_name(out.stem + ".part.mov")
    ffmpeg("-v", "error", *speed, *start, "-i", path, "-an", "-vf", ",".join(chain), "-frames:v", piece.frames,
           *encoder(hdr, 45000 * size[0] * size[1] // (1080 * 1920)), part)
    part.replace(out)
    return out


# ---------------------------------------------------------------- titles

@lru_cache(maxsize=None)
def find_font(name: str) -> str:
    if Path(name).expanduser().is_file():
        return str(Path(name).expanduser())
    wanted = name.lower().replace(" ", "")
    for folder in FONT_FOLDERS:
        base = Path(folder).expanduser()
        for path in sorted(base.rglob("*")) if base.is_dir() else []:
            if path.suffix.lower() in (".ttf", ".otf", ".ttc") and path.stem.lower().replace(" ", "") == wanted:
                return str(path)
    raise EditError(f"font {name!r} is not installed. Use a font file's name without its ending, or its full path.")


class Titles:
    """Draws every title frame. Positions are fixed up front, so nothing moves when a word appears."""

    def __init__(self, edit: dict[str, Any], placed: Plan, hdr: bool):
        self.Image, self.Draw, self.Filter, self.Font = need_pillow()
        self.edit, self.plan, self.hdr = edit, placed, hdr
        self.size = canvas(edit)
        self.unit = self.size[1] / 1920 if self.size[0] < self.size[1] else self.size[1] / 1080
        self.tiles: dict[Any, Any] = {}
        self.warnings: list[str] = []
        self.placed = [self._place(t) for t in placed.titles]
        self.shade = self._shade(edit.get("shade"))
        self.card = self._card(edit.get("end_card"))

    def font(self, style: dict[str, Any]):
        size = max(8, round(style["size"] * self.unit))
        if not style.get("font"):
            return self.Font.load_default(size)
        return _open_font(find_font(style["font"]), size, int(style.get("face", 0)))

    def width(self, text: str, style: dict[str, Any]) -> float:
        font, gap = self.font(style), style["tracking"] * self.unit
        return font.getlength(text) + gap * max(len(text) - 1, 0)

    def _y(self, value: float) -> float:
        return value * self.size[1] if value <= 1.5 else value * self.unit

    def _place(self, title) -> list[tuple[Any, dict[str, Any], float, float]]:
        out = []
        for i, line in enumerate(title.lines):
            words = [w for w in title.words if w.line == i]
            space = self.width(" ", line) + 2 * line["tracking"] * self.unit
            widths = [self.width(w.text, line) for w in words]
            total = sum(widths) + space * (len(words) - 1)
            if total > self.size[0] * 0.92:
                self.warnings.append(f"text is wider than the safe area: {line['text']!r}")
            x = self.size[0] * line.get("x", 0.5) - total / 2
            for word, width in zip(words, widths):
                out.append((word, line, x + width / 2, self._y(line["y"])))
                x += width + space
        return out

    def tile(self, text: str, style: dict[str, Any], alpha: float = 1.0, blur: float = 0.0):
        """One word on a small transparent picture, with its soft shadow. The word sits at the centre."""
        key = (text, style.get("font"), style["size"], style["color"], style["tracking"], round(alpha, 2), round(blur, 1))
        if key not in self.tiles:
            font, pad = self.font(style), int(60 * self.unit)
            w, h = int(self.width(text, style)) + 2 * pad, int(style["size"] * self.unit * 1.5) + 2 * pad
            mask = self.Image.new("L", (w, h), 0)
            draw = self.Draw.Draw(mask)
            if style["tracking"]:
                x = float(pad)
                for letter in text:
                    draw.text((x, h / 2), letter, font=font, fill=255, anchor="lm")
                    x += font.getlength(letter) + style["tracking"] * self.unit
            else:
                draw.text((w / 2, h / 2), text, font=font, fill=255, anchor="mm")
            soft = mask.filter(self.Filter.GaussianBlur(20 * self.unit)).point(
                lambda v: int(min(255, v * float(style["shadow"])) * alpha))
            if blur:
                mask = mask.filter(self.Filter.GaussianBlur(blur * self.unit))
            letters = self.Image.new("RGBA", (w, h), color.ink(style["color"], self.hdr) + (0,))
            letters.putalpha(mask.point(lambda v: int(v * alpha)))
            shadow = self.Image.new("RGBA", (w, h), (0, 0, 0, 0))
            shadow.putalpha(soft)
            self.tiles[key] = self.Image.alpha_composite(shadow, letters)
        return self.tiles[key]

    def _paste(self, frame, tile, x: float, y: float) -> None:
        left, top = int(x - tile.width / 2), int(y - tile.height / 2)
        crop = (max(0, -left), max(0, -top), min(tile.width, self.size[0] - left), min(tile.height, self.size[1] - top))
        if crop[0] < crop[2] and crop[1] < crop[3]:
            frame.alpha_composite(tile.crop(crop), (max(left, 0), max(top, 0)))

    def _shade(self, shade):
        """A soft dark band behind the text, instead of heavy outlines."""
        if not shade:
            return None
        middle, reach = self._y(shade.get("y", 0.71)), self._y(shade.get("height", 0.22))
        column = self.Image.new("L", (1, self.size[1]))
        for y in range(self.size[1]):
            column.putpixel((0, y), int(255 * shade.get("opacity", 0.4) * max(0.0, 1 - abs(y - middle) / reach) ** 1.3))
        band = self.Image.new("RGBA", self.size, (0, 0, 0, 0))
        band.putalpha(column.resize(self.size))
        return band

    def _card(self, card):
        if not card:
            return None
        frame = self.Image.new("RGBA", self.size, (8, 8, 10, int(255 * card.get("dim", 0.55))))
        for line in card.get("lines", []):
            style = {**style_of(self.edit, line.get("style", "")), **{k: v for k, v in line.items() if k not in ("text", "style")}}
            if self.width(line["text"], style) > self.size[0] * 0.92:
                self.warnings.append(f"end card text is wider than the safe area: {line['text']!r}")
            self._paste(frame, self.tile(line["text"], style), self.size[0] * style.get("x", 0.5), self._y(style["y"]))
        return frame

    def state(self, n: int) -> tuple:
        """Everything that decides how frame n looks. Equal states are drawn once."""
        if self.card is not None and n >= self.plan.end_card_at:
            return ("card", min(n - self.plan.end_card_at, 12))
        shown = []
        for i, title in enumerate(self.plan.titles):
            if not title.start <= n < title.end:
                continue
            leaving = min(title.end - 1 - n, 3)
            for j, (word, line, _, _) in enumerate(self.placed[i]):
                age = n - word.frame
                if age >= 0:
                    step = REVEAL_FRAMES if line["reveal"] == "none" else min(age, REVEAL_FRAMES)
                    shown.append((i, j, step, min(age, word.count), leaving))
        return ("text", *shown)

    def draw(self, state: tuple):
        if state[0] == "card":
            frame, share = self.card.copy(), (state[1] + 1) / 13
            frame.putalpha(frame.getchannel("A").point(lambda v: int(v * share)))
            return frame
        frame = self.shade.copy() if self.shade else self.Image.new("RGBA", self.size, (0, 0, 0, 0))
        for i, j, step, counted, leaving in state[1:]:
            word, line, x, y = self.placed[i][j]
            share = (step + 1) / (REVEAL_FRAMES + 1)
            blur = 26 * (1 - share) ** 2 if share < 1 else 0
            text = word.text
            if word.count and counted < word.count:
                before, digits, after = split_number(word.text)
                value = int(int(digits.replace(",", "")) * (1 - (1 - counted / word.count) ** 3))
                text, blur = before + (f"{value:,}" if "," in digits else str(value)) + after, blur / 3
            tile = self.tile(text, line, share * (leaving + 1) / 4, blur)
            self._paste(frame, tile, x, y + (1 - share) ** 2 * 22 * self.unit)
        return frame


@lru_cache(maxsize=None)
def _open_font(path: str, size: int, face: int):
    return need_pillow()[3].truetype(path, size, index=face)


def split_number(token: str) -> tuple[str, str, str]:
    from resolve_tools.edit import NUMBER
    return NUMBER.match(token).groups()  # type: ignore[union-attr,return-value]


# ---------------------------------------------------------------- sound

def _pick(voice: dict[str, Any]) -> str:
    return {"left": "pan=mono|c0=c0", "right": "pan=mono|c0=c1"}.get(voice.get("channel", "mix"), "aformat=channel_layouts=mono")


def voice_gain(edit: dict[str, Any], clip: str, start: float, seconds: float) -> float:
    """The clip's own gain, or the gain that brings the part used to a steady speaking level."""
    voice = edit["media"][clip].get("voice", {})
    if isinstance(voice.get("gain_db"), (int, float)):
        return float(voice["gain_db"])
    level = loudness(media_file(edit, edit["media"][clip]["path"]), start, max(seconds, 1.0), _pick(voice))["lufs"]
    return 0.0 if level <= -65 else round(min(-20 - level, 40), 1)


def mix_audio(edit: dict[str, Any], placed: Plan, out: Path) -> None:
    audio, fps, total = edit.get("audio", {}), placed.fps, placed.total / placed.fps
    spans: dict[str, tuple[float, float]] = {}
    for scene in edit["scenes"]:
        low, high = spans.get(scene["clip"], (math.inf, 0))
        spans[scene["clip"]] = (min(low, scene["in"]), max(high, scene["out"]))
    inputs: list[Any] = []
    graph: list[str] = []
    count = 0
    gains: dict[str, float] = {}

    def add(*args: Any) -> int:
        nonlocal count
        inputs.extend(args)
        count += 1
        return count - 1

    for scene in edit["scenes"]:
        clip, seconds = scene["clip"], placed.scenes[scene["id"]][1] / fps
        path = media_file(edit, edit["media"][clip]["path"])
        if scene.get("mute") or is_image(path) or not probe(path)["has_audio"]:
            i = add("-f", "lavfi", "-t", f"{seconds:.4f}", "-i", "anullsrc=r=48000:cl=mono")
            graph.append(f"[{i}:a]atrim=0:{seconds:.4f}[v{i}]")
            continue
        if clip not in gains:
            low, high = spans[clip]
            gains[clip] = voice_gain(edit, clip, low, high - low)
        i = add("-ss", f"{scene['in']:.4f}", "-t", f"{seconds:.4f}", "-i", path)
        graph.append(f"[{i}:a]{_pick(edit['media'][clip].get('voice', {}))},aresample=48000,volume={gains[clip]}dB,apad,"
                     f"atrim=0:{seconds:.4f},afade=t=in:d=0.02,afade=t=out:st={max(seconds - 0.03, 0):.4f}:d=0.03[v{i}]")
    speech = "".join(f"[v{i}]" for i in range(count)) + f"concat=n={count}:v=0:a=1[said]"
    graph.append(speech)
    source = "[said]"
    if audio.get("voiceover"):
        over = audio["voiceover"]
        i = add("-i", media_file(edit, over["path"]))
        graph.append(f"[{i}:a]aformat=channel_layouts=mono,aresample=48000,volume={over.get('gain_db', 0)}dB,"
                     f"adelay={int(over.get('at', 0) * 1000)}:all=1[over];[said][over]amix=inputs=2:normalize=0[both]")
        source = "[both]"
    clean = VOICE_CHAIN + "," if audio.get("clean_voice", True) else ""
    graph.append(f"{source}{clean}apad,atrim=0:{total},asplit=2[voice][key]")
    outs = ["[voice]"]
    music = audio.get("music")
    if music:
        i = add("-ss", f"{music.get('in', 0)}", "-i", media_file(edit, music["path"]))
        fade = music.get("fade_out", 1.2)
        graph.append(f"[{i}:a]aresample=48000,volume={music.get('gain_db', -12)}dB,apad,atrim=0:{total},"
                     f"afade=t=out:st={max(total - fade, 0)}:d={fade}[bed]")
        graph.append("[bed][key]sidechaincompress=threshold=0.04:ratio=4:attack=12:release=280[music]"
                     if music.get("duck", True) else "[key]anullsink;[bed]anull[music]")
        outs.append("[music]")
    else:
        graph.append("[key]anullsink")
    for effect in audio.get("sfx", []):
        if effect["scene"] == "end":
            at = placed.end_card_at / fps + effect.get("at", 0)
        else:
            scene = next(s for s in edit["scenes"] if s["id"] == effect["scene"])
            at = placed.scenes[scene["id"]][0] / fps + effect.get("at", scene["in"]) - scene["in"]
        i = add("-t", f"{effect.get('seconds', 2.5)}", "-i", media_file(edit, effect["path"]))
        graph.append(f"[{i}:a]aresample=48000,volume={effect.get('gain_db', -20)}dB,adelay={int(max(at, 0) * 1000)}:all=1[fx{i}]")
        outs.append(f"[fx{i}]")
    graph.append("".join(outs) + f"amix=inputs={len(outs)}:normalize=0,apad,atrim=0:{total},"
                 f"loudnorm=I={audio.get('loudness', -15)}:TP={audio.get('true_peak', -1.5)}:LRA=9,aresample=48000,"
                 "aformat=channel_layouts=stereo[mix]")
    ffmpeg("-v", "error", *inputs, "-filter_complex", ";".join(graph), "-map", "[mix]", "-c:a", "pcm_s24le", out)


# ---------------------------------------------------------------- putting it together

def video_rate(seconds: float, max_mb: float | None, hdr: bool, size: tuple[int, int]) -> int:
    """Kilobits per second: high quality by default, or as much as fits in `max_mb`."""
    best = max(2000, (16000 if hdr else 14000) * size[0] * size[1] // (1080 * 1920))
    if not max_mb:
        return best
    return max(800, min(best, int(max_mb * 8000 * 0.93 / seconds - 200)))


def assemble(edit: dict[str, Any], placed: Plan, titles: Titles, pieces: list[Path], sound: Path, out: Path,
             size: tuple[int, int], hdr: bool, max_mb: float | None, tone: Path | None = None) -> None:
    """Join the pieces and lay the titles over them. `tone` turns HDR pieces into an ordinary picture first."""
    listing = out.with_suffix(".pieces.txt")
    listing.write_text("".join(f"file '{str(p).replace(chr(39), chr(39) + chr(92) + chr(39) * 2)}'\n" for p in pieces))
    matrix, fmt, tags = ("bt2020", "yuv420p10le", HDR_TAGS) if hdr else ("bt709", "yuv420p", SDR_TAGS)
    down = (f",scale=in_color_matrix=bt2020:in_range=tv,format=gbrp10le,{_lut(tone)},"
            "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p") if tone else ""
    graph = (f"[0:v]fps={placed.fps:g}{down}[base];[1:v]scale={size[0]}:{size[1]}:out_color_matrix={matrix}:out_range=tv,"
             f"format={'yuva420p10le' if hdr else 'yuva420p'}[ink];"
             f"[base][ink]overlay=format={'yuv420p10' if hdr else 'yuv420'}:eof_action=repeat,format={fmt},{tags}[v]")
    command = [tool("ffmpeg"), "-hide_banner", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
               "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{titles.size[0]}x{titles.size[1]}", "-r", f"{placed.fps:g}",
               "-i", "pipe:0", "-i", str(sound), "-filter_complex", graph, "-map", "[v]", "-map", "2:a",
               "-frames:v", str(placed.total), *encoder(hdr, video_rate(placed.total / placed.fps, max_mb, hdr, size)),
               "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]
    with tempfile.TemporaryFile() as log:
        running = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=log)
        last, data = None, b""
        try:
            for n in range(placed.total):
                state = titles.state(n)
                if state != last:
                    last, data = state, titles.draw(state).tobytes()
                running.stdin.write(data)
            running.stdin.close()
        except BrokenPipeError:
            pass
        if running.wait():
            log.seek(0)
            raise MediaError("ffmpeg failed:\n" + log.read().decode(errors="replace")[-1500:])
    listing.unlink()


def render(edit: dict[str, Any], out: Path | None = None, draft: bool = False, max_mb: float | None = None,
           sdr_copy: bool = False, log=print) -> dict[str, Any]:
    placed = plan(edit)
    folder = Path(edit["_folder"])
    work = folder / "work"
    (work / "pieces").mkdir(parents=True, exist_ok=True)
    size = canvas(edit)
    if draft:
        size = (size[0] // 4 * 2, size[1] // 4 * 2)
    used = {p.clip for p in placed.pieces}
    has_hdr = any(probe(media_file(edit, edit["media"][c]["path"])).get("hdr") and not edit["media"][c].get("lut") for c in used)
    mode = edit.get("color", "auto")
    if mode not in ("auto", "hdr", "sdr"):
        raise EditError('color must be "auto", "hdr" or "sdr"')
    hdr = mode == "hdr" or (mode == "auto" and has_hdr)
    titles = Titles(edit, placed, hdr)
    for warning in placed.warnings + titles.warnings:
        log(f"  note: {warning}")

    if hdr:
        color.cube("hlg_to_sdr", work / "luts")
    for piece in placed.pieces:             # written one by one first, so parallel renders never race for a file
        to_edit_colour(edit, piece, probe(media_file(edit, edit["media"][piece.clip]["path"])), hdr, work / "luts")
    log(f"Picture: {len(placed.pieces)} pieces, {'HDR' if hdr else 'SDR'}, {size[0]}x{size[1]}")
    with ThreadPoolExecutor(2) as pool:
        pieces = []
        for piece in pool.map(lambda p: render_piece(edit, p, placed.fps, size, hdr, work), placed.pieces):
            pieces.append(piece)
            log(f"  {len(pieces)}/{len(placed.pieces)} pieces")
    log("Sound")
    mix_audio(edit, placed, work / "mix.wav")
    log("Titles and final file")
    stem = out.with_suffix("") if out else folder / (edit.get("title", "edit").replace("/", "-") + (" draft" if draft else ""))
    stem.parent.mkdir(parents=True, exist_ok=True)
    seconds = placed.total / placed.fps
    main = stem.with_name(stem.name + (" HLG.mp4" if hdr else ".mp4"))
    assemble(edit, placed, titles, pieces, work / "mix.wav", main, size, hdr, max_mb)
    files = [main]
    if hdr and sdr_copy:
        files.append(stem.with_name(stem.name + " SDR.mp4"))
        assemble(edit, placed, Titles(edit, placed, False), pieces, work / "mix.wav", files[1], size, False, max_mb,
                 tone=color.cube("hlg_to_sdr", work / "luts"))
    keep = {p.name for p in pieces}
    for old in (work / "pieces").iterdir():       # only this tool's own intermediate pieces live here
        if old.name not in keep and not draft and old.suffix == ".mov":
            old.unlink()
    return {"files": files, "seconds": round(seconds, 2), "sheets": check_sheets(placed, main, work, hdr),
            "sound": loudness(main), "warnings": placed.warnings + titles.warnings}


def check_sheets(placed: Plan, video: Path, work: Path, hdr: bool) -> list[Path]:
    """One frame per title and per picture change, to look at before calling the edit finished."""
    points = {min(t.end - 5, max(t.words[-1].frame + t.words[-1].count + REVEAL_FRAMES, t.start)) for t in placed.titles if t.words}
    points |= {p.start + p.frames // 2 for p in placed.pieces}
    chosen: list[int] = []
    for n in sorted(points):
        if not chosen or n - chosen[-1] >= 6:
            chosen.append(max(n, 0))
    look = "format=gbrp10le," + _lut(color.cube("hlg_to_sdr", work / "luts")) if hdr else ""
    folder = work / "check"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    with ThreadPoolExecutor(3) as pool:
        frames = list(pool.map(lambda n: grab_frame(video, n / placed.fps, folder / f"{n:05d}.jpg", 420, look), chosen))
    return contact_sheets([(f, f"{n / placed.fps:.1f}s") for f, n in zip(frames, chosen)], folder / "sheet.jpg")
