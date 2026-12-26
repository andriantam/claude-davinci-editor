"""Offline tests for the desk: what the app is shown, how it changes a plan, previews, and the live log."""

import contextlib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from resolve_tools import activity, cli, desk, media  # noqa: E402
from resolve_tools.edit import EditError  # noqa: E402
from tests.test_offline import TempCacheCase  # noqa: E402
from tests.test_standalone import CAN_RENDER, HAS_NUMPY, RenderedCase  # noqa: E402


def run(*argv, given=""):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch("sys.stdin", io.StringIO(given)):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def film(root, clips=Path("/away"), **changes):
    """A long film of two parts, with its files on a drive that may not be there."""
    folder = root / "edits" / "demo"
    folder.mkdir(parents=True, exist_ok=True)
    words = [["Welcome", 0.2, 0.5], ["to", 0.5, 0.6], ["bucket", 0.6, 0.8], ["jalil.", 0.8, 1.1], ["Next.", 1.5, 1.8]]
    (folder / "words.json").write_text(json.dumps(words))
    plan = {"title": "Demo", "project": "Demo", "fps": 30, "size": [320, 180], "media": {"a": str(clips / "a.mp4"), "b": str(clips / "b.mp4")},
            "words": {"a": "words.json"}, "fixes": [["bucket jalil", "Bukit Jalil"]], "host": {"name": "Host", "from": "one", "mic": "left"},
            "parts": [{"id": "one", "clip": "a", "in": 0.0, "out": 1.8, "covers": [{"clip": "b", "at": 0.3, "seconds": 0.9, "in": 0.2, "zoom": 1.2}]},
                      {"id": "two", "clip": "a", "in": 0.0, "out": 1.0, "chapter": "Location"}], **changes}
    (folder / "plan.json").write_text(json.dumps(plan))
    return folder


