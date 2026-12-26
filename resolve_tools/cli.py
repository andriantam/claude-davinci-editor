"""resolve-editor: command line for the DaVinci Resolve tools.

    resolve-editor check                       connection self-test (read-only)
    resolve-editor inspect [--timeline NAME]   read-only inspection; results go to the cache
    resolve-editor study SOURCE                learn from a video file or link
    resolve-editor study --timeline NAME       learn from a timeline in the open project (read-only)
    resolve-editor format find STYLE           the best performing videos of a style, from YouTube
    resolve-editor format study STYLE ID...    take them apart and compare them
    resolve-editor format check STYLE FILE     a finished video against what they share
    resolve-editor viral pick youtube|reel     the best videos not studied yet, for the daily study (never twice)
    resolve-editor viral study KIND LINK...    take picks apart and record them;  viral list  shows every one studied
    resolve-editor footage scan FOLDER --name X    index a shoot: speech, pictures, formats
    resolve-editor footage tag X               tag what every clip shows
    resolve-editor footage find X bus          where something is shown, and where it is said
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
    resolve-editor desk films                  every film, for the app (also: show, change, brief, say and more)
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

    p_format = sub.add_parser("format", help="learn a style from its best videos, and hold a finished one to it")
    msub = p_format.add_subparsers(dest="format_command", required=True)
    p_best = msub.add_parser("find", help="candidates from YouTube, best performing first")
    p_best.add_argument("style", help='such as "travel vlog"')
    p_best.add_argument("--also", action="append", metavar="WORDS", help="another way to search for it (repeatable)")
    p_best.add_argument("--minutes", type=float, nargs=2, default=(0, 45), metavar=("FROM", "TO"), help="length (default: up to 45)")
    p_best.add_argument("--days", type=int, default=1095, help="no older than this (default: three years)")
    p_best.add_argument("--views", type=int, default=10_000, help="at least this many (default: 10000)")
    p_best.add_argument("--upright", action="store_true", help="vertical videos (Shorts) instead of wide ones")
    p_best.add_argument("--language", metavar="CODE", help="leave out videos marked as another language, such as en or zh")
    p_apart = msub.add_parser("study", help="take videos apart the same way and compare them")
    p_apart.add_argument("style")
    p_apart.add_argument("videos", nargs="+", metavar="VIDEO", help="ids from candidates.md, public links, or files")
    p_apart.add_argument("--language", metavar="CODE")
    p_close = msub.add_parser("look", help="one moment of a studied video, closely")
    p_close.add_argument("style")
    p_close.add_argument("video", type=int, help="its number in compare.md")
    p_close.add_argument("--from", dest="start", type=float, required=True, metavar="S")
    p_close.add_argument("--to", dest="stop", type=float, required=True, metavar="S")
    p_hold = msub.add_parser("check", help="a finished video against what the studied ones share")
    p_hold.add_argument("style")
    p_hold.add_argument("file")
    p_hold.add_argument("--language", metavar="CODE")
    msub.add_parser("list", help="the formats studied so far")

    p_viral = sub.add_parser("viral", help="the daily study of the best viral films and reels: each video studied once, and listed")
    vsub = p_viral.add_subparsers(dest="viral_command", required=True)
    p_vpick = vsub.add_parser("pick", help="the best videos not studied yet, ranked")
    p_vpick.add_argument("kind", choices=("youtube", "reel"))
    p_vpick.add_argument("--count", type=int, default=5, help="how many (default: 5)")
    p_vpick.add_argument("--days", type=int, default=30, help="posted within this many days (default: 30)")
    p_vpick.add_argument("--views", type=int, default=20_000, help="at least this many views (default: 20000)")
    p_vadd = vsub.add_parser("add", help="read public links found elsewhere (Instagram, TikTok, YouTube) as candidates")
    p_vadd.add_argument("links", nargs="+", metavar="LINK")
    p_vstudy = vsub.add_parser("study", help="take picks apart, as format study does, and record them as studied")
    p_vstudy.add_argument("kind", choices=("youtube", "reel"))
    p_vstudy.add_argument("links", nargs="+", metavar="LINK", help="YouTube ids or links, or other public links")
    p_vskip = vsub.add_parser("skip", help="record a video that cannot be studied, so it is not picked again")
    p_vskip.add_argument("link", metavar="LINK")
    p_vskip.add_argument("reason", nargs="+")
    p_vcheck = vsub.add_parser("check", help="was this video studied already? exit 0 if so")
    p_vcheck.add_argument("target", metavar="LINK-OR-ID")
    p_vforget = vsub.add_parser("forget", help="remove a video from the list, so it may be studied again")
    p_vforget.add_argument("target", metavar="LINK-OR-ID")
    vsub.add_parser("list", help="write and print the list of every video studied")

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

    p_tag = fsub.add_parser("tag", help="tag what every clip shows, by looking and listening")
    p_tag.add_argument("name")
    p_tag.add_argument("--looked", metavar="FILE", help="add what someone saw, from a JSON file, instead of looking again")
    p_tag.add_argument("--again", action="store_true", help="look at every clip again; what someone saw is kept")
    p_find = fsub.add_parser("find", help="where something is shown, and where it is said")
    p_find.add_argument("name")
    p_find.add_argument("things", nargs="+", metavar="THING", help='any of these, such as: bus "bus stop"')
    p_find.add_argument("--no-sheet", action="store_true", help="only the list")

    p_mics = fsub.add_parser("mics", help="which microphone is on which side of a clip, and which one to play")
    p_mics.add_argument("places", nargs="+", metavar="FILE", help="video or sound files, or folders")
    p_mics.add_argument("--from", dest="start", type=float, default=0.0, metavar="S", help="judge only from this second")
    p_mics.add_argument("--to", dest="stop", type=float, metavar="S", help="and up to this one")

    p_edit = sub.add_parser("edit", help="make a video from an edit file")
    esub = p_edit.add_subparsers(dest="edit_command", required=True)
    p_new = esub.add_parser("new", help="start an edit file")
    p_new.add_argument("name")
    p_new.add_argument("--study", metavar="NAME", help="take the shape and pace from this study")
    p_new.add_argument("--format", dest="style", metavar="NAME", help="or from a studied format")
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
        if command == "verify":
            p_plan.add_argument("--sound", metavar="FILE", help="listen to an exported film or its sound instead: which microphone is really heard")
        if command == "build":
            p_plan.add_argument("--yes", action="store_true", help="actually write to the project")

    p_desk = sub.add_parser("desk", help="what the app shows of a film, and how it changes one (prints JSON)")
    dsub = p_desk.add_subparsers(dest="desk_command", required=True)
    dsub.add_parser("films", help="every film")
    dsub.add_parser("chats", help="recent Claude chats about this project")
    dsub.add_parser("chat", help="what one chat says, thinks, does and looks at").add_argument("chat", metavar="ID")
    dsub.add_parser("computer", help="for Claude: this computer, this folder and where its footage lies, as files for the page")
    p_take = dsub.add_parser("receive", help="for Claude: put a video sent from the phone together again")
    p_take.add_argument("job", metavar="ID")
    p_take.add_argument("--video", nargs="+", action="append", required=True, metavar="PIECE", help="the pieces of one video, in order; again for the next video")
    p_take.add_argument("--sha", action="append", metavar="SHA256", help="what each whole video must add up to")
    p_see = dsub.add_parser("glance", help="for Claude: what another chat on this computer is doing, for the page to show")
    p_see.add_argument("chat", metavar="CHAT")
    p_see.add_argument("--state", choices=("working", "asks", "done"), default="working")
    p_see.add_argument("--heard", type=int, default=1, metavar="N", help="the newest message from the page about it")
    p_see.add_argument("--sent", nargs="*", metavar="FILE=ASSET", help="second step: what each file to upload was stored as")
    p_give = dsub.add_parser("deliver", help="for Claude: make the phone copy of a finished video")
    p_give.add_argument("job", metavar="ID")
    p_give.add_argument("file")
    p_give.add_argument("--note", default="")
    p_make = dsub.add_parser("new", help="start a film from its sources")
    p_make.add_argument("film", metavar="TITLE")
    p_make.add_argument("--kind", choices=("long", "reel"), default="long")

    def on_film(command: str, text: str) -> argparse.ArgumentParser:
        parser_ = dsub.add_parser(command, help=text)
        parser_.add_argument("film", metavar="FILM")
        return parser_

    on_film("show", "sources, timeline, words, notes and problems")
    p_change = on_film("change", "try changes given as a JSON list on standard input")
    p_change.add_argument("--save", action="store_true", help="write them to the plan; the version before is kept in history/")
    on_film("brief", "what the user supplied and asked for, for Claude to read")
    p_add = on_film("add", "add a source: a file, a folder of footage, or a link")
    p_add.add_argument("kind", choices=("reference", "footage", "voice", "music", "effect", "script"))
    p_add.add_argument("value", nargs="?", help="leave out to read a script from standard input")
    p_add.add_argument("--note", default="")
    p_add.add_argument("--purpose", choices=("follow", "inspire"))
    p_set = on_film("set", "change a source")
    p_set.add_argument("id")
    p_set.add_argument("--note")
    p_set.add_argument("--purpose", choices=("follow", "inspire"))
    p_set.add_argument("--use", choices=("yes", "no"), help="music only: whether the user wants it in this film")
    for command, text in (("remove", "take a source off the list; the file stays"), ("read", "study a reference, or index footage")):
        on_film(command, text).add_argument("id")
    p_note = on_film("note", "leave a note for Claude")
    p_note.add_argument("text")
    p_note.add_argument("--part")
    p_done = on_film("done", "mark a note as dealt with")
    p_done.add_argument("id")
    p_done.add_argument("--answer", default="")
    p_done.add_argument("--undo", action="store_true")
    p_say = on_film("say", "tell the user, in the app, what is being done")
    p_say.add_argument("text")
    p_say.add_argument("--part")
    p_say.add_argument("--picture", metavar="FILE")
    on_film("pictures", "take a frame of every part and cutaway")
    on_film("tidy", "delete the film's pictures and previews")
    p_clip = on_film("clip", "a small video of a part as it is cut, or of any file")
    p_clip.add_argument("--part")
    p_clip.add_argument("--file")
    p_clip.add_argument("--from", dest="start", type=float, default=0.0, metavar="S")
    p_clip.add_argument("--seconds", type=float, default=20.0)
    p_clip.add_argument("--changes", action="store_true", help="read unsaved changes from standard input first")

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


def _format_command(args: argparse.Namespace) -> int:
    from resolve_tools import formats
    if args.format_command == "find":
        done = formats.find(args.style, args.also, tuple(args.minutes), args.days, args.views, args.upright, args.language)
        print((done["folder"] / "candidates.md").read_text(encoding="utf-8"))
        print(f"List:       {done['folder'] / 'candidates.md'}")
        for sheet in done["covers"]:
            print(f"Pictures:   {sheet}")
        return 0
    if args.format_command == "study":
        done = formats.take_apart(args.style, args.videos, args.language)
        print(f"\nCompared:   {done['folder'] / 'compare.md'}")
        for video in done["data"]["videos"]:
            for sheet in video["sheets"]:
                print(f"Pictures:   {sheet}")
        print(f"Now watch them, and write {done['folder'] / 'format.md'}")
        return 0
    if args.format_command == "look":
        for sheet in formats.look(args.style, args.video, args.start, args.stop):
            print(f"Pictures:   {sheet}")
        return 0
    if args.format_command == "list":
        for f in formats.listing():
            print(f"{f['name']}: {f['videos']} videos, studied {f['studied']}, {'written up' if f['written'] else 'NOT written up yet'}: {f['folder']}")
        return 0
    done = formats.check(args.style, args.file, args.language)
    for passed, finding in done["results"]:
        print({True: "ok     ", False: "CHECK  ", None: "note   "}[passed] + finding)
    for sheet in done["sheets"]:
        print(f"Pictures:   {sheet}")
    return 0 if all(passed is not False for passed, _ in done["results"]) else 1


def _footage_command(args: argparse.Namespace) -> int:
    from pathlib import Path

    from resolve_tools import footage
    if args.footage_command == "scan":
        done = footage.scan(args.places, args.name, args.only, not args.no_speech, args.language)
        print(f"\n{len(done['clips'])} clips known. List: {done['folder'] / 'footage.md'}")
        for sheet in done["sheets"]:
            print(f"Pictures:   {sheet}")
        return 0
    if args.footage_command == "tag":
        import json

        from resolve_tools import tags
        from resolve_tools.edit import EditError
        if args.looked:
            try:
                given = json.loads(Path(args.looked).expanduser().read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise EditError(f"Could not read {args.looked}: {exc}") from None
            print(f"{tags.add_looked(args.name, given)} added")
        else:
            done = tags.tag(args.name, args.again)
            print(f"{done['new']} clips tagged, {done['clips']} known")
        print(f"By subject: {footage.index_folder(args.name) / 'tags.md'}")
        return 0
    if args.footage_command == "find":
        from resolve_tools import tags
        data = footage.load(args.name)
        found = tags.find(data, args.things)
        for hit in found["shown"][:40]:
            print(f"{hit['level']:<7} {hit['key']}  {hit['from']:.0f}-{hit['to']:.0f}s  {hit['why']}")
        for word in found["said"][:20]:
            print(f"said    {word['key']}  {word['at']:.1f}s  ...{word['words']}...")
        if not found["shown"]:
            print("Not shown in any tagged clip." + ("" if any(c["tagged"] for c in data["clips"]) else " This shoot is not tagged yet: run footage tag."))
        elif not args.no_sheet:
            for sheet in tags.picture_sheet(data, found["shown"], footage.index_folder(args.name) / f"find-{cache.slugify(args.things[0])}.jpg"):
                print(f"Pictures:   {sheet}")
        return 0
    if args.footage_command == "mics":
        from resolve_tools import mics
        paths = footage.find_videos(args.places)
        twice = len({p.name for p in paths}) < len(paths)
        found = {str(p) if twice else p.name: mics.listen(p, args.start, args.stop) for p in paths}
        notes = mics.settle(found)
        for name, heard in found.items():
            print(f"{name}: {heard['case']}, play {heard['play']}: {heard['why']}")
        for text in notes:
            print(f"note: {text}")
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
        path = edit.create(args.name, args.study, args.script, args.footage, _takes(args.take), args.style)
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
    from pathlib import Path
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
        if args.sound:
            results = youtube.listen_back(Path(args.sound).expanduser(), plan)
        else:
            results = youtube.verify(youtube._timeline(connect().GetProjectManager().GetCurrentProject(), name), plan)
        for passed, finding in results:
            print(("ok     " if passed else "CHECK  ") + finding)
        return 0 if all(passed for passed, _ in results) else 1
    if not args.yes:
        print(f"Would add a new timeline {name!r} and a bin for its media to the open Resolve project. Nothing else is changed.")
        print("Re-run with --yes to build it.")
        return 1
    done = youtube.build(plan, args.timeline)
    print(f"Built {name!r} in project {done['project']!r}: {done['seconds'] / 60:.1f} min, {done['items']}")
    for name, heard in done["microphones"].items():
        print(f"mic:  {name}: {heard['case']}, plays {heard['play']}")
    for warning in done["warnings"]:
        print(f"note: {warning}")
    if done["subtitles"]:
        print(f"Subtitles: {done['subtitles']}")
    print("Microphones: the settings are stored. To be sure of what is heard, check an export with verify --sound.")
    print("The project was not saved. Look at the timeline first, then save it in Resolve.")
    return 0


def _desk_command(args: argparse.Namespace) -> int:
    import json

    from resolve_tools import activity, desk
    from resolve_tools.edit import EditError

    def changes() -> list[dict]:
        try:
            given = json.loads(sys.stdin.read() or "[]")
        except ValueError as exc:
            raise EditError(f"The changes are not valid JSON: {exc}") from None
        if not isinstance(given, list):
            raise EditError("The changes must be a list.")
        return given

    command, film = args.desk_command, getattr(args, "film", None)
    if command == "brief":
        print(desk.brief(film), end="")
        return 0
    if command in ("pictures", "read"):
        with activity.recorded(f"desk {command} {film}" + (f" {args.id}" if command == "read" else ""), desk.film_of(film)) as done:
            if command == "read":
                print("\n".join(desk.read_source(film, args.id)))
            else:
                made = desk.make_pictures(film)
                print(f"{made['made']} pictures made" + (f", {made['failed']} failed" if made["failed"] else "")
                      + (f". {made['away']} files are on a drive that is not connected" if made["away"] else ""))
            done["code"] = 0
        return 0
    if command == "say":
        folder = desk.folder_of(film)
        if not folder.is_dir():
            raise EditError(f"No film called {film!r}")
        from pathlib import Path
        picture = {"path": str(Path(args.picture).expanduser().resolve())} if args.picture else {}
        activity.write("say", args.text, folder.name, part=args.part, **picture)
        return 0
    result: object
    if command == "films":
        result = desk.films()
    elif command == "chats":
        from resolve_tools import chats
        chats.tidy()
        result = chats.listing()
    elif command == "chat":
        from resolve_tools import chats
        try:
            marks = {} if sys.stdin.isatty() else json.loads(sys.stdin.read() or "{}")
            result = chats.follow(args.chat, marks if isinstance(marks, dict) else {})
        except ValueError as exc:
            raise EditError(str(exc)) from None
    elif command in ("computer", "receive", "deliver", "glance"):
        from resolve_tools import jobs
        result = {"computer": lambda: jobs.computer(), "receive": lambda: jobs.receive(args.job, args.video, args.sha),
                  "deliver": lambda: jobs.deliver(args.job, args.file, args.note),
                  "glance": lambda: jobs.glance(args.chat, args.state, args.heard, None if args.sent is None else dict(s.rsplit("=", 1) for s in args.sent))}[command]()
    elif command == "new":
        result = {"film": desk.create(film, args.kind).name}
    elif command == "show":
        result = desk.show(film)
    elif command == "change":
        result = desk.save(film, changes()) if args.save else desk.show(film, changes())
    elif command == "add":
        result = desk.add_source(film, args.kind, args.value, None if args.value else sys.stdin.read(), args.note, args.purpose)
    elif command == "set":
        result = desk.set_source(film, args.id, note=args.note, purpose=args.purpose, use=None if args.use is None else args.use == "yes")
    elif command == "note":
        result = desk.add_note(film, args.text, args.part)
    elif command == "clip":
        if bool(args.part) == bool(args.file):
            raise EditError("Give --part or --file.")
        made = desk.preview_part(film, args.part, changes() if args.changes else [], lambda _: None) if args.part \
            else desk.preview_file(film, args.file, args.start, args.seconds)
        result = {"path": str(made)}
    elif command == "tidy":
        result = {"freed": desk.tidy(film)}
    else:
        desk.remove_source(film, args.id) if command == "remove" else desk.finish_note(film, args.id, not args.undo, args.answer)
        result = {"ok": True}
    print(json.dumps(result, ensure_ascii=False))
    return 0


def _viral_command(args: argparse.Namespace) -> int:
    from resolve_tools import viral
    if args.viral_command == "pick":
        done = viral.next_picks(args.kind, args.count, args.days, args.views)
        for n, v in enumerate(done["chosen"], 1):
            print(f"{n}. {v['key']}  score {v['score']:.2f}  {v['views']:,} views  {v['by']}  {v['seconds']} s")
            print(f"   {v['title']}")
            print(f"   {v['link']}")
        print(f"Candidates: {done['candidates']} fresh, ranked in {done['folder'] / 'candidates.md'}")
        if done["short"]:
            print(f"Only {len(done['chosen'])} of {args.count} fit. Widen --days, add links with `viral add`, or put more searches in "
                  f"{viral.root() / ('queries-' + args.kind + '.txt')}. Nothing is repeated to make up the number.")
        return 0
    if args.viral_command == "add":
        for v in viral.add(args.links):
            fits = [kind for kind in viral.KINDS if viral.eligible(v, kind)]
            print(f"{v['key']}  {v['views']:,} views  {v['seconds']} s  {'vertical' if v['upright'] else 'wide'}  {v['by']}: {v['title']}")
            print(f"   fits: {', '.join(fits) or 'neither (length, age, views or music)'}")
        return 0
    if args.viral_command == "study":
        done = viral.study_videos(args.kind, args.links)
        for title in done["studied"]:
            print(f"studied:  {title}")
        for title in done["skipped"]:
            print(f"skipped:  {title}")
        for key in done["already"]:
            print(f"already:  {key}")
        if done["folder"]:
            print(f"Compared: {done['folder'] / 'compare.md'}")
            print(f"Now watch them, write each one's notes in {viral.root() / 'notes'}, then run: resolve-editor viral list")
        return 0
    if args.viral_command == "skip":
        key = viral.key_for(args.link)
        viral.record(key, "skipped", " ".join(args.reason))
        print(f"skipped:  {key}")
        return 0
    if args.viral_command == "check":
        entry = viral.check(args.target)
        if entry:
            print(f"{entry['status']} {entry.get('studied_on')}: {entry.get('title')} ({entry['key']})")
            return 0
        print("not studied yet")
        return 1
    if args.viral_command == "forget":
        gone = viral.forget(args.target)
        print("forgotten" if gone else "was not on the list")
        return 0
    path = viral.write_list(viral.load())
    print(path.read_text(encoding="utf-8"))
    print(f"List: {path}")
    return 0


def _film(args: argparse.Namespace) -> str | None:
    from resolve_tools import desk
    value = getattr(args, "plan", None) or (getattr(args, "name", None) if args.command == "edit" else None)
    return desk.film_of(value) if value else None


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)
    if args.command == "check":
        return check.run(as_json=args.json)
    if args.command == "inspect":
        return inspect_project.run(timeline=args.timeline, include_paths=args.paths, as_json=args.json)
    if args.command in ("study", "edit", "footage", "format", "youtube", "desk", "viral"):
        from resolve_tools import activity
        from resolve_tools.connect import ResolveConnectionError
        from resolve_tools.edit import EditError
        from resolve_tools.media import MediaError
        run = {"study": _study_command, "edit": _edit_command, "footage": _footage_command, "format": _format_command, "youtube": _youtube_command, "desk": _desk_command,
               "viral": _viral_command}[args.command]

        def careful() -> int:
            try:
                return run(args)
            except (EditError, MediaError, ResolveConnectionError) as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 2
        if args.command == "desk":                      # the app's own reading and saving is not work to follow
            return careful()
        with activity.recorded(" ".join(argv), _film(args)) as done:
            done["code"] = careful()
        return done["code"]
    return _cache_command(args)
