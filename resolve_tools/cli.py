"""resolve-editor: command line for the DaVinci Resolve tools.

    resolve-editor check                       connection self-test (read-only)
    resolve-editor inspect [--timeline NAME]   read-only inspection; results go to the cache
    resolve-editor study SOURCE                learn from a video file or link
    resolve-editor study --timeline NAME       learn from a timeline in the open project (read-only)
    resolve-editor footage scan FOLDER --name X    index a shoot: speech, pictures, formats
    resolve-editor footage match X script.txt  the best takes for every script line
    resolve-editor footage mics FILE...        which microphone is on which side, and what to play
    resolve-editor edit new NAME [--study X]   start an edit file
    resolve-editor edit new NAME --script script.txt --footage X    start with a first cut
    resolve-editor edit stills NAME            graded frames with text, without rendering
    resolve-editor edit white NAME CLIP        measure a white object for the grade
    resolve-editor edit check NAME             find mistakes before rendering
    resolve-editor edit render NAME            make the finished video, without Resolve
    resolve-editor edit verify NAME            check the finished video against its plan
    resolve-editor edit build NAME --yes       rebuild the edit as a new Resolve timeline
    resolve-editor youtube outline --timeline NAME   map a finished long film in the open project (read-only)
    resolve-editor youtube check PLAN          find mistakes in a long-film plan
    resolve-editor youtube build PLAN --yes    build it as a new timeline in the open project
    resolve-editor youtube verify PLAN         compare the built timeline with its plan
    resolve-editor cache path                  where the cache is
    resolve-editor cache status                what is cached, and how much
    resolve-editor cache clear TARGET --yes    delete "checks", "study:NAME", "footage:NAME" or one project's cache

Also runnable without installing: python3 -m resolve_tools <command>
"""

from __future__ import annotations

import argparse
import sys
from typing import Sequence

