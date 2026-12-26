"""The words on the map: turn cards, live distance and time, place labels, closing figures, credits, sound."""
import glob, json, math, os, subprocess, sys
from functools import lru_cache
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

INK, WHITE, GREY, PALE = (16, 24, 38), (255, 255, 255), (90, 100, 115), (165, 200, 240)
CREDIT = "Map data © OpenStreetMap contributors"      # required by the map's licence: never remove
DIRS = ["~/Library/Fonts", "/Library/Fonts", "/System/Library/Fonts", "~/.fonts", "/usr/share/fonts"]


@lru_cache(None)
def font_file(names):
    for n in names:
        if os.path.isfile(os.path.expanduser(n)): return os.path.expanduser(n)
        for d in DIRS:
            for f in glob.glob(os.path.join(os.path.expanduser(d), "**", "*.*"), recursive=True):
                if Path(f).stem.lower() == n.lower() and f.lower().endswith((".ttf", ".otf", ".ttc")): return f
    raise ValueError(f"none of these fonts is installed: {', '.join(names)}")


def rgb(h): return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
def out(x): return 1 - (1 - min(max(x, 0), 1)) ** 3
def fade(t, a, b, i=.25, o=.2): return max(0, min((t - a) / i, (b - t) / o, 1))


class Overlay:
    def __init__(self, cfg, plan, frames, clean=False):
        self.c, self.p, self.dir, self.clean = cfg, plan, Path(frames), clean; self.W, self.H = plan.w, plan.h; self.u = min(self.W, self.H) / 1080; self.blue = rgb(cfg.get("accent", "#0A84FF")); self.proj = {}
        for f in glob.glob(str(self.dir / "proj-*.json")): self.proj.update({int(k): v for k, v in json.loads(Path(f).read_text()).items()})
        ff = cfg.get("fonts", {}); self.ff = {"b": (*([ff["bold"]] if "bold" in ff else []), "Montserrat-Bold", "Arial Bold", "DejaVuSans-Bold"), "s": (*([ff["text"]] if "text" in ff else []), "Montserrat-SemiBold", "Arial", "DejaVuSans"), "d": (*([ff["figures"]] if "figures" in ff else []), "DIN Condensed Bold", "Arial Narrow Bold", "DejaVuSansCondensed-Bold")}
        self.m = plan.d * 100; self.km, self.min = cfg["show"]["km"], cfg["show"]["min"]; self.tall = plan.tall; T = plan.turns; self.T = [t["at"] for t in T]
        # where the panels go: stacked top and bottom on a phone, down the left side on a wide screen
        self.cw = 952 if self.tall else 820; self.x = 64 if self.tall else 70; self.y_card = 176 if self.tall else 70; self.y_live = 1300 if self.tall else self.H / self.u - 70 - 176; self.y_note = 1412 if self.tall else self.H / self.u - 70 - 138; self.y_end = 150 if self.tall else 70; self.floor = 1290 if self.tall else 9e9

    def F(self, k, s): return ImageFont.truetype(font_file(self.ff[k]), max(6, int(round(s * self.u))))
    def when(self, d): return float(np.interp(d, self.m, self.p.t)) if d > 0 else 0.

    def box(self, w, h, r, col, a=255):
        """A rounded panel with a soft shadow. Sizes are for a 1080 wide phone frame, and scale with the canvas."""
        k = self.u; q = int(40 * k); w, h = int(w * k), int(h * k); s = np.zeros((h + 2 * q, w + 2 * q), np.uint8); cv2.rectangle(s, (q, q + int(10 * k)), (q + w, q + h + int(10 * k)), 255, -1); s = cv2.GaussianBlur(s, (0, 0), 15 * k); sh = np.zeros((*s.shape, 4), np.uint8); sh[..., 3] = (s * .34).astype(np.uint8)
        im = Image.fromarray(sh); d = Image.new("RGBA", im.size); ImageDraw.Draw(d).rounded_rectangle((q, q, q + w, q + h), r * k, fill=col + (a,)); im.alpha_composite(d); return im

    def text(self, d, x, y, s, kind, size, col, anchor="lm", room=None):
        f = self.F(kind, size)
        while room and f.getlength(s) > room * self.u and size > 14: size -= 1; f = self.F(kind, size)
        d.text(((40 + x) * self.u, (40 + y) * self.u), s, font=f, fill=col, anchor=anchor); return f.getlength(s) / self.u

    def put(self, im, layer, x, y, op=1.):
        if op <= .01: return
        if op < 1: layer = layer.copy(); layer.putalpha(layer.getchannel("A").point(lambda v: int(v * op)))
        x, y = int(round((x - 40) * self.u)), int(round((y - 40) * self.u)); cx, cy = max(0, -x), max(0, -y)
        if cx < layer.width and cy < layer.height and x < im.width and y < im.height: im.alpha_composite(layer.crop((cx, cy, layer.width, layer.height)), (max(x, 0), max(y, 0)))

    @lru_cache(None)
    def icon(self, kind):
        s, k = int(112 * self.u), 4; im = Image.new("RGBA", (112 * k, 112 * k)); d = ImageDraw.Draw(im); d.rounded_rectangle((0, 0, 112 * k - 1, 112 * k - 1), 28 * k, fill=self.blue + (255,)); w = 12 * k; q = lambda *p: [(a * k, b * k) for a, b in p]
        def line(p): d.line(q(*p), fill=WHITE, width=w, joint="curve"); [d.ellipse((a * k - w / 2, b * k - w / 2, a * k + w / 2, b * k + w / 2), fill=WHITE) for a, b in (p[0], p[-1])]
        arc = lambda cx, cy, r, b: [(cx - r * math.cos(a), cy - r * math.sin(a)) for a in np.linspace(0, b, 20)]
        if kind in ("right", "left"): line([(40, 88), (40, 52)] + arc(56, 52, 16, math.pi / 2) + [(76, 36)]); d.polygon(q((72, 16), (72, 56), (96, 36)), fill=WHITE)
        elif kind == "uturn": line([(38, 90), (38, 46)] + arc(56, 46, 18, math.pi) + [(74, 64)]); d.polygon(q((54, 62), (94, 62), (74, 88)), fill=WHITE)
        elif kind.startswith("keep"): line([(42, 90), (42, 66), (68, 40)]); d.polygon(q((52, 26), (84, 24), (82, 56)), fill=WHITE)
        elif kind == "straight": line([(56, 90), (56, 46)]); d.polygon(q((34, 50), (78, 50), (56, 20)), fill=WHITE)
        else: line([(30, 58), (50, 78), (84, 36)])
        im = im.resize((s, s), Image.LANCZOS); return im.transpose(Image.FLIP_LEFT_RIGHT) if kind in ("left", "keep-left") else im

    def card(self, ic, big, small, right=""):
        w = self.cw; im = self.box(w, 168, 40, INK, 238); im.alpha_composite(self.icon(ic), (int(68 * self.u), int(68 * self.u))); d = ImageDraw.Draw(im); r = self.text(d, w - 34, 90 - 0, right, "d", 72, WHITE, "rm") + 24 if right else 0
        self.text(d, 166, 62, big, "b", 50, WHITE, room=w - 200 - r); self.text(d, 166, 116, small, "s", 33, PALE, room=w - 200 - r); return im

    @lru_cache(None)
    def label(self, t, s, big):
        a, b = self.F("b", 38 if big else 28), self.F("s", 25); w = max(a.getlength(t), b.getlength(s) if s else 0) / self.u + (52 if big else 40); h = (104 if s else 66) if big else 52; im = self.box(w, h, 26, WHITE if big else INK); d = ImageDraw.Draw(im); self.text(d, w / 2, 38 if s else h / 2, t, "b", 38 if big else 28, INK if big else WHITE, "mm")
        if s: self.text(d, w / 2, 77, s, "s", 25, GREY, "mm")
        return im, w, h

    def tag(self, im, p, t, s="", op=1., big=True, gap=44, dx=0):
        W, H, u = self.W / self.u, self.H / self.u, self.u
        if op <= 0 or p[2] < 0 or not (-.05 < p[0] < 1.05 and -.05 < p[1] < 1.05): return
        x, y = p[0] * W, p[1] * H; op = min(op, max(0, (self.floor - y) / 50)) if gap > 0 else op
        if op <= 0: return
        l, w, h = self.label(t, s, big); lx = min(max(x + dx - w / 2, 48), W - 48 - w); ly = y - gap * out(op) - h; lay = Image.new("RGBA", im.size); d = ImageDraw.Draw(lay); c = (WHITE if big else INK) + (int(255 * op),)
        d.line((x * u, y * u, min(max(x, lx + 30), lx + w - 30) * u, (ly + h / 2 if gap < 0 else ly + h - 6) * u), fill=c, width=max(2, int(5 * u))); d.ellipse(((x - 9) * u, (y - 9) * u, (x + 9) * u, (y + 9) * u), fill=self.blue + (int(255 * op),), outline=c, width=max(1, int(4 * u))); im.alpha_composite(lay); self.put(im, l, lx, ly + (1 - out(op)) * 18, op)

    def frame(self, n):
        im = Image.open(self.dir / f"{n:05d}.png").convert("RGBA"); im = im if im.size == (self.W, self.H) else im.resize((self.W, self.H), Image.LANCZOS)
        if self.clean: return self.credit(im, "").convert("RGB")
        c, p, t, P, d0, W, H = self.c, self.p, n / self.p.fps, self.proj[n], self.m[n], self.W / self.u, self.H / self.u; A, B, go, end = c["from"], c["to"], p.go, p.end; e1 = end + .75; when = self.when
        side = lambda k, i: 330 if not self.tall or self.proj.get(i % p.n, P)[k][0] < .5 else -330          # chosen once for a whole shot, so a label never jumps across
        s0, s1, g1 = side("site", int(go * p.fps)), side("site", -1), side("goal", -1)
        self.tag(im, P["site"], A["name"], A.get("sub", ""), fade(t, .75, go + 1.1), gap=-50, dx=s0); self.tag(im, P["site"], A["name"], A.get("sub", ""), fade(t, e1 + .75, 99), gap=-50, dx=s1); self.tag(im, P["goal"], B["name"], B.get("sub", ""), fade(t, when(p.L - 330), end + .6), gap=60); self.tag(im, P["goal"], B["name"], B.get("sub", ""), fade(t, e1 + .6, 99), gap=-50, dx=g1)
        for i, x in enumerate(p.turns):                                         # the road's name, on the road just joined
            nxt = p.turns[i + 1]["a"] if i + 1 < len(p.turns) else p.L
            if x["small"] and nxt - x["b"] > 700 and not x["icon"] == "uturn": self.tag(im, P[f"turn{i}"], x["small"], op=fade(t, when(x["b"] + 40), when(min((x["b"] + nxt) / 2, x["b"] + 600))), big=False, gap=40, dx=150 if P[f"turn{i}"][0] < .5 else -150)
        for i, x in enumerate(c.get("places", [])): q = P[f"place{i}"]; near = float(np.hypot(*(p.car[n] - np.float64(p.xy(*x["at"][::-1]))))); self.tag(im, q, x["name"], op=min(1, max(0, (9 - near) / 2)) * fade(t, go, end) or fade(t, e1 + .9, 99), big=False, gap=36)
        if p.turns and go - .35 < t < end + .1:
            i = next((k for k, a in enumerate(self.T) if d0 < a + 25), len(self.T)); last = dict(icon="straight", big="Continue", small=B.get("sub") or B["name"], at=p.L); S = p.turns + [last]; i = min(i, len(self.T) - (p.L - self.T[-1] < 350)); a = when(self.T[i - 1] + 25) if i else go - .35; g = out((t - a) / .28); left = max(0, S[i]["at"] - d0); left *= self.km * 1000 / p.L; r = f"{left / 1000:.1f} km" if left >= 995 else f"{int(round(left / 10) * 10)} m"; new = self.card(S[i]["icon"], S[i]["big"], S[i]["small"], r)
            if i and g < 1: self.put(im, Image.blend(self.card(S[i - 1]["icon"], S[i - 1]["big"], S[i - 1]["small"], "0 m"), new, g), self.x, self.y_card, fade(t, 0, end + .1))
            else: self.put(im, new, self.x, self.y_card - (1 - g) * 46, g * fade(t, 0, end + .1))
        if end + .1 < t < e1: self.put(im, self.card("flag", "You have arrived", B.get("sub") or B["name"]), self.x, self.y_card - (1 - out((t - end - .1) / .28)) * 46, fade(t, end + .1, e1, .15, .18))
        op = fade(t, go - .2, e1)
        if op > 0:
            w = self.cw; l = self.box(w, 176, 40, WHITE, 244); d = ImageDraw.Draw(l)
            for x, v, unit in ((42, f"{self.km * d0 / p.L:.1f}", "km"), (w * .48, f"{self.min * p.share[n]:.0f}", "min")): q = self.text(d, x, 116, v, "d", 128, INK, "ls"); self.text(d, x + q + 12, 114, unit, "b", 42, GREY, "ls")
            u = self.u; bar = lambda a, b, col: d.rounded_rectangle(((82) * u, a * u, b * u, (a + 12) * u), 6 * u, fill=col); bar(184, w - 2, (222, 228, 236)); bar(184, 82 + max(12, (w - 84) * d0 / p.L), self.blue); self.put(im, l, self.x, self.y_live, op)
        if t > e1:
            g = out((t - e1) / .45); w = self.cw; l = self.box(w, 250, 44, INK, 240); d = ImageDraw.Draw(l); self.text(d, w / 2, 46, c.get("title", f"{A['name']} to {B['name']}").upper(), "b", 34, PALE, "mm", room=w - 60)
            for cx, v, unit in ((w * .27, f"{self.km:g}", "km"), (w * .77, f"{self.min:g}", "min")): a = self.F("d", 178).getlength(v) / self.u; b = self.F("b", 48).getlength(unit) / self.u; x = cx - (a + 14 + b) / 2; self.text(d, x, 212, v, "d", 178, WHITE, "ls"); self.text(d, x + a + 14, 208, unit, "b", 48, PALE, "ls")
            u = self.u; d.line(((40 + w / 2) * u, 128 * u, (40 + w / 2) * u, 254 * u), fill=(70, 85, 105), width=max(1, int(3 * u))); self.put(im, l, self.x, self.y_end - (1 - g) * 60, min(1, (t - e1) / .2))
            l = self.box(w, 138, 30, INK, 232); d = ImageDraw.Draw(l); s = c["source"]; s = [s] if isinstance(s, str) else s[:2]
            for k, (x, z, col) in enumerate([(x, 26, WHITE) for x in s] + [(self.small(), 22, PALE)]): self.text(d, w / 2, (33 if len(s) > 1 else 48) + k * 36, x, "s", z, col, "mm", room=w - 40)
            self.put(im, l, self.x, self.y_note, fade(t, e1 + .35, 99))
        return (self.credit(im, "", self.small()) if t < e1 + .4 else im).convert("RGB")

    def small(self): return ("Illustrative map and building. " if self.c["from"].get("floors") else "Illustrative map. ") + CREDIT

    def credit(self, im, _, s=CREDIT):
        d = ImageDraw.Draw(im); u = self.u; x, y, a = (540, 1549, "mm") if self.tall else (self.W / u - 40, self.H / u - 30, "rm"); d.text((x * u, y * u), s, font=self.F("s", 23), fill=WHITE, anchor=a, stroke_width=max(1, int(3 * u)), stroke_fill=INK + (160,)); return im

    def audio(self, f):
        """Effects from the viral-property-reel skill. If that skill is not beside this one, the map is silent."""
        d = Path(__file__).resolve().parents[2] / "viral-property-reel" / "scripts"
        if not (d / "sound.py").exists(): print("note: no sound effects, because the viral-property-reel skill is not beside this one"); return None
        sys.path.append(str(d)); import sound, soundfile as sf
        p, R = self.p, 48000; N = int(p.dur * R); bus = np.zeros((N + 3 * R, 2)); e = p.end
        def add(k, t, db): s, pk = sound.KINDS[k](); sound.put(bus, s, max(0, t - pk), db)
        for k, t, db in (("thud", .95, -9), ("whoosh", p.go + .25, -15), ("chime", e + .12, -11), ("riser", e + 1.1, -20), ("whoosh", e + 1.25, -9), ("boom", e + 1.45, -10)): add(k, t, db)
        if self.c["to"].get("kind") == "airport": add("rumble", e + 1.9, -13)
        for x in p.turns: add("tick", self.when(x["at"]), -10); add("whoosh", self.when(x["at"]) + .1, -19)
        sf.write(f, bus[:N] * min(1, .7 / max(np.abs(bus).max(), 1e-6)), R); return f
