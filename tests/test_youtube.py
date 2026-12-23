"""Offline tests for long films: the plan, the subtitles, and what the builder asks Resolve to do."""

import contextlib
import io
import json
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from resolve_tools import cli, edit, mics, youtube  # noqa: E402
from tests.test_standalone import CAN_RENDER, HAS_NUMPY, FakePool, RenderedCase  # noqa: E402


class LongPool(FakePool):
    """The fake Resolve, plus what only long films use. Titles go in at the playhead and are then moved."""

    def __init__(self, project="Demo"):
        super().__init__()
        self.project, self.names, self.titles, self.linked = project, {}, [], 0

    def GetName(self): return self.project
    def SetTrackName(self, kind, n, name): self.names[kind, n] = name
    def GetTrackName(self, kind, n): return self.names.get((kind, n), "")
    def SetCurrentTimecode(self, text): self.playhead = text
    def SetClipsLinked(self, *_): self.linked += 1
    def DeleteClips(self, *_): return True

    def AppendToTimeline(self, asked):
        a = asked[0]
        if "recordFrame" not in a:                             # subtitles go in at the playhead
            assert self.playhead == "01:00:00:00"
            for start in (108003, 108045, 108060):
                self.items.setdefault(("subtitle", 1), []).append(mock.Mock(**{"GetStart.return_value": start}))
            return
        super().AppendToTimeline(asked)
        item = self.items["video" if a["mediaType"] == 1 else "audio", a["trackIndex"]][-1]
        item.now = mics.mapping("both")
        item.SetSourceAudioChannelMapping.side_effect = lambda text: setattr(item, "now", text) or True
        item.GetSourceAudioChannelMapping.side_effect = lambda: item.now

    def ImportMedia(self, paths):
        super().ImportMedia(paths)
        return self.clips[-len(paths):]

    def InsertFusionTitleIntoTimeline(self, name):
        item = mock.Mock(preset=name, at=self.playhead)
        item.GetStart.return_value = 10 ** 6
        item.GetFusionCompCount.return_value = 1
        item.tools = [mock.Mock(), mock.Mock()]
        for tool in item.tools:
            tool.GetAttrs.return_value = {"TOOLS_RegID": "TextPlus"}
        item.GetFusionCompByIndex.return_value.GetToolList.return_value = dict(enumerate(item.tools))
        self.titles.append(item)
        return item

    def MoveItems(self, items, position):
        items[0].position = position
        return True


