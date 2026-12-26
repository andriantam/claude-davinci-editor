"""Timeline: reads reel.json and turns every time expression into seconds in the finished reel.

A time is a number (seconds), or a string:
  "b12"           beat 12 of the music          "bar3"        first beat of bar 3 (bars count from 0)
  "v1:matters"    when that word is said        "v1:the#2"    its second occurrence     "v1:gallery.end"
  "v1.start"      a voice line starts / .end    "s3.start"    a shot starts / .end
Add "+0.1" or "-0.2" to any of them, and "~" at the end to snap to the nearest beat ("v1:matters~").
"""
import json, re, subprocess
from pathlib import Path
import numpy as np

IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}
TRANSITIONS = {"cut", "push", "pull", "pullpush", "whip-left", "whip-right", "whip-up", "whip-down", "spin", "slide", "flash", "match"}


class ReelError(ValueError):
    pass


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], capture_output=True, text=True)
    if out.returncode:
        raise ReelError(f"Not readable: {path}")
    d = json.loads(out.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    info = dict(duration=float(d["format"].get("duration") or 0), audio=a is not None, image=Path(path).suffix.lower() in IMAGES)
    if v:
        w, h = v["width"], v["height"]
        turn = next((x["rotation"] for x in v.get("side_data_list", []) if "rotation" in x), 0)
        if abs(int(turn)) % 180 == 90:
            w, h = h, w
        n, m = (v.get("avg_frame_rate") or "30/1").split("/")
        n, m = (n, m) if float(m) and float(n) else (v.get("r_frame_rate") or "30/1").split("/")
        info.update(w=w, h=h, fps=float(n) / float(m or 1) or 30.0, matrix=v.get("color_space"),
                    hdr={"smpte2084": "HDR PQ", "arib-std-b67": "HDR HLG"}.get(v.get("color_transfer")))
    return info


def plain(w):
    return re.sub(r"[^\w]", "", w.lower())


class Timeline:
    def __init__(self, path, probe_media=True):
        self.path = Path(path).expanduser().resolve()
        self.dir = self.path.parent
        self.d = d = json.loads(self.path.read_text())
        self.w, self.h = d.get("canvas", [1080, 1920])
        self.fps = d.get("fps", 60)
        self.notes = []
        self.media = {}
        for k, m in d.get("media", {}).items():
            p = self.file(m["path"])
            if not p.is_file():
                raise ReelError(f"media '{k}': file not found: {p}")
            self.media[k] = {**m, "file": p, **(probe(p) if probe_media else {})}
        self.voice, self.shots, self.grid = {}, [], None
        self._voice()
        self._grid()
        self._shots()
        if d.get("stacks"):
            from stack import expand
            expand(self)

    def file(self, p):
        p = Path(p).expanduser()
        return p if p.is_absolute() else self.dir / p

    # ---- voice and words
    def _voice(self):
        cache = {}
        end = 0.0
        for i, v in enumerate(self.d.get("voice", [])):
            vid = v.get("id", f"v{i + 1}")
            if v["clip"] not in self.media:
                raise ReelError(f"voice '{vid}': no media called '{v['clip']}'")
            at = self.T(v.get("at", end + v.get("gap", 0)))
            words = []
            wf = self.media[v["clip"]].get("words")
            if wf:
                if wf not in cache:
                    raw = json.loads(self.file(wf).read_text())
                    raw = raw.get("words", raw) if isinstance(raw, dict) else raw
                    cache[wf] = [(x["w"], x["s"], x["e"]) if isinstance(x, dict) else (x[0], x[1], x[2]) for x in raw]
                words = [(w, at + s - v["in"], at + e - v["in"]) for w, s, e in cache[wf] if s >= v["in"] - .12 and e <= v["out"] + .25]
            self.voice[vid] = dict(v, id=vid, start=at, end=at + v["out"] - v["in"], words=words)
            end = self.voice[vid]["end"]

    def _grid(self):
        m = self.d.get("music") or {}
        bpm, first = m.get("bpm") or self.d.get("bpm"), m.get("first_beat", 0.0)
        self.music_shift = 0.0
        if m:
            self.music_shift = m["hit"] - self.T(m["lands"]) if "lands" in m else m.get("in", 0.0)   # music second at reel 0
        if bpm:
            step = 60.0 / bpm
            beats = [first + i * step for i in range(-8, 4000)]
            if m.get("beats"):                       # measured beats win over a constant tempo
                beats = json.loads(self.file(m["beats"]).read_text())["beats"]
            g = np.array(beats) - self.music_shift
            self.grid = g[g > -step * .25]
            self.beat = step

    def snap(self, t):
        return float(self.grid[np.abs(self.grid - t).argmin()]) if self.grid is not None and len(self.grid) else t

    def T(self, x):
        if x is None or isinstance(x, (int, float)):
            return x
        s = x.strip()
        snap = s.endswith("~")
        s = s.rstrip("~")
        m = re.match(r"^(.*?)([+-]\d*\.?\d+)?$", s)
        base, off = m.group(1), float(m.group(2) or 0)
        t = self._base(base, x) + off
        return self.snap(t) if snap else t

    def _base(self, b, whole):
        if b == "":
            return 0.0
        if re.fullmatch(r"\d*\.?\d+", b):
            return float(b)
        k = re.fullmatch(r"(b|bar)(\d+)", b)
        if k:
            if self.grid is None:
                raise ReelError(f"'{whole}': there is no beat grid. Give music.bpm and music.first_beat (scripts/beats.py measures them)")
            i = int(k.group(2)) * (4 if k.group(1) == "bar" else 1)
            if i >= len(self.grid):
                raise ReelError(f"'{whole}': the music has only {len(self.grid)} beats")
            return float(self.grid[i])
        if ":" in b:
            vid, w = b.split(":", 1)
            if vid not in self.voice:
                raise ReelError(f"'{whole}': no voice line '{vid}'")
            tail = w.endswith(".end")
            w = w[:-4] if tail else w
            w, _, nth = w.partition("#")
            hits = [x for x in self.voice[vid]["words"] if plain(x[0]) == plain(w)]
            n = int(nth or 1)
            if len(hits) < n:
                raise ReelError(f"'{whole}': '{w}' is not heard in {vid}. Heard: {' '.join(x[0] for x in self.voice[vid]['words'])}")
            return hits[n - 1][2 if tail else 1]
        if "." in b:
            name, edge = b.rsplit(".", 1)
            o = self.voice.get(name) or next((s for s in self.shots if s["id"] == name), None)
            if o and edge in ("start", "end"):
                return o[edge]
        raise ReelError(f"Cannot read the time '{whole}'")

    # ---- shots
    def _shots(self):
        raw, end = self.d.get("shots", []), 0.0
        if not raw:
            raise ReelError("No shots")
        starts = []
        for i, s in enumerate(raw):             # starts first, so a shot may end where the next begins
            s = dict(s, id=s.get("id", f"s{i + 1}"))
            start = self.T(s["start"]) if "start" in s else end
            if "end" in s: end = self.T(s["end"])
            elif "beats" in s:
                if self.grid is None: raise ReelError(f"shot '{s['id']}': 'beats' needs a beat grid")
                j = int(np.abs(self.grid - start).argmin()) + s["beats"]
                end = float(self.grid[min(j, len(self.grid) - 1)])
            elif "dur" in s: end = start + s["dur"]
            elif i + 1 < len(raw) and "start" in raw[i + 1]: end = self.T(raw[i + 1]["start"])
            else: raise ReelError(f"shot '{s['id']}': give end, dur or beats")
            s["start"], s["end"] = start, end
            if i and abs(start - self.shots[-1]["end"]) > 1e-6:
                self.shots[-1]["end"] = start   # no gaps and no overlaps: the later start wins
            self.shots.append(s)
        for i, s in enumerate(self.shots):
            if s["end"] - s["start"] < 2 / self.fps: raise ReelError(f"shot '{s['id']}' has no length ({s['start']:.2f} to {s['end']:.2f})")
            if s["clip"] not in self.media: raise ReelError(f"shot '{s['id']}': no media called '{s['clip']}'")
            tr = s.get("transition", "cut")
            s["transition"] = tr = {"type": tr} if isinstance(tr, str) else tr
            if tr["type"] not in TRANSITIONS: raise ReelError(f"shot '{s['id']}': unknown transition '{tr['type']}'. Use: {', '.join(sorted(TRANSITIONS))}")
            if s.get("sync"):
                v = self.voice.get(s["sync"])
                if not v: raise ReelError(f"shot '{s['id']}': no voice line '{s['sync']}'")
                s["in"] = v["in"] + s["start"] - v["start"]
                if s["in"] < 0:
                    raise ReelError(f"shot '{s['id']}': starts {-s['in']:.2f}s before the clip begins")
            s.setdefault("in", 0.0)
            s["n0"], s["n1"] = round(s["start"] * self.fps), round(s["end"] * self.fps)
            s["src"] = self.source_times(s)
            m = self.media[s["clip"]]
            if not m.get("image") and m.get("duration") and s["src"][-1] > m["duration"] + .05:
                self.notes.append(f"shot '{s['id']}' runs {s['src'][-1] - m['duration']:.2f}s past the end of its clip: the last frame will hold")
        self.end = self.shots[-1]["end"]

    def source_times(self, s):
        """Clip seconds shown on every frame of the shot, with speed ramps and freezes."""
        n, f = s["n1"] - s["n0"], self.fps
        t = np.arange(n) / f
        D = n / f
        sp = s.get("speed", 1.0)
        if isinstance(sp, dict):                # fast at both ends, slow in the middle: hides the cut, shows the picture
            fast, slow, a = sp.get("fast", 4.0), sp.get("slow", .5), sp.get("ease", .14)
            v = slow + (fast - slow) * ((np.exp(-t / a) if sp.get("in", True) else 0) + (np.exp(-(D - t) / a) if sp.get("out", True) else 0))
        else:
            v = np.full(n, float(sp))
        fz = s.get("freeze")
        if fz:
            a = self.T(fz["at"]) - s["start"]
            b, e = a + fz.get("dur", .5), fz.get("ease", .12)
            v = v * (1 - np.clip((t - a + e) / e, 0, 1) * np.clip((b + e - t) / e, 0, 1))
        return s["in"] + np.concatenate([[0], np.cumsum(v)[:-1]]) / f

    def shot_at(self, t):
        return next((s for s in self.shots if s["start"] <= t < s["end"]), self.shots[-1])
