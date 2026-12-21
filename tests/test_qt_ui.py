"""Offscreen smoke tests for the PySide6 desktop UI."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

try:
    from PySide6.QtWidgets import QApplication, QMainWindow
    from yt_analyzer import AnalyzerApp
    from yt_api_analyzer import ApiAnalyzerApp, ChannelSelectionDialog
    import youtube_api_core as api_core
    QT_IMPORT_ERROR = None
except ImportError as exc:  # some Linux runners lack Qt's system OpenGL library
    QApplication = QMainWindow = AnalyzerApp = ApiAnalyzerApp = ChannelSelectionDialog = api_core = None
    QT_IMPORT_ERROR = str(exc)


@unittest.skipIf(QT_IMPORT_ERROR is not None, f"PySide6 GUI cannot load in this OS image: {QT_IMPORT_ERROR}")
class TestPySide6Application(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication(["YouTube Channel Analyzer tests"])

    def setUp(self):
        self.window = AnalyzerApp()
        self.api_window = ApiAnalyzerApp()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.api_window.close()
        self.api_window.deleteLater()
        self.qt_app.processEvents()

    def test_is_native_pyside6_main_window(self):
        self.assertIsInstance(self.window, QMainWindow)
        self.assertEqual(self.window.windowTitle(), "YouTube Channel Analyzer")

    def test_separate_api_edition_has_masked_key_and_no_ytdlp_requirement(self):
        self.assertIsInstance(self.api_window, QMainWindow)
        self.assertIn("Data API", self.api_window.windowTitle())
        self.assertTrue(self.api_window.key_input.isEnabled())
        self.assertEqual(self.api_window.key_input.echoMode(), self.api_window.key_input.EchoMode.Password)
        self.assertFalse(self.api_window.start_button.isEnabled())  # requires channels, selection, and a key
        self.assertEqual(self.api_window.guide_button.text(), "How to get a key")
        self.assertFalse(self.api_window.review_channels_button.isEnabled())

    def test_channel_picker_is_six_columns_and_select_all_controls_work(self):
        entries = [api_core.ChannelEntry(f"Channel {index}", f"https://youtube.com/@channel{index}", handle=f"@channel{index}") for index in range(13)]
        dialog = ChannelSelectionDialog(entries, set(range(len(entries))), self.api_window)
        self.assertEqual(dialog.table.columnCount(), 6)
        self.assertEqual(dialog.table.rowCount(), 3)
        self.assertIn("13 / 13", dialog.count_label.text())
        dialog._set_all(False)
        self.assertEqual(dialog.selected_indices, set())
        self.assertIn("0 / 13", dialog.count_label.text())
        dialog._set_all(True)
        self.assertEqual(dialog.selected_indices, set(range(13)))
        self.assertIn("13 / 13", dialog.count_label.text())
        dialog.close()

    def test_cancel_button_exists_and_is_disabled_until_scan(self):
        self.assertEqual(self.window.cancel_button.text(), "Cancel")
        self.assertFalse(self.window.cancel_button.isEnabled())
        self.assertFalse(self.window.start_button.isEnabled())  # requires a valid channel list before starting

    def test_required_controls_and_outputs_exist(self):
        self.assertTrue(self.window.file_button.isEnabled())
        self.assertTrue(self.window.output_button.isEnabled())
        self.assertIsNotNone(self.window.progress_bar)
        self.assertIsNotNone(self.window.log_view)
        self.assertIsNotNone(self.window.browser_combo)
        self.assertIsNotNone(self.window.diagnostics_button)
        self.assertTrue(self.window.resume_check.isChecked())
        self.assertIsNotNone(self.window.checkpoint_button)
        self.assertIsNotNone(self.window.report_button)
        self.assertIsNotNone(self.window.retry_button)
        self.assertIn("Unknown dates", self.window.stats_label.text())
        self.assertIn("channel_summaries.md", self.window.summary_path_label.text())
        self.assertIn("all_videos.md", self.window.videos_path_label.text())

    def test_log_severity_stays_color_coded(self):
        self.window._log("error", "TEST_ERROR", "red error")
        self.window._log("warning", "TEST_WARNING", "yellow warning")
        self.window._log("info", "TEST_INFO", "blue info")
        self.window._log("success", "TEST_SUCCESS", "green success")
        log = self.window.log_view.toHtml()
        self.assertIn("#b42332", log)
        self.assertIn("#8a5b00", log)
        self.assertIn("#185abc", log)
        self.assertIn("#18794e", log)

    def test_copy_log_copies_complete_structured_entries(self):
        self.window._log("error", "TEST_ERROR", "diagnostic detail")
        self.window._copy_log()
        copied = QApplication.clipboard().text()
        self.assertIn("ERROR", copied)
        self.assertIn("TEST_ERROR", copied)
        self.assertIn("diagnostic detail", copied)
        self.assertIn("session=", copied)


if __name__ == "__main__":
    unittest.main()
