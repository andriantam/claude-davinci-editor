"""Offline tests for tagging footage. The picture and sound helper is replaced, except in the last test, which needs a Mac."""

import contextlib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from resolve_tools import cache, cli, edit, footage, media, sense, tags  # noqa: E402
from tests.test_offline import TempCacheCase  # noqa: E402
from tests.test_standalone import CAN_RENDER  # noqa: E402

QUIET = dict(log=lambda *_: None)


def clip(key, see=None, near=None, read=(), heard=(), looked=None, hear=None, folder="Day 1", seconds=6.0):
    moments = [{"at": 1.0 + 2 * i, "see": s, "near": near or {}, "read": list(read), "people": 0, "face": 0, "beauty": 0.1} for i, s in enumerate(see or [{}, {}, {}])]
    return {"key": key, "path": f"/x/shoot/{folder}/{key}.mp4", "seconds": seconds, "heard": list(heard), "looked": looked, "tagged": {"moments": moments, "hear": hear or {}}}


class FindTests(unittest.TestCase):
    def shoot(self):
        return {"name": "Trip", "clips": [
            clip("a1", [{"bus": 0.9, "road": 0.8}, {"bus": 0.7}, {"road": 0.9}]),
            clip("a2", [{"road": 0.9}] * 3, near={"bus": 0.6}),
            clip("a3", [{"road": 0.9}] * 3, folder="Night market"),
            clip("a4", read=["BUS STOP"], heard=[["We", 0.1, 0.3], ["took", 0.3, 0.6], ["two", 0.6, 0.8], ["buses", 0.8, 1.2], ["there.", 1.2, 1.5]])]}

    def test_words_for_the_same_thing_meet(self):
        self.assertEqual({tags.root(w) for w in ("bus", "buses", "coach", "coaches", "minibus")}, {"bus"})
        self.assertEqual((tags.root("beaches"), tags.root("glass"), tags.root("cities"), tags.root("houses")), ("beach", "glass", "city", "house"))
        self.assertEqual(tags.topic("train_real"), {"train"})

    def test_a_bus_is_found_with_its_seconds_and_how_sure(self):
        found = tags.find(self.shoot(), ["bus"])
        self.assertEqual([(h["key"], h["level"]) for h in found["shown"]], [("a1", "likely"), ("a4", "likely"), ("a2", "maybe")])
        self.assertEqual((found["shown"][0]["from"], found["shown"][0]["to"]), (0.0, 4.0))
        self.assertEqual([(s["key"], s["at"]) for s in found["said"]], [("a4", 0.8)])

    def test_two_words_must_both_be_there(self):
        self.assertEqual([h["key"] for h in tags.find(self.shoot(), ["night market"])["shown"]], [])      # a folder gives single words
        data = self.shoot()
        data["clips"][2]["looked"] = [{"from": 0, "to": 3, "tags": ["night market"]}]
        self.assertEqual([(h["key"], h["level"], h["to"]) for h in tags.find(data, ["night market"])["shown"]], [("a3", "seen", 3.0)])

    def test_what_someone_saw_wins_over_the_computer(self):
        data = self.shoot()
        data["clips"][0]["looked"] = [{"not": ["bus"]}]
        data["clips"][1]["looked"] = [{"from": 2, "to": 4, "tags": ["bus"], "note": "red one"}]
        shown = tags.find(data, ["bus"])["shown"]
        self.assertNotIn("a1", [h["key"] for h in shown])
        self.assertEqual((shown[0]["key"], shown[0]["level"], shown[0]["why"]), ("a2", "seen", "red one"))

    def test_a_line_gets_its_pictures_and_what_is_missing(self):
        with mock.patch.object(sense, "vocabulary", return_value=frozenset({"bus", "road", "elephant", "train_real"})):
            found = tags.for_line(self.shoot(), "The bus goes past an elephant on the road")
        self.assertEqual(found["use"][0]["key"], "a1")
        self.assertEqual([h["key"] for h in found["look"]], ["a2"] if "a2" not in {h["key"] for h in found["use"]} else [])
        self.assertEqual(found["none"], ["elephant"])

    def test_a_doubtful_picture_is_never_chosen_by_itself(self):
        data = {"name": "T", "clips": [clip("b1", near={"bus": 0.9})]}
        with mock.patch.object(sense, "vocabulary", return_value=frozenset({"bus"})):
            found = footage.match(data, ["Take the bus"])[0]
        self.assertEqual((found["cutaways"], [h["key"] for h in found["pictures"]["look"]], found["pictures"]["none"]), ([], ["b1"], []))
        self.assertIn("look first: b1", footage.report([found], data))

    def test_a_stretch_where_someone_talks_is_not_a_cutaway(self):
        words = [[w, 0.2 * i, 0.2 * i + 0.1] for i, w in enumerate("I am talking to you for a while here".split())]
        data = {"name": "T", "clips": [clip("c1", [{"bus": 0.9}, {}, {"bus": 0.8}], heard=words)]}
        self.assertEqual([(h["from"], h["to"]) for h in tags.for_line(data, "the bus")["use"]], [(4.0, 6.0)])


