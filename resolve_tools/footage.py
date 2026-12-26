"""Know a shoot, find the best take for every script line, and arrange them into a first cut.

    resolve-editor footage scan FOLDER --name SHOOT        what every clip shows and says
    resolve-editor footage match SHOOT script.txt          the best takes for each line
    resolve-editor edit new NAME --script script.txt --footage SHOOT     a first cut from them

The index goes to <cache>/footage/<slug>/. Footage is only read. Matching compares words, not meaning:
it finds who says a line and where. Cutaways come from what clips show once the shoot is tagged (see tags.py), and from
file and folder names before that. Choosing which picture fits a line still takes someone looking.
"""

from __future__ import annotations

import re
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from fnmatch import fnmatch
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from resolve_tools import cache, color, mics, tags
from resolve_tools.edit import EditError
from resolve_tools.media import MediaError, contact_sheets, grab_frame, loudness, probe

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".mxf", ".mkv", ".avi", ".mts", ".m2ts", ".webm"}
SMALL = set("a an the to of in on at and or is are be it its this that we you your i will with for by from so just also".split())
SAME = {"meter": "metre", "meters": "metre", "metres": "metre", "m": "metre", "sqft": "squarefeet", "acres": "acre",
        "mins": "minute", "min": "minute", "minutes": "minute", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
        "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10"}
CJK = "\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff"
PIECES = re.compile(rf"\d[\d,]*|[{CJK}]|[^\W\d_{CJK}]+")
GOOD, USABLE = 0.75, 0.45     # how much of a line a take must cover
PAUSE = 0.9                   # seconds of silence worth cutting out
HAS_NUMPY = find_spec("numpy") is not None


# ---------------------------------------------------------------- scanning

def index_folder(name: str) -> Path:
    return cache.cache_root() / "footage" / cache.slugify(name)


def find_videos(places: list[str], only: list[str] | None = None) -> list[Path]:
    found: list[Path] = []
    for place in places:
        base = Path(place).expanduser()
        if not base.exists():
            raise MediaError(f"Not found: {base}")
        found += [base] if base.is_file() else sorted(p for p in base.rglob("*") if p.suffix.lower() in VIDEO_SUFFIXES)
    keep = [p.resolve() for p in found if not p.name.startswith(".") and (not only or any(fnmatch(p.name, o) or fnmatch(p.stem, o) for o in only))]
    return list(dict.fromkeys(keep))


def scan(places: list[str], name: str, only: list[str] | None = None, speech: bool = True, language: str | None = None, log=print) -> dict[str, Any]:
    """Index clips. Run it again after adding footage: clips already known are not read twice."""
    from resolve_tools.study import transcribe
    cache.ensure_root()
    folder = index_folder(name)
    before = {c["path"]: c for c in (cache.read_json(folder / "footage.json") or {}).get("clips", [])}
    clips, taken, silent = dict(before), {c["key"] for c in before.values()}, False
    videos = find_videos(places, only)
    if not videos:
        raise MediaError("No video files there" + (" match " + ", ".join(only) if only else "") + ".")
    for n, path in enumerate(videos, 1):
        stat, old = path.stat(), before.get(str(path))
        known = old and old["bytes"] == stat.st_size and old["changed"] == stat.st_mtime
        if known and (old.get("words") is not None or not speech or not old["sound"]):
            continue
        try:
            info = probe(path)
        except MediaError as exc:                    # half-copied or cloud-only files must not stop the scan
            log(f"  note: skipped {path.name}: {str(exc).splitlines()[0]}")
            continue
        if not info["has_video"]:
            continue
        key = old["key"] if old else _free_key(cache.slugify(path.stem), taken)
        taken.add(key)
        clip = {"key": key, "path": str(path), "bytes": stat.st_size, "changed": stat.st_mtime, "seconds": round(info["duration"], 2),
                "width": info["width"], "height": info["height"], "fps": info["fps"], "hdr": info["hdr"], "sound": info["has_audio"],
                "said": "", "words": None}
        if speech and info["has_audio"] and not silent:
            heard = transcribe(path, language)
            if heard is None:
                silent = True
                log("  note: no Whisper package is installed, so speech is not read and takes cannot be matched")
            else:
                cache.write_json(folder / "words" / f"{key}.json", heard)
                clip.update(said=heard["text"], words=f"words/{key}.json")
        if speech and info["channels"] == 2 and HAS_NUMPY:
            clip["mics"] = mics.listen(path)
        clips[str(path)] = clip
        log(f"  {n}/{len(videos)} {path.name}: {clip['said'][:90] or 'no speech read'}")
        _save(folder, name, clips)                   # kept as it goes, so a stopped scan continues where it was
    data = _save(folder, name, clips)
    log("Making picture sheets")
    wanted = {str(v) for v in videos}
    return {"folder": folder, "clips": data["clips"], "sheets": _sheets(folder, [c for c in data["clips"] if c["path"] in wanted])}