from resolve_tools import __version__, cache, check, inspect_project


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="resolve-editor",
        description="Inspect DaVinci Resolve projects, study reference videos, and edit video with or without Resolve.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="connection self-test (read-only)")
    p_check.add_argument("--json", action="store_true", help="print the report as JSON")

    p_inspect = sub.add_parser("inspect", help="inspect the open project; results go to the cache")
    p_inspect.add_argument("--timeline", metavar="NAME", help="also cache this timeline in full, with a template")
    p_inspect.add_argument("--paths", action="store_true", help="include clip file paths (cached only)")
    p_inspect.add_argument("--json", action="store_true", help="print the report as JSON")

    p_study = sub.add_parser("study", help="learn how a reference video is cut, paced, spoken and titled")
    p_study.add_argument("source", nargs="?", help="a video file, or a public YouTube, Instagram or other link")
    p_study.add_argument("--timeline", metavar="NAME", help="study a timeline in the open Resolve project instead")
    p_study.add_argument("--name", help="what to call the study")
    p_study.add_argument("--language", metavar="CODE", help="spoken language, such as en or zh (default: detect)")
    p_study.add_argument("--no-speech", action="store_true", help="skip the transcript")

    p_footage = sub.add_parser("footage", help="index a shoot and find the best take for every script line")
    fsub = p_footage.add_subparsers(dest="footage_command", required=True)
    p_scan = fsub.add_parser("scan", help="read what every clip shows and says")
    p_scan.add_argument("places", nargs="+", metavar="FOLDER", help="folders or video files")
    p_scan.add_argument("--name", required=True, help="what to call this shoot; scan more into the same name to add to it")
    p_scan.add_argument("--only", action="append", metavar="PATTERN", help='only file names like "MVI_01*" (repeatable)')
    p_scan.add_argument("--language", metavar="CODE")
    p_scan.add_argument("--no-speech", action="store_true", help="skip transcripts, for footage without talking")
    p_match = fsub.add_parser("match", help="the best takes for each line of a script")
    p_match.add_argument("name")
    p_match.add_argument("script", help="a text file, one line per idea")

    p_mics = fsub.add_parser("mics", help="which microphone is on which side of a clip, and which one to play")
    p_mics.add_argument("places", nargs="+", metavar="FILE", help="video or sound files, or folders")
    p_mics.add_argument("--from", dest="start", type=float, default=0.0, metavar="S", help="judge only from this second")
    p_mics.add_argument("--to", dest="stop", type=float, metavar="S", help="and up to this one")

    p_edit = sub.add_parser("edit", help="make a video from an edit file")
    esub = p_edit.add_subparsers(dest="edit_command", required=True)
    p_new = esub.add_parser("new", help="start an edit file")
    p_new.add_argument("name")
    p_new.add_argument("--study", metavar="NAME", help="take the shape and pace from this study")
    p_new.add_argument("--script", metavar="FILE", help="arrange the best takes of these lines into a first cut")
    p_new.add_argument("--footage", metavar="NAME", help="the scanned shoot to take them from")
    p_new.add_argument("--take", action="append", default=[], metavar="LINE=CLIP", help="use this clip for a line (repeatable)")
    p_words = esub.add_parser("words", help="transcribe a clip, so text can appear as it is said")
    p_words.add_argument("name", help="an edit, by name or path")
    p_words.add_argument("--clip", action="append", help="only this media key (repeatable)")
    p_words.add_argument("--language", metavar="CODE")
    p_echeck = esub.add_parser("check", help="find mistakes without rendering")
    p_echeck.add_argument("name")
    p_stills = esub.add_parser("stills", help="graded frames with their text, without rendering")
    p_stills.add_argument("name")
    p_stills.add_argument("--at", type=float, nargs="+", metavar="S", help="seconds in the finished video (default: every shot)")
    p_stills.add_argument("--compare", action="store_true", help="also show each frame as filmed")
    p_white = esub.add_parser("white", help="measure a white object, to balance a clip's colour")
    p_white.add_argument("name")
    p_white.add_argument("clip", help="a media key")
    p_white.add_argument("--at", type=float, required=True, metavar="S", help="seconds in the clip")
    p_white.add_argument("--box", type=float, nargs=4, required=True, metavar=("X", "Y", "W", "H"), help="the white area, as shares of the picture")
    p_white.add_argument("--save", action="store_true", help="write it to the clip's grade")
    p_verify = esub.add_parser("verify", help="check the finished video against its plan")
    p_verify.add_argument("name")
    p_verify.add_argument("--file", help="the video (default: the last full render)")
    p_verify.add_argument("--speech", action="store_true", help="also check that every word is still there")
    p_verify.add_argument("--language", metavar="CODE")
    p_render = esub.add_parser("render", help="make the finished video")
    p_render.add_argument("name")
    p_render.add_argument("--draft", action="store_true", help="half size, for a quick look")
    p_render.add_argument("--max-mb", type=float, metavar="N", help="keep each file under N megabytes")
    p_render.add_argument("--sdr-copy", action="store_true", help="for an HDR edit, also save a separate ordinary-screen file")
    p_render.add_argument("-o", "--output", help="where to save (default: next to the edit file)")
    p_build = esub.add_parser("build", help="rebuild the edit as a new timeline in the open Resolve project")
    p_build.add_argument("name")
    p_build.add_argument("--timeline", metavar="NAME", help="name for the new timeline (default: the edit's title)")
    p_build.add_argument("--project", metavar="NAME", help="refuse unless this project is open")
    p_build.add_argument("--yes", action="store_true", help="actually write to the project")

    p_tube = sub.add_parser("youtube", help="study and build long presenter-led videos in Resolve")
    ysub = p_tube.add_subparsers(dest="youtube_command", required=True)
    p_outline = ysub.add_parser("outline", help="map a finished film: chapters, tracks, text, microphones (read-only)")
    p_outline.add_argument("--timeline", metavar="NAME", required=True)
    p_outline.add_argument("--at", type=float, nargs="+", metavar="S", help="seconds to take frames at (default: each chapter)")
    for command, text in (("check", "find mistakes in a plan, without Resolve"), ("build", "build a plan as a new timeline"),
                          ("verify", "compare the built timeline with its plan")):
        p_plan = ysub.add_parser(command, help=text)
        p_plan.add_argument("plan", metavar="PLAN", help="a plan file")
        if command != "check":
            p_plan.add_argument("--timeline", metavar="NAME", help="the timeline's name (default: the plan's title)")
        if command == "build":
            p_plan.add_argument("--yes", action="store_true", help="actually write to the project")

    p_cache = sub.add_parser("cache", help="show or clear the project cache")
    csub = p_cache.add_subparsers(dest="cache_command", required=True)
    csub.add_parser("path", help="print the cache location")
    csub.add_parser("status", help="list cached projects and sizes")
    p_clear = csub.add_parser("clear", help="delete the checks or one project's cache")
    p_clear.add_argument("target", help='"checks", "study:NAME", "footage:NAME", or a project name')
    p_clear.add_argument("--yes", action="store_true", help="actually delete")
    return parser


