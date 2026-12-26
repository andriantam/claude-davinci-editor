"""Tag what footage shows, so that a word in the script finds its pictures.

    resolve-editor footage tag SHOOT                      look at every clip, every two seconds
    resolve-editor footage tag SHOOT --looked tags.json   add what someone saw on the sheets
    resolve-editor footage find SHOOT bus "bus stop"      where it is shown, and where it is said, with a sheet

How sure a hit is matters more than how many there are:

    seen     someone looked at the picture and said so
    likely   the whole picture was recognised, a sign says it, or the file or folder is named after it
    maybe    a small or doubtful thing, or only its sound. About half are wrong: look before using one

tags.json holds what the computer found and can be made again. looked.json holds what was seen, and is never overwritten.
"""

from __future__ import annotations

import re
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from resolve_tools import cache, sense
from resolve_tools.edit import EditError
from resolve_tools.media import MediaError, contact_sheets, grab_frame

EVERY, TALKING, MOST = 2.0, 6.0, 40      # seconds between looks, in a talking take, and the most looks at one clip
SURE, HEARD = 0.5, 0.5
LEVELS = ("seen", "likely", "maybe")
BATCH = 60                               # frames looked at before the result is saved
KIN = [line.split() for line in """
bus coach minibus shuttle
train railway railroad mrt lrt metro subway monorail tram streetcar
car automobile taxi cab
airplane plane aircraft flight
boat ferry ship speedboat sailboat
road highway expressway motorway
food meal dish cuisine lunch dinner breakfast
shop store storefront shopping
house home domicile
apartment condo condominium flat
bicycle bike cycling
motorcycle motorbike scooter
hotel resort hostel
university uni college campus
airport
sea ocean
beach seaside
mountain hill
forest jungle woods
child kid toddler baby
person adult
coffee cafe
market bazaar
sunset sunrise sunset_sunrise
night_sky night
""".strip().splitlines()]
ODD = {"buses": "bus", "people": "person", "children": "child", "men": "man", "women": "woman", "leaves": "leaf", "knives": "knife"}
VAGUE = set("other real toy misc structure material land outdoor conveyance machine liquid portal domicile adult raw "
            "good nice thing place time day way look here there going really very one get see know now go come".split())


def root(word: str) -> str:
    """One form for a word: "buses", "coach" and "bus" are the same thing to look for."""
    word = ODD.get(word, word)
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith(("sses", "ches", "shes", "xes")):
        word = word[:-2]
    elif word.endswith("s") and not word.endswith(("ss", "us", "is")) and len(word) > 3:
        word = word[:-1]
    return _KIN.get(word, word)


_KIN = {word: group[0] for group in KIN for word in group}


def roots(text: str) -> frozenset[str]:
    from resolve_tools.footage import SMALL, tokens
    return frozenset(root(t.plain) for t in tokens(re.split(r"[\s_/\\.\-]+", text)) if t.plain not in SMALL and not t.plain.isdigit())


def topic(label: str) -> frozenset[str]:
    """What a picture label is about, without the words that only sort it ("train_real", "road_other")."""
    parts = roots(label)
    return parts - VAGUE


# ---------------------------------------------------------------- looking