def _free_key(key: str, taken: set[str]) -> str:
    n, free = 2, key
    while free in taken:
        free, n = f"{key}-{n}", n + 1
    return free


def _save(folder: Path, name: str, clips: dict[str, dict[str, Any]]) -> dict[str, Any]:
    data = {"kind": "footage", "name": name, "clips": sorted(clips.values(), key=lambda c: c["path"])}
    cache.write_json(folder / "footage.json", data)
    rows = [f"| {c['key']} | {c['seconds']:.1f} | {c['width']}x{c['height']} | {c['hdr'] or 'SDR'} | {Path(c['path']).parent.name} | {c.get('mics', {}).get('case', '')} | {c['said'].replace('|', '/')} |"
            for c in data["clips"]]
    (folder / "footage.md").write_text("\n".join([f"# Footage: {name}", "", "| Clip | Seconds | Size | Colour | Folder | Mics | Said |",
                                                  "|---|---|---|---|---|---|---|", *rows]) + "\n", encoding="utf-8")
    return data


def looks(folder: Path, clips: list[dict[str, Any]]) -> dict[str | None, str]:
    """For each kind of colour in these clips, the filter that shows it on an ordinary screen."""
    return {None: "", **{kind: f"format=gbrp10le,lut3d='{color.cube(name, folder / 'luts')}':interp=tetrahedral"
                         for kind, name in (("HDR PQ", "pq_to_sdr"), ("HDR HLG", "hlg_to_sdr")) if any(c["hdr"] == kind for c in clips)}}


def _sheets(folder: Path, clips: list[dict[str, Any]]) -> list[Path]:
    """Three moments of every clip. The label gives the clip's key and the second shown."""
    for old in folder.glob("sheet-*.jpg"):
        old.unlink()
    shown = looks(folder, clips)
    jobs = [(c, c["seconds"] * share) for c in clips for share in (0.15, 0.5, 0.85)]
    with tempfile.TemporaryDirectory() as tmp:
        def grab(job):
            i, (clip, at) = job
            try:
                return grab_frame(clip["path"], at, Path(tmp) / f"{i:05d}.jpg", 300, shown[clip["hdr"]], quick=True), f"{clip['key'][:16]} {at:.0f}s"
            except MediaError:
                return None
        with ThreadPoolExecutor(3) as pool:
            frames = [f for f in pool.map(grab, enumerate(jobs)) if f]
        return contact_sheets(frames, folder / "sheet.jpg", per_sheet=36, columns=9)


def load(name: str) -> dict[str, Any]:
    folder = index_folder(name)
    data = cache.read_json(folder / "footage.json")
    if not data:
        raise EditError(f"No footage called {name!r}. Run: resolve-editor footage scan FOLDER --name {name!r}")
    tagged, looked = cache.read_json(folder / "tags.json") or {}, cache.read_json(folder / "looked.json") or {}
    for clip in data["clips"]:
        raw = cache.read_json(folder / clip["words"]) if clip.get("words") else None
        clip["heard"] = raw["words"] if raw else []
        clip["tagged"], clip["looked"] = tagged.get(clip["key"]), looked.get(clip["key"])
    return data


