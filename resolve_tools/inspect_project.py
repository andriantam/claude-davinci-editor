"""Read-only inspection of the open DaVinci Resolve project: media bins and timelines.

Never saves, renames, moves or deletes anything in Resolve. Results are written to the
project cache (see resolve_tools/cache.py), not into the repository.

    resolve-editor inspect                          # bins and timeline summaries
    resolve-editor inspect --timeline "NAME"        # also write one timeline in full and its template
    resolve-editor inspect --json                   # print the report as JSON instead of text
    resolve-editor inspect --paths                  # include clip file paths (cached only)

A "template" is the track layout of a reference timeline: track types, names, item counts
and the clip names used most. A new timeline can be built to match it.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime
from typing import Any

from resolve_tools import cache
from resolve_tools.connect import ResolveConnectionError, connect, describe_app

TRACK_TYPES = ("video", "audio", "subtitle")


# ---------------------------------------------------------------- helpers

def parse_fps(value: Any) -> float:
    """'30.0', '29.97 DF', 24 -> float. Falls back to 24.0 when unreadable."""
    try:
        return float(str(value).split()[0])
    except (ValueError, IndexError):
        return 24.0


def timecode(frames: float, fps: float) -> str:
    """Frames -> HH:MM:SS:FF using the nominal rate (drop-frame is not modelled)."""
    nominal = max(1, round(fps))
    total = int(round(frames))
    sign = "-" if total < 0 else ""
    total = abs(total)
    ff = total % nominal
    ss = (total // nominal) % 60
    mm = (total // (nominal * 60)) % 60
    hh = total // (nominal * 3600)
    return f"{sign}{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def _as_int(value: Any) -> int | None:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- media pool

def walk_bins(folder, path: str = "", include_paths: bool = False) -> dict[str, Any]:
    """Recursively describe a media pool folder. Works on any object with the Resolve Folder API."""
    name = folder.GetName()
    here = f"{path}/{name}" if path else name
    clips = []
    for clip in folder.GetClipList() or []:
        props = clip.GetClipProperty() or {}
        entry = {
            "name": clip.GetName(),
            "type": props.get("Type", ""),
            "duration": props.get("Duration", ""),
            "resolution": props.get("Resolution", ""),
            "fps": props.get("FPS", ""),
            "codec": props.get("Codec", ""),
        }
        if include_paths:
            entry["file_path"] = props.get("File Path", "")
        clips.append(entry)
    return {
        "bin": here,
        "name": name,
        "clip_count": len(clips),
        "clips": clips,
        "subfolders": [walk_bins(sub, here, include_paths) for sub in folder.GetSubFolderList() or []],
    }


def count_bins(node: dict[str, Any]) -> tuple[int, int]:
    """(number of bins, number of clips) in a walk_bins tree, including the root."""
    bins, clips = 1, node["clip_count"]
    for sub in node["subfolders"]:
        b, c = count_bins(sub)
        bins += b
        clips += c
    return bins, clips


def print_bins(node: dict[str, Any], depth: int = 0, max_clips: int = 3) -> None:
    indent = "  " * depth
    print(f"{indent}[bin] {node['name']}  ({node['clip_count']} clips, {len(node['subfolders'])} sub-bins)")
    for clip in node["clips"][:max_clips]:
        print(f"{indent}   - {clip['name']}  [{clip['type']}]  {clip['duration']}")
    if node["clip_count"] > max_clips:
        print(f"{indent}   ... {node['clip_count'] - max_clips} more")
    for sub in node["subfolders"]:
        print_bins(sub, depth + 1, max_clips)


# ---------------------------------------------------------------- timelines

def _item_kind(item) -> str:
    return "media" if item.GetMediaPoolItem() is not None else "generated"


def describe_item(item, fps: float) -> dict[str, Any]:
    start = _as_int(item.GetStart())
    end = _as_int(item.GetEnd())
    duration = _as_int(item.GetDuration())
    return {
        "name": item.GetName(),
        "kind": _item_kind(item),
        "start_frame": start,
        "end_frame": end,
        "duration_frames": duration,
        "start_tc": timecode(start or 0, fps),
        "duration_tc": timecode(duration or 0, fps),
    }


def _track_name(timeline, track_type: str, index: int) -> str:
    try:
        return timeline.GetTrackName(track_type, index) or ""
    except Exception:  # noqa: BLE001 - older builds may not support every track type
        return ""


def describe_timeline(timeline, project_fps: float, with_items: bool = False) -> dict[str, Any]:
    raw_fps = timeline.GetSetting("timelineFrameRate")
    fps = parse_fps(raw_fps) if raw_fps else project_fps
    start = _as_int(timeline.GetStartFrame())
    end = _as_int(timeline.GetEndFrame())
    tracks = []
    for track_type in TRACK_TYPES:
        try:
            count = timeline.GetTrackCount(track_type) or 0
        except Exception:  # noqa: BLE001
            count = 0
        for index in range(1, count + 1):
            items = timeline.GetItemListInTrack(track_type, index) or []
            names = Counter(item.GetName() for item in items)
            track = {
                "type": track_type,
                "index": index,
                "name": _track_name(timeline, track_type, index),
                "item_count": len(items),
                "top_item_names": [{"name": n, "count": c} for n, c in names.most_common(5)],
            }
            if with_items:
                track["items"] = [describe_item(it, fps) for it in items]
            tracks.append(track)
    duration = (end - start) if start is not None and end is not None else None
    return {
        "name": timeline.GetName(),
        "fps": fps,
        "start_timecode": timeline.GetStartTimecode(),
        "start_frame": start,
        "end_frame": end,
        "duration_frames": duration,
        "duration_tc": timecode(duration or 0, fps),
        "track_counts": {t: sum(1 for x in tracks if x["type"] == t) for t in TRACK_TYPES},
        "tracks": tracks,
    }


def make_template(detail: dict[str, Any]) -> dict[str, Any]:
    """Turn a describe_timeline() result into a reusable track-layout template (no items)."""
    return {
        "kind": "timeline-template",
        "source_timeline": detail["name"],
        "created": datetime.now().isoformat(timespec="seconds"),
        "fps": detail["fps"],
        "duration_tc": detail["duration_tc"],
        "track_counts": detail["track_counts"],
        "tracks": [
            {
                "type": t["type"],
                "index": t["index"],
                "name": t["name"],
                "item_count": t["item_count"],
                "top_item_names": t["top_item_names"],
            }
            for t in detail["tracks"]
        ],
    }


# ---------------------------------------------------------------- project

def inspect_project(resolve, timeline_name: str | None = None, include_paths: bool = False):
    """Return (report, detail). `detail` is the full timeline named by `timeline_name`, or None."""
    pm = resolve.GetProjectManager()
    project = pm.GetCurrentProject() if pm else None
    if project is None:
        raise ResolveConnectionError("No project is open in DaVinci Resolve. Open the project and run again.")

    project_fps = parse_fps(project.GetSetting("timelineFrameRate"))
    report: dict[str, Any] = {
        "app": describe_app(resolve),
        "project": {
            "name": project.GetName(),
            "timeline_frame_rate": project_fps,
            "timeline_resolution": f"{project.GetSetting('timelineResolutionWidth')}x{project.GetSetting('timelineResolutionHeight')}",
        },
        "generated": datetime.now().isoformat(timespec="seconds"),
    }

    root = project.GetMediaPool().GetRootFolder()
    bins = walk_bins(root, include_paths=include_paths)
    bin_count, clip_count = count_bins(bins)
    report["media_pool"] = {"tree": bins, "bin_count": bin_count, "clip_count": clip_count}

    current = project.GetCurrentTimeline()
    report["current_timeline"] = current.GetName() if current else None

    timelines, detail = [], None
    for index in range(1, (project.GetTimelineCount() or 0) + 1):
        timeline = project.GetTimelineByIndex(index)
        if timeline is None:
            continue
        timelines.append(describe_timeline(timeline, project_fps))
        if timeline_name is not None and timeline.GetName() == timeline_name:
            detail = describe_timeline(timeline, project_fps, with_items=True)
    report["timelines"] = timelines

    if timeline_name is not None and detail is None:
        names = ", ".join(repr(t["name"]) for t in timelines) or "none"
        raise ResolveConnectionError(f"Timeline {timeline_name!r} not found. Available: {names}")
    return report, detail


def save_to_cache(report: dict[str, Any], detail: dict[str, Any] | None = None) -> dict[str, Any]:
    """Write the inspection, and the timeline detail and template when requested, into the project cache."""
    project_name = report["project"]["name"]
    base = cache.ensure_project_layout(project_name)
    written = {
        "project": cache.write_json(base / "project.json", {
            "name": project_name,
            "slug": cache.slugify(project_name),
            "last_inspected": report["generated"],
            "resolve_version": report["app"]["version"],
            "timelines": [t["name"] for t in report["timelines"]],
        }),
        "inspection": cache.write_json(base / "inspect" / "project.json", report),
    }
    if detail is not None:
        slug = cache.slugify(detail["name"])
        written["timeline"] = cache.write_json(base / "inspect" / "timelines" / f"{slug}.json", detail)
        written["template"] = cache.write_json(base / "templates" / f"{slug}.json", make_template(detail))
    return written


def print_summary(report: dict[str, Any]) -> None:
    app, proj = report["app"], report["project"]
    print(f"Resolve {app['product']} {app['version']}  |  project: {proj['name']}")
    print(f"Project timeline: {proj['timeline_frame_rate']} fps, {proj['timeline_resolution']}")
    print(f"Current timeline: {report['current_timeline']}")
    mp = report["media_pool"]
    print(f"\nMedia pool: {mp['bin_count']} bins, {mp['clip_count']} clips")
    print_bins(mp["tree"])

    print(f"\nTimelines: {len(report['timelines'])}")
    for t in report["timelines"]:
        counts = t["track_counts"]
        print(f"\n  '{t['name']}'  {t['duration_tc']} @ {t['fps']} fps  start {t['start_timecode']}")
        print(f"    tracks: {counts['video']} video, {counts['audio']} audio, {counts['subtitle']} subtitle")
        for track in t["tracks"]:
            if track["item_count"] == 0:
                continue
            label = f" '{track['name']}'" if track["name"] else ""
            top = ", ".join(f"{x['name']} x{x['count']}" for x in track["top_item_names"][:3])
            print(f"      {track['type'][0].upper()}{track['index']}{label}: {track['item_count']} items  {top}")


def print_detail(detail: dict[str, Any]) -> None:
    print(f"\nItems in '{detail['name']}':")
    for track in detail["tracks"]:
        if not track.get("items"):
            continue
        print(f"  {track['type'][0].upper()}{track['index']}:")
        for item in track["items"]:
            print(f"    {item['start_tc']}  {item['duration_tc']}  {item['kind']:9s}  {item['name']}")


# ---------------------------------------------------------------- entry point

def run(timeline: str | None = None, include_paths: bool = False, as_json: bool = False) -> int:
    try:
        resolve = connect()
        report, detail = inspect_project(resolve, timeline_name=timeline, include_paths=include_paths)
    except ResolveConnectionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    written = save_to_cache(report, detail)
    out = sys.stderr if as_json else sys.stdout  # keep stdout clean when printing JSON
    if as_json:
        payload = dict(report)
        if detail is not None:
            payload["timeline_detail"] = detail
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print_summary(report)
        if detail is not None:
            print_detail(detail)
    print("\nCached:", file=out)
    for label, path in written.items():
        print(f"  {label:<10} {path}", file=out)
    return 0
