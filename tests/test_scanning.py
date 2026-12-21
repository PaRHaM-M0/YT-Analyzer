"""Offline scanner tests using a fake yt-dlp implementation."""

import os
import sys
import threading
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import analyzer_core as core


class FakeYDL:
    calls = []
    mode = "success"

    def __init__(self, options):
        self.options = options
        self.logger = options["logger"]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def extract_info(self, url, download=False):
        self.calls.append((url, download, dict(self.options)))
        if url.endswith("/videos"):
            if self.mode == "bot":
                self.logger.error("Sign in to confirm you're not a bot")
                return None
            now = int(datetime.now(timezone.utc).timestamp())
            count = 120 if self.mode == "oversized" else 3
            return {
                "title": "Fixture Channel",
                "entries": [
                    {
                        "id": f"video-{index}",
                        "title": f"Video {index}",
                        "duration": 60 + index,
                        # This is deliberately misleading; flat timestamps are ignored.
                        "timestamp": now - index * 86_400,
                        "url": f"https://www.youtube.com/watch?v=video-{index}",
                    }
                    for index in range(count)
                ],
            }
        if self.mode == "rate_limit_on_video":
            self.logger.error("HTTP Error 429: Too Many Requests")
            return None
        if self.mode == "login_required_on_video":
            self.logger.error("Sign in to confirm you're not a bot")
            return None
        video_id = url.split("v=", 1)[-1]
        video_index = int(video_id.rsplit("-", 1)[-1])
        exact_date = date(2025, 1, 10) + timedelta(days=video_index)
        return {
            "id": video_id,
            "title": f"Detailed {video_id}",
            "upload_date": exact_date.strftime("%Y%m%d"),
            "timestamp": datetime(exact_date.year, exact_date.month, exact_date.day, tzinfo=timezone.utc).timestamp(),
            "duration": 600 + video_index,
        }


