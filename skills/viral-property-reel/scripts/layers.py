"""What is drawn on the picture: type, builds, relighting and infographics."""
import math, glob, os
from functools import lru_cache
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from camera import out, back, inout

BRAND = dict(accent="#19B5E8", accent2="#0A3F9E", alert="#E3211C", white="#FFFFFF", ink="#0C1116",
             alert2="#8E0F0A", display="DIN Condensed Bold", sans="HelveticaNeue#1", serif="AppleGaramond-BoldItalic", bold="Montserrat-BoldItalic", light="Montserrat-MediumItalic", plain="Montserrat-SemiBold")
FONT_DIRS = ["~/Library/Fonts", "/Library/Fonts", "/System/Library/Fonts", "/System/Library/Fonts/Supplemental", "~/.fonts", "/usr/share/fonts"]
# style: font role, size at 1080 wide, colours, letter spacing (share of size), reveal
STYLES = {
    "hero":    dict(font="display", size=250, color="white", tracking=-.005, reveal="cascade", shadow=.55),
    "accent":  dict(font="bold", size=150, color="accent", color2="accent2", tracking=-.045, reveal="cascade", depth=5, shadow=.5),
    "alert":   dict(font="bold", size=150, color="alert", tracking=-.045, reveal="cascade", depth=5, shadow=.5),
    "light":   dict(font="light", size=96, color="white", tracking=-.045, reveal="fade", shadow=.55),
    "bold":    dict(font="bold", size=110, color="white", tracking=-.045, reveal="fade", shadow=.55),
    "caption": dict(font="bold", size=60, color="white", tracking=-.03, reveal="fade", shadow=.9, fade=.07),
    "number":  dict(font="display", size=330, color="white", tracking=-.01, reveal="count", shadow=.55),
    "note":    dict(font="plain", size=26, color="white", tracking=.01, reveal="fade", shadow=.7),
}


@lru_cache(None)
def font_file(name):
    name = name.split("#")[0]          # "Name#8" is the ninth face in a font collection
    if os.path.isfile(os.path.expanduser(name)): return os.path.expanduser(name)
    for d in FONT_DIRS:
        for f in glob.glob(os.path.join(os.path.expanduser(d), "**", "*.*"), recursive=True):
            if Path(f).stem.lower() == name.lower() and f.lower().endswith((".ttf", ".otf", ".ttc")): return f
    raise ValueError(f"Font not found: {name}")


@lru_cache(64)
def font(name, size): return ImageFont.truetype(font_file(name), max(4, int(round(size))), index=int(name.split("#")[1]) if "#" in name else 0)
def rgb(c): c = c.lstrip("#"); return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
def bgr(c): return rgb(c)[::-1]


def blend(dst, patch, H, mask=None, opacity=1.0):
    """Lay a premultiplied BGRA patch on dst through a 3x3 matrix. mask (0-255, dst sized) hides it where the person is."""
    h, w = patch.shape[:2]
    c = cv2.perspectiveTransform(np.float32([[[0, 0], [w, 0], [w, h], [0, h]]]), H.astype(np.float64))[0]
    x0, y0 = np.floor(c.min(0)).astype(int) - 1; x1, y1 = np.ceil(c.max(0)).astype(int) + 1
    x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, dst.shape[1]), min(y1, dst.shape[0])
    if x1 <= x0 or y1 <= y0 or opacity <= .003: return
    S = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1.0]]) @ H
    p = cv2.warpPerspective(patch, S, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR).astype(np.float32)
    if opacity < 1: p *= opacity
    if mask is not None: p *= (1 - mask[y0:y1, x0:x1].astype(np.float32) / 255)[..., None]
    roi = dst[y0:y1, x0:x1]
    roi[:] = np.clip(roi * (1 - p[..., 3:] / 255) + p[..., :3] + .5, 0, 255).astype(np.uint8)


