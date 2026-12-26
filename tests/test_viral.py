"""Offline tests for the daily viral study: the list never repeats a video, and the picks are the best new ones.

Nothing reaches YouTube, Instagram or TikTok: searches, page reads and the study pipeline are replaced.
"""

import json
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from resolve_tools import formats, viral  # noqa: E402
from tests.test_offline import TempCacheCase  # noqa: E402

QUIET = dict(log=lambda *_: None)


def info(id_, by="Maker", views=100_000, likes=5_000, comments=200, seconds=600, upright=False, days_old=10, title="A film", categories=("Howto & Style",)):
    """What yt-dlp says about one public video, as far as the study uses it."""
    return {"id": id_, "extractor_key": "Youtube", "title": title, "channel": by, "webpage_url": f"https://www.youtube.com/watch?v={id_}",
            "view_count": views, "like_count": likes, "comment_count": comments, "duration": seconds,
            "width": 1080 if upright else 1920, "height": 1920 if upright else 1080,
            "upload_date": (date.today() - timedelta(days=days_old)).strftime("%Y%m%d"), "categories": list(categories)}


def video(id_, **more):
    return viral.describe(info(id_, **more))


class DescribeTests(unittest.TestCase):
    def test_numbers_the_list_and_the_ranking_need(self):
        v = video("aaaaaaaaaaa", views=100_000, likes=4_000, comments=1_000, days_old=10)
        self.assertEqual(v["key"], "youtube:aaaaaaaaaaa")
        self.assertAlmostEqual(v["engagement"], 0.05)
        self.assertEqual(v["per_day"], 10_000)
        self.assertFalse(v["upright"])

    def test_hidden_likes_leave_engagement_unknown_not_zero_by_accident(self):
        v = video("bbbbbbbbbbb", views=50_000, likes=None, comments=None)
        self.assertIsNone(v["engagement"])


class EligibleTests(unittest.TestCase):
    def test_a_youtube_film_is_wide_and_three_minutes_or_more(self):
        self.assertTrue(viral.eligible(video("c" * 11, seconds=400), "youtube"))
        self.assertFalse(viral.eligible(video("c" * 11, seconds=120), "youtube"))
        self.assertFalse(viral.eligible(video("c" * 11, seconds=400, upright=True), "youtube"))

    def test_a_reel_is_vertical_and_at_most_ninety_seconds(self):
        self.assertTrue(viral.eligible(video("d" * 11, seconds=45, upright=True), "reel"))
        self.assertFalse(viral.eligible(video("d" * 11, seconds=45), "reel"))
        self.assertFalse(viral.eligible(video("d" * 11, seconds=200, upright=True), "reel"))

    def test_songs_are_not_studied(self):
        self.assertFalse(viral.eligible(video("e" * 11, seconds=240, categories=("Music",)), "youtube"))
        self.assertFalse(viral.eligible(video("e" * 11, seconds=240, title="Song (Official Video)"), "youtube"))

    def test_old_and_quiet_videos_are_left_out(self):
        self.assertFalse(viral.eligible(video("f" * 11, seconds=400, days_old=90), "youtube"))
        self.assertFalse(viral.eligible(video("f" * 11, seconds=400, views=5_000), "youtube"))


class RankTests(unittest.TestCase):
    def test_size_alone_does_not_win(self):
        giant = viral.describe(info("g" * 11, by="Giant", views=5_000_000, likes=20_000, comments=10, days_old=1000))
        loved = viral.describe(info("l" * 11, by="Small", views=400_000, likes=60_000, comments=9_000, days_old=20))
        plain = viral.describe(info("p" * 11, by="Plain", views=40_000, likes=100, comments=2, days_old=900))
        self.assertEqual([v["key"][-1] for v in viral.rank([giant, loved, plain])], ["l", "g", "p"])


class PickTests(unittest.TestCase):
    def test_studied_videos_are_never_picked_again_and_one_film_per_channel(self):
        data = {"videos": {"youtube:" + "a" * 11: {"status": "studied"}, "youtube:" + "s" * 11: {"status": "skipped"}}}
        videos = [video("a" * 11, views=900_000), video("s" * 11, views=800_000), video("b" * 11, by="Same", views=700_000),
                  video("c" * 11, by="Same", views=600_000), video("d" * 11, by="Other", views=500_000)]
        chosen, ranked = viral.pick(videos, 5, data)
        keys = [v["key"] for v in chosen]
        self.assertNotIn("youtube:" + "a" * 11, keys)
        self.assertNotIn("youtube:" + "s" * 11, keys)
        self.assertEqual(len(keys), len({v["by"] for v in chosen}))
        self.assertEqual(len(ranked), 3)


