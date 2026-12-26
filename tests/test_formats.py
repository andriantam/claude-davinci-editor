"""Offline tests for finding and comparing the best videos of a style. YouTube is replaced."""

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from resolve_tools import cache, cli, formats, media, study  # noqa: E402
from tests.test_offline import TempCacheCase  # noqa: E402
from tests.test_standalone import CAN_RENDER  # noqa: E402

QUIET = dict(log=lambda *_: None)


def video(id_, by, views, followers, days=100, likes=None, **more):
    return {"id": id_, "title": f"Film {id_}", "by": by, "link": f"https://y/{id_}", "seconds": 600, "views": views, "likes": likes, "comments": 1, "followers": followers,
            "date": "20260101", "days": days, "language": "en", "upright": False, "thumbnail": None, "chapters": [], "replayed": [], **more}


class RankTests(unittest.TestCase):
    def test_size_alone_does_not_win(self):
        giant = video("g", "Giant", 5_000_000, 40_000_000, 1000, 20_000)
        loved = video("l", "Small", 4_000_000, 100_000, 200, 200_000)
        plain = video("p", "Plain", 50_000, 100_000, 900, 500)
        self.assertEqual([v["id"] for v in formats.rank([giant, loved, plain])], ["l", "g", "p"])

    def test_what_is_not_public_is_left_out_not_counted_as_zero(self):
        ranked = formats.rank([video("a", "A", 100_000, None, None, None), video("b", "B", 50_000, 10, 10, 10)])
        self.assertEqual(next(v for v in ranked if v["id"] == "a")["score"], 1.0)


class FindTests(TempCacheCase):
    def test_length_language_shape_and_one_film_per_channel(self):
        known = {v["id"]: v for v in (video("a", "Ann", 900_000, 10_000), video("b", "Ann", 800_000, 10_000), video("c", "Cy", 700_000, 10_000, language="hi"),
                                      video("d", "Di", 600_000, 10_000, upright=True), video("e", "Ed", 500_000, 10_000, days=5000), video("f", "Flo", 400_000, None, title="a | b"))}
        flat = [{"id": k, "duration": 600, "view_count": v["views"]} for k, v in known.items()] + [{"id": "long", "duration": 9000, "view_count": 9e9}, {"id": "few", "duration": 600, "view_count": 3}]
        with mock.patch.object(formats, "search", return_value=flat), mock.patch.object(formats, "details", side_effect=known.get):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main(["format", "find", "travel vlog", "--minutes", "5", "20", "--language", "en"]), 0)
        self.assertEqual([v["id"] for v in cache.read_json(formats.folder_of("travel vlog") / "candidates.json")["videos"]], ["a", "f"])
        self.assertIn("| 2 | f |", out.getvalue())
        self.assertIn("a / b", out.getvalue())

    def test_one_refused_video_does_not_stop_the_others(self):
        cache.write_json(formats.folder_of("S") / "candidates.json", {"videos": [video("a", "A", 1, 1), video("b", "B", 1, 1)]})
        lines, done = [], {"measures": {"median_shot": 2.0, "minutes": 1.0}, "replayed": [], "sheets": [], "about": None}
        cache.write_json(study.study_folder("s-a") / "reading.json", done)
        with mock.patch.object(formats, "PATIENCE", 0), mock.patch.object(study, "download", side_effect=media.MediaError("403")) as asked:
            made = formats.take_apart("S", ["a", "b"], log=lines.append)
            self.assertEqual(([v["id"] for v in made["data"]["videos"]], asked.call_count), (["a"], 2))
            self.assertIn("left out Film b", "".join(lines))
            with self.assertRaises(media.MediaError):
                formats.take_apart("S", ["b"], log=lines.append)

    def test_nothing_found_says_what_to_try(self):
        with mock.patch.object(formats, "search", return_value=[]), self.assertRaises(media.MediaError):
            formats.find("x", **QUIET)