class PlanTests(TempCacheCase):
    def test_a_film_can_be_read_while_its_drive_is_away(self):
        film(self.root)
        data = desk.show("demo")
        self.assertEqual((data["problems"], len(data["offline"]), data["seconds"]), ([], 2, 2.8))
        self.assertEqual([(p["id"], p["start"], p["end"]) for p in data["parts"]], [("one", 0, 1.8), ("two", 1.8, 2.8)])
        self.assertIn("Bukit Jalil.", [w[0] for w in data["parts"][0]["words"]])
        self.assertFalse(data["parts"][0]["online"])

    def test_a_half_written_or_broken_plan_is_a_problem_not_a_crash(self):
        folder = film(self.root)
        for text in ('{"title": "De', '{"title": "D", "project": "D", "media": {"a": "x"}, "parts": [{"id": "one", "clip": "a", "in": "x", "out": 2}]}', "[]"):
            (folder / "plan.json").write_text(text)
            self.assertTrue(desk.show("demo")["problems"], text)
            desk.films()

    def test_trimming_moves_and_drops_cutaways_with_the_picture(self):
        plan = json.loads((film(self.root) / "plan.json").read_text())
        after, said, refused = desk.apply(plan, "long", [{"do": "trim", "part": "one", "in": 0.5, "out": 1.8}])
        self.assertEqual(after["parts"][0]["covers"][0] | {"zoom": 0}, {"clip": "b", "at": 0.5, "seconds": 0.7, "in": 0.4, "zoom": 0})
        self.assertEqual((len(said), refused, plan["parts"][0]["in"]), (1, [], 0.0))
        after, said, _ = desk.apply(plan, "long", [{"do": "trim", "part": "one", "in": 1.0, "out": 1.8}])
        self.assertEqual(after["parts"][0]["covers"], [])
        self.assertIn("drops the cutaway b", said[0])

    def test_trimming_keeps_the_framing_that_was_on_screen(self):
        plan = {"media": {"a": "a"}, "parts": [{"id": "x", "clip": "a", "in": 0, "out": 9, "frames": [{"at": 2, "zoom": 1.5, "center": [0.4, 0.4]}, {"at": 6, "zoom": 2}]}]}
        part = desk.apply(plan, "long", [{"do": "trim", "part": "x", "in": 3, "out": 8}])[0]["parts"][0]
        self.assertEqual((part["zoom"], part["center"], part["frames"]), (1.5, [0.4, 0.4], [{"at": 6, "zoom": 2}]))

    def test_every_change_and_what_it_refuses(self):
        plan = json.loads((film(self.root) / "plan.json").read_text())
        after, said, refused = desk.apply(plan, "long", [
            {"do": "cover", "part": "one", "n": 0, "clip": "b", "use": "a", "at": 0.6, "seconds": 0.5},
            {"do": "add-cover", "part": "two", "clip": "b", "at": 0.2, "seconds": 0.6, "in": 0.1},
            {"do": "set", "part": "two", "chapter": "", "mic": "right", "zoom": 1.2, "center": [0.4, 0.5]},
            {"do": "order", "part": "two", "to": 0},
            {"do": "drop-cover", "part": "one", "n": 0, "clip": "b"},           # it is another clip now
            {"do": "cover", "part": "gone", "n": 0, "clip": "b"}, {"do": "set", "part": "one", "zoom": 9}, {"do": "format disk"}, "junk"])
        self.assertEqual(([p["id"] for p in after["parts"]], len(said), len(refused)), (["two", "one"], 4, 5))
        self.assertEqual(after["parts"][1]["covers"][0], {"clip": "a", "at": 0.6, "seconds": 0.5, "in": 0.0})
        self.assertEqual((after["parts"][0]["mic"], "chapter" in after["parts"][0]), ("right", False))

    def test_saving_keeps_the_version_before_and_works_on_a_newer_plan(self):
        folder = film(self.root)
        first = (folder / "plan.json").read_bytes()
        code, out, _ = run("desk", "change", "demo", "--save", given='[{"do": "trim", "part": "two", "in": 0.2, "out": 1.0}]')
        self.assertEqual((code, json.loads(out)["applied"]), (0, ["Trimmed two from 0-1 to 0.2-1 s"]))
        self.assertEqual([p.read_bytes() for p in (folder / "history").iterdir()], [first])
        plan = json.loads((folder / "plan.json").read_text())
        plan["parts"][0]["out"] = 1.5                          # Claude changes another part
        (folder / "plan.json").write_text(json.dumps(plan))
        desk.save("demo", [{"do": "set", "part": "two", "mic": "right"}])
        plan = json.loads((folder / "plan.json").read_text())
        self.assertEqual((plan["parts"][0]["out"], plan["parts"][1]["mic"], plan["host"]["name"]), (1.5, "right", "Host"))

    def test_nothing_is_saved_when_the_film_could_not_be_built(self):
        folder = film(self.root)
        before = (folder / "plan.json").read_bytes()
        for change in ({"do": "drop-part", "part": "one"}, {"do": "trim", "part": "gone", "in": 0, "out": 1}):      # host.from needs "one"
            code, _, err = run("desk", "change", "demo", "--save", given=json.dumps([change]))
            self.assertEqual((code, "Not saved" in err), (2, True), err)
        self.assertEqual((folder / "plan.json").read_bytes(), before)
        self.assertFalse((folder / "history").exists())

    def test_trying_a_change_writes_nothing(self):
        folder = film(self.root)
        before = sorted((p.name, p.stat().st_mtime_ns) for p in folder.iterdir())
        code, out, _ = run("desk", "change", "demo", given='[{"do": "drop-cover", "part": "one", "n": 0, "clip": "b"}]')
        self.assertEqual((code, json.loads(out)["parts"][0]["covers"]), (0, []))
        self.assertEqual(sorted((p.name, p.stat().st_mtime_ns) for p in folder.iterdir()), before)


