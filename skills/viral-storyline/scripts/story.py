# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26"]
# ///
"""Story first, effects last.

    uv run story.py lines   WORDS_FOLDER     every sentence that was said, with its clip and seconds
    uv run story.py check   story.json       quotes, clean cuts, structure, breath, holds, moves
    uv run story.py read    story.json       the words alone, then the titles alone
    uv run story.py script  story.json       writes script.md
    uv run story.py reel    story.json       writes reel.json for the viral-property-reel engine
    uv run story.py measure reel.json        what an existing cut does: holds, pauses, moves, titles
"""
import json, re, statistics, subprocess, sys
from pathlib import Path

PARTS = ("hook", "intro", "story", "cta"); LINKS = ("so", "but", "because", "and"); NEED = ("felt", "specific", "open", "true", "quick")
CAMERA = ("zoom", "focus", "moves", "drift", "hits", "anchor", "grade", "transition", "stabilize", "smooth", "speed", "freeze", "relight", "id")
norm = lambda s: re.sub(r"[^\w]", "", str(s).lower().replace("’", "'"))
flat = lambda s: [w for w in (norm(x) for x in re.split(r"[\s\-]+", str(s))) if w]


class StoryError(Exception): pass


class Story:
    """A story file with every time worked out in film seconds."""

    def __init__(self, path):
        self.path = Path(path).resolve(); self.dir = self.path.parent; self.d = json.loads(self.path.read_text()); self.beats = self.d.get("beats", []); self._w = {}
        t = 0.0
        for n, b in enumerate(self.beats):
            b.setdefault("id", f"beat{n + 1}"); b["start"] = t; t += b.get("lead", 0.0)
            for i, s in enumerate(b.setdefault("say", [])):
                if s.get("clip") not in self.d.get("media", {}): raise StoryError(f"beat '{b['id']}': no clip called '{s.get('clip')}' in media")
                if s["out"] <= s["in"]: raise StoryError(f"beat '{b['id']}' line {i}: it ends before it starts")
                t += s.get("gap", .35) if i else 0; s["start"], s["id"] = t, f"{b['id']}{i}"; t += s["out"] - s["in"]; s["end"] = t
            b["voice_end"] = t; t += b.get("breath", .35); b["end"] = t
        self.end = t; self.shots = []
        for n, b in enumerate(self.beats):
            for i, s in enumerate(b.get("shots", [])):
                s["start"] = max(0.0, self.at(b, s.get("from", 0))) if n or i else 0.0
                s["beat"], s["name"] = b, s.get("id", f"{b['id']}-{i + 1}"); self.shots.append(s)
        for a, z in zip(self.shots, self.shots[1:]):
            if z["start"] <= a["start"]: raise StoryError(f"shot '{z['name']}' starts before or with '{a['name']}'")
        for a, z in zip(self.shots, [*self.shots[1:], {"start": self.end}]): a["end"] = z["start"]

    def file(self, p): p = Path(p).expanduser(); return p if p.is_absolute() else self.dir / p

    def words(self, clip):
        """[[word as it should be shown, start, end]] for a clip, with misheard words put right."""
        if clip not in self._w:
            m = self.d["media"][clip]; heard = {norm(k): v for k, v in {**self.d.get("heard", {}), **m.get("heard", {})}.items()}
            if "words" not in m: raise StoryError(f"clip '{clip}' is quoted but has no words file")
            r = []
            for w, a, z in json.loads(self.file(m["words"]).read_text()):
                tail = re.search(r"[.,?!]*$", w).group(); r.append([heard[norm(w)] + tail if norm(w) in heard else w, a, z])
            self._w[clip] = r
        return self._w[clip]

    def said(self, s):
        """The words inside a line, held to the line's own edges."""
        r = [[w, max(a, s["in"]), min(z, s["out"])] for w, a, z in self.words(s["clip"]) if z > s["in"] + .05 and a < s["out"] - .05]
        return [x for x in r if x[2] - x[1] > .03]

    def at(self, b, x):
        """Film seconds from: seconds into the beat, "end", or "0:word" with +/-."""
        if isinstance(x, (int, float)): return b["start"] + x
        m = re.fullmatch(r"(end|say|(\d+):([^+]+?)(#\d+)?)?\s*([+-]\s*[\d.]+)?", str(x).strip())
        if not m or not m[0]: raise StoryError(f"beat '{b['id']}': cannot read the time '{x}'")
        off = float((m[5] or "0").replace(" ", ""))
        if m[1] == "end": return b["end"] + off
        if m[1] == "say": return b["voice_end"] + off
        if not m[2]: return b["start"] + off
        if int(m[2]) >= len(b["say"]): raise StoryError(f"beat '{b['id']}': there is no line {m[2]}")
        s = b["say"][int(m[2])]; hit = [w for w in self.said(s) if norm(w[0]) == norm(m[3])]; k = int(m[4][1:]) - 1 if m[4] else 0
        if len(hit) <= k: raise StoryError(f"beat '{b['id']}': '{m[3]}' is not said in line {m[2]}. Said: {' '.join(w[0] for w in self.said(s))}")
        return s["start"] + hit[k][1] - s["in"] + off