class Type:
    """One piece of text. Letters are kept apart so they can arrive one by one."""

    def __init__(self, tl, e, brand, k):
        st = {**STYLES[e.get("style", "bold")], **e}
        self.e, self.st, self.k = e, st, k * st.get("fine", 1)          # fine: drawn larger than needed, so curves and spacing stay exact
        self.t0 = tl.T(e["at"])
        sh = next((s for s in tl.shots if s["id"] == e["shot"]), None) if "shot" in e else tl.shot_at(self.t0 + .01)
        self.shot = sh
        self.t1 = tl.T(e["until"]) if "until" in e else sh["end"]
        self.name = brand.get(st["font"], st["font"])
        self.c1 = brand.get(st["color"], st["color"]); self.c2 = brand.get(st.get("color2"), st.get("color2")) or self.c1
        self.scene = e.get("space") == "scene" or bool(e.get("behind")) or ("quad" in e and e.get("space") != "screen")
        self.text = str(e["text"])
        self.cache = {}
        self.step = st.get("stagger", min(.04, .45 / max(len(self.text), 1)))
        if st["reveal"] == "count":
            d = "".join(ch for ch in self.text if ch.isdigit() or ch == ".")
            self.value = float(d or 0); self.dec = len(d.split(".")[1]) if "." in d else 0
            i = [j for j, ch in enumerate(self.text) if ch.isdigit()]
            self.pre, self.post = (self.text[:i[0]], self.text[i[-1] + 1:]) if i else ("", "")
        self._layout(self.text)

    def _layout(self, text):
        st, z = self.st, self.st["size"] * self.k
        f = font(self.name, z); tr = st["tracking"] * z
        xs = [f.getlength(text[:i + 1]) - f.getlength(text[i]) + tr * i for i in range(len(text))]      # keeps the font's own kerning
        asc, desc = f.getmetrics()
        self.pad = pad = int(z * .35 + 14 * self.k)
        self.pw, self.ph = int(f.getlength(text) + tr * len(text)) + 2 * pad, asc + desc + 2 * pad
        box = f.getbbox(text or "x"); self.mid = pad + (box[1] + box[3]) / 2     # optical middle of the line
        self.letters = []
        for ch, x in zip(text, xs):
            if ch == " ": self.letters.append(None); continue
            im = Image.new("L", (int(f.getlength(ch) + z * .7) + 4, self.ph), 0)
            o = int(z * .3)
            ImageDraw.Draw(im).text((o, pad), ch, font=f, fill=255)
            self.letters.append((np.asarray(im), int(round(pad + x - o))))
        g = np.linspace(0, 1, self.ph)[:, None]; top, bot = (box[1] + pad) / self.ph, (box[3] + pad) / self.ph
        g = np.clip((g - top) / max(bot - top, .01), 0, 1)
        self.grad = (np.array(bgr(self.c1), np.float32) * (1 - g) + np.array(bgr(self.c2), np.float32) * g)[:, None, :]

    def patch(self, t):
        st, u = self.st, t - self.t0
        rv, n, fade = st["reveal"], len(self.letters), st.get("fade", .16)
        if rv == "count":
            d = st.get("dur", .9); v = self.value * out(u / d, 5)
            s = f"{self.pre}{v:,.{self.dec}f}{self.post}" if self.value >= 1000 and "," in self.text else f"{self.pre}{v:.{self.dec}f}{self.post}"
            s = self.text if u >= d else s
            if s != getattr(self, "shown", self.text): self._layout(s); self.cache.clear()
            self.shown = s
        full = rv not in ("cascade", "soft") or u > n * self.step + fade
        key = "full" if full else None
        if key and key in self.cache: return self.cache[key]
        A = np.zeros((self.ph, self.pw), np.float32)
        for i, L in enumerate(self.letters):
            if L is None: continue
            a = 1.0 if full else min(max((u - i * self.step) / fade, 0), 1)
            if a <= 0: continue
            m, x = L; soft = rv == "soft"; dx = 0 if full else int((1 - out(a, 4)) * st["size"] * self.k * (-.16 if soft else .28))     # each letter glides in
            if a < 1 and soft: m = cv2.GaussianBlur(m, (0, 0), max(.01, (1 - out(a, 3)) * st["size"] * self.k * .09)); a = out(a, 3)       # out of focus, then sharp
            elif a < 1: m = cv2.blur(m, (max(1, int((1 - a) * 26 * self.k)), 1))
            x += dx; x0, x1 = max(x, 0), min(x + m.shape[1], self.pw)
            if x1 > x0: A[:, x0:x1] = np.maximum(A[:, x0:x1], m[:, x0 - x:x1 - x] * a)
        out4 = np.zeros((self.ph, self.pw, 4), np.float32)
        z = st["size"] * self.k
        if st.get("shadow"):
            q = max(3, int(z * st.get("shadow_soft", .06))) | 1; o = z * (.035 if "shadow_soft" not in st else .012)
            s = cv2.GaussianBlur(cv2.warpAffine(A, np.float32([[1, 0, o], [0, 1, o]]), (self.pw, self.ph)), (0, 0), q)
            out4[..., 3] = s * st["shadow"]
        for j in range(int(st.get("depth", 0) * self.k * z / (150 * self.k)), 0, -1):          # extruded side, darker than the face
            a = cv2.warpAffine(A, np.float32([[1, 0, j * .7], [0, 1, j]]), (self.pw, self.ph))[..., None] / 255
            out4[..., :3] = out4[..., :3] * (1 - a) + self.grad * .38 * a; out4[..., 3:] = out4[..., 3:] * (1 - a) + 255 * a
        a = A[..., None] / 255
        out4[..., :3] = out4[..., :3] * (1 - a) + self.grad * a; out4[..., 3:] = out4[..., 3:] * (1 - a) + 255 * a
        r = np.clip(out4, 0, 255).astype(np.uint8)
        if key: self.cache[key] = r
        return r

    def live(self, t): return self.t0 <= t < self.t1

    def draw(self, dst, t, size, warp=None, mask=None):
        """size: the frame in dst pixels. warp: moves the text with the tracked scene."""
        st, u, v = self.st, t - self.t0, self.t1 - t
        W, H = size; q = W / (1080 * self.k)          # the plate is larger than the canvas
        p = self.patch(t); rv = st["reveal"]
        op, sc, dy = 1.0, 1.0, 0.0
        if rv in ("fade", "count"): op = min(1, u / st.get("fade", .16) + .15)
        if rv == "slam": a = min(u / .16, 1); op = a; sc = 1 + .55 * (1 - out(a, 4)) + (.03 * math.sin(u * 40) * math.exp(-u * 9))
        if rv == "rise": a = out(u / .4, 6); op = min(1, u / .12); dy = (1 - a) * st["size"] * .8
        if rv == "flicker": op = 1.0 if u > .22 else (.35 if int(u * 30) % 3 == 1 else 1.0)    # a sign switching on
        o = st.get("out", "fade")
        if o == "fade": op *= min(1, v / st.get("fade_out", .12))
        if "quad" in st:
            Q = np.float32(st["quad"]) * [W, H]; mid = Q.mean(0); Q = mid + (Q - mid) * sc + [0, dy * self.k * q]
            m = self.pad; src = np.float32([[m, m], [self.pw - m, m], [self.pw - m, self.ph - m], [m, self.ph - m]])
            M = cv2.getPerspectiveTransform(src, Q.astype(np.float32))
        else:
            x, y = st.get("x", .5) * W, (st.get("y", .5) * H) + dy * self.k * q
            al = {"l": self.pad, "c": self.pw / 2, "r": self.pw - self.pad}[st.get("align", "c")]
            a = math.radians(-st.get("tilt", 0)); c, n = math.cos(a) * sc * q, math.sin(a) * sc * q
            M = np.array([[c, -n, x - c * al + n * self.mid], [n, c, y - n * al - c * self.mid], [0, 0, 1.0]])
        if warp is not None: M = warp @ M
        blend(dst, p, M, mask, op)