class ListTests(TempCacheCase):
    def test_the_list_holds_each_video_once_and_says_what_was_skipped(self):
        viral.record("youtube:" + "a" * 11, "studied", fields={**video("a" * 11), "kind": "youtube", "study": "x"})
        viral.record("youtube:" + "a" * 11, "studied", fields={**video("a" * 11), "kind": "youtube", "study": "x"})
        viral.record("youtube:" + "s" * 11, "skipped", "could not be fetched for study", fields=video("s" * 11))
        data = viral.load()
        self.assertEqual(len(data["videos"]), 2)
        text = (viral.root() / "studied.md").read_text(encoding="utf-8")
        self.assertIn("| studied |", text)
        self.assertIn("| skipped |", text)
        self.assertIn("could not be fetched for study", text)
        self.assertEqual(text.count("A film"), 2)

    def test_forget_puts_a_video_back_in_the_pool(self):
        viral.record("youtube:" + "a" * 11, "studied", fields=video("a" * 11))
        self.assertTrue(viral.forget("https://youtu.be/" + "a" * 11))
        self.assertFalse(viral.forget("a" * 11))
        self.assertEqual(viral.load()["videos"], {})

    def test_key_for_reads_youtube_ids_and_links_without_the_network(self):
        self.assertEqual(viral.key_for("a" * 11), "youtube:" + "a" * 11)
        self.assertEqual(viral.key_for("https://www.youtube.com/watch?v=" + "a" * 11 + "&t=5"), "youtube:" + "a" * 11)
        self.assertEqual(viral.key_for("https://youtube.com/shorts/" + "a" * 11), "youtube:" + "a" * 11)


class StudyTests(TempCacheCase):
    def setUp(self):
        super().setUp()
        self.links = {"https://www.youtube.com/watch?v=" + "a" * 11: video("a" * 11),
                      "https://www.youtube.com/watch?v=" + "b" * 11: video("b" * 11, by="Other")}

    def test_a_video_already_studied_is_not_read_again(self):
        fake_takes = {"folder": self.root, "data": {"videos": [{"id": "a" * 11}]}}
        with mock.patch.object(viral, "fetch", side_effect=lambda link: self.links[link]), \
                mock.patch.object(viral, "context", return_value={"description": "", "comments": []}), \
                mock.patch.object(formats, "take_apart", return_value=fake_takes) as take:
            first = viral.study_videos("youtube", list(self.links), **QUIET)
            second = viral.study_videos("youtube", list(self.links), **QUIET)
        self.assertEqual(take.call_count, 1)
        self.assertEqual(len(first["studied"]), 1)
        self.assertEqual(len(first["skipped"]), 1)
        self.assertEqual(second["studied"], [])
        self.assertEqual(len(second["already"]), 2)
        statuses = {e["key"]: e["status"] for e in viral.load()["videos"].values()}
        self.assertEqual(statuses, {"youtube:" + "a" * 11: "studied", "youtube:" + "b" * 11: "skipped"})

    def test_a_bare_youtube_id_is_read_as_its_watch_link(self):
        read = []

        def page(link):
            read.append(link)
            return video("a" * 11)

        with mock.patch.object(viral, "fetch", side_effect=page), \
                mock.patch.object(viral, "context", return_value=None), \
                mock.patch.object(formats, "take_apart", return_value={"folder": self.root, "data": {"videos": [{"id": "a" * 11}]}}):
            done = viral.study_videos("youtube", ["a" * 11], **QUIET)
        self.assertEqual(read, ["https://www.youtube.com/watch?v=" + "a" * 11])
        self.assertEqual(len(done["studied"]), 1)

    def test_unreadable_links_are_not_recorded_so_they_may_be_tried_again(self):
        with mock.patch.object(viral, "fetch", return_value=None), mock.patch.object(formats, "take_apart") as take:
            done = viral.study_videos("youtube", list(self.links), **QUIET)
        take.assert_not_called()
        self.assertEqual(done["studied"], [])
        self.assertEqual(viral.load()["videos"], {})


