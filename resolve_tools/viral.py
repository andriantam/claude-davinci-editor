"""The daily viral study: find the best videos nobody has studied yet, take them apart, and keep the list.

    resolve-editor viral pick youtube|reel [--count 5] [--days 30]   the best not studied yet, with every candidate ranked
    resolve-editor viral add LINK...                                  a video or reel from any public link (Instagram, TikTok, YouTube)
    resolve-editor viral study youtube|reel LINK...                   take them apart (as format study does) and record them
    resolve-editor viral skip LINK REASON                             a video that cannot be studied, so it is not picked again
    resolve-editor viral check LINK-OR-ID                             was it studied already? exit 0 if so
    resolve-editor viral forget LINK-OR-ID                            remove it from the list, so it may be studied again
    resolve-editor viral list                                         write and print every video studied

Nothing is studied twice. Every video is kept in <cache>/viral/studied.json by platform and id, whatever day it was studied,
and the human list is <cache>/viral/studied.md. Both are in the cache, which git ignores. Notes for each study are written by
whoever watched it, to <cache>/viral/notes/. Public pages only: nobody is signed in and no browser cookies are used.
"""

from __future__ import annotations

import base64
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from resolve_tools import cache, formats, study

KINDS = ("youtube", "reel")
DAYS = 30                                   # posted this recently, at most
LEAST_VIEWS = 20_000                        # below this, the count says little about how good a video is
LONG_FILM = (180, 3600)                     # seconds: a YouTube film worth taking apart
REEL = 90                                   # seconds: the longest reel
MOST_SEARCHED = 40                          # results asked for per search
READ_MOST = 15                              # pages read in full per run, most viewed first: YouTube refuses bursts of them
PAUSE = 3.0                                 # seconds between page reads
REFUSED = re.compile(r"not a bot|HTTP Error 429|too many requests|sign in to confirm", re.I)
MUSIC = re.compile(r"official (music )?video|lyric|karaoke|\bmv\b", re.I)
QUERIES = {                                 # a few searches a day, on purpose: each one is a request to YouTube
    "youtube": ["viral video", "property tour", "condo tour", "day in the life vlog"],
    "reel": ["viral shorts", "property shorts", "condo shorts"],
}


# ---------------------------------------------------------------- the list

def root() -> Path:
    return cache.cache_root() / "viral"


def _today() -> str:
    return date.today().isoformat()


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def load() -> dict[str, Any]:
    file = root() / "studied.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {"videos": {}}


def save(data: dict[str, Any]) -> None:
    _write(root() / "studied.json", json.dumps(data, indent=2, ensure_ascii=False))
    write_list(data)


def note_file(key: str) -> Path:
    return root() / "notes" / f"{cache.slugify(key)}.md"


def _count(n: int | None) -> str:
    return "?" if n is None else f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}K" if n >= 1e3 else str(n)


def write_list(data: dict[str, Any]) -> Path:
    """The list a person reads: every video, newest study first. Regenerated on every change."""
    rows = []
    for e in sorted(data["videos"].values(), key=lambda e: (e.get("studied_on") or "", e["key"]), reverse=True):
        notes = f"`notes/{note_file(e['key']).name}`" if note_file(e["key"]).exists() else e.get("note", "")
        title = (e.get("title") or "").replace("|", "/")
        rows.append(f"| {e.get('studied_on') or '?'} | {e['status']} | {e.get('kind') or '?'} | {e.get('platform') or '?'} | {e.get('id') or '?'} "
                    f"| {title} | {(e.get('by') or '').replace('|', '/')} | {_count(e.get('views'))} | {e.get('link') or ''} | {notes} |")
    text = ["# Videos studied", "",
            f"{len(data['videos'])} videos, newest study first. Nothing here is studied again. Written by `resolve-editor viral`; "
            "do not edit by hand. Each study's notes are in `notes/`.", "",
            "| Studied | Status | Kind | Platform | Id | Title | By | Views | Link | Notes |", "|" + "---|" * 10, *rows]
    return _write(root() / "studied.md", "\n".join(text) + "\n")


def key_of(platform: str, video_id: str) -> str:
    return f"{platform.lower()}:{video_id}"


def record(key: str, status: str, note: str = "", fields: dict[str, Any] | None = None) -> dict[str, Any]:
    """Put a video on the list as studied or skipped. A skipped one is not picked again until forgotten."""
    if status not in ("studied", "skipped"):
        raise ValueError(f"status must be studied or skipped, not {status!r}")
    data = load()
    entry = {"key": key, **data["videos"].get(key, {}), **(fields or {}), "status": status, "studied_on": _today()}
    if note:
        entry["note"] = note
    data["videos"][key] = entry
    save(data)
    return entry


