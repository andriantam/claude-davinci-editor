"""Offline tests: run without DaVinci Resolve and never touch the real cache.

    python3 -m unittest discover -s tests -v
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from resolve_tools import cache, cli, connect, inspect_project as ip  # noqa: E402


class FakeFolder:
    def __init__(self, name, clips=(), subs=()):
        self._name, self._clips, self._subs = name, list(clips), list(subs)

    def GetName(self):
        return self._name

    def GetClipList(self):
        return self._clips

    def GetSubFolderList(self):
        return self._subs


class FakeClip:
    def __init__(self, name, clip_type="Video + Audio", duration="00:00:10:00"):
        self._name = name
        self._props = {"Type": clip_type, "Duration": duration, "Resolution": "3840x2160", "FPS": "30", "Codec": "H.264", "File Path": f"/media/{name}"}

    def GetName(self):
        return self._name

    def GetClipProperty(self, *_args):
        return dict(self._props)


class FakeItem:
    def __init__(self, name, start, end, generated=False):
        self._name, self._start, self._end, self._generated = name, start, end, generated

    def GetName(self):
        return self._name

    def GetStart(self, *_):
        return self._start

    def GetEnd(self, *_):
        return self._end

    def GetDuration(self, *_):
        return self._end - self._start

    def GetMediaPoolItem(self):
        return None if self._generated else object()


class FakeTimeline:
    def __init__(self, name, tracks, fps="30.0", start=108000, end=108900):
        self._name, self._tracks, self._fps = name, tracks, fps
        self._start, self._end = start, end

    def GetName(self):
        return self._name

    def GetSetting(self, key):
        return self._fps if key == "timelineFrameRate" else ""

    def GetStartFrame(self):
        return self._start

    def GetEndFrame(self):
        return self._end

    def GetStartTimecode(self):
        return "01:00:00:00"

    def GetTrackCount(self, track_type):
        return len(self._tracks.get(track_type, []))

    def GetTrackName(self, track_type, index):
        return f"{track_type}-track-{index}"

    def GetItemListInTrack(self, track_type, index):
        return self._tracks[track_type][index - 1]


def sample_timeline(name="Reference"):
    tracks = {
        "video": [
            [FakeItem("intro.mov", 108000, 108300), FakeItem("intro.mov", 108300, 108600), FakeItem("Text", 108600, 108900, generated=True)],
            [],
        ],
        "audio": [[FakeItem("intro.mov", 108000, 108900)]],
    }
    return FakeTimeline(name, tracks)


class TempCacheCase(unittest.TestCase):
    """Points the cache at a temporary folder so tests never write to the real one."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = (Path(self._tmp.name) / "cache").resolve()  # resolve: macOS maps /var to /private/var
        self._env = mock.patch.dict(os.environ, {cache.CACHE_ENV: str(self.root)})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()


class TimecodeTests(unittest.TestCase):
    def test_timecode_at_30fps(self):
        self.assertEqual(ip.timecode(108000, 30), "01:00:00:00")
        self.assertEqual(ip.timecode(1, 30), "00:00:00:01")
        self.assertEqual(ip.timecode(30, 30), "00:00:01:00")

    def test_timecode_at_24fps_and_negative(self):
        self.assertEqual(ip.timecode(24 * 61 + 5, 24), "00:01:01:05")
        self.assertEqual(ip.timecode(-1, 30), "-00:00:00:01")

    def test_parse_fps_variants(self):
        self.assertEqual(ip.parse_fps("30.0"), 30.0)
        self.assertEqual(ip.parse_fps("29.97 DF"), 29.97)
        self.assertEqual(ip.parse_fps(24), 24.0)
        self.assertEqual(ip.parse_fps("garbage"), 24.0)


