"""Tests for actionable error classification."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import analyzer_core as core


class TestClassifyError(unittest.TestCase):
    def assert_code(self, message, expected_code):
        code, friendly = core.classify_error(message)
        self.assertEqual(code, expected_code, f"message: {message!r}")
        self.assertTrue(friendly, "friendly message must not be empty")

    def test_login_required(self):
        self.assert_code(
            "Sign in to confirm you're not a bot", "LOGIN_REQUIRED"
        )
        self.assert_code("Login required", "LOGIN_REQUIRED")
        self.assert_code("Please sign in to continue", "LOGIN_REQUIRED")

    def test_rate_limit(self):
        self.assert_code("HTTP Error 429: Too Many Requests", "RATE_LIMIT")
        self.assert_code("You are rate-limited", "RATE_LIMIT")

    def test_network_error(self):
        self.assert_code("Unable to connect to youtube.com", "NETWORK_ERROR")
        self.assert_code("Connection timed out", "NETWORK_ERROR")
        self.assert_code(
            "Temporary failure in name resolution", "NETWORK_ERROR"
        )
        self.assert_code("Network is unreachable", "NETWORK_ERROR")

    def test_cookie_error(self):
        self.assert_code(
            "Failed to load cookies from browser", "COOKIE_ERROR"
        )
        self.assert_code("could not find cookies", "COOKIE_ERROR")

    def test_private_video(self):
        self.assert_code("Private video. Sign in if you've been granted access", "PRIVATE_VIDEO")

    def test_video_unavailable(self):
        self.assert_code("Video unavailable", "VIDEO_UNAVAILABLE")
        self.assert_code("This video has been removed by the uploader", "VIDEO_UNAVAILABLE")

    def test_invalid_url(self):
        self.assert_code("Unsupported URL", "INVALID_URL")
        self.assert_code("Unable to extract video data", "INVALID_URL")

    def test_missing_dependency(self):
        self.assert_code("No module named 'yt_dlp'", "MISSING_DEPENDENCY")
        self.assert_code("JavaScript runtime not found", "MISSING_DEPENDENCY")

    def test_age_restricted(self):
        self.assert_code("Age-restricted video", "AGE_RESTRICTED")

    def test_geo_blocked(self):
        self.assert_code(
            "This video is not available in your country", "GEO_BLOCKED"
        )

    def test_unknown_fallback(self):
        code, friendly = core.classify_error("Something completely unexpected")
        self.assertEqual(code, "UNKNOWN_ERROR")
        self.assertEqual(friendly, "Something completely unexpected")

    def test_terminal_color_codes_are_removed_from_error_text(self):
        code, friendly = core.classify_error("\x1b[0;31mERROR:\x1b[0m HTTP Error 404: Not Found")
        self.assertEqual(code, "UNKNOWN_ERROR")
        self.assertNotIn("\x1b", friendly)
        self.assertIn("HTTP Error 404", friendly)

    def test_empty_message(self):
        code, friendly = core.classify_error("")
        self.assertEqual(code, "UNKNOWN_ERROR")
        self.assertTrue(friendly)


if __name__ == "__main__":
    unittest.main()
