import os
import sys
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import youtube_api_core as api


class TestParsers(unittest.TestCase):
    def test_published_at_normalizes_to_utc_calendar_day(self):
        self.assertEqual(api.parse_published_at("2025-01-02T01:00:00+02:00"), date(2025, 1, 1))
        self.assertIsNone(api.parse_published_at("about a month ago"))

    def test_iso_duration(self):
        self.assertEqual(api.parse_iso_duration("PT1H2M3S"), 3723)
        self.assertEqual(api.parse_iso_duration("PT45S"), 45)
        self.assertIsNone(api.parse_iso_duration("unknown"))

    def test_markdown_parser_supports_handles_and_channel_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "channels.md"
            path.write_text(
                "## Tech\n1. **Example** - https://youtube.com/@Example\n   Interest Rate: High\n"
                "- [ID Channel](https://www.youtube.com/channel/UC1234567890123456789012)\n",
                encoding="utf-8",
            )
            entries, stats = api.parse_channels_file(path)
        self.assertEqual([entry.name for entry in entries], ["Example", "ID Channel"])
        self.assertEqual(entries[0].category, "Tech")
        self.assertEqual(entries[0].interest_rate, "High")
        self.assertEqual(stats.channels_found, 2)


class FakeAPI(api.YouTubeDataAPI):
    def __init__(self):
        super().__init__("not-logged-or-persisted")
        self.calls = []

    def _get(self, resource, params, *, quota_cost=1, search=False):
        self.calls.append((resource, params))
        if resource == "channels":
            return {"items": [{"id": "UCfixture", "snippet": {"title": "Fixture Channel"}, "contentDetails": {"relatedPlaylists": {"uploads": "UUfixture"}}}]}
        if resource == "playlistItems":
            return {"items": [
                {"snippet": {"title": "Video A", "resourceId": {"videoId": "a"}}},
                {"snippet": {"title": "Video B", "resourceId": {"videoId": "b"}}},
            ]}
        if resource == "videos":
            return {"items": [
                {"id": "a", "snippet": {"title": "Video A", "publishedAt": "2025-01-01T00:00:00Z"}, "contentDetails": {"duration": "PT1M"}},
                {"id": "b", "snippet": {"title": "Video B", "publishedAt": "2025-01-03T00:00:00Z"}, "contentDetails": {"duration": "PT2M"}},
            ]}
        raise AssertionError(resource)


class TestApiScan(unittest.TestCase):
    def test_api_edition_source_has_no_yt_dlp_or_old_core_import(self):
        source = Path(api.__file__).read_text(encoding="utf-8")
        app_source = Path(__file__).resolve().parents[1] / "src" / "yt_api_analyzer.py"
        app_source = app_source.read_text(encoding="utf-8")
        self.assertNotIn("import yt_dlp", source + app_source)
        self.assertNotIn("import analyzer_core", source + app_source)

    def test_scans_public_dates_and_durations_without_yt_dlp(self):
        entry = api.ChannelEntry("Fixture Channel", "https://www.youtube.com/@fixture")
        fake = FakeAPI()
        result = fake.scan_channel(entry)
        self.assertEqual(result.status, api.STATUS_OK)
        self.assertEqual(result.channel_title, "Fixture Channel")
        self.assertEqual([video.upload_date for video in result.videos], [date(2025, 1, 3), date(2025, 1, 1)])
        self.assertEqual([video.duration_seconds for video in result.videos], [120, 60])
        self.assertEqual([call[0] for call in fake.calls], ["channels", "playlistItems", "videos"])

    def test_missing_video_details_are_unknown_and_partial(self):
        class PartialAPI(FakeAPI):
            def _get(self, resource, params, *, quota_cost=1, search=False):
                self.calls.append((resource, params))
                if resource == "videos":
                    return {"items": [{"id": "a", "snippet": {"title": "Video A", "publishedAt": "2025-01-01T00:00:00Z"}}]}
                if resource == "channels":
                    return {"items": [{"snippet": {"title": "Fixture"}, "contentDetails": {"relatedPlaylists": {"uploads": "UUfixture"}}}]}
                return {"items": [
                    {"snippet": {"title": "Video A", "resourceId": {"videoId": "a"}}},
                    {"snippet": {"title": "Video B", "resourceId": {"videoId": "b"}}},
                ]}
        result = PartialAPI().scan_channel(api.ChannelEntry("Fixture", "https://youtube.com/@fixture"))
        self.assertEqual(result.status, api.STATUS_PARTIAL)
        self.assertEqual(result.videos[0].upload_date, date(2025, 1, 1))
        self.assertIsNone(next(video.upload_date for video in result.videos if video.video_id == "b"))
        self.assertEqual(result.failed_video_ids, ["b"])

    def test_api_error_classification(self):
        error = api._parse_api_error({"error": {"message": "Quota full", "errors": [{"reason": "quotaExceeded"}]}}, 403)
        self.assertEqual(error.code, "QUOTA_EXCEEDED")

    def test_reports_identify_api_source(self):
        result = api.ChannelResult(
            entry=api.ChannelEntry("Fixture", "https://youtube.com/@fixture"),
            videos=[api.VideoInfo("a", "A", "https://youtube.com/watch?v=a", date(2025, 1, 1), 60)],
            status=api.STATUS_OK,
            channel_title="Fixture",
        )
        with tempfile.TemporaryDirectory() as tmp:
            summary, videos = api.write_reports([result], tmp, "channels.md")
            self.assertIn("YouTube Data API v3 `snippet.publishedAt`", summary.read_text(encoding="utf-8"))
            self.assertIn("2025-01-01", videos.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