class ConnectionSettingsTests(TempCacheCase):
    def test_env_overrides_everything(self):
        with mock.patch.dict(os.environ, {"RESOLVE_SCRIPT_API": "/x/api", "RESOLVE_SCRIPT_LIB": "/x/lib.so"}):
            api, lib = connect.resolve_paths()
        self.assertEqual((api, lib), (Path("/x/api"), Path("/x/lib.so")))

    def test_cache_config_file_is_used_when_no_env(self):
        self.root.mkdir(parents=True)
        (self.root / "config.json").write_text(json.dumps({"script_api": "/cfg/api", "script_lib": "/cfg/lib.so"}))
        env = {k: v for k, v in os.environ.items() if k not in ("RESOLVE_SCRIPT_API", "RESOLVE_SCRIPT_LIB")}
        with mock.patch.dict(os.environ, env, clear=True):
            api, lib = connect.resolve_paths()
        self.assertEqual((api, lib), (Path("/cfg/api"), Path("/cfg/lib.so")))

    def test_missing_install_gives_clear_error(self):
        with mock.patch.dict(os.environ, {"RESOLVE_SCRIPT_API": "/does/not/exist", "RESOLVE_SCRIPT_LIB": "/nope.so"}):
            api, lib = connect.resolve_paths()
            with self.assertRaises(connect.ResolveConnectionError) as ctx:
                connect.load_module(api, lib)
        self.assertIn("DaVinciResolveScript.py not found", str(ctx.exception))

    def test_no_machine_specific_config_in_repo(self):
        repo = Path(__file__).resolve().parent.parent
        self.assertFalse((repo / "config").exists())
        self.assertFalse((repo / "media").exists())
        self.assertFalse((repo / "reports").exists())


class CacheTests(TempCacheCase):
    def test_slugify(self):
        self.assertEqual(cache.slugify("Acme Reel"), "acme-reel")
        self.assertEqual(cache.slugify("Bob\u2019s Cut 2"), "bobs-cut-2")
        self.assertEqual(cache.slugify("Bob's Cut"), "bobs-cut")
        self.assertEqual(cache.slugify("../../etc"), "etc")
        self.assertEqual(cache.slugify("   "), "untitled")
        self.assertNotIn("/", cache.slugify("a/b\\c"))

    def test_root_is_guarded_by_gitignore(self):
        root = cache.ensure_root()
        self.assertEqual((root / ".gitignore").read_text().strip().splitlines()[-1], "*")
        self.assertTrue((root / "README.md").exists())

    def test_project_layout_is_created(self):
        base = cache.ensure_project_layout("Demo Project")
        self.assertEqual(base, self.root / "resolve" / "projects" / "demo-project")
        for sub in cache.PROJECT_SUBDIRS:
            self.assertTrue((base / sub).is_dir(), sub)

    def test_find_project_root_uses_package_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp).resolve()
            (tmp / "pyproject.toml").write_text('[project]\nname = "davinci-resolve-tools"\n')
            deep = tmp / "a" / "b"
            deep.mkdir(parents=True)
            self.assertEqual(cache.find_project_root(deep), tmp)
        with tempfile.TemporaryDirectory() as other:
            other = Path(other).resolve()
            (other / "pyproject.toml").write_text('[project]\nname = "something-else"\n')
            self.assertEqual(cache.find_project_root(other), other)

    def test_clear_refuses_to_leave_resolve_folder(self):
        cache.ensure_root()
        with self.assertRaises(FileNotFoundError):
            cache.clear("nothing-here")
        cache.ensure_project_layout("Demo")
        removed = cache.clear("Demo")
        self.assertFalse(removed.exists())
        self.assertTrue((self.root / "resolve").exists())

    def test_status_lists_projects(self):
        cache.ensure_project_layout("Alpha")
        cache.write_json(cache.project_dir("Alpha") / "project.json", {"x": 1})
        entries = cache.status()
        self.assertEqual([e["path"] for e in entries], ["resolve/projects/alpha"])
        self.assertEqual(entries[0]["files"], 1)