def _human(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def _cache_command(args: argparse.Namespace) -> int:
    if args.cache_command == "path":
        print(cache.cache_root())
        return 0
    if args.cache_command == "status":
        entries = cache.status()
        print(f"Cache: {cache.cache_root()}")
        if not entries:
            print("  (empty)")
        for entry in entries:
            print(f"  {entry['path']:<36} {entry['files']:>4} files  {_human(entry['bytes'])}")
        return 0
    # clear
    if not args.yes:
        print(f"Would delete the cache for {args.target!r} under {cache.cache_root()}.")
        print("Re-run with --yes to delete it.")
        return 1
    try:
        removed = cache.clear(args.target)
    except (FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"Deleted {removed}")
    return 0


def _study_command(args: argparse.Namespace) -> int:
    from resolve_tools import study
    if bool(args.source) == bool(args.timeline):
        print("ERROR: give a file or link, or --timeline NAME, not both", file=sys.stderr)
        return 2
    done = study.run(args.source, args.timeline, args.name, not args.no_speech, args.language)
    print()
    print("\n".join(study.beat_sheet(done["study"]).split("## Beats")[0].strip().splitlines()))
    print(f"\nBeat sheet: {done['folder'] / 'study.md'}")
    for sheet in done["study"]["sheets"]:
        print(f"Pictures:   {sheet}")
    return 0


def _footage_command(args: argparse.Namespace) -> int:
    from pathlib import Path

    from resolve_tools import footage
    if args.footage_command == "scan":
        done = footage.scan(args.places, args.name, args.only, not args.no_speech, args.language)
        print(f"\n{len(done['clips'])} clips known. List: {done['folder'] / 'footage.md'}")
        for sheet in done["sheets"]:
            print(f"Pictures:   {sheet}")
        return 0
    if args.footage_command == "mics":
        from resolve_tools import mics
        for path in footage.find_videos(args.places):
            found = mics.listen(path, args.start, args.stop)
            print(f"{path.name}: {found['case']}, play {found['play']}: {found['why']}")
        return 0
    data, script = footage.load(args.name), Path(args.script).expanduser()
    if not script.is_file():
        print(f"ERROR: No script at {script}", file=sys.stderr)
        return 2
    print(footage.report(footage.match(data, footage.script_lines(script.read_text(encoding="utf-8"))), data))
    return 0


def _takes(pairs: list[str]) -> dict[int, str]:
    from resolve_tools.edit import EditError
    chosen = {}
    for pair in pairs:
        line, _, clip = pair.partition("=")
        if not line.isdigit() or not clip:
            raise EditError(f"--take needs LINE=CLIP, such as 3=a001, not {pair!r}")
        chosen[int(line)] = clip
    return chosen


def _edit_command(args: argparse.Namespace) -> int:
    from resolve_tools import edit
    if args.edit_command == "new":
        path = edit.create(args.name, args.study, args.script, args.footage, _takes(args.take))
        print(f"Created {path}")
        if args.script:
            data = edit.load(str(path))
            print(f"First cut: {len(data['scenes'])} scenes from {len(data['media'])} clips, {len(data['text'])} titles")
            for line in data.get("missing", []):
                print(f"note: not said in any take, so left out: {line}")
            if data.get("cutaway_ideas"):
                print("Cutaway ideas, by file name, are under cutaway_ideas. Look at the footage sheets before using one.")
        return 0
    if args.edit_command == "words":
        for line in edit.add_words(args.name, args.clip, args.language):
            print(line)
        return 0
    if args.edit_command == "white":
        from resolve_tools import review
        done = review.white(args.name, args.clip, args.at, tuple(args.box), args.save)
        print(f'"white": {done["white"]}' + (f"  saved to {args.clip}" if args.save else ""))
        print(f"Measured:   {done['picture']}")
        return 0
    data = edit.load(args.name)
    if args.edit_command == "stills":
        from resolve_tools import review
        for sheet in review.stills(data, args.at, args.compare):
            print(f"Pictures:   {sheet}")
        return 0
    if args.edit_command == "verify":
        from pathlib import Path

        from resolve_tools import review
        results = review.verify(data, Path(args.file).expanduser() if args.file else None, args.speech, args.language)
        for passed, finding in results:
            print(("ok     " if passed else "CHECK  ") + finding)
        return 0 if all(passed for passed, _ in results) else 1
    if args.edit_command == "check":
        from resolve_tools import footage, mics
        placed = edit.plan(data)
        for warning in placed.warnings + (mics.check(data) if footage.HAS_NUMPY else []):
            print(f"note: {warning}")
        print(f"OK: {placed.total / placed.fps:.2f} s, {len(placed.scenes)} scenes, {len(placed.pieces)} pieces, {len(placed.titles)} titles")
        return 0
    if args.edit_command == "render":
        from pathlib import Path

        from resolve_tools import render
        done = render.render(data, Path(args.output).expanduser() if args.output else None, args.draft, args.max_mb, args.sdr_copy)
        sound = done["sound"]
        print(f"\n{done['seconds']} s, {sound['lufs']} LUFS, peak {sound['true_peak']} dBTP")
        for path in done["files"]:
            print(f"Video:  {path}  ({_human(path.stat().st_size)})")
        for path in done["sheets"]:
            print(f"Check:  {path}")
        return 0
    from resolve_tools import build
    name = args.timeline or data.get("title", "Edit")
    if not args.yes:
        print(f"Would add a new timeline {name!r}, its media and a bin to the open Resolve project. Nothing else is changed.")
        print("Re-run with --yes to build it.")
        return 1
    done = build.build(data, name, args.project)
    print(f"Built {name!r} in project {done['project']!r}: {done['items']}")
    for warning in done["warnings"]:
        print(f"note: {warning}")
    print("The project was not saved. Look at the timeline first, then save it in Resolve.")
    return 0


def _youtube_command(args: argparse.Namespace) -> int:
    from resolve_tools import youtube
    from resolve_tools.connect import connect
    if args.youtube_command == "outline":
        done = youtube.study(args.timeline, args.at)
        print(youtube.outline_report(done["data"]))
        print(f"Outline: {done['folder'] / 'outline.md'}\nFrames:  {done['folder'] / 'frames'} ({len(done['frames'])})")
        return 0
    plan = youtube.load(args.plan)
    if args.youtube_command == "check":
        placed = youtube.lay_out(plan)
        for warning in placed.warnings:
            print(f"note: {warning}")
        print(f"OK: {placed.total / placed.fps / 60:.1f} min, {len(placed.parts)} parts, {len(placed.covers)} cutaways, {len(placed.chapters)} chapters")
        return 0
    name = args.timeline or plan.get("title", "")
    if args.youtube_command == "verify":
        project = connect().GetProjectManager().GetCurrentProject()
        results = youtube.verify(youtube._timeline(project, name), plan)
        for passed, finding in results:
            print(("ok     " if passed else "CHECK  ") + finding)
        return 0 if all(passed for passed, _ in results) else 1
    if not args.yes:
        print(f"Would add a new timeline {name!r} and a bin for its media to the open Resolve project. Nothing else is changed.")
        print("Re-run with --yes to build it.")
        return 1
    done = youtube.build(plan, args.timeline)
    print(f"Built {name!r} in project {done['project']!r}: {done['seconds'] / 60:.1f} min, {done['items']}")
    for route in done["microphones"]:
        print(f"mic:  {route['part']}: {route['case']}, plays {route['play']}")
    for warning in done["warnings"]:
        print(f"note: {warning}")
    if done["subtitles"]:
        print(f"Subtitles: {done['subtitles']}")
    print("The project was not saved. Look at the timeline first, then save it in Resolve.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "check":
        return check.run(as_json=args.json)
    if args.command == "inspect":
        return inspect_project.run(timeline=args.timeline, include_paths=args.paths, as_json=args.json)
    if args.command in ("study", "edit", "footage", "youtube"):
        from resolve_tools.connect import ResolveConnectionError
        from resolve_tools.edit import EditError
        from resolve_tools.media import MediaError
        try:
            return {"study": _study_command, "edit": _edit_command, "footage": _footage_command, "youtube": _youtube_command}[args.command](args)
        except (EditError, MediaError, ResolveConnectionError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
    return _cache_command(args)
