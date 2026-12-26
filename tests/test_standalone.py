"""Offline tests for studying and editing outside Resolve. No network, no Resolve.

Tests that make a small video are skipped when ffmpeg or Pillow is missing.
"""

import contextlib
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from resolve_tools import build, cache, cli, color, edit, footage, media, mics, review, study  # noqa: E402
from tests.test_offline import TempCacheCase  # noqa: E402

HAS_NUMPY = importlib.util.find_spec("numpy") is not None
CAN_RENDER = bool(shutil.which("ffmpeg")) and importlib.util.find_spec("PIL") is not None
WORDS = [["Only", 0.2, 0.4], ["1", 0.5, 0.7], [",109", 0.7, 1.1], ["homes,", 1.2, 1.5], ["left.", 1.6, 1.9]]


class ColourTests(unittest.TestCase):
    def test_white_lands_on_the_broadcast_reference(self):
        for channel in color.sdr_to_hlg((1, 1, 1)):
            self.assertAlmostEqual(channel, 0.75, places=2)

    def test_hlg_curves_undo_each_other(self):
        for level in (0.05, 0.3, 0.5, 0.75, 1.0):
            back = color.nits_to_hlg(color.hlg_to_nits((level, level * 0.8, level * 0.5)))
            for a, b in zip(back, (level, level * 0.8, level * 0.5)):
                self.assertAlmostEqual(a, b, places=4)

    def test_grey_stays_grey_and_order_is_kept(self):
        last = -1.0
        for step in range(11):
            r, g, b = color.hlg_to_sdr((step / 10,) * 3)
            self.assertAlmostEqual(r, g, places=3)
            self.assertAlmostEqual(g, b, places=3)
            self.assertGreater(r, last)
            last = r
        self.assertAlmostEqual(last, 1.0, places=2)

    def test_pq_reference(self):
        self.assertAlmostEqual(color.pq_to_nits(0.5081), 100, delta=1)
        self.assertAlmostEqual(color.pq_to_nits(1.0), 10000, delta=1)


class GradeTests(unittest.TestCase):
    def test_no_settings_changes_nothing(self):
        for signal in ((0.2, 0.3, 0.4), (0.75, 0.75, 0.75), (0.9, 0.6, 0.3)):
            for a, b in zip(color.grade_hlg(signal, {}), signal):
                self.assertAlmostEqual(a, b, places=4)

    def test_white_balance_makes_the_measured_white_neutral(self):
        white = [1.1, 1.0, 0.8]
        got = color.grade_light(tuple(white), {"white": white, "correct": 1.0}, color.LUMA_2020, 4.9)
        self.assertAlmostEqual(max(got), min(got), places=4)
        self.assertAlmostEqual(color._luma(got), color._luma(tuple(white)), places=4)

    def test_brightness_order_survives_a_strong_grade(self):
        for exposure in (-1, 0, 1):
            for contrast in (0.7, 1, 1.3):
                look = {"exposure": exposure, "contrast": contrast, "saturation": 1.2}
                for grade in (color.grade_hlg, color.grade_sdr):
                    levels = [round(grade((i / 100,) * 3, look)[1], 6) for i in range(101)]
                    self.assertEqual(levels, sorted(levels), look)
                    self.assertLessEqual(levels[-1], 1.0)

    def test_nearest_grade_wins_and_gets_its_own_name(self):
        plain, graded = color.chain("HDR HLG", True, {}), color.chain("HDR HLG", True, {"contrast": 1.1})
        self.assertIsNone(plain)
        self.assertNotEqual(graded[0], color.chain("HDR HLG", True, {"contrast": 1.2})[0])


class SpeechMatchTests(unittest.TestCase):
    def test_split_number_is_joined(self):
        times = edit.spoken_times(["1,109", "homes"], WORDS, 0, 2)
        self.assertEqual(times, [(0.5, 1.1), (1.2, 1.5)])

    def test_unheard_word_is_reported_as_missing(self):
        self.assertEqual(edit.spoken_times(["Just", "left"], WORDS, 0, 2), [None, (1.6, 1.9)])

    def test_gaps_never_run_backwards(self):
        filled = edit._fill_gaps([None, (1.0, 1.2), None, None, (1.1, 1.3)], 0.5, 2.0)
        starts = [a for a, _ in filled]
        self.assertEqual(starts, sorted(starts))


class StudyTests(unittest.TestCase):
    def test_flashes_are_not_shots(self):
        shots = study.shots_from_cuts([2.0, 2.05, 5.0, 9.97], 10.0)
        self.assertEqual([s["start"] for s in shots], [0.0, 2.0, 5.0])
        self.assertEqual(study.pace(shots, 10.0)["cuts_in_first_3s"], 1)

    def test_words_go_to_the_shot_they_are_said_in(self):
        shots = study.shots_from_cuts([1.15], 2.0)
        study.attach_speech(shots, WORDS)
        self.assertEqual([s["said"] for s in shots], ["Only 1 ,109", "homes, left."])

    def test_only_web_links_are_links(self):
        self.assertTrue(study.is_link("https://example.com/v"))
        self.assertFalse(study.is_link("file:///etc/passwd"))
        self.assertFalse(study.is_link("/Users/me/clip.mp4"))


