"""Small wrappers around ffmpeg and ffprobe, shared by the study, render and build commands.

ffmpeg is the only program needed. Everything here reads media and never changes it.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Any

HDR_TRANSFERS = {"smpte2084": "HDR PQ", "arib-std-b67": "HDR HLG"}
MATRICES = {"bt2020nc": "bt2020", "bt2020c": "bt2020", "bt709": "bt709", "smpte170m": "bt601", "bt470bg": "bt601"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"}
EXTRA_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin")


class MediaError(RuntimeError):
    """Raised with a message that says what to fix."""


def tool(name: str) -> str:
    found = shutil.which(name) or shutil.which(name, path=":".join(EXTRA_FOLDERS))
    if not found:
        raise MediaError(f"{name} was not found. Install ffmpeg (macOS: brew install ffmpeg), then run again.")
    return found


def ffmpeg(*args: Any) -> str:
    """Run ffmpeg and return its log. Raises MediaError with the last lines when it fails."""
    done = subprocess.run([tool("ffmpeg"), "-nostdin", "-hide_banner", "-y", *map(str, args)],
                          capture_output=True, text=True, errors="replace")
    if done.returncode:
        raise MediaError("ffmpeg failed:\n" + "\n".join(done.stderr.strip().splitlines()[-6:]))
    return done.stderr


def on_the_clock(fps: float, skip: int) -> str:
    """Filters that put frames on an exact clock from the seek point, then drop the first `skip`.

    A seek rarely lands on a whole frame. Without this the first frame starts late, and either every later
    cut slips or a frame is repeated. Reading a little early and dropping it keeps picture and sound together.
    """
    return f"fps={fps:g}:start_time=0,trim=start_frame={skip},setpts=PTS-STARTPTS"


def is_image(path: str | Path) -> bool:
    return Path(path).suffix.lower() in IMAGE_SUFFIXES


def probe(path: str | Path) -> dict[str, Any]:
    """Size as displayed (rotation applied), frame rate, length, and whether the picture is HDR."""
    if not Path(path).is_file():
        raise MediaError(f"File not found: {path}")
    done = subprocess.run([tool("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                          capture_output=True, text=True, errors="replace")
    if done.returncode:
        raise MediaError(f"Not readable as media: {path}")
    data = json.loads(done.stdout)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    info: dict[str, Any] = {
        "path": str(path),
        "duration": float(data.get("format", {}).get("duration") or 0),
        "has_video": video is not None,
        "has_audio": audio is not None,
        "channels": int(audio.get("channels", 0)) if audio else 0,
    }
    if video:
        width, height = int(video["width"]), int(video["height"])
        turn = next((d["rotation"] for d in video.get("side_data_list", []) if "rotation" in d), 0)
        if abs(int(turn)) % 180 == 90:
            width, height = height, width
        rate = video.get("avg_frame_rate") or "0/1"
        if rate.endswith("/0") or rate.startswith("0/"):
            rate = video.get("r_frame_rate") or "30/1"
        info.update(width=width, height=height, fps=round(float(Fraction(rate)), 3),
                    hdr=HDR_TRANSFERS.get(video.get("color_transfer", "")),
                    matrix=MATRICES.get(video.get("color_space", ""), "bt709" if min(width, height) >= 720 else "bt601"),
                    full_range=video.get("color_range") == "pc")
    return info


def loudness(path: str | Path, start: float = 0, seconds: float | None = None, filters: str = "") -> dict[str, float]:
    """Integrated loudness (LUFS), true peak (dBTP) and range (LU). Silence reads as -70 LUFS."""
    cut = (["-ss", f"{start:.3f}"] if start else []) + (["-t", f"{seconds:.3f}"] if seconds else [])
    chain = (filters + "," if filters else "") + "ebur128=peak=true"
    log = ffmpeg(*cut, "-i", path, "-vn", "-af", chain, "-f", "null", "-")
    summary = log[log.rfind("Summary:"):]

    def read(label: str) -> float:
        match = re.search(rf"{label}:\s+(-?[\d.]+|-?inf)", summary)
        value = float(match.group(1)) if match else -70.0
        return max(value, -70.0)

    return {"lufs": read("I"), "true_peak": read("Peak"), "range": max(read("LRA"), 0.0)}


def grab_frame(path: str | Path, at: float, out: Path, height: int = 480, look: str = "", quick: bool = False) -> Path:
    """Save one frame as a JPEG. `look` is an optional filter applied after scaling, such as a LUT.

    `quick` reads with the video hardware where there is any: about twice as fast on 4K, for work on many frames.
    """
    seek = [] if is_image(path) else [*(["-hwaccel", "auto"] if quick else []), "-ss", f"{max(at, 0):.3f}"]
    chain = f"scale=-2:{height}" + (f",{look}" if look else "") + ",format=yuvj420p"
    ffmpeg("-v", "error", *seek, "-i", path, "-frames:v", "1", "-vf", chain, out)
    if not out.exists():
        raise MediaError(f"No picture at {at:.2f}s in {path}")
    return out


def need_pillow():
    try:
        from PIL import Image, ImageDraw, ImageFilter, ImageFont
    except ImportError as exc:
        raise MediaError("Pillow is needed for pictures and titles. Install it with: "
                         "pip install 'claude-video-editor[standalone]'") from exc
    return Image, ImageDraw, ImageFilter, ImageFont


def contact_sheets(frames: list[tuple[Path, str]], out: Path, per_sheet: int = 24, columns: int = 8) -> list[Path]:
    """Tile labelled frames into JPEG sheets small enough to read. Returns the sheets written."""
    Image, ImageDraw, _, ImageFont = need_pillow()
    font, bar, written = ImageFont.load_default(20), 28, []
    for page in range(0, len(frames), per_sheet):
        batch = [(Image.open(path).convert("RGB"), label) for path, label in frames[page:page + per_sheet]]
        width, height = max(i.width for i, _ in batch), max(i.height for i, _ in batch)
        cols = min(columns if width < height else 4, len(batch))
        sheet = Image.new("RGB", (cols * width, -(-len(batch) // cols) * (height + bar)), (18, 18, 20))
        draw = ImageDraw.Draw(sheet)
        for i, (image, label) in enumerate(batch):
            x, y = i % cols * width, i // cols * (height + bar)
            draw.text((x + 6, y + 2), label, font=font, fill=(255, 255, 255))
            sheet.paste(image, (x + (width - image.width) // 2, y + bar))
        path = out.with_name(f"{out.stem}-{page // per_sheet + 1}.jpg")
        sheet.save(path, quality=85)
        written.append(path)
    return written
