"""PySide6 desktop app using YouTube Data API v3 only (no yt-dlp)."""
from __future__ import annotations

import html
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QThread, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import youtube_api_core as api_core  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[1]
GUIDE_PATH = APP_ROOT / "docs" / "YOUTUBE_DATA_API_KEY_GUIDE.md"
class ScanWorker(QThread):
    log = Signal(str, str, str)
    progress = Signal(int, int, str, int)
    completed = Signal(object, int, int, str, str)
    failed = Signal(str)

    def __init__(self, entries, api_key, output_dir, source_name, cancel_event):
        super().__init__()
        self.entries = entries
        self.api_key = api_key
        self.output_dir = output_dir
        self.source_name = source_name
        self.cancel_event = cancel_event

    def run(self):
        try:
            results, quota_units, search_calls = api_core.scan_all_channels(
                self.entries,
                self.api_key,
                cancel_event=self.cancel_event,
                on_log=lambda level, code, message: self.log.emit(level, code, message),
                on_progress=lambda done, total, name, videos: self.progress.emit(done, total, name, videos),
            )
            summary_path, videos_path = api_core.write_reports(results, self.output_dir, self.source_name)
            self.completed.emit(results, quota_units, search_calls, str(summary_path), str(videos_path))
        except Exception as exc:  # show unexpected errors rather than losing the worker thread
            self.failed.emit(str(exc))


class ApiAnalyzerApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("YouTube Channel Analyzer — Data API Edition")
        self.resize(1080, 800)
        self.setMinimumSize(850, 650)
        self.entries = []
        self.parse_stats = None
        self.source_path: Path | None = None
        self.cancel_event: threading.Event | None = None
        self.worker: ScanWorker | None = None
        self.started_at = 0.0
        self._build_ui()
        self._set_busy(False)
        self.escape_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.escape_shortcut.activated.connect(self.cancel_scan)

    def _build_ui(self):
        self.setStyleSheet("""
            QMainWindow, QWidget { background:#f5f6fa; color:#20232b; font-family:'Segoe UI'; font-size:10pt; }
            QGroupBox { background:white; border:1px solid #dfe3eb; border-radius:11px; margin-top:12px; padding:14px 12px 11px; font-weight:600; }
            QGroupBox::title { subcontrol-origin:margin; left:12px; padding:0 6px; }
            QLineEdit { background:#fbfcff; border:1px solid #d8dce5; border-radius:7px; padding:8px; }
            QPushButton { background:#fff; border:1px solid #d8dce5; border-radius:7px; padding:8px 12px; font-weight:600; }
            QPushButton:hover { background:#edf4ff; }
            QPushButton:disabled { color:#9297a2; background:#eef0f4; }
            QPushButton#Start { color:white; background:#1677e8; border-color:#1677e8; padding:10px 17px; }
            QPushButton#Cancel { color:#ae303a; }
            QLabel#Title { font-size:22pt; font-weight:700; color:#19202c; }
            QLabel#Sub { color:#636b7b; }
            QTextEdit { background:#101722; color:#e5eaf1; border:0; border-radius:8px; padding:10px; font-family:Consolas,monospace; font-size:9pt; }
            QProgressBar { border:0; border-radius:5px; background:#e7eaf0; height:12px; text-align:center; }
            QProgressBar::chunk { background:#1677e8; border-radius:5px; }
        """)
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(22, 19, 22, 18)
        root.setSpacing(12)

        title = QLabel("YouTube Channel Analyzer · Data API")
        title.setObjectName("Title")
        subtitle = QLabel("Official YouTube Data API v3 · exact public publication timestamps · no yt-dlp, browser cookies, or media downloads")
        subtitle.setObjectName("Sub")
        subtitle.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(subtitle)

        config = QGroupBox("Setup")
        form = QFormLayout(config)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)

        key_row = QHBoxLayout()
        self.key_input = QLineEdit()
        self.key_input.setPlaceholderText("Paste your YouTube Data API v3 key (kept only in memory)")
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.show_key = QCheckBox("Show")
        self.show_key.toggled.connect(lambda checked: self.key_input.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password))
        key_row.addWidget(self.key_input, 1)
        key_row.addWidget(self.show_key)
        form.addRow("API key", key_row)

        file_row = QHBoxLayout()
        self.file_input = QLineEdit()
        self.file_input.setReadOnly(True)
        self.file_input.setPlaceholderText("Select a Markdown file containing YouTube channel links")
        self.browse_file = QPushButton("Choose .md…")
        self.browse_file.clicked.connect(self.choose_file)
        file_row.addWidget(self.file_input, 1)
        file_row.addWidget(self.browse_file)
        form.addRow("Channel list", file_row)

        out_row = QHBoxLayout()
        self.output_input = QLineEdit(str(APP_ROOT / "api_reports"))
        self.output_input.setReadOnly(True)
        self.browse_output = QPushButton("Choose folder…")
        self.browse_output.clicked.connect(self.choose_output)
        out_row.addWidget(self.output_input, 1)
        out_row.addWidget(self.browse_output)
        form.addRow("Reports folder", out_row)
        root.addWidget(config)

        self.parse_label = QLabel("Choose a Markdown file to inspect its channel links.")
        self.parse_label.setWordWrap(True)
        self.parse_label.setStyleSheet("background:#eaf3ff; color:#1557a0; border-radius:7px; padding:8px;")
        root.addWidget(self.parse_label)

        note = QLabel("Quota estimate: up to about 5 units per channel for 100 videos (ID/handle URLs). Public metadata only; API key is not saved by this app. Legacy /c/ links may require one more expensive API search.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#535e70; background:#fff8e7; border:1px solid #f1dfab; border-radius:7px; padding:8px;")
        root.addWidget(note)

        controls = QHBoxLayout()
        self.guide_button = QPushButton("Open API-key setup guide")
        self.guide_button.clicked.connect(self.open_guide)
        self.start_button = QPushButton("Start API scan")
        self.start_button.setObjectName("Start")
        self.start_button.clicked.connect(self.start_scan)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("Cancel")
        self.cancel_button.clicked.connect(self.cancel_scan)
        controls.addWidget(self.guide_button)
        controls.addStretch(1)
        controls.addWidget(self.start_button)
        controls.addWidget(self.cancel_button)
        root.addLayout(controls)

        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        root.addWidget(self.progress)
        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("Sub")
        root.addWidget(self.status_label)

        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Scan activity will appear here. API key values are never written to this log.")
        root.addWidget(self.log_view, 1)

        self._append_log("INFO", "APP_READY", "Data API edition ready. This app does not call yt-dlp.")

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose Markdown channel list", "", "Markdown files (*.md);;All files (*.*)")
        if not path:
            return
        try:
            entries, stats = api_core.parse_channels_file(path)
        except (OSError, UnicodeError, ValueError) as exc:
            QMessageBox.critical(self, "Could not read file", str(exc))
            return
        self.source_path = Path(path)
        self.entries = entries
        self.parse_stats = stats
        self.file_input.setText(path)
        self.parse_label.setText(
            f"Parsed {len(entries)} unique channel(s) · duplicates skipped: {stats.duplicates_skipped} · "
            f"non-channel URLs skipped: {stats.non_channel_urls_skipped} · unrecognized lines: {stats.unrecognized_lines}"
        )
        self._append_log("INFO", "INPUT_PARSED", f"Loaded {len(entries)} unique channels from {self.source_path.name}.")

    def choose_output(self):
        path = QFileDialog.getExistingDirectory(self, "Choose reports folder", self.output_input.text())
        if path:
            self.output_input.setText(path)

    def open_guide(self):
        if not GUIDE_PATH.exists():
            QMessageBox.information(self, "Guide", f"Guide file was not found at:\n{GUIDE_PATH}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(GUIDE_PATH)))

    def start_scan(self):
        if not self.entries or self.source_path is None:
            QMessageBox.warning(self, "Choose input", "Select a Markdown channel-list file first.")
            return
        api_key = self.key_input.text().strip()
        if not api_key:
            QMessageBox.warning(self, "API key required", "Enter a YouTube Data API v3 key. Use the setup guide if needed.")
            self.key_input.setFocus()
            return
        out = Path(self.output_input.text())
        existing = [out / "channel_summaries.md", out / "all_videos.md"]
        present = [p.name for p in existing if p.exists()]
        if present:
            answer = QMessageBox.question(
                self,
                "Replace existing reports?",
                "These report files already exist:\n\n" + "\n".join(present) + "\n\nReplace them with this API scan?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.cancel_event = threading.Event()
        self.started_at = time.monotonic()
        self.progress.setRange(0, len(self.entries))
        self.progress.setValue(0)
        self.status_label.setText(f"Starting · {len(self.entries)} channel(s)")
        self.worker = ScanWorker(self.entries, api_key, out, self.source_path.name, self.cancel_event)
        self.worker.log.connect(self._on_log)
        self.worker.progress.connect(self._on_progress)
        self.worker.completed.connect(self._on_completed)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()
        self._set_busy(True)
        self._append_log("INFO", "SCAN_START", f"Starting API scan for {len(self.entries)} channel(s). Key is not logged or saved.")

    def cancel_scan(self):
        if self.cancel_event is not None and not self.cancel_event.is_set():
            self.cancel_event.set()
            self._append_log("WARNING", "CANCEL_REQUESTED", "Cancellation requested; the current API request may finish first.")
            self.status_label.setText("Cancelling…")

    def _on_log(self, level, code, message):
        self._append_log(level.upper(), code, message)

    def _on_progress(self, done, total, name, videos):
        self.progress.setValue(done)
        self.status_label.setText(f"Channels {done}/{total} · videos {videos} · current: {name}")

    def _on_completed(self, results, quota_units, search_calls, summary_path, videos_path):
        counts = {status: sum(result.status == status for result in results) for status in (api_core.STATUS_OK, api_core.STATUS_PARTIAL, api_core.STATUS_ERROR, api_core.STATUS_SKIPPED, api_core.STATUS_CANCELLED)}
        elapsed = time.monotonic() - self.started_at
        self.progress.setValue(self.progress.maximum())
        self.status_label.setText(
            f"Finished in {elapsed:.1f}s · OK {counts[api_core.STATUS_OK]} · partial {counts[api_core.STATUS_PARTIAL]} · "
            f"errors {counts[api_core.STATUS_ERROR]} · skipped/cancelled {counts[api_core.STATUS_SKIPPED] + counts[api_core.STATUS_CANCELLED]} · quota {quota_units} units"
        )
        self._append_log("SUCCESS", "REPORT_WRITTEN", f"{summary_path}")
        self._append_log("SUCCESS", "REPORT_WRITTEN", f"{videos_path}")
        self._append_log("INFO", "QUOTA_USAGE", f"Estimated quota used: {quota_units} units; search.list calls: {search_calls}.")
        self._set_busy(False)
        self.key_input.clear()
        self.cancel_event = None

    def _on_failed(self, message):
        self._append_log("ERROR", "SCAN_FAILED", message)
        QMessageBox.critical(self, "API scan failed", message)
        self._set_busy(False)
        self.key_input.clear()
        self.cancel_event = None

    def _append_log(self, level, code, message):
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        clean = html.escape(str(message))
        color = {"SUCCESS": "#40d48b", "WARNING": "#f3c969", "ERROR": "#ff7676", "INFO": "#8dbdff"}.get(level.upper(), "#d9e0ea")
        self.log_view.append(f'<span style="color:#8b96a8">{stamp}</span> <span style="color:{color};font-weight:700">{html.escape(level)}</span> <span style="color:#a9b6c8">{html.escape(code)}</span> {clean}')

    def _set_busy(self, busy):
        for widget in (self.key_input, self.show_key, self.file_input, self.browse_file, self.output_input, self.browse_output, self.guide_button, self.start_button):
            widget.setEnabled(not busy)
        self.cancel_button.setEnabled(busy)

    def closeEvent(self, event):
        if self.worker is not None and self.worker.isRunning():
            self.cancel_scan()
            QMessageBox.information(self, "Scan stopping", "The current API request will finish before the app exits. You can keep the window open to receive partial reports.")
            event.ignore()
            return
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("YouTube Channel Analyzer — Data API")
    window = ApiAnalyzerApp()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
