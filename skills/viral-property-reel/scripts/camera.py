"""Virtual camera: punches, drift, transitions and impact shake, as one matrix per moment.

Edges are mirrored, so the camera may pull back past the picture or whip sideways and never show black.
Numbers come from the measured reference: moves decay by half about every 0.1 s (exponential ease-out)."""
import math
import numpy as np

#            leave: what the outgoing shot does up to the cut        enter: where the incoming shot comes from
PRESETS = {
    "push":       dict(leave=dict(zoom=2.3), enter=dict(zoom=.50), flash=.9),
    "pull":       dict(leave=dict(zoom=.58), enter=dict(zoom=1.95), flash=.7),
    "pullpush":   dict(leave=dict(zoom=2.5, back=.84), enter=dict(zoom=.46), flash=.9),
    "whip-left":  dict(leave=dict(x=-1.0, roll=-3), enter=dict(x=.95, roll=3), flash=.25),
    "whip-right": dict(leave=dict(x=1.0, roll=3), enter=dict(x=-.95, roll=-3), flash=.25),
    "whip-up":    dict(leave=dict(y=-.75), enter=dict(y=.7), flash=.25),
    "whip-down":  dict(leave=dict(y=.75), enter=dict(y=-.7), flash=.25),
    "spin":       dict(leave=dict(roll=38, zoom=1.5, x=.35, y=.25), enter=dict(roll=-32, zoom=1.7, x=-.3, y=-.2), flash=.5),
    "flash":      dict(leave=dict(), enter=dict(), flash=1.6),
}


def out(p, k=7.0):  return 1.0 if p >= 1 else 0.0 if p <= 0 else (1 - math.exp(-k * p)) / (1 - math.exp(-k))
def into(p, k=6.0): return 1 - out(1 - p, k)
def inout(p):       p = min(max(p, 0), 1); return p * p * p * (p * (6 * p - 15) + 10)
def back(p):        # overshoots a little, then settles
    if p <= 0: return 0.0
    if p >= 1: return 1.0
    return 1 - math.exp(-6 * p) * math.cos(5.2 * p) * (1 - p)
EASE = {"out": out, "in": into, "inout": inout, "back": back, "linear": lambda p: min(max(p, 0), 1)}


class Camera:
    def __init__(self, tl, i):
        self.tl, self.s = tl, tl.shots[i]
        s = self.s
        self.W, self.H, self.k = tl.w, tl.h, tl.w / 1080
        self.moves = sorted(({**m, "t": tl.T(m["at"])} for m in s.get("moves", [])), key=lambda m: m["t"])
        self.hits = [dict(t=tl.T(h["at"] if isinstance(h, dict) else h), amp=h.get("amp", 14) if isinstance(h, dict) else 14) for h in s.get("hits", [])]
        self.inn = s["transition"] if i else dict(s["transition"], type=s["transition"]["type"] if s["transition"]["type"] != "slide" else "cut")
        nxt = tl.shots[i + 1]["transition"] if i + 1 < len(tl.shots) else s.get("exit") and ({"type": s["exit"]} if isinstance(s["exit"], str) else s["exit"])
        self.nxt = nxt or {"type": "cut"}
        self.drift = {"zoom": 3.0, **(s.get("drift") or {})}      # percent per second

    def state(self, t):
        s, W, H = self.s, self.W, self.H
        z, x, y, r, g = 0.0, 0.0, 0.0, 0.0, 0.0                    # log zoom, shares of the frame, degrees, stops of flash
        ax, ay = s.get("anchor", [.5, .42])
        u = t - s["start"]
        z += math.log1p(self.drift["zoom"] / 100) * u
        x += self.drift.get("x", 0) / 100 * u; y += self.drift.get("y", 0) / 100 * u; r += self.drift.get("roll", 0) * u
        cz = cx = cy = cr = 0.0
        for m in self.moves:
            p = EASE[m.get("ease", "out")]((t - m["t"]) / m.get("dur", .5))
            if p > 0:
                if "zoom" in m: cz += (math.log(m["zoom"]) - cz) * p
                if "x" in m: cx += (m["x"] - cx) * p
                if "y" in m: cy += (m["y"] - cy) * p
                if "roll" in m: cr += (m["roll"] - cr) * p
        z += cz; x += cx; y += cy; r += cr
        T = PRESETS.get(self.inn["type"])
        if T:
            d, a = self.inn.get("enter", .55), self.inn.get("amount", 1.0)
            q = 1 - out(u / d, 7.5)
            e = T["enter"]
            z += math.log(e.get("zoom", 1)) * a * q; x += e.get("x", 0) * a * q; y += e.get("y", 0) * a * q; r += e.get("roll", 0) * a * q
            g += T["flash"] * self.inn.get("flash", 1) * math.exp(-max(u, 0) / .11)
        T = PRESETS.get(self.nxt["type"])
        if T:
            d, a = self.nxt.get("leave", .30), self.nxt.get("amount", 1.0)
            v = s["end"] - t
            e = T["leave"]
            if "back" in e:                                        # anticipation: ease back first, then shoot forward
                b = min(.34, (s["end"] - s["start"]) * .4)
                z += math.log(e["back"]) * inout((b + d - v) / b) * (1 - into(1 - v / d))
            q = into(1 - v / d, 5.5)
            z += math.log(e.get("zoom", 1)) * a * q; x += e.get("x", 0) * a * q; y += e.get("y", 0) * a * q; r += e.get("roll", 0) * a * q
            g += T["flash"] * self.nxt.get("flash", 1) * math.exp(-max(v, 0) / .06)
        for h in self.hits:
            q = t - h["t"]
            if 0 <= q < .5:
                e = h["amp"] / 1080 * math.exp(-q * 11)
                x += e * math.sin(q * 71); y += e * .7 * math.sin(q * 57 + 1); z += e * 1.2 * math.exp(-q * 6)
        return z, x, y, r, g, ax, ay

    def matrix(self, t, ps):
        """Plate pixels to canvas pixels. ps is how much larger the plate is than the canvas."""
        z, x, y, r, _, ax, ay = self.state(t)
        k, a = math.exp(z) / ps, math.radians(r)
        c, n = k * math.cos(a), k * math.sin(a)
        cx, cy = ax * self.W, ay * self.H
        px, py = cx * ps, cy * ps
        return np.array([[c, -n, cx + x * self.W - c * px + n * py], [n, c, cy + y * self.H - n * px - c * py], [0, 0, 1.0]])

    def flash(self, t):
        return self.state(t)[4]