def quiet(path, a, z):
    """Is each end of a line in a gap of the sound? Gives, for start and end, None when it is, or the nearest quiet time."""
    import numpy as np
    pad = .3; t0 = max(0, a - pad); raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t0:.3f}", "-t", f"{z + pad - t0:.3f}", "-i", str(path), "-vn", "-af", "highpass=f=150", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.float32); e = 20 * np.log10(np.sqrt((x[:len(x) // 160 * 160].reshape(-1, 160) ** 2).mean(1)) + 1e-7) if len(x) > 1600 else None
    if e is None: return [None, None]
    lo, hi = np.percentile(e, 4), np.percentile(e, 90); low = e < lo + (hi - lo) * .5; r = []
    # A pause lasts 0.07s or more. Shorter dips are the closed lips inside a word, such as the t in "firstly".
    edge = np.flatnonzero(np.diff(np.r_[0, low.astype(int), 0])); ok = np.zeros(len(e), bool)
    for i, j in zip(edge[::2], edge[1::2]):
        if j - i >= 7 or i == 0 or j == len(e): ok[i:j] = True
    for q in (a, z):
        i = min(max(int((q - t0) * 100), 0), len(e) - 1); near = [j for j in range(max(0, i - 25), min(len(e), i + 26)) if ok[max(0, j - 1):j + 2].all()]
        r.append(None if ok[max(0, i - 2):i + 3].any() else (t0 + min(near, key=lambda j: abs(j - i)) / 100 if near else -1))
    return r