@unittest.skipUnless(HAS_NUMPY, "needs numpy")
class MicTests(unittest.TestCase):
    """Two microphones in one stereo track: who speaks where decides what both sides should play."""

    def sound(self, *parts):
        """Each part is (seconds, left level, right level). The two people have different voices."""
        import numpy as np
        rng, out = np.random.default_rng(1), []
        for seconds, left, right in parts:
            count = int(seconds * mics.RATE)
            swell = 0.6 + 0.4 * np.sin(np.arange(count) / mics.RATE * 2 * np.pi * 3)      # speech rises and falls
            out.append(np.stack([rng.normal(size=count) * swell * 10 ** (left / 20), rng.normal(size=count) * swell * 10 ** (right / 20)], axis=1))
        return np.concatenate(out).astype("f4")

    def test_one_speaker_is_sent_to_both_sides(self):
        for left, right, play in ((-30, -50, "left"), (-52, -31, "right")):
            found = mics.judge(self.sound((4, left, right), (1, -75, -74), (3, left, right)))
            self.assertEqual((found["case"], found["play"]), ("two-mics", play))

    def test_a_second_person_is_reported_but_only_one_microphone_plays(self):
        found = mics.judge(self.sound((6, -30, -50), (2, -51, -33), (4, -30, -50)))
        self.assertEqual((found["case"], found["play"]), ("two-voices", "left"))
        self.assertIn("second person on the right, clear for 2.0 s, is left out", found["why"])

    def test_a_presenter_keeps_the_same_side_in_every_take(self):
        def takes(**cases):
            return {k: {"case": case, "play": play, "left_db": -38.0, "right_db": level, "why": ""} for k, (case, play, level) in cases.items()}
        found = takes(a=("one-side", "left", -60.0), b=("two-mics", "left", -50.0), loud=("two-voices", "right", -27.0))
        notes = mics.settle(found)                             # the other host chats louder than the presenter speaks
        self.assertEqual([f["play"] for f in found.values()], ["left"] * 3)
        self.assertEqual(len(notes), 1)
        self.assertIn("loud: the right is louder", notes[0])
        found = takes(a=("one-side", "left", -60.0), b=("one-side", "left", -60.0), c=("two-mics", "right", -30.0), d=("two-voices", "right", -30.0))
        notes = mics.settle(found)                             # the clear takes disagree: maybe someone else is on screen
        self.assertEqual([f["play"] for f in found.values()], ["left", "left", "right", "right"])
        self.assertRegex(notes[0], "on the right in c, .*who is on screen")
        mics.settle(found, "left")                             # the presenter's side is known
        self.assertEqual({f["play"] for f in found.values()}, {"left"})
        dead = takes(a=("one-side", "right", -30.0))
        dead["a"]["left_db"] = -90.0
        self.assertIn("nothing on the left", mics.settle(dead, "left")[0])
        self.assertEqual(dead["a"]["play"], "right")           # never a silent presenter

    def test_a_cough_or_faint_voice_on_the_other_side_is_not_a_second_person(self):
        self.assertEqual(mics.judge(self.sound((6, -30, -50), (0.3, -55, -32), (4, -30, -50)))["play"], "left")
        self.assertEqual(mics.judge(self.sound((6, -30, -52), (2, -62, -50), (4, -30, -52)))["play"], "left")

    def test_a_second_person_with_short_pauses_still_counts(self):
        words = [part for _ in range(4) for part in ((0.5, -52, -33), (0.2, -70, -70))]
        self.assertEqual(mics.judge(self.sound((6, -30, -50), *words, (4, -30, -50)))["case"], "two-voices")

    def test_only_the_part_used_decides(self):
        sound = self.sound((4, -30, -50), (3, -51, -32))
        self.assertEqual(mics.judge(sound)["case"], "two-voices")
        self.assertEqual(mics.judge(sound[:4 * mics.RATE])["play"], "left")
        self.assertEqual(mics.judge(sound[4 * mics.RATE:])["play"], "right")

    def test_ordinary_stereo_silence_and_a_dead_side(self):
        voice = self.sound((4, -30, -30))
        voice[:, 1] = voice[:, 0] * 0.95
        self.assertEqual((mics.judge(voice)["case"], mics.judge(voice)["play"]), ("same", "left"))
        self.assertEqual(mics.judge(self.sound((4, -70, -71)))["case"], "quiet")
        dead = self.sound((4, -28, -30))
        dead[:, 1] = 0
        self.assertEqual((mics.judge(dead)["case"], mics.judge(dead)["play"]), ("one-side", "left"))

    def test_resolve_gets_one_microphone_on_both_sides_and_is_checked(self):
        item = mock.Mock()
        item.SetSourceAudioChannelMapping.side_effect = lambda text: setattr(item, "now", text) or True
        item.GetSourceAudioChannelMapping.side_effect = lambda: item.now
        mics.assign(item, "right")
        self.assertEqual(mics.channels_of(item), [2, 2])
        asked = [c for c in item.mock_calls if "Set" in c[0]]  # off and on afterwards, or Resolve goes on playing both
        self.assertEqual([(c[0], c.args[0]) for c in asked[1:]], [("SetClipEnabled", False), ("SetClipEnabled", True)])
        item.reset_mock()
        item.GetClipEnabled.return_value = False               # a clip that is off stays off
        mics.assign(item, "right")
        self.assertEqual([c.args[0] for c in item.SetClipEnabled.mock_calls], [True, False])
        item.SetClipEnabled.return_value = False
        with self.assertRaises(media.MediaError):
            mics.assign(item, "right")
        item.SetSourceAudioChannelMapping.reset_mock()
        mics.assign(item, "both")                              # left alone, not rewritten
        item.SetSourceAudioChannelMapping.assert_not_called()
        item.GetSourceAudioChannelMapping.side_effect = lambda: mics.mapping("both")
        with self.assertRaises(media.MediaError):
            mics.assign(item, "left")

    def test_a_finished_film_shows_which_microphone_is_really_heard(self):
        import numpy as np
        slack = int(mics.RATE * mics.SLACK)
        clip = self.sound((9, -30, -50), (3, -60, -33), (5, -32, -52))
        used, music = clip[slack:-slack], self.sound((17, -45, -45))[::-1][slack:-slack]
        late = np.concatenate([np.zeros((400, 2), "f4"), used])[:len(used)]                       # a frame late
        left, right = late[:, :1], late[:, 1:]
        for heard, play in ((np.hstack([left, left]), "left"), (np.hstack([right, right]), "right"), (late, "both"), (np.hstack([left + right] * 2), "both")):
            self.assertEqual(mics.compare(heard * 8 + music, clip)["play"], play)                 # louder, with another sound under it
        self.assertEqual(mics.compare(music, clip)["play"], "unknown")
        hum = np.ones(24) / 24                                  # as low as a voice
        clip = np.stack([np.convolve(clip[:, side], hum, "same") for side in (0, 1)], axis=1)
        used = clip[slack:-slack]
        fast = np.stack([np.interp(np.arange(len(used)) * 1.001, np.arange(len(used)), used[:, side]) for side in (0, 1)], axis=1)
        self.assertEqual(mics.compare(fast[:, [0, 0]], clip)["play"], "left")                     # 29.97 pictures a second played at 30
        self.assertEqual(mics.compare(fast, clip)["play"], "both")


