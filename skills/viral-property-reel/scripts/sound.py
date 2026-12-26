"""Sound: voice, music that ducks and drops on cue, and original synthesised effects placed on the picture's own events."""
import math, subprocess
import numpy as np
SR = 48000


def load(path, start=0, dur=None, af="anull", ch=None):
    c = ["ffmpeg", "-v", "error", "-ss", f"{max(start, 0):.4f}", *(["-t", f"{dur:.4f}"] if dur else []), "-i", str(path), "-vn", "-af", af, "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"]
    a = np.frombuffer(subprocess.run(c, capture_output=True, check=True).stdout, np.float32).reshape(-1, 2).copy()
    if ch in ("left", "right"): a = np.repeat(a[:, [0 if ch == "left" else 1]], 2, 1)
    return a


def filt(x, lo=None, hi=None):
    F = np.fft.rfft(x, axis=0); f = np.fft.rfftfreq(len(x), 1 / SR); g = np.ones_like(f)
    if lo: g *= 1 / np.sqrt(1 + (lo / np.maximum(f, 1)) ** 6)
    if hi: g *= 1 / np.sqrt(1 + (f / hi) ** 6)
    return np.fft.irfft(F * (g[:, None] if x.ndim == 2 else g), len(x), axis=0)


def rng(seed): return np.random.default_rng(seed)


def whoosh(d=.7, peak=.45, bright=1.0, seed=1, pan=0):
    """Air rushing past. The loudest moment is at `peak`, which lands on the cut."""
    n = int(d * SR); t = np.arange(n) / SR; x = np.stack([rng(seed).normal(size=n), rng(seed + 9).normal(size=n)], 1); o = np.zeros_like(x)
    for lo, hi, w, g in ((180, 700, .20, 1.0), (600, 2200, .13, .8), (2000, 7500, .08, .42 * bright)):
        e = np.where(t < peak, np.exp(-(np.abs(peak - t) / w) ** 1.5), np.exp(-(np.abs(t - peak) / (w * .8)) ** 1.2)); o += filt(x, lo, hi) * (e * g)[:, None]
    p = np.clip((t / d - .5) * 2, -1, 1) * pan; o *= np.stack([np.sqrt((1 - p) / 2), np.sqrt((1 + p) / 2)], 1) * 1.41
    o *= np.minimum(1, np.minimum(t, t[::-1]) / .02)[:, None]; return o / np.abs(o).max() * .7, peak


def boom(d=1.3, f0=95, f1=36, seed=2):
    n = int(d * SR); t = np.arange(n) / SR; f = f1 + (f0 - f1) * np.exp(-t * 16); s = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 4.2)
    s = np.tanh(s * 1.7); c = filt(rng(seed).normal(size=n) * np.exp(-t * 55), 900, 6000) * .5; o = s * .85 + c; o *= np.minimum(1, t[::-1] / .05); return np.repeat(o[:, None], 2, 1) * .8, 0.0


def riser(d=1.6, seed=3):
    n = int(d * SR); t = np.arange(n) / n; x = rng(seed).normal(size=n); a = filt(x, 300, 1500); b = filt(x, 1800, 9000); s = np.sin(2 * np.pi * np.cumsum(120 * 2 ** (t * 2.2)) / SR)
    o = (a * (1 - t) * .8 + b * t * .9) * t ** 2.2 + s * .12 * t ** 2; o[-240:] *= np.linspace(1, 0, 240); return np.repeat((o / np.abs(o).max())[:, None], 2, 1) * .55, d


def tick(seed=4, f=2300):
    n = int(.07 * SR); t = np.arange(n) / SR; o = np.sin(2 * np.pi * f * t) * np.exp(-t * 95) * .5 + filt(rng(seed).normal(size=n), 2500, 9000) * np.exp(-t * 160) * .35; return np.repeat(o[:, None], 2, 1), 0.0


def thud(seed=5):
    n = int(.3 * SR); t = np.arange(n) / SR; o = np.sin(2 * np.pi * (62 + 60 * np.exp(-t * 45)) * t) * np.exp(-t * 15) + filt(rng(seed).normal(size=n), 200, 2600) * np.exp(-t * 48) * .45; return np.repeat(o[:, None], 2, 1) * .7, 0.0