# ---------------------------------------------------------------- property builds

def facade(w, h, floors, bays, tone, seed):
    """A plain modern facade: slabs, balconies, glazing. Not a likeness of any real building."""
    r = np.random.default_rng(seed); im = np.zeros((h, w, 3), np.uint8); im[:] = np.array(bgr(tone)) * .92
    fh, bw = h / floors, w / bays
    for f in range(floors):
        y = int(f * fh)
        for b in range(bays):
            x = int(b * bw); g = r.uniform(.55, 1.0)
            glass = np.array([150, 118, 84]) * g + (np.array([40, 60, 80]) if r.random() < .12 else 0)
            cv2.rectangle(im, (x + max(1, int(bw * .10)), y + max(1, int(fh * .26))), (int(x + bw * .90), int(y + fh * .92)), tuple(map(float, glass)), -1, cv2.LINE_AA)
        cv2.rectangle(im, (0, y), (w, y + max(1, int(fh * .13))), tuple(float(c) for c in np.minimum(np.array(bgr(tone)) * 1.08, 255)), -1)
    for b in range(0, bays + 1, 3):
        cv2.line(im, (int(b * bw), 0), (int(b * bw), h), tuple(float(c) for c in np.array(bgr(tone)) * .8), max(1, int(bw * .16)))
    return im