def check(st, sound=True):
    """Two lists: what is wrong, and what is probably wrong. House numbers: see reference/pacing.md."""
    d, B, bad, warn = st.d, st.beats, [], []
    for k in ("viewer", "question", "answer", "idea"):
        if not str(d.get(k, "")).strip(): bad.append(f"'{k}' is empty: the story is not found yet")
    # hooks
    H = d.get("hooks", []); used = [h for h in H if h.get("used")]
    if len(H) < 5: bad.append(f"{len(H)} hooks written: write at least five, then choose")
    if len({h.get("type") for h in H}) < 3: warn.append("the hooks are all of one or two types: try others")
    if len(used) != 1: bad.append("mark exactly one hook as used")
    for h in used:
        sc = h.get("score", {}); total = sum(sc.get(k, 0) for k in NEED)
        if sc.get("true", 0) == 0: bad.append("the chosen hook is not proved by the film")
        if total < 8: bad.append(f"the chosen hook scores {total} of 10: below 8, write more")
        if B and B[0]["say"] and flat(h.get("text")) != flat(" ".join(s.get("words", "") for s in B[0]["say"])): bad.append("the chosen hook is not what the first beat says")
    # structure
    order = [PARTS.index(b["part"]) if b.get("part") in PARTS else -1 for b in B]
    if -1 in order: bad.append(f"every beat needs a part: {', '.join(PARTS)}")
    elif order != sorted(order): bad.append("the parts are out of order: hook, intro, story, cta")
    for p in PARTS:
        if not any(b.get("part") == p for b in B): bad.append(f"no {p}")
    links = [b.get("link") for b in B[1:]]
    for b in B[1:]:
        if b.get("link") not in LINKS: bad.append(f"beat '{b['id']}': say how it follows: {', '.join(LINKS)}")
    if links and "but" not in links: bad.append("nothing turns: no beat is joined by 'but'")
    if links and links.count("and") > len(links) / 3: warn.append(f"{links.count('and')} of {len(links)} beats are joined by 'and': it reads like a list")
    ans = [b for b in B if b.get("answers")]; cost = [b for b in B if b.get("job") == "cost"]
    if len(ans) != 1: bad.append("mark the one beat that answers the question with \"answers\": true")
    elif ans[0]["start"] < st.end * .5: warn.append("the question is answered in the first half: nothing left to stay for")
    if not cost: warn.append("no cost: the honest catch is missing")
    elif ans and ans[0]["start"] < cost[-1]["start"]: warn.append("the answer comes before the cost: turn them round")
    for b in B:
        n = b["end"] - b["start"]
        if b.get("part") == "hook" and b["voice_end"] - b["start"] > 7: warn.append(f"the hook takes {b['voice_end'] - b['start']:.1f}s to say: aim for under 7")
    cta = sum(b["end"] - b["start"] for b in B if b.get("part") == "cta")
    if cta > 8.5: warn.append(f"the call to action lasts {cta:.1f}s: one action, under 8")
    if B and B[0]["say"] and B[0]["say"][0]["start"] > .4: warn.append(f"nobody speaks for the first {B[0]['say'][0]['start']:.1f}s")
    # quotes, and where the sound is cut
    lines = [(b, s) for b in B for s in b["say"]]
    for b, s in lines:
        a, z = flat(" ".join(w[0] for w in st.said(s))), flat(s.get("words", ""))
        if a != z: bad.append(f"beat '{b['id']}': the quote is not what is said. Written: {' '.join(z)} / Said: {' '.join(a)}")
    if sound:
        from concurrent.futures import ThreadPoolExecutor
        src = lambda s: st.file(d["media"][s["clip"]].get("sound") or d["media"][s["clip"]]["path"])
        with ThreadPoolExecutor(4) as ex: res = list(ex.map(lambda x: quiet(src(x[1]), x[1]["in"], x[1]["out"]), lines))
        for (b, s), r in zip(lines, res):
            for side, q in zip(("starts", "ends"), r):
                if q: warn.append(f"beat '{b['id']}': the line {side} inside a sound" + (f", nearest gap at {q:.2f}" if q > 0 else ", no gap near: use a longer line"))
    # breath
    talk = sum(s["end"] - s["start"] for _, s in lines); share = talk / st.end if st.end else 0; gaps = [(b, b["breath"] if "breath" in b else .35) for b in B[:-1]]
    if share > .88: bad.append(f"someone is speaking for {share:.0%} of the film: over 88% leaves no room to feel anything")
    if sum(g >= .8 for _, g in gaps) < 3: bad.append(f"{sum(g >= .8 for _, g in gaps)} real breaths (0.8s or more): at least three, after the hook, the reveal and the turn")
    if B and B[0].get("breath", .35) < .6: bad.append("no pause after the hook: the viewer needs a moment to answer it")
    for b, g in gaps:
        if g < .2: warn.append(f"beat '{b['id']}': only {g:.2f}s before the next one")
        if g > 3: warn.append(f"beat '{b['id']}': {g:.1f}s with nobody speaking: does the picture earn it?")
    for b, s in lines:
        if s is not b["say"][0] and s.get("gap", .35) < .2: warn.append(f"beat '{b['id']}': a {s['gap']:.2f}s pause between sentences sounds chopped")
    # pictures
    if not st.shots: bad.append("no shots yet"); return bad, warn
    L = [s["end"] - s["start"] for s in st.shots]; moves = trans = 0
    if statistics.median(L) < 2.5: bad.append(f"half the shots are under {statistics.median(L):.1f}s: aim for 3 to 5")
    for s, n in zip(st.shots, L):
        if not str(s.get("why", "")).strip(): bad.append(f"shot '{s['name']}': no reason written")
        if n < 1.2: warn.append(f"shot '{s['name']}' lasts {n:.1f}s: too short to see")
        if "face" not in s and s.get("clip") not in d["media"]: bad.append(f"shot '{s['name']}': no clip called '{s.get('clip')}'")
        k = len(s.get("moves", [])) + bool(s.get("drift")) + len(s.get("hits", [])); c = s.get("transition", "cut"); c = c if isinstance(c, str) else c.get("type")
        moves += k; trans += c != "cut"
        if (k or c != "cut") and not s.get("move_why"): bad.append(f"shot '{s['name']}': it moves with no reason (move_why)")
        if "face" in s:
            say = s["beat"]["say"]
            if s["face"] >= len(say): bad.append(f"shot '{s['name']}': the beat has no line {s['face']}"); continue
            v = say[s["face"]]; a, z = v["in"] + s["start"] - v["start"], v["in"] + s["end"] - v["start"]
            for w, p, q in st.words(v["clip"]):
                m = (p + q) / 2
                if a + .05 < m < z - .05 and not v["in"] - .05 <= m <= v["out"] + .05: warn.append(f"shot '{s['name']}': the mouth says \"{w.strip()}\" while we hear nothing"); break
            for o in say:
                if o is not v and o["start"] < s["end"] - .15 and o["end"] > s["start"] + .15: warn.append(f"shot '{s['name']}': the lips do not match line {say.index(o)}: give it its own shot")
    if moves > 2: bad.append(f"{moves} camera moves: at most two, on the moments that earn them")
    if trans > 1: bad.append(f"{trans} special transitions: at most one")
    T = [(b, t) for b in B for t in b.get("titles", [])]
    if len(T) > 1.5 * len(B): warn.append(f"{len(T)} titles in {len(B)} beats: about one each")
    for b, t in T:
        n = len(flat(t["text"])); hold = st.at(b, t.get("until", "end")) - st.at(b, t.get("at", 0))
        if n > 6: warn.append(f"title '{t['text']}': {n} words, six at most")
        if hold < 1.0 + .25 * n: warn.append(f"title '{t['text']}' shows for {hold:.1f}s: needs {1.0 + .25 * n:.1f}")
    for b in B:
        for k in stacks(st, b):
            words = [w for q in k["rows"] if "at" not in q for w in flat(q["text"])]; said = flat(" ".join(w[0] for w in st.said(b["say"][b["stacks"][0].get("line", 0) if len(b["say"]) == 1 else int(k["voice"][len(b["id"]):])]))) if b["say"] else []
            it = iter(said); lost = [w for w in words if w not in it]
            if lost: bad.append(f"beat '{b['id']}': the lettering says '{lost[0]}', which is not said there. Give the row an 'at' if it is a title")
            if sum(q.get("look") in ("key", "accent", "alert") for q in k["rows"]) > 1: warn.append(f"beat '{b['id']}': two key words in one stack: nothing stands out")
    return bad, warn


