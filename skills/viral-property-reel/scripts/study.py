# /// script
# requires-python = ">=3.11,<3.14"
# dependencies = ["numpy", "opencv-python-headless>=4.9"]
# ///
"""Study a reference reel frame by frame.   uv run study.py VIDEO OUT_FOLDER [--zoom 5.7 8.7]
Writes picture sheets, every camera move with its strength, exposure flashes and blur. --zoom makes a near frame-by-frame sheet of one moment."""
import argparse, json, os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import cv2, numpy as np


def sheet(v, out, a, b, n=40, cols=10, w=190):
    c = cv2.VideoCapture(v); F = c.get(5); want = np.linspace(a, b, n, endpoint=False); c.set(1, int(a * F)); i, k, T = int(a * F), 0, []
    while k < n and c.grab():
        if i >= round(want[k] * F):
            im = c.retrieve()[1]; im = cv2.resize(im, (w, int(im.shape[0] * w / im.shape[1])), interpolation=cv2.INTER_AREA); cv2.rectangle(im, (0, 0), (66, 20), (0, 0, 0), -1); cv2.putText(im, f"{i / F:.2f}", (3, 15), 0, .5, (0, 255, 255), 1, 16); T.append(im); k += 1
        i += 1
    if T: T += [np.zeros_like(T[0])] * (-len(T) % cols); cv2.imwrite(str(out), np.vstack([np.hstack(T[r:r + cols]) for r in range(0, len(T), cols)]), [1, 86])
    return str(out)


def motion(v, a, b):
    c = cv2.VideoCapture(v); F = c.get(5); c.set(1, int(a * F)); p, small, R = None, None, []
    for i in range(int(a * F), int(b * F)):
        ok, im = c.read()
        if not ok: break
        s = cv2.resize(im, (270, 480), interpolation=cv2.INTER_AREA); g = cv2.cvtColor(s, cv2.COLOR_BGR2GRAY); r = [i / F, 0, 0, 0, 0, float(g.mean()), float(cv2.Laplacian(g, 6).var()), 0 if small is None else float(cv2.absdiff(s, small).mean())]
        if p is not None:
            q = cv2.goodFeaturesToTrack(p, 250, .01, 8)
            if q is not None and len(q) > 12:
                n, st, _ = cv2.calcOpticalFlowPyrLK(p, g, q, None, winSize=(31, 31), maxLevel=4); m = st[:, 0] == 1
                M, inl = cv2.estimateAffinePartial2D(q[m], n[m], ransacReprojThreshold=2) if m.sum() > 12 else (None, None)
                if M is not None and inl.mean() > .4: t = M @ np.array([135, 240, 1.]); r[1:5] = (float(np.hypot(M[0, 0], M[1, 0])) - 1) * 100, float(t[0] - 135) / 2.7, float(t[1] - 240) / 4.8, float(np.degrees(np.arctan2(M[1, 0], M[0, 0])))
        R.append(r); p, small = g, s
    return R


def events(R, F):
    """Fast moves, flashes and cuts, in words."""
    A = np.array(R); k = 60 / F; E = []; i = 0
    speed = np.abs(A[:, 1]) / 1.0 + np.abs(A[:, 2]) / 1.5 + np.abs(A[:, 3]) / 1.5 + np.abs(A[:, 4]) / .6; busy = (speed > .9 / k * 1.0) | (A[:, 6] < .22 * np.median(A[:, 6]))
    while i < len(A):
        if not busy[i]: i += 1; continue
        j = i
        while j < len(A) and busy[max(i, j):j + max(2, int(F * .06))].any(): j += 1
        s = A[i:j]
        if len(s) >= 3:
            z, x, y, r = np.exp(np.log1p(s[:, 1] / 100).sum()), s[:, 2].sum(), s[:, 3].sum(), s[:, 4].sum(); cut = s[s[:, 7].argmax()]; hard = cut[7] > 24
            what = [w for ok, w in ((z > 1.12, f"zoom in x{z:.2f}"), (z < .9, f"zoom out x{z:.2f}"), (abs(x) > 18, f"pan {x:+.0f}% of width"), (abs(y) > 14, f"tilt {y:+.0f}% of height"), (abs(r) > 4, f"roll {r:+.0f} deg")) if ok]
            fl = s[:, 5].max() - np.median(A[max(0, i - int(F * .3)):i + 1, 5])
            if what or hard: E.append(f"{s[0, 0]:6.2f}-{s[-1, 0]:6.2f}  {'CUT at %.2f  ' % cut[0] if hard else ''}{', '.join(what)}{'  flash +%d' % fl if fl > 25 else ''}{'  heavy blur' if s[:, 6].min() < .15 * np.median(A[:, 6]) else ''}")
        i = max(j, i + 1)
    return E


def main():
    a = argparse.ArgumentParser(); a.add_argument("video"); a.add_argument("out"); a.add_argument("--zoom", nargs=2, type=float); a = a.parse_args(); o = Path(a.out); o.mkdir(parents=True, exist_ok=True)
    c = cv2.VideoCapture(a.video); F, n = c.get(5), c.get(7); D = n / F
    if a.zoom: return print(sheet(a.video, o / f"zoom-{a.zoom[0]:.2f}.jpg", *a.zoom))
    J = min(6, os.cpu_count() or 4); q = np.linspace(0, D, max(J, int(D / 10)) + 1)
    with ProcessPoolExecutor(J) as ex:
        S = [ex.submit(sheet, a.video, o / f"sheet-{i + 1}.jpg", t, min(t + 15, D)) for i, t in enumerate(np.arange(0, D, 15))]; M = [ex.submit(motion, a.video, x, y) for x, y in zip(q[:-1], q[1:])]; R = sum((m.result() for m in M), []); S = [s.result() for s in S]
    (o / "motion.json").write_text(json.dumps(dict(columns=["seconds", "zoom % per frame", "x %", "y %", "roll", "brightness", "sharpness", "change"], rows=[[round(v, 3) for v in r] for r in R]))); E = events(R, F); (o / "moves.txt").write_text("\n".join(E))
    print(f"{D:.1f}s at {F:.0f} fps\n" + "\n".join(E) + "\n" + "\n".join(S))


if __name__ == "__main__": main()