def tag(name: str, again: bool = False, log=print) -> dict[str, Any]:
    """Look at and listen to every clip that has not been, or has changed since."""
    from resolve_tools import footage
    if not sense.ready():
        raise MediaError("Tagging by itself needs a Mac with Apple's command line tools (xcode-select --install). "
                         "Without them, look at the sheets and add tags with --looked.")
    data, folder = footage.load(name), footage.index_folder(name)
    kept = {} if again else (cache.read_json(folder / "tags.json") or {})
    todo = [c for c in data["clips"] if (old := kept.get(c["key"])) is None or (old["bytes"], old["changed"]) != (c["bytes"], c["changed"])]
    away = [c for c in todo if not Path(c["path"]).is_file()]
    if away:
        log(f"  note: {len(away)} clips are on a drive that is not connected, so they are not tagged")
    todo = [c for c in todo if c not in away]
    looks = footage.looks(folder, todo)
    batches: list[list[dict[str, Any]]] = [[]]
    for clip in todo:                                  # whole clips, so that a stopped run loses little
        if sum(len(moments(c)) for c in batches[-1]) >= BATCH:
            batches.append([])
        batches[-1].append(clip)
    done = 0

    def work(batch: list[dict[str, Any]]) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
            def grab(job):
                i, (clip, at) = job
                try:
                    return clip["key"], at, grab_frame(clip["path"], at, Path(tmp) / f"{i:05d}.jpg", 480, looks[clip["hdr"]], quick=True)
                except MediaError:
                    return None
            frames = [f for f in pool.map(grab, enumerate((c, at) for c in batch for at in moments(c))) if f]
            sounds = dict(pool.map(_listen, batch))
            seen = sense.look([f[2] for f in frames])
        found: dict[str, list] = defaultdict(list)
        for (key, at, _), picture in zip(frames, seen):
            if "error" not in picture:
                found[key].append(_moment(at, picture))
        return {c["key"]: {"bytes": c["bytes"], "changed": c["changed"], "moments": found[c["key"]], "hear": sounds[c["key"]]} for c in batch}

    with ThreadPoolExecutor(2) as pool:                # one batch is recognised while the next is read from the drive
        for result in pool.map(work, [b for b in batches if b]):
            kept.update(result)
            done += len(result)
            cache.write_json(folder / "tags.json", kept)
            log(f"  {done}/{len(todo)} clips tagged")
    data = footage.load(name)
    (folder / "tags.md").write_text(index(data), encoding="utf-8")
    return {"folder": folder, "clips": len(data["clips"]), "new": len(todo)}


def moments(clip: dict[str, Any]) -> list[float]:
    talking = len(clip.get("heard") or []) > 1.2 * clip["seconds"]          # a presenter's take changes little
    count = max(1, min(MOST, round(clip["seconds"] / (TALKING if talking else EVERY))))
    return [round((i + 0.5) * clip["seconds"] / count, 2) for i in range(count)]


def _listen(clip: dict[str, Any]) -> tuple[str, dict[str, list[int]]]:
    heard: dict[str, list[int]] = defaultdict(list)
    if clip["sound"]:
        try:
            for second, sounds in enumerate(sense.hear(clip["path"])):
                for label, sure in sounds.items():
                    if sure >= HEARD and label not in ("speech", "music"):
                        heard[label].append(second)
        except MediaError:                              # an unreadable sound track must not stop the pictures
            pass
    return clip["key"], dict(heard)


def _moment(at: float, picture: dict[str, Any]) -> dict[str, Any]:
    faces = picture.get("faces", [])
    return {"at": at, "see": picture.get("labels", {}), "near": picture.get("parts", {}), "read": [t["text"] for t in picture.get("text", [])],
            "people": max(len(picture.get("people", [])), len(faces)), "face": max((f[3] for f in faces), default=0), "beauty": picture.get("beauty")}


def add_looked(name: str, given: dict[str, Any]) -> int:
    """What someone saw: {"clip key": [{"from": 0, "to": 4, "tags": ["bus"], "shot": "wide", "note": ""}, {"not": ["train"]}]}"""
    from resolve_tools import footage
    data, folder = footage.load(name), footage.index_folder(name)
    clips = {c["key"]: c for c in data["clips"]}
    looked = cache.read_json(folder / "looked.json") or {}
    wrong, count = [], 0
    if not isinstance(given, dict):
        raise EditError("Looked-at tags must be an object with clip keys.")
    for key, entries in given.items():
        if key not in clips:
            wrong.append(f"no clip {key!r}")
            continue
        for entry in entries if isinstance(entries, list) else [entries]:
            tags = entry.get("tags") or entry.get("not") if isinstance(entry, dict) else None
            start, stop = (entry.get("from", 0), entry.get("to", clips[key]["seconds"])) if isinstance(entry, dict) else (0, 0)
            if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
                wrong.append(f"{key}: give \"tags\" or \"not\" as a list of words")
            elif not 0 <= start < stop <= clips[key]["seconds"] + 0.1:
                wrong.append(f"{key}: {start} to {stop} is not inside the clip ({clips[key]['seconds']} s)")
            elif entry not in looked.setdefault(key, []):
                looked[key].append(entry)
                count += 1
    if wrong:
        raise EditError("Nothing was added:\n" + "\n".join(wrong))
    cache.write_json(folder / "looked.json", looked)
    (folder / "tags.md").write_text(index(footage.load(name)), encoding="utf-8")
    return count


# ---------------------------------------------------------------- finding

