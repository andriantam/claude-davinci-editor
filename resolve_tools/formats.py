"""Learn a style from its best videos: find them, take each one apart the same way, and see what they share.

    resolve-editor format find "travel vlog" --minutes 8 25      candidates from YouTube, best performing first
    resolve-editor format study "travel vlog" ID ID ID ID ID     take the chosen ones apart and compare them
    resolve-editor format look "travel vlog" 2 --from 40 --to 52  one moment closely: picture and sound
    resolve-editor format check "travel vlog" FILE               a finished video against what they share

Everything goes to <cache>/formats/<slug>/: candidates.md, format.json and compare.md (numbers), and format.md, which is
written by whoever watched them. Each video's own study is in <cache>/studies/. Public pages only, never signed in.

Numbers come from pictures and sound, so they say how a film is made, not why it works. YouTube's "most replayed" curve is
the nearest public thing to where people stayed. Music and natural sound are estimates.
"""

from __future__ import annotations

import re
import statistics
import tempfile
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from resolve_tools import cache, sense, study
from resolve_tools.media import MediaError, contact_sheets, ffmpeg, grab_frame, probe

LONGEST = 45                 # minutes of one video worth taking apart
MOST_SHOTS = 240             # frames looked at in one video, spread evenly over its shots
PATIENCE = 5                 # seconds before asking a site a second time
MUSIC = 0.5                  # how sure, averaged over seven seconds. Camera sound without music stays under it
NATURAL = {"wind", "wind_rustling_leaves", "sea_waves", "water", "stream_burbling", "waterfall", "rain", "raindrop", "thunder", "bird", "bird_chirp_tweet",
           "bird_vocalization", "insect", "crowd", "chatter", "applause", "laughter", "cheering", "children_shouting", "train", "bus", "car_passing_by",
           "traffic_noise", "motorcycle", "boat_water_vehicle", "airplane", "subway_metro", "frying_food", "chopping_food", "dishes_pots_pans",
           "cutlery_silverware", "person_walking", "babble", "bell", "bicycle_bell", "church_bell", "door", "camera", "fire_crackle"}
EFFECTS = {"whoosh_swoosh_swish", "click", "thump_thud", "camera", "boom"}
MEASURES = {                 # key: (what it is, unit, may a check fail on it)
    "minutes": ("Length", "min", False),
    "median_shot": ("Typical shot", "s", True),
    "cuts_per_minute": ("Cuts a minute", "", True),
    "cuts_first_30s": ("Cuts in the first 30 s", "", True),
    "words_per_minute": ("Speaking speed", "words/min", True),
    "talk_share": ("Time with someone speaking", "%", True),
    "first_word_at": ("First word", "s", True),
    "longest_quiet": ("Longest stretch without speech", "s", True),
    "covered_share": ("Speech over pictures, no face seen", "%", True),
    "person_share": ("Shots with a person", "%", True),
    "close_share": ("Shots with a close face", "%", False),
    "centred_share": ("Faces in the centre, not on a third", "%", False),
    "face_height": ("Height of the eyes from the top", "%", False),
    "text_share": ("Shots with writing, signs included", "%", False),
    "brightness": ("Brightness", "of 100", True),
    "saturation": ("Colour strength", "of 100", True),
    "loudness": ("Loudness", "LUFS", True),
    "loudness_range": ("Quiet to loud", "LU", False),
    "music_share": ("Time with music (estimate)", "%", False),
    "music_parts": ("Separate stretches of music (estimate)", "", False),
    "natural_share": ("Time with sound of the place (estimate)", "%", False),
    "effects_per_minute": ("Effects heard a minute (estimate)", "", False),
}


def folder_of(name: str) -> Path:
    return cache.cache_root() / "formats" / cache.slugify(name)


# ---------------------------------------------------------------- finding the best

def _loader(**more: Any):
    try:
        import yt_dlp
    except ImportError as exc:
        raise MediaError("Searching needs yt-dlp. Install it with: pip install 'claude-video-editor[standalone]'") from exc
    return yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noprogress": True, "skip_download": True, "ignoreerrors": True, "logger": _Quiet(), **more})


class _Quiet:
    debug = info = warning = error = staticmethod(lambda _: None)


