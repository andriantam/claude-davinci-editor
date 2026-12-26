"""Draws every frame of one shot: clip, stabilising, relight, builds, text behind the person, camera with real motion blur, graphics."""
import hashlib, json, math, os, subprocess, sys
from pathlib import Path
import cv2
import numpy as np
from camera import Camera, out
from layers import BRAND, Type, Towers, Grow, Relight, Graphic

HERE = Path(__file__).resolve().parent
OVER = 1.25                      # the plate is this much larger than the frame, so punch-ins stay sharp
cv2.setNumThreads(2)


def cache_dir(tl): d = tl.dir / "work"; d.mkdir(exist_ok=True); return d


def lut(tl, m, grade):
    """HDR to ordinary colour, and the grade, as one cube. Uses the project's own colour code."""
    if not m.get("hdr") and not grade: return None
    root = HERE.parents[2]
    if str(root) not in sys.path: sys.path.insert(0, str(root))
    from resolve_tools import color
    name, fn = color.chain(m.get("hdr"), False, grade)
    return color.cube(name, cache_dir(tl), 33, fn)


def matte_tool(tl):
    exe = cache_dir(tl) / "matte"; src = HERE / "matte.swift"
    if not exe.exists() or exe.stat().st_mtime < src.stat().st_mtime:
        tmp = exe.with_suffix(f".{os.getpid()}"); subprocess.run(["swiftc", "-O", str(src), "-o", str(tmp)], check=True, capture_output=True); tmp.replace(exe)
    return exe


