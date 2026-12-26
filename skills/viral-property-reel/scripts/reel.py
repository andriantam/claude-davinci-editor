# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "opencv-python-headless>=4.9", "pillow>=10.1", "soundfile"]
# ///
"""Viral property reel engine.   uv run reel.py check|look|render|verify REEL.json"""
import argparse, hashlib, json, os, re, subprocess, sys, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent)); sys.dont_write_bytecode = True
import cv2
import numpy as np
from timeline import Timeline, ReelError, plain
from engine import Shot, render_shot, captions, cache_dir
import sound
SAFE = (.12, .80)      # Instagram covers what is above and below


def report(tl):
    """Problems a viewer would notice, found before rendering."""
    bad, note = [], list(tl.notes); T = captions(tl) + tl.d.get("text", [])
    for s in tl.shots:
        d = s["end"] - s["start"]; m = tl.media[s["clip"]]
        if s["transition"]["type"] != "cut" and d < .55: note.append(f"shot '{s['id']}' is {d:.2f}s: too short for its move to settle")
        if not s.get("sync") and d > 3.2 and not s.get("relight") and not any(e.get("shot") == s["id"] for e in tl.d.get("graphics", [])): note.append(f"shot '{s['id']}' holds {d:.1f}s with nothing new happening")
    if tl.grid is not None:
        off = [abs(s["start"] - tl.snap(s["start"])) for s in tl.shots[1:] if not s.get("sync")]
        if off and np.mean([o < .05 for o in off]) < .7: note.append(f"only {sum(o < .05 for o in off)} of {len(off)} cutaway cuts are on a beat")
    for e in T:
        a = tl.T(e["at"]); y = e.get("y", .5)
        if e.get("space") != "scene" and "quad" not in e and not SAFE[0] <= y <= SAFE[1]: note.append(f"text '{e['text']}' at y {y} is under Instagram's buttons (keep {SAFE[0]} to {SAFE[1]})")
        b = tl.T(e["until"]) if "until" in e else tl.shot_at(a + .01)["end"]
        if b - a < .22: note.append(f"text '{e['text']}' shows for only {b - a:.2f}s")
        if b <= a: bad.append(f"text '{e['text']}' ends before it starts")
    first = min((tl.T(e["at"]) for e in T), default=None)
    if first is None: note.append('no words on screen at all')
    elif first > .6: note.append(f"first words on screen at {first:.1f}s: a silent viewer needs them by 0.5s")
    for e in tl.d.get("graphics", []):
        if e["type"] in ("bars", "trend") and not e.get("source"): bad.append(f"{e['type']} '{e.get('title', '')}' has no source: every figure needs one")
        if e["type"] in ("towers", "grow") and not any(re.search("impression|render|illustrat", x["text"], re.I) for x in T): bad.append("a build is shown with no 'Artist's impression' label")
    silent, last = 0, 0.0
    for v in sorted(tl.voice.values(), key=lambda v: v["start"]): silent = max(silent, v["start"] - last); last = v["end"]
    if tl.voice and silent > 5: note.append(f"{silent:.1f}s with nobody speaking: put a number, a map or a claim there, or cut it")
    return bad, note


def look(tl, times, out, scale=.5):
    by = {}
    for t in times: n = min(int(round(t * tl.fps)), tl.shots[-1]["n1"] - 1); by.setdefault(next(i for i, s in enumerate(tl.shots) if s["n0"] <= n < s["n1"]), []).append(n)
    ims = []
    for i, ns in by.items():
        sh = Shot(tl, i, scale)
        for n in sorted(ns): im = sh.frame(n).copy(); cv2.rectangle(im, (0, 0), (150, 34), (0, 0, 0), -1); cv2.putText(im, f"{n / tl.fps:.2f} {tl.shots[i]['id']}", (4, 25), 0, .75, (0, 255, 255), 2, 16); ims.append(im)
        sh.close()
    c = min(6, len(ims)); ims += [np.zeros_like(ims[0])] * (-len(ims) % c); cv2.imwrite(str(out), np.vstack([np.hstack(ims[r:r + c]) for r in range(0, len(ims), c)]), [1, 88])


def signature(tl, i, scale, fps):
    """Shots are kept, so changing one line of text renders only the shots it touches."""
    s = tl.shots[i]; near = lambda a, b: a < s["end"] and b > s["start"]; clean = lambda x: {k: v for k, v in x.items() if k != "src"}
    text = [e | {"_a": tl.T(e["at"]), "_b": tl.T(e["until"]) if "until" in e else tl.shot_at(tl.T(e["at"]) + .01)["end"]} for e in captions(tl) + tl.d.get("text", []) + tl.d.get("graphics", [])]
    text = [e for e in text if near(e["_a"], e["_b"]) or e.get("shot") == s["id"]]; mv = [[tl.T(m["at"]) for m in s.get("moves", [])], tl.T((s.get("relight") or {}).get("at"))]
    code = b"".join((Path(__file__).parent / f).read_bytes() for f in ("engine.py", "layers.py", "camera.py", "timeline.py", "matte.swift")); c = tl.media[s["clip"]]["file"]
    prev = clean(tl.shots[i - 1]) if i and s["transition"]["type"] in ("slide", "match") else 0
    return hashlib.sha1(code + json.dumps([clean(s), prev, tl.shots[i + 1]["transition"] if i + 1 < len(tl.shots) else 0, text, mv, float(s["src"].sum()), str(c), c.stat().st_mtime, tl.media[s["clip"]].get("grade"), tl.d.get("grade"), tl.d.get("brand"), tl.d.get("stabilize"), tl.w, tl.fps, scale, fps], sort_keys=True, default=str).encode()).hexdigest()[:16]