def stacks(st, b):
    """The beat's lettering with every time in film seconds and every name filled in, ready for the reel."""
    names = [s["name"] for s in st.shots if s["beat"] is b]; r = []
    for k in b.get("stacks", []):
        n = k.get("line", 0); x = {a: v for a, v in k.items() if a not in ("line", "from", "until", "shot", "rows")}
        if b["say"]: x["voice"] = b["say"][n]["id"]
        if "from" in k: x["from"] = round(st.at(b, k["from"]), 3)
        x["until"] = round(min(st.at(b, k.get("until", "end")), st.end), 3)
        if "shot" in k: x["shot"] = names[k["shot"]]
        x["rows"] = [{**w, **({"at": round(st.at(b, w["at"]), 3)} if "at" in w else {})} for w in k["rows"]]; r.append(x)
    return r


def facts(st):
    L = [s["end"] - s["start"] for s in st.shots]; talk = sum(s["end"] - s["start"] for b in st.beats for s in b["say"])
    return f"{st.end:.1f}s, {len(st.beats)} beats, {len(L)} shots, typical shot {statistics.median(L) if L else 0:.1f}s, speech {talk / st.end:.0%}, longest quiet {max([b.get('breath', .35) for b in st.beats], default=0):.1f}s"


def read(st):
    r = ["WORDS ONLY", ""]
    for b in st.beats: r += [f"[{b['link'].upper()}]" if b.get("link") else "", " ".join(s["words"] for s in b["say"]) or "(nobody speaks)", ""]
    r += ["TITLES ONLY", ""] + [" ".join(q["text"] for q in t["rows"]) if "rows" in t else t["text"] for b in st.beats for t in b.get("titles", []) + b.get("stacks", [])]
    return "\n".join(r)


