"""Offline tests for big lettering: words land when they are said, rows are as wide as asked, nothing unsaid slips in."""
import importlib.util, json, sys, tempfile, unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "viral-property-reel" / "scripts"


@unittest.skipUnless(all(importlib.util.find_spec(m) for m in ("numpy", "cv2", "PIL")), "needs numpy, OpenCV and Pillow")
class Stacks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(SCRIPTS)); from PIL import ImageFont; from pathlib import Path as P; import PIL
        import layers; cls.font = next((f for f in ("Arial Bold", "DejaVuSans-Bold", "LiberationSans-Bold") if cls.found(layers, f)), None)

    @classmethod
    def tearDownClass(cls): sys.path.remove(str(SCRIPTS))

    @staticmethod
    def found(layers, f):
        try: layers.font_file(f); return True
        except ValueError: return False

    def setUp(self):
        if not self.font: self.skipTest("no known font")
        self.t = tempfile.TemporaryDirectory(); self.dir = Path(self.t.name); (self.dir / "a.mp4").touch()
        (self.dir / "w.json").write_text(json.dumps([["Do", 1.0, 1.2], ["you", 1.3, 1.5], ["regret", 1.6, 2.2], ["it", 2.4, 2.6]]))

    def tearDown(self): self.t.cleanup()

    def words(self, **k):
        from timeline import Timeline
        s = {"voice": "v", "until": 3, "y": .1, "w": .8, "rows": [{"text": "do you", "look": "small", "w": .3, "align": "l"}, {"text": "REGRET", "look": "alert", "w": .8, "hit": True}], **k}
        d = {"brand": dict.fromkeys(("sans", "serif"), self.font), "media": {"h": {"path": "a.mp4", "words": "w.json"}}, "voice": [{"id": "v", "clip": "h", "in": 1, "out": 3, "at": 0}], "shots": [{"id": "s", "clip": "h", "dur": 4}], "stacks": [s]}
        p = self.dir / "r.json"; p.write_text(json.dumps(d)); return Timeline(p, probe_media=False).d

    def test_each_word_lands_as_it_is_said(self):
        d = self.words(); self.assertEqual([t["text"] for t in d["text"]], ["do", "you", "REGRET"])
        self.assertAlmostEqual(d["text"][2]["at"], .52, places=2); self.assertAlmostEqual(d["sfx"][0]["at"], .57, places=2)

    def test_rows_are_as_wide_as_asked_and_stay_inside(self):
        q = self.words()["text"][2]["quad"]; self.assertAlmostEqual(q[1][0] - q[0][0], .8, delta=.03); self.assertGreaterEqual(q[0][0], .09); self.assertLessEqual(q[1][0], .91)

    def test_a_row_leaves_room_around_it_unless_told_otherwise(self):
        q = self.words(rows=[{"text": "REGRET", "look": "key", "size": 900}])["text"][0]["quad"]; self.assertAlmostEqual(q[1][0] - q[0][0], .64, delta=.03)

    def test_letters_are_flat(self):
        for t in self.words()["text"]: self.assertEqual(t["depth"], 0); self.assertEqual(t["reveal"], "soft")

    def test_words_that_are_not_said_are_refused(self):
        from timeline import ReelError
        with self.assertRaises(ReelError): self.words(rows=[{"text": "cheap", "w": .5}])
        self.assertEqual(self.words(rows=[{"text": "cheap", "w": .5, "at": 1}])["text"][0]["at"], 1)

    def test_a_turned_stack_has_a_near_and_a_far_side(self):
        q = self.words(yaw=30)["text"][2]["quad"]; self.assertGreater(abs((q[3][1] - q[0][1]) - (q[2][1] - q[1][1])), .01)

    def test_ground_and_behind(self):
        t = self.words(quad=[[.2, .5], [.8, .5], [1, .7], [0, .7]], pinned=True)["text"][2]; self.assertEqual(t["space"], "scene"); self.assertLess(t["quad"][1][0] - t["quad"][0][0], t["quad"][2][0] - t["quad"][3][0])
        self.assertTrue(self.words(behind=True, shot="s")["text"][0]["behind"])


if __name__ == "__main__": unittest.main()
