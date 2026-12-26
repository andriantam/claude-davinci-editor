"""Requests from the Film desk page: listing footage, putting a sent video together, and the copy for the phone."""

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from resolve_tools import cache, cli, jobs
from resolve_tools.edit import EditError
from resolve_tools.media import MediaError, probe


class JobTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.top = Path(self.tmp.name).resolve()
        self.drive = self.top / "Big Drive"
        for name in ("Shoots/Oaka/day 1/a.MOV", "Shoots/Oaka/day 1/b.mp4", "Shoots/Oaka/c.mov", "Shoots/notes.txt", ".hidden/x.mov", "$RECYCLE.BIN/x.mov", "Edit.fcpbundle/x.mov", "Empty/readme.txt"):
            (self.drive / name).parent.mkdir(parents=True, exist_ok=True)
            (self.drive / name).touch()
        for patch in (mock.patch.dict(os.environ, {cache.CACHE_ENV: str(self.top / "cache")}), mock.patch.object(jobs, "_drives", return_value=[self.drive]),
                      mock.patch.object(Path, "home", return_value=self.top)):
            patch.start()
            self.addCleanup(patch.stop)

    def clip(self, path, *args):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x568:r=30:d=1", "-f", "lavfi", "-i", "sine=d=1", "-pix_fmt", "yuv420p", *args, str(path)], check=True)

    def test_where_footage_lies(self):
        shelf = self.top / "cache" / "footage" / "oaka"
        shelf.mkdir(parents=True)
        (shelf / "footage.json").write_text(json.dumps({"name": "oaka", "clips": [{"path": str(self.drive / "Shoots/Oaka/c.mov")}, {"path": str(self.drive / "Shoots/Oaka/day 1/a.MOV")}]}))
        got = jobs.computer()
        stored = {k: json.loads(Path(v).read_text()) for k, v in got["store"].items()}
        self.assertEqual(stored["link/computer"]["path"], got["path"])
        self.assertTrue(got["project"])
        self.assertEqual(stored["link/footage"]["known"], [{"name": "oaka", "path": str(self.drive / "Shoots/Oaka"), "videos": 2, "here": True}])
        drive, = stored["link/footage"]["drives"]
        self.assertEqual((drive["name"], drive["whole"]), ("Big Drive", True))
        self.assertEqual(drive["folders"], {".": 3, "Shoots": 3, "Shoots/Oaka": 3, "Shoots/Oaka/day 1": 2})
        self.assertEqual(jobs.places(seconds=-1)["drives"], [])                  # out of time: nothing, not an error

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_video_from_the_phone(self):
        one, two = self.top / "one.mp4", self.top / "two.mp4"
        self.clip(one)
        self.clip(two)
        data = one.read_bytes()
        pieces = [self.top / "p1.bin", self.top / "p2.bin"]
        pieces[0].write_bytes(data[:1000])
        pieces[1].write_bytes(data[1000:])
        sums = [hashlib.sha256(p.read_bytes()).hexdigest() for p in (one, two)]
        with self.assertRaisesRegex(EditError, "whole"):
            jobs.receive("request1", [[str(pieces[1]), str(pieces[0])]], sums[:1])
        self.assertEqual(list(jobs.home("request1").iterdir()), [])
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            self.assertEqual(cli.main(["desk", "receive", "request1", "--video", *map(str, pieces), "--sha", sums[0], "--video", str(two), "--sha", sums[1]]) or 0, 0)
        got = json.loads(said.getvalue())
        self.assertAlmostEqual(got["seconds"], 2, delta=0.15)
        self.assertEqual([p.name for p in jobs.home("request1").iterdir()], ["reference.mp4"])
        self.assertTrue(all(p.exists() for p in pieces))
        with self.assertRaisesRegex(EditError, "Not a request"):
            jobs.receive("../x", [[str(two)]])

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_the_copy_for_the_phone(self):
        made = self.top / "reel.mov"
        self.clip(made)
        before = made.read_bytes()
        got = jobs.deliver("request2", str(made), "First draft")
        self.assertEqual(made.read_bytes(), before)
        self.assertEqual((got["result"]["note"], got["result"]["full"], got["result"]["name"]), ("First draft", str(made), "reel.mov"))
        phone = probe(got["upload"])
        self.assertEqual((phone["width"], phone["height"], phone["has_audio"]), (320, 568, True))
        self.assertNotEqual(jobs.deliver("request2", str(made))["upload"], got["upload"])
        with self.assertRaises(MediaError):
            jobs.deliver("request2", str(self.drive / "Shoots/notes.txt"))

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_look_at_another_chat(self):
        edit = self.top / "cache" / "edits" / "devia"
        (edit / "work").mkdir(parents=True)
        self.clip(edit / "reel.mp4")
        self.clip(edit / "work" / "shot.mp4")
        shutil.copy(edit / "reel.mp4", edit / "reel-phone.mp4")
        for file in edit.rglob("*.mp4"):
            os.utime(file, (file.stat().st_mtime - 60,) * 2)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(edit / "reel.mp4"), "-frames:v", "1", str(edit / "look.jpg")], check=True)
        news = {"title": "A reel", "events": [{"t": 1, "kind": "think", "text": "own thoughts"}, {"t": 2, "kind": "do", "text": "Render the reel"}, {"t": 3, "kind": "say", "text": "**Rendering** [now](/a/reel.mp4)."}],
                "media": [{"path": str(edit / "work" / "shot.mp4"), "kind": "video"}, {"path": str(edit / "reel-phone.mp4"), "kind": "video"}, {"path": str(edit / "look.jpg"), "kind": "picture"}, {"path": str(edit / "reel.mp4"), "kind": "video"}]}
        with mock.patch.object(jobs.chats, "follow", return_value=news):
            first = jobs.glance("9d1f9401-c4f6-4dea")
            self.assertEqual((first["id"], len(first["upload"]), first["store"]), ("chat9d1f9401c4f6", 2, {}))
            got = jobs.glance("9d1f9401-c4f6-4dea", "done", 3, {p: f"asset{n}" for n, p in enumerate(first["upload"])})
            run = json.loads(Path(got["store"]["runs/chat9d1f9401c4f6"]).read_text())
            self.assertEqual((run["heard"], run["state"], run["doing"], run["said"], run["pictures"]), (3, "done", "Render the reel", "Rendering now.", ["asset0"]))
            self.assertEqual([(r["asset"], r["name"]) for r in run["results"]], [("asset1", "reel.mp4")])
            self.assertNotIn("own thoughts", json.dumps(run))
            self.assertEqual(jobs.glance("9d1f9401-c4f6-4dea")["upload"], [])       # nothing new: nothing sent twice
            news["media"].pop(2)
            last = jobs.glance("9d1f9401-c4f6-4dea")                                 # a picture went away, nothing new: done in one step
            self.assertEqual((last["drop"], len(last["store"])), (["asset0"], 2))


if __name__ == "__main__":
    unittest.main()
