"""Checkpoint and metadata-coverage regression tests."""

import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import analyzer_core as core


class TestCheckpoint(unittest.TestCase):
    def setUp(self):
        self.entries = [
            core.ChannelEntry(name=f"Channel {i}", url=f"https://youtube.com/@channel{i}")
            for i in range(3)
        ]

    def _result(self, entry, status=core.STATUS_OK):
        return core.ChannelResult(
            entry=entry,
            videos=[core.VideoInfo("video-id", "Title", "https://youtu.be/video-id", date(2025, 2, 3), 90)],
            status=status,
            exact_dates_verified=(status != core.STATUS_ERROR),
            channel_title="Fixture",
        )

    def test_checkpoint_round_trip_preserves_nullable_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "checkpoint.json"
            result = self._result(self.entries[0])
            result.videos.append(core.VideoInfo("unknown", "Unknown fields", "", None, None))
            core.save_scan_checkpoint(path, {0: result})
            loaded = core.load_scan_checkpoint(path, self.entries)

        self.assertEqual(loaded[0].entry.name, self.entries[0].name)
        self.assertEqual(loaded[0].videos[0].upload_date, date(2025, 2, 3))
        self.assertIsNone(loaded[0].videos[1].upload_date)
        self.assertIsNone(loaded[0].videos[1].duration_seconds)

    def test_checkpoint_identity_is_validated(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "state.json"
            core.save_scan_checkpoint(path, {0: self._result(self.entries[0])})
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["checkpoint_id"] = "different-state"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "identity"):
                core.load_scan_checkpoint(path, self.entries)

    def test_cancel_preserves_completed_results_and_next_run_resumes(self):
        with tempfile.TemporaryDirectory() as temp:
            checkpoint = Path(temp) / "resume.json"
            cancel = threading.Event()
            first_run_calls = []

            def fake_scan(entry, **kwargs):
                first_run_calls.append(entry.name)
                return self._result(entry)

            def stop_after_first(index, result):
                if index == 1:
                    cancel.set()

            with patch.object(core, "scan_channel", side_effect=fake_scan):
                cancelled = core.scan_all_channels(
                    self.entries,
                    cancel_event=cancel,
                    checkpoint_path=checkpoint,
                    on_result=stop_after_first,
                )
                self.assertEqual([item.status for item in cancelled], [core.STATUS_OK, core.STATUS_SKIPPED, core.STATUS_SKIPPED])
                self.assertEqual(first_run_calls, ["Channel 0"])
                cancel.clear()
                first_run_calls.clear()
                resumed = core.scan_all_channels(
                    self.entries,
                    cancel_event=cancel,
                    checkpoint_path=checkpoint,
                )

        self.assertEqual([item.status for item in resumed], [core.STATUS_OK] * 3)
        self.assertEqual(first_run_calls, ["Channel 1", "Channel 2"])

    def test_error_checkpoint_is_retried_instead_of_skipped(self):
        with tempfile.TemporaryDirectory() as temp:
            checkpoint = Path(temp) / "retry.json"
            failed = self._result(self.entries[0], core.STATUS_ERROR)
            failed.error_code = "NETWORK_ERROR"
            core.save_scan_checkpoint(checkpoint, {0: failed})
            calls = []
            with patch.object(core, "scan_channel", side_effect=lambda entry, **kwargs: (calls.append(entry.name) or self._result(entry))):
                results = core.scan_all_channels(self.entries[:1], checkpoint_path=checkpoint)
        self.assertEqual(calls, ["Channel 0"])
        self.assertEqual(results[0].status, core.STATUS_OK)

    def test_retry_only_rechecks_failed_video_metadata_not_channel_listing(self):
        with tempfile.TemporaryDirectory() as temp:
            checkpoint = Path(temp) / "retry-video.json"
            previous = self._result(self.entries[0], core.STATUS_PARTIAL)
            previous.error_code = "RATE_LIMIT"
            previous.failed_video_ids = ["video-id"]
            core.save_scan_checkpoint(checkpoint, {0: previous})
            refreshed = []

            def fake_refresh(entry, videos, **kwargs):
                refreshed.extend(video.video_id for video in videos)
                videos[0].upload_date = date(2025, 3, 4)
                return {"verified": True, "attempted": len(videos), "errors": [], "failed_video_ids": [], "cancelled": False}

            with patch.object(core, "_fetch_exact_video_metadata", side_effect=fake_refresh), \
                 patch.object(core, "scan_channel") as full_scan:
                results = core.scan_all_channels(self.entries[:1], checkpoint_path=checkpoint)
        self.assertEqual(refreshed, ["video-id"])
        full_scan.assert_not_called()
        self.assertEqual(results[0].status, core.STATUS_OK)
        self.assertEqual(results[0].failed_video_ids, [])

    def test_previous_report_import_discards_legacy_approximate_dates(self):
        result = self._result(self.entries[0])
        result.videos.append(core.VideoInfo("video-2", "Second", "https://youtu.be/video-2", date(2025, 2, 4), 120))
        with tempfile.TemporaryDirectory() as temp:
            summary_path = core.write_channel_summaries([result], temp)
            videos_path = core.write_all_videos([result], temp)
            summary_path.write_text(
                summary_path.read_text(encoding="utf-8").replace(
                    "- Upload date source: Exact per-video metadata; relative-age approximations disabled\n", ""
                ), encoding="utf-8",
            )
            videos_path.write_text(
                videos_path.read_text(encoding="utf-8").replace(
                    "- Upload date source: Exact per-video metadata; relative-age approximations disabled\n", ""
                ), encoding="utf-8",
            )
            imported = core.load_previous_reports(summary_path, self.entries)
        self.assertIn(0, imported)
        self.assertFalse(imported[0].exact_dates_verified)
        self.assertEqual(len(imported[0].videos), 2)
        self.assertIsNone(imported[0].videos[0].upload_date)
        self.assertEqual(imported[0].videos[0].duration_seconds, 90)

    def test_previous_exact_report_import_keeps_verified_dates(self):
        result = self._result(self.entries[0])
        with tempfile.TemporaryDirectory() as temp:
            summary_path = core.write_channel_summaries([result], temp)
            core.write_all_videos([result], temp)
            imported = core.load_previous_reports(summary_path, self.entries)
        self.assertTrue(imported[0].exact_dates_verified)
        self.assertEqual(imported[0].videos[0].upload_date, date(2025, 2, 3))

    def test_reports_count_unknown_dates_and_durations(self):
        result = core.ChannelResult(
            entry=self.entries[0],
            status=core.STATUS_PARTIAL,
            videos=[
                core.VideoInfo("a", "A", "", None, None),
                core.VideoInfo("b", "B", "", date(2025, 1, 1), None),
            ],
        )
        with tempfile.TemporaryDirectory() as temp:
            summary = core.write_channel_summaries([result], temp).read_text(encoding="utf-8")
            videos = core.write_all_videos([result], temp).read_text(encoding="utf-8")
        self.assertIn("Videos with Unknown upload date: 1", summary)
        self.assertIn("Videos with Unknown duration: 2", summary)
        self.assertIn("Videos with Unknown upload date: 1", videos)
        self.assertIn("Videos with Unknown duration: 2", videos)


if __name__ == "__main__":
    unittest.main()