@unittest.skipUnless(CAN_RENDER, "needs ffmpeg and Pillow")
class YoutubeTests(RenderedCase):
    def plan(self, **changes):
        words = [["Welcome", 0.2, 0.5], ["to", 0.5, 0.6], ["bucket", 0.6, 0.8], ["jalil.", 0.8, 1.1], ["Next.", 1.5, 1.8]]
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "words.json").write_text(json.dumps({"words": words}))
        data = {"title": "Film", "project": "Demo", "media": {"a": str(self.clips / "a.mp4"), "b": str(self.clips / "b.mp4")},
                "words": {"a": "words.json"}, "fixes": [["bucket jalil", "Bukit Jalil"]],
                "host": {"name": "Host", "contact": "+60", "from": "two"},
                "parts": [{"id": "one", "clip": "a", "in": 0.1, "out": 1.9, "covers": [{"clip": "b", "at": 0.6, "seconds": 0.9, "in": 0.2}]},
                          {"id": "two", "clip": "a", "in": 0.0, "out": 1.0, "chapter": "Location"}],
                "lists": [{"heading": "3 Hits", "to": "two", "items": [{"text": "1. Near", "part": "one", "at": 1.1}, {"text": "2. New", "part": "two"}]}],
                **changes}
        path = self.root / "plan.json"
        path.write_text(json.dumps(data))
        return youtube.load(path)

    def test_everything_lands_on_the_moment_it_belongs_to(self):
        placed = youtube.lay_out(self.plan())
        self.assertEqual((placed.total, [(p["start"], p["end"]) for p in placed.parts]), (84, [(0, 54), (54, 84)]))
        self.assertEqual([(c["start"], c["end"]) for c in placed.covers], [(15, 42)])
        self.assertEqual((placed.lists[0]["start"], [r["start"] for r in placed.lists[0]["rows"]], placed.lists[0]["end"]), (30, [30, 54], 84))
        self.assertEqual(placed.chapters, [{"title": "Location", "start": 54, "end": 84}])

    def test_every_mistake_is_listed_at_once_and_music_is_refused(self):
        plan = self.plan(music="song.mp3", parts=[{"id": "one", "clip": "a", "in": 0, "out": 9}, {"id": "one", "clip": "zz", "in": 0, "out": 1}])
        with self.assertRaises(edit.EditError) as caught:
            youtube.lay_out(plan)
        for expected in ("music", "inside the clip", "its own id", "unknown clip 'zz'", "unknown part"):
            self.assertIn(expected, str(caught.exception))

    def test_covers_may_not_overlap_or_outlast_their_clip(self):
        parts = [{"id": "two", "clip": "a", "in": 0, "out": 1.9, "covers": [{"clip": "b", "at": 0.2, "seconds": 1}, {"clip": "b", "at": 0.8, "seconds": 0.5, "in": 1.8}]}]
        with self.assertRaises(edit.EditError) as caught:
            youtube.lay_out(self.plan(parts=parts, lists=[]))
        self.assertIn("overlaps", str(caught.exception))
        self.assertIn("but the clip is", str(caught.exception))

    def test_a_glimpse_of_the_presenter_is_pointed_out_and_a_rounding_gap_is_closed(self):
        covers = [{"clip": "b", "at": 0.7, "seconds": 0.3}, {"clip": "b", "at": 1.05, "seconds": 0.2}]
        parts = [{"id": "two", "clip": "a", "in": 0, "out": 1.9, "covers": covers}]
        placed = youtube.lay_out(self.plan(parts=parts, lists=[]))
        self.assertEqual([(c["start"], c["end"]) for c in placed.covers], [(21, 32), (32, 38)])
        self.assertFalse(any("flashes" in w for w in placed.warnings))
        covers[0]["seconds"] = 0.2
        self.assertTrue(any("flashes" in w for w in youtube.lay_out(self.plan(parts=parts, lists=[])).warnings))

    def test_corrections_reach_over_several_words(self):
        words = [["a", 0, 1], ["semi", 1, 2], ["-D", 2, 3], ["by", 3, 4], ["Architect", 4, 5], ["Planet,", 5, 6], ["Melton's", 6, 7]]
        fixed = youtube.corrected(words, [["architect planet", "Arked Esplanade"], ["Melton", "Malton"]])
        self.assertEqual([w[0] for w in fixed], ["a", "semi-D", "by", "Arked Esplanade,", "Malton's"])
        self.assertEqual(fixed[3][1:], [4, 6])

    def test_subtitles_follow_the_cut_and_correct_names(self):
        plan = self.plan()
        rows = youtube.subtitles(plan, youtube.lay_out(plan))
        self.assertEqual([r[2] for r in rows], ["Welcome to Bukit Jalil.", "Next.", "Welcome to Bukit Jalil."])
        self.assertAlmostEqual(rows[0][0], 0.1, places=2)
        self.assertAlmostEqual(rows[2][0], 1.8 + 0.2, places=2)
        self.assertTrue(all(a[1] <= b[0] for a, b in zip(rows, rows[1:])))
        self.assertTrue(youtube.srt(rows).startswith("1\n00:00:00,100 --> "))

    @unittest.skipUnless(HAS_NUMPY, "needs numpy")
    def test_build_places_titles_past_the_end_first_and_routes_the_microphone(self):
        pool = LongPool()
        with mock.patch.object(youtube, "connect", return_value=pool), mock.patch.object(mics, "listen", return_value={"case": "two-mics", "play": "right", "why": ""}):
            done = youtube.build(self.plan())
        self.assertEqual([w for w in done["warnings"] if "flashes" not in w], [])
        self.assertEqual(Counter(t.preset for t in pool.titles), {"Draw On 2 Lines Lower Third": 1, "Clean and Simple": 1, "Text+": 3})
        self.assertTrue(all(t.at == "01:01:02:24" for t in pool.titles))          # one minute past the last frame
        chapter = pool.titles[0]
        self.assertEqual(chapter.position, {"trackIndex": youtube.TRACKS["chapters"], "startFrame": 108054})
        self.assertIn(mock.call("StyledText", "Demo"), chapter.tools[1].SetInput.mock_calls)
        self.assertEqual([mics.channels_of(i) for i in pool.items["audio", 1]], [[2, 2], [2, 2]])
        self.assertEqual((done["items"]["A1"], done["items"]["S1"]), (2, 3))
        self.assertFalse(any("music" in name.lower() for name in pool.names.values()))
        self.assertFalse(pool.saved)

    @unittest.skipUnless(HAS_NUMPY, "needs numpy")
    def test_the_intros_own_sound_stays_off_until_asked_for(self):
        for wanted, calls in ((False, [mock.call(False)]), (True, [])):
            plan = self.plan(brand={"intro": {"path": str(self.clips / "b.mp4"), "seconds": 1, "sound": wanted}},
                             parts=[{"id": "one", "clip": "a", "in": 0.1, "out": 1.9}, {"id": "sting", "intro": True}, {"id": "two", "clip": "a", "in": 0, "out": 1}])
            pool = LongPool()
            with mock.patch.object(youtube, "connect", return_value=pool), mock.patch.object(mics, "listen", return_value={"case": "same", "play": "both", "why": ""}):
                youtube.build(plan)
            self.assertEqual(pool.items["audio", youtube.SOUNDS["intro"]][0].SetClipEnabled.mock_calls, calls)

    def test_wrong_project_and_missing_yes_change_nothing(self):
        plan, pool = self.plan(), LongPool("Someone else's film")
        with mock.patch.object(youtube, "connect", return_value=pool), self.assertRaisesRegex(youtube.ResolveConnectionError, "Nothing was changed"):
            youtube.build(plan)
        with contextlib.redirect_stdout(io.StringIO()) as said, mock.patch.object(youtube, "connect", side_effect=AssertionError):
            self.assertEqual(cli.main(["youtube", "build", str(self.root / "plan.json")]), 1)
        self.assertIn("--yes", said.getvalue())
        self.assertEqual((pool.calls, pool.clips), ([], []))


class OutlineTests(unittest.TestCase):
    def test_a_project_name_left_from_another_film_is_pointed_out(self):
        chapters = [{"start": s, "seconds": 20.0, "title": t, "project": p} for s, t, p in ((50, "Location", "Alpha"), (70, "Layout", "Alpha"), (90, "3 Hits", "Beta"))]
        text = youtube.outline_report({"name": "English", "seconds": 110, "fps": 30, "size": [3840, 2160], "chapters": chapters, "tracks": [],
                                       "texts": [], "microphones": {"A1 plays source channels [1, 1]": 35}, "offline": []})
        self.assertEqual([line for line in text.splitlines() if "differs" in line], ["| 1:30 | 20 s | 3 Hits | Beta  <- differs from the others |"])
        self.assertIn("[1, 1]: 35 clips", text)


if __name__ == "__main__":
    unittest.main()