class SourceTests(TempCacheCase):
    def test_sources_are_remembered_and_never_copied_or_deleted(self):
        desk.create("My Reel", "reel")
        clip = self.root / "clip.mp4"
        clip.write_bytes(b"x")
        added = desk.add_source("my-reel", "footage", str(clip), note="drone")
        desk.add_source("my-reel", "reference", "https://example.com/v", purpose="inspire")
        code, out, _ = run("desk", "add", "my-reel", "script", given="Line one.\nLine two.")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["path"].startswith(str(self.root)))
        data = desk.show("my-reel")
        self.assertEqual([s["label"] for s in data["sources"]][:2], ["clip.mp4", "https://example.com/v"])
        self.assertEqual((data["sources"][2]["text"], data["parts"], data["kind"]), ("Line one.\nLine two.", [], "reel"))
        desk.remove_source("my-reel", added["id"])
        self.assertTrue(clip.exists())
        self.assertEqual(len(desk.show("my-reel")["sources"]), 2)

    @unittest.skipUnless(CAN_RENDER, "needs ffmpeg and Pillow")
    def test_footage_and_a_reference_can_be_read_ahead(self):
        desk.create("My Reel")
        clip = self.root / "clip.mp4"
        media.ffmpeg("-v", "error", "-f", "lavfi", "-i", "testsrc=s=160x90:r=30", "-t", 1, "-pix_fmt", "yuv420p", clip)
        for kind in ("footage", "reference"):
            item = desk.add_source("my-reel", kind, str(clip))
            with mock.patch("resolve_tools.study.transcribe", return_value=None):
                code, out, err = run("desk", "read", "my-reel", item["id"])
            self.assertEqual((code, "Pictures:" in out), (0, True), err)
        self.assertTrue(all(s["read"] and s["sheets"] for s in desk.show("my-reel")["sources"]))
        self.assertIn("picture", [e["kind"] for e in activity.read()])
        self.assertIn("already read, index 'my-reel-", desk.brief("my-reel"))

    def test_wrong_sources_are_refused(self):
        desk.create("My Reel")
        for kind, value in (("footage", "https://example.com/v"), ("music", str(self.root)), ("script", "/nowhere.txt"), ("poster", "x")):
            with self.assertRaises(EditError):
                desk.add_source("my-reel", kind, value)
        with self.assertRaises(EditError):
            desk.create("My reel")

    def test_supplied_music_is_not_a_request_for_music(self):
        desk.create("My Reel")
        song = self.root / "song.mp3"
        song.write_bytes(b"x")
        item = desk.add_source("my-reel", "music", str(song))
        self.assertFalse(item["use"])
        self.assertIn("do not use it", desk.brief("my-reel"))
        run("desk", "set", "my-reel", item["id"], "--use", "yes")
        self.assertIn("the user asked for it", desk.brief("my-reel"))
        self.assertNotIn("do not use it", desk.brief("my-reel"))

    def test_the_brief_has_open_notes_and_the_users_changes(self):
        film(self.root)
        note = desk.add_note("demo", "Shorter please", "one")
        desk.save("demo", [{"do": "trim", "part": "one", "in": 0.0, "out": 1.6}])
        text = desk.brief("demo")
        self.assertIn(f"[{note['id']}] one: Shorter please", text)
        self.assertIn("Trimmed one", text)
        desk.finish_note("demo", note["id"], answer="cut 2 s")
        self.assertIn("Open notes: 0", desk.brief("demo"))


class ActivityTests(TempCacheCase):
    def test_a_command_is_logged_from_start_to_end(self):
        film(self.root)
        plan = str(self.root / "edits" / "demo" / "plan.json")
        code, _, err = run("youtube", "check", plan)
        log = activity.read()
        self.assertEqual((code, "file not found" in err), (2, True))       # a real check still needs the files
        self.assertEqual((log[0]["kind"], log[0]["film"], log[-1]["kind"], log[-1]["code"]), ("start", "demo", "end", 2))
        self.assertTrue(any("file not found" in e["text"] for e in log))

    def test_pictures_and_videos_are_recognised(self):
        self.root.mkdir()
        with contextlib.redirect_stdout(io.StringIO()) as out, activity.recorded("x") as done:
            print("Pictures:   /tmp/my sheet-1.jpg")
            print("Video:  /tmp/film HLG.mp4  (12.0 MB)")
            print("Video codecs are fine")
            done["code"] = 0
        self.assertEqual([(e["kind"], e.get("path")) for e in activity.read()][1:4],
                         [("picture", "/tmp/my sheet-1.jpg"), ("video", "/tmp/film HLG.mp4"), ("line", None)])
        self.assertIn("my sheet", out.getvalue())

    def test_reading_and_an_absent_cache_leave_no_trace(self):
        run("desk", "films")
        run("youtube", "check", "/nowhere/plan.json")
        self.assertFalse(self.root.exists())

    @unittest.skipIf(sys.platform == "win32", "Windows ends a process outright")
    def test_a_stopped_command_still_ends_in_the_log(self):
        self.root.mkdir()
        code = "import time\nfrom resolve_tools import activity\nwith activity.recorded('slow'):\n    print('1/2', flush=True)\n    time.sleep(20)"
        child = subprocess.Popen([sys.executable, "-c", code], cwd=Path(__file__).resolve().parent.parent, stdout=subprocess.PIPE)
        child.stdout.readline()
        child.terminate()
        self.assertEqual(child.wait(10), 143)
        child.stdout.close()
        self.assertEqual((activity.read()[-1]["kind"], activity.read()[-1]["code"]), ("end", 130))

    def test_the_log_trims_itself(self):
        self.root.mkdir()
        with mock.patch.object(activity, "BIGGEST", 2000):
            for n in range(100):
                activity.write("line", f"line {n}")
        self.assertLess(activity.log_file().stat().st_size, 2200)
        self.assertEqual(activity.read()[-1]["text"], "line 99")

    def test_claude_can_say_what_it_is_doing(self):
        film(self.root)
        self.assertEqual(run("desk", "say", "demo", "Tightening the hook", "--part", "one")[0], 0)
        self.assertEqual([activity.read()[-1][k] for k in ("kind", "film", "part")], ["say", "demo", "one"])