def script(st):
    d = st.d; r = [f"# {d.get('title', '')}", "", f"**The idea:** {d.get('idea', '')}", "", f"**For:** {d.get('viewer', '')}  ", f"**Question the hook opens:** {d.get('question', '')}  ", f"**Answer the film gives:** {d.get('answer', '')}", "", facts(st), "",
                   "| Time | Part | Joins with | Said | Picture, and why | Title | Quiet after |", "|---|---|---|---|---|---|---|"]
    for b in st.beats:
        r.append("| " + " | ".join([f"{int(b['start'] // 60)}:{b['start'] % 60:04.1f}", b.get("part", ""), b.get("link") or "", " ".join(s["words"] for s in b["say"]) or "(nobody speaks)",
                 "<br>".join(f"{'Presenter' if 'face' in s else s.get('clip', '')}: {s.get('why', '')}" for s in b.get("shots", [])), "<br>".join([t["text"] for t in b.get("titles", [])] + [" / ".join(q["text"] for q in t["rows"]) for t in b.get("stacks", [])]), f"{b.get('breath', .35):.1f}s"]) + " |")
    r += ["", "## Hooks considered", "", "| Score | Type | Hook |", "|---|---|---|"]
    r += [f"| {sum(h.get('score', {}).values())}{' (used)' if h.get('used') else ''} | {h.get('type', '')} | {h['text']} |" for h in sorted(d.get("hooks", []), key=lambda h: -sum(h.get("score", {}).values()))]
    if d.get("sources"): r += ["", "## Where each claim comes from", ""] + [f"- **{k}:** {v}" for k, v in d["sources"].items()]
    if d.get("left_out"): r += ["", "## Left out on purpose", ""] + [f"- {x}" for x in d["left_out"]]
    return "\n".join(r) + "\n"


def reel(st):
    """The calm version of a reel: plain cuts, a still camera, captions. Everything else has to be asked for in the story."""
    d = st.d; extra = json.loads(json.dumps(d.get("reel", {}))); media, voice, shots, text, caps = {}, [], [], [], []; used = {}
    for b in st.beats:
        for s in b["say"]: used.setdefault(s["clip"], []).extend([[w, round(a + .005, 3), round(z, 3)] for w, a, z in st.said(s)])
    (st.dir / "words").mkdir(exist_ok=True)
    for k, m in d["media"].items():
        base = {x: m[x] for x in ("channel", "grade") if x in m}; media[k] = {"path": m["path"], **{x: v for x, v in base.items() if x == "grade" or not m.get("sound")}}
        if k in used:
            f = f"words/{k}-story.json"; (st.dir / f).write_text(json.dumps(sorted(used[k], key=lambda w: w[1]), ensure_ascii=False)); media[k]["words"] = f
            if m.get("sound"): media[k + "_sound"] = {"path": m["sound"], "words": f}
    cs = extra.pop("caption", {})
    for b in st.beats:
        for s in b["say"]:
            voice.append({"id": s["id"], "clip": s["clip"] + ("_sound" if d["media"][s["clip"]].get("sound") else ""), "in": s["in"], "out": s["out"], "at": round(s["start"], 3), **({"gain_db": s["gain_db"]} if "gain_db" in s else {})})
            if b.get("captions", not b.get("stacks")): caps.append({"voice": s["id"], "max": 5, "chars": 24, "y": .70, **cs})
        for t in b.get("titles", []): text.append({**{k: v for k, v in t.items()}, "at": round(st.at(b, t.get("at", 0)), 3), "until": round(min(st.at(b, t.get("until", "end")), st.end), 3)})
    for s in st.shots:
        x = {"id": s["name"], "start": round(s["start"], 3), "end": round(s["end"], 3), **{k: s[k] for k in CAMERA if k in s and k != "id"}}
        if "moves" in x: x["moves"] = [{**m, "at": round(st.at(s["beat"], m["at"]), 3)} for m in x["moves"]]
        if "face" in s: v = s["beat"]["say"][s["face"]]; x |= {"clip": v["clip"], "sync": v["id"]}
        else: x |= {"clip": s["clip"], "in": s.get("in", 0)}
        shots.append(x)
    ids = {b["id"]: b for b in st.beats}

    def when(v):
        m = re.fullmatch(r"beat:([^@]+?)(?:@(.+))?", v) if isinstance(v, str) else None
        if not m: return v
        if m[1] not in ids: raise StoryError(f"no beat called '{m[1]}'")
        return round(st.at(ids[m[1]], m[2] if m[2] and not re.fullmatch(r"[\d.]+", m[2]) else float(m[2] or 0)), 3)
    for k in ("text", "graphics", "sfx"): extra[k] = [{a: when(v) for a, v in e.items()} for e in extra.get(k, [])]
    return {"title": d.get("title", ""), "canvas": d.get("canvas", [1080, 1920]), "fps": d.get("fps", 30), "stabilize": .7, "auto_sfx": False, "media": media, "voice": voice, "shots": shots, "text": text + extra.pop("text"), "captions": caps, "stacks": [x for b in st.beats for x in stacks(st, b)], **extra}