# ---------------------------------------------------------------- words

@dataclass
class Token:
    plain: str
    chunk: int          # which written word it came from
    start: float = 0.0
    end: float = 0.0
    last: int = -1      # the final written word it covers, when it was joined from two

    def __post_init__(self):
        self.last = max(self.last, self.chunk)


def tokens(words: list[str], times: list[tuple[float, float]] | None = None) -> list[Token]:
    """Comparable pieces of written or spoken words: "600m" and "600 metres" give the same ones."""
    out: list[Token] = []
    for i, word in enumerate(words):
        parts = PIECES.findall(re.sub(r"['\u2019]", "", word.lower()))
        start, end = times[i] if times else (0.0, 0.0)
        for j, part in enumerate(parts):
            plain = part.replace(",", "") if part[0].isdigit() else SAME.get(part, part)
            step = (end - start) / len(parts)
            out.append(Token(plain, i, start + j * step, start + (j + 1) * step))
    joined: list[Token] = []
    for token in out:                                 # "square feet" and "sqft"
        if joined and joined[-1].plain == "square" and token.plain in ("feet", "foot"):
            joined[-1] = Token("squarefeet", joined[-1].chunk, joined[-1].start, token.end, token.chunk)
        else:
            joined.append(token)
    return joined


def spoken(heard: list[list]) -> tuple[list[str], list[tuple[float, float]]]:
    """Transcript words, with numbers that were split ("1", ",109" or "2", "-4") put back together."""
    words: list[str] = []
    times: list[tuple[float, float]] = []
    for text, start, end in heard:
        text = text.strip()
        if not text:
            continue
        if words and re.match(r"[,.\u2013-]\d", text) and words[-1][-1].isdigit():
            words[-1], times[-1] = words[-1] + text, (times[-1][0], end)
        else:
            words.append(text)
            times.append((float(start), float(end)))
    return words, times