def evidence(clip: dict[str, Any]) -> list[dict[str, Any]]:
    """Everything known about what a clip shows: topic, level, from, to, why, how sure."""
    out: list[dict[str, Any]] = []
    end, denied = clip["seconds"], []

    def add(text, level, start, stop, why, sure, beauty=None):
        about = topic(text)
        if about:
            out.append({"key": clip["key"], "topic": about, "tag": text, "level": level, "from": round(max(start, 0), 2), "to": round(min(stop, end), 2),
                        "why": why, "sure": sure, "beauty": beauty})

    for entry in clip.get("looked") or []:
        denied += [topic(t) for t in entry.get("not", [])]
        for text in entry.get("tags", []):
            add(text, "seen", entry.get("from", 0), entry.get("to", end), entry.get("note") or "someone looked", 1.0)
    tagged = clip.get("tagged") or {}
    looks = tagged.get("moments") or []
    half = end / len(looks) / 2 if looks else 0
    for m in looks:
        span = (m["at"] - half, m["at"] + half)
        for label, sure in m["see"].items():
            add(label, "likely" if sure >= SURE else "maybe", *span, f"shows {label.replace('_', ' ')} ({sure:.0%})", sure, m["beauty"])
        for label, sure in m["near"].items():
            add(label, "maybe", *span, f"perhaps a small {label.replace('_', ' ')} ({sure:.0%})", sure * 0.5, m["beauty"])
        for text in m["read"]:
            for word in roots(text):
                if len(word) > 2:
                    add(word, "likely", *span, f"a sign reads {text!r}", 0.6, m["beauty"])
    for label, seconds in (tagged.get("hear") or {}).items():
        add(label, "maybe", min(seconds), max(seconds) + 1, f"sounds like {label.replace('_', ' ')}", 0.3)
    # the shoot's own folders only: every clip shares the ones above
    for part in (*Path(clip["path"]).parts[-3:-1], Path(clip["path"]).stem):
        for word in roots(part):
            if len(word) > 2:
                add(word, "likely", 0, end, f"named {part!r}", 0.55)
    return [e for e in out if e["level"] == "seen" or not any(e["topic"] >= d for d in denied)]