def chime():
    n = int(1.1 * SR); t = np.arange(n) / SR; o = sum(np.sin(2 * np.pi * f * t) * np.exp(-t * k) * g for f, k, g in ((1174.7, 5, .4), (1760, 6, .3), (2349, 8, .16))); return np.repeat(o[:, None], 2, 1) * .5 * np.minimum(1, t / .003)[:, None], 0.0


def rumble(d=1.6, seed=6):
    n = int(d * SR); t = np.arange(n) / n; o = filt(rng(seed).normal(size=n), 30, 150); o = o / np.abs(o).max() * np.sin(np.pi * t) ** .7; return np.repeat(o[:, None], 2, 1) * .6, 0.0


KINDS = dict(whoosh=whoosh, boom=boom, riser=riser, tick=tick, thud=thud, chime=chime, rumble=rumble)


def events(tl):
    """What the picture calls for. Kept sparse: one sound per event, never a sound on every caption."""
    E = []; add = lambda k, t, g, **a: E.append((k, t, g, a))
    for i, s in enumerate(tl.shots):
        k = s["transition"]["type"]
        if i and k not in ("cut", "match", "flash"): add("whoosh", s["start"], -13 if k in ("push", "pull", "pullpush", "spin") else -16, seed=i + 1, pan=dict([("whip-left", -.7), ("whip-right", .7), ("slide", -.6)]).get(k, 0))
        if i and k in ("pullpush", "spin") or k == "flash": add("boom", s["start"], -13)
        if k == "match" and i: add("riser", s["start"] + .1, -20, d=.8)
        for m in s.get("moves", []):
            if abs(m.get("zoom", 1) - 1) > .12 or m.get("sfx"): add("whoosh", tl.T(m["at"]) + .06, -23, d=.42, peak=.16, bright=.6, seed=i + 30)
        for h in s.get("hits", []): add("thud", tl.T(h["at"] if isinstance(h, dict) else h), -13)
        if s.get("relight"): add("riser", tl.T(s["relight"]["at"]) + s["relight"].get("dur", 1.1) * .8, -21, d=s["relight"].get("dur", 1.1)); add("thud", tl.T(s["relight"]["at"]) + s["relight"].get("dur", 1.1) * .8, -17)
    for e in tl.d.get("text", []):
        if e.get("reveal") == "slam": add("thud", tl.T(e["at"]) + .05, -14)
        elif e.get("reveal") == "flicker": add("tick", tl.T(e["at"]), -20)
        elif e.get("style") == "number" or e.get("reveal") == "count": [add("tick", tl.T(e["at"]) + .9 * (j / 9) ** 1.8, -26) for j in range(9)]; add("thud", tl.T(e["at"]) + .88, -16)
    for e in tl.d.get("graphics", []):
        t, k = tl.T(e["at"]), e["type"]
        if k == "towers": add("rumble", t, -15, d=e.get("dur", .9) + len(e["buildings"]) * e.get("stagger", .16) + .3); [add("thud", t + j * e.get("stagger", .16) + e.get("dur", .9) * .45, -19) for j in range(min(len(e["buildings"]), 8))]
        elif k == "grow": add("rumble", t, -15, d=e.get("dur", 1.4) + .3)
        elif k == "route": add("tick", t, -17); add("whoosh", t + .25 + e.get("dur", 1.6) * .5, -24, d=e.get("dur", 1.6), peak=e.get("dur", 1.6) * .5, bright=.5); add("chime", t + .25 + e.get("dur", 1.6), -19)
        elif k in ("pin", "rings"): add("chime", t + .1, -21)
        elif k in ("bars", "trend"): [add("tick", t + .2 + j * .12, -23) for j in range(len(e["values"]))]
        elif k == "card": [add("tick", t + .1 + j * .13, -22) for j in range(len(e["rows"]))]
    return E


def db(x): return 10 ** (x / 20)


def put(bus, a, t, gain):
    i = int(round(t * SR)); j = 0
    if i < 0: j, i = -i, 0
    n = min(len(a) - j, len(bus) - i)
    if n > 0: bus[i:i + n] += a[j:j + n] * db(gain)