class FakePool:
    """Just enough of Resolve to check what the builder asks for."""

    def __init__(self, refuse=False):
        self.refuse, self.calls, self.items, self.tracks = refuse, [], {}, {"video": 1, "audio": 1}
        self.clips, self.saved = [], False

    # project and project manager
    def GetProjectManager(self): return self
    def GetCurrentProject(self): return self
    def GetName(self): return "Demo"
    def GetTimelineCount(self): return 0
    def GetMediaPool(self): return self
    def SetCurrentTimeline(self, _): return True
    def RefreshLUTList(self): return True
    def SaveProject(self): self.saved = True

    # media pool and folder
    def GetRootFolder(self): return self
    def GetClipList(self): return self.clips
    def GetSubFolderList(self): return []
    def SetCurrentFolder(self, _): return True
    def AddSubFolder(self, *_): return self
    def CreateEmptyTimeline(self, _): return None if self.refuse else self

    def ImportMedia(self, paths):
        for path in paths:
            clip = mock.Mock()
            clip.GetClipProperty = lambda key, path=path: {"File Path": path, "FPS": 30}.get(key)
            clip.GetName = lambda path=path: Path(path).name
            clip.path = path
            self.clips.append(clip)

    def AppendToTimeline(self, asked):
        self.calls += asked
        a = asked[0]
        item, frames = mock.Mock(), a["endFrame"] - a["startFrame"] + 1
        item.GetStart.return_value, item.GetDuration.return_value = a["recordFrame"], frames
        kind = "video" if a["mediaType"] == 1 else "audio"
        self.items.setdefault((kind, a["trackIndex"]), []).append(item)

    # timeline
    def SetSetting(self, *_): return True
    def GetStartFrame(self): return 108000
    def GetTrackCount(self, kind): return self.tracks[kind]
    def AddTrack(self, kind, *_): self.tracks[kind] += 1
    def GetItemListInTrack(self, kind, track): return self.items.get((kind, track), [])