class MeasureTests(unittest.TestCase):
    def test_one_doubtful_second_is_not_music(self):
        weak, strong = {"music": 0.3, "speech": 0.9}, {"music": 0.9}
        self.assertFalse(any(formats.music([weak] * 10 + [strong] + [weak] * 10)))
        self.assertEqual(formats.sound_measures([weak] * 20 + [strong] * 20, 40)["music_parts"], 1)

    def test_people_faces_and_covered_speech(self):
        shots = [{"seconds": 4, "said": "hello there friends"}, {"seconds": 4, "said": "this is the market"}, {"seconds": 2, "said": ""}]
        blank = {"labels": {"market": 0.9}, "people": [], "faces": [], "text": []}
        seen = [{**blank, "faces": [[0.4, 0.2, 0.2, 0.4]]}, {**blank, "text": [{"text": "MARKET"}]}, blank]
        made = formats.picture_measures(shots, seen)
        self.assertEqual((made["person_share"], made["centred_share"], made["covered_share"], made["face_height"], made["text_share"]), (33.3, 100.0, 50.0, 36.0, 33.3))

    def test_quiet_stretches(self):
        made = formats.speech_measures([["a", 1.0, 2.0], ["b", 2.2, 3.0], ["c", 8.0, 9.0]], 10)
        self.assertEqual((made["longest_quiet"], made["quiet_at"], made["talk_share"]), (5.0, [[3.0, 5.0]], 50.0))

    def test_the_opening_is_not_a_peak(self):
        curve = [[i * 5.0, i * 5.0 + 5, 1.0 if i == 0 else 0.6 if i == 12 else 0.3] for i in range(20)]
        self.assertEqual([p["from"] for p in formats.peaks(curve)], [60.0])
        self.assertEqual(formats.peaks([]), [])

    def test_judging_leaves_room_and_never_asks_for_music(self):
        data = {"shared": formats.shared([{"median_shot": 2, "music_share": 80, "minutes": 10}, {"median_shot": 4, "music_share": 90, "minutes": 12}])}
        results = {text.split(":")[0]: (passed, text) for passed, text in formats.judge(data, {"median_shot": 4.3, "music_share": 0, "minutes": 2})}
        self.assertIs(results["Typical shot"][0], True)
        self.assertIs(formats.judge(data, {"median_shot": 9})[0][0], False)
        self.assertIsNone(results["Length"][0])
        self.assertIn("only when the user asks", results["Time with music (estimate)"][1])


@unittest.skipUnless(CAN_RENDER, "needs ffmpeg and Pillow")
class StudyTests(TempCacheCase):
    def test_files_are_compared_once_and_a_film_is_held_to_them(self):
        files = []
        for name, colours in (("one", "red blue green"), ("two", "white black")):
            parts = "".join(f"color={c}:s=320x180:d=2:r=10[v{i}];" for i, c in enumerate(colours.split()))
            count = len(colours.split())
            files.append(self.root.parent / f"{name}.mp4")
            media.ffmpeg("-v", "error", "-filter_complex", parts + "".join(f"[v{i}]" for i in range(count)) + f"concat=n={count}[v]", "-map", "[v]", "-pix_fmt", "yuv420p", files[-1])
        say = ["format", "study", "Blocks", *map(str, files)]
        with mock.patch.object(formats.sense, "ready", return_value=False), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(say), 0)
            with mock.patch.object(study, "run", side_effect=AssertionError("read twice")):
                self.assertEqual(cli.main(say), 0)
            self.assertEqual(cli.main(["format", "list"]), 0)
            self.assertEqual(cli.main(["format", "check", "Blocks", str(files[0])]), 0)
            self.assertEqual(cli.main(["format", "look", "Blocks", "1", "--from", "0", "--to", "3"]), 0)
            self.assertEqual(cli.main(["format", "look", "Blocks", "9", "--from", "0", "--to", "3"]), 2)
            self.assertEqual(cli.main(["edit", "new", "Wide", "--format", "Blocks"]), 0)
        made = cache.read_json(self.root / "edits" / "wide" / "edit.json")
        self.assertEqual((made["canvas"], made["target"]["format"], made["target"]["median_shot"]), ([1920, 1080], "Blocks", 2.0))
        self.assertTrue(all(style["y"] + style["size"] / 2 < 1080 for style in made["styles"].values()))       # nothing below the picture
        self.assertIn("NOT written up yet", out.getvalue())
        self.assertIn("ok     Typical shot: 2 s", out.getvalue())
        self.assertEqual(formats.load("Blocks")["shared"]["median_shot"], {"low": 2.0, "middle": 2.0, "high": 2.0, "of": 2})
        self.assertIn("| Typical shot (s) | 2 | 2 | 2 | **2** | 2 |", (formats.folder_of("Blocks") / "compare.md").read_text())


if __name__ == "__main__":
    unittest.main()
