"""resolve-editor: command line for the DaVinci Resolve tools.

    resolve-editor check                       connection self-test (read-only)
    resolve-editor inspect [--timeline NAME]   read-only inspection; results go to the cache
    resolve-editor cache path                  where the cache is
    resolve-editor cache status                what is cached, and how much
    resolve-editor cache clear TARGET --yes    delete "checks" or one project's cache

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
        description="Read-only tools for DaVinci Resolve Studio projects, through the official scripting API.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="connection self-test (read-only)")
    p_check.add_argument("--json", action="store_true", help="print the report as JSON")

    p_inspect = sub.add_parser("inspect", help="inspect the open project; results go to the cache")
    p_inspect.add_argument("--timeline", metavar="NAME", help="also cache this timeline in full, with a template")
    p_inspect.add_argument("--paths", action="store_true", help="include clip file paths (cached only)")
    p_inspect.add_argument("--json", action="store_true", help="print the report as JSON")

    p_cache = sub.add_parser("cache", help="show or clear the project cache")
    csub = p_cache.add_subparsers(dest="cache_command", required=True)
    csub.add_parser("path", help="print the cache location")
    csub.add_parser("status", help="list cached projects and sizes")
    p_clear = csub.add_parser("clear", help="delete the checks or one project's cache")
    p_clear.add_argument("target", help='"checks", or a project name')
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


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "check":
        return check.run(as_json=args.json)
    if args.command == "inspect":
        return inspect_project.run(timeline=args.timeline, include_paths=args.paths, as_json=args.json)
    return _cache_command(args)