class TestScanChannel(unittest.TestCase):
    def setUp(self):
        FakeYDL.calls = []
        FakeYDL.mode = "success"
        self.patcher = patch.object(core.yt_dlp, "YoutubeDL", FakeYDL)
        self.patcher.start()
        self.available = patch.object(core, "YTDLP_AVAILABLE", True)
        self.available.start()
        self.addCleanup(self.patcher.stop)
        self.addCleanup(self.available.stop)
        self.entry = core.ChannelEntry(
            name="Fixture",
            url="https://www.youtube.com/@fixture",
            handle="@fixture",
        )

    def test_scan_uses_exact_per_video_metadata_without_downloading_media(self):
        result = core.scan_channel(self.entry)
        self.assertEqual(result.status, core.STATUS_OK)
        self.assertEqual(len(result.videos), 3)
        self.assertEqual(len(FakeYDL.calls), 4)  # one channel listing plus three exact per-video lookups
        url, download, options = FakeYDL.calls[0]
        self.assertEqual(url, "https://www.youtube.com/@fixture/videos")
        self.assertFalse(download)
        self.assertEqual(options["extract_flat"], "in_playlist")
        self.assertTrue(options["skip_download"])
        self.assertNotIn("extractor_args", options)
        self.assertEqual(options["sleep_interval_requests"], core.REQUEST_SLEEP_INTERVAL_SECONDS)
        self.assertEqual(result.videos[0].upload_date, date(2025, 1, 12))
        self.assertEqual(result.videos[0].duration_seconds, 602)
        self.assertTrue(result.exact_dates_verified)
        self.assertTrue(all(not call[1] for call in FakeYDL.calls))

    def test_rate_limit_stops_remaining_video_lookups_and_tracks_them_for_retry(self):
        FakeYDL.mode = "rate_limit_on_video"
        result = core.scan_channel(self.entry)
        self.assertEqual(result.status, core.STATUS_PARTIAL)
        self.assertEqual(result.error_code, "RATE_LIMIT")
        self.assertFalse(result.exact_dates_verified)
        self.assertEqual(len(FakeYDL.calls), 2)  # channel list plus first video only
        self.assertEqual(set(result.failed_video_ids), {"video-0", "video-1", "video-2"})

    def test_login_challenge_stops_remaining_video_lookups_and_tracks_them_for_retry(self):
        FakeYDL.mode = "login_required_on_video"
        result = core.scan_channel(self.entry)
        self.assertEqual(result.status, core.STATUS_PARTIAL)
        self.assertEqual(result.error_code, "LOGIN_REQUIRED")
        self.assertFalse(result.exact_dates_verified)
        self.assertEqual(len(FakeYDL.calls), 2)  # channel list plus first video only
        self.assertEqual(set(result.failed_video_ids), {"video-0", "video-1", "video-2"})

    def test_approximate_upload_date_without_exact_timestamp_is_not_accepted(self):
        self.assertIsNone(core._exact_upload_date({"upload_date": "20251221"}))
        self.assertEqual(
            core._exact_upload_date({
                "upload_date": "20250110",
                "timestamp": datetime(2025, 1, 10, tzinfo=timezone.utc).timestamp(),
            }),
            date(2025, 1, 10),
        )

    def test_scan_never_returns_more_than_100_videos(self):
        FakeYDL.mode = "oversized"
        result = core.scan_channel(self.entry, max_videos=500)
        self.assertEqual(len(result.videos), 100)
        self.assertEqual(FakeYDL.calls[0][2]["playlist_end"], 100)
        self.assertEqual(len(FakeYDL.calls), 101)
        self.assertEqual(sum("watch?v=" in call[0] for call in FakeYDL.calls), 100)

    def test_bot_failure_is_classified(self):
        FakeYDL.mode = "bot"
        result = core.scan_channel(self.entry)
        self.assertEqual(result.status, core.STATUS_ERROR)
        self.assertEqual(result.error_code, "LOGIN_REQUIRED")
        self.assertEqual(result.error_count, 1)
        # The channel listing failed, so no detail lookups were attempted.
        self.assertEqual(len(FakeYDL.calls), 1)

    def test_cookie_tuple_is_forwarded(self):
        cookies = ("chrome", None, None, None)
        core.scan_channel(self.entry, cookies_from_browser=cookies)
        self.assertEqual(FakeYDL.calls[0][2]["cookiesfrombrowser"], cookies)

    def test_detected_js_runtimes_are_explicitly_configured(self):
        expected = {"node": {"path": "/runtime/node"}}
        with patch.object(core, "detect_js_runtimes", return_value=expected):
            core.scan_channel(self.entry)
        self.assertEqual(FakeYDL.calls[0][2]["js_runtimes"], expected)

    def test_channel_result_log_contains_data_coverage_and_elapsed_time(self):
        logs = []
        results = core.scan_all_channels(
            [self.entry],
            on_log=lambda level, code, message: logs.append((level, code, message)),
        )
        self.assertEqual(results[0].status, core.STATUS_OK)
        codes = [code for _level, code, _message in logs]
        self.assertIn("CHANNEL_START", codes)
        self.assertIn("CHANNEL_COMPLETE", codes)
        summary = next(message for _level, code, message in logs if code == "CHANNEL_COMPLETE")
        self.assertIn("videos=3", summary)
        self.assertIn("dates=3/3", summary)
        self.assertIn("durations=3/3", summary)
        self.assertIn("elapsed=", summary)

    def test_verbose_log_includes_each_flat_video_metadata_row(self):
        logs = []
        result = core.scan_channel(
            self.entry,
            verbose=True,
            on_log=lambda level, code, message: logs.append((level, code, message)),
        )
        video_rows = [row for level, code, row in logs if code == "VIDEO_METADATA"]
        self.assertEqual(result.status, core.STATUS_OK)
        self.assertEqual(len(video_rows), len(result.videos))
        self.assertTrue(any("video-0" in row for row in video_rows))
        self.assertTrue(any("Video 0" in row for row in video_rows))

    def test_cancel_skips_remaining_channels_and_keeps_results(self):
        cancel = threading.Event()
        entries = [
            self.entry,
            core.ChannelEntry("Second", "https://www.youtube.com/@second"),
        ]

        def progress(done, total, name, count):
            if done == 1:
                cancel.set()

        results = core.scan_all_channels(
            entries,
            cancel_event=cancel,
            on_progress=progress,
        )
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].status, core.STATUS_OK)
        self.assertEqual(results[1].status, core.STATUS_SKIPPED)
        self.assertEqual(len(FakeYDL.calls), 4)  # one list and its three exact detail lookups


if __name__ == "__main__":
    unittest.main()