class ScriptTests(unittest.TestCase):
    HEARD = [["Hello.", 0.0, 0.4], ["Welcome", 1.0, 1.3], ["to", 1.3, 1.4], ["Noth", 1.4, 1.6], ["wood", 1.6, 1.9], ["Hill.", 1.9, 2.3],
             ["Only", 3.0, 3.2], ["1", 3.3, 3.5], [",109", 3.5, 3.9], ["homes", 4.0, 4.3], ["left.", 4.3, 4.6]]

    def test_headings_and_bullets_are_not_lines(self):
        text = "HOOK 1\nStill waiting?\n\nUSP\n  \u2022\tOnly 440 homes.\n2. Call now\n# Notes\nCTA:\n"
        self.assertEqual(footage.script_lines(text), ["Still waiting?", "Only 440 homes.", "Call now"])

    def test_misheard_names_take_the_scripts_spelling(self):
        take = footage.align("Welcome to Northwood Hill", self.HEARD)
        self.assertEqual((take.words, take.start, take.end), (["Welcome", "to", "Northwood", "Hill"], 1.0, 2.3))

    def test_numbers_match_however_they_were_split(self):
        take = footage.align("Only 1,109 homes left.", self.HEARD)
        self.assertEqual((take.cover, take.start, take.end, take.words[1]), (1.0, 3.0, 4.6, "1,109"))
        self.assertEqual(footage.spoken([["2", 0, 1], ["-4", 1, 2], ["rooms", 2, 3]])[0], ["2-4", "rooms"])
        self.assertLess(footage.align("Only 2,500 homes left.", self.HEARD).cover, 1)

    def test_a_different_wording_is_shown_as_it_was_said(self):
        take = footage.align("Welcome to lovely Northwood Hill", self.HEARD)
        self.assertEqual((take.extra, "lovely" in take.words), (["lovely"], False))

    def test_best_take_wins_and_unsaid_lines_are_reported(self):
        clip = lambda key, heard: {"key": key, "path": f"/x/{key}.mp4", "heard": heard}      # noqa: E731
        data = {"clips": [clip("a", self.HEARD[1:3]), clip("b", self.HEARD), clip("hill_lake", [])]}
        good, none = footage.match(data, ["Welcome to Northwood Hill", "Parking is free all day"])
        self.assertEqual((good["takes"][0].clip, good["cutaways"], none["takes"]), ("b", ["hill_lake"], []))
        self.assertIn("NOT SAID", footage.report([none], data))
        with self.assertRaises(edit.EditError):
            footage.match(data, ["Welcome to Northwood Hill"], {1: "hill_lake"})

    def test_chinese_lines_match_and_stay_together(self):
        heard = [[c, i * 0.2, i * 0.2 + 0.18] for i, c in enumerate("\u5927\u5bb6\u597d\u8fd9\u91cc\u662f\u65b0\u7684\u57ce\u5e02")] + [["1109", 2.0, 2.6]]
        self.assertEqual(footage.script_lines("\u5f00\u573a\uff1a\n\u65b0\u7684\u57ce\u5e02\u3002"), ["\u65b0\u7684\u57ce\u5e02\u3002"])
        take = footage.align("\u8fd9\u91cc\u662f\u65b0\u7684\u57ce\u5e02\u3002", heard)
        self.assertEqual((take.cover, round(take.start, 1)), (1.0, 0.6))
        made = footage.captions({"id": "s"}, take.words + ["1109"], take.times + [(2.0, 2.6)])
        self.assertEqual([t["lines"][0]["text"] for t in made], ["\u8fd9\u91cc\u662f\u65b0\u7684\u57ce\u5e02", "1109"])

    def test_captions_keep_names_whole_and_numbers_large(self):
        words = "We are at the start of Northwood Hill, only 1,109 homes left".split()
        made = footage.captions({"id": "s"}, words, [(i * 0.4, i * 0.4 + 0.35) for i in range(len(words))])
        lines = [(line["style"], line["text"]) for title in made for line in title["lines"]]
        self.assertIn(("main", "Northwood Hill"), lines)
        self.assertIn(("number", "1,109"), lines)
        self.assertEqual(" ".join(text for _, text in lines).lower().split(), [w.strip(",").lower() for w in words])
        self.assertTrue(all(len(line["times"]) == len(line["text"].split()) for title in made for line in title["lines"]))


@unittest.skipUnless(CAN_RENDER, "needs ffmpeg and Pillow")
class RenderedCase(TempCacheCase):
    """Shares two tiny clips between tests: 2 s of picture with a tone, and 2 s of another picture."""

    @classmethod
    def setUpClass(cls):
        cls._clips = tempfile.TemporaryDirectory()
        cls.clips = Path(cls._clips.name).resolve()
        for name, picture in (("a", "testsrc=s=320x180:r=30"), ("b", "color=c=blue:s=320x180:r=30")):
            media.ffmpeg("-v", "error", "-f", "lavfi", "-i", picture, "-f", "lavfi", "-i", "sine=f=300:r=48000",
                         "-t", 2, "-pix_fmt", "yuv420p", cls.clips / f"{name}.mp4")

    @classmethod
    def tearDownClass(cls):
        cls._clips.cleanup()

    def sample(self, **extra):
        path = edit.create("Demo Reel")
        data = json.loads(path.read_text())
        (path.parent / "said.json").write_text(json.dumps(WORDS))
        data.update(grade={}, stabilize=0)               # plain, unless a test asks for more
        data.update(canvas=[180, 320], media={"a": {"path": str(self.clips / "a.mp4"), "words": "said.json"},
                                              "b": {"path": str(self.clips / "b.mp4")}},
                    scenes=[{"id": "one", "clip": "a", "in": 0.1, "out": 2.0, "cutaways": [{"clip": "b", "from": 1.0, "to": 1.5}]}],
                    text=[{"scene": "one", "lines": [{"style": "label", "text": "ONLY"}, {"style": "number", "text": "1,109"}]}],
                    end_card={"clip": "b", "seconds": 0.5, "lines": [{"text": "Call", "size": 200, "y": 0.5}]}, **extra)
        path.write_text(json.dumps(data))
        return data