class BinTests(unittest.TestCase):
    def tree(self):
        leaf = FakeFolder("AI", clips=[FakeClip("still.jpg", "Still", "00:00:00:01")])
        root = FakeFolder("Master", clips=[FakeClip("A001.mov"), FakeClip("B002.mov")], subs=[FakeFolder("Stills", subs=[leaf])])
        return ip.walk_bins(root)

    def test_walk_counts_bins_and_clips(self):
        tree = self.tree()
        self.assertEqual(ip.count_bins(tree), (3, 3))
        self.assertEqual(tree["bin"], "Master")
        self.assertEqual(tree["subfolders"][0]["subfolders"][0]["bin"], "Master/Stills/AI")

    def test_file_paths_only_when_requested(self):
        root = FakeFolder("Master", clips=[FakeClip("A.mov")])
        self.assertNotIn("file_path", ip.walk_bins(root)["clips"][0])
        self.assertEqual(ip.walk_bins(root, include_paths=True)["clips"][0]["file_path"], "/media/A.mov")


class TimelineTests(unittest.TestCase):
    def test_summary_counts_tracks_and_items(self):
        summary = ip.describe_timeline(sample_timeline(), project_fps=30.0)
        self.assertEqual(summary["track_counts"], {"video": 2, "audio": 1, "subtitle": 0})
        self.assertEqual(summary["tracks"][0]["item_count"], 3)
        self.assertEqual(summary["tracks"][0]["top_item_names"][0], {"name": "intro.mov", "count": 2})
        self.assertEqual(summary["duration_tc"], "00:00:30:00")
        self.assertNotIn("items", summary["tracks"][0])

    def test_items_detail_marks_generated_clips(self):
        detail = ip.describe_timeline(sample_timeline(), project_fps=30.0, with_items=True)
        kinds = [i["kind"] for i in detail["tracks"][0]["items"]]
        self.assertEqual(kinds, ["media", "media", "generated"])
        self.assertEqual(detail["tracks"][0]["items"][0]["start_tc"], "01:00:00:00")

    def test_template_has_layout_but_no_items(self):
        template = ip.make_template(ip.describe_timeline(sample_timeline(), project_fps=30.0, with_items=True))
        self.assertEqual(template["kind"], "timeline-template")
        self.assertEqual(template["source_timeline"], "Reference")
        self.assertEqual(len(template["tracks"]), 3)
        self.assertNotIn("items", template["tracks"][0])
        json.dumps(template)  # must be JSON-serialisable


class SaveToCacheTests(TempCacheCase):
    def report(self):
        return {
            "app": {"product": "DaVinci Resolve Studio", "version": "0.0-test"},
            "project": {"name": "Demo Project"},
            "generated": "2026-01-01T00:00:00",
            "timelines": [{"name": "Reference"}],
        }

    def test_summary_only_run_writes_inspection_and_project(self):
        written = ip.save_to_cache(self.report(), None)
        self.assertEqual(set(written), {"project", "inspection"})
        self.assertTrue(written["inspection"].is_file())
        self.assertNotIn("timeline", written)

    def test_timeline_run_writes_detail_and_template_into_cache_only(self):
        detail = ip.describe_timeline(sample_timeline(), project_fps=30.0, with_items=True)
        written = ip.save_to_cache(self.report(), detail)
        self.assertEqual(written["timeline"].name, "reference.json")
        self.assertEqual(written["template"].parent.name, "templates")
        for path in written.values():
            self.assertTrue(str(path).startswith(str(self.root)), path)


class CliTests(TempCacheCase):
    def test_help_and_version_parse(self):
        parser = cli.build_parser()
        args = parser.parse_args(["inspect", "--timeline", "Reference", "--json"])
        self.assertEqual((args.command, args.timeline, args.json), ("inspect", "Reference", True))
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                parser.parse_args(["cache"])

    def test_cache_path_and_status_commands(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["cache", "path"]), 0)
            self.assertEqual(cli.main(["cache", "status"]), 0)
        self.assertIn(str(self.root), out.getvalue())
        self.assertIn("(empty)", out.getvalue())

    def test_clear_needs_yes(self):
        cache.ensure_project_layout("Demo")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["cache", "clear", "Demo"]), 1)
            self.assertTrue((cache.project_dir("Demo")).exists())
            self.assertEqual(cli.main(["cache", "clear", "Demo", "--yes"]), 0)
        self.assertFalse(cache.project_dir("Demo").exists())


if __name__ == "__main__":
    unittest.main()