@lru_cache(maxsize=200_000)
def alike(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if a.isdigit() or b.isdigit():
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _weight(token: Token) -> float:
    return 0.35 if token.plain in SMALL else 1.0


def rejoin(items: list[Token], goal: list[Token]) -> list[Token]:
    """Join neighbours that the other side writes as one word: "master plan" and "masterplan", "North wood" and "Northwood"."""
    whole = {t.plain for t in goal if len(t.plain) > 3 and not t.plain.isdigit()}
    out: list[Token] = []
    i = 0
    while i < len(items):
        here, after = items[i], items[i + 1] if i + 1 < len(items) else None
        if after and not (here.plain + after.plain).isdigit():
            both = here.plain + after.plain
            if any(alike(both, w) >= 0.8 and alike(both, w) > max(alike(here.plain, w), alike(after.plain, w)) + 0.02 for w in whole) \
                    and not {here.plain, after.plain} <= whole:
                out.append(Token(both, here.chunk, here.start, after.end, after.chunk))
                i += 2
                continue
        out.append(here)
        i += 1
    return out


@dataclass
class Take:
    clip: str
    score: float
    cover: float                      # share of the line that is said
    start: float
    end: float
    words: list[str]                  # what is really said, in the script's spelling where it is the same word
    times: list[tuple[float, float]]
    extra: list[str] = field(default_factory=list)    # script words that are not said


def align(line: str, heard: list[list], clip: str = "") -> Take | None:
    """The stretch of a transcript that is closest to a line. Of equal attempts in one clip, the last."""
    script_words = re.sub(r"\s+[\u2014\u2013-]+\s+", "\u2014 ", line).split()        # a dash belongs to the word before it
    wanted = tokens(script_words)
    said_words, said_times = spoken(heard)
    said = tokens(said_words, said_times)
    if not wanted or not said:
        return None
    said, wanted = rejoin(said, wanted), rejoin(wanted, said)
    n, m = len(wanted), len(said)
    best, end = 0.0, None
    grid = [[0.0] * (m + 1) for _ in range(n + 1)]
    step = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        weight = _weight(wanted[i - 1])
        for j in range(1, m + 1):
            close = alike(wanted[i - 1].plain, said[j - 1].plain)
            pair = grid[i - 1][j - 1] + (weight * close if close >= 0.72 else -0.3)
            skip, more = grid[i - 1][j] - 0.35 * weight, grid[i][j - 1] - 0.2
            top = max(0.0, pair, skip, more)
            grid[i][j], step[i][j] = top, 0 if top == 0 else 1 if top == pair else 2 if top == skip else 3
            if top >= best and top > 0:
                best, end = top, (i, j)
    if end is None:
        return None
    pairs, (i, j) = [], end
    while i and j and step[i][j]:
        move = step[i][j]
        if move == 1:
            pairs.append((i - 1, j - 1))
        i, j = i - (move in (1, 2)), j - (move in (1, 3))
    pairs.reverse()
    hits = [(a, b) for a, b in pairs if alike(wanted[a].plain, said[b].plain) >= 0.72]
    if not hits:
        return None
    first, last = hits[0][1], hits[-1][1]
    if hits[-1][0] == n - 2 and last + 1 < m and alike(wanted[-1].plain, said[last + 1].plain) >= 0.55 and said[last + 1].start - said[last].end < 0.5:
        last += 1                                     # a last word that was misheard still belongs to the line
        pairs.append((n - 1, last))
    got = sum(_weight(wanted[a]) for a, _ in hits)
    cover = got / sum(map(_weight, wanted))
    exact = got / max(sum(map(_weight, said[first:last + 1])), 0.1)
    low, high = _whole_sentence(said_words, said_times, said[first].chunk, said[last].last)
    chunks = list(range(low, high + 1))
    stops = sum(said_times[b][0] - said_times[a][1] > PAUSE for a, b in zip(chunks, chunks[1:]))
    spelling = _spelling(script_words, wanted, said, pairs)
    for c, word in spelling.items():                  # a capital that only began a script sentence
        if said_words[c][0].islower() and c > low:
            spelling[c] = word[0].lower() + word[1:]
    in_take = [t.plain for t in said if low <= t.chunk <= high]
    heard_script = {k for t in wanted if any(alike(t.plain, s) >= 0.6 for s in in_take) for k in (t.chunk, t.last)}
    joined = {t.chunk: t.last for t in said if t.last > t.chunk and t.chunk in spelling}
    chunks = [c for c in chunks if c not in joined.values()]
    until = lambda c: said_times[joined.get(c, c)][1]                 # noqa: E731
    return Take(clip, round(0.75 * cover + 0.25 * min(exact, 1) - 0.03 * stops, 3), round(cover, 2), said_times[chunks[0]][0], until(chunks[-1]),
                [spelling.get(c, said_words[c]) for c in chunks], [(said_times[c][0], until(c)) for c in chunks],
                [w for k, w in enumerate(script_words) if k not in heard_script and PIECES.search(w)])


def _spelling(script_words, wanted, said, pairs) -> dict[int, str]:
    """Speech tools misspell names. Where one written word met one spoken word, use the written one."""
    alone = lambda items: {c for c, n in Counter(t.chunk for t in items).items() if n == 1}      # noqa: E731
    one_w, one_s, out = alone(wanted), alone(said), {}
    for a, b in pairs:
        mine, theirs = wanted[a].plain, said[b].plain
        follows = said[b + 1].plain if b + 1 < len(said) else ""
        if mine == theirs and mine.isdigit() and said[b].chunk in one_s:      # 2257 is easier to read as 2,257
            out[said[b].chunk] = re.search(r"\d[\d,]*", script_words[wanted[a].chunk])[0]
        if wanted[a].chunk not in one_w or said[b].chunk not in one_s or alike(mine, theirs) < 0.6:
            continue
        if mine in (theirs + "s", theirs[:-1] + "ies") or theirs in (mine + "s", mine[:-1] + "ies"):
            continue                                  # one or many is a difference in what was said
        if mine != theirs and follows in ("are", "is", "am", "will", "have", "has", "not"):
            continue                                  # "you are" must not become "you're are"
        out[said[b].chunk] = " ".join(script_words[wanted[a].chunk:wanted[a].last + 1])
    return out


def _whole_sentence(words: list[str], times: list[tuple[float, float]], low: int, high: int) -> tuple[int, int]:
    """Never start or stop in the middle of a short sentence: take in up to three words to its edge."""
    if re.match(f"[{CJK}]", words[low]):              # each character is its own word here, so three is too many
        return low, high
    ends = lambda i: words[i][-1] in ".?!。？！"                          # noqa: E731
    gap = lambda i: times[i + 1][0] - times[i][1] > 0.35                # noqa: E731 - after word i
    for back in range(4):
        at = low - back
        if at < 0:
            break
        if at == 0 or ends(at - 1) or gap(at - 1):
            low = at
            break
    for on in range(3):
        at = high + on
        if at >= len(words):
            break
        if at == len(words) - 1 or ends(at) or gap(at):
            high = at
            break
    return low, high


# ---------------------------------------------------------------- matching a script

def script_lines(text: str) -> list[str]:
    """The lines to be spoken. Headings, numbering and bullets are left out."""
    lines = []
    for raw in text.splitlines():
        line = re.sub(r"^\s*(?:[-*\u2022\u25e6>]+|\d+[.)])\s+", "", raw).strip().strip("*_").strip()
        if not line or raw.lstrip().startswith("#") or line.endswith((":", "\uff1a")) or not PIECES.search(line):
            continue
        letters = re.sub(r"[^A-Za-z]", "", line)
        if letters and letters.isupper() and len(line.split()) <= 4 and line[-1] not in ".?!":
            continue                                  # HOOK 1, USP, CTA
        lines.append(line)
    if not lines:
        raise EditError("The script has no lines to say. Write one line per sentence or idea.")
    return lines


def match(data: dict[str, Any], lines: list[str], takes: dict[int, str] | None = None) -> list[dict[str, Any]]:
    """For every line: the takes that say it, best first, and cutaways whose names mention it."""
    talking = [c for c in data["clips"] if c["heard"]]
    for number, key in (takes or {}).items():
        if not 1 <= number <= len(lines) or key not in {c["key"] for c in data["clips"]}:
            raise EditError(f"--take {number}={key}: no such line or clip")
    result, previous = [], None

    def takes_of(line: str) -> list[Take]:
        return [t for c in talking if (t := align(line, c["heard"], c["key"])) and t.cover >= USABLE]

    jobs = []
    for number, line in enumerate(lines, 1):
        found = takes_of(line)
        parts = [p.strip() for p in re.split(r"(?<=[.?!。？！])\s*|\s+[\u2014\u2013-]+\s+", line) if p and PIECES.search(p)]
        if len(parts) > 1 and max((t.cover for t in found), default=0) < GOOD and number not in (takes or {}):
            by_part = [(p, [t for t in takes_of(p) if t.cover >= GOOD]) for p in parts]
            if any(f for _, f in by_part):            # only some of the line was recorded: use those sentences
                jobs += [(number, p, f) for p, f in by_part]
                continue
        jobs.append((number, line, found))
    for number, line, found in jobs:
        # a take that carries straight on from the last line is worth a little, and so is a later attempt
        rank = lambda t: (t.score + (0.03 if previous and t.clip == previous.clip and t.start >= previous.end - 0.05 else 0), t.clip)  # noqa: E731
        found.sort(key=rank, reverse=True)
        asked = (takes or {}).get(number)
        if asked:
            chosen = next((t for t in found if t.clip == asked), None)
            if chosen is None:
                raise EditError(f"--take {number}={asked}: that clip does not say line {number}")
            found = [chosen] + [t for t in found if t is not chosen]
        previous = found[0] if found else previous
        ideas = tags.for_line(data, line) if any(c.get("tagged") or c.get("looked") for c in data["clips"]) else {"use": [], "look": [], "none": []}
        result.append({"line": number, "text": line, "takes": found, "cutaways": [h["key"] for h in ideas["use"]] or cutaway_ideas(data, line), "pictures": ideas})
    return result


def cutaway_ideas(data: dict[str, Any], line: str, most: int = 3) -> list[str]:
    """Clips without much talking whose file or folder names share uncommon words with the line."""
    quiet = [c for c in data["clips"] if len(c["heard"]) < 6]
    names = {c["key"]: {t.plain for t in tokens(re.split(r"[\s_/\\.\-]+", "/".join(Path(c["path"]).parts[-4:])))} for c in quiet}
    common = Counter(w for words in names.values() for w in words)
    wanted = {t.plain for t in tokens(line.split()) if t.plain not in SMALL and not t.plain.isdigit() and len(t.plain) > 2}
    scored = sorted(((sum(1 / common[w] ** 0.5 for w in wanted & words), key) for key, words in names.items()), reverse=True)
    return [key for score, key in scored if score > 0][:most]


def report(matched: list[dict[str, Any]], data: dict[str, Any]) -> str:
    """The match as a page to read, with every difference between script and speech."""
    paths, out = {c["key"]: c["path"] for c in data["clips"]}, []
    for item in matched:
        out.append(f"{item['line']}. {item['text']}")
        if not item["takes"]:
            out.append("   NOT SAID in any take. Rewrite the line, or record it.")
        for take in item["takes"][:3]:
            missing = f"   (not said: {' '.join(take.extra)})" if take.extra else ""
            out.append(f"   {take.score:.2f}  {take.clip}  {take.start:.2f}-{take.end:.2f}  {' '.join(take.words)}{missing}")
        shown = item.get("pictures") or {"use": [], "look": [], "none": []}
        for label, hits in (("shows", shown["use"]), ("look first", shown["look"])):
            for h in hits:
                out.append(f"   {label}: {h['key']} {h['from']:.0f}-{h['to']:.0f}s  {h['level']}, {h['why']}")
        if shown["none"]:
            out.append("   no picture found of: " + ", ".join(shown["none"]))
        if item["cutaways"] and not shown["use"]:
            out.append("   by name: " + ", ".join(f"{k} ({Path(paths[k]).parent.name})" for k in item["cutaways"]))
    return "\n".join(out)


# ---------------------------------------------------------------- arranging a first cut

def arrange(data: dict[str, Any], matched: list[dict[str, Any]]) -> dict[str, Any]:
    """Media, scenes and captions for an edit file: the best take of every line, in script order."""
    clips = {c["key"]: c for c in data["clips"]}
    folder, parts, missing = index_folder(data["name"]), [], []
    for item in matched:
        if not item["takes"]:
            missing.append(item["text"])
            continue
        take = item["takes"][0]
        runs = [[0]]
        for i in range(1, len(take.words)):           # cut long silences out of a take
            if take.times[i][0] - take.times[i - 1][1] > PAUSE:
                runs.append([])
            runs[-1].append(i)
        for n, run in enumerate(runs):
            before = sum(p["line"] == item["line"] for p in parts)
            parts.append({"id": f"line{item['line']}" + (chr(97 + before) if before else ""), "line": item["line"], "clip": take.clip, "words": [take.words[i] for i in run],
                          "times": [take.times[i] for i in run], "ideas": item["cutaways"], "jump": n > 0,
                          "shown": {h["key"]: h for h in (item.get("pictures") or {}).get("use", [])}})
    if not parts:
        raise EditError("None of the script lines are said in this footage, so there is nothing to arrange.")
    scenes, text, media = [], [], {}
    for part in parts:
        clip = clips[part["clip"]]
        words, times = spoken(clip["heard"])
        first, last = part["times"][0][0], part["times"][-1][1]
        before = max([e for _, e in times if e <= first + 0.01], default=0.0)
        after = min([s for s, _ in times if s >= last - 0.01], default=clip["seconds"])
        start, stop = max(first - 0.12, (before + first) / 2, 0), min(last + 0.22, (last + after) / 2, clip["seconds"] - 0.05)
        scene = {"id": part["id"], "clip": part["clip"], "in": round(start, 2), "out": round(stop, 2)}
        if part["jump"]:                              # a closer view hides the jump in the same take
            scene.update(zoom=1.12, center=[0.5, 0.45])
        last_scene = scenes[-1] if scenes else None
        if last_scene and last_scene["clip"] == scene["clip"] and 0 <= first - parts[len(scenes) - 1]["times"][-1][1] <= PAUSE:
            last_scene["out"] = scene["in"] = round((last_scene["out"] + scene["in"]) / 2, 2)      # one unbroken take
        scenes.append(scene)
        media.setdefault(part["clip"], {"path": clip["path"], "words": str(folder / clip["words"]), "voice": {}})
    for scene, part in zip(scenes, parts):
        text += captions(scene, part["words"], part["times"])
    used = {key: next(s for s in scenes if s["clip"] == key) for key in media}
    for key, channel in best_channels({key: (Path(media[key]["path"]), s["in"], s["out"]) for key, s in used.items()}).items():
        media[key]["voice"]["channel"] = channel
    ideas = [{"scene": p["id"], "say": " ".join(p["words"]), "clips": [
        {"key": k, "path": clips[k]["path"], **({"in": p["shown"][k]["from"], "to": p["shown"][k]["to"], "why": p["shown"][k]["why"]} if k in p["shown"] else {})}
        for k in p["ideas"]]} for p in parts if p["ideas"]]
    return {"media": media, "scenes": scenes, "text": text, "cutaway_ideas": ideas, "missing": missing}


def best_channels(clips: dict[str, tuple[Path, float, float]]) -> dict[str, str]:
    """For the stretch used of each clip, the side whose microphone the speaker wears. See mics.py."""
    if not HAS_NUMPY:
        return {key: _louder_side(*clip) for key, clip in clips.items()}
    found = {key: mics.listen(*clip) for key, clip in clips.items()}
    mics.settle(found)
    return {key: "mix" if f["play"] == "both" else f["play"] for key, f in found.items()}


def _louder_side(path: Path, start: float, stop: float) -> str:
    if probe(path)["channels"] != 2:
        return "mix"
    left, right = (loudness(path, start, max(stop - start, 1.0), f"pan=mono|c0=c{c}")["lufs"] for c in (0, 1))
    return "mix" if abs(left - right) < 3 else "left" if left > right else "right"


def _number(word: str) -> bool:
    digits = re.fullmatch(r"(\d[\d,]*)[.?!,]*", word)
    return bool(digits) and int(digits[1].replace(",", "")) >= 100


def _break_cost(words: list[str], times: list[tuple[float, float]], i: int) -> float:
    """How bad it is to stop reading after word i. Punctuation and pauses are good places, names are not."""
    if i >= len(words) - 1 or words[i][-1] in ".?!:;\u2014。？！；：":
        return 0.0
    if words[i][-1] in ",，、":
        return 0.2
    left, right = _plain_word(words[i]), _plain_word(words[i + 1])
    if words[i][:1].isupper() and words[i + 1][:1].isupper() and i > 0 and right not in SMALL:
        return 4.0                                    # inside a name
    if left.isdigit() and int(left) not in range(1900, 2100):
        return 3.0                                    # a number and what it counts
    if left in SMALL or left in ("just", "not", "most", "that", "was"):
        cost = 2.2                                    # "the", "of" and "to" lead on to the next word
    else:
        cost = 0.7 if right in SMALL else 1.4
    return cost * (0.4 if times[i + 1][0] - times[i][1] > 0.3 else 1.0)


def _plain_word(word: str) -> str:
    return re.sub(r"\W", "", word.lower())


def captions(scene: dict[str, Any], words: list[str], times: list[tuple[float, float]]) -> list[dict[str, Any]]:
    """Short titles for one scene: small capitals leading into a large phrase, and big numbers on their own.

    Every way of cutting the words into titles is costed, and the one that reads best is used.
    """
    if sum(bool(re.search(f"[{CJK}]", w)) for w in words) * 2 > len(words):
        return _close_captions(scene, words, times)
    count = len(words)
    size = lambda a, b: len(" ".join(words[a:b]))      # noqa: E731
    stop = [_break_cost(words, times, i) for i in range(count)]
    best: list[tuple[float, int, int, int]] = [(0.0, 0, 0, 0)] + [(1e9, 0, 0, 0)] * count     # cost, start, end of label, number at
    for b in range(1, count + 1):
        for a in range(max(0, b - 12), b):
            inside = sum(3.0 if words[i][-1] in ".?!。？！" else 1.2 for i in range(a, b - 1) if stop[i] <= 0.2)
            shared = best[a][0] + 1.0 + stop[b - 1] + inside
            if times[b - 1][1] - times[a][0] < 0.55:
                shared += 1.0                         # gone before it can be read
            numbers = [i for i in range(a, b) if _number(words[i])]
            if numbers:
                n = numbers[0]
                if len(numbers) == 1 and b - n <= 2 and size(a, n) <= 30:
                    best[b] = min(best[b], (shared, a, n, n + 1))
                continue
            for k in range(a, b):
                if size(k, b) > 18 and k < b - 1 or size(a, k) > 30:
                    continue
                cost = shared + (0.5 * stop[k - 1] + 0.1 if k > a else 0) + (0.8 if _plain_word(words[k]) in SMALL and k > a else 0)
                cost += 0.8 * max(0, 14 - size(k, b)) / 14          # the large line should carry the phrase
                if b - k == 1 and (words[k].lower() in SMALL or len(words[k]) < 5):
                    cost += 1.2                       # one small word alone in large letters
                best[b] = min(best[b], (cost, a, k, 0))
    cuts, b = [], count
    while b:
        _, a, k, n = best[b]
        cuts.append((a, k, b, n))
        b = a
    out: list[dict[str, Any]] = []
    for a, k, b, n in reversed(cuts):
        blocks = [("label", a, k), ("number", k, k + 1), ("unit", k + 1, b)] if n else [("label", a, k), ("main", k, b)]
        lines = [_line(style, words[i:j], [t[0] for t in times[i:j]]) for style, i, j in blocks if j > i]
        if n:
            for line in lines:
                line.update({"y": 1175} if line["style"] == "label" else {})
        entry = {"scene": scene["id"], "lines": lines}
        if out:
            entry["from"] = round(min(line["times"][0] for line in lines) - 0.04, 2)
            out[-1]["to"] = entry["from"]
        out.append(entry)
    return out


def _close_captions(scene: dict[str, Any], words: list[str], times: list[tuple[float, float]]) -> list[dict[str, Any]]:
    """Captions for writing without spaces: a phrase arrives together, and a large number stands alone."""
    groups: list[tuple[str, list[int]]] = []
    for i, word in enumerate(words):
        if _number(word):
            groups.append(("number", [i]))
        elif not groups or groups[-1][0] == "number" or len("".join(words[k] for k in groups[-1][1])) + len(word) > 9 \
                or words[i - 1][-1] in "，。！？；：,.?!" or times[i][0] - times[i - 1][1] > 0.3:
            groups.append(("main", [i]))
        else:
            groups[-1][1].append(i)
    out: list[dict[str, Any]] = []
    for style, items in groups:
        text = re.sub(r"[，。；：,.;:]+$", "", "".join(words[i] for i in items))
        entry = {"scene": scene["id"], "lines": [{"style": style, "text": text, "times": [round(times[items[0]][0], 2)]}]}
        if out:
            entry["from"] = round(times[items[0]][0] - 0.04, 2)
            out[-1]["to"] = entry["from"]
        out.append(entry)
    return out


def _line(style: str, words: list[str], starts: list[float]) -> dict[str, Any]:
    clean = [re.sub(r"[,.;:!\u2014，。；：]+$", "", w) or w for w in words]
    if style == "label":
        clean = [w.upper() for w in clean]
    elif style == "main":
        clean[0] = clean[0][:1].upper() + clean[0][1:]
    return {"style": style, "text": " ".join(clean), "times": [round(s, 2) for s in starts]}