class Plate:
    """The clip's frames for one shot, scaled to the plate, read in order."""

    def __init__(self, tl, s, size, small=False):
        m = tl.media[s["clip"]]; self.m, self.size = m, size; W, H = size
        z, (fx, fy) = s.get("zoom", 1.0), s.get("focus", [.5, .5]); a = W / H
        w, h = (m["h"] * a, m["h"]) if m["w"] / m["h"] > a else (m["w"], m["w"] / a)
        w, h = w / z, h / z; x, y = min(max(fx * m["w"] - w / 2, 0), m["w"] - w), min(max(fy * m["h"] - h / 2, 0), m["h"] - h)
        self.upscale = W / w / OVER
        grade = {**tl.d.get("grade", {}), **m.get("grade", {}), **s.get("grade", {})}
        c = lut(tl, m, grade)
        self.a, self.fps = s["src"][0], m.get("fps") or 30
        if m.get("image"): self.fps, src = 1, ["-i", str(m["file"])]
        else: self.a = math.floor(self.a * self.fps) / self.fps; src = ["-ss", f"{max(self.a - .0005, 0):.4f}", "-i", str(m["file"])]
        matrix = {"bt2020nc": "bt2020", "bt709": "bt709"}.get(m.get("matrix"), "bt709")
        # Even numbers only: with hardware decoding, an odd crop swaps red and blue.
        vf = f"crop={int(w) // 2 * 2}:{int(h) // 2 * 2}:{int(x) // 2 * 2}:{int(y) // 2 * 2},scale={W}:{H}:flags={'area' if w > W else 'lanczos'}:in_color_matrix={matrix},format=" + ("gbrp10le" if m.get("hdr") else "gbrp")
        if c: vf += f",lut3d=file='{c}':interp=tetrahedral"
        self._open = lambda hard: subprocess.Popen(["ffmpeg", "-v", "error", *(["-hwaccel", "videotoolbox"] if hard else []), *src, "-an", "-sn", "-vf", vf, "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=W * H * 3)
        self.hard = sys.platform == "darwin" and not m.get("image"); self.p = self._open(self.hard)
        self.i, self.now, self.next = -1, None, None; self.flow = None

    def _read(self):
        W, H = self.size; b = self.p.stdout.read(W * H * 3)
        return np.frombuffer(b, np.uint8).reshape(H, W, 3) if len(b) == W * H * 3 else None

    def index(self, t): return 0.0 if self.m.get("image") else max((t - self.a) * self.fps, 0)

    def frame(self, t, smooth=False):
        f = self.index(t); i = int(f + 1e-3)
        if self.i < 0:
            self.now = self._read()
            if self.now is None and self.hard: self.p = self._open(False); self.now = self._read()   # the video chip was busy with other shots
            self.next = None if self.m.get("image") else self._read(); self.i = 0
        if self.now is None: raise RuntimeError(f"No picture in {self.m['file'].name} at {t:.2f}s")
        while self.i < i and self.next is not None: self.now, self.next, self.i, self.flow = self.next, self._read(), self.i + 1, None
        r = float(f - self.i)
        if smooth and self.next is not None and .08 < r < .92: return self._between(r)
        return self.next if self.next is not None and .5 <= r <= 1 else self.now

    def _between(self, r):
        """A real in-between frame from optical flow, for slow motion."""
        W, H = self.size; k = 4
        if self.flow is None:
            g = [cv2.cvtColor(cv2.resize(x, (W // k, H // k), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY) for x in (self.now, self.next)]
            d = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST); f = [d.calc(g[0], g[1], None), d.calc(g[1], g[0], None)]
            self.flow = [cv2.resize(cv2.GaussianBlur(x, (0, 0), 2), (W, H)) * k for x in f]
            self.X, self.Y = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
        a = cv2.remap(self.now, self.X - self.flow[0][..., 0] * r, self.Y - self.flow[0][..., 1] * r, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        b = cv2.remap(self.next, self.X - self.flow[1][..., 0] * (1 - r), self.Y - self.flow[1][..., 1] * (1 - r), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        return cv2.addWeighted(a, 1 - r, b, r, 0)

    def close(self): self.p.kill(); self.p.stdout.close(); self.p.wait()


class Matte:
    def __init__(self, tl, size):
        self.w, self.h = size[0] // 2, size[1] // 2; self.key, self.out = None, None
        self.p = subprocess.Popen([str(matte_tool(tl)), str(self.w), str(self.h), "accurate"], stdin=-1, stdout=-1, stderr=subprocess.DEVNULL)

    def get(self, im, key):
        if key != self.key:
            s = cv2.cvtColor(cv2.resize(im, (self.w, self.h), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2BGRA)
            self.p.stdin.write(s.tobytes()); self.p.stdin.flush()
            m = np.frombuffer(self.p.stdout.read(self.w * self.h), np.uint8).reshape(self.h, self.w).astype(np.float32)
            m = np.clip((m - 40) * 1.25, 0, 255).astype(np.uint8)           # firm edge: no see-through jacket
            self.out, self.key = cv2.resize(m, (im.shape[1], im.shape[0]), interpolation=cv2.INTER_LINEAR), key
        return self.out

    def close(self): self.p.stdin.close(); self.p.wait()


def track(tl, s, size, plane=None, person=False):
    """How the still parts of the scene move, frame by frame, as matrices from the first frame. Kept in work/."""
    m = tl.media[s["clip"]]
    if m.get("image"): return [np.eye(3)]
    key = hashlib.sha1(json.dumps([str(m["file"]), m["file"].stat().st_mtime, float(s["src"][0]), float(s["src"][-1]), s.get("zoom"), s.get("focus"), size, plane, 4]).encode()).hexdigest()[:14]
    f = cache_dir(tl) / f"track-{key}.npy"
    if f.exists(): return list(np.load(f))
    k = 540 / size[0]; w, h = 540, round(size[1] * k); P = Plate(tl, s, (w, h)); n = int(P.index(s["src"][-1])) + 2
    G = [np.eye(3)]; prev = P._read(); prev = None if prev is None else cv2.cvtColor(prev, cv2.COLOR_BGR2GRAY); lost = 0
    region = None
    if plane is not None:
        region = np.zeros((h, w), np.uint8); q = np.float32(plane) * [w, h]; c = q.mean(0); cv2.fillConvexPoly(region, np.int32((q - c) * 1.5 + c), 255)
    for _ in range(n):
        im = P._read()
        if im is None or prev is None: break
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY); mask = None if region is None else cv2.warpPerspective(region, G[-1], (w, h))
        p = cv2.goodFeaturesToTrack(prev, 500, .008, 7, mask=mask); M = None
        if p is not None and len(p) >= 12:
            q, ok, _ = cv2.calcOpticalFlowPyrLK(prev, g, p, None, winSize=(21, 21), maxLevel=4); b, ok2, _ = cv2.calcOpticalFlowPyrLK(g, prev, q, None, winSize=(21, 21), maxLevel=4)
            good = (ok[:, 0] == 1) & (ok2[:, 0] == 1) & (np.abs(b - p).max(2)[:, 0] < .7)
            if good.sum() >= 12:
                if plane is not None: M, _ = cv2.findHomography(p[good], q[good], cv2.RANSAC, 1.5)
                else:
                    A, _ = cv2.estimateAffinePartial2D(p[good], q[good], ransacReprojThreshold=1.5); M = None if A is None else np.vstack([A, [0, 0, 1]])
        if M is None: M = np.eye(3); lost += 1
        N = M @ G[-1]; G.append(N / N[2, 2]); prev = g
    P.close(); S = np.diag([k, k, 1.0]); G = [np.linalg.inv(S) @ g @ S for g in G]
    np.save(f, np.array(G))
    if lost > len(G) * .1: print(f"  note: tracking lost {lost} of {len(G)} frames in '{s['id']}'. Check anything pinned to it.", flush=True)
    return G


def at(G, f):
    f = min(max(f, 0), len(G) - 1); i = int(f); j = min(i + 1, len(G) - 1); return G[i] * (1 - f + i) + G[j] * (f - i)


def steady(G, amount, fps, size):
    """Smooth the measured camera path. Returns one correction per clip frame, and the zoom that hides the edges."""
    W, H = size; p = np.array([[math.log(max(math.hypot(g[0, 0], g[1, 0]), 1e-6)), math.atan2(g[1, 0], g[0, 0]), *(g @ [W / 2, H / 2, 1])[:2]] for g in G])
    if len(p) < 5: return [np.eye(3)] * len(G), 1.0
    sig = .55 * fps; r = int(sig * 3); x = np.arange(-r, r + 1); w = np.exp(-x ** 2 / 2 / sig ** 2); w /= w.sum()
    q = np.array([np.convolve(np.r_[2 * c[0] - c[r:0:-1] if len(c) > r else np.full(r, c[0]), c, 2 * c[-1] - c[-2:-r - 2:-1] if len(c) > r + 1 else np.full(r, c[-1])], w, "valid")[:len(c)] for c in p.T]).T
    d = (q - p) * amount; lim = np.array([.06, .05, W * .06, H * .05]); d = lim * np.tanh(d / lim); C = []
    for (lz, a, dx, dy), base in zip(d, p):
        k, c, n = math.exp(lz), math.cos(a), math.sin(a); cx, cy = base[2], base[3]
        C.append(np.array([[k * c, -k * n, cx + dx - k * (c * cx - n * cy)], [k * n, k * c, cy + dy - k * (n * cx + c * cy)], [0, 0, 1.0]]))
    box = np.float64([[[0, 0], [W, 0], [W, H], [0, H]]]); z = 1.0
    for c in C:
        t = cv2.perspectiveTransform(box, c)[0]; z = max(z, 1 + 2 * max(t[0, 0], t[3, 0], W - t[1, 0], W - t[2, 0], 0) / W, 1 + 2 * max(t[0, 1], t[1, 1], H - t[2, 1], H - t[3, 1], 0) / H)
    return C, min(z, 1.14)


class Shot:
    def __init__(self, tl, i, scale=1.0, overlay=True):
        self.tl, self.i, self.s = tl, i, tl.shots[i]; s = self.s
        self.W, self.H = int(tl.w * scale) // 2 * 2, int(tl.h * scale) // 2 * 2; self.scale = scale
        self.size = (int(self.W * OVER) // 2 * 2, int(self.H * OVER) // 2 * 2); self.k = self.W / 1080
        b = self.brand = {**BRAND, **tl.d.get("brand", {})}
        self.cam = Camera(tl, i); self.cam.W, self.cam.H = self.W, self.H
        self.plate = Plate(tl, s, self.size); sd = s["src"]
        self.smooth = s.get("smooth", not s.get("sync")) and not tl.media[s["clip"]].get("image")
        T = [Type(tl, e, b, self.k) for e in captions(tl) + tl.d.get("text", [])]
        near = lambda x: x.t0 < s["end"] and x.t1 > s["start"]
        self.scene = [x for x in T if x.scene and x.shot is s]; self.screen = [x for x in T if not x.scene and near(x)] if overlay else []
        G = [e for e in tl.d.get("graphics", [])]
        self.build = [dict(towers=Towers, grow=Grow)[e["type"]](tl, e, self.size, b) for e in G if e["type"] in ("towers", "grow") and self._mine(e)]
        self.info = [g for g in (Graphic(tl, e, b, self.k) for e in G if e["type"] not in ("towers", "grow")) if (g.shot is s if g.scene else near(g))] if overlay else []
        self.light = Relight(tl, s["relight"], self.size) if s.get("relight") else None
        still = tl.media[s["clip"]].get("image"); st = s.get("stabilize", tl.d.get("stabilize", 0)); pinned = self.scene or self.build or self.light or any(g.scene for g in self.info)
        self.G = track(tl, s, self.size) if (st or pinned) and not still else [np.eye(3)]
        self.C, self.cz = steady(self.G, st, self.plate.fps, self.size) if st and not still else (None, 1.0)
        self.planes = {}
        for x in [*self.scene, *self.build]:
            q = x.e.get("quad") if isinstance(x, Type) else x.e.get("ground")
            if q and not still and x.e.get("track", "plane") == "plane": self.planes[id(x)] = track(tl, s, self.size, q)
        self.matte = Matte(tl, self.size) if any(x.st.get("behind") for x in self.scene) else None
        self.before = None
        if s["transition"]["type"] in ("slide", "match") and i and overlay:
            p = Shot(tl, i - 1, scale, overlay=False); q = tl.shots[i - 1]; self.before = p.frame(q["n1"] - 1, blur=False); p.close()

    def _mine(self, e): return (e["shot"] == self.s["id"]) if "shot" in e else self.tl.shot_at(self.tl.T(e["at"]) + .01) is self.s

    def clip_index(self, t): j = min(max(round(t * self.tl.fps) - self.s["n0"], 0), len(self.s["src"]) - 1); return self.plate.index(self.s["src"][j])

    def warp_for(self, x, f):
        G = self.planes.get(id(x), self.G); a = at(G, self.clip_index(getattr(x, "t0", self.s["start"]))) if "ref" not in x.e else at(G, self.clip_index(self.tl.T(x.e["ref"])))
        return at(G, f) @ np.linalg.inv(a)

    def frame(self, n, blur=True):
        s, tl, t = self.s, self.tl, n / self.tl.fps; src = s["src"][min(n - s["n0"], len(s["src"]) - 1)]
        im = self.plate.frame(src, self.smooth); f = self.plate.index(src); lum = 1.0; raw = im
        if self.light: im = self.light.apply(im, t, at(self.G, f)); lum = 1 - .8 * self.light.amount(t) * (self.light.to == "night")
        live = [x for x in self.scene if x.live(t)]; on = [b for b in self.build if t > b.t0]
        if live or on:
            im = im.copy()
            for b in on: b.draw(im, t, self.warp_for(b, f), lum)
            mask = self.matte.get(raw, round(f * 2)) if self.matte and any(x.st.get("behind") for x in live) else None
            for x in live: x.draw(im, t, self.size, self.warp_for(x, f), mask if x.st.get("behind") else None)
        C = np.eye(3) if self.C is None else at(self.C, f) ; Z = np.eye(3)
        if self.cz > 1: Z = np.array([[self.cz, 0, self.size[0] / 2 * (1 - self.cz)], [0, self.cz, self.size[1] / 2 * (1 - self.cz)], [0, 0, 1]])
        M = lambda u: self.cam.matrix(u, OVER) @ Z @ C
        o = self._shoot(im, M, t, blur)
        g = self.cam.flash(t)
        if g > .02:                                                       # exposure flash with roll-off, not a white card
            v = (np.arange(256) / 255) ** 2.2 * 2 ** (g * 1.9); v = np.clip(1 - np.exp(-v * 1.35) if g > .5 else v, 0, 1) if g > .5 else np.clip(v, 0, 1)
            o = cv2.LUT(o, (np.clip(np.maximum(v, (np.arange(256) / 255) ** 2.2), 0, 1) ** (1 / 2.2) * 255).astype(np.uint8))
        if self.before is not None: o = self._over(o, t)
        plate2px = M(t) @ np.linalg.inv(np.eye(3)); S = np.diag([self.size[0], self.size[1], 1.0])
        for x in self.info:
            if x.live(t): x.draw(o, t, plate2px @ (self.warp_for(x, f) if x.scene else np.eye(3)) @ S)
        for x in self.screen:
            if x.live(t): x.draw(o, t, (self.W, self.H))
        return o

    def _shoot(self, im, M, t, blur):
        W, H = self.W, self.H; sh = .62 / min(self.tl.fps, 60)             # a little more than a 180 degree shutter
        c = np.float64([[[0, 0], [self.size[0], 0], [self.size[0], self.size[1]], [0, self.size[1]], [self.size[0] / 2, self.size[1] / 2]]])
        d = np.abs(cv2.perspectiveTransform(c, M(t + sh / 2)) - cv2.perspectiveTransform(c, M(t - sh / 2))).max() if blur else 0
        n = 1 if d < 1.6 * self.k else int(np.clip(d / (7 * self.k), 3, 22)); half = d > 46 * self.k; q = 2 if half else 1
        S = np.diag([1 / q, 1 / q, 1.0]); acc = None
        for j in range(n):
            u = t + (0 if n == 1 else (j / (n - 1) - .5) * sh)
            a = cv2.warpAffine(im, (S @ M(u))[:2], (W // q, H // q), flags=cv2.INTER_LINEAR if n > 1 else cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT_101)
            if n == 1: return a
            acc = a.astype(np.float32) if acc is None else cv2.accumulate(a, acc)
        a = (acc / n).astype(np.uint8); return cv2.resize(a, (W, H), interpolation=cv2.INTER_LINEAR) if half else a

    def _over(self, o, t):
        tr = self.s["transition"]; u = t - self.s["start"]; W = self.W
        if tr["type"] == "match":
            p = min(u / tr.get("enter", .45), 1); return o if p >= 1 else cv2.addWeighted(o, p, self.before, 1 - p, 0)
        p = out(u / tr.get("enter", .42), 6)
        if p >= 1: return o
        x = int(W * (1 - p)); v = int(max(W * (out(u / .42 + .02, 6) - p), 0)) | 1; r = np.empty_like(o)
        r[:, :x] = self.before[:, :x]; b = cv2.blur(o, (min(v, 121), 1)) if v > 2 else o; r[:, x:] = b[:, :W - x]
        e = min(int(36 * self.k), x)
        if e: r[:, x - e:x] = (r[:, x - e:x] * np.linspace(1, .55, e)[None, :, None]).astype(np.uint8)
        return r

    def close(self):
        self.plate.close()
        if self.matte: self.matte.close()


def captions(tl):
    """Short captions made from the spoken words, a few words at a time, skipping what big titles already say."""
    r = []
    for c in tl.d.get("captions", []):
        v = tl.voice.get(c["voice"])
        if not v: raise ValueError(f"captions: no voice line '{c['voice']}'")
        a, b = tl.T(c.get("from", v["start"])), tl.T(c.get("to", v["end"])); fix = c.get("fix", {}); g = []
        W = [w for w in v["words"] if a - .02 <= w[1] < b - .01]
        for i, w in enumerate(W):
            g.append(w); last = i + 1 == len(W)
            long = sum(len(x[0]) + 1 for x in g) + (len(W[i + 1][0]) if not last else 0) > c.get("chars", 20)
            if last or len(g) >= c.get("max", 3) or long or w[0][-1:] in ".,?!" or W[i + 1][1] - w[2] > .35:
                t = " ".join(x[0] for x in g).strip(" .,;"); t = fix.get(t, t); e = b if last else W[i + 1][1]
                r.append({"text": t, "at": g[0][1], "until": min(e, w[2] + .6), "style": c.get("style", "caption"), "y": c.get("y", .66), "fade_out": .05}); g = []
    return r


def render_shot(args):
    path, i, scale, fps, dest = args
    from timeline import Timeline
    tl = Timeline(path); s = tl.shots[i]; step = max(1, round(tl.fps / fps)); sh = Shot(tl, i, scale)
    enc = ["-c:v", "libx264", "-preset", "medium" if scale == 1 else "veryfast", "-crf", "15" if scale == 1 else "22", "-profile:v", "high", "-g", str(fps), "-pix_fmt", "yuv420p"]
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{sh.W}x{sh.H}", "-r", str(tl.fps / step), "-i", "-",
                          "-vf", "scale=out_color_matrix=bt709:out_range=tv", *enc, "-threads", "3", "-video_track_timescale", "60000",
                          "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", str(dest) + ".part.mp4"], stdin=subprocess.PIPE)
    first = -(-s["n0"] // step) * step
    for n in range(first, s["n1"], step): p.stdin.write(sh.frame(n).tobytes())
    p.stdin.close(); sh.close()
    if p.wait(): raise RuntimeError(f"encoding '{s['id']}' failed")
    os.replace(str(dest) + ".part.mp4", dest); return s["id"], sh.plate.upscale