class EditTests(RenderedCase):
    def test_words_and_cutaways_land_on_the_right_frames(self):
        self.sample()
        placed = edit.plan(edit.load("Demo Reel"))
        self.assertEqual((placed.total, placed.end_card_at), (72, 57))
        self.assertEqual([(p.clip, p.start, p.frames) for p in placed.pieces], [("a", 0, 27), ("b", 27, 15), ("a", 42, 15), ("b", 57, 15)])
        only, number = placed.titles[0].words
        self.assertEqual((only.frame, only.count), (2, 0))
        self.assertEqual(number.frame, 11)
        self.assertGreater(number.count, 0)

    def test_trimming_a_scene_keeps_text_on_the_word(self):
        data = self.sample()
        data["scenes"][0]["in"] = 0.4
        edit.edit_path("Demo Reel").write_text(json.dumps(data))
        self.assertEqual(edit.plan(edit.load("Demo Reel")).titles[0].words[1].frame, 2)

    def test_every_mistake_is_listed_at_once(self):
        data = self.sample()
        data["scenes"][0]["out"] = 9
        data["text"].append({"scene": "nowhere", "text": "x"})
        data["text"].append({"scene": "one", "style": "missing", "text": "x"})
        edit.edit_path("Demo Reel").write_text(json.dumps(data))
        with self.assertRaises(edit.EditError) as caught:
            edit.plan(edit.load("Demo Reel"))
        for part in ("needs 'a' up to", "unknown scene 'nowhere'", "unknown style 'missing'"):
            self.assertIn(part, str(caught.exception))

    def test_title_across_a_cut_uses_each_clips_own_clock(self):
        data = self.sample()
        data["scenes"] = [{"id": "one", "clip": "a", "in": 0.1, "out": 1.1}, {"id": "two", "clip": "a", "in": 1.5, "out": 2.0}]
        data["text"] = [{"scene": "one", "to_scene": "two", "lines": [{"text": "A Town Masterplan", "times": [0.5, 0.7, 1.6]}]}]
        path = edit.edit_path("Demo Reel")
        path.write_text(json.dumps(data))
        placed = edit.plan(edit.load("Demo Reel"))
        self.assertEqual([w.frame for w in placed.titles[0].words], [11, 17, 32])     # 1.6 is 0.1 s into the second scene
        self.assertEqual(placed.warnings, [])
        data["text"][0]["to"], data["text"][0]["lines"][0]["times"][2] = 1.55, 1.9
        path.write_text(json.dumps(data))
        self.assertIn("will not be seen", " ".join(edit.plan(edit.load("Demo Reel")).warnings))

    def test_scene_grade_overrides_clip_and_edit(self):
        data = self.sample(grade={"contrast": 1.1, "saturation": 1.1})
        data["media"]["a"]["grade"] = {"contrast": 1.2}
        data["scenes"][0]["grade"] = {"exposure": 0.3}
        edit.edit_path("Demo Reel").write_text(json.dumps(data))
        pieces = edit.plan(edit.load("Demo Reel")).pieces
        self.assertEqual(pieces[0].grade, {"contrast": 1.2, "saturation": 1.1, "exposure": 0.3})
        self.assertEqual(pieces[1].grade, {"contrast": 1.1, "saturation": 1.1})
        data["stabilize"], data["scenes"][0]["stabilize"] = 0.8, 0
        edit.edit_path("Demo Reel").write_text(json.dumps(data))
        self.assertEqual([p.stabilize for p in edit.plan(edit.load("Demo Reel")).pieces[:2]], [0.0, 0.8])
        data["grade"]["warmth"] = 1
        edit.edit_path("Demo Reel").write_text(json.dumps(data))
        with self.assertRaisesRegex(edit.EditError, "unknown grade setting warmth"):
            edit.plan(edit.load("Demo Reel"))

    def test_music_is_pointed_out_until_it_is_asked_for(self):
        self.sample()
        self.assertFalse(any("music" in w for w in edit.plan(edit.load("Demo Reel")).warnings))
        data = {**edit.load("Demo Reel"), "audio": {"music": {"path": str(self.clips / "a.mp4")}}}
        self.assertTrue(any("asked for music" in w for w in edit.plan(data).warnings))

    def test_new_edit_never_overwrites(self):
        self.sample()
        with self.assertRaises(edit.EditError):
            edit.create("Demo Reel")

    def test_clear_removes_a_study_but_never_an_edit(self):
        self.sample()
        cache.write_json(study.study_folder("Ref") / "study.json", {})
        cache.clear("study:Ref")
        self.assertFalse(study.study_folder("Ref").exists())
        with self.assertRaises(FileNotFoundError):
            cache.clear("Demo Reel")
        self.assertTrue(edit.edit_path("Demo Reel").exists())