@unittest.skipUnless(CAN_RENDER and HAS_NUMPY, "needs ffmpeg, Pillow and numpy")
class PreviewTests(RenderedCase):
    def blue(self, video, at):
        frame = media.grab_frame(video, at, self.root / "look.jpg", 60)
        r, g, b = media.need_pillow()[0].open(frame).convert("RGB").resize((1, 1)).getpixel((0, 0))
        return b > 180 and r < 60

    def test_a_part_plays_as_it_is_cut(self):
        film(self.root, self.clips)
        code, out, err = run("desk", "clip", "demo", "--part", "one")
        self.assertEqual(code, 0, err)
        video = json.loads(out)["path"]
        info = media.probe(video)
        self.assertAlmostEqual(info["duration"], 1.8, delta=0.07)
        self.assertEqual((info["has_audio"], self.blue(video, 0.15), self.blue(video, 0.7), self.blue(video, 1.5)), (True, False, True, False))
        self.assertGreater(media.loudness(video)["lufs"], -40)
        code, out, _ = run("desk", "clip", "demo", "--part", "one", "--changes", given='[{"do": "drop-cover", "part": "one", "n": 0, "clip": "b"}]')
        self.assertFalse(self.blue(json.loads(out)["path"], 0.7))
        self.assertEqual(run("desk", "clip", "demo", "--part", "one")[1], json.dumps({"path": video}) + "\n")       # kept

    def test_the_logo_film_is_silent_and_files_can_be_played(self):
        film(self.root, self.clips, brand={"intro": {"path": str(self.clips / "b.mp4"), "in": 0, "seconds": 1}},
             parts=[{"id": "one", "intro": True}, {"id": "two", "clip": "a", "in": 0, "out": 1}])
        self.assertLess(media.loudness(desk.preview_part("demo", "one", log=lambda _: None))["lufs"], -60)
        self.assertAlmostEqual(media.probe(desk.preview_file("demo", str(self.clips / "a.mp4"), 1.0, 20))["duration"], 1.0, delta=0.07)

    def test_pictures_are_real_frames_and_kept(self):
        film(self.root, self.clips)
        self.assertEqual(run("desk", "pictures", "demo")[0], 0)
        data = desk.show("demo")
        rows = [r for p in data["parts"] for r in (p, *p["covers"])] + list(data["media"].values())
        self.assertTrue(all(r["picture"]["exact"] for r in rows))
        self.assertEqual(desk.make_pictures("demo", lambda _: None)["made"], 0)
        self.assertGreater(desk.tidy("demo"), 0)
        self.assertTrue((self.clips / "a.mp4").exists())

    def test_a_reel_is_shown_changed_and_previewed(self):
        self.sample()
        data = desk.show("demo-reel")
        self.assertEqual((data["kind"], data["problems"], [(c["clip"], round(c["start"], 2)) for c in data["parts"][0]["covers"]]), ("reel", [], [("b", 0.9)]))
        desk.save("demo-reel", [{"do": "cover", "part": "one", "n": 0, "clip": "b", "at": 0.6, "seconds": 0.8}])
        cut = json.loads((self.root / "edits" / "demo-reel" / "edit.json").read_text())["scenes"][0]["cutaways"][0]
        self.assertEqual((cut["from"], cut["to"]), (0.6, 1.4))
        self.assertAlmostEqual(media.probe(desk.preview_part("demo-reel", "one", log=lambda _: None))["duration"], 1.9, delta=0.07)


if __name__ == "__main__":
    unittest.main()
