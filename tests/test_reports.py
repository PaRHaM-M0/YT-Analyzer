"""Tests for Markdown report generation (exactly two files)."""

import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import analyzer_core as core


def make_results():
    ok_entry = core.ChannelEntry(
        name="Good Channel",
        url="https://www.youtube.com/@good",
        category="Educational",
        interest_rate="High",
        handle="@good",
    )
    ok = core.ChannelResult(entry=ok_entry, status=core.STATUS_OK)
    ok.channel_title = "Good Channel"
    ok.videos = [
        core.VideoInfo(
            "v1", "First | Video", "https://www.youtube.com/watch?v=v1",
            date(2026, 12, 18), 754,
        ),
        core.VideoInfo(
            "v2", "Second Video", "https://www.youtube.com/watch?v=v2",
            date(2026, 12, 11), 3723,
        ),
        core.VideoInfo(
            "v3", "Undated Video", "https://www.youtube.com/watch?v=v3",
            None, None,
        ),
    ]

    bad_entry = core.ChannelEntry(
        name="Blocked Channel",
        url="https://www.youtube.com/@blocked",
        category="Entertainment",
        interest_rate="Medium",
        handle="@blocked",
    )
    bad = core.ChannelResult(entry=bad_entry, status=core.STATUS_ERROR)
    bad.error_code = "LOGIN_REQUIRED"
    bad.error_message = "YouTube requires sign-in (anti-bot check)."

    return [ok, bad]


class TestReports(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)
        self.results = make_results()

    def tearDown(self):
        self.tmp.cleanup()

    def test_exactly_two_files_created(self):
        summaries = core.write_channel_summaries(
            self.results, self.out, source_name="channels.md"
        )
        videos = core.write_all_videos(self.results, self.out)
        self.assertEqual(summaries.name, "channel_summaries.md")
        self.assertEqual(videos.name, "all_videos.md")
        files = sorted(p.name for p in self.out.iterdir())
        self.assertEqual(files, ["all_videos.md", "channel_summaries.md"])

    def test_summaries_content(self):
        path = core.write_channel_summaries(
            self.results, self.out, source_name="channels.md"
        )
        text = path.read_text(encoding="utf-8")
        self.assertIn("# YouTube Channel Summaries", text)
        self.assertIn("Source file: channels.md", text)
        self.assertIn("Channels in list: 2", text)
        self.assertIn("Channels scanned OK: 1", text)
        self.assertIn("Channels with errors: 1", text)
        self.assertIn("Total videos collected: 3", text)
        self.assertIn("Good Channel", text)
        self.assertIn("LOGIN_REQUIRED", text)
        self.assertIn("ERROR", text)
        # Weighted average duration must be present (not Unknown).
        self.assertNotIn("Weighted average duration: Unknown", text)

    def test_all_videos_content(self):
        path = core.write_all_videos(self.results, self.out)
        text = path.read_text(encoding="utf-8")
        self.assertIn("# All Videos", text)
        self.assertIn("## Good Channel", text)
        self.assertIn("2026-12-18", text)
        self.assertIn("12:34", text)
        self.assertIn("1:02:03", text)
        # Pipe in the title must be escaped for Markdown tables.
        self.assertIn("First \\| Video", text)
        # Missing values are explicitly Unknown.
        self.assertIn("Unknown", text)
        # Error channel is listed with its error.
        self.assertIn("## Blocked Channel", text)
        self.assertIn("No videos collected", text)
        self.assertIn("LOGIN_REQUIRED", text)

    def test_output_dir_created(self):
        nested = self.out / "deep" / "reports"
        core.write_channel_summaries(self.results, nested)
        self.assertTrue((nested / "channel_summaries.md").exists())


if __name__ == "__main__":
    unittest.main()
