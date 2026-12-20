#!/usr/bin/env python3
"""PySide6 desktop application for YouTube Channel Analyzer."""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

# Support source execution and PyInstaller onedir execution.
APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
sys.path.insert(0, str(APP_DIR))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import analyzer_core as core
import yt_diagnostics

BG = "#151923"
PANEL = "#1d2430"
INPUT = "#111722"
BORDER = "#303b4c"
TEXT = "#edf2f7"
DIM = "#9aa8b8"
BLUE = "#58a6ff"
GREEN = "#3dcc84"
YELLOW = "#f5c451"
RED = "#ff6565"
GRAY = "#8b98a9"
LOG_COLORS = {
    core.LEVEL_ERROR: RED,
    core.LEVEL_WARNING: YELLOW,
    core.LEVEL_INFO: BLUE,
    core.LEVEL_SUCCESS: GREEN,
    core.LEVEL_DEBUG: GRAY,
}
BROWSER_OPTIONS = [
    ("None (no cookies)", None), ("Chrome", "chrome"), ("Edge", "edge"),
    ("Firefox", "firefox"), ("Brave", "brave"), ("Opera", "opera"),
    ("Vivaldi", "vivaldi"),
]


def _default_output_dir() -> Path:
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
    return base / "reports"


class AnalyzerApp(QMainWindow):
    """Main application window. Worker callbacks are marshalled via a queue."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("YouTube Channel Analyzer")
        self.resize(1020, 820)
        self.setMinimumSize(860, 680)
        self.entries: list[core.ChannelEntry] = []
        self.parse_stats: core.ParseStats | None = None
        self.source_name = ""
        self.cancel_event: threading.Event | None = None
        self.worker: threading.Thread | None = None
        self.scanning = False
        self.scan_started_at: float | None = None
        self.events: queue.Queue = queue.Queue()
        self.total_videos_found = 0
        self.error_count = 0
        self.close_when_done = False
        self._build_ui()
        self._set_idle_state()
        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll_events)
        self.poll_timer.start(100)
        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self._tick_timer)
        self.clock_timer.start(1000)
        self.escape_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.escape_shortcut.activated.connect(self._request_cancel)

    def _build_ui(self) -> None:
        self.setStyleSheet(f"""
            QMainWindow, QWidget {{ background: {BG}; color: {TEXT}; font-family: 'Segoe UI'; font-size: 10pt; }}
            QGroupBox {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 9px; margin-top: 13px; padding: 13px 12px 10px; font-weight: 600; }}
            QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {TEXT}; }}
            QLineEdit, QComboBox {{ background: {INPUT}; border: 1px solid {BORDER}; border-radius: 6px; padding: 8px; color: {TEXT}; selection-background-color: {BLUE}; }}
            QComboBox::drop-down {{ border: 0; width: 25px; }}
            QPushButton {{ background: #293446; border: 1px solid {BORDER}; border-radius: 7px; padding: 8px 13px; color: {TEXT}; font-weight: 600; }}
            QPushButton:hover {{ background: #35445a; }} QPushButton:disabled {{ color: #657184; background: #202835; }}
            QProgressBar {{ border: 1px solid {BORDER}; border-radius: 6px; background: {INPUT}; height: 16px; text-align: center; color: {TEXT}; }}
            QProgressBar::chunk {{ background: {BLUE}; border-radius: 5px; }}
            QPlainTextEdit {{ background: #0e131c; border: 1px solid {BORDER}; border-radius: 7px; padding: 7px; color: {TEXT}; selection-background-color: {BLUE}; font-family: Consolas, monospace; font-size: 9pt; }}
            QCheckBox {{ spacing: 8px; }} QCheckBox::indicator {{ width: 16px; height: 16px; }}
        """)
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        title = QLabel("YouTube Channel Analyzer")
        title.setStyleSheet("font-size: 21pt; font-weight: 700; color: #f7f9fc;")
        root.addWidget(title)
        subtitle = QLabel(
            f"Scans up to {core.MAX_VIDEOS_PER_CHANNEL} newest public videos per channel. "
            "Metadata only — no video downloads and no paid API."
        )
        subtitle.setStyleSheet(f"color: {DIM}; font-size: 10pt;")
        subtitle.setWordWrap(True)
        root.addWidget(subtitle)

        input_group = QGroupBox("Input files")
        grid = QGridLayout(input_group)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(9)
        self.file_label = QLabel("No Markdown file selected")
        self.file_label.setWordWrap(True)
        self.file_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.file_button = QPushButton("Choose channel list…")
        self.file_button.clicked.connect(self._browse_file)
        self.output_label = QLabel(str(_default_output_dir()))
        self.output_label.setWordWrap(True)
        self.output_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.output_button = QPushButton("Choose output folder…")
        self.output_button.clicked.connect(self._browse_output)
        grid.addWidget(QLabel("Markdown channel list:"), 0, 0)
        grid.addWidget(self.file_label, 0, 1)
        grid.addWidget(self.file_button, 0, 2)
        grid.addWidget(QLabel("Reports folder:"), 1, 0)
        grid.addWidget(self.output_label, 1, 1)
        grid.addWidget(self.output_button, 1, 2)
        self.detected_label = QLabel("Select a channel list to detect its channels.")
        self.detected_label.setStyleSheet(f"color: {BLUE}; font-weight: 600;")
        grid.addWidget(self.detected_label, 2, 0, 1, 3)
        grid.setColumnStretch(1, 1)
        root.addWidget(input_group)

        options = QGroupBox("Options")
        options_row = QHBoxLayout(options)
        options_row.addWidget(QLabel("Browser cookies (optional):"))
        self.browser_combo = QComboBox()
        for label, name in BROWSER_OPTIONS:
            self.browser_combo.addItem(label, name)
        self.browser_combo.setMinimumWidth(190)
        options_row.addWidget(self.browser_combo)
        cookie_note = QLabel("Close the selected browser before scanning.")
        cookie_note.setStyleSheet(f"color: {DIM};")
        options_row.addWidget(cookie_note, 1)
        self.verbose_check = QCheckBox("Verbose technical log")
        options_row.addWidget(self.verbose_check)
        self.diagnostics_button = QPushButton("Run diagnostics")
        self.diagnostics_button.clicked.connect(self._run_diagnostics)
        options_row.addWidget(self.diagnostics_button)
        root.addWidget(options)

        actions = QHBoxLayout()
        self.start_button = QPushButton("▶  Start scan")
        self.start_button.setStyleSheet(f"background: #18764b; border-color: #27945f; padding: 10px 20px; font-size: 11pt;")
        self.start_button.clicked.connect(self._start_scan)
        self.cancel_button = QPushButton("■  Cancel scan")
        self.cancel_button.setStyleSheet(f"background: #8e3038; border-color: #b1454d; padding: 10px 20px; font-size: 11pt;")
        self.cancel_button.clicked.connect(self._request_cancel)
        actions.addWidget(self.start_button)
        actions.addWidget(self.cancel_button)
        self.action_hint = QLabel("Esc also cancels a running scan.")
        self.action_hint.setStyleSheet(f"color: {DIM};")
        actions.addWidget(self.action_hint, 1)
        root.addLayout(actions)

        progress_group = QGroupBox("Live progress")
        progress_layout = QVBoxLayout(progress_group)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        progress_layout.addWidget(self.progress_bar)
        self.status_label = QLabel("Ready.")
        self.status_label.setStyleSheet(f"color: {BLUE}; font-weight: 700; font-size: 11pt;")
        progress_layout.addWidget(self.status_label)
        self.stats_label = QLabel("Channels: 0/0   ·   Videos: 0   ·   Errors: 0   ·   Elapsed: 00:00")
        self.stats_label.setStyleSheet(f"color: {DIM};")
        progress_layout.addWidget(self.stats_label)
        root.addWidget(progress_group)

        log_group = QGroupBox("Activity log")
        log_layout = QVBoxLayout(log_group)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.document().setMaximumBlockCount(5000)
        log_layout.addWidget(self.log_view, 1)
        clear_row = QHBoxLayout()
        clear_row.addStretch(1)
        clear_button = QPushButton("Clear log")
        clear_button.clicked.connect(self.log_view.clear)
        clear_row.addWidget(clear_button)
        log_layout.addLayout(clear_row)
        root.addWidget(log_group, 1)

        reports = QGroupBox("Generated reports")
        report_layout = QGridLayout(reports)
        report_layout.addWidget(QLabel("channel_summaries.md"), 0, 0)
        self.summary_path_label = QLabel("channel_summaries.md — Not generated yet")
        self.summary_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.summary_path_label.setWordWrap(True)
        report_layout.addWidget(self.summary_path_label, 0, 1)
        report_layout.addWidget(QLabel("all_videos.md"), 1, 0)
        self.videos_path_label = QLabel("all_videos.md — Not generated yet")
        self.videos_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.videos_path_label.setWordWrap(True)
        report_layout.addWidget(self.videos_path_label, 1, 1)
        self.open_folder_button = QPushButton("Open reports folder")
        self.open_folder_button.clicked.connect(self._open_output_folder)
        report_layout.addWidget(self.open_folder_button, 0, 2, 2, 1)
        report_layout.setColumnStretch(1, 1)
        root.addWidget(reports)

    def _set_idle_state(self) -> None:
        self.scanning = False
        self.start_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        for widget in (self.file_button, self.output_button, self.browser_combo,
                       self.verbose_check, self.diagnostics_button):
            widget.setEnabled(True)

    def _set_scanning_state(self) -> None:
        self.scanning = True
        self.start_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        for widget in (self.file_button, self.output_button, self.browser_combo,
                       self.verbose_check, self.diagnostics_button):
            widget.setEnabled(False)

    def _set_status(self, text: str, color: str) -> None:
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color: {color}; font-weight: 700; font-size: 11pt;")

    def _log(self, level: str, code: str, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        prefix = f"[{stamp}]" + (f" [{code}]" if code else "")
        color = LOG_COLORS.get(level, BLUE)
        # Use HTML escaping to keep log text safe and retain semantic colors.
        from html import escape
        cursor = self.log_view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertHtml(
            f'<span style="color:{color}">{escape(prefix)} {escape(str(message))}</span><br>'
        )
        self.log_view.setTextCursor(cursor)
        self.log_view.ensureCursorVisible()
        if level == core.LEVEL_ERROR:
            self.error_count += 1

    def _browse_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select the Markdown channel list", "",
            "Markdown files (*.md);;All files (*.*)"
        )
        if path:
            self.file_label.setText(path)
            self._load_channels_file(path)

    def _browse_output(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select reports folder", self.output_label.text())
        if path:
            self.output_label.setText(path)

    def _load_channels_file(self, path: str) -> bool:
        try:
            entries, stats = core.parse_channels_file(path)
        except OSError as exc:
            self._log(core.LEVEL_ERROR, "FILE_ERROR", f"Cannot read file: {exc}")
            self.detected_label.setText("Could not read the selected file.")
            return False
        except Exception as exc:  # surface unexpected parser failures
            self._log(core.LEVEL_ERROR, "PARSE_ERROR", f"Cannot parse file: {exc}")
            self.detected_label.setText("Could not parse the selected file.")
            return False
        self.entries, self.parse_stats = entries, stats
        self.source_name = Path(path).name
        if not entries:
            self.detected_label.setText("No YouTube channels found in the selected file.")
            self._log(core.LEVEL_ERROR, "NO_CHANNELS", "No valid YouTube channel URLs were found.")
            return False
        message = f"Detected {len(entries)} unique channel(s)"
        if stats.duplicates_skipped:
            message += f" · {stats.duplicates_skipped} duplicate(s) skipped"
        if stats.non_channel_urls_skipped:
            message += f" · {stats.non_channel_urls_skipped} non-channel link(s) skipped"
        self.detected_label.setText(message)
        self._log(core.LEVEL_SUCCESS, "", f"Loaded {len(entries)} channel(s) from {self.source_name}.")
        return True

    def _run_diagnostics(self) -> None:
        self.diagnostics_button.setEnabled(False)
        self._log(core.LEVEL_INFO, "", "Running environment diagnostics…")
        def work() -> None:
            for check in yt_diagnostics.run_diagnostics(check_network=True):
                level = {
                    yt_diagnostics.STATUS_OK: core.LEVEL_SUCCESS,
                    yt_diagnostics.STATUS_MISSING: core.LEVEL_ERROR,
                    yt_diagnostics.STATUS_WARNING: core.LEVEL_WARNING,
                    yt_diagnostics.STATUS_ERROR: core.LEVEL_ERROR,
                }.get(check.status, core.LEVEL_INFO)
                self.events.put(("log", (level, "DIAGNOSTICS", f"{check.name}: {check.detail}")))
            self.events.put(("diagnostics_done", None))
        threading.Thread(target=work, daemon=True, name="diagnostics").start()

    def _start_scan(self) -> None:
        if self.scanning:
            return
        file_path = self.file_label.text()
        output_dir = self.output_label.text().strip()
        if not file_path or file_path == "No Markdown file selected":
            QMessageBox.warning(self, "No input file", "Please select the Markdown channel list first.")
            return
        if not output_dir:
            QMessageBox.warning(self, "No output folder", "Please select a reports folder.")
            return
        if not self._load_channels_file(file_path):
            return
        out_path = Path(output_dir)
        try:
            out_path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.critical(self, "Output folder error", f"Cannot create output folder:\n{exc}")
            return
        if not core.YTDLP_AVAILABLE:
            QMessageBox.critical(self, "Missing dependency", "yt-dlp is missing. Run setup_dependencies.bat first.")
            return
        browser_name = self.browser_combo.currentData()
        cookies = (browser_name, None, None, None) if browser_name else None
        verbose = self.verbose_check.isChecked()
        self.cancel_event = threading.Event()
        self.total_videos_found = 0
        self.error_count = 0
        self.scan_started_at = time.monotonic()
        self.progress_bar.setValue(0)
        self.summary_path_label.setText("Not generated yet")
        self.videos_path_label.setText("Not generated yet")
        self._set_scanning_state()
        self._set_status(f"Starting scan of {len(self.entries)} channel(s)…", BLUE)
        self._log(core.LEVEL_INFO, "", f"Scan started: {len(self.entries)} channel(s); output: {output_dir}" + (f"; cookies: {browser_name}" if browser_name else ""))
        self.worker = threading.Thread(
            target=self._scan_worker,
            args=(list(self.entries), str(out_path), cookies, verbose, self.source_name),
            daemon=True,
            name="scan-worker",
        )
        self.worker.start()

    def _scan_worker(self, entries, output_dir, cookies, verbose, source_name) -> None:
        cancel = self.cancel_event
        def on_log(level, code, message):
            self.events.put(("log", (level, code, message)))
        def on_progress(done, total, name, videos):
            self.events.put(("progress", (done, total, name, videos)))
        try:
            results = core.scan_all_channels(
                entries, cookies_from_browser=cookies, verbose=verbose,
                cancel_event=cancel, on_log=on_log, on_progress=on_progress,
            )
            summaries = core.write_channel_summaries(results, output_dir, source_name=source_name)
            videos = core.write_all_videos(results, output_dir)
            self.events.put(("finished", {
                "results": results, "summaries": str(summaries), "videos": str(videos),
                "cancelled": bool(cancel and cancel.is_set()),
            }))
        except Exception as exc:
            self.events.put(("fatal", str(exc)))

    def _request_cancel(self) -> None:
        if not self.scanning or self.cancel_event is None or self.cancel_event.is_set():
            return
        self.cancel_event.set()
        self._set_status("Cancelling…", YELLOW)
        self._log(core.LEVEL_WARNING, "CANCELLED", "Cancellation requested. Partial reports will be written.")
        self.cancel_button.setEnabled(False)

    def _poll_events(self) -> None:
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self._log(*payload)
            elif kind == "progress":
                done, total, name, videos = payload
                self.total_videos_found = videos
                self.progress_bar.setValue(round(done * 100 / total) if total else 0)
                self._set_status(f"Scanning channel {done}/{total}: {name}…", BLUE)
                self._update_stats(done, total)
            elif kind == "finished":
                self._on_scan_finished(payload)
            elif kind == "fatal":
                self._set_idle_state()
                self._set_status("Scan failed unexpectedly.", RED)
                self._log(core.LEVEL_ERROR, "FATAL", f"Unexpected error: {payload}")
                QMessageBox.critical(self, "Unexpected error", f"The scan stopped unexpectedly:\n{payload}")
                if self.close_when_done:
                    self.close()
            elif kind == "diagnostics_done":
                self.diagnostics_button.setEnabled(True)

    def _on_scan_finished(self, payload: dict) -> None:
        results = payload["results"]
        counts = {status: sum(r.status == status for r in results) for status in
                  (core.STATUS_OK, core.STATUS_PARTIAL, core.STATUS_ERROR, core.STATUS_CANCELLED, core.STATUS_SKIPPED)}
        total_videos = sum(len(r.videos) for r in results)
        self.summary_path_label.setText(payload["summaries"])
        self.videos_path_label.setText(payload["videos"])
        self._set_idle_state()
        self.progress_bar.setValue(100)
        self._update_stats(len(results), len(results))
        if payload["cancelled"]:
            self._set_status(f"Scan cancelled. Partial reports written ({total_videos} videos).", YELLOW)
            self._log(core.LEVEL_WARNING, "CANCELLED", f"Partial scan: {counts[core.STATUS_OK]} OK, {counts[core.STATUS_PARTIAL]} partial, {counts[core.STATUS_ERROR]} errors.")
        elif counts[core.STATUS_ERROR] or counts[core.STATUS_PARTIAL]:
            self._set_status("Scan finished with limitations. Review the log and reports.", YELLOW)
            self._log(core.LEVEL_WARNING, "COMPLETED_WITH_LIMITATIONS", f"{counts[core.STATUS_OK]} OK, {counts[core.STATUS_PARTIAL]} partial, {counts[core.STATUS_ERROR]} errors; {total_videos} videos.")
        else:
            self._set_status(f"Scan complete: {total_videos} videos from {len(results)} channels.", GREEN)
            self._log(core.LEVEL_SUCCESS, "COMPLETED", f"All {len(results)} channels completed; {total_videos} videos collected.")
        self._log(core.LEVEL_SUCCESS, "", f"Report: {payload['summaries']}")
        self._log(core.LEVEL_SUCCESS, "", f"Report: {payload['videos']}")
        if self.close_when_done:
            QTimer.singleShot(250, self.close)

    def _update_stats(self, done: int, total: int) -> None:
        elapsed = max(0, int(time.monotonic() - self.scan_started_at)) if self.scan_started_at else 0
        mins, secs = divmod(elapsed, 60)
        self.stats_label.setText(f"Channels: {done}/{total}   ·   Videos: {self.total_videos_found}   ·   Errors: {self.error_count}   ·   Elapsed: {mins:02d}:{secs:02d}")

    def _tick_timer(self) -> None:
        if self.scanning:
            done, total = 0, len(self.entries)
            text = self.stats_label.text()
            try:
                first = text.split("·", 1)[0].strip().split(":", 1)[1].strip()
                done = int(first.split("/", 1)[0])
            except (IndexError, ValueError):
                pass
            self._update_stats(done, total)

    def _open_output_folder(self) -> None:
        folder = self.output_label.text().strip()
        if not folder:
            return
        try:
            if os.name == "nt":
                os.startfile(folder)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except OSError as exc:
            self._log(core.LEVEL_ERROR, "OPEN_FOLDER", f"Cannot open reports folder: {exc}")

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.scanning:
            answer = QMessageBox.question(
                self, "Scan in progress",
                "A scan is running. Cancel it, write partial reports, and exit?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.close_when_done = True
            self._request_cancel()
            event.ignore()
            return
        event.accept()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("YouTube Channel Analyzer")
    window = AnalyzerApp()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