def search(words: str, most: int) -> list[dict[str, Any]]:
    """What YouTube shows for these words, by relevance and by number of views."""
    found = []
    for where in (f"ytsearch{most}:{words}", f"https://www.youtube.com/results?search_query={quote_plus(words)}&sp=CAMSAhAB"):
        with _loader(extract_flat="in_playlist", playlistend=most) as page:
            found += [e for e in ((page.extract_info(where, download=False) or {}).get("entries") or []) if e and e.get("id")]
    return found


def details(video: str) -> dict[str, Any] | None:
    with _loader() as page:
        e = page.extract_info(video if study.is_link(video) else f"https://www.youtube.com/watch?v={video}", download=False)
    if not e:
        return None
    born = datetime.strptime(e["upload_date"], "%Y%m%d").replace(tzinfo=timezone.utc) if e.get("upload_date") else None
    return {"id": e["id"], "title": e.get("title"), "by": e.get("channel") or e.get("uploader"), "link": e.get("webpage_url"), "seconds": e.get("duration") or 0,
            "views": e.get("view_count") or 0, "likes": e.get("like_count"), "comments": e.get("comment_count"), "followers": e.get("channel_follower_count"),
            "date": e.get("upload_date"), "days": max((datetime.now(timezone.utc) - born).days, 1) if born else None, "language": e.get("language"),
            "upright": (e.get("height") or 0) > (e.get("width") or 1), "thumbnail": e.get("thumbnail"),
            "chapters": [{"at": c["start_time"], "title": c["title"]} for c in e.get("chapters") or []],
            "replayed": [[round(h["start_time"], 1), round(h["end_time"], 1), round(h["value"], 3)] for h in e.get("heatmap") or []]}


