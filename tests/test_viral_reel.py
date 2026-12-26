"""Offline tests for the viral-property-reel skill. Needs numpy; the drawing test also needs OpenCV, Pillow and ffmpeg."""
import importlib.util, json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "viral-property-reel" / "scripts"
have = lambda *m: all(importlib.util.find_spec(x) for x in m)


@unittest.skipUnless(have("numpy"), "needs numpy")
class Times(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(SCRIPTS))

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(str(SCRIPTS))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.dir = Path(self.tmp.name); (self.dir / "a.mp4").touch()
        (self.dir / "w.json").write_text(json.dumps([["The", 10.0, 10.2], ["forest,", 10.5, 11.0], ["the", 11.2, 11.3], ["city.", 11.4, 11.9]]))

    def tearDown(self): self.tmp.cleanup()

    def reel(self, **k):
        from timeline import Timeline
        d = {"fps": 60, "media": {"h": {"path": "a.mp4", "words": "w.json"}}, "voice": [{"id": "v1", "clip": "h", "in": 9.9, "out": 12.0, "at": 0.5}], "bpm": 120, "shots": [{"id": "s", "clip": "h", "dur": 2}], **k}
        p = self.dir / "reel.json"; p.write_text(json.dumps(d)); return Timeline(p, probe_media=False)

    def test_words_beats_and_offsets(self):
        t = self.reel()
        self.assertAlmostEqual(t.T("v1:forest"), 1.1); self.assertAlmostEqual(t.T("v1:the#2"), 1.8); self.assertAlmostEqual(t.T("v1:city.end+0.1"), 2.6)
        self.assertAlmostEqual(t.T("b3"), 1.5); self.assertAlmostEqual(t.T("bar1"), 2.0); self.assertAlmostEqual(t.T("v1:forest~"), 1.0); self.assertAlmostEqual(t.T("s.end-0.5"), 1.5)

    def test_word_never_said_is_an_error(self):
        from timeline import ReelError
        with self.assertRaisesRegex(ReelError, "not heard"): self.reel(shots=[{"clip": "h", "end": "v1:river"}])

    def test_synced_shot_shows_the_moment_being_heard(self):
        t = self.reel(shots=[{"id": "a", "clip": "h", "dur": 1.0}, {"id": "b", "clip": "h", "sync": "v1", "dur": 1.0}])
        self.assertAlmostEqual(t.shots[1]["src"][0], 10.4, 3)       # 0.5 s into a line that begins at 9.9 in the clip

    def test_music_lands_on_a_word(self):
        t = self.reel(music={"path": "x.mp3", "bpm": 120, "first_beat": 0.0, "hit": 20.0, "lands": "v1:forest"})
        self.assertAlmostEqual(t.music_shift, 18.9); self.assertAlmostEqual(t.snap(1.0), 1.1)      # 20.0 is a beat, so the word is on it

    def test_ramp_and_freeze(self):
        t = self.reel(shots=[{"id": "r", "clip": "h", "dur": 2, "speed": {"fast": 5, "slow": .5}}, {"id": "f", "clip": "h", "dur": 2, "freeze": {"at": "r.end+1", "dur": .5}}])
        import numpy as np
        r, f = (np.diff(s["src"]) * 60 for s in t.shots); self.assertGreater(r[0], 4); self.assertLess(r[60], .7); self.assertLess(f[75], .02); self.assertAlmostEqual(f[10], 1, 2)

    def test_shots_leave_no_gap(self):
        t = self.reel(shots=[{"id": "a", "clip": "h", "dur": 1.013}, {"id": "b", "clip": "h", "start": 1.2, "dur": 1}, {"id": "c", "clip": "h", "dur": .77}])
        self.assertTrue(all(a["n1"] == b["n0"] for a, b in zip(t.shots, t.shots[1:])))

    def test_transition_starts_and_settles(self):
        from camera import Camera
        t = self.reel(shots=[{"id": "a", "clip": "h", "dur": 2}, {"id": "b", "clip": "h", "dur": 2, "transition": "push"}]); a, b = Camera(t, 0), Camera(t, 1)
        z = lambda c, u: 2.718281828 ** c.state(u)[0]
        self.assertGreater(z(a, 1.999), 2.0); self.assertLess(z(b, 2.0), .55); self.assertAlmostEqual(z(b, 2.7), 1.02, 1); self.assertGreater(a.flash(1.999), .5); self.assertLess(b.flash(3), .01)

    @unittest.skipUnless(have("cv2", "PIL", "soundfile") and shutil.which("ffmpeg"), "needs OpenCV, Pillow, soundfile and ffmpeg")
    def test_colours_survive_an_odd_crop(self):
        """Hardware decoding swaps red and blue when a crop starts on an odd pixel."""
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=0xC83214:s=1920x1080:r=30:d=1", "-pix_fmt", "yuv420p", "-c:v", "libx264", str(self.dir / "a.mp4")], check=True)
        from timeline import Timeline
        from engine import Shot
        (self.dir / "reel.json").write_text(json.dumps({"media": {"h": {"path": "a.mp4"}}, "shots": [{"clip": "h", "dur": .5, "focus": [f, .5]} for f in (.5, .5273)]}))
        t = Timeline(self.dir / "reel.json")
        for i in (0, 1):
            s = Shot(t, i, .25); b, g, r = s.frame(t.shots[i]["n0"] + 20).mean((0, 1)); s.close(); self.assertGreater(r, 180); self.assertLess(b, 45)

    @unittest.skipUnless(have("cv2", "PIL", "soundfile") and shutil.which("ffmpeg"), "needs OpenCV, Pillow, soundfile and ffmpeg")
    def test_renders_from_a_bare_name_and_verify_spots_an_old_file(self):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=2", "-pix_fmt", "yuv420p", "-c:v", "libx264", str(self.dir / "a.mp4")], check=True)
        f = self.dir / "reel.json"; f.write_text(json.dumps({"canvas": [270, 480], "media": {"h": {"path": "a.mp4"}}, "shots": [{"id": "a", "clip": "h", "dur": .5}, {"id": "b", "clip": "h", "dur": .5, "transition": "push"}]}))
        run = lambda *a: subprocess.run([sys.executable, str(SCRIPTS / "reel.py"), *a], cwd=self.dir, capture_output=True, text=True)
        r = run("render", "reel.json", "--draft", "--jobs", "2"); self.assertEqual(r.returncode, 0, r.stderr); self.assertIn("ok     made from", run("verify", "reel.json", "--draft").stdout)
        f.write_text(f.read_text().replace('"push"', '"pull"')); r = run("verify", "reel.json", "--draft"); self.assertIn("CHECK  made from", r.stdout); self.assertEqual(r.returncode, 1)


if __name__ == "__main__": unittest.main()
