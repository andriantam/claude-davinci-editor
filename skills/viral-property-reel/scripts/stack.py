"""Stacks: speech built up as big mixed-size lettering, one word at a time, on the sound of each word.

A stack is a block of rows. Each row is as wide as it is told to be, so a short word becomes huge. The whole block can turn in 3D,
lie on the ground (four corners), or stand behind the presenter. Here every word becomes an ordinary text entry with its own four corners."""
import math
import cv2
import numpy as np
from PIL import ImageFont
from layers import BRAND, STYLES, font_file

SOFT = dict(reveal="soft", fade=.34, shadow=.5, shadow_soft=.16, depth=0, fine=2, fade_out=.16)
LOOK = {   # role: font, letter size at 1080 wide, spacing. Flat colour or one smooth gradient: no texture, no thick sides
    "small":  dict(SOFT, style="light", font="sans", size=62, tracking=-.035),
    "punch":  dict(SOFT, style="bold", font="sans", size=92, tracking=-.045),
    "key":    dict(SOFT, style="bold", font="serif", size=196, tracking=-.03),
    "accent": dict(SOFT, style="accent", font="serif", size=196, tracking=-.03),
    "alert":  dict(SOFT, style="alert", font="serif", size=196, tracking=-.03, color2="alert2"),
}
WIDEST = .64       # no row is wider than this share of the frame unless it asks to be: the picture needs room
plain = lambda w: "".join(c for c in str(w).lower() if c.isalnum())


def measure(name, text, tracking, size=200):
    f = ImageFont.truetype(font_file(name), size, index=int(name.split("#")[1]) if "#" in name else 0); a, d = f.getmetrics(); tr = tracking * size; words, x = [], 0.0
    for w in text.split():
        n = f.getlength(w) + tr * len(w); words.append((w, x / size, n / size)); x += n + size * (.29 + tracking)
    b = f.getbbox(text.replace("g", "a").replace("p", "a").replace("y", "v").replace("q", "a").replace("j", "i"), anchor="ls")   # tails may hang into the next row
    last = words[-1]; return dict(words=words, wide=last[1] + last[2] - tracking, up=-b[1] / size, asc=a / size, desc=d / size)


def expand(tl):
    from timeline import ReelError
    d = tl.d; brand = {**BRAND, **d.get("brand", {})}; W, H = tl.w, tl.h; out, sfx = [], []
    for n, s in enumerate(d["stacks"]):
        said = tl.voice[s["voice"]]["words"] if s.get("voice") else []; at = 0
        if "from" in s:
            t = tl.T(s["from"]); at = next((i for i, w in enumerate(said) if w[1] >= t - .02), len(said))
        until = tl.T(s["until"]) if "until" in s else None; rows, base = [], 0.0; bw = s.get("w", .56) * W
        for r in s["rows"]:
            r = {**LOOK[r.get("look", "punch")], **r}; name = brand.get(r["font"], r["font"]); k = r.get("stretch", 1.0); m = measure(name, r["text"], r["tracking"])
            z = r["w"] * W / m["wide"] * k if "w" in r else min(r["size"] * W / 1080, WIDEST * W / m["wide"] * k)      # letter size; the width is squeezed by k
            hang = .13 * rows[-1][2] if rows and set(rows[-1][0]["text"]) & set("gjpqy,") else 0                 # room for the tails of the row above
            wide = m["wide"] * z / k; base += m["up"] * z + hang + (r.get("gap", .014) * W if rows else 0)
            x = {"l": 0, "c": (bw - wide) / 2, "r": bw - wide}[r.get("align", "c")] + r.get("dx", 0) * W; rows.append((r, m, z, k, x, base))
        x0, y0 = s.get("x", .5) * W - bw / 2, s.get("y", .1) * H; cx, cy = bw / 2, base / 2
        ya, pi, ro = (math.radians(s.get(q, 0)) for q in ("yaw", "pitch", "roll")); R = cv2.Rodrigues(np.float64([0, ya, 0]))[0] @ cv2.Rodrigues(np.float64([pi, 0, 0]))[0] @ cv2.Rodrigues(np.float64([0, 0, -ro]))[0]
        F = 1.5 * W; lay = None
        if "quad" in s: lay = cv2.getPerspectiveTransform(np.float32([[0, 0], [bw, 0], [bw, base], [0, base]]), np.float32(np.multiply(s["quad"], [W, H])))

        def put(px, py):
            if lay is not None: return cv2.perspectiveTransform(np.float64([[[px, py]]]), lay)[0, 0] / [W, H]
            p = R @ np.float64([px - cx, py - cy, 0]); q = F / (F + p[2]); return np.array([(p[0] * q + cx + x0) / W, (p[1] * q + cy + y0) / H])
        first = None
        for r, m, z, k, x, b in rows:
            t = tl.T(r["at"]) if "at" in r else None
            for j, (w, wx, wn) in enumerate(m["words"]):
                if t is not None: when = t + j * r.get("beat", .12)
                else:
                    i = next((i for i in range(at, len(said)) if plain(said[i][0]) == plain(w)), None)
                    if i is None: raise ReelError(f"stack {n + 1}: '{w}' is not said after that point in {s.get('voice')}. Give the row an 'at' if it is not speech")
                    at, when = i + 1, said[i][1] - .08
                first = when if first is None else first
                a, c = x + wx * z / k, x + (wx + wn) * z / k; T, B = b - m["asc"] * z, b + m["desc"] * z
                keep = {q: r[q] for q in ("style", "tracking", "reveal", "depth", "shadow", "shadow_soft", "color", "color2", "fade", "fade_out", "fine", "stagger") if q in r}
                e = {**keep, "font": brand.get(r["font"], r["font"]), "text": w, "at": round(max(when, 0), 3), "size": z * 1080 / W, "quad": [[float(v) for v in put(*p)] for p in ((a, T), (c, T), (c, B), (a, B))],
                     "space": "scene" if s.get("behind") or s.get("pinned") else "screen", "track": "all", "out": s.get("out", "fade")}
                if e["space"] == "scene": e["ref"] = round(max(first, 0), 3)             # one moment for the whole block, so its words never slide apart
                if "stagger" not in e: e["stagger"] = min(.016, .12 / len(w))
                if until is not None: e["until"] = until
                if s.get("behind"): e["behind"] = True
                if s.get("shot"): e["shot"] = s["shot"]
                out.append(e)
                if r.get("hit") and j == 0: sfx.append({"kind": r["hit"] if isinstance(r["hit"], str) else "thud", "at": round(max(when, 0) + .05, 3), "gain_db": r.get("hit_db", -17)})
    d["text"] = d.get("text", []) + out; d["sfx"] = d.get("sfx", []) + sfx
