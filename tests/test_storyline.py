"""Offline tests for the viral-storyline skill. The story file is the user's; the checker must catch what makes a cut feel pointless."""
import copy, importlib.util, json, tempfile, unittest
from pathlib import Path

P = Path(__file__).resolve().parents[1] / "skills" / "viral-storyline" / "scripts" / "story.py"
spec = importlib.util.spec_from_file_location("story", P); story = importlib.util.module_from_spec(spec); spec.loader.exec_module(story)

LINES = [("hook", "hook", None, "Did you miss it"), ("where", "intro", "but", "This could be next"), ("cost", "story", "but", "Expect some dust"), ("mean", "story", "so", "It can be like that"), ("ask", "cta", "so", "Would you decide now")]


def good():
    words, beats, t = [], [], 1.0
    for i, (n, part, link, text) in enumerate(LINES):
        a = t
        for w in text.split(): words.append([w, round(t, 2), round(t + .55, 2)]); t += .6
        beats.append({"id": n, "part": part, **({"link": link} if link else {}), "say": [{"clip": "h", "in": a, "out": round(t, 2), "words": text}], "breath": 1.0, "shots": [{"face": 0, "why": "They ask us"}], "titles": []}); t += 3
    beats[2]["job"] = "cost"; beats[3]["answers"] = True
    hooks = [{"text": f"hook {i}", "type": k, "score": {}} for i, k in enumerate(("regret", "catch", "stakes", "test"))] + [{"text": LINES[0][3], "type": "regret", "used": True, "score": dict.fromkeys(story.NEED, 2)}]
    return {"viewer": "a", "question": "b", "answer": "c", "idea": "d", "media": {"h": {"path": "h.mov", "words": "w.json"}, "land": {"path": "l.mp4"}}, "hooks": hooks, "beats": beats}, words


class Storyline(unittest.TestCase):
    def setUp(self): self.t = tempfile.TemporaryDirectory(); self.dir = Path(self.t.name); self.d, self.w = good()
    def tearDown(self): self.t.cleanup()

    def load(self):
        (self.dir / "w.json").write_text(json.dumps(self.w)); (self.dir / "story.json").write_text(json.dumps(self.d)); return story.Story(self.dir / "story.json")

    def bad(self): return " | ".join(story.check(self.load(), sound=False)[0])

    def test_a_sound_story_passes(self): self.assertEqual(self.bad(), "")

    def test_changed_words_are_refused(self):
        self.d["beats"][1]["say"][0]["words"] = "This will be next"; self.assertIn("not what is said", self.bad())

    def test_no_breath_no_turn_and_moves_without_reason(self):
        for b in self.d["beats"]: b["breath"] = .05; b["shots"][0]["moves"] = [{"at": 0, "zoom": 1.4}]
        for b in self.d["beats"][1:]: b["link"] = "and"
        r = self.bad()
        for x in ("no room to feel", "real breaths", "no pause after the hook", "nothing turns", "no reason (move_why)", "at most two"):
            if x == "no room to feel": x = "leaves no room to feel"
            self.assertIn(x, r)

    def test_a_hook_the_film_does_not_prove(self):
        self.d["hooks"][-1]["score"]["true"] = 0; self.assertIn("not proved", self.bad())

    def test_times_follow_the_words_and_lips_stay_matched(self):
        self.d["beats"][1]["shots"].append({"clip": "land", "in": 2, "from": "0:next-0.1", "why": "the place"}); st = self.load(); r = story.reel(st); v = r["voice"][1]; s = r["shots"][2]
        self.assertEqual(s["clip"], "land"); self.assertAlmostEqual(s["start"], v["at"] + 1.8 - .1, places=2)
        self.assertEqual(r["shots"][1]["sync"], v["id"]); self.assertFalse(r["auto_sfx"]); self.assertFalse(any("transition" in x or "moves" in x for x in r["shots"]))
        for a, b in zip(r["shots"], r["shots"][1:]): self.assertAlmostEqual(a["end"], b["start"], places=3)
        with self.assertRaises(story.StoryError): st.at(st.beats[1], "0:castle")

    def test_misheard_names_are_put_right_everywhere(self):
        self.w[3][0] = "itt."; self.d["heard"] = {"itt": "it"}; self.assertEqual(self.bad(), "")
        story.reel(self.load()); self.assertIn("it.", [w[0] for w in json.loads((self.dir / "words/h-story.json").read_text())])

    def test_script_lists_words_sources_and_hooks(self):
        self.d["sources"] = {"Dust": "said in the clip"}; t = story.script(self.load())
        for x in ("Did you miss it", "said in the clip", "Hooks considered"): self.assertIn(x, t)


if __name__ == "__main__": unittest.main()