class RenderTests(RenderedCase):
    def test_sdr_render_has_the_planned_length_and_no_hdr(self):
        from resolve_tools import render
        self.sample()
        done = render.render(edit.load("Demo Reel"), log=lambda *_: None)
        self.assertEqual([p.name for p in done["files"]], ["Demo Reel.mp4"])
        info = media.probe(done["files"][0])
        self.assertEqual((info["width"], info["height"], info["hdr"]), (180, 320, None))
        self.assertAlmostEqual(info["duration"], 2.4, delta=0.1)
        self.assertTrue(done["sheets"][0].is_file())

    def test_hdr_render_is_one_hlg_file_and_a_copy_only_when_asked(self):
        from resolve_tools import render
        self.sample(color="hdr")
        done = render.render(edit.load("Demo Reel"), sdr_copy=True, log=lambda *_: None)
        self.assertEqual([p.name for p in done["files"]], ["Demo Reel HLG.mp4", "Demo Reel SDR.mp4"])
        self.assertEqual([media.probe(p)["hdr"] for p in done["files"]], ["HDR HLG", None])
        tag = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_tag_string,pix_fmt",
                              "-of", "csv=p=0", str(done["files"][0])], capture_output=True, text=True).stdout.strip()
        self.assertEqual(tag, "hvc1,yuv420p10le")

    def test_shots_start_exactly_on_time(self):
        """A 29.97 clip read from an odd moment must not add a gap, or every later cut drifts off the voice."""
        from resolve_tools import render
        clip = self.root / "ntsc.mp4"
        (self.root / "work" / "pieces").mkdir(parents=True)
        media.ffmpeg("-v", "error", "-f", "lavfi", "-i", "testsrc=s=180x320:r=30000/1001:d=3", "-pix_fmt", "yuv420p", clip)
        data = {"media": {"a": {"path": str(clip)}}, "_folder": str(self.root)}
        for source in (0.0, 0.37, 0.71, 1.02, 1.28):
            out = render.render_piece(data, edit.Piece("a", source, 20, 1.0, (0.5, 0.5)), 30, (180, 320), False, self.root / "work")
            seen = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=start_time,nb_frames",
                                   "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout.strip().split(",")
            self.assertEqual((float(seen[0]), int(seen[1])), (0.0, 20), source)

    def test_numbers_count_up_to_their_value(self):
        from resolve_tools import render
        self.sample()
        data = edit.load("Demo Reel")
        placed = edit.plan(data)
        titles, shown = render.Titles(data, placed, False), []
        real = titles.tile
        titles.tile = lambda text, *a: (shown.append(text), real(text, *a))[1]
        for n in range(placed.end_card_at):
            titles.draw(titles.state(n))
        numbers = [int(t.replace(",", "")) for t in shown if t[0].isdigit()]
        self.assertEqual(numbers, sorted(numbers))
        self.assertEqual((numbers[0], numbers[-1]), (0, 1109))

    def test_study_finds_the_cut(self):
        both = self.clips / "both.mp4"
        media.ffmpeg("-v", "error", "-i", self.clips / "a.mp4", "-i", self.clips / "b.mp4", "-filter_complex",
                     "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]", both)
        done = study.run(str(both), speech=False, log=lambda *_: None)
        self.assertEqual([s["start"] for s in done["study"]["shots"]], [0.0, 2.0])
        self.assertIn("## Beats", (done["folder"] / "study.md").read_text())
        path = edit.create("From study", "both")
        self.assertEqual(json.loads(path.read_text())["canvas"], [1920, 1080])