def rank(videos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Best performing first: views, views a day, views for the size of the channel, and likes for the views.

    Each is a place among the candidates, not a raw number, so one enormous channel cannot win by size alone.
    """
    ways = {"views": (1.0, lambda v: v["views"]), "a day": (1.0, lambda v: v["views"] / v["days"] if v.get("days") else None),
            "per follower": (1.0, lambda v: v["views"] / v["followers"] if v.get("followers") else None),
            "liked": (1.0, lambda v: v["likes"] / v["views"] if v.get("likes") and v["views"] else None)}
    for v in videos:
        v["_sum"], v["_of"] = 0.0, 0.0
    for weight, way in ways.values():
        worth = sorted((x, i) for i, v in enumerate(videos) if (x := way(v)) is not None)
        for place, (_, i) in enumerate(worth):
            videos[i]["_sum"] += weight * (place + 1) / len(worth)
            videos[i]["_of"] += weight
    for v in videos:
        v["score"] = round(v.pop("_sum") / (v.pop("_of") or 1), 2)
    return sorted(videos, key=lambda v: -v["score"])


def find(name: str, also: list[str] | None = None, minutes: tuple[float, float] = (0, LONGEST), days: int = 1095, least_views: int = 10_000,
         upright: bool = False, language: str | None = None, most: int = 40, log=print) -> dict[str, Any]:
    folder = folder_of(name)
    searches = [name, *(also or [])]
    with ThreadPoolExecutor(3) as pool:
        pages = list(pool.map(lambda words: search(words, most), searches))
    pool_: dict[str, dict[str, Any]] = {}
    for entry in (e for page in pages for e in page):
        length = entry.get("duration") or 0
        if minutes[0] * 60 <= length <= minutes[1] * 60 and (entry.get("view_count") or 0) >= least_views:
            pool_.setdefault(entry["id"], entry)
    if not pool_:
        raise MediaError(f"Nothing found for {', '.join(map(repr, searches))} between {minutes[0]:g} and {minutes[1]:g} minutes with {least_views:,} views. "
                         "Try other words, a wider length or --views.")
    log(f"  {len(pool_)} videos fit. Reading the details of the most watched")
    short = sorted(pool_.values(), key=lambda e: -(e.get("view_count") or 0))[:40]
    with ThreadPoolExecutor(4) as pool:
        full = [v for v in pool.map(details, [e["id"] for e in short]) if v]
    full = [v for v in full if (not v["days"] or v["days"] <= days) and v["upright"] == upright
            and (not language or not v["language"] or v["language"].split("-")[0] == language)]
    if not full:
        raise MediaError(f"Nothing left that is {'upright' if upright else 'wide'} and newer than {days} days. Widen --days.")
    ranked, channels = [], set()
    for v in rank(full):                               # one film from each maker, or the format is only one person's habit
        if v["by"] not in channels:
            channels.add(v["by"])
            ranked.append(v)
    found = {"name": name, "searches": searches, "asked": datetime.now().strftime("%Y-%m-%d"), "videos": ranked}
    cache.ensure_root()
    cache.write_json(folder / "candidates.json", found)
    count = lambda n: "?" if n is None else f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}K" if n >= 1e3 else str(n)      # noqa: E731
    each = lambda top, bottom, unit="": f"{top / bottom:.1f}{unit}" if top and bottom else "?"      # noqa: E731
    rows = [f"| {i} | {v['id']} | {v['score']:.2f} | {count(v['views'])} | {count(v['followers'])} | {each(v['views'], v['followers'], 'x')} | "
            f"{each(1000 * (v['likes'] or 0), v['views'])} | {v['seconds'] / 60:.0f} | {v['date'] or '?'} | {v['language'] or '?'} | {v['by']} | {(v['title'] or '').replace('|', '/')} |"
            for i, v in enumerate(ranked[:20], 1)]
    (folder / "candidates.md").write_text("\n".join([
        f"# Candidates: {name}", "", f"Searched {found['asked']} for: {', '.join(searches)}. One film per channel. Score is the average place among them for views, "
        "views a day, views for the channel's size, and likes for the views. Watch time is not public. "
        "Very many views for the channel with few likes often means that the views were paid for.", "",
        "| # | Id | Score | Views | Followers | Views per follower | Likes per 1,000 views | Minutes | Date | Language | By | Title |", "|" + "---|" * 12, *rows]) + "\n", encoding="utf-8")
    return {"folder": folder, "videos": ranked, "covers": covers(ranked[:20], folder / "covers.jpg")}


def _fetch(link: str, out: Path) -> Path | None:
    try:
        with urllib.request.urlopen(urllib.request.Request(link, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as page:
            raw = out.with_suffix(".raw")
            raw.write_bytes(page.read(8_000_000))
        ffmpeg("-v", "error", "-i", raw, "-frames:v", 1, "-vf", "scale=-2:270", out)
        raw.unlink()
        return out
    except (OSError, ValueError, MediaError):
        return None


def covers(videos: list[dict[str, Any]], out: Path) -> list[Path]:
    """The pictures people chose to click on."""
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(5) as pool:
        got = pool.map(lambda job: (_fetch(job[1]["thumbnail"], Path(tmp) / f"{job[0]}.jpg") if job[1].get("thumbnail") else None, f"#{job[0]} {job[1]['id']}"), enumerate(videos, 1))
        return contact_sheets([g for g in got if g[0]], out)


# ---------------------------------------------------------------- taking one apart

def _share(part: float, whole: float) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


def _stretches(on: list[bool], least: int) -> list[tuple[int, int]]:
    out, start = [], None
    for i, now in enumerate([*on, False]):
        if now and start is None:
            start = i
        elif not now and start is not None:
            if i - start >= least:
                out.append((start, i))
            start = None
    return out


def music(sounds: list[dict[str, float]]) -> list[bool]:
    """Seconds that probably have music. One second alone is too easily wrong, so seven are averaged."""
    raw = [s.get("music", 0) for s in sounds]
    return [statistics.mean(raw[max(0, i - 3):i + 4]) >= MUSIC for i in range(len(raw))]


def picture_measures(shots: list[dict[str, Any]], seen: list[dict[str, Any]]) -> dict[str, Any]:
    """What is in the frame and where, one look per shot."""
    pairs = [(s, p) for s, p in zip(shots, seen) if p and "error" not in p]
    if not pairs:
        return {}
    biggest = [max(p["faces"], key=lambda f: f[3], default=None) for _, p in pairs]
    faces = [f for f in biggest if f and f[3] >= 0.06]
    middle = [f[0] + f[2] / 2 for f in faces]
    said = [(s["seconds"], bool(f) and f[3] >= 0.06) for (s, _), f in zip(pairs, biggest) if len(s.get("said", "").split()) >= 2]
    shows: Counter = Counter()
    from resolve_tools.tags import topic
    for _, p in pairs:
        shows.update({" ".join(sorted(topic(k))) for k, v in p["labels"].items() if v >= 0.5 and topic(k)})
    return {"person_share": _share(sum(bool(p["people"] or f) for (_, p), f in zip(pairs, biggest)), len(pairs)),
            "close_share": _share(sum(f[3] >= 0.33 for f in faces), len(pairs)),
            "centred_share": _share(sum(abs(x - 0.5) < 0.085 for x in middle), len(middle)) if middle else None,
            "face_height": round(100 * statistics.median(f[1] + 0.4 * f[3] for f in faces), 1) if faces else None,
            "text_share": _share(sum(bool(p["text"]) for _, p in pairs), len(pairs)),
            "covered_share": _share(sum(t for t, face in said if not face), sum(t for t, _ in said)) if said else None,
            "shows": [[k, _share(n, len(pairs))] for k, n in shows.most_common(24)]}


def sound_measures(sounds: list[dict[str, float]], seconds: float) -> dict[str, Any]:
    if not sounds:
        return {}
    on = music(sounds)
    runs = _stretches(on, 5)
    natural = Counter(k for s in sounds for k, v in s.items() if k in NATURAL and v >= 0.4)
    hits = [i for i, s in enumerate(sounds) if any(s.get(k, 0) >= 0.4 for k in EFFECTS)]
    return {"music_share": _share(sum(b - a for a, b in runs), len(sounds)), "music_parts": len(runs), "music_at": runs,
            "natural_share": _share(sum(any(s.get(k, 0) >= 0.4 for k in NATURAL) for s in sounds), len(sounds)),
            "natural": natural.most_common(8), "effects_per_minute": round(len(hits) / max(seconds / 60, 0.1), 1), "effects_at": hits[:80]}


def speech_measures(words: list[list], seconds: float) -> dict[str, Any]:
    if not words:
        return {"talk_share": 0.0, "longest_quiet": round(seconds, 1)}
    edges = [(0.0, 0.0), *((w[1], w[2]) for w in words), (seconds, seconds)]
    gaps = [(b[0] - a[1], a[1]) for a, b in zip(edges, edges[1:])]
    return {"talk_share": _share(seconds - sum(g for g, _ in gaps if g > 1.0), seconds), "longest_quiet": round(max(gaps)[0], 1),
            "quiet_at": [[round(at, 1), round(g, 1)] for g, at in sorted(gaps, reverse=True)[:8] if g >= 2]}


def peaks(replayed: list[list[float]], most: int = 4) -> list[dict[str, float]]:
    """Where people went back to. The opening always scores high, because every viewing starts there, so it is left out."""
    if len(replayed) < 10:
        return []
    values = [v for _, _, v in replayed]
    usual = statistics.median(values)
    tops = [i for i in range(3, len(values) - 1) if values[i] >= max(values[i - 1], values[i + 1]) and values[i] > usual * 1.15]
    chosen: list[int] = []
    for i in sorted(tops, key=lambda i: -values[i]):
        if all(abs(i - c) > 4 for c in chosen):
            chosen.append(i)
    return [{"from": replayed[i][0], "to": replayed[i][1], "times_usual": round(values[i] / usual, 2)} for i in sorted(chosen[:most])]


def read(made: dict[str, Any], folder: Path, video: Path, about: dict[str, Any] | None = None) -> dict[str, Any]:
    """Everything measured about one studied video, with sheets of its opening and its most replayed moments."""
    shots, seconds = made["shots"], made["format"]["duration"]
    step = max(1, -(-len(shots) // MOST_SHOTS))
    some = shots[::step]
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(5) as pool:
        listening = pool.submit(sense.hear, video) if made["sound"] else None
        def grab(job):
            i, shot = job
            try:
                return grab_frame(video, shot["start"] + shot["seconds"] / 2, Path(tmp) / f"{i:04d}.jpg", 480, quick=True)
            except MediaError:
                return None
        frames = list(pool.map(grab, enumerate(some))) if sense.ready() else []
        looked = iter(sense.look([f for f in frames if f]))
        seen = [next(looked, {}) if f else {} for f in frames]
        sounds = listening.result() if listening else []
    speech, pace, high = made["speech"] or {}, made["pace"], peaks((about or {}).get("replayed", []))
    measures = {"minutes": round(seconds / 60, 1), "median_shot": pace["median_shot"], "cuts_per_minute": round((pace["shots"] - 1) / seconds * 60, 1),
                "cuts_first_30s": sum(0 < s["start"] <= 30 for s in shots), "words_per_minute": speech.get("words_per_minute"), "first_word_at": speech.get("first_word_at"),
                **{k: made["picture"][k] for k in ("brightness", "saturation")},
                "loudness": (made["sound"] or {}).get("lufs"), "loudness_range": (made["sound"] or {}).get("range"),
                **(speech_measures(speech["words"], seconds) if speech.get("words") is not None else {}),
                **picture_measures(some, seen), **sound_measures(sounds, seconds)}
    sheets = strip(video, folder / "opening.jpg", 0, min(30, seconds), 30)
    for i, peak in enumerate(high, 1):
        middle = (peak["from"] + peak["to"]) / 2
        peak["said"] = " ".join(w[0] for w in speech.get("words", []) if peak["from"] <= w[1] < peak["to"])[:400]
        sheets += strip(video, folder / f"replayed{i}.jpg", max(0, middle - 8), min(seconds, middle + 8), 16)
    return {"about": about, "measures": measures, "replayed": high, "sheets": [str(s) for s in sheets]}


def strip(video: Path, out: Path, start: float, stop: float, count: int) -> list[Path]:
    """Evenly spaced frames of one stretch."""
    for old in out.parent.glob(f"{out.stem}-*.jpg"):
        old.unlink()
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(5) as pool:
        def grab(i):
            at = start + (i + 0.5) * (stop - start) / count
            try:
                return grab_frame(video, at, Path(tmp) / f"{i:03d}.jpg", 300, quick=True), f"{at:.1f}s"
            except MediaError:
                return None
        return contact_sheets([f for f in pool.map(grab, range(count)) if f], out, per_sheet=40)


# ---------------------------------------------------------------- comparing

def take_apart(name: str, sources: list[str], language: str | None = None, log=print) -> dict[str, Any]:
    """Study each video and write down what they share. Videos already studied for this format are not read again."""
    folder = folder_of(name)
    cache.ensure_root()
    known = {v["id"]: v for v in (cache.read_json(folder / "candidates.json") or {}).get("videos", [])}
    jobs = []
    for source in dict.fromkeys(sources):
        file = Path(source).expanduser()
        label = file.stem if file.is_file() else source
        about = known.get(source)
        if not about and not file.is_file():
            about = details(source)
            if not about:
                raise MediaError(f"Could not read {source!r}. Give a video's id from candidates.md, a public link, or a file. "
                                 "If the site wants a sign-in, save the video yourself and give the file.")
            label = about["id"]
        jobs.append({"id": label, "study": f"{cache.slugify(name)}-{cache.slugify(label)}", "about": about, "file": file.resolve() if file.is_file() else None})

    def ready(job):
        where = study.study_folder(job["study"])
        if job["file"] or (where / "reading.json").exists():
            return None
        for old in where.glob("source.*"):             # fetched by a run that was stopped later on
            if old.suffix == ".mp4":
                return old, {"title": job["about"]["title"], "by": job["about"]["by"], "link": job["about"]["link"]}
        log(f"  fetching {job['about']['title']}")
        try:
            return study.download(job["about"]["link"], where, height=720, minutes=LONGEST)
        except MediaError:                             # sites refuse one now and then; asked once more, never worked around
            time.sleep(PATIENCE)
        try:
            return study.download(job["about"]["link"], where, height=720, minutes=LONGEST)
        except MediaError as exc:
            return exc

    with ThreadPoolExecutor(2) as pool:
        fetched = list(pool.map(ready, jobs))
    refused = [(job, got) for job, got in zip(jobs, fetched) if isinstance(got, MediaError)]
    for job, why in refused:
        log(f"  note: left out {job['about']['title']}: {str(why).splitlines()[0]}")
    if refused and len(refused) == len(jobs):
        raise MediaError("None of the videos could be fetched. Try again later, or save them yourself and give the files.")
    if refused:
        log("  To make up the number, run this again with the same ids and others from candidates.md. What is done is not read again.")
    pairs = [(job, got) for job, got in zip(jobs, fetched) if not isinstance(got, MediaError)]
    jobs, videos = [job for job, _ in pairs], []
    for n, (job, got) in enumerate(pairs, 1):
        where = study.study_folder(job["study"])
        done = cache.read_json(where / "reading.json")
        if not done:
            log(f"{n}/{len(jobs)} {(job['about'] or {}).get('title') or job['id']}")
            source = str(job["file"]) if job["file"] else job["about"]["link"]
            made = study.run(source, name=job["study"], language=language, log=log, ready=got, every_shot=False)["study"]
            done = read(made, where, job["file"] or got[0], job["about"])
            cache.write_json(where / "reading.json", done)
        videos.append({"n": n, "id": job["id"], "study": job["study"], "file": str(job["file"]) if job["file"] else None, **done})
    data = {"name": name, "studied": datetime.now().strftime("%Y-%m-%d"), "videos": videos, "shared": shared([v["measures"] for v in videos])}
    cache.write_json(folder / "format.json", data)
    (folder / "compare.md").write_text(compare_page(data), encoding="utf-8")
    return {"folder": folder, "data": data}


def shared(measures: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    out = {}
    for key in MEASURES:
        values = [m[key] for m in measures if m.get(key) is not None]
        if values:
            out[key] = {"low": min(values), "middle": round(statistics.median(values), 1), "high": max(values), "of": len(values)}
    return out


def _at(seconds: float) -> str:
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


def compare_page(data: dict[str, Any]) -> str:
    videos = data["videos"]
    out = [f"# {data['name']}: {len(videos)} videos compared", "", f"Studied {data['studied']}. A range that is wide is a choice; a range that is narrow is the format.", ""]
    for v in videos:
        a = v.get("about") or {}
        out.append(f"{v['n']}. **{a.get('title') or v['id']}**" + (f", {a['by']}, {a['views']:,} views, {a['link']}" if a else "") + f" (study: `studies/{cache.slugify(v['study'])}/`)")
    out += ["", "| | " + " | ".join(str(v["n"]) for v in videos) + " | Lowest | Middle | Highest |", "|---|" + "---|" * (len(videos) + 3)]
    for key, (label, unit, _) in MEASURES.items():
        if s := data["shared"].get(key):
            cells = ["" if v["measures"].get(key) is None else f"{v['measures'][key]:g}" for v in videos]
            out.append(f"| {label}{f' ({unit})' if unit else ''} | {' | '.join(cells)} | {s['low']:g} | **{s['middle']:g}** | {s['high']:g} |")
    everywhere = Counter(k for v in videos for k, _ in v["measures"].get("shows", []))
    common = [k for k, n in everywhere.most_common() if n >= max(2, len(videos) - 1)]
    out += ["", "## What the pictures are of", "", "In nearly all of them: " + (", ".join(common[:20]) or "nothing in common"), ""]
    out += [f"- {v['n']}: " + ", ".join(f"{k} {s:.0f}%" for k, s in v["measures"].get("shows", [])[:12]) for v in videos]
    out += ["", "## Sound of the place, heard most", ""] + [f"- {v['n']}: " + (", ".join(f"{k.replace('_', ' ')} {n}s" for k, n in v["measures"].get("natural", [])) or "none") for v in videos]
    out += ["", "## Longest stretches without speech", ""] + [f"- {v['n']}: " + (", ".join(f"{_at(a)} for {g:.0f}s" for a, g in v["measures"].get("quiet_at", [])[:5]) or "none") for v in videos]
    out += ["", "## Moments people went back to (YouTube's most replayed, opening left out)", ""]
    for v in videos:
        out += [f"- {v['n']}, {_at(p['from'])} to {_at(p['to'])}, {p['times_usual']}x the usual. Said: {p['said'] or 'nothing'}" for p in v["replayed"]] or [f"- {v['n']}: not public, or no clear peak"]
    out += ["", "## Chapters", ""]
    for v in videos:
        marks = (v.get("about") or {}).get("chapters") or []
        out.append(f"- {v['n']}: " + (" / ".join(f"{_at(c['at'])} {c['title']}" for c in marks) or "none given"))
    out += ["", "## First words", ""]
    for v in videos:
        speech = (cache.read_json(study.study_folder(v["study"]) / "study.json") or {}).get("speech") or {}
        out.append(f"- {v['n']}: " + (" ".join(w[0] for w in speech.get("words", []) if w[1] < 30) or "nobody speaks in the first 30 s"))
    return "\n".join(out) + "\n"


def load(name: str) -> dict[str, Any]:
    data = cache.read_json(folder_of(name) / "format.json")
    if not data:
        have = ", ".join(repr(f["name"]) for f in listing())
        raise MediaError(f"No format called {name!r}. " + (f"There is: {have}." if have else "Study one first: resolve-editor format find."))
    return data


def listing() -> list[dict[str, Any]]:
    files = sorted((cache.cache_root() / "formats").glob("*/format.json"))
    return [{"name": d["name"], "studied": d["studied"], "videos": len(d["videos"]), "folder": f.parent, "written": (f.parent / "format.md").is_file()}
            for f in files if (d := cache.read_json(f))]


def look(name: str, number: int, start: float, stop: float) -> list[Path]:
    """One stretch of one video, closely: forty frames, and a drawing of its sound."""
    data = load(name)
    video = next((v for v in data["videos"] if v["n"] == number), None)
    if not video:
        raise MediaError(f"There are videos 1 to {len(data['videos'])}.")
    where = study.study_folder(video["study"])
    source = Path(video["file"]) if video["file"] else next((p for p in where.glob("source.*")), None)
    if not source or not source.is_file():
        raise MediaError("That video is no longer here. Study it again.")
    if not 0 <= start < stop <= probe(source)["duration"] + 1:
        raise MediaError(f"{start:g} to {stop:g} s is not inside the video.")
    made = strip(source, folder_of(name) / f"look-{number}-{start:.0f}.jpg", start, stop, 40)
    drawing = folder_of(name) / f"look-{number}-{start:.0f}-sound.png"
    if probe(source)["has_audio"]:
        ffmpeg("-v", "error", "-ss", start, "-t", stop - start, "-i", source, "-lavfi", "showspectrumpic=s=1400x480:mode=combined:scale=log:fscale=log:legend=1", drawing)
        made.append(drawing)
    return made


# ---------------------------------------------------------------- holding a finished video to it

def judge(data: dict[str, Any], measures: dict[str, Any]) -> list[tuple[bool | None, str]]:
    """Against the lowest and highest of the studied videos, with a little room. None is for reading, not a failure."""
    out: list[tuple[bool | None, str]] = []
    for key, (label, unit, strict) in MEASURES.items():
        s, value = data["shared"].get(key), measures.get(key)
        if not s or value is None:
            continue
        room = max(0.15 * abs(s["middle"]), 0.15 * (s["high"] - s["low"]), 0.5)
        fits = s["low"] - room <= value <= s["high"] + room
        text = f"{label}: {value:g} {unit}".rstrip() + f" (theirs {s['low']:g} to {s['high']:g}, middle {s['middle']:g})"
        if key.startswith("music") and not measures.get("music_share"):
            out.append((None, f"{label}: none. Theirs {s['low']:g} to {s['high']:g}. Add music only when the user asks for it"))
        else:
            out.append((fits if strict or fits else None, text))
    return out


def check(name: str, file: str, language: str | None = None, log=print) -> dict[str, Any]:
    data, path = load(name), Path(file).expanduser().resolve()
    if not path.is_file():
        raise MediaError(f"File not found: {path}")
    label = f"check-{path.parent.name}-{path.stem}"
    made = study.run(str(path), name=label, language=language, log=log, every_shot=False)
    done = read(made["study"], made["folder"], path)
    cache.write_json(made["folder"] / "reading.json", done)
    return {"results": judge(data, done["measures"]), "sheets": done["sheets"], "folder": made["folder"]}