def sentences(words):
    r, g = [], []
    for i, w in enumerate(words):
        g.append(w); nxt = words[i + 1] if i + 1 < len(words) else None
        if not nxt or w[0].rstrip()[-1:] in ".?!" or nxt[1] - w[2] > .7: r.append((g[0][1], g[-1][2], " ".join(x[0].strip() for x in g))); g = []
    return r


def lines(folder):
    for f in sorted(Path(folder).glob("*.json")):
        try: w = json.loads(f.read_text()); w = w if w and isinstance(w[0], list) and len(w[0]) == 3 else None
        except (ValueError, KeyError, IndexError, TypeError): w = None
        if w and not re.search(r"-(story|cut|named)$", f.stem): print(f"\n{f.stem}"); [print(f"  {a:7.2f} {z:7.2f}  {t}") for a, z, t in sentences(w)]


def measure(path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "viral-property-reel" / "scripts")); sys.dont_write_bytecode = True
    from timeline import Timeline
    tl = Timeline(path); S = tl.shots; L = [s["end"] - s["start"] for s in S]; V = sorted(tl.voice.values(), key=lambda v: v["start"]); gaps = [b["start"] - a["end"] for a, b in zip(V, V[1:])]
    moves = sum(len(s.get("moves", [])) + bool(s.get("drift")) + len(s.get("hits", [])) for s in S); tr = sum(s["transition"]["type"] != "cut" for s in S); T = tl.d.get("text", []); talk = sum(v["end"] - v["start"] for v in V)
    row = lambda n, v, ok, aim: print(f"{'ok ' if ok else 'BAD'}  {n:<34}{v:<12}{aim}")
    print(f"{tl.end:.1f}s, {len(S)} shots"); row("typical shot", f"{statistics.median(L):.1f}s", statistics.median(L) >= 2.5, "3 to 5s"); row("shots under 1.2s", sum(x < 1.2 for x in L), not sum(x < 1.2 for x in L), "0")
    row("share of film with speech", f"{talk / tl.end:.0%}", talk / tl.end <= .88, "70 to 85%"); row("typical pause between lines", f"{statistics.median(gaps) if gaps else 0:.2f}s", not gaps or statistics.median(gaps) >= .3, "0.3s or more")
    row("real breaths (0.8s or more)", sum(g >= .8 for g in gaps), sum(g >= .8 for g in gaps) >= 3, "3 or more"); row("camera moves added", moves, moves <= 2, "0 to 2"); row("special transitions", tr, tr <= 1, "0 to 1"); row("titles", len(T), len(T) <= tl.end / 4, f"about {tl.end / 5:.0f}")


def main():
    if len(sys.argv) < 3 or sys.argv[1] not in ("lines", "check", "read", "script", "reel", "measure"): sys.exit(__doc__)
    do, p = sys.argv[1], sys.argv[2]
    try:
        if do == "lines": return lines(p)
        if do == "measure": return measure(p)
        st = Story(p)
        if do == "read": return print(read(st))
        if do == "script": (st.dir / "script.md").write_text(script(st)); return print(st.dir / "script.md")
        if do == "reel": out = st.dir / "reel.json"; out.write_text(json.dumps(reel(st), indent=1, ensure_ascii=False)); return print(out)
        bad, warn = check(st, "--no-sound" not in sys.argv); print(facts(st)); [print("ERROR ", x) for x in bad]; [print("note  ", x) for x in warn]
        if not bad: print("The shape holds. Now read it aloud: does anyone care?")
        sys.exit(1 if bad else 0)
    except StoryError as e: sys.exit(f"ERROR  {e}")


if __name__ == "__main__": main()