def render(tl, draft, out, jobs):
    t = time.time(); scale, fps = (.5, 30) if draft else (1.0, tl.fps); w = cache_dir(tl); todo, parts = [], []
    if any(e.get("behind") for e in tl.d.get("text", [])): from engine import matte_tool; matte_tool(tl)
    for i, s in enumerate(tl.shots):
        f = w / f"shot-{signature(tl, i, scale, fps)}.mp4"; parts.append(f)
        if not f.exists(): todo.append((str(tl.path), i, scale, fps, str(f)))
    print(f"{len(tl.shots)} shots, {len(todo)} to draw, {tl.end:.1f}s", flush=True); wav = w / "mix.wav"
    with ProcessPoolExecutor(jobs) as ex:
        for name, up in ex.map(render_shot, sorted(todo, key=lambda a: tl.shots[a[1]]["n0"] - tl.shots[a[1]]["n1"])): print(f"  {name} done at {time.time() - t:.0f}s" + (f"  (clip enlarged {up:.1f}x: will look soft)" if up > 1.35 else ""), flush=True)
    print("  sound:", sound.mix(tl, wav), flush=True); lst = w / "parts.txt"; lst.write_text("".join(f"file '{p}'\n" for p in parts))
    out = Path(out) if out else tl.dir / (tl.path.stem + ("-draft" if draft else "") + ".mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-i", str(wav), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", str(out)], check=True)
    print(f"{out}  ({out.stat().st_size / 1e6:.0f} MB, {time.time() - t:.0f}s)"); return out


def verify(tl, f):
    c = cv2.VideoCapture(str(f)); fps, n, w, h = c.get(5), int(c.get(7)), int(c.get(3)), int(c.get(4)); ok = True
    def line(good, s): nonlocal ok; ok &= good; print(("ok     " if good else "CHECK  ") + s)
    draft = w < tl.w; parts = [cache_dir(tl) / f"shot-{signature(tl, i, .5 if draft else 1.0, 30 if draft else tl.fps)}.mp4" for i in range(len(tl.shots))]; made = Path(f).stat().st_mtime
    line(all(p.exists() and p.stat().st_mtime <= made for p in parts) and tl.path.stat().st_mtime <= made, "made from the reel as it is now (if not: render again)")
    line(abs(n / fps - tl.end) < .1, f"length {n / fps:.2f}s, planned {tl.end:.2f}s"); line(w * 16 == h * 9, f"{w}x{h} at {fps:.0f} fps"); prev = None; dark, dup, diff = [], 0, []
    for i in range(n):
        g, im = c.read()
        if not g: break
        s = cv2.resize(im, (90, 160), interpolation=cv2.INTER_AREA).astype(np.float32)
        if s.mean() < 5: dark.append(i / fps)
        if prev is not None: d = float(np.abs(s - prev).mean()); diff.append(d); dup += d < .02
        prev = s
    line(not dark, f"black frames: {len(dark)}" + (f", first at {dark[0]:.2f}s" if dark else "")); line(dup < n * .12, f"frames with no movement at all: {dup} of {n}")
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(f), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True).stderr.split("Integrated loudness:")[-1]
    i, p = float(r.split("I:")[1].split("LUFS")[0]), float(r.split("Peak:")[1].split("dBFS")[0]); line(abs(i - tl.d.get("loudness", -14)) < 1.2, f"loudness {i:.1f} LUFS"); line(p <= -.8, f"true peak {p:.1f} dBTP")
    if tl.grid is not None: cut = [abs(s["start"] - tl.snap(s["start"])) * 1000 for s in tl.shots[1:]]; print(f"info   cuts within 50 ms of a beat: {sum(x < 50 for x in cut)} of {len(cut)}")
    return ok


def main():
    a = argparse.ArgumentParser(); a.add_argument("do", choices=["check", "look", "render", "verify"]); a.add_argument("reel"); a.add_argument("--at", nargs="*"); a.add_argument("--draft", action="store_true"); a.add_argument("-o"); a.add_argument("--jobs", type=int, default=max(2, min(6, (os.cpu_count() or 4) - 3))); a = a.parse_args()
    try:
        tl = Timeline(a.reel)
        if a.do == "verify": f = a.o or tl.dir / (tl.path.stem + ("-draft" if a.draft else "") + ".mp4"); sys.exit(0 if verify(tl, f) else 1)
        bad, note = report(tl)
        for s in tl.shots if a.do == "check" else []: print(f"{s['start']:6.2f} {s['end']:6.2f}  {s['id']:<12} {s['clip']:<14} {s['transition']['type']:<10} clip {s['src'][0]:.2f}-{s['src'][-1]:.2f}" + ("" if tl.grid is None else f"  beat {(s['start'] - tl.snap(s['start'])) * 1000:+.0f} ms"))
        for x in note: print("note:", x)
        for x in bad: print("ERROR:", x)
        if bad and a.do == "render": sys.exit(2)
        if a.do == "look": look(tl, [tl.T(x if not re.fullmatch(r"[\d.]+", x) else float(x)) for x in a.at] if a.at else [s["start"] + (s["end"] - s["start"]) * q for s in tl.shots for q in (.12, .6)], a.o or cache_dir(tl) / "look.jpg"); print(a.o or cache_dir(tl) / "look.jpg")
        if a.do == "render": render(tl, a.draft, a.o, a.jobs)
        if a.do == "check": sys.exit(2 if bad else 0)
    except (ReelError, ValueError) as e: sys.exit(f"ERROR: {e}")


if __name__ == "__main__": main()