def forget(target: str) -> bool:
    data = load()
    key = key_for(target)
    if data["videos"].pop(key, None) is None:
        return False
    save(data)
    return True


def key_for(target: str) -> str:
    """The list's key for a YouTube id, a YouTube link, or any other public link (read from its page)."""
    found = re.search(r"(?:v=|youtu\.be/|/shorts/)([\w-]{11})", target) or re.fullmatch(r"([\w-]{11})", target)
    if found:
        return key_of("youtube", found.group(1))
    info = fetch(target)
    if info is None:
        raise formats.MediaError(f"Could not read {target!r}. Give a YouTube id or link, or a public Instagram or TikTok link.")
    return info["key"]


def check(target: str) -> dict[str, Any] | None:
    return load()["videos"].get(key_for(target))


# ---------------------------------------------------------------- reading a video's numbers

def age(day: str | None) -> int | None:
    if not day:
        return None
    born = datetime.strptime(day, "%Y%m%d").replace(tzinfo=timezone.utc)
    return max((datetime.now(timezone.utc) - born).days, 1)


def describe(info: dict[str, Any]) -> dict[str, Any]:
    """The numbers that rank a video, from what its page says. Likes and comments are None when hidden."""
    platform = str(info.get("extractor_key") or "web").lower()
    views, likes, comments = info.get("view_count") or 0, info.get("like_count"), info.get("comment_count")
    days = age(info.get("upload_date"))
    return {"key": key_of(platform, info["id"]), "platform": platform, "id": info["id"], "title": info.get("title") or "",
            "by": info.get("channel") or info.get("uploader") or "", "link": info.get("webpage_url") or "",
            "seconds": info.get("duration") or 0, "views": views, "likes": likes, "comments": comments,
            "followers": info.get("channel_follower_count"), "date": info.get("upload_date"), "days": days,
            "per_day": round(views / days) if views and days else None,
            "engagement": round(((likes or 0) + (comments or 0)) / views, 4) if views and (likes is not None or comments is not None) else None,
            "upright": (info.get("height") or 0) > (info.get("width") or 1),
            "categories": info.get("categories") or []}


def fetch(link: str) -> dict[str, Any] | None:
    """A video's numbers from its public page. Nothing is downloaded and nobody is signed in.

    A refusal (a bot check, or too many requests) stops the run with a MediaError: it is never worked around.
    Any other failure means the video is not a candidate today.
    """
    try:
        with formats._loader(ignoreerrors=False) as page:
            info = page.extract_info(link, download=False)
    except Exception as exc:  # yt-dlp's own message says whether the site refused us
        if REFUSED.search(str(exc)):
            raise formats.MediaError("YouTube is refusing automated reads right now (a bot check or too many requests). "
                                     "Nothing was worked around: try again later today, or tomorrow.") from exc
        return None
    return describe(info) if info and info.get("id") else None


def eligible(v: dict[str, Any], kind: str, window: int = DAYS, least_views: int = LEAST_VIEWS) -> bool:
    if not v["views"] or v["views"] < least_views or v["days"] is None or v["days"] > window:
        return False
    if "Music" in v["categories"] or MUSIC.search(v["title"]):
        return False                               # songs are not what a film or reel teaches
    if kind == "reel":
        return v["upright"] and 0 < v["seconds"] <= REEL
    return not v["upright"] and LONG_FILM[0] <= v["seconds"] <= LONG_FILM[1]