class PickRunTests(TempCacheCase):
    def test_a_short_day_says_so_and_repeats_nothing(self):
        videos = [video("a" * 11, views=900_000), video("b" * 11, by="Other", views=700_000)]
        with mock.patch.object(viral, "pool", return_value=videos), mock.patch.object(viral, "added", return_value={}):
            done = viral.next_picks("youtube", count=5, **QUIET)
        self.assertEqual(len(done["chosen"]), 2)
        self.assertEqual(done["short"], 3)
        self.assertTrue((done["folder"] / "candidates.md").exists())

    def test_queries_can_be_replaced_from_the_cache(self):
        viral.root().mkdir(parents=True, exist_ok=True)
        (viral.root() / "queries-reel.txt").write_text("# my searches\nreal estate shorts\n\nshow unit reel\n", encoding="utf-8")
        self.assertEqual(viral.queries("reel"), ["real estate shorts", "show unit reel"])
        self.assertEqual(viral.queries("youtube"), viral.QUERIES["youtube"])

    def test_pool_reads_only_the_promising_results_and_drops_songs(self):
        results = [{"id": "a" * 11, "duration": 400, "view_count": 900_000, "title": "A film"},
                   {"id": "s" * 11, "duration": 200, "view_count": 10_000, "title": "Short"},
                   {"id": "m" * 11, "duration": 400, "view_count": 700_000, "title": "Song (Official Video)"},
                   {"id": "n" * 11, "duration": 400, "view_count": 600_000, "title": "Music-free film"}]
        read = []
        pages_by_song = {"a" * 11: video("a" * 11), "m" * 11: video("m" * 11, categories=("Music",)),
                         "n" * 11: video("n" * 11, days_old=90)}

        def page(link):
            read.append(link.rsplit("=", 1)[1])
            return pages_by_song.get(link.rsplit("=", 1)[1])

        with mock.patch.object(viral, "recent", return_value=results), \
                mock.patch.object(viral, "fetch", side_effect=page), mock.patch.object(viral.time, "sleep"):
            found = viral.pool("youtube", ["x"], 30, 20_000, log=lambda *_: None)
        self.assertEqual([v["id"] for v in found], ["a" * 11])
        self.assertEqual(sorted(read), ["a" * 11, "n" * 11])   # the short one and the song were never read
        self.assertNotIn("s" * 11, read)
        self.assertNotIn("m" * 11, read)

    def test_a_refusal_stops_the_reading_and_is_said(self):
        results = [{"id": c * 11, "duration": 400, "view_count": 900_000 - n, "title": "A film"} for n, c in enumerate("abc")]
        calls = []

        def refused(link):
            calls.append(link)
            raise formats.MediaError("YouTube is refusing automated reads right now")

        messages = []
        with mock.patch.object(viral, "recent", return_value=results), mock.patch.object(viral, "fetch", side_effect=refused):
            found = viral.pool("youtube", ["x"], 30, 20_000, log=messages.append)
        self.assertEqual(found, [])
        self.assertEqual(len(calls), 1)                  # stopped at the first refusal, never tried again
        self.assertTrue(any("refusing" in m for m in messages))

    def test_a_page_read_today_is_not_read_again(self):
        results = [{"id": "a" * 11, "duration": 400, "view_count": 900_000, "title": "A film"}]
        with mock.patch.object(viral, "recent", return_value=results), \
                mock.patch.object(viral, "fetch", return_value=video("a" * 11)) as read, mock.patch.object(viral.time, "sleep"):
            viral.pool("youtube", ["x"], 30, 20_000, log=lambda *_: None)
            again = viral.pool("youtube", ["x"], 30, 20_000, log=lambda *_: None)
        self.assertEqual(read.call_count, 1)
        self.assertEqual([v["id"] for v in again], ["a" * 11])


class AddTests(TempCacheCase):
    def test_links_from_elsewhere_are_kept_and_judged_for_each_kind(self):
        reel = viral.describe(info("r" * 11, seconds=40, upright=True, title="Reel"))
        reel["platform"] = "instagram"
        reel["key"] = "instagram:DWyhon9stbu"
        with mock.patch.object(viral, "fetch", return_value=reel):
            found = viral.add(["https://www.instagram.com/reel/DWyhon9stbu/"], **QUIET)
        self.assertEqual(found[0]["key"], "instagram:DWyhon9stbu")
        stored = json.loads((viral.root() / "added.json").read_text(encoding="utf-8"))
        self.assertIn("instagram:DWyhon9stbu", stored)
        self.assertTrue(viral.eligible(found[0], "reel"))
        self.assertFalse(viral.eligible(found[0], "youtube"))


if __name__ == "__main__":
    unittest.main()