class Towers:
    """Buildings that rise out of a marked rectangle of ground, in the picture's own perspective."""

    def __init__(self, tl, e, size, brand):
        self.e, (self.W, self.H) = e, size
        self.t0, self.dur, self.gap = tl.T(e["at"]), e.get("dur", .9), e.get("stagger", .16)
        self.accent = bgr(brand["accent"])
        gw, gd = e["ground_m"]
        img = np.float64(e["ground"]) * [self.W, self.H]               # near-left, near-right, far-right, far-left
        obj = np.float64([[0, 0, 0], [gw, 0, 0], [gw, gd, 0], [0, gd, 0]])
        f = self.H / 2 / math.tan(math.radians(e.get("fov", 50)) / 2)
        self.K = np.array([[f, 0, self.W / 2], [0, f, self.H / 2], [0, 0, 1.0]])
        ok, self.rv, self.tv = cv2.solvePnP(obj, img, self.K, None, flags=cv2.SOLVEPNP_ITERATIVE)
        R = cv2.Rodrigues(self.rv)[0]; self.eye = (-R.T @ self.tv).ravel()
        err = np.abs(cv2.projectPoints(obj, self.rv, self.tv, self.K, None)[0][:, 0] - img).max()
        self.fit_error = err / self.W
        self.haze, self.air = e.get("haze", .22), None
        self.up = 1.0 if self.eye[2] > 0 else -1.0
        s = np.array(e.get("sun", [-.8, .5]), float); self.sun = s
        self.b = []
        for i, b in enumerate(e["buildings"]):
            fl, w, d = b.get("floors", 30), b["w"], b["d"]; h = b.get("h", fl * 3.4)
            tx = lambda span, j: facade(max(24, int(span * 9)), max(40, int(h * 5)), fl, max(2, int(span / 3.4)), b.get("tone", "#E6DFD2"), i * 7 + j)
            self.b.append(dict(x=b["x"], y=b["y"], w=w, d=d, h=h, tex=[tx(w, 0), tx(d, 1), tx(w, 2), tx(d, 3)], tone=np.array(bgr(b.get("tone", "#E6DFD2")), float)))
        self.order = sorted(range(len(self.b)), key=lambda i: -math.hypot(self.b[i]["x"] + self.b[i]["w"] / 2 - self.eye[0], self.b[i]["y"] + self.b[i]["d"] / 2 - self.eye[1]))

    def pts(self, P, G):
        q = cv2.projectPoints(np.float64(P) * [1, 1, self.up], self.rv, self.tv, self.K, None)[0]
        return cv2.perspectiveTransform(q, G)[:, 0]

    def draw(self, dst, t, G, light=1.0):
        prog = [min(max((t - self.t0 - i * self.gap) / self.dur, 0), 1) for i in range(len(self.b))]
        if max(prog) <= 0: return
        if self.air is None: self.air = cv2.resize(dst[:self.H // 2], (1, 1), interpolation=cv2.INTER_AREA)[0, 0].astype(np.float32) * 1.05
        sh = np.zeros(dst.shape[:2], np.uint8)                          # shadows first, together, so they never double up
        for b, p in zip(self.b, prog):
            if p <= 0: continue
            h = b["h"] * back(p); base = [(b["x"], b["y"]), (b["x"] + b["w"], b["y"]), (b["x"] + b["w"], b["y"] + b["d"]), (b["x"], b["y"] + b["d"])]
            far = [(x + self.sun[0] * h, y + self.sun[1] * h) for x, y in base]
            q = self.pts([(x, y, 0) for x, y in base + far], G)
            cv2.fillConvexPoly(sh, cv2.convexHull(q.astype(np.float32)).astype(np.int32), 255, cv2.LINE_AA)
        x, y, w, h = cv2.boundingRect(sh)
        if w and h:
            P = 12; x0, y0, x1, y1 = max(0, x - P), max(0, y - P), min(dst.shape[1], x + w + P), min(dst.shape[0], y + h + P)
            m = cv2.GaussianBlur(sh[y0:y1, x0:x1], (0, 0), self.W / 420).astype(np.float32)[..., None] / 255
            dst[y0:y1, x0:x1] = (dst[y0:y1, x0:x1] * (1 - .52 * m * np.float32([.86, 1, 1.04]))).clip(0, 255).astype(np.uint8)
        for i in self.order:
            p = prog[i]
            if p > 0: self._one(dst, self.b[i], p, G, light)

    def _one(self, dst, b, p, G, light):
        x, y, w, d = b["x"], b["y"], b["w"], b["d"]; h = max(b["h"] * back(p), .5); H = b["h"]
        c = [(x, y), (x + w, y), (x + w, y + d), (x, y + d)]
        if p < .98:                                                    # the finished outline shows first, the building fills it
            q = self.pts([(*a, 0) for a in c] + [(*a, H) for a in c], G); L = dst.copy()
            for j in range(4):
                for a, z in ((j, (j + 1) % 4), (j + 4, (j + 1) % 4 + 4), (j, j + 4)):
                    cv2.line(L, tuple(int(v) for v in q[a]), tuple(int(v) for v in q[z]), self.accent, max(1, int(self.W / 500)), cv2.LINE_AA)
            cv2.addWeighted(L, .75 * (1 - p), dst, 1 - .75 * (1 - p), 0, dst)
        nrm = [(0, -1), (1, 0), (0, 1), (-1, 0)]
        for j in range(4):
            a, z = c[j], c[(j + 1) % 4]; mx, my = (a[0] + z[0]) / 2, (a[1] + z[1]) / 2
            if nrm[j][0] * (self.eye[0] - mx) + nrm[j][1] * (self.eye[1] - my) <= 0: continue
            q = self.pts([(*a, h), (*z, h), (*z, 0), (*a, 0)], G).astype(np.float32)
            T = b["tex"][j]; th, tw = T.shape[:2]; keep = min(1.0, h / H)
            top = th * (1 - keep)                                      # floors stack up from the ground
            lit = max(0.0, -(nrm[j][0] * self.sun[0] + nrm[j][1] * self.sun[1])) / (np.hypot(*self.sun) + 1e-6)
            F = np.clip(T * (.50 + .5 * lit) * light * (1 - self.haze) + self.air * self.haze, 0, 255).astype(np.uint8)
            M = cv2.getPerspectiveTransform(np.float32([[0, top], [tw, top], [tw, th], [0, th]]), q)
            F = np.dstack([F, np.full((th, tw), 255, np.uint8)]); F[:int(top)] = 0
            blend(dst, cv2.GaussianBlur(F, (5, 5), 0), M)
        if self.eye[2] * self.up > h:                                       # seen from above: draw the roof
            q = self.pts([(*a, h) for a in c], G)
            cv2.fillConvexPoly(dst, q.astype(np.int32), tuple(float(v) for v in np.clip(b["tone"] * .86 * light * (1 - self.haze) + self.air * self.haze, 0, 255)), cv2.LINE_AA)
        if .02 < p < .9:                                               # dust where it breaks the ground
            q = self.pts([(*a, 0) for a in c], G); m = q.mean(0); r = np.ptp(q[:, 0]) * (.55 + .6 * p) + 4
            x0, y0, x1, y1 = [int(v) for v in (max(m[0] - r * 1.4, 0), max(m[1] - r * .7, 0), min(m[0] + r * 1.4, dst.shape[1]), min(m[1] + r * .5, dst.shape[0]))]
            if x1 > x0 + 2 and y1 > y0 + 2:
                X, Y = np.meshgrid(np.arange(x0, x1) - m[0], np.arange(y0, y1) - m[1])
                a = np.exp(-((X / r) ** 2 * 2.2 + (Y / (r * .34)) ** 2 * 2.2)).astype(np.float32)[..., None] * .55 * math.sin(math.pi * p)
                dst[y0:y1, x0:x1] = (dst[y0:y1, x0:x1] * (1 - a) + np.float32([168, 188, 206]) * light * a).astype(np.uint8)


class Grow:
    """A finished picture of the same view (architect's render or later photo) that grows out of the plate, block by block."""

    def __init__(self, tl, e, size, _):
        self.e = e; self.t0, self.dur = tl.T(e["at"]), e.get("dur", 1.4); W, H = size
        im = cv2.imread(str(tl.file(e["image"])), cv2.IMREAD_UNCHANGED)
        if im is None: raise ValueError(f"Cannot open {e['image']}")
        q = np.float32(np.multiply(e.get("quad", [[0, 0], [1, 0], [1, 1], [0, 1]]), [W, H]))
        im = im if im.shape[2] == 4 else np.dstack([im, np.full(im.shape[:2], 255, np.uint8)])
        h, w = im.shape[:2]; M = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), q)
        self.im = cv2.warpPerspective(im, M, (W, H), flags=cv2.INTER_AREA); r = np.random.default_rng(e.get("seed", 3))
        cut = np.sort(r.choice(np.arange(1, W), e.get("blocks", 16), replace=False)); self.delay = np.zeros(W, np.float32)
        for a, b in zip([0, *cut], [*cut, W]): self.delay[a:b] = r.uniform(0, .45)
        ys = np.where(self.im[..., 3].max(1) > 8)[0]; self.y0, self.y1 = (ys[0], ys[-1]) if len(ys) else (0, H)

    def draw(self, dst, t, G, light=1.0):
        u = (t - self.t0) / self.dur
        if u <= 0: return
        H, W = dst.shape[:2]; p = np.clip((u - self.delay) / .55, 0, 1); p = 1 - (1 - p) ** 3
        edge = self.y1 - (self.y1 - self.y0) * p[None] * 1.02
        m = np.clip((np.arange(H, dtype=np.float32)[:, None] - edge) / 8 + .5, 0, 1) if u < 1 else 1.0
        a = (self.im[..., 3] / 255 * m).astype(np.float32)[..., None]
        blend(dst, np.dstack([self.im[..., :3] * a * light, a * 255]).astype(np.uint8), G)