class LookedTests(TempCacheCase):
    def setUp(self):
        super().setUp()
        cache.write_json(footage.index_folder("Trip") / "footage.json", {"kind": "footage", "name": "Trip", "clips": [
            {"key": "a1", "path": "/x/a1.mp4", "bytes": 1, "changed": 1, "seconds": 5.0, "hdr": None, "sound": False, "said": "", "words": None}]})

    def test_added_tags_are_kept_checked_and_listed(self):
        given = self.root / "t.json"
        given.write_text(json.dumps({"a1": [{"from": 0, "to": 2, "tags": ["bus"], "shot": "wide"}]}))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["footage", "tag", "Trip", "--looked", str(given)]), 0)
            self.assertEqual(cli.main(["footage", "tag", "Trip", "--looked", str(given)]), 0)
            self.assertEqual(cli.main(["footage", "find", "Trip", "coach", "--no-sheet"]), 0)
        self.assertIn("seen    a1  0-2s", out.getvalue())
        self.assertIn("0 added", out.getvalue())
        self.assertIn("| bus | 1 | a1* 0-2s |", (footage.index_folder("Trip") / "tags.md").read_text())

    def test_wrong_tags_change_nothing(self):
        for wrong in ({"zz": [{"tags": ["bus"]}]}, {"a1": [{"from": 3, "to": 99, "tags": ["bus"]}]}, {"a1": [{"tags": "bus"}]}, ["a1"]):
            with self.assertRaises(edit.EditError):
                tags.add_looked("Trip", wrong)
        self.assertFalse((footage.index_folder("Trip") / "looked.json").exists())


@unittest.skipUnless(CAN_RENDER, "needs ffmpeg and Pillow")
class TagTests(TempCacheCase):
    def setUp(self):
        super().setUp()
        self.clips = self.root.parent / "clips"
        self.clips.mkdir()
        for name in ("a", "b"):
            media.ffmpeg("-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:d=4:r=10", "-pix_fmt", "yuv420p", self.clips / f"{name}.mp4")
        footage.scan([str(self.clips)], "Trip", speech=False, **QUIET)

    def test_every_clip_is_looked_at_once(self):
        see = lambda pictures: [{"labels": {"bus": 0.8}, "parts": {}, "faces": [], "people": [], "text": [], "beauty": 0.2} for _ in pictures]      # noqa: E731
        with mock.patch.object(sense, "ready", return_value=True), mock.patch.object(sense, "look", side_effect=see) as look:
            self.assertEqual(tags.tag("Trip", **QUIET)["new"], 2)
            self.assertEqual(sum(len(c.args[0]) for c in look.call_args_list), 4)          # two looks at each four-second clip
            self.assertEqual(tags.tag("Trip", **QUIET)["new"], 0)
        found = tags.find(footage.load("Trip"), ["bus"])["shown"]
        self.assertEqual([(h["key"], h["from"], h["to"]) for h in found], [("a", 0.0, 4.0), ("b", 0.0, 4.0)])
        self.assertEqual(len(tags.picture_sheet(footage.load("Trip"), found, self.root / "find.jpg")), 1)

    def test_without_the_helper_it_says_what_to_do(self):
        with mock.patch.object(sense, "ready", return_value=False), self.assertRaises(media.MediaError) as caught:
            tags.tag("Trip", **QUIET)
        self.assertIn("--looked", str(caught.exception))

    @unittest.skipUnless(sys.platform == "darwin" and subprocess.run(["which", "swiftc"], capture_output=True).returncode == 0, "needs a Mac with swiftc")
    def test_the_helper_answers_for_every_picture(self):
        picture = media.grab_frame(self.clips / "a.mp4", 1, self.root / "p.jpg")
        seen = sense.look([picture, self.root / "missing.jpg", picture])
        self.assertEqual((len(seen), "labels" in seen[0], "error" in seen[1], seen[0]), (3, True, True, seen[2]))
        self.assertIn("bus", sense.vocabulary())


if __name__ == "__main__":
    unittest.main()
