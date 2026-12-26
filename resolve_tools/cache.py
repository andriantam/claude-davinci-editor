"""The project cache: one git-ignored folder for everything this tool generates.

Root, in order of precedence:
  1. the DAVINCI_EDITOR_CACHE environment variable;
  2. <project root>/.cache, where the project root is the nearest folder at or above the
     current directory whose pyproject.toml names this package;
  3. ./.cache in the current directory.

Layout (every path is relative to the root):

  README.md                                              what each folder is for
  config.json                                            optional local settings (script_api, script_lib)
  resolve/checks/connection-<stamp>.json                 connection self-tests
  resolve/projects/<slug>/project.json                   identity and last inspection of a project
  resolve/projects/<slug>/inspect/project.json           media bins and timeline summaries
  resolve/projects/<slug>/inspect/timelines/<slug>.json  one timeline in full, with items
  resolve/projects/<slug>/templates/<slug>.json          track-layout templates to reuse
  resolve/projects/<slug>/transcripts/                   speech-to-text output, when used
  resolve/projects/<slug>/notes/                         human notes (never generated)
  resolve/projects/<slug>/archive/                       files moved here by hand
  studies/<slug>/                                        what was learned from a reference video
  formats/<slug>/                                        a style learned from its best videos: candidates, comparison, format.md
  tools/                                                 the picture and sound helper, compiled once
  edits/<slug>/                                          edit files, their scripts and finished videos
  desk/<slug>/                                           pictures and previews for the app
  activity.jsonl                                         the live log the app follows

The root contains a .gitignore with a single "*", so nothing under it can be committed,
even if the cache is moved somewhere inside another repository.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

CACHE_ENV = "DAVINCI_EDITOR_CACHE"
PACKAGE_NAME = "claude-video-editor"
PROJECT_SUBDIRS = ("inspect/timelines", "templates", "transcripts", "notes", "archive")

README_TEXT = """# Cache

Everything claude-video-editor generates lives here. The folder is git-ignored and
can be deleted at any time, EXCEPT edits/, which holds your edit files and finished videos.
`resolve-editor cache clear` removes one project, study, footage index or the checks, never an edit.

    config.json                                 optional local settings: script_api, script_lib
    resolve/checks/                             connection self-test reports
    resolve/projects/<slug>/project.json        identity and last inspection of the project
    resolve/projects/<slug>/inspect/            bins and timeline summaries
    resolve/projects/<slug>/inspect/timelines/  one timeline in full, with every item
    resolve/projects/<slug>/templates/          track layouts to reuse for new versions
    resolve/projects/<slug>/transcripts/        speech-to-text output, when used
    resolve/projects/<slug>/notes/              human notes; keep them here, not in git
    resolve/projects/<slug>/archive/            files moved here by hand
    studies/<slug>/                             what was learned from a reference video
    formats/<slug>/                             a style learned from its best videos; format.md is written by hand, keep it
    footage/<slug>/                             index of a shoot: transcripts and picture sheets
    edits/<slug>/                               edit files, scripts, sources, notes and finished videos: keep these
    desk/                                       pictures and previews for the app, made again when needed
    activity.jsonl                              what the tools did lately, for the app; trims itself
"""


# ---------------------------------------------------------------- locations

def find_project_root(start: Path | None = None) -> Path:
    """Nearest folder at or above `start` whose pyproject.toml names this package, else `start`."""
    start = (start or Path.cwd()).resolve()
    for folder in [start, *start.parents]:
        marker = folder / "pyproject.toml"
        if marker.is_file() and f'name = "{PACKAGE_NAME}"' in marker.read_text(encoding="utf-8", errors="ignore"):
            return folder
    return start


def cache_root() -> Path:
    override = os.environ.get(CACHE_ENV)
    if override:
        return Path(os.path.expanduser(override)).resolve()
    return find_project_root() / ".cache"


def slugify(name: str) -> str:
    """'Acme Reel' -> 'acme-reel', 'Scene 2' -> 'scene-2'. Never contains a slash."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"['\u2019]", "", text)  # apostrophes vanish rather than becoming hyphens
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "untitled"


def project_dir(project_name: str, root: Path | None = None) -> Path:
    return (root or cache_root()) / "resolve" / "projects" / slugify(project_name)


# ---------------------------------------------------------------- writing

def ensure_root(root: Path | None = None) -> Path:
    root = root or cache_root()
    root.mkdir(parents=True, exist_ok=True)
    guard = root / ".gitignore"
    if not guard.exists():
        guard.write_text("# Generated by claude-video-editor. Nothing in here belongs in git.\n*\n", encoding="utf-8")
    readme = root / "README.md"
    if not readme.exists():
        readme.write_text(README_TEXT, encoding="utf-8")
    return root


def ensure_project_layout(project_name: str, root: Path | None = None) -> Path:
    root = ensure_root(root)
    base = project_dir(project_name, root)
    for sub in PROJECT_SUBDIRS:
        (base / sub).mkdir(parents=True, exist_ok=True)
    return base


def write_json(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def load_settings(root: Path | None = None) -> dict[str, Any]:
    """Optional local settings from <root>/config.json. Never required."""
    return read_json((root or cache_root()) / "config.json", default={}) or {}


def write_check_report(report: dict[str, Any], root: Path | None = None) -> Path:
    root = ensure_root(root)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return write_json(root / "resolve" / "checks" / f"connection-{stamp}.json", report)


# ---------------------------------------------------------------- inspecting and clearing

def _summarise(label: str, path: Path) -> dict[str, Any]:
    files = [p for p in path.rglob("*") if p.is_file()]
    return {"path": label, "files": len(files), "bytes": sum(p.stat().st_size for p in files)}


def status(root: Path | None = None) -> list[dict[str, Any]]:
    root = root or cache_root()
    entries = []
    checks = root / "resolve" / "checks"
    if checks.exists():
        entries.append(_summarise("resolve/checks", checks))
    projects = root / "resolve" / "projects"
    if projects.exists():
        for folder in sorted(p for p in projects.iterdir() if p.is_dir()):
            entries.append(_summarise(f"resolve/projects/{folder.name}", folder))
    for kind in ("studies", "formats", "footage", "edits"):
        if (root / kind).exists():
            for folder in sorted(p for p in (root / kind).iterdir() if p.is_dir()):
                entries.append(_summarise(f"{kind}/{folder.name}", folder))
    return entries


def clear(target: str, root: Path | None = None) -> Path:
    """Delete 'checks', a study ('study:NAME'), a footage index ('footage:NAME') or a project's folder. Never an edit."""
    root = root or cache_root()
    kind, _, named = target.partition(":")
    shelf = {"study": "studies", "footage": "footage"}.get(kind) if named else None
    base = (root / (shelf or "resolve")).resolve()
    if shelf:
        path = base / slugify(named)
    else:
        path = (base / "checks") if target == "checks" else (base / "projects" / slugify(target))
    path = path.resolve()
    if path == base or not path.is_relative_to(base):
        raise ValueError(f"refusing to clear {path}")
    if not path.exists():
        raise FileNotFoundError(f"nothing cached for {target!r} under {root}")
    shutil.rmtree(path)
    return path
