"""Tests for the weighted recency analysis."""

import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import analyzer_core as core


def make_videos(count, start=date(2026, 12, 1), step_days=2, duration=600):
    """Build `count` videos, newest first, `step_days` apart."""
    videos = []
    for i in range(count):
        videos.append(
            core.VideoInfo(
                video_id=f"vid{i}",
                title=f"Video {i}",
                url=f"https://www.youtube.com/watch?v=vid{i}",
                upload_date=start - timedelta(days=i * step_days),
                duration_seconds=duration,
            )
        )
    return videos


class TestAssignWeights(unittest.TestCase):
    def test_group_boundaries(self):
        videos = make_videos(100)
        weighted = core.assign_weights(videos)
        self.assertEqual(len(weighted), 100)
        # 15 x weight 4
        self.assertTrue(all(w == 4 for _, w in weighted[0:15]))
        # 30 x weight 3
        self.assertTrue(all(w == 3 for _, w in weighted[15:45]))
        # 30 x weight 2
        self.assertTrue(all(w == 2 for _, w in weighted[45:75]))
        # 25 x weight 1
        self.assertTrue(all(w == 1 for _, w in weighted[75:100]))

    def test_fewer_than_100_videos(self):
        videos = make_videos(10)
        weighted = core.assign_weights(videos)
        self.assertEqual(len(weighted), 10)
        self.assertTrue(all(w == 4 for _, w in weighted))

    def test_empty_list(self):
        self.assertEqual(core.assign_weights([]), [])


class TestWeightedStats(unittest.TestCase):
    def test_weighted_average_duration(self):
        # 15 videos of 100s (weight 4) + 30 videos of 200s (weight 3)
        videos = []
        for i in range(15):
            videos.append(
                core.VideoInfo(f"a{i}", "A", "u", date(2026, 12, 1), 100)
            )
        for i in range(30):
            videos.append(
                core.VideoInfo(f"b{i}", "B", "u", date(2026, 11, 1), 200)
            )
        stats = core.compute_weighted_stats(videos)
        expected = (15 * 4 * 100 + 30 * 3 * 200) / (15 * 4 + 30 * 3)
        self.assertAlmostEqual(stats.weighted_avg_duration_seconds, expected)
        self.assertEqual(stats.videos_with_duration, 45)

    def test_publish_interval(self):
        # Videos exactly 4 days apart -> interval must be 4.0 days.
        videos = make_videos(20, step_days=4)
        stats = core.compute_weighted_stats(videos)
        self.assertTrue(stats.sufficient_for_interval)
        self.assertAlmostEqual(stats.weighted_avg_interval_days, 4.0)
        self.assertAlmostEqual(stats.median_interval_days, 4.0)

    def test_weekday_pattern(self):
        # All videos on Mondays (2026-11-30 is a Monday).
        videos = []
        base = date(2026, 11, 30)
        self.assertEqual(base.weekday(), 0)
        for i in range(10):
            videos.append(
                core.VideoInfo(
                    f"m{i}", "M", "u", base - timedelta(days=7 * i), 300
                )
            )
        stats = core.compute_weighted_stats(videos)
        self.assertTrue(stats.sufficient_for_weekday)
        self.assertEqual(stats.top_weekdays[0], "Monday")
        self.assertGreater(stats.weekday_scores["Monday"], 0)
        self.assertEqual(stats.weekday_scores["Tuesday"], 0.0)

    def test_insufficient_data_is_reported_honestly(self):
        videos = make_videos(1)
        stats = core.compute_weighted_stats(videos)
        self.assertFalse(stats.sufficient_for_interval)
        self.assertIsNone(stats.weighted_avg_interval_days)
        self.assertFalse(stats.sufficient_for_weekday)
        self.assertTrue(any("cannot be estimated" in n for n in stats.notes))

    def test_undated_videos_excluded_from_date_analysis(self):
        videos = make_videos(10)
        videos.append(core.VideoInfo("x", "X", "u", None, 120))
        stats = core.compute_weighted_stats(videos)
        self.assertEqual(stats.total_videos, 11)
        self.assertEqual(stats.dated_videos, 10)
        self.assertEqual(stats.undated_videos, 1)
        self.assertTrue(any("excluded from date-based" in n for n in stats.notes))

    def test_missing_durations(self):
        videos = make_videos(10)
        for v in videos:
            v.duration_seconds = None
        stats = core.compute_weighted_stats(videos)
        self.assertIsNone(stats.weighted_avg_duration_seconds)
        self.assertEqual(stats.videos_with_duration, 0)
        self.assertTrue(any("No duration data" in n for n in stats.notes))

    def test_group_counts(self):
        videos = make_videos(100)
        stats = core.compute_weighted_stats(videos)
        self.assertEqual(stats.group_counts, {4: 15, 3: 30, 2: 30, 1: 25})

    def test_empty_channel(self):
        stats = core.compute_weighted_stats([])
        self.assertEqual(stats.total_videos, 0)
        self.assertFalse(stats.sufficient_for_interval)
        self.assertFalse(stats.sufficient_for_weekday)


class TestFormatting(unittest.TestCase):
    def test_format_duration(self):
        self.assertEqual(core.format_duration(None), "Unknown")
        self.assertEqual(core.format_duration(45), "45s")
        self.assertEqual(core.format_duration(754), "12m 34s")
        self.assertEqual(core.format_duration(3723), "1h 02m 03s")

    def test_format_duration_table(self):
        self.assertEqual(core.format_duration_table(None), "Unknown")
        self.assertEqual(core.format_duration_table(862), "14:22")
        self.assertEqual(core.format_duration_table(3723), "1:02:03")

    def test_format_date(self):
        self.assertEqual(core.format_date(None), "Unknown")
        self.assertEqual(core.format_date(date(2026, 12, 20)), "2026-12-20")

    def test_format_interval(self):
        self.assertEqual(core.format_interval(None), "Unknown")
        self.assertEqual(core.format_interval(3.24), "3.2 days")
        self.assertEqual(core.format_interval(0.5), "12.0 hours")

    def test_escape_md(self):
        self.assertEqual(core.escape_md("a|b\nc"), "a\\|b c")


if __name__ == "__main__":
    unittest.main()