# ---------------------------------------------------------------- time of day

class Relight:
    """Day to golden hour to night, on one shot. Real night footage of the same view always beats this."""

    def __init__(self, tl, e, size):
        self.t0, self.dur, self.to = tl.T(e["at"]), e.get("dur", 1.1), e.get("to", "night")
        self.horizon, self.inside, self.city, self.lamps = e.get("horizon", .45), e.get("interior", False), e.get("city", False), e.get("lights", [])
        W, H = size; r = np.random.default_rng(5)
        n = np.zeros((H, W), np.float32); m = int(W * H / 170); n[r.integers(0, H, m), r.integers(0, W, m)] = r.uniform(.1, 1, m) ** 2
        patchy = cv2.resize(r.uniform(0, 1, (24, 14)).astype(np.float32), (W, H), interpolation=cv2.INTER_CUBIC)     # streets and dark areas, not an even sprinkle
        n *= np.clip((patchy - .35) * 2.6, 0, 1.4); self.dots = cv2.GaussianBlur(n, (0, 0), 1.0) * 5 + cv2.GaussianBlur(cv2.dilate(np.where(n > .7, n, 0), np.ones((3, 3))), (0, 0), 1.6)

    def amount(self, t): return inout((t - self.t0) / self.dur)

    def apply(self, im, t, G):
        p = self.amount(t)
        if p <= .001: return im
        H, W = im.shape[:2]; lin = (im.astype(np.float32) / 255) ** 2.2
        gold = lin * np.float32([.42, .78, 1.12]); gold = gold * (1 + .25 * gold) + np.float32([.003, .010, .022])
        if self.to == "golden": o = lin * (1 - p) + gold * p; return (np.clip(o, 0, 1) ** (1 / 2.2) * 255).astype(np.uint8)
        s = cv2.resize(im, (W // 4, H // 4), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
        Y = s @ np.float32([.07, .72, .21]); yy = np.linspace(0, 1, H // 4, dtype=np.float32)[:, None]
        tex = cv2.blur(np.abs(Y - cv2.blur(Y, (9, 9))), (15, 15))
        sky = np.clip((Y - .36) / .2, 0, 1) * np.clip((self.horizon + .06 - yy) / .08, 0, 1) * np.clip(1.5 - tex * 22, 0, 1) * (0 if self.inside else 1)
        sky = cv2.resize(cv2.GaussianBlur(sky, (0, 0), 4), (W, H))[..., None]
        yh = np.clip(np.linspace(0, 1, H, dtype=np.float32) / max(self.horizon, .05), 0, 1)[:, None, None]
        nsky = np.float32([.060, .020, .008]) * (1 - yh) + np.float32([.175, .085, .060]) * yh; nsky = nsky * (.55 + .9 * lin.mean(2, keepdims=True))
        L = lin @ np.float32([.07, .72, .21])
        ground = lin * np.float32([.15, .088, .062])
        glow = np.zeros_like(L)                                         # sunlit surfaces must not glow at night: only lamps and windows do
        if self.inside:                                                 # daylight outside the window turns to dusk blue
            win = cv2.GaussianBlur(np.clip((L - .72) / .2, 0, 1), (0, 0), 2)[..., None]; ground = ground * (1 - win) + np.float32([.065, .030, .017]) * win
        for x, y, rad in self.lamps:                                    # lamps and windows placed by hand: [x, y, size]
            q = np.float64([[[x * W, y * H]]]); q = q if G is None else cv2.perspectiveTransform(q, G); X, Y = np.arange(W, dtype=np.float32) - q[0, 0, 0], np.arange(H, dtype=np.float32)[:, None] - q[0, 0, 1]
            glow = glow + np.exp(-(X ** 2 + Y ** 2) / (rad * W) ** 2) * (.15 + 1.5 * L)
        if self.city and not self.inside:                               # window lights, only on wide views of buildings
            d = self.dots if G is None else cv2.warpPerspective(self.dots, G, (W, H), borderMode=cv2.BORDER_REFLECT_101)
            st = cv2.resize(np.clip(tex * 16, 0, 1), (W, H)); below = np.clip((np.linspace(0, 1, H, dtype=np.float32)[:, None] - self.horizon + .16) / .1, 0, 1)
            glow = glow + d * st * below * (1 - sky[..., 0]) * 1.5
        b = cv2.resize(cv2.GaussianBlur(cv2.resize(glow, (W // 4, H // 4), interpolation=cv2.INTER_AREA), (0, 0), 7), (W, H))
        night = ground * (1 - sky) + nsky * sky + (glow * 1.0 + b * .9)[..., None] * np.float32([.26, .60, 1.0])
        a = min(p * 2, 1); c = max(p * 2 - 1, 0)
        o = (lin * (1 - a) + gold * a) * (1 - c) + night * c
        return (np.clip(o, 0, 1) ** (1 / 2.2) * 255).astype(np.uint8)


# ---------------------------------------------------------------- infographics (drawn on the finished frame, always sharp)

class Graphic:
    def __init__(self, tl, e, brand, k):
        self.e, self.b, self.k, self.tl = e, brand, k, tl
        self.t0 = tl.T(e["at"]); self.shot = next((s for s in tl.shots if s["id"] == e.get("shot")), None) or tl.shot_at(self.t0 + .01)
        self.t1 = tl.T(e["until"]) if "until" in e else self.shot["end"]
        if e["type"] not in ("route", "pin", "rings", "card", "bars", "trend"): raise ValueError(f"unknown graphic '{e['type']}'")
        self.scene = e["type"] in ("route", "pin", "rings") and e.get("space", "scene") == "scene"

    def live(self, t): return self.t0 <= t < self.t1

    def draw(self, im, t, warp=None):
        """warp: plate shares to canvas pixels for scene graphics."""
        W, H = im.shape[1], im.shape[0]
        if self.scene: P = lambda p: cv2.perspectiveTransform(np.float64([p]), warp)[0]
        else: P = lambda p: np.float64(p) * [W, H]
        op = min(1, (self.t1 - t) / .15)
        L = im.copy(); getattr(self, "_" + self.e["type"])(L, t - self.t0, P, W, H)
        if op < 1: cv2.addWeighted(L, op, im, 1 - op, 0, im)
        else: im[:] = L

    def _text(self, im, s, xy, size, color="white", fnt="plain", anchor="mm", shadow=True, alpha=1.0):
        f = font(self.b.get(fnt, fnt), size * self.k); x0, y0, x1, y1 = f.getbbox(s, anchor=anchor); m = int(10 * self.k) + 2
        w, h = int(x1 - x0) + 2 * m, int(y1 - y0) + 2 * m; a = Image.new("L", (w, h)); ImageDraw.Draw(a).text((m - x0, m - y0), s, font=f, fill=255, anchor=anchor)
        a = np.asarray(a, np.float32); o = np.zeros((h, w, 4), np.float32)
        if shadow: o[..., 3] = cv2.GaussianBlur(a, (0, 0), 3 * self.k) * .8
        q = a[..., None] / 255; o[..., :3] = np.float32(bgr(self.b.get(color, color))) * q; o[..., 3:] = o[..., 3:] * (1 - q) + 255 * q
        blend(im, np.clip(o, 0, 255).astype(np.uint8), np.array([[1, 0, xy[0] + x0 - m], [0, 1, xy[1] + y0 - m], [0, 0, 1.0]]), None, alpha)

    def _marker(self, im, xy, u, label=None, color="accent"):
        if u <= 0: return
        k = self.k; d = (1 - back(min(u / .45, 1))) * -130 * k; x, y = xy; c = bgr(self.b.get(color, color)); r = 26 * k
        ring = min(u / .7, 1)
        if ring < 1: cv2.ellipse(im, (int(x), int(y)), (int(80 * k * ring) + 1, int(30 * k * ring) + 1), 0, 0, 360, c, max(1, int(5 * k * (1 - ring)) + 1), cv2.LINE_AA)
        cy = y - 62 * k + d
        cv2.fillConvexPoly(im, np.int32([[x - r * .72, cy + r * .66], [x + r * .72, cy + r * .66], [x, y + d]]), c, cv2.LINE_AA)
        cv2.circle(im, (int(x), int(cy)), int(r), c, -1, cv2.LINE_AA); cv2.circle(im, (int(x), int(cy)), int(r * .42), (255, 255, 255), -1, cv2.LINE_AA)
        if label and u > .2: self._text(im, label, (x, cy - 58 * k), 40, fnt="bold", alpha=min((u - .2) / .15, 1))

    def _pin(self, im, u, P, W, H): self._marker(im, P([self.e["point"]])[0], u, self.e.get("label"))

    def _route(self, im, u, P, W, H):
        e, k = self.e, self.k; q = P(e["points"]).astype(np.float64); D = e.get("dur", 1.6)
        n = 160; seg = np.r_[0, np.cumsum(np.hypot(*np.diff(q, axis=0).T))]; s = np.linspace(0, seg[-1], n)
        c = np.c_[np.interp(s, seg, q[:, 0]), np.interp(s, seg, q[:, 1])]
        for _ in range(e.get("round", 6)): c[1:-1] = (c[:-2] + c[1:-1] * 2 + c[2:]) / 4
        p = inout((u - .25) / D); j = max(2, int(p * n)); col = bgr(self.b.get(e.get("color", "accent"), e.get("color", "accent")))
        self._marker(im, c[0], u, e.get("from"))
        if p > 0:
            pts = (c[:j] * 16).astype(np.int32)[:, None]; g = im.copy()
            cv2.polylines(g, [pts], False, col, int(26 * k), cv2.LINE_AA, 4); cv2.addWeighted(g, .35, im, .65, 0, im)
            cv2.polylines(im, [pts], False, col, int(12 * k), cv2.LINE_AA, 4); cv2.polylines(im, [pts], False, (255, 255, 255), max(1, int(4 * k)), cv2.LINE_AA, 4)
            for a in range(4):                                        # light running along the line once drawn
                i = int(((u * .55 + a / 4) % 1) * (j - 1)); cv2.circle(im, tuple(int(v) for v in c[i]), int(8 * k), (255, 255, 255), -1, cv2.LINE_AA)
        if p >= .99: self._marker(im, c[-1], u - .25 - D * .97, e.get("to"), e.get("to_color", "alert"))

    def _rings(self, im, u, P, W, H):
        c = P([self.e["point"]])[0]; k = self.k; col = bgr(self.b["accent"])
        for i, (r, lab) in enumerate(self.e["rings"]):
            p = out((u - i * .22) / .7, 6)
            if p <= 0: continue
            ax = (int(r * W * p) + 1, int(r * W * p * self.e.get("squash", .5)) + 1); g = im.copy()
            cv2.ellipse(g, (int(c[0]), int(c[1])), ax, 0, 0, 360, col, -1, cv2.LINE_AA); cv2.addWeighted(g, .10, im, .90, 0, im)
            show = min(max((p - .6) / .2, 0), 1); gap = np.degrees(np.arcsin(min(.95, (len(str(lab)) * 11 + 14) * k / ax[0]))) * show if lab else 0     # the line opens for its own label
            cv2.ellipse(im, (int(c[0]), int(c[1])), ax, 0, 90 + gap, 450 - gap, (255, 255, 255), max(1, int(4 * k)), cv2.LINE_AA)
            if show > 0 and lab: self._text(im, lab, (c[0], c[1] + ax[1]), 36, fnt="bold", alpha=show)
        self._marker(im, c, u, self.e.get("label"))

    def _panel(self, im, x, y, w, h, p=1.0):
        x0, y0, x1, y1 = [int(v) for v in (x, y, x + w, y + h)]; x0, y0 = max(x0, 0), max(y0, 0); roi = im[y0:y1, x0:x1]
        if not roi.size: return
        sm = cv2.resize(roi, None, fx=.1, fy=.1, interpolation=cv2.INTER_AREA) if min(roi.shape[:2]) > 20 else roi
        g = cv2.resize(cv2.GaussianBlur(sm, (0, 0), 2.5), (roi.shape[1], roi.shape[0])).astype(np.float32) * .30 + np.float32(bgr(self.b["ink"])) * .62
        m = np.zeros(roi.shape[:2], np.uint8); r = int(26 * self.k); hh, ww = m.shape
        cv2.rectangle(m, (r, 0), (ww - r, hh), 255, -1); cv2.rectangle(m, (0, r), (ww, hh - r), 255, -1)
        for a, b in ((r, r), (ww - r - 1, r), (r, hh - r - 1), (ww - r - 1, hh - r - 1)): cv2.circle(m, (a, b), r, 255, -1, cv2.LINE_AA)
        a = m[..., None] / 255 * p; roi[:] = (roi * (1 - a) + g * a).astype(np.uint8)

    def _card(self, im, u, P, W, H):
        e, k = self.e, self.k; rows = e["rows"]; rh = e.get("row", 128) * k; w = e.get("w", .74) * W; h = rh * len(rows) + 44 * k
        x, y = e.get("x", .5) * W - w / 2, e.get("y", .62) * H - h / 2; self._panel(im, x, y, w, h, out(u / .3, 5))
        for i, (a, b) in enumerate(rows):
            p = out((u - .1 - i * .13) / .45, 6)
            if p <= 0: continue
            yy = y + 22 * k + rh * i; dx = (1 - p) * 70 * k; al = min(1, p * 1.3)
            cv2.rectangle(im, (int(x + 30 * k), int(yy + 22 * k)), (int(x + 37 * k), int(yy + (22 + (rh / k - 44) * p) * k)), bgr(self.b["accent"]), -1)
            self._text(im, a, (x + 60 * k + dx, yy + rh * .30), 32, "accent", "plain", "lm", alpha=al); self._text(im, b, (x + 60 * k + dx, yy + rh * .68), 50, "white", "plain", "lm", alpha=al)

    def _axes(self, im, u, W, H):
        e, k = self.e, self.k; w, h = e.get("w", .82) * W, e.get("h", .30) * H; x, y = e.get("x", .5) * W - w / 2, e.get("y", .55) * H - h / 2
        self._panel(im, x, y, w, h, out(u / .3, 5)); a = min(1, u / .25)
        if e.get("title"): self._text(im, e["title"], (x + 40 * k, y + 52 * k), 40, "white", "plain", "lm", alpha=a)
        if e.get("source"): self._text(im, "Source: " + e["source"], (x + 40 * k, y + h - 26 * k), 22, "#C8D0D8", "plain", "lm", alpha=a)
        return x + 50 * k, y + 130 * k, w - 100 * k, h - 230 * k                # plot area

    def _fmt(self, v): return self.e.get("prefix", "") + (f"{v:,.0f}" if float(self.e.get("round_to", 1)) >= 1 else f"{v:,.1f}") + self.e.get("unit", "")

    def _bars(self, im, u, P, W, H):
        e, k = self.e, self.k; x, y, w, h = self._axes(im, u, W, H); V = e["values"]; n = len(V); bw = w / n; top = max(V)
        for i, v in enumerate(V):                                       # bars start at zero, always
            p = out((u - .2 - i * .12) / .6, 6)
            if p <= 0: continue
            bh = h * v / top * p; x0, x1 = x + bw * (i + .18), x + bw * (i + .82); hi = i == e.get("highlight", n - 1)
            cv2.rectangle(im, (int(x0), int(y + h - bh)), (int(x1), int(y + h)), bgr(self.b["accent"]) if hi else (150, 140, 128), -1)
            self._text(im, self._fmt(v * p), ((x0 + x1) / 2, y + h - bh - 26 * k), 38 if hi else 30, alpha=min(1, p * 2)); self._text(im, str(e["labels"][i]), ((x0 + x1) / 2, y + h + 28 * k), 28, "#DDE3E8")

    def _trend(self, im, u, P, W, H):
        e, k = self.e, self.k; x, y, w, h = self._axes(im, u, W, H); V = np.array(e["values"], float); n = len(V); lo, hi = e.get("min", 0), V.max()
        X = x + np.linspace(0, w * .88, n); Y = y + h - (V - lo) / (hi - lo) * h * .92; p = inout((u - .2) / e.get("dur", 1.1)); s = np.linspace(0, 1, 120) * p * (n - 1)
        c = np.c_[np.interp(s, np.arange(n), X), np.interp(s, np.arange(n), Y)]; col = bgr(self.b["accent"])
        for i in range(n): self._text(im, str(e["labels"][i]), (X[i], y + h + 28 * k), 26, "#DDE3E8")
        if p > 0:
            g = im.copy(); cv2.fillPoly(g, [np.int32([*c, [c[-1][0], y + h], [c[0][0], y + h]])], col, cv2.LINE_AA); cv2.addWeighted(g, .22, im, .78, 0, im)
            cv2.polylines(im, [(c * 16).astype(np.int32)[:, None]], False, col, int(9 * k), cv2.LINE_AA, 4); cv2.circle(im, tuple(int(v) for v in c[-1]), int(15 * k), (255, 255, 255), -1, cv2.LINE_AA)
            self._text(im, self._fmt(np.interp(s[-1], np.arange(n), V)), (c[-1][0], c[-1][1] - 44 * k), 46)
