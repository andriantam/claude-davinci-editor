# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "opencv-python-headless>=4.9", "pillow>=10.1", "soundfile"]
# ///
"""A live progress bar for a render that is already running. It only reads files, so it never slows or disturbs the render.

    uv run progress.py REEL.json [--draft] [--once]
"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from timeline import Timeline
from engine import cache_dir
from reel import signature


def main():
    a = [x for x in sys.argv[1:] if x[:2] != "--"]; draft, once = "--draft" in sys.argv, "--once" in sys.argv
    tl = Timeline(a[0]); w = cache_dir(tl); out = tl.dir / (tl.path.stem + ("-draft" if draft else "") + ".mp4"); scale, fps = (.5, 30) if draft else (1.0, tl.fps)
    shots = [(w / f"shot-{signature(tl, i, scale, fps)}.mp4", s["end"] - s["start"]) for i, s in enumerate(tl.shots)]; total = sum(d for _, d in shots)
    seen = []
    while True:
        done = [(f, d) for f, d in shots if f.exists()]; ready = sum(d for _, d in done); rate = sum(f.stat().st_size for f, _ in done) / ready if ready else 5e6
        part = 0
        for f, d in shots:      # shots being drawn now: judged by size, so this is an estimate
            p = Path(str(f) + ".part.mp4")
            if f not in [x for x, _ in done] and p.exists(): part += min(p.stat().st_size / rate, d * .95)
        joined = len(done) == len(shots) and out.exists() and out.stat().st_mtime >= max(f.stat().st_mtime for f, _ in shots)
        x = 1.0 if joined else min((ready + part) / total, .99); seen = (seen + [(time.time(), x)])[-40:]
        v = (x - seen[0][1]) / max(seen[-1][0] - seen[0][0], 1); left = f"about {(1 - x) / v / 60:.1f} min left" if v > 0 and len(seen) > 5 and not joined else ""
        n = round(x * 40); line = f"[{'█' * n}{'░' * (40 - n)}] {x * 100:3.0f}%  {len(done)} of {len(shots)} shots  {'finished' if joined else left}"
        print(line if once else f"\r\033[K{line}", end="\n" if once or joined else "", flush=True)
        if once or joined: return
        time.sleep(2)


if __name__ == "__main__": main()
