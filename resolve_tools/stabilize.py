"""Smooth camera shake. The camera's path is measured from the picture, smoothed, and every frame is re-aimed.

Motion is tracked on many small patches. Hand shake moves near and far things alike, so the sudden changes
that all patches share are taken as the camera, and a person walking through the shot does not steer it. ffmpeg's v360 filter then turns each frame
like a real camera would, in full bit depth. The picture is enlarged only as much as the steadying needs.
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from resolve_tools.media import MediaError, on_the_clock, tool

LONG_SIDE = 960          # frames are tracked at this size
PATCH = 40
HANDLE = 1.0             # seconds of footage read before and after a shot, so its ends are smooth too
MAX_ZOOM = 1.15
SLOWEST = 0.5            # movement slower than this many cycles a second is meant, and is kept
STEADY_ENOUGH = 0.5      # shots that shake less than this many pixels are left as filmed
SOFT = 1.0               # contrast at which a patch counts half: low, so blurred backgrounds are heard
LENS = 24 / 36           # focal length over the long side: a 24 mm lens, close enough for small corrections


@dataclass
class Steady:
    """What the renderer needs for one shot."""
    seek: float                          # where to start reading the clip
    skip: int                            # frames to drop after that
    box: tuple[int, int, int, int]       # part of the clip to read: width, height, x, y
    zoom: float                          # extra enlargement
    turns: list[tuple[float, float, float]]   # yaw, pitch, roll in degrees for every frame
    view: tuple[float, float, float, float]   # field of view: in h, in v, out h, out v
    before: float                        # shake left before and after, in output pixels
    after: float


def need_numpy():
    try:
        import numpy
    except ImportError as exc:
        raise MediaError("numpy is needed for stabilisation. Install it with: "
                         "pip install 'davinci-resolve-tools[standalone]'") from exc
    return numpy


# ---------------------------------------------------------------- measuring

def _frames(path: Path, info: dict[str, Any], seek: float, count: int, fps: float):
    np = need_numpy()
    scale = LONG_SIDE / max(info["width"], info["height"])
    w, h = round(info["width"] * scale / 2) * 2, round(info["height"] * scale / 2) * 2
    done = subprocess.run([tool("ffmpeg"), "-nostdin", "-v", "error", "-ss", f"{seek:.3f}", "-i", str(path), "-an", "-vf",
                           f"{on_the_clock(fps, 0)},scale={w}:{h}:flags=area,format=gray", "-frames:v", str(count),
                           "-f", "rawvideo", "-"], capture_output=True)
    if done.returncode or len(done.stdout) < w * h * 2:
        raise MediaError(f"could not read frames for stabilisation from {path}")
    return np.frombuffer(done.stdout, "u1").reshape(-1, h, w).astype("f4")


def _shift(a, b):
    """Whole-pixel movement from a to b, for stacks of equally sized pictures, by phase correlation."""
    np = need_numpy()
    h, w = a.shape[-2:]
    window = np.outer(np.hanning(h), np.hanning(w)).astype("f4")
    clean = lambda p: (p - p.mean((-2, -1), keepdims=True)) * window      # noqa: E731
    cross = np.fft.rfft2(clean(b)) * np.conj(np.fft.rfft2(clean(a)))
    peak = np.fft.irfft2(cross / (np.abs(cross) + 1e-3 * np.abs(cross).mean() + 1e-9), s=(h, w))
    at = peak.reshape(*peak.shape[:-2], -1).argmax(-1)
    y, x = at // w, at % w
    return np.where(x > w // 2, x - w, x), np.where(y > h // 2, y - h, y)


def _sample(image, x, y):
    np = need_numpy()
    h, w = image.shape
    x, y = np.clip(x, 0, w - 1.001), np.clip(y, 0, h - 1.001)
    x0, y0 = x.astype("i4"), y.astype("i4")
    fx, fy, at = x - x0, y - y0, y0 * w + x0
    flat = image.ravel()
    top = flat[at] * (1 - fx) + flat[at + 1] * fx
    return top * (1 - fy) + (flat[at + w] * (1 - fx) + flat[at + w + 1] * fx) * fy


def _fit(rows, goal, weight):
    """The movement, turn and growth (x, y, r, s) that most of the evidence agrees on, and how much agrees."""
    np = need_numpy()
    use = weight > 0.01
    if use.sum() < 12:
        return np.zeros(4), 0.0
    rows, goal, weight = rows[use], goal[use], weight[use]
    random = np.random.default_rng(1)
    pick = random.choice(len(goal), (240, 4), p=weight / weight.sum())
    tilt = np.diag([1e-3, 1e-3, 30.0, 30.0])           # turns and growth between two frames are small
    left = np.swapaxes(rows[pick], 1, 2)
    guesses = np.linalg.solve(left @ rows[pick] + tilt, (left @ goal[pick][..., None]))[..., 0]
    miss = guesses @ rows.T - goal
    best = guesses[(weight * np.exp(-miss ** 2 / 0.3)).sum(1).argmax()]
    for limit in (1.2, 0.8, 0.5, 0.4, 0.4, 0.4):
        keep = weight / (1 + ((rows @ best - goal) / limit) ** 2) ** 2
        best = np.linalg.solve(rows.T @ (rows * keep[:, None]) + tilt * 1e-3, rows.T @ (goal * keep))
    return best, float(weight[np.abs(rows @ best - goal) < 0.7].sum() / weight.sum())


def track(frames, centre: tuple[float, float]):
    """Per-frame camera motion around `centre` (pixels): x, y, turn in radians, growth. Also the agreement."""
    np = need_numpy()
    _, h, w = frames.shape
    half = PATCH // 2
    gx, gy = np.meshgrid(np.linspace(half + 12, w - half - 13, max(4, w // 60)).round(),
                         np.linspace(half + 12, h - half - 13, max(4, h // 60)).round())
    gx, gy = gx.ravel().astype("f4"), gy.ravel().astype("f4")
    x, y = gx - centre[0], gy - centre[1]
    # people stand in the middle and lower part of a shot; the room behind them is what shows the camera
    away = np.hypot(x / (0.32 * w), (gy - 0.62 * h) / (0.45 * h))
    room = np.tile(0.12 + 0.88 * np.clip(away - 0.45, 0, 1) ** 1.0, 2)
    oy, ox = (o.astype("f4") for o in np.meshgrid(np.arange(PATCH) - half, np.arange(PATCH) - half, indexing="ij"))
    soft = np.outer(np.hanning(PATCH), np.hanning(PATCH)).astype("f4")
    level = lambda p: p - p.mean((1, 2), keepdims=True)                              # noqa: E731
    look = lambda f, dx, dy: _sample(f, (gx + dx)[:, None, None] + ox, (gy + dy)[:, None, None] + oy)   # noqa: E731
    small = [f[:h // 4 * 4, :w // 4 * 4].reshape(h // 4, 4, w // 4, 4).mean((1, 3)) for f in frames]
    last = (np.zeros(len(gx), "f4"), np.zeros(len(gx), "f4"), np.zeros(2 * len(gx)))
    seen, jerks, trust = [], [], []
    for n, (a, b) in enumerate(zip(frames[:-1], frames[1:])):
        cx, cy = (4 * float(v) for v in _shift(small[n], small[n + 1]))
        pa = level(look(a, 0, 0))
        iy, ix = np.gradient(pa, axis=(1, 2))
        ixx, iyy, ixy = ((soft * p).sum((1, 2)) for p in (ix * ix, iy * iy, ix * iy))
        # A straight edge shows movement across it but not along it, so every patch gives two separate clues.
        half_gap = np.sqrt(((ixx - iyy) / 2) ** 2 + ixy ** 2)
        angle = np.arctan2(ixy, (ixx - iyy) / 2) / 2
        ux, uy = np.r_[np.cos(angle), -np.sin(angle)], np.r_[np.sin(angle), np.cos(angle)]
        detail = np.clip(np.r_[(ixx + iyy) / 2 + half_gap, (ixx + iyy) / 2 - half_gap] / soft.sum(), 0, 60)
        rows = np.stack([ux, uy, np.r_[x, x] * uy - np.r_[y, y] * ux, np.r_[x, x] * ux + np.r_[y, y] * uy], 1)
        extra = 0.1 * soft.sum()         # keeps an edge from sliding along itself
        ixx, iyy = ixx + extra, iyy + extra
        det = ixx * iyy - ixy ** 2
        sx, sy = _shift(pa, look(b, cx, cy))
        near = np.hypot(sx, sy) < PATCH * 0.4
        tries = []                       # from the whole picture's movement, and from each patch's own last movement
        for dx, dy in ((cx + np.where(near, sx, 0), cy + np.where(near, sy, 0)), last[:2]):
            dx, dy = dx.astype("f4"), dy.astype("f4")
            for _ in range(4):
                off = pa - level(look(b, dx, dy))
                ex, ey = (soft * ix * off).sum((1, 2)), (soft * iy * off).sum((1, 2))
                dx = (dx + np.clip((iyy * ex - ixy * ey) / det, -2, 2)).astype("f4")
                dy = (dy + np.clip((ixx * ey - ixy * ex) / det, -2, 2)).astype("f4")
            tries.append((dx, dy, (soft * off ** 2).sum((1, 2)) / soft.sum()))
        first = tries[0][2] <= tries[1][2]
        dx, dy, error = (np.where(first, p, q) for p, q in zip(*tries))
        outside = (gx + dx < 0) | (gx + dx > w) | (gy + dy < 0) | (gy + dy > h)
        weight = room * detail / (detail + SOFT) / (1 + np.r_[error, error] / 60) * ~np.r_[outside, outside]
        along = lambda px, py: np.r_[px, px] * ux + np.r_[py, py] * uy               # noqa: E731
        seen.append(_fit(rows, along(dx, dy), weight))
        both = np.minimum(weight, np.maximum(last[2], np.roll(last[2], len(gx))))
        jerk, agree = _fit(rows, along(dx - last[0], dy - last[1]), both) if n else (np.zeros(4), 0.0)
        jerks.append(jerk)
        trust.append(agree)
        last = (dx, dy, weight)
    return _join(np.array([m for m, _ in seen]), np.array([t for _, t in seen]), np.array(jerks), np.array(trust))


def _join(speed, sure, jerk, agree):
    """Combine two views of the camera: its speed (can jump between near and far things) and its shared jerks."""
    np = need_numpy()
    n = len(speed)
    step = np.diff(np.eye(n), axis=0)
    links = np.clip(agree[1:], 0.02, 1) * 40
    out = np.zeros_like(speed)
    for k, tight in enumerate((0.6, 0.6, 0.002, 0.002)):
        chained = np.cumsum(np.r_[0, jerk[1:, k]])
        apart = speed[:, k] - chained
        centre = min(apart, key=lambda c: float(-(sure / (1 + ((apart - c) / tight) ** 2)).sum()))
        value = chained + centre
        for _ in range(12):
            weight = sure / (1 + ((speed[:, k] - value) / tight) ** 2) ** 2 + 1e-4
            value = np.linalg.solve(np.diag(weight) + step.T @ (step * links[:, None]),
                                    weight * speed[:, k] + step.T @ (links * jerk[1:, k]))
        out[:, k] = value
    return out.tolist(), agree[1:].tolist() or [0.0]


def measure(path: Path, info: dict[str, Any], seek: float, count: int, fps: float, centre: tuple[float, float],
            work: Path) -> tuple[Any, float]:
    """The camera path of a stretch of a clip, in the clip's own pixels, kept so it is measured only once."""
    np = need_numpy()
    key = hashlib.sha1(json.dumps([5, str(path), path.stat().st_mtime, seek, count, fps, centre]).encode()).hexdigest()
    kept = work / "motion" / f"{key[:16]}.json"
    if not kept.exists():
        scale = LONG_SIDE / max(info["width"], info["height"])
        frames = _frames(path, info, seek, count, fps)
        moves, trust = track(frames, (centre[0] * frames.shape[2], centre[1] * frames.shape[1]))
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps({"moves": [[m[0] / scale, m[1] / scale, m[2], m[3]] for m in moves], "trust": trust}))
    data = json.loads(kept.read_text())
    return np.vstack([np.zeros(4), np.cumsum(np.array(data["moves"]), 0)]), float(np.median(data["trust"]))


