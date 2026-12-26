#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy>=1.26", "opencv-python-headless>=4.9", "pillow>=10", "soundfile>=0.12"]
# ///
"""Draw a real drive from A to B as an illustrated 3D map film.
  map.py check  FOLDER/map.json            fetch the map, list the turns, compare with Google's figures
  map.py look   FOLDER/map.json [--at 1.5 6 12]   stills in seconds
  map.py render FOLDER/map.json [--draft] [--clean] [-o OUT.mp4]
  map.py verify FOLDER/map.json [--draft]"""
import argparse, functools, hashlib, json, multiprocessing as mp, os, shutil, subprocess, sys, time
from pathlib import Path
import cv2
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch import MapError, fetch
from overlay import Overlay
from prep import Plan

HERE = Path(__file__).resolve().parent; FIXES = "Get the real figures for a drive to the door from Google Maps, and set show and source"


def load(f):
    f = Path(f).expanduser().resolve(); c = json.loads(f.read_text())
    for k in ("from", "to"):
        a = c.get(k, {}).get("at")
        if not c.get(k, {}).get("name") or not (isinstance(a, list) and len(a) == 2 and -90 <= a[0] <= 90 and -180 <= a[1] <= 180): raise MapError(f"\"{k}\" needs a name and \"at\": [latitude, longitude]")
    if not all(isinstance(c.get("show", {}).get(k), (int, float)) for k in ("km", "min")): raise MapError(f"\"show\" needs km and min. {FIXES}")
    if not c.get("source"): raise MapError(f"\"source\" is missing: say where the figures come from and when. {FIXES}")
    return c, f.parent


def report(c, p):
    print(f"route {p.L / 1000:.2f} km by the road map, {c['show']['km']} km shown. Line within {p.moved:.1f} m of the road. {p.dur:.1f} s long, {p.n} frames")
    for i, t in enumerate(p.turns): print(f"  turn {i}: {t['at'] / 1000:5.2f} km  {float(np.interp(t['at'], p.d * 100, p.t)):5.2f} s  {t['big']:<26} {t['small']:<34} ({abs(t['angle'])} degrees)")
    bad = []; gap = abs(p.L / 1000 / c["show"]["km"] - 1)
    if gap > .06: bad.append(f"the drawn route is {p.L / 1000:.1f} km but {c['show']['km']} km is shown. They are different drives: check that both end at the door, or add \"via\" points so the drawn one follows Google's")
    if p.moved > 6: bad.append(f"the line leaves the road by {p.moved:.0f} m")
    k = (p.t > p.go) & (p.t < p.end); x, y = p.car_xy[k].T; lo, hi = (.27, .67) if p.tall else (.1, .9)
    if y.min() < lo or y.max() > hi or x.min() < .06 or x.max() > .94: print(f"note: the car runs from {x.min():.2f} to {x.max():.2f} across and {y.min():.2f} to {y.max():.2f} down. It may pass behind a panel: look at those frames")
    for b in bad: print("ERROR:", b)
    return not bad


def blender(p, out, args):
    exe = shutil.which("blender") or "/Applications/Blender.app/Contents/MacOS/Blender"
    if not os.path.exists(exe): raise MapError("Blender is not installed (blender.org, free, version 4.2 or later)")
    return subprocess.Popen([exe, "-b", "--factory-startup", "-P", str(HERE / "scene.py"), "--", "--data", str(p.data), "--out", str(out), *map(str, args)], stdout=open(out / f"log-{hashlib.md5(str(args).encode()).hexdigest()[:6]}.txt", "w"), stderr=subprocess.STDOUT)


def run(jobs, out, want):
    for j in jobs: j.wait()
    miss = [n for n in want if not (out / f"{n:05d}.png").exists()]
    if miss: logs = "\n".join(f.read_text()[-900:] for f in out.glob("log-*.txt") if "Error" in f.read_text()); raise MapError(f"{len(miss)} frames were not drawn.\n{logs}")


def folder(d, p, kind):
    """Frames are kept while the map, route and drawing code are the same. Changing only words or figures redraws nothing in 3D."""
    h = hashlib.sha1((p.data / "map.json").read_bytes() + (p.data / "path.json").read_bytes() + (HERE / "scene.py").read_bytes()).hexdigest()[:10]; f = d / "work" / f"{kind}-{h}"; f.mkdir(parents=True, exist_ok=True); return f


def stamp(c, p):
    """What a film was made from, so an old film can never pass the check."""
    return hashlib.sha1(json.dumps(c, sort_keys=True).encode() + b"".join((HERE / f).read_bytes() for f in ("prep.py", "scene.py", "overlay.py")) + (p.data / "route.json").read_bytes()).hexdigest()


