"""From real map data and a route: turns, car motion, camera path and flat shapes. Units: 100 m, x east, y north, seconds."""
import json, math
import numpy as np

ROADS = {"motorway": (26, "fast"), "trunk": (24, "fast"), "primary": (20, "main"), "secondary": (17, "main"), "tertiary": (12, "mid"), "motorway_link": (12, "fast"), "trunk_link": (12, "fast"),
         "primary_link": (10, "main"), "secondary_link": (10, "main"), "tertiary_link": (8, "mid"), "residential": (7, "small"), "living_street": (7, "small"), "unclassified": (8, "small"), "service": (4, "tiny")}
FOV = 46                                     # degrees, top to bottom


def pchip(x, y, q):
    """Smooth curve through points that never overshoots them."""
    x, y = np.float64(x), np.float64(y); h = np.diff(x); d = np.diff(y) / h; m = np.zeros_like(y)
    for i in range(1, len(x) - 1):
        if d[i - 1] * d[i] > 0: a, b = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]; m[i] = (a + b) / (a / d[i - 1] + b / d[i])
    i = np.clip(np.searchsorted(x, q, "right") - 1, 0, len(h) - 1); t = np.clip((q - x[i]) / h[i], 0, 1)
    return y[i] * (1 + 2 * t) * (1 - t) ** 2 + h[i] * m[i] * t * (1 - t) ** 2 + y[i + 1] * t * t * (3 - 2 * t) + h[i] * m[i + 1] * t * t * (t - 1)


def smooth(a, s):
    a = np.float64(a); one = a.ndim == 1; a = a[:, None] if one else a; r = int(s * 4) + 1; k = np.exp(-.5 * (np.arange(-r, r + 1) / s) ** 2); k /= k.sum()
    o = np.stack([np.convolve(np.pad(c, r, mode="edge"), k, "valid") for c in a.T], 1); return o[:, 0] if one else o


def number(x):
    try: return float(str(x).split(";")[0].replace("m", ""))
    except ValueError: return 0