# ---------------------------------------------------------------- smoothing

def smooth(path, fps: float, cutoff: float):
    """The same path without movement faster than about `cutoff` cycles a second."""
    np = need_numpy()
    n = len(path)
    if n < 4:
        return path.copy()
    bend = np.diff(np.eye(n), 2, axis=0)
    return np.linalg.solve(np.eye(n) + (fps / (2 * math.pi * cutoff)) ** 4 * bend.T @ bend, path)


def smooth_within(path, fps: float, cutoff: float, shot: slice, room: float):
    """Like `smooth`, but never further than `room` from the real path during the shot."""
    np = need_numpy()
    n = len(path)
    bend = np.diff(np.eye(n), 2, axis=0)
    stiff = (fps / (2 * math.pi * cutoff)) ** 4 * bend.T @ bend
    hold = np.ones(n)
    inside = np.zeros(n, bool)
    inside[shot] = True
    for _ in range(80):                  # hold the frames that stray too far a little tighter each time
        line = np.linalg.solve(np.diag(hold) + stiff, hold * path)
        far = np.abs(line - path) / max(room, 1e-9)
        if far[inside].max() <= 1.001 and hold.max() == 1:
            break
        hold = np.where(inside, np.clip(hold * np.clip(far, 0.5, 2) ** 1.5, 1, 1e7), 1)
    return path + np.where(inside, np.clip(line - path, -room, room), line - path)