@unittest.skipUnless(CAN_RENDER and HAS_NUMPY, "needs ffmpeg, Pillow and numpy")
class StabilizeTests(TempCacheCase):
    """A made-up room is filmed with a known shake, and a sharp 'person' walks through the middle of it."""

    FRAMES = 60

    def film(self, person=True):
        import numpy as np
        from resolve_tools import stabilize
        random = np.random.default_rng(3)
        wall = random.normal(0, 1, (700, 500))
        for _ in range(6):               # a soft, blurred background
            wall = (wall + np.roll(wall, 1, 0) + np.roll(wall, 1, 1) + np.roll(wall, 2, 0) + np.roll(wall, 2, 1)) / 5
        wall = (wall / wall.std() * 25 + 128).astype("f4")
        coat = (random.integers(0, 2, (32, 14)) * 120 + 60).repeat(8, 0).repeat(8, 1).astype("f4")
        t = np.arange(self.FRAMES) / 30
        path = np.column_stack([20 * t + 5 * np.sin(2 * np.pi * 3 * t), 4 * np.sin(2 * np.pi * 2.3 * t + 1)])
        y, x = np.mgrid[0:480, 0:270].astype("f4")
        frames = np.stack([stabilize._sample(wall, x + 60 + px, y + 80 + py) for px, py in path])
        if person:
            for n in range(self.FRAMES):
                frames[n, 230 + int(6 * abs(np.sin(n / 3))):, 80:192] = coat[:480 - 230 - int(6 * abs(np.sin(n / 3)))]
        return frames, path

    def test_follows_the_room_and_not_the_person(self):
        import numpy as np
        from resolve_tools import stabilize
        frames, path = self.film()
        moves, _ = stabilize.track(frames, (135, 240))
        found = np.vstack([[0, 0], np.cumsum(np.array(moves)[:, :2], 0)])
        jerk = lambda p: np.diff(p, 2, axis=0)                 # noqa: E731
        left = np.abs(jerk(found) + jerk(path))                # the picture moves against the camera
        self.assertLess(np.median(left), 0.1 * np.abs(jerk(path)).mean())

    def test_smoothing_never_leaves_the_allowed_room(self):
        import numpy as np
        from resolve_tools import stabilize
        path = np.r_[np.zeros(40), np.full(40, 300.0)]         # a sudden whip
        line = stabilize.smooth_within(path, 30, 0.3, slice(10, 70), 25)
        self.assertLessEqual(np.abs(line - path)[10:70].max(), 25 + 1e-6)
        straight = np.arange(80) * 7.0                         # a steady pan is left alone
        self.assertLess(np.abs(stabilize.smooth(straight, 30, 0.3) - straight).max(), 1e-3)

    def test_rendered_shot_is_steadier_and_just_as_long(self):
        import numpy as np
        from resolve_tools import render, stabilize
        frames, _ = self.film(person=False)
        (self.root / "work" / "pieces").mkdir(parents=True)
        clip = self.root / "shaky.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "270x480", "-r", "30000/1001", "-i", "-",
                        "-pix_fmt", "yuv420p", "-crf", "8", str(clip)], input=frames.clip(0, 255).astype("u1").tobytes(), check=True)
        shot = edit.Piece("a", 0.485, 30, 1.0, (0.5, 0.5))   # between two frames, where a slip would show
        data, jerks = {"media": {"a": {"path": str(clip)}}, "_folder": str(self.root)}, []
        for shot.stabilize in (0.0, 1.0):
            out = render.render_piece(data, shot, 30, (270, 480), False, self.root / "work")
            seen = stabilize._frames(out, media.probe(out), 0, 40, 30)
            self.assertEqual(len(seen), 30)
            moves = np.array(stabilize.track(seen, (270, 480))[0])[:, :2]
            jerks.append(np.abs(np.diff(moves, axis=0)).mean())
        self.assertLess(jerks[1], 0.35 * jerks[0])


class FirstCutTests(RenderedCase):
    def scan(self):
        with mock.patch.object(study, "transcribe", return_value={"language": "en", "text": "Only 1,109 homes, left.", "words": WORDS}) as heard:
            done = footage.scan([str(self.clips)], "Shoot", only=["a*"], log=lambda *_: None)
        return done, heard.call_count

    def test_scan_then_script_gives_an_edit_that_passes_the_check(self):
        done, calls = self.scan()
        self.assertEqual((len(done["clips"]), calls, done["sheets"][0].is_file()), (1, 1, True))
        self.assertEqual(self.scan()[1], 0)                    # a known clip is not read again
        footage.scan([str(self.clips)], "Shoot", speech=False, log=lambda *_: None)
        self.assertEqual([bool(c["heard"]) for c in footage.load("Shoot")["clips"]], [True, False])
        script = self.root / "script.txt"
        script.write_text("HOOK\nOnly 1,109 homes left.\nParking is free all day.\n")
        with contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(cli.main(["edit", "new", "First", "--script", str(script), "--footage", "Shoot"]), 0)
        self.assertIn("Parking is free all day", said.getvalue())
        data = edit.load("First")
        self.assertEqual([(s["clip"], s["in"] <= 0.2, s["out"] >= 1.9) for s in data["scenes"]], [("a", True, True)])
        self.assertEqual(edit.plan(data).warnings, [])

    def test_script_and_footage_go_together(self):
        with self.assertRaises(edit.EditError):
            edit.create("Half", script="script.txt")

    def test_clear_removes_only_that_index(self):
        self.scan()
        cache.clear("footage:Shoot")
        self.assertFalse(footage.index_folder("Shoot").exists())
        self.assertTrue((self.clips / "a.mp4").exists())


