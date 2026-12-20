"""Tests for the Markdown channel-list parser."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import analyzer_core as core

SAMPLE = os.path.join(os.path.dirname(__file__), "sample_channels.md")


class TestParseChannelsFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entries, cls.stats = core.parse_channels_file(SAMPLE)
        cls.by_name = {e.name: e for e in cls.entries}

    def test_finds_all_unique_channels(self):
        # 10 lines in the fixture, minus 1 duplicate, minus 1 non-YouTube.
        self.assertEqual(len(self.entries), 8)
        self.assertEqual(self.stats.channels_found, 8)
        self.assertEqual(self.stats.duplicates_skipped, 1)
        self.assertEqual(self.stats.non_channel_urls_skipped, 1)

    def test_standard_entry_fields(self):
        entry = self.by_name["James Windsor Photography"]
        self.assertEqual(entry.url, "https://www.youtube.com/@jamiewindsor")
        self.assertEqual(entry.category, "Educational")
        self.assertEqual(entry.interest_rate, "Very High")
        self.assertEqual(entry.handle, "@jamiewindsor")

    def test_c_url_handle(self):
        entry = self.by_name["Just Rolled In"]
        self.assertEqual(entry.handle, "JustRolledIn")
        self.assertEqual(entry.category, "Entertainment")

    def test_channel_id_url(self):
        entry = self.by_name["Some Channel"]
        self.assertEqual(entry.handle, "UC1234567890abcdef")

    def test_markdown_link_format(self):
        entry = self.by_name["Markdown Link Channel"]
        self.assertEqual(entry.url, "https://www.youtube.com/@MarkdownLink")
        self.assertEqual(entry.category, "Entertainment")

    def test_bare_url_format(self):
        entry = self.by_name["@bareurlchannel"]
        self.assertEqual(entry.url, "https://www.youtube.com/@bareurlchannel")
        self.assertEqual(entry.interest_rate, "Rarely")

    def test_category_from_section_header_when_no_purpose(self):
        entry = self.by_name["No Purpose Line"]
        self.assertEqual(entry.category, "Entertainment")
        self.assertEqual(entry.interest_rate, "Medium")

    def test_duplicate_is_case_insensitive(self):
        names = [e.name for e in self.entries]
        self.assertNotIn("Duplicate Entry", names)
        self.assertIn("James Windsor Photography", names)

    def test_non_youtube_url_skipped(self):
        names = [e.name for e in self.entries]
        self.assertNotIn("Not A Channel", names)

    def test_line_numbers_recorded(self):
        entry = self.by_name["James Windsor Photography"]
        self.assertGreater(entry.line_number, 0)


    def test_youtube_video_urls_are_not_misread_as_channels(self):
        with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8", delete=False) as handle:
            handle.write(
                "1. **Actual channel** - https://www.youtube.com/@actual\n"
                "2. **Video link** - https://www.youtube.com/watch?v=abc123\n"
                "3. **Short link** - https://youtu.be/abc123\n"
            )
            path = handle.name
        try:
            entries, stats = core.parse_channels_file(path)
        finally:
            os.unlink(path)
        self.assertEqual([entry.name for entry in entries], ["Actual channel"])
        self.assertEqual(stats.non_channel_urls_skipped, 2)


class TestVideosTabUrl(unittest.TestCase):
    def test_appends_videos_tab(self):
        self.assertEqual(
            core.videos_tab_url("https://www.youtube.com/@handle"),
            "https://www.youtube.com/@handle/videos",
        )
        self.assertEqual(
            core.videos_tab_url("https://www.youtube.com/c/Name/"),
            "https://www.youtube.com/c/Name/videos",
        )
        self.assertEqual(
            core.videos_tab_url("https://www.youtube.com/channel/UCabc"),
            "https://www.youtube.com/channel/UCabc/videos",
        )

    def test_normalizes_channel_tabs_to_videos(self):
        self.assertEqual(
            core.videos_tab_url("https://www.youtube.com/@handle/videos"),
            "https://www.youtube.com/@handle/videos",
        )
        self.assertEqual(
            core.videos_tab_url("https://www.youtube.com/@handle/shorts"),
            "https://www.youtube.com/@handle/videos",
        )
        self.assertEqual(
            core.videos_tab_url("https://www.youtube.com/@handle/about"),
            "https://www.youtube.com/@handle/videos",
        )

    def test_strips_query_string(self):
        self.assertEqual(
            core.videos_tab_url("https://www.youtube.com/@handle?sub_confirmation=1"),
            "https://www.youtube.com/@handle/videos",
        )


class TestEntryVideosUrl(unittest.TestCase):
    def test_entry_videos_url_property(self):
        entry = core.ChannelEntry(
            name="X", url="https://www.youtube.com/@x", handle="@x"
        )
        self.assertEqual(entry.videos_url, "https://www.youtube.com/@x/videos")


if __name__ == "__main__":
    unittest.main()