class Plan:
    def __init__(self, cfg, data):
        self.cfg = cfg; r = json.loads((data / "route.json").read_text())["routes"][0]; c = np.float64(r["geometry"]["coordinates"]); self.lon0, self.lat0 = (c.min(0) + c.max(0)) / 2; self.kx = 1113.195 * math.cos(math.radians(self.lat0))
        self.w, self.h = cfg.get("canvas", [1080, 1920]); self.tall = self.h > self.w; self.fps = cfg.get("fps", 60); self.leg = r["legs"]; self.data = data
        co = np.stack([(c[:, 0] - self.lon0) * self.kx, (c[:, 1] - self.lat0) * 1105.74], 1); s = np.r_[0, np.cumsum(np.hypot(*np.diff(co, axis=0).T))]; q = np.arange(0, s[-1], .03); fine = np.stack([np.interp(q, s, co[:, k]) for k in (0, 1)], 1)
        self.rt = smooth(fine, 1.6); self.rt[0], self.rt[-1] = fine[0], fine[-1]; self.moved = float(np.hypot(*(self.rt - fine).T).max() * 100)
        S = np.r_[0, np.cumsum(np.hypot(*np.diff(self.rt, axis=0).T))]; self.S = S * s[-1] / S[-1]; self.L = s[-1] * 100; self.router = r["distance"]
        steps = [x for l in r["legs"] for x in l["steps"]]; self.sd = np.r_[0, np.cumsum([x["distance"] for x in steps])]; self.sd *= self.L / max(self.sd[-1], 1); self.st = np.r_[0, np.cumsum([x["duration"] for x in steps])]
        self.site, self.goal = (np.float64(self.xy(*cfg[k]["at"][::-1])) for k in ("from", "to")); self.turns = self.find_turns(steps); self.motion(); self.camera()

    def xy(self, lon, lat): return (lon - self.lon0) * self.kx, (lat - self.lat0) * 1105.74
    def at(self, d): return np.stack([np.interp(d, self.S, self.rt[:, k]) for k in (0, 1)], -1)
    def heading(self, a, b): p, q = self.at(np.clip(a, 0, self.S[-1])), self.at(np.clip(b, 0, self.S[-1])); return math.atan2(q[1] - p[1], q[0] - p[0])

    def find_turns(self, steps):
        """Manoeuvres a driver would be told about. Ones that belong together (two halves of a U-turn) become one."""
        g = []
        for i in range(1, len(steps) - 1):
            m = steps[i]["maneuver"]; x = dict(a=self.sd[i], b=self.sd[i], i=i, type=m["type"], mod=m.get("modifier", ""))
            if m["type"] in ("arrive", "depart"): continue
            if g and (x["a"] - g[-1]["b"] < 45 or m["type"].startswith("exit")): g[-1].update(b=x["a"], i=i, mod=x["mod"], type=g[-1]["type"] if "r" in g[-1]["type"][:1] else x["type"], round=g[-1].get("round") or "round" in m["type"] or "rotary" in m["type"])
            else: g.append(x | dict(round=m["type"] in ("roundabout", "rotary")))
        out = []
        for x in g:
            a = math.degrees(self.heading(x["b"] / 100 + .25, x["b"] / 100 + .6) - self.heading(x["a"] / 100 - .6, x["a"] / 100 - .25)); a = (a + 180) % 360 - 180; side = "left" if a > 0 else "right"; nm = steps[x["i"]]["name"] or next((s["name"] for s in steps[x["i"]:] if s["name"]), "")
            if self.L - x["b"] < 450: nm = self.cfg["to"].get("sub") or self.cfg["to"]["name"]
            if abs(a) > 145: ic, big = "uturn", "U-turn at the roundabout" if x["round"] else "Make a U-turn"
            elif x["round"]: ic, big = (side, f"Roundabout, go {side}") if abs(a) > 35 else ("straight", "Go through the roundabout")
            elif abs(a) > 38 or (abs(a) > 20 and x["type"] in ("turn", "end of road") and x["mod"] == side): ic, big = side, f"Turn {side}"
            elif x["type"] in ("new name", "continue", "notification") or "straight" in x["mod"] or not x["mod"]: continue
            else: side = "left" if "left" in x["mod"] else "right"; ic, big = "keep-" + side, f"Keep {side}"
            out.append(dict(at=float((x["a"] + x["b"]) / 2 if x["round"] else x["b"]), a=float(x["a"]), b=float(x["b"]), icon=ic, big=big, small=nm, angle=round(a)))
        for k, v in self.cfg.get("turns", {}).items():
            if not k.isdigit() or int(k) >= len(out): raise ValueError(f"turns \"{k}\": there are {len(out)} turns, numbered from 0")
            out[int(k)] = None if v is False else out[int(k)] | v
        return [x for x in out if x]

    def motion(self):
        """Quick on the straights, slow through every real turn, so each one can be followed."""
        L = self.L; km = L / 1000; go, tail = 1.5, 2.9; n = len(self.turns); drive = self.cfg.get("drive_seconds") or float(np.clip(4.2 + .30 * km + .42 * n, 5, 12)); X, legs, last = [0.0], [], 0.0; slow = []
        for t in self.turns:
            a, b = max(t["a"] - 40, last + 5), min(t["b"] + 45, L - 5)
            if a >= b: continue
            legs.append((a - last, 0)); legs.append((b - a, .42 + (b - a) / 900)); X += [a, b]; last = b
        legs.append((L - last, 0)); X.append(L); fixed = sum(f for _, f in legs); k = max(drive - fixed, drive * .45); w = [0 if f else (l + 60) ** .5 for l, f in legs]; f2 = (drive - k) / fixed if fixed else 0
        T = np.r_[0, np.cumsum([f * f2 if f else k * x / sum(w) for (l, f), x in zip(legs, w)])] + go; self.go, self.end = go, float(T[-1]); self.dur = self.end + tail; self.n = int(self.dur * self.fps); self.t = np.arange(self.n) / self.fps
        self.d = pchip(np.r_[0, T, self.dur], np.r_[0, X, L], self.t) / 100; self.car = self.at(self.d); v = self.at(np.minimum(self.d + .12, self.S[-1])) - self.at(np.maximum(self.d - .12, 0)); self.head = smooth(np.unwrap(np.arctan2(v[:, 1], v[:, 0])), .06 * self.fps)
        self.share = np.interp(self.d * 100, self.sd, self.st) / self.st[-1]

    def view(self, tgt, yaw, pitch, dist):
        Y, P = np.radians(yaw), np.radians(pitch); fw = np.stack([np.sin(Y) * np.cos(P), np.cos(Y) * np.cos(P), -np.sin(P)], -1); return np.concatenate([tgt, np.full((*np.shape(tgt)[:-1], 1), .3)], -1) - fw * np.asarray(dist)[..., None], fw

    def screen(self, p, eye, fw):
        r = np.cross(fw, [0, 0, 1.]); r /= np.linalg.norm(r, axis=-1, keepdims=True); u = np.cross(r, fw); v = np.concatenate([p, np.full((*p.shape[:-1], 1), .1)], -1) - eye; z = (v * fw).sum(-1); h = math.tan(math.radians(FOV / 2)); return np.stack([.5 + (v * r).sum(-1) / z / h / 2 * self.h / self.w, .5 - (v * u).sum(-1) / z / h / 2], -1)

    def overview(self, yaw, pitch=54):
        """The closing shot: the tightest one that keeps the whole route clear of the panels."""
        x0, x1, y0, y1 = (.14, .86, .285, .715) if self.tall else (.46, .92, .20, .84); pts = np.vstack([self.rt[::40], self.rt[-1:], self.site[None], self.goal[None]]); c = pts.mean(0); D = 30.0
        for _ in range(400):
            e, f = self.view(c, yaw, pitch, D); s = self.screen(pts, e, f); lo, hi = s.min(0), s.max(0); g = max((hi[0] - lo[0]) / (x1 - x0), (hi[1] - lo[1]) / (y1 - y0)); D *= 1 + .25 * (np.clip(g, .3, 3) - 1)
            m = (lo + hi) / 2 - [(x0 + x1) / 2, (y0 + y1) / 2]; Y = math.radians(yaw); c = c + .5 * D * .85 * (m[0] * self.w / self.h * np.array([math.cos(Y), -math.sin(Y)]) - m[1] * np.array([math.sin(Y), math.cos(Y)]) / math.sin(math.radians(pitch)))
        return c, D

    def camera(self):
        T, f = self.t, self.fps; ab = self.goal - self.site; bearing = math.degrees(math.atan2(ab[0], ab[1])); d = self.d; ahead, back = self.at(np.minimum(d + 14, self.S[-1])), self.at(np.maximum(d - 3, 0)); v = ahead - back; v = np.where(np.hypot(*v.T)[:, None] < 1, ab, v); v = v / np.hypot(*v.T)[:, None] + ab / np.hypot(*ab) * .75
        yaw = smooth(np.unwrap(np.arctan2(v[:, 0], v[:, 1])), .55 * f); yaw = np.degrees(yaw); b = bearing + 360 * round((yaw.mean() - bearing) / 360); start = pchip([0, self.go, self.go + 1.5, self.dur], [1, .9, 0, 0], T); yaw = yaw + 10 * start
        e1 = self.end; w1 = pchip([0, e1 - .1, e1 + 1.75, self.dur], [0, 0, 1, 1], T); w0 = pchip([0, self.go - .3, self.go + .8, self.go + 1.5, self.go + 2.5, self.dur], [1, .9, .5, .45, 0, 0], T); mid, De = self.overview(b); self.De = De
        speed = smooth(np.gradient(d) * f, .28 * f); k = 1 if self.tall else .66; follow = np.clip(1.35 * speed, 15, 46) * k; base = pchip([0, self.go - .1, self.go + 1.2, self.dur], np.log([8 * k ** .5, 9.5 * k ** .5, 15 * k, 15 * k]), T); lead = pchip([0, self.go + 1.2, self.dur], [0, 1, 1], T); D = np.exp(np.maximum(base, smooth(np.log(follow), .4 * f) * lead + base * (1 - lead)))
        self.dist = np.exp(np.log(D) * (1 - w1) + np.log(De * (1 + .02 * np.clip((T - e1 - 1.75) / 1.1, 0, 1))) * w1); p = smooth(pchip([0, self.go, self.go + 1.5, self.go + 3.5, self.dur], [27, 33, 46, 50, 50], T), .2 * f); self.pitch = p * (1 - w1) + 54 * w1; self.yaw = yaw * (1 - w1) + b * w1
        tgt = smooth(self.car, .15 * f) + smooth(self.at(np.minimum(d + np.clip(speed * .13, 0, 2.4), self.S[-1])) - self.car, .36 * f); tgt = tgt * (1 - w0[:, None]) + (self.site * .9 + self.car[0] * .1) * w0[:, None]
        for _ in range(6):                                                        # a sharp turn after a long straight must not throw the car out of the side of the picture
            e, fw = self.view(tgt, self.yaw, self.pitch, self.dist); x = self.screen(self.car, e, fw)[:, 0]; off = (x - np.clip(x, .27, .73)) * (T < e1) * 2 * math.tan(math.radians(FOV / 2)) * self.w / self.h * self.dist; R = np.radians(self.yaw); tgt = tgt + smooth(off * 1.3, .22 * f)[:, None] * np.stack([np.cos(R), -np.sin(R)], 1)
        self.tgt = tgt * (1 - w1[:, None]) + mid * w1[:, None]; self.eye, self.fw = self.view(self.tgt, self.yaw, self.pitch, self.dist)
        self.car_xy = self.screen(self.car, self.eye, self.fw)

    def heights(self, els):
        """The route climbs onto bridges it uses, and is lifted where an elevated road runs along above it, so the line is never lost."""
        rt = self.rt; z = np.zeros(len(rt)); hd = np.gradient(rt, axis=0); hd /= np.maximum(np.hypot(*hd.T), 1e-9)[:, None]; lo, hi = rt.min(0) - 1, rt.max(0) + 1
        for e in els:
            t = e.get("tags", {})
            if "highway" not in t or t.get("bridge") in (None, "no") or "geometry" not in e: continue
            b = np.float64([self.xy(p["lon"], p["lat"]) for p in e["geometry"]]); up = .075 * max(1, number(t.get("layer", 1)))
            if (b.max(0) < lo).any() or (b.min(0) > hi).any(): continue
            for p, q in zip(b, b[1:]):
                v = q - p; l = np.hypot(*v)
                if l < 1e-4: continue
                c = (p + q) / 2; k = np.where(np.hypot(*(rt - c).T) < l / 2 + .3)[0]
                if not len(k): continue
                u = np.clip(((rt[k] - p) @ v) / l ** 2, 0, 1); gap = np.hypot(*(rt[k] - (p + u[:, None] * v)).T); par = np.abs(hd[k] @ (v / l)); ok = ((gap < .035) & (par > .97)) | ((gap < .22) & (par > .88)); z[k[ok]] = np.maximum(z[k[ok]], up)
        q = np.pad(z, 10, mode="edge"); return smooth(np.lib.stride_tricks.sliding_window_view(q, 21).max(1), 7)

    def clear(self, B, keep):
        """Nothing may hide the route: leave out what stands over the road, and lower what stands close beside it."""
        r = self.rt[::8]
        for i, b in enumerate(B):
            p = np.float64(b["p"]); c = p.mean(0); d = np.hypot(*(r - c).T); R = np.hypot(*(p - c).T).max(); k = r[d < R + .01]; over = False
            if len(k) and i != keep:
                x1, y1 = p.T; x2, y2 = np.roll(p, -1, 0).T; cross = ((y1 > k[:, 1:]) != (y2 > k[:, 1:])) & (k[:, :1] < (x2 - x1) * (k[:, 1:] - y1) / np.where(y2 == y1, 1e-9, y2 - y1) + x1); over = (cross.sum(1) % 2).any()
            b["h"] = 0 if over else min(b["h"], .14 + .42 * max(0, d.min() - R))

    def write(self):
        els = json.loads((self.data / "osm.json").read_text())["elements"]; bl = json.loads((self.data / "buildings.json").read_text())["elements"]; cfg = self.cfg; g = lambda e: [self.xy(p["lon"], p["lat"]) for p in e]
        def rings(e):
            if e["type"] == "way": return [g(e["geometry"])]
            parts = [g(m["geometry"]) for m in e.get("members", []) if m.get("role") == "outer" and m.get("geometry")]; out = []
            while parts:
                c = parts.pop(0)
                while c[0] != c[-1]:
                    for i, p in enumerate(parts):
                        if p[0] == c[-1]: c = c + p[1:]
                        elif p[-1] == c[-1]: c = c + p[::-1][1:]
                        else: continue
                        parts.pop(i); break
                    else: break
                if len(c) > 3: out.append(c)
            return out
        roads, rail, strips, area, B = [], [], [], {k: [] for k in ("water", "wood", "grass", "apron", "town", "work")}, []
        for e in els:
            t = e.get("tags", {}); h = t.get("highway")
            if "geometry" not in e and e["type"] != "relation": continue
            if h:
                if h in ROADS and t.get("area") != "yes" and t.get("tunnel") != "yes": roads.append(dict(p=g(e["geometry"]), w=ROADS[h][0], c=ROADS[h][1], z=max(1, int(number(t.get("layer", 1)))) if t.get("bridge") not in (None, "no") else 0))
            elif t.get("railway") and t.get("railway") in ("subway", "light_rail", "rail", "monorail"):
                if t.get("tunnel") != "yes" and e["type"] == "way": rail.append(dict(p=g(e["geometry"]), up=t.get("bridge") not in (None, "no") or number(t.get("layer", 0)) > 0))
            elif t.get("aeroway") in ("runway", "taxiway") and e["type"] == "way": strips.append(dict(p=g(e["geometry"]), k=t["aeroway"]))
            elif t.get("waterway") in ("river", "canal") and e["type"] == "way": roads.append(dict(p=g(e["geometry"]), w=14 if t["waterway"] == "river" else 8, c="river", z=0))
            else:
                k = "water" if t.get("natural") == "water" else "wood" if t.get("natural") == "wood" or t.get("landuse") == "forest" else "apron" if t.get("aeroway") == "apron" else "grass" if t.get("landuse") in ("grass", "recreation_ground") or t.get("leisure") in ("park", "golf_course") else "town" if t.get("landuse") in ("residential", "commercial", "retail") else "work" if t.get("landuse") == "industrial" else None
                if k: area[k] += rings(e)
        near = []
        for e in bl:
            t = e["tags"]; hh = number(t.get("height", 0)) or number(t.get("building:levels", 0)) * 3.3
            for c in rings(e):
                a = abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(c, c[1:]))) / 2 * 1e4
                if a < 25: continue
                m = np.mean(c, 0); near.append((np.hypot(*(np.float64(c) - self.goal).T).min() - (.4 if t.get("aeroway") == "terminal" else 0), len(B))); B.append(dict(p=c[:-1], h=(hh or (9 if a > 1500 else 7)) / 100, t=False))
        self.clear(B, min(near)[1] if near and min(near)[0] < .8 else -1); near = [(d, i) for d, i in near if B[i]["h"] > 0]
        if near and min(near)[0] < .8: B[min(near)[1]]["t"] = True                                # the destination building stands out
        B = [b for b in B if b["h"] > 0]
        marks = {f"turn{i}": self.at(min((t["b"] / 100 + (self.turns[i + 1]["a"] / 100 if i + 1 < len(self.turns) else self.S[-1])) / 2, t["b"] / 100 + 6)).tolist() for i, t in enumerate(self.turns)} | {f"place{i}": list(self.xy(*p["at"][::-1])) for i, p in enumerate(cfg.get("places", []))}
        (self.data / "map.json").write_text(json.dumps(dict(roads=roads, rail=rail, area=area, runway=strips, b=B)))
        L = lambda a: np.round(a, 5).tolist(); (self.data / "path.json").write_text(json.dumps(dict(fps=self.fps, n=self.n, size=[self.w, self.h], fov=FOV, go=self.go, end=self.end, car=L(self.car), head=L(self.head), dist=L(self.d), zoom=L(self.dist), eye=L(self.eye), fw=L(self.fw), route=L(self.rt), S=L(self.S), rz=L(self.heights(els)), site=self.site.tolist(), goal=self.goal.tolist(), marks=marks, floors=cfg["from"].get("floors", 0), turn_deg=cfg["from"].get("facing", -27), airport=cfg["to"].get("kind") == "airport", accent=cfg.get("accent", "#0A84FF"), building=cfg.get("building", "#19B5E8"))))
        return dict(roads=len(roads), buildings=len(B), water=len(area["water"]), woods=len(area["wood"]))
