import os
import sys
import tempfile
import threading
import unittest
from datetime import date, timedelta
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

    def test_short_marker_matches_short_and_shorts_hashtags_only(self):
        self.assertTrue(api._has_short_tag({"snippet": {"title": "Clip #Shorts", "description": ""}}))
        self.assertTrue(api._has_short_tag({"snippet": {"title": "Clip", "description": "#short"}}))
        self.assertFalse(api._has_short_tag({"snippet": {"title": "Clip #shortstuff", "description": ""}}))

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
                {"id": "a", "snippet": {"title": "Video A", "description": "", "liveBroadcastContent": "none", "publishedAt": "2025-01-01T00:00:00Z"}, "contentDetails": {"duration": "PT1M"}},
                {"id": "b", "snippet": {"title": "Video B", "description": "", "liveBroadcastContent": "none", "publishedAt": "2025-01-03T00:00:00Z"}, "contentDetails": {"duration": "PT2M"}},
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
        self.assertEqual(result.status, api.STATUS_PARTIAL)
        self.assertEqual(result.channel_title, "Fixture Channel")
        self.assertEqual([video.upload_date for video in result.videos], [date(2025, 1, 3)])
        self.assertEqual([video.duration_seconds for video in result.videos], [120])
        self.assertEqual(result.error_code, "ELIGIBLE_SAMPLE_BELOW_TARGET")
        self.assertEqual([call[0] for call in fake.calls], ["channels", "playlistItems", "videos"])

    def test_missing_video_details_are_unknown_and_partial(self):
        class PartialAPI(FakeAPI):
            def _get(self, resource, params, *, quota_cost=1, search=False):
                self.calls.append((resource, params))
                if resource == "videos":
                    return {"items": [{"id": "a", "snippet": {"title": "Video A", "description": "", "liveBroadcastContent": "none", "publishedAt": "2025-01-01T00:00:00Z"}, "contentDetails": {"duration": "PT2M"}}]}
                if resource == "channels":
                    return {"items": [{"snippet": {"title": "Fixture"}, "contentDetails": {"relatedPlaylists": {"uploads": "UUfixture"}}}]}
                return {"items": [
                    {"snippet": {"title": "Video A", "resourceId": {"videoId": "a"}}},
                    {"snippet": {"title": "Video B", "resourceId": {"videoId": "b"}}},
                ]}
        result = PartialAPI().scan_channel(api.ChannelEntry("Fixture", "https://youtube.com/@fixture"))
        self.assertEqual(result.status, api.STATUS_PARTIAL)
        self.assertEqual(result.videos[0].upload_date, date(2025, 1, 1))
        self.assertEqual([video.video_id for video in result.videos], ["a"])
        self.assertEqual(result.error_code, "VIDEO_DURATION_MISSING")
        self.assertEqual(result.failed_video_ids, [])

    def test_legacy_c_url_failure_requests_verified_url_without_guessing_id(self):
        class SearchAPI(FakeAPI):
            def _get(self, resource, params, *, quota_cost=1, search=False):
                self.calls.append((resource, params))
                if resource == "search":
                    return {"items": []}
                raise AssertionError("Must not guess or request a channel ID")

        client = SearchAPI()
        with self.assertRaises(api.YouTubeAPIError) as caught:
            client._resolve_channel(api.ChannelEntry("Just Rolled In", "https://youtube.com/c/JustRolledIn"), None)
        self.assertEqual(caught.exception.code, "AMBIGUOUS_LEGACY_CHANNEL_URL")
        self.assertIn("No channel ID was assumed", caught.exception.message)
        self.assertEqual([call[0] for call in client.calls], ["search"])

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
            summary_text = summary.read_text(encoding="utf-8")
            self.assertIn("[Fixture](https://youtube.com/@fixture)", summary_text)
            self.assertIn("Weighted avg duration", summary_text)
            self.assertIn("Recent median duration", summary_text)
            self.assertEqual(len(summary_text.strip().splitlines()), 3)
            self.assertNotIn("Videos analyzed", summary_text)
            self.assertIn("YouTube Data API v3 `snippet.publishedAt`", videos.read_text(encoding="utf-8"))
            self.assertIn("2025-01-01", videos.read_text(encoding="utf-8"))

    def test_cadence_labels_are_human_readable_for_fast_and_slow_channels(self):
        self.assertEqual(api._cadence_label(7.0), "About once a week (weighted mean gap 7.0 days)")
        self.assertEqual(api._cadence_label(14.0), "About once every two weeks (weighted mean gap 14.0 days)")
        self.assertEqual(api._cadence_label(45.0), "About every 45 days (weighted mean gap 45.0 days)")

    def test_candidate_limits_follow_short_share_bands(self):
        cases = [
            (0.0, 100), (0.299, 100), (0.30, 120), (0.40, 140),
            (0.50, 150), (0.60, 160), (0.70, 170), (0.80, 180), (1.0, 180),
        ]
        for share, expected in cases:
            with self.subTest(share=share):
                self.assertEqual(api.YouTubeDataAPI._candidate_limit(share), expected)

    def test_collects_100_eligible_videos_and_excludes_under_65(self):
        class SampleAPI(FakeAPI):
            def __init__(self):
                super().__init__()
                self.items = []
                for i in range(200):
                    self.items.append({
                        "snippet": {"title": f"Video {i}", "resourceId": {"videoId": f"v{i}"}},
                    })

            def _get(self, resource, params, *, quota_cost=1, search=False):
                self.calls.append((resource, dict(params)))
                if resource == "channels":
                    return {"items": [{"id": "UCfixture", "snippet": {"title": "Fixture"}, "contentDetails": {"relatedPlaylists": {"uploads": "UUfixture"}}}]}
                if resource == "playlistItems":
                    start = int(params.get("pageToken", "0"))
                    count = int(params["maxResults"])
                    chosen = self.items[start:start + count]
                    next_start = start + len(chosen)
                    response = {"items": chosen}
                    if next_start < len(self.items):
                        response["nextPageToken"] = str(next_start)
                    return response
                if resource == "videos":
                    result = []
                    for video_id in params["id"].split(","):
                        i = int(video_id[1:])
                        seconds = 50 if i < 40 else (100 if i < 70 or 100 <= i < 140 else 240)
                        result.append({
                            "id": video_id,
                            "snippet": {"title": f"Video {i}", "description": "", "liveBroadcastContent": "none", "publishedAt": (date(2026, 1, 1) - timedelta(days=i)).isoformat() + "T00:00:00Z"},
                            "contentDetails": {"duration": f"PT{seconds}S"},
                        })
                    return {"items": result}
                raise AssertionError(resource)

        result = SampleAPI().scan_channel(api.ChannelEntry("Fixture", "https://youtube.com/@fixture"))
        self.assertEqual(result.candidate_limit, 170)  # 70% of the initial 100 are under 180 seconds.
        self.assertEqual(result.candidate_count, 140)
        self.assertEqual(len(result.videos), 100)
        self.assertTrue(all(video.duration_seconds >= 65 for video in result.videos))
        self.assertEqual(result.status, api.STATUS_OK)
        self.assertEqual(result.videos[0].analysis_weight, 2.0)  # 4x recency × 0.5 short-duration weight.
        self.assertEqual(result.videos[-1].analysis_weight, 0.5)

    def test_live_and_tagged_short_candidates_are_excluded(self):
        class ClassifiedAPI(FakeAPI):
            def _get(self, resource, params, *, quota_cost=1, search=False):
                self.calls.append((resource, params))
                if resource == "channels":
                    return {"items": [{"id": "UCfixture", "snippet": {"title": "Fixture"}, "contentDetails": {"relatedPlaylists": {"uploads": "UUfixture"}}}]}
                if resource == "playlistItems":
                    return {"items": [
                        {"snippet": {"title": "Tiny", "resourceId": {"videoId": "tiny"}}},
                        {"snippet": {"title": "#Short demo", "resourceId": {"videoId": "short"}}},
                        {"snippet": {"title": "Replay", "resourceId": {"videoId": "live"}}},
                        {"snippet": {"title": "Long form", "resourceId": {"videoId": "long"}}},
                    ]}
                if resource == "videos":
                    records = {
                        "tiny": ("PT60S", {}, "Tiny"),
                        "short": ("PT2M", {}, "#Short demo"),
                        "live": ("PT3M", {"actualStartTime": "2025-01-02T00:00:00Z", "actualEndTime": "2025-01-02T00:03:00Z"}, "Replay"),
                        "long": ("PT4M", {}, "Long form"),
                    }
                    return {"items": [
                        {"id": video_id, "snippet": {"title": title, "description": "", "publishedAt": "2025-01-02T00:00:00Z", "liveBroadcastContent": "none"},
                         "contentDetails": {"duration": duration}, "liveStreamingDetails": live_data}
                        for video_id, (duration, live_data, title) in records.items()
                    ]}
                raise AssertionError(resource)

        result = ClassifiedAPI().scan_channel(api.ChannelEntry("Fixture", "https://youtube.com/@fixture"))
        self.assertEqual([video.video_id for video in result.videos], ["long"])
        self.assertEqual(result.excluded_under_65, 1)
        self.assertEqual(result.excluded_tagged_shorts, 1)
        self.assertEqual(result.excluded_live, 1)

    def test_recent_medians_use_latest_twenty_and_require_fifteen(self):
        videos = [
            api.VideoInfo(str(i), str(i), "", date(2025, 1, 1) + timedelta(days=i * 2), i * 10)
            for i in range(20)
        ]
        self.assertEqual(api._recent_median_duration(videos), 95.0)
        self.assertEqual(api._recent_median_gap(videos), 2.0)
        self.assertIsNone(api._recent_median_duration(videos[:14]))
        self.assertIsNone(api._recent_median_gap(videos[:14]))

    def test_previous_api_report_rows_reuse_exact_dates_and_durations(self):
        entry = api.ChannelEntry("Fixture", "https://www.youtube.com/@fixture")
        result = api.ChannelResult(
            entry=entry,
            channel_id="UCfixture",
            channel_title="Fixture",
            videos=[api.VideoInfo("a", "A | [Title]", "https://youtube.com/watch?v=a", date(2025, 1, 1), 125)],
        )
        with tempfile.TemporaryDirectory() as tmp:
            _, videos_path = api.write_reports([result], tmp, "channels.md")
            cached = api.load_cached_videos(videos_path, [entry])
        rows = cached[api._channel_match_key(entry.url)]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0].video_id, rows[0].upload_date, rows[0].duration_seconds), ("a", date(2025, 1, 1), 125))
        self.assertEqual(rows[0].title, "A | [Title]")

    def test_duration_cutoff_is_inclusive_at_65_and_weight_changes_at_150(self):
        class BoundaryAPI(FakeAPI):
            def _get(self, resource, params, *, quota_cost=1, search=False):
                self.calls.append((resource, params))
                if resource == "channels":
                    return {"items": [{"id": "UCfixture", "snippet": {"title": "Fixture"}, "contentDetails": {"relatedPlaylists": {"uploads": "UUfixture"}}}]}
                if resource == "playlistItems":
                    return {"items": [
                        {"snippet": {"title": "64 sec", "resourceId": {"videoId": "x64"}}},
                        {"snippet": {"title": "65 sec", "resourceId": {"videoId": "x65"}}},
                        {"snippet": {"title": "150 sec", "resourceId": {"videoId": "x150"}}},
                    ]}
                if resource == "videos":
                    return {"items": [
                        {"id": "x64", "snippet": {"title": "64 sec", "description": "", "liveBroadcastContent": "none", "publishedAt": "2025-01-01T00:00:00Z"}, "contentDetails": {"duration": "PT64S"}},
                        {"id": "x65", "snippet": {"title": "65 sec", "description": "", "liveBroadcastContent": "none", "publishedAt": "2025-01-03T00:00:00Z"}, "contentDetails": {"duration": "PT65S"}},
                        {"id": "x150", "snippet": {"title": "150 sec", "description": "", "liveBroadcastContent": "none", "publishedAt": "2025-01-02T00:00:00Z"}, "contentDetails": {"duration": "PT2M30S"}},
                    ]}
                raise AssertionError(resource)

        result = BoundaryAPI().scan_channel(api.ChannelEntry("Fixture", "https://youtube.com/@fixture"))
        self.assertEqual([video.video_id for video in result.videos], ["x65", "x150"])
        self.assertEqual([video.analysis_weight for video in result.videos], [2.0, 4.0])

    def test_legacy_app_reports_reuse_only_exact_metadata_rows(self):
        entry = api.ChannelEntry("Fixture", "https://youtube.com/@fixture")
        with tempfile.TemporaryDirectory() as tmp:
            summary = Path(tmp) / "channel_summaries.md"
            videos = Path(tmp) / "all_videos.md"
            marker = "Upload date source: Exact per-video metadata"
            summary.write_text(f"# Summary\n- {marker}\n", encoding="utf-8")
            videos.write_text(
                f"# All Videos\n- {marker}\n## Fixture\nChannel: {entry.url}\n\n"
                "| # | Date | Duration | Title | Link |\n|---|---|---|---|---|\n"
                "| 1 | 2025-01-03 | 2:05 | Prior video | https://www.youtube.com/watch?v=legacy123 |\n",
                encoding="utf-8",
            )
            cache = api.load_cached_videos(videos, [entry])
            videos.write_text(videos.read_text(encoding="utf-8").replace(marker, "relative age"), encoding="utf-8")
            untrusted = api.load_cached_videos(videos, [entry])
        imported = cache[api._channel_match_key(entry.url)]
        self.assertEqual((imported[0].video_id, imported[0].upload_date, imported[0].duration_seconds), ("legacy123", date(2025, 1, 3), 125))
        self.assertEqual(untrusted, {})

    def test_cached_rows_still_fetch_video_metadata_for_live_and_shorts_classification(self):
        entry = api.ChannelEntry("Fixture Channel", "https://www.youtube.com/@fixture")
        fake = FakeAPI()
        cached = [
            api.VideoInfo("a", "Video A", "https://youtube.com/watch?v=a", date(2025, 1, 1), 60),
            api.VideoInfo("b", "Video B", "https://youtube.com/watch?v=b", date(2025, 1, 3), 120),
        ]
        result = fake.scan_channel(entry, cached_videos=cached)
        self.assertEqual(result.status, api.STATUS_PARTIAL)
        self.assertEqual([video.video_id for video in result.videos], ["b"])
        self.assertIn("videos", [call[0] for call in fake.calls])
        self.assertFalse(result.videos[0].is_live)
        self.assertFalse(result.videos[0].has_short_marker)

    def test_weighted_summary_is_a_single_hyperlinked_table(self):
        entry = api.ChannelEntry("Fixture", "https://www.youtube.com/@fixture")
        videos = [
            api.VideoInfo("a", "A", "https://youtube.com/watch?v=a", date(2025, 1, 1), 100, 2.0),
            api.VideoInfo("b", "B", "https://youtube.com/watch?v=b", date(2025, 1, 8), 300, 1.0),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            summary, _ = api.write_reports([api.ChannelResult(entry=entry, videos=videos, channel_title="Fixture")], tmp, "channels.md")
            text = summary.read_text(encoding="utf-8")
        self.assertEqual(len(text.strip().splitlines()), 3)
        self.assertIn("[Fixture](https://www.youtube.com/@fixture)", text)
        self.assertNotIn("exact dates", text.lower())
        self.assertNotIn("| Videos |", text)
        self.assertIn("2:47", text)  # (100s × 2 + 300s × 1) / 3, rounded for display.
        self.assertIn("Weighted mean 7.0d", text)



if __name__ == "__main__":
    unittest.main()