def gather(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Hits that touch in one clip become one stretch, with its best reason. Best first."""
    out: list[dict[str, Any]] = []
    for hit in sorted(hits, key=lambda h: (h["key"], LEVELS.index(h["level"]), h["from"])):
        last = out[-1] if out else None
        if last and last["key"] == hit["key"] and last["level"] == hit["level"] and hit["from"] <= last["to"] + 0.6:
            better = hit if hit["sure"] > last["sure"] else last
            last.update(to=max(last["to"], hit["to"]), why=better["why"], sure=better["sure"], tag=better["tag"],
                        beauty=max((b for b in (last["beauty"], hit["beauty"]) if b is not None), default=None))
        else:
            out.append(dict(hit))
    inside = lambda a, b: a["key"] == b["key"] and a["from"] >= b["from"] - 0.05 and a["to"] <= b["to"] + 0.05      # noqa: E731
    out = [h for h in out if not any(LEVELS.index(o["level"]) < LEVELS.index(h["level"]) and inside(h, o) for o in out)]
    return sorted(out, key=lambda h: (LEVELS.index(h["level"]), -h["sure"], -(h["beauty"] or 0)))


def find(data: dict[str, Any], words: list[str]) -> dict[str, list[dict[str, Any]]]:
    """Where any of these things is shown, and where it is said. "bus stop" needs both words."""
    wanted = [r for w in words if (r := roots(w))]
    if not wanted:
        raise EditError("Say what to look for, such as: bus")
    shown = [e for clip in data["clips"] for e in evidence(clip) if any(w <= e["topic"] for w in wanted)]
    said = []
    for clip in data["clips"]:
        heard = [(root(re.sub(r"\W", "", w[0].lower())), w) for w in clip["heard"]]
        for need in wanted:
            for i, (word, spoken) in enumerate(heard):
                near = {r for r, _ in heard[i:i + len(need) + 1]}
                if word in need and need <= near:
                    around = " ".join(w[0] for _, w in heard[max(0, i - 5):i + 7])
                    if not said or said[-1]["key"] != clip["key"] or spoken[1] > said[-1]["at"] + 4:
                        said.append({"key": clip["key"], "at": spoken[1], "words": around})
    return {"shown": gather(shown), "said": said}


def for_line(data: dict[str, Any], line: str, most: int = 4) -> dict[str, Any]:
    """Pictures for a script line: every tag whose words are all in the line. Also what it names that nobody filmed.

    Rare things count for more, so "the bus to the market" finds the bus before the hundred clips with a road.
    """
    said = roots(line) - VAGUE
    hits: dict[frozenset, list[dict[str, Any]]] = defaultdict(list)
    for clip, known in zip(data["clips"], _known(data)):
        quiet = len(clip["heard"]) < 6
        for e in known:
            if e["topic"] <= said and (quiet or not any(e["from"] < w[2] and w[1] < e["to"] for w in clip["heard"])):
                hits[e["topic"]].append(e)
    scored: dict[str, tuple[float, dict[str, Any]]] = {}
    maybe: list[dict[str, Any]] = []
    for about, found in hits.items():
        rare = len({e["key"] for e in found}) ** -0.5 * len(about)
        for hit in gather(found):
            if hit["level"] == "maybe":
                if hit["key"] not in {m["key"] for m in maybe}:      # the surest moment of a clip is enough
                    maybe.append(hit)
                continue
            worth = rare * ({"seen": 1.5, "likely": 1.0}[hit["level"]] + 0.3 * hit["sure"] + 0.2 * (hit["beauty"] or 0))
            before = scored.get(hit["key"])
            scored[hit["key"]] = (worth + (before[0] if before else 0), before[1] if before and before[1]["sure"] >= hit["sure"] else hit)
    best = [hit for _, hit in sorted(scored.values(), key=lambda s: -s[0])[:most]]
    known_words = {w for label in sense.vocabulary() for w in topic(label) if len(topic(label)) == 1} if any(c.get("tagged") for c in data["clips"]) else set()
    found_words = {w for about in hits for w in about}
    return {"use": best, "look": [m for m in maybe if m["key"] not in {b["key"] for b in best}][:most], "none": sorted((said & known_words) - found_words)}


def _known(data: dict[str, Any]) -> list[list[dict[str, Any]]]:
    if "_evidence" not in data:                          # the same for every line of a script
        data["_evidence"] = [evidence(c) for c in data["clips"]]
    return data["_evidence"]


# ---------------------------------------------------------------- writing it down

def index(data: dict[str, Any]) -> str:
    """The shoot by subject: every topic, with the clips and seconds that show it."""
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for clip in data["clips"]:
        for e in evidence(clip):
            if e["level"] == "seen" or e["level"] == "likely" and e["why"].startswith("shows"):
                by[" ".join(sorted(e["topic"]))].append(e)
    lines = [f"# What the footage shows: {data['name']}", "", "Only what was seen or plainly recognised. For small or doubtful things, signs, names and speech use `footage find`. `*` marks what someone has looked at.",
             "", "| Subject | Clips | Where |", "|---|---|---|"]
    for subject, found in sorted(by.items(), key=lambda kv: (len({e["key"] for e in kv[1]}), kv[0])):
        hits = gather(found)
        where = ", ".join(f"{h['key']}{'*' if h['level'] == 'seen' else ''} {h['from']:.0f}-{h['to']:.0f}s" for h in hits[:8])
        lines.append(f"| {subject} | {len({h['key'] for h in hits})} | {where}{', ...' if len(hits) > 8 else ''} |")
    return "\n".join(lines) + "\n"


def picture_sheet(data: dict[str, Any], hits: list[dict[str, Any]], out: Path, most: int = 24) -> list[Path]:
    """One frame from the middle of every hit, to look at before using it."""
    from resolve_tools import footage
    clips = {c["key"]: c for c in data["clips"]}
    looks = footage.looks(out.parent, data["clips"])
    for old in out.parent.glob(f"{out.stem}-*.jpg"):
        old.unlink()
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(5) as pool:
        def grab(job):
            i, hit = job
            clip, at = clips[hit["key"]], (hit["from"] + hit["to"]) / 2
            try:
                return grab_frame(clip["path"], at, Path(tmp) / f"{i:03d}.jpg", 340, looks[clip["hdr"]], quick=True), f"{hit['level']} {hit['key'][:22]} {at:.0f}s"
            except MediaError:
                return None
        return contact_sheets([f for f in pool.map(grab, enumerate(hits[:most])) if f], out)