def shake(path, fps: float, pixels: float) -> float:
    """Average fast movement (above 1 cycle a second) in output pixels."""
    np = need_numpy()
    fast = path - smooth(path, fps, 1.0)
    return float(np.sqrt((fast[:, 0] ** 2 + fast[:, 1] ** 2).mean()) * pixels)


def steady(path: Path, info: dict[str, Any], source: float, frames: int, fps: float, crop: tuple[int, int, int, int],
           out_height: int, amount: float, work: Path) -> Steady:
    """Work out how to re-aim every frame of one shot. `amount` runs from 0 (as filmed) to 1 (as smooth as fits)."""
    np = need_numpy()
    w, h, x, y = crop
    skip = min(round(HANDLE * fps), int(source * fps + 1e-6))
    seek = source - skip / fps
    cx, cy = x + w / 2, y + h / 2
    after = min(round(HANDLE * fps), max(0, int((info["duration"] - source) * fps) - frames - 1))
    motion, trust = measure(path, info, seek, skip + frames + after, fps, (cx / info["width"], cy / info["height"]), work)
    short = skip + frames - len(motion)
    if short > 0:
        motion = np.vstack([motion, np.repeat(motion[-1:], short, 0)])
    # room around the view: symmetric, so turning the frame does not skew it
    box_w = min(int(min(cx, info["width"] - cx) * 2), int(w * 1.4)) // 2 * 2
    box_h = min(int(min(cy, info["height"] - cy) * 2), int(h * 1.4)) // 2 * 2
    shot = slice(skip, skip + frames)

    limit = 1 + (MAX_ZOOM - 1) * min(1.0, amount + 0.2)
    cutoff = SLOWEST / max(amount, 0.05)
    wide, tall = w / 2 / limit, h / 2 / limit         # half the view at the closest allowed zoom
    lean = min(0.4 * (box_w / 2 - wide) / tall, math.radians(5))
    turn = motion[:, 2] - smooth_within(motion[:, 2], fps, cutoff, shot, lean)
    most = float(np.abs(turn[shot]).max())
    off = np.column_stack([
        motion[:, 0] - smooth_within(motion[:, 0], fps, cutoff, shot, box_w / 2 - wide - tall * most),
        motion[:, 1] - smooth_within(motion[:, 1], fps, cutoff, shot, box_h / 2 - tall - wide * most),
        turn])[shot]
    lost = trust < 0.15
    if lost:                             # nothing to follow, such as a plain wall or a full blur
        off = np.zeros((frames, 3))
    c, k = np.cos(off[:, 2]), np.abs(np.sin(off[:, 2]))
    zoom = max(1.0, 1.0 if lost else 1.004 * float(max(((c * w + k * h) / 2 / (box_w / 2 - np.abs(off[:, 0]))).max(),
                                                      ((k * w + c * h) / 2 / (box_h / 2 - np.abs(off[:, 1]))).max())))
    lens = LENS * max(info["width"], info["height"])
    degrees = [(math.degrees(math.atan(a / lens)), math.degrees(math.atan(-b / lens)), math.degrees(r)) for a, b, r in off]
    fov = lambda size: math.degrees(2 * math.atan(size / 2 / lens))                # noqa: E731
    pixels = out_height / h * zoom
    return Steady(seek, skip, (box_w, box_h, int(cx - box_w / 2), int(cy - box_h / 2)), zoom, degrees,
                  (fov(box_w), fov(box_h), fov(w / zoom), fov(h / zoom)),
                  shake(motion[shot], fps, out_height / h), shake(motion[shot][:, :3] - off, fps, pixels))