def rank(videos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Best first. Views, views a day and engagement, each as a place among the candidates, so one huge number cannot win alone."""
    places: dict[int, list[float]] = {i: [] for i in range(len(videos))}
    for measure in (lambda v: v["views"], lambda v: v["per_day"], lambda v: v["engagement"]):
        worth = sorted((measure(v), i) for i, v in enumerate(videos) if measure(v) is not None)
        for place, (_, i) in enumerate(worth, 1):
            places[i].append(place / len(worth))
    for i, v in enumerate(videos):
        v["score"] = round(sum(places[i]) / len(places[i]), 2) if places[i] else 0.0
    return sorted(videos, key=lambda v: -v["score"])


def pick(videos: list[dict[str, Any]], count: int, data: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The best `count` not studied yet, one from each channel. Returns the chosen ones, and every fresh candidate best first."""
    studied = (data or load())["videos"]
    fresh = [v for v in videos if v["key"] not in studied]
    ranked = rank(fresh)
    chosen, channels = [], set()
    for v in ranked:
        channel = v["by"] or v["key"]
        if channel in channels:
            continue
        channels.add(channel)
        chosen.append(v)
        if len(chosen) == count:
            break
    return chosen, ranked


# ---------------------------------------------------------------- finding candidates

def queries(kind: str) -> list[str]:
    """Searches for a kind. A file in the cache, one search a line, replaces the starting list."""
    file = root() / f"queries-{kind}.txt"
    if file.exists():
        lines = [line.strip() for line in file.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
        if lines:
            return lines
    return QUERIES[kind]


UPLOADED = {"hour": 1, "today": 2, "week": 3, "month": 4, "year": 5}     # YouTube's own upload-date filters


def sort_filter(uploaded: int) -> str:
    """The search page's filter: most viewed first, uploaded within the given window, videos only. Protobuf, base64 without padding."""
    return base64.urlsafe_b64encode(bytes([0x08, 0x03, 0x12, 0x04, 0x08, uploaded, 0x10, 0x01])).decode().rstrip("=")


def recent(words: str, most: int, uploaded: int = UPLOADED["month"]) -> list[dict[str, Any]]:
    """The most viewed videos posted within the window for these words. Relevance alone brings old films."""
    url = f"https://www.youtube.com/results?search_query={quote_plus(words)}&sp={sort_filter(uploaded)}"
    with formats._loader(extract_flat="in_playlist", playlistend=most) as page:
        return [e for e in ((page.extract_info(url, download=False) or {}).get("entries") or []) if e and e.get("id")]


def _read_log() -> dict[str, Any]:
    file = root() / "read.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}


def pool(kind: str, words: list[str], window: int, least_views: int, log=print) -> list[dict[str, Any]]:
    """YouTube search, then the most promising results read in full, one at a time. Instagram and TikTok cannot be searched: use `add`.

    A page read today is not read again today. A refusal from YouTube ends the reading and is said, never worked around.
    """
    uploaded = UPLOADED["week"] if window <= 7 else UPLOADED["month"] if window <= 31 else UPLOADED["year"]
    with ThreadPoolExecutor(2) as workers:
        pages = list(workers.map(lambda w: recent(w, MOST_SEARCHED, uploaded), words))
    flat: dict[str, dict[str, Any]] = {}
    for entry in (e for page in pages for e in page):
        seconds = entry.get("duration") or 0
        fits = seconds <= REEL if kind == "reel" else seconds >= LONG_FILM[0]
        if entry.get("id") and fits and (entry.get("view_count") or 0) >= least_views and not MUSIC.search(entry.get("title") or ""):
            flat.setdefault(entry["id"], entry)
    if not any(pages):
        log("  the searches returned nothing at all: YouTube may be refusing searches as well, or the words found nothing this month")
    most = sorted(flat.values(), key=lambda e: -(e.get("view_count") or 0))[:READ_MOST]
    log(f"  {len(flat)} {kind} results fit by length, views and title; reading the {len(most)} most watched, one at a time")
    today, reads, found_now, kept = _today(), _read_log(), False, []
    for entry in most:
        seen = reads.get(entry["id"])
        if seen and seen.get("read_on") == today:
            found = seen["info"]
        else:
            if found_now:
                time.sleep(PAUSE)
            try:
                found = fetch(f"https://www.youtube.com/watch?v={entry['id']}")
            except formats.MediaError as exc:
                log(f"  {exc}")
                break
            found_now = True
            reads[entry["id"]] = {"read_on": today, "info": found}
        if found and eligible(found, kind, window, least_views):
            kept.append(found)
    _write(root() / "read.json", json.dumps(reads, indent=2, ensure_ascii=False))
    return kept


def added() -> dict[str, dict[str, Any]]:
    file = root() / "added.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}


def add(links: list[str], log=print) -> list[dict[str, Any]]:
    """Read links found elsewhere (for example on the web) and keep them as candidates for the next pick."""
    found, store = [], added()
    for link in dict.fromkeys(links):
        info = fetch(link)
        if info is None:
            log(f"  could not read {link}: not kept (check the link is public and the page is not refusing automated reading)")
            continue
        store[info["key"]] = {**info, "added_on": _today()}
        found.append(info)
    _write(root() / "added.json", json.dumps(store, indent=2, ensure_ascii=False))
    return found


def _per_thousand(share: float | None) -> str:
    return "?" if share is None else f"{share * 1000:.0f}"


def write_candidates(folder: Path, kind: str, ranked: list[dict[str, Any]], chosen: set[str], window: int) -> Path:
    rows = [f"| {i} | {'PICK' if v['key'] in chosen else ''} | {v['key']} | {v['score']:.2f} | {_count(v['views'])} | {_count(v['per_day'])} "
            f"| {_per_thousand(v['engagement'])} | {v['seconds']} s | {v['date'] or '?'} | {v['by']} "
            f"| {v['title'].replace('|', '/')} | {v['link']} |" for i, v in enumerate(ranked[:30], 1)]
    text = [f"# Candidates: {kind}, {_today()}", "",
            f"Posted within {window} days, not studied yet, one per channel. Score is the average place for views, views a day and engagement. "
            "Engagement is likes plus comments over views, per 1,000. Watch time is not public.", "",
            "| # | Pick | Key | Score | Views | Views a day | Engagement per 1,000 | Length | Date | By | Title | Link |", "|" + "---|" * 12, *rows]
    _write(folder / "candidates.md", "\n".join(text) + "\n")
    _write(folder / "candidates.json", json.dumps(ranked[:30], indent=2, ensure_ascii=False))
    return folder / "candidates.md"


def next_picks(kind: str, count: int = 5, window: int = DAYS, least_views: int = LEAST_VIEWS, log=print) -> dict[str, Any]:
    if kind not in KINDS:
        raise ValueError(f"kind must be youtube or reel, not {kind!r}")
    videos = pool(kind, queries(kind), window, least_views, log)
    known = {v["key"] for v in videos}
    videos += [v | {"days": age(v.get("date"))} for v in added().values() if v["key"] not in known and eligible(v | {"days": age(v.get("date"))}, kind, window, least_views)]
    chosen, ranked = pick(videos, count)
    folder = root() / "runs" / f"{_today()}-{kind}"
    write_candidates(folder, kind, ranked, {v["key"] for v in chosen}, window)
    return {"kind": kind, "chosen": chosen, "candidates": len(ranked), "folder": folder, "short": max(count - len(chosen), 0)}


def context(link: str) -> dict[str, Any] | None:
    """What a video says about itself: its description, chapters, tags, and the top comments, where the calls to action get answered.

    Commenters' names are left out: only their words and likes are kept. One read, and a refusal stops it as `fetch` does.
    """
    try:
        with formats._loader(ignoreerrors=False, getcomments=True, extractor_args={"youtube": {"max_comments": ["30", "30", "0", "0"]}}) as page:
            info = page.extract_info(link, download=False)
    except Exception as exc:
        if REFUSED.search(str(exc)):
            raise formats.MediaError("YouTube is refusing automated reads right now: the comments were not read.") from exc
        return None
    if not info:
        return None
    return {"description": (info.get("description") or "")[:4000], "tags": info.get("tags") or [],
            "chapters": [{"at": c.get("start_time"), "title": c.get("title")} for c in info.get("chapters") or []],
            "comments": [{"text": (c.get("text") or "")[:400], "likes": c.get("like_count") or 0}
                         for c in (info.get("comments") or [])[:30] if not c.get("parent") or c.get("parent") == "root"]}


# ---------------------------------------------------------------- studying the picks

def _as_link(target: str) -> str:
    return f"https://www.youtube.com/watch?v={target}" if re.fullmatch(r"[\w-]{11}", target) else target


def study_videos(kind: str, links: list[str], log=print) -> dict[str, Any]:
    """Take the links apart with the format pipeline and record each one. Anything already studied is not read again."""
    if kind not in KINDS:
        raise ValueError(f"kind must be youtube or reel, not {kind!r}")
    data = load()
    fresh, already = {}, []
    for link in dict.fromkeys(_as_link(t) for t in links):
        info = fetch(link)
        if info is None:
            log(f"  could not read {link}: left out, and not recorded")
        elif info["key"] in data["videos"]:
            already.append(info["key"])
            log(f"  {info['key']} was studied already: not read again")
        else:
            fresh[link] = info
    if not fresh:
        return {"studied": [], "skipped": [], "already": already, "folder": None}
    name = f"viral {kind} {_today()}"
    done = formats.take_apart(name, list(fresh), None, log)       # raises if none could be fetched: nothing is recorded then
    got = {v["id"] for v in done["data"]["videos"]}
    studied, skipped = [], []
    for link, info in fresh.items():
        where = study.study_folder(f"{cache.slugify(name)}-{cache.slugify(info['id'])}")
        fields = {**info, "kind": kind, "study": str(where)}
        if info["id"] in got:
            try:
                said = context(link)                       # the words around the video: description, chapters, comments
            except formats.MediaError as exc:
                log(f"  {exc}")
                said = None
            if said:
                cache.write_json(where / "context.json", said)
            studied.append(record(info["key"], "studied", fields=fields)["title"])
        else:
            skipped.append(record(info["key"], "skipped", "could not be fetched for study", fields)["title"])
    return {"studied": studied, "skipped": skipped, "already": already, "folder": formats.folder_of(name)}