def mix(tl, out):
    N = int(tl.end * SR); voice, music, fx = (np.zeros((N, 2)) for _ in range(3)); d = tl.d
    for v in tl.voice.values():
        m = tl.media[v["clip"]]; pad = .04
        a = load(m["file"], v["in"] - pad, v["end"] - v["start"] + 2 * pad, "highpass=f=85,afftdn=nr=8:nf=-45,acompressor=threshold=-22dB:ratio=3:attack=6:release=120,deesser=i=0.25", v.get("channel", m.get("channel")))
        w = 2400; e = np.sqrt(np.convolve((a ** 2).mean(1), np.ones(w) / w, "same")); talk = e[e > e.max() * .15]; a *= db(-18) / max(np.sqrt((talk ** 2).mean()) if len(talk) else 1, 1e-4)
        f = np.minimum(1, np.minimum(np.arange(len(a)), np.arange(len(a))[::-1]) / (pad * SR)); put(voice, a * f[:, None], v["start"] - (pad if v["in"] >= pad else v["in"]), v.get("gain_db", 0))
    M = d.get("music")
    if M:
        a = load(tl.file(M["path"]), max(tl.music_shift, 0), tl.end + 1); put(music, a, max(-tl.music_shift, 0), 0); r = np.sqrt((music ** 2).mean()); music *= db(-17) / max(r, 1e-5) * db(M.get("gain_db", 0))
        talk = (np.abs(voice).max(1) > .012).astype(float); g = 480; q = talk[:N // g * g].reshape(-1, g).max(1); env = np.zeros(len(q)); y = 0
        near = np.convolve(q, np.ones(25), "same") > 0                    # joins words into sentences, and dips just before one starts
        for i, on in enumerate(near): y += ((1.0 if on else 0.0) - y) * (.16 if on else .045); env[i] = y
        gain = db(-abs(M.get("duck_db", 8)) * np.interp(np.arange(N), np.arange(len(env)) * g, env)); music *= gain[:, None]
        for x in M.get("drops", []):                                     # pull the music away before a big line, then bring it back on the beat
            i, j = int(tl.T(x["from"]) * SR), min(int(tl.T(x["to"]) * SR), N)
            if j > i: k = min(2400, (j - i) // 3); w = np.ones(j - i); w[:k] = np.linspace(0, 1, k); w[-240:] = np.linspace(1, 0, min(240, j - i)); lowp = filt(music[i:j], None, x.get("lowpass", 320)) * db(x.get("gain_db", -5)); music[i:j] = music[i:j] * (1 - w[:, None]) + lowp * w[:, None]
        k = int(M.get("fade_out", .5) * SR); music[-k:] *= np.linspace(1, 0, k)[:, None] ** 1.5
    if d.get("auto_sfx", True):
        for kind, t, g, a in events(tl): s, pk = KINDS[kind](**a); put(fx, s, t - pk, g + d.get("sfx_db", 0) + 4)
    for e in d.get("sfx", []):
        if "path" in e: s, pk = load(tl.file(e["path"]), e.get("in", 0), e.get("seconds")), e.get("peak", 0)
        else: s, pk = KINDS[e["kind"]](**e.get("args", {}))
        put(fx, s, tl.T(e["at"]) - pk, e.get("gain_db", -14))
    import soundfile as sf
    raw = out.with_suffix(".raw.wav"); x = voice + music + fx; pk = np.abs(x).max()
    if pk > 1: x = x / pk
    sf.write(raw, x.astype(np.float32), SR, subtype="FLOAT"); want = d.get("loudness", -14.0); g = 0.0
    for _ in range(3):                                                   # settle on the target after limiting
        af = f"volume={g:.2f}dB,alimiter=limit=0.80:attack=4:release=60:level=disabled"
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(raw), "-af", af + ",ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True).stderr
        i = float(r.split("Integrated loudness:")[-1].split("I:")[1].split("LUFS")[0])
        if i < -60 or abs(i - want) < .3: break
        g += want - i
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-af", f"volume={g:.2f}dB,alimiter=limit=0.80:attack=4:release=60:level=disabled", "-ar", str(SR), str(out)], check=True); raw.unlink()
    return dict(voice=len(tl.voice), music=bool(M), effects=int(np.abs(fx).max() > 0))