def job(n): return _o.frame(n).tobytes()
def start(o): global _o; _o = o


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); a.add_argument("do", choices=["check", "look", "render", "verify"]); a.add_argument("map"); a.add_argument("--at", nargs="*", type=float); a.add_argument("--draft", action="store_true"); a.add_argument("--clean", action="store_true"); a.add_argument("--again", action="store_true"); a.add_argument("-o"); a = a.parse_args()
    try:
        c, d = load(a.map); data = d / "data"; t0 = time.time()
        if a.do != "verify" and fetch(c, data, a.again): print(f"map fetched in {time.time() - t0:.0f} s")
        p = Plan(c, data); out = Path(a.o) if a.o else d / f"{Path(a.map).stem}{'-clean' if a.clean else ''}{'-draft' if a.draft else ''}.mp4"
        if a.do == "verify": sys.exit(0 if verify(c, p, out, d) else 1)
        good = report(c, p); print("drawn from", p.write())
        if a.do == "check": sys.exit(0 if good else 2)
        if a.do == "look":
            f = folder(d, p, "look"); e = p.end; ts = a.at or [.9, p.go + .4, *[float(np.interp(t["at"], p.d * 100, p.t)) for t in p.turns][:8], e, e + .5, p.dur - .1]; ns = sorted({int(p.go * p.fps), p.n - 1} | {min(p.n - 1, max(0, int(t * p.fps))) for t in ts}); run([blender(p, f, ["--frames", ",".join(map(str, ns)), "--scale", .5, "--samples", 16])], f, ns)
            o = Overlay(c, p, f, a.clean); s = 960 / p.h; ims = [cv2.resize(np.array(o.frame(n))[..., ::-1], None, fx=s, fy=s, interpolation=cv2.INTER_AREA) for n in ns]
            if not p.tall: ims = [cv2.resize(i, None, fx=.6, fy=.6, interpolation=cv2.INTER_AREA) for i in ims]
            for i, n in zip(ims, ns): cv2.putText(i, f"{n / p.fps:.2f}", (8, 26), 0, .8, (0, 0, 0), 5, 16); cv2.putText(i, f"{n / p.fps:.2f}", (8, 26), 0, .8, (0, 255, 255), 2, 16)
            k = min(5 if p.tall else 3, len(ims)); ims += [ims[0] * 0] * (-len(ims) % k); g = d / "look.jpg"; cv2.imwrite(str(g), np.vstack([np.hstack(ims[i:i + k]) for i in range(0, len(ims), k)]), [1, 90]); print(g); return
        if not good: raise MapError("not rendered: fix the errors above first")
        step = 2 if a.draft else 1; f = folder(d, p, "draft" if a.draft else "full"); want = list(range(0, p.n, step)); mid = len(want) // 2 * step; size = ["--scale", .5, "--samples", 16] if a.draft else []
        print(f"drawing {len(want)} frames, about {len(want) * (.3 if a.draft else .65) / 60:.0f} min", flush=True); run([blender(p, f, ["--range", x, y, "--step", step, *size]) for x, y in ((0, mid), (mid, p.n))], f, want); print(f"3D done at {time.time() - t0:.0f} s", flush=True)
        o = Overlay(c, p, f, a.clean); wav = o.audio(str(d / "work" / "sound.wav")); tmp = out.with_name("part-" + out.name)
        q = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{p.w}x{p.h}", "-r", str(p.fps / step), "-i", "-", *(["-i", wav] if wav else []), "-vf", ("scale=iw/2:ih/2:out_color_matrix=bt709" if a.draft else "scale=out_color_matrix=bt709"), "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", *(["-c:a", "aac", "-b:a", "256k", "-af", "loudnorm=I=-16:TP=-1.5", "-ar", "48000", "-shortest"] if wav else []), "-movflags", "+faststart", str(tmp)], stdin=subprocess.PIPE)
        with mp.get_context("spawn").Pool(max(2, min(5, (os.cpu_count() or 4) - 3)), start, (o,)) as pool:
            for b in pool.imap(job, want, 6): q.stdin.write(b)
        q.stdin.close()
        if q.wait(): raise MapError("ffmpeg could not write the film")
        tmp.replace(out); (d / "work" / f"{out.name}.made").write_text(stamp(c, p)); print(f"{out}  ({out.stat().st_size / 1e6:.0f} MB, {time.time() - t0:.0f} s)")
    except (MapError, ValueError, KeyError) as e: sys.exit(f"ERROR: {e}")


def verify(c, p, f, d):
    v = cv2.VideoCapture(str(f)); fps, n = v.get(5), int(v.get(7)); ok = True; prev, diff, dark = None, [], 0
    def line(g, s): nonlocal ok; ok &= bool(g); print(("ok     " if g else "CHECK  ") + s)
    if not n: raise MapError(f"cannot open {f}")
    m = d / "work" / f"{f.name}.made"; line(m.exists() and m.read_text() == stamp(c, p), "made from the current settings"); line(abs(n / fps - p.dur) < .15, f"length {n / fps:.2f} s, planned {p.dur:.2f} s")
    while True:
        g, i = v.read()
        if not g: break
        s = cv2.resize(i, (p.w // 12, p.h // 12), interpolation=cv2.INTER_AREA).astype(np.float32); dark += s.mean() < 5
        if prev is not None: diff.append(float(np.abs(s - prev).mean()))
        prev = s
    x = np.array(diff); m = np.array([np.median(x[max(0, i - 6):i + 7]) for i in range(len(x))]); j = np.where(x > m * 2.5 + 2)[0]; line(not dark, f"black frames: {dark}"); line(not len(j), "no sudden jumps" if not len(j) else f"sudden jumps at {[round(float(i + 1) / fps, 2) for i in j[:6]]} s"); line((x < .02).sum() < n * .05, f"frames with no movement: {(x < .02).sum()} of {n}"); return ok


if __name__ == "__main__": main()