@unittest.skipUnless(HAS_NUMPY, "needs numpy")
class ReviewTests(RenderedCase):
    def test_stills_show_every_shot_and_the_ungraded_frame(self):
        self.sample(color="hdr", grade={"contrast": 1.2})
        with mock.patch.object(review, "contact_sheets", side_effect=media.contact_sheets) as made:
            sheets = review.stills(edit.load("Demo Reel"), compare=True)
        self.assertEqual((len(made.call_args.args[0]), sheets[0].is_file()), (8, True))

    def test_white_is_neutral_on_white_and_warm_on_warm(self):
        for name, colour, warm in (("plain", "0xC8C8C8", False), ("warm", "0xE0C8A0", True)):
            self.root.mkdir(parents=True, exist_ok=True)
            clip = self.root / f"{name}.mp4"
            media.ffmpeg("-v", "error", "-f", "lavfi", "-i", f"color=c={colour}:s=320x180:r=30:d=1", "-pix_fmt", "yuv420p", clip)
            edit.create(name)
            path = edit.edit_path(name)
            data = json.loads(path.read_text())
            data["media"] = {"c": {"path": str(clip)}}
            path.write_text(json.dumps(data))
            red, green, blue = review.white(name, "c", 0.3, (0.4, 0.4, 0.2, 0.2), save=True)["white"]
            self.assertEqual(green, 1.0)
            self.assertEqual((red > 1.1, blue < 0.8), (warm, warm))
            self.assertEqual(json.loads(path.read_text())["media"]["c"]["grade"]["white"], [red, green, blue])

    def test_verify_passes_a_good_file_and_catches_a_late_cut(self):
        from resolve_tools import render
        data = self.sample()
        done = render.render(edit.load("Demo Reel"), log=lambda *_: None)
        found = review.verify(edit.load("Demo Reel"))
        self.assertTrue(all(ok for ok, text in found if not text.startswith("sound")), found)
        data["scenes"][0]["cutaways"][0].update({"from": 1.1, "to": 1.6})       # the plan moved, the file did not
        edit.edit_path("Demo Reel").write_text(json.dumps(data))
        late = review.verify(edit.load("Demo Reel"), done["files"][0])
        self.assertIn(False, [ok for ok, text in late if text.startswith("cuts")])


class BuildTests(RenderedCase):
    def run_build(self, pool, **options):
        self.sample()
        with mock.patch.object(build, "connect", return_value=pool):
            return build.build(edit.load("Demo Reel"), "New cut", **options)

    def test_builds_scenes_cutaways_titles_and_voice_without_saving(self):
        pool = FakePool()
        done = self.run_build(pool)
        self.assertEqual(done["warnings"], [])
        self.assertEqual(done["items"], {"V1": 3, "V2": 1, "V3": 2, "V4": 1, "A1": 1})
        cutaway = next(c for c in pool.calls if c["trackIndex"] == 2 and c["mediaType"] == 1)
        self.assertEqual((cutaway["recordFrame"], cutaway["endFrame"] - cutaway["startFrame"] + 1), (108027, 15))
        self.assertFalse(pool.saved)

    def test_asks_resolve_to_stabilise_only_when_wanted(self):
        self.run_build(pool := FakePool())
        self.assertFalse(any(i.Stabilize.called for i in pool.items["video", 1]))
        path = edit.edit_path("Demo Reel")
        path.write_text(json.dumps({**json.loads(path.read_text()), "stabilize": 1}))
        with mock.patch.object(build, "connect", return_value=(pool := FakePool())):
            build.build(edit.load("Demo Reel"), "New cut")
        self.assertTrue(all(i.Stabilize.called for i in pool.items["video", 1][:2]))

    def test_refusals_change_nothing(self):
        pool = FakePool(refuse=True)
        with self.assertRaisesRegex(build.ResolveConnectionError, "refused"):
            self.run_build(pool)
        self.assertEqual((pool.calls, pool.clips), ([], []))

    def test_wrong_project_is_refused(self):
        with self.assertRaisesRegex(build.ResolveConnectionError, "not 'Other'"):
            self.run_build(FakePool(), project_name="Other")

    def test_command_needs_yes(self):
        self.sample()
        with contextlib.redirect_stdout(io.StringIO()) as out, mock.patch.object(build, "connect", side_effect=AssertionError):
            self.assertEqual(cli.main(["edit", "build", "Demo Reel"]), 1)
        self.assertIn("--yes", out.getvalue())


class FramingTests(unittest.TestCase):
    def test_wide_clip_fills_an_upright_frame(self):
        got = build.framing({"width": 3840, "height": 2160}, (1080, 1920), 1, (0.5, 0.5))
        self.assertAlmostEqual(got["ZoomX"], 3.1605, places=3)
        self.assertEqual((got["Pan"], got["Tilt"]), (0, 0))
        self.assertEqual(got["Scaling"], 2)                   # or a project that fills the frame crops the clip twice

    def test_pan_stops_at_the_edge_of_the_picture(self):
        got = build.framing({"width": 3840, "height": 2160}, (1080, 1920), 1, (0, 0.5))
        self.assertAlmostEqual(got["Pan"], (1920 * 16 / 9 - 1080) / 2, delta=1)

    def test_overlapping_titles_get_their_own_tracks(self):
        self.assertEqual(build.lanes([(0, 10), (5, 15), (10, 20), (12, 14)]), [0, 1, 0, 2])


if __name__ == "__main__":
    unittest.main()
