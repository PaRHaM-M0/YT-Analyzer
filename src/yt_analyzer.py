#!/usr/bin/env python3
"""PySide6 desktop application for YouTube Channel Analyzer."""
from __future__ import annotations

import os
import platform
import queue
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

# Support source execution and PyInstaller onedir execution.
APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
sys.path.insert(0, str(APP_DIR))

from PySide6.QtCore import Qt, QTimer, QUrl, qVersion
from PySide6.QtGui import QCloseEvent, QDesktopServices, QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QFrame,
    QToolButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import analyzer_core as core
import yt_diagnostics
from ui_theme import COLORS, install_theme

BG = COLORS["canvas"]
PANEL = COLORS["surface"]
INPUT = COLORS["surface_subtle"]
BORDER = COLORS["line"]
TEXT = COLORS["ink"]
DIM = COLORS["muted"]
BLUE = COLORS["accent"]
GREEN = COLORS["success"]
YELLOW = COLORS["warning"]
RED = COLORS["danger"]
GRAY = COLORS["muted"]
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
        self.resize(1220, 900)
        self.setMinimumSize(900, 680)
        self.entries: list[core.ChannelEntry] = []
        self.parse_stats: core.ParseStats | None = None
        self.source_name = ""
        self.cancel_event: threading.Event | None = None
        self.worker: threading.Thread | None = None
        self.scanning = False
        self.scan_started_at: float | None = None
        self.events: queue.Queue = queue.Queue()
        self.log_entries: list[str] = []
        self.session_id = ""
        self.total_videos_found = 0
        self.channels_completed = 0
        self.error_count = 0
        self.close_when_done = False
        self.selected_checkpoint_path: Path | None = None
        self.selected_report_path: Path | None = None
        self.summary_file_path: Path | None = None
        self.videos_file_path: Path | None = None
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
        ytdlp_version = core.yt_dlp.version.__version__ if core.YTDLP_AVAILABLE else "not installed"
        self._log(
            core.LEVEL_INFO,
            "APP_READY",
            f"Application ready | Python={platform.python_version()} | Qt={qVersion()} | "
            f"yt-dlp={ytdlp_version} | OS={platform.platform()}",
        )

    def _build_ui(self) -> None:
        install_theme(self)
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(13)

        header = QHBoxLayout()
        heading = QVBoxLayout()
        title = QLabel("YouTube Channel Analyzer")
        title.setObjectName("PageTitle")
        heading.addWidget(title)
        subtitle = QLabel(
            f"Public video metadata · up to {core.MAX_VIDEOS_PER_CHANNEL} newest videos per channel · no downloads or paid API"
        )
        subtitle.setObjectName("PageSubtitle")
        subtitle.setWordWrap(True)
        heading.addWidget(subtitle)
        header.addLayout(heading, 1)
        self.app_badge = QLabel("READY")
        self.app_badge.setObjectName("StatusBadge")
        self.app_badge.setProperty("mode", "ready")
        self.app_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.app_badge, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        left_panel = QWidget()
        left_panel.setMinimumWidth(340)
        left = QVBoxLayout(left_panel)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(10)

        input_card = QGroupBox("Channel list")
        input_card.setObjectName("Card")
        input_layout = QVBoxLayout(input_card)
        input_layout.setSpacing(7)
        file_caption = QLabel("Channel-list file")
        file_caption.setObjectName("Helper")
        input_layout.addWidget(file_caption)
        file_row = QHBoxLayout()
        self.file_label = QLineEdit("No Markdown file selected")
        self.file_label.setReadOnly(True)
        self.file_label.setToolTip("Select the private Markdown file containing your channel list.")
        self.file_button = QPushButton("Browse…")
        self.file_button.setObjectName("ToolButton")
        self.file_button.clicked.connect(self._browse_file)
        file_row.addWidget(self.file_label, 1)
        file_row.addWidget(self.file_button)
        input_layout.addLayout(file_row)

        output_caption = QLabel("Report folder")
        output_caption.setObjectName("Helper")
        input_layout.addWidget(output_caption)
        output_row = QHBoxLayout()
        self.output_label = QLineEdit(str(_default_output_dir()))
        self.output_label.setReadOnly(True)
        self.output_button = QPushButton("Choose…")
        self.output_button.setObjectName("ToolButton")
        self.output_button.clicked.connect(self._browse_output)
        output_row.addWidget(self.output_label, 1)
        output_row.addWidget(self.output_button)
        input_layout.addLayout(output_row)
        self.output_label.textChanged.connect(self._update_start_state)
        self.detected_label = QLabel("Select a list to detect channels.")
        self.detected_label.setObjectName("StatusNote")
        self.detected_label.setWordWrap(True)
        input_layout.addWidget(self.detected_label)
        left.addWidget(input_card)

        options_card = QGroupBox("Scan options")
        options_card.setObjectName("Card")
        options_layout = QVBoxLayout(options_card)
        options_layout.setSpacing(9)
        browser_title = QLabel("Browser session (optional)")
        browser_title.setObjectName("SectionTitle")
        options_layout.addWidget(browser_title)
        self.browser_combo = QComboBox()
        for label, name in BROWSER_OPTIONS:
            self.browser_combo.addItem(label, name)
        self.browser_combo.setAccessibleName("Optional browser session")
        options_layout.addWidget(self.browser_combo)
        cookie_note = QLabel("Usually leave this as None. If selected, close that browser before scanning.")
        cookie_note.setObjectName("Helper")
        cookie_note.setWordWrap(True)
        options_layout.addWidget(cookie_note)
        self.resume_check = QCheckBox("Resume matching previous scans automatically")
        self.resume_check.setChecked(True)
        self.resume_check.setToolTip("Reuse completed results for this channel list and output folder; retry incomplete channels.")
        options_layout.addWidget(self.resume_check)
        self.advanced_toggle = QToolButton()
        self.advanced_toggle.setText("Advanced options")
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.advanced_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.advanced_toggle.setObjectName("DisclosureButton")
        self.advanced_toggle.toggled.connect(self._toggle_advanced)
        options_layout.addWidget(self.advanced_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.advanced_panel = QFrame()
        self.advanced_panel.setObjectName("AdvancedPanel")
        advanced_layout = QVBoxLayout(self.advanced_panel)
        advanced_layout.setContentsMargins(0, 5, 0, 0)
        self.verbose_check = QCheckBox("Detailed video-level log")
        self.verbose_check.setToolTip("Adds one metadata line per video. Use for troubleshooting only.")
        advanced_layout.addWidget(self.verbose_check)
        self.checkpoint_button = QPushButton("Choose scan checkpoint…")
        self.checkpoint_button.clicked.connect(self._choose_checkpoint)
        advanced_layout.addWidget(self.checkpoint_button)
        self.auto_checkpoint_button = QPushButton("Use automatic match")
        self.auto_checkpoint_button.setObjectName("QuietButton")
        self.auto_checkpoint_button.setToolTip("Use a checkpoint matching this channel list and reports folder.")
        self.auto_checkpoint_button.clicked.connect(self._clear_checkpoint_selection)
        advanced_layout.addWidget(self.auto_checkpoint_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.checkpoint_label = QLabel("Automatic match: channel list + reports folder")
        self.checkpoint_label.setObjectName("Helper")
        self.checkpoint_label.setWordWrap(True)
        advanced_layout.addWidget(self.checkpoint_label)
        self.report_button = QPushButton("Load previous report pair…")
        self.report_button.clicked.connect(self._choose_previous_reports)
        advanced_layout.addWidget(self.report_button)
        self.report_label = QLabel("No previous report pair selected")
        self.report_label.setObjectName("Helper")
        self.report_label.setWordWrap(True)
        advanced_layout.addWidget(self.report_label)
        self.advanced_panel.hide()
        options_layout.addWidget(self.advanced_panel)
        self.resume_check.toggled.connect(self.checkpoint_button.setEnabled)
        self.resume_check.toggled.connect(self.auto_checkpoint_button.setEnabled)
        self.resume_check.toggled.connect(self.report_button.setEnabled)
        left.addWidget(options_card)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.start_button = QPushButton("Start scan")
        self.start_button.setObjectName("PrimaryButton")
        self.start_button.clicked.connect(self._start_scan)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("DangerButton")
        self.cancel_button.clicked.connect(self._request_cancel)
        actions.addWidget(self.start_button, 1)
        actions.addWidget(self.cancel_button)
        left.addLayout(actions)
        self.retry_button = QPushButton("Retry failed items only")
        self.retry_button.setObjectName("ToolButton")
        self.retry_button.setToolTip("Use a saved checkpoint or previous report pair; do not start a fresh scan if no previous results exist.")
        self.retry_button.clicked.connect(self._retry_failed_only)
        left.addWidget(self.retry_button)

        progress_card = QGroupBox("Progress")
        progress_card.setObjectName("Card")
        progress_layout = QVBoxLayout(progress_card)
        progress_layout.setSpacing(8)
        self.status_label = QLabel("Ready to scan.")
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("SectionTitle")
        progress_layout.addWidget(self.status_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        progress_layout.addWidget(self.progress_bar)
        self.stats_label = QLabel("Channels: 0/0   ·   Videos: 0   ·   Errors: 0   ·   Unknown dates: 0   ·   Unknown durations: 0   ·   Elapsed: 00:00")
        self.stats_label.setObjectName("Meta")
        self.stats_label.setWordWrap(True)
        progress_layout.addWidget(self.stats_label)
        left.addWidget(progress_card)

        reports_card = QGroupBox("Reports")
        reports_card.setObjectName("Card")
        reports_layout = QVBoxLayout(reports_card)
        reports_layout.setSpacing(7)
        self.summary_path_label = QLabel("channel_summaries.md · Not generated yet")
        self.summary_path_label.setWordWrap(True)
        self.summary_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.videos_path_label = QLabel("all_videos.md · Not generated yet")
        self.videos_path_label.setWordWrap(True)
        self.videos_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        reports_layout.addWidget(self.summary_path_label)
        reports_layout.addWidget(self.videos_path_label)
        report_actions = QHBoxLayout()
        self.open_summary_button = QPushButton("Open summary")
        self.open_summary_button.clicked.connect(self._open_summary_report)
        self.open_videos_button = QPushButton("Open video details")
        self.open_videos_button.clicked.connect(self._open_videos_report)
        self.open_folder_button = QPushButton("Open folder")
        self.open_folder_button.clicked.connect(self._open_output_folder)
        for button in (self.open_summary_button, self.open_videos_button, self.open_folder_button):
            button.setEnabled(False)
            report_actions.addWidget(button)
        reports_layout.addLayout(report_actions)
        left.addWidget(reports_card)
        left.addStretch(1)

        log_card = QGroupBox("Activity log")
        log_card.setObjectName("Card")
        log_layout = QVBoxLayout(log_card)
        log_layout.setSpacing(9)
        log_header = QHBoxLayout()
        log_intro = QVBoxLayout()
        log_title = QLabel("Scan activity")
        log_title.setStyleSheet("font-size: 14pt; font-weight: 700;")
        log_intro.addWidget(log_title)
        log_caption = QLabel("Timestamped events, per-channel results and diagnostic details")
        log_caption.setStyleSheet(f"color: {DIM}; font-size: 9pt;")
        log_intro.addWidget(log_caption)
        log_header.addLayout(log_intro, 1)
        self.log_count_label = QLabel("0 events")
        self.log_count_label.setObjectName("Meta")
        log_header.addWidget(self.log_count_label, 0, Qt.AlignmentFlag.AlignVCenter)
        self.diagnostics_button = QPushButton("Run diagnostics")
        self.diagnostics_button.clicked.connect(self._run_diagnostics)
        log_header.addWidget(self.diagnostics_button)
        self.copy_log_button = QPushButton("Copy all")
        self.copy_log_button.setObjectName("ToolButton")
        self.copy_log_button.setToolTip("Copy the complete log, including entries not currently visible, to the clipboard.")
        self.copy_log_button.clicked.connect(self._copy_log)
        log_header.addWidget(self.copy_log_button)
        self.clear_log_button = QPushButton("Clear")
        self.clear_log_button.setObjectName("ToolButton")
        self.clear_log_button.clicked.connect(self._clear_log)
        log_header.addWidget(self.clear_log_button)
        log_layout.addLayout(log_header)
        filter_row = QHBoxLayout()
        self.log_search = QLineEdit()
        self.log_search.setClearButtonEnabled(True)
        self.log_search.setPlaceholderText("Search channel, event, or message")
        self.log_search.textChanged.connect(self._render_log)
        filter_row.addWidget(self.log_search, 1)
        self.log_level_filter = QComboBox()
        self.log_level_filter.addItems(["All levels", "Info", "Success", "Warning", "Error", "Debug"])
        self.log_level_filter.currentIndexChanged.connect(self._render_log)
        filter_row.addWidget(self.log_level_filter)
        log_layout.addLayout(filter_row)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Scan activity will appear here.")
        self.log_view.document().setMaximumBlockCount(20000)
        log_layout.addWidget(self.log_view, 1)
        log_footer = QLabel("Detailed video-level events are optional and can be enabled under Advanced options.")
        log_footer.setObjectName("Helper")
        log_footer.setWordWrap(True)
        log_layout.addWidget(log_footer)

        scan_scroll = QScrollArea()
        scan_scroll.setWidgetResizable(True)
        scan_scroll.setFrameShape(QFrame.Shape.NoFrame)
        scan_scroll.setWidget(left_panel)
        self.tabs = QTabWidget()
        self.tabs.addTab(scan_scroll, "Scan")
        activity_page = QWidget()
        activity_layout = QVBoxLayout(activity_page)
        activity_layout.setContentsMargins(0, 0, 0, 0)
        activity_layout.addWidget(log_card)
        self.tabs.addTab(activity_page, "Activity")
        root.addWidget(self.tabs, 1)
        self.statusBar().showMessage("Ready")

    def _update_start_state(self, *_args) -> None:
        available = bool(self.entries) and bool(self.output_label.text().strip()) and core.YTDLP_AVAILABLE and not self.scanning
        self.start_button.setEnabled(available)
        self.retry_button.setEnabled(available)

    def _set_idle_state(self) -> None:
        self.scanning = False
        self._update_start_state()
        self._update_start_state()
        self.cancel_button.setEnabled(False)
        self.resume_check.setEnabled(True)
        self.checkpoint_button.setEnabled(self.resume_check.isChecked())
        self.auto_checkpoint_button.setEnabled(self.resume_check.isChecked())
        self.report_button.setEnabled(self.resume_check.isChecked())
        self.app_badge.setText("READY")
        self.app_badge.setProperty("mode", "ready")
        self.app_badge.style().unpolish(self.app_badge)
        self.app_badge.style().polish(self.app_badge)
        for widget in (self.file_button, self.output_button, self.browser_combo,
                       self.verbose_check, self.diagnostics_button, self.advanced_toggle):
            widget.setEnabled(True)
        self.open_folder_button.setEnabled(bool(self.summary_file_path or self.videos_file_path))
        self.open_summary_button.setEnabled(bool(self.summary_file_path and self.summary_file_path.exists()))
        self.open_videos_button.setEnabled(bool(self.videos_file_path and self.videos_file_path.exists()))

    def _set_scanning_state(self) -> None:
        self.scanning = True
        self.start_button.setEnabled(False)
        self.retry_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.checkpoint_button.setEnabled(False)
        self.auto_checkpoint_button.setEnabled(False)
        self.report_button.setEnabled(False)
        self.resume_check.setEnabled(False)
        self.app_badge.setText("SCANNING")
        self.app_badge.setProperty("mode", "scanning")
        self.app_badge.style().unpolish(self.app_badge)
        self.app_badge.style().polish(self.app_badge)
        for widget in (self.file_button, self.output_button, self.browser_combo,
                       self.verbose_check, self.diagnostics_button, self.advanced_toggle):
            widget.setEnabled(False)

    def _set_status(self, text: str, color: str) -> None:
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color: {color}; font-weight: 650;")

    def _toggle_advanced(self, opened: bool) -> None:
        self.advanced_panel.setVisible(opened)
        self.advanced_toggle.setArrowType(Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow)

    def _log(self, level: str, code: str, message: str) -> None:
        from html import escape

        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        level_name = {
            core.LEVEL_INFO: "INFO",
            core.LEVEL_SUCCESS: "SUCCESS",
            core.LEVEL_WARNING: "WARNING",
            core.LEVEL_ERROR: "ERROR",
            core.LEVEL_DEBUG: "DEBUG",
        }.get(level, "INFO")
        clean_message = " ".join(str(message).replace("\r", " ").split())
        code_text = code or "-"
        plain_line = f"{stamp} | {level_name:<7} | session={self.session_id or '-'} | {code_text} | {clean_message}"
        self.log_entries.append(plain_line)
        filtered = bool(self.log_search.text().strip()) or self.log_level_filter.currentIndex() != 0
        if filtered:
            self._render_log()
        else:
            color = LOG_COLORS.get(level, BLUE)
            cursor = self.log_view.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertHtml(
                f'<span style="color:{DIM}">{escape(stamp)}</span>  '
                f'<span style="color:{color}; font-weight:700">{level_name}</span>  '
                f'<span style="color:{DIM}">[{escape(code_text)}]</span>  '
                f'<span style="color:{TEXT}">{escape(clean_message)}</span><br>'
            )
            self.log_view.setTextCursor(cursor)
            self.log_view.ensureCursorVisible()
            self.log_count_label.setText(f"{len(self.log_entries):,} events")
        if level == core.LEVEL_ERROR:
            self.error_count += 1

    def _render_log(self, *_):
        from html import escape

        needle = self.log_search.text().strip().casefold()
        wanted = self.log_level_filter.currentText().casefold()
        self.log_view.clear()
        visible = 0
        cursor = self.log_view.textCursor()
        for line in self.log_entries:
            parts = [part.strip() for part in line.split("|", 4)]
            if len(parts) < 5:
                continue
            stamp, level_name, session, code_text, message = parts
            if needle and needle not in line.casefold():
                continue
            if wanted != "all levels" and wanted != level_name.casefold():
                continue
            level_key = {
                "ERROR": core.LEVEL_ERROR, "WARNING": core.LEVEL_WARNING,
                "SUCCESS": core.LEVEL_SUCCESS, "DEBUG": core.LEVEL_DEBUG,
                "INFO": core.LEVEL_INFO,
            }.get(level_name, core.LEVEL_INFO)
            color = LOG_COLORS.get(level_key, BLUE)
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertHtml(
                f'<span style="color:{DIM}">{escape(stamp)}</span>  '
                f'<span style="color:{color}; font-weight:700">{escape(level_name)}</span>  '
                f'<span style="color:{DIM}">[{escape(code_text)}]</span>  '
                f'<span style="color:{TEXT}">{escape(message)}</span><br>'
            )
            visible += 1
        self.log_view.setTextCursor(cursor)
        self.log_view.ensureCursorVisible()
        self.log_count_label.setText(f"{visible:,} shown / {len(self.log_entries):,} events" if needle or wanted != "all levels" else f"{len(self.log_entries):,} events")

    def _copy_log(self) -> None:
        if not self.log_entries:
            self.statusBar().showMessage("There are no log entries to copy.", 3500)
            return
        QApplication.clipboard().setText("\n".join(self.log_entries))
        self.statusBar().showMessage(
            f"Copied {len(self.log_entries):,} log entries to the clipboard.", 4500
        )

    def _clear_log(self) -> None:
        self.log_entries.clear()
        self.log_view.clear()
        self.log_count_label.setText("0 events")
        self.statusBar().showMessage("Log cleared.", 2500)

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

    def _load_channels_file(self, path: str, *, log_success: bool = True) -> bool:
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
        self._update_start_state()
        self.summary_file_path = None
        self.videos_file_path = None
        self.open_summary_button.setEnabled(False)
        self.open_videos_button.setEnabled(False)
        self.open_folder_button.setEnabled(False)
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
        if log_success:
            self._log(
                core.LEVEL_SUCCESS,
                "INPUT_PARSED",
                f"Loaded {len(entries)} unique channels from {self.source_name} | "
                f"duplicates_skipped={stats.duplicates_skipped} | "
                f"non_channel_links_skipped={stats.non_channel_urls_skipped} | "
                f"unrecognized_nonempty_lines={stats.unrecognized_lines}",
            )
        return True

    def _run_diagnostics(self) -> None:
        self.diagnostics_button.setEnabled(False)
        self._log(core.LEVEL_INFO, "", "Running environment diagnostics…")
        def work() -> None:
            try:
                for check in yt_diagnostics.run_diagnostics(check_network=True):
                    level = {
                        yt_diagnostics.STATUS_OK: core.LEVEL_SUCCESS,
                        yt_diagnostics.STATUS_MISSING: core.LEVEL_ERROR,
                        yt_diagnostics.STATUS_WARNING: core.LEVEL_WARNING,
                        yt_diagnostics.STATUS_ERROR: core.LEVEL_ERROR,
                    }.get(check.status, core.LEVEL_INFO)
                    self.events.put(("log", (level, "DIAGNOSTICS", f"{check.name}: {check.detail}")))
            except Exception as exc:
                self.events.put(("log", (core.LEVEL_ERROR, "DIAGNOSTICS_FAILED", str(exc))))
            finally:
                self.events.put(("diagnostics_done", None))
        threading.Thread(target=work, daemon=True, name="diagnostics").start()

    def _clear_checkpoint_selection(self) -> None:
        self.selected_checkpoint_path = None
        self.selected_report_path = None
        self.checkpoint_label.setText("Automatic match: current channel list and reports folder")
        self.report_label.setText("No previous report pair selected")

    def _choose_previous_reports(self) -> None:
        start_dir = self.selected_report_path.parent if self.selected_report_path else self.output_label.text()
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Load previous Markdown reports",
            start_dir,
            "Previous scan reports (channel_summaries.md all_videos.md)",
        )
        if selected:
            self.selected_report_path = Path(selected)
            self.selected_checkpoint_path = None
            self.checkpoint_label.setText("Automatic checkpoint selection")
            self.report_label.setText(f"Selected report: {self.selected_report_path.name} (both reports required)")

    def _choose_checkpoint(self) -> None:
        start_dir = (
            self.selected_checkpoint_path.parent
            if self.selected_checkpoint_path is not None
            else core.checkpoint_directory()
        )
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Choose a previous scan state",
            str(start_dir),
            "Analyzer scan states (*.json)",
        )
        if selected:
            self.selected_checkpoint_path = Path(selected)
            self.selected_report_path = None
            self.report_label.setText("No previous report pair selected")
            self.checkpoint_label.setText(f"Selected state: {self.selected_checkpoint_path.name}")

    def _retry_failed_only(self) -> None:
        if self.scanning:
            return
        self.resume_check.setChecked(True)
        self._start_scan(retry_only=True)

    def _start_scan(self, retry_only: bool = False) -> None:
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
        if not self._load_channels_file(file_path, log_success=False):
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
        expected_checkpoint = core.scan_checkpoint_path(file_path, out_path, self.entries)
        checkpoint_path = expected_checkpoint if self.resume_check.isChecked() else None
        if checkpoint_path is not None and self.selected_checkpoint_path is not None:
            if self.selected_checkpoint_path.stem != expected_checkpoint.stem:
                QMessageBox.warning(
                    self,
                    "Checkpoint does not match",
                    "The selected scan state was created for a different channel list or reports folder. Choose the matching state or clear the selection.",
                )
                return
            checkpoint_path = self.selected_checkpoint_path
        report_path = self.selected_report_path if self.resume_check.isChecked() else None
        if (
            not retry_only
            and self.resume_check.isChecked()
            and report_path is None
            and self.selected_checkpoint_path is None
            and not (checkpoint_path and Path(checkpoint_path).is_file())
            and (out_path / "channel_summaries.md").is_file()
            and (out_path / "all_videos.md").is_file()
        ):
            choice = QMessageBox.question(
                self,
                "Previous reports found",
                "A previous report pair exists in this folder. Load it and resume completed results instead of overwriting it with a fresh scan?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Yes,
            )
            if choice == QMessageBox.StandardButton.Cancel:
                return
            if choice == QMessageBox.StandardButton.Yes:
                report_path = out_path / "channel_summaries.md"
        if retry_only and report_path is None and not (checkpoint_path and Path(checkpoint_path).is_file()):
            automatic_report = out_path / "channel_summaries.md"
            automatic_videos = out_path / "all_videos.md"
            if automatic_report.is_file() and automatic_videos.is_file():
                report_path = automatic_report
            else:
                QMessageBox.information(
                    self,
                    "No previous scan to retry",
                    "No matching checkpoint or report pair was found. Select previous reports or run Start scan first.",
                )
                return
        if report_path is not None:
            companion = report_path.parent / (
                "all_videos.md" if report_path.name.lower() == "channel_summaries.md" else "channel_summaries.md"
            )
            if report_path.name.lower() not in {"channel_summaries.md", "all_videos.md"} or not report_path.is_file() or not companion.is_file():
                QMessageBox.warning(
                    self,
                    "Previous reports incomplete",
                    "Select either report from a folder containing both channel_summaries.md and all_videos.md.",
                )
                return
        self.cancel_event = threading.Event()
        self.session_id = uuid.uuid4().hex[:10].upper()
        self.total_videos_found = 0
        self.channels_completed = 0
        self.error_count = 0
        self.unknown_date_count = 0
        self.unknown_duration_count = 0
        self.scan_started_at = time.monotonic()
        self.progress_bar.setValue(0)
        self.summary_path_label.setText("channel_summaries.md · Not generated yet")
        self.videos_path_label.setText("all_videos.md · Not generated yet")
        self._set_scanning_state()
        self._set_status(f"Starting scan of {len(self.entries)} channel(s)…", BLUE)
        ytdlp_version = core.yt_dlp.version.__version__
        runtime_names = ", ".join(core.detect_js_runtimes()) or "none detected"
        self._log(
            core.LEVEL_INFO,
            "SESSION_START",
            f"run_id={self.session_id} | mode={'retry-failed-only' if retry_only else 'scan-or-resume'} | "
            f"channels={len(self.entries)} | "
            f"input={self.source_name} | output={output_dir} | "
            f"resume_checkpoint={checkpoint_path or 'disabled'} | "
            f"previous_reports={report_path or 'automatic'}",
        )
        if report_path is not None:
            self._log(
                core.LEVEL_INFO,
                "RESUME_STATE",
                "The selected previous Markdown report pair will be imported; old dates without exact-source metadata will be verified again.",
            )
        elif checkpoint_path is not None:
            checkpoint_exists = Path(checkpoint_path).exists()
            self._log(
                core.LEVEL_INFO,
                "RESUME_STATE",
                "A matching previous scan state was found; completed channels will be reused and failed channels retried."
                if checkpoint_exists else "No matching previous scan state was found; starting a fresh scan.",
            )
        if self.parse_stats is not None:
            self._log(
                core.LEVEL_INFO,
                "INPUT_SUMMARY",
                f"lines={self.parse_stats.total_lines} | "
                f"channels={self.parse_stats.channels_found} | "
                f"duplicates_skipped={self.parse_stats.duplicates_skipped} | "
                f"non_channel_links_skipped={self.parse_stats.non_channel_urls_skipped} | "
                f"unrecognized_nonempty_lines={self.parse_stats.unrecognized_lines}",
            )
        self._log(
            core.LEVEL_INFO,
            "ENVIRONMENT",
            f"OS={platform.platform()} | Python={platform.python_version()} | "
            f"Qt={qVersion()} | yt-dlp={ytdlp_version} | JS_runtimes={runtime_names}",
        )
        self._log(
            core.LEVEL_INFO,
            "SCAN_OPTIONS",
            f"max_videos_per_channel={core.MAX_VIDEOS_PER_CHANNEL} | "
            f"channel_list_flat=True | exact_date_per_video=True | "
            f"video_downloads=False | request_sleep_seconds={core.REQUEST_SLEEP_INTERVAL_SECONDS} | "
            f"cookies_browser={browser_name or 'none'} | "
            f"detailed_video_log={verbose}",
        )
        self.worker = threading.Thread(
            target=self._scan_worker,
            args=(list(self.entries), str(out_path), cookies, verbose, self.source_name, checkpoint_path, report_path),
            daemon=True,
            name="scan-worker",
        )
        self.worker.start()

    def _scan_worker(self, entries, output_dir, cookies, verbose, source_name, checkpoint_path, report_path) -> None:
        cancel = self.cancel_event
        def on_log(level, code, message):
            self.events.put(("log", (level, code, message)))
        def on_result(index, result):
            self.events.put(("channel_result", result))
        def on_progress(done, total, name, videos):
            self.events.put(("progress", (done, total, name, videos)))
        try:
            resume_results = None
            if report_path is not None:
                resume_results = core.load_previous_reports(report_path, entries)
                completed_count = sum(
                    result.status in (core.STATUS_OK, core.STATUS_PARTIAL) and not result.error_code
                    for result in resume_results.values()
                )
                date_refresh_count = sum(
                    bool(result.videos) and not result.exact_dates_verified
                    for result in resume_results.values()
                )
                on_log(
                    core.LEVEL_INFO,
                    "PREVIOUS_REPORTS_LOADED",
                    f"Imported {len(resume_results)}/{len(entries)} channel(s); "
                    f"{completed_count} appear complete; {date_refresh_count} channel(s) need exact-date verification; "
                    f"failed or unmatched channels will be scanned again.",
                )
            results = core.scan_all_channels(
                entries, cookies_from_browser=cookies, verbose=verbose,
                cancel_event=cancel, on_log=on_log, on_progress=on_progress,
                on_result=on_result, checkpoint_path=checkpoint_path,
                resume_results=resume_results,
            )
            summaries = core.write_channel_summaries(results, output_dir, source_name=source_name)
            videos = core.write_all_videos(results, output_dir)
            if checkpoint_path is not None and not (cancel and cancel.is_set()) and all(
                result.status in (core.STATUS_OK, core.STATUS_PARTIAL) and not result.error_code
                for result in results
            ):
                core.clear_scan_checkpoint(checkpoint_path)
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
            elif kind == "channel_result":
                result = payload
                self.error_count += result.error_count or int(result.status == core.STATUS_ERROR or bool(result.error_code))
                self.unknown_date_count += sum(video.upload_date is None for video in result.videos)
                self.unknown_duration_count += sum(video.duration_seconds is None for video in result.videos)
                self._update_stats(self.channels_completed, len(self.entries))
            elif kind == "progress":
                done, total, name, videos = payload
                self.channels_completed = done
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
        total_errors = sum(
            result.error_count or int(result.status == core.STATUS_ERROR or bool(result.error_code))
            for result in results
        )
        unknown_dates = sum(video.upload_date is None for result in results for video in result.videos)
        unknown_durations = sum(video.duration_seconds is None for result in results for video in result.videos)
        self.unknown_date_count = unknown_dates
        self.unknown_duration_count = unknown_durations
        self.error_count = total_errors
        self.summary_file_path = Path(payload["summaries"])
        self.videos_file_path = Path(payload["videos"])
        self.summary_path_label.setText(f"channel_summaries.md · {payload['summaries']}")
        self.videos_path_label.setText(f"all_videos.md · {payload['videos']}")
        self.selected_report_path = None
        self.selected_checkpoint_path = None
        self.report_label.setText("No previous report pair selected")
        self.checkpoint_label.setText("Automatic match: current channel list and reports folder")
        self._set_idle_state()
        self.channels_completed = sum(
            result.status != core.STATUS_SKIPPED for result in results
        )
        self._update_stats(self.channels_completed, len(results))
        if not payload["cancelled"]:
            self.progress_bar.setValue(100)
        elapsed = max(0.0, time.monotonic() - self.scan_started_at) if self.scan_started_at else 0.0
        run_summary = (
            f"run_id={self.session_id} | elapsed={elapsed:.1f}s | "
            f"channels_ok={counts[core.STATUS_OK]} | "
            f"channels_partial={counts[core.STATUS_PARTIAL]} | "
            f"channels_error={counts[core.STATUS_ERROR]} | scan_errors={total_errors} | "
            f"channels_skipped={counts[core.STATUS_SKIPPED]} | videos={total_videos} | "
            f"unknown_dates={unknown_dates} | unknown_durations={unknown_durations}"
        )
        if payload["cancelled"]:
            self._set_status(f"Scan cancelled. Partial reports written ({total_videos} videos).", YELLOW)
            self._log(core.LEVEL_WARNING, "CANCELLED", "Scan was cancelled; partial reports were written.")
            self._log(core.LEVEL_WARNING, "RUN_SUMMARY", run_summary)
        elif counts[core.STATUS_ERROR] or counts[core.STATUS_PARTIAL]:
            self._set_status("Scan finished with limitations. Review the log and reports.", YELLOW)
            self._log(core.LEVEL_WARNING, "COMPLETED_WITH_LIMITATIONS", "Some channels returned incomplete data or errors.")
            self._log(core.LEVEL_WARNING, "RUN_SUMMARY", run_summary)
        else:
            self._set_status(f"Scan complete: {total_videos} videos from {len(results)} channels.", GREEN)
            self._log(core.LEVEL_SUCCESS, "COMPLETED", "Every channel completed without reported limitations.")
            self._log(core.LEVEL_SUCCESS, "RUN_SUMMARY", run_summary)
        self._log(core.LEVEL_SUCCESS, "REPORT_WRITTEN", f"channel_summaries.md | {payload['summaries']}")
        self._log(core.LEVEL_SUCCESS, "REPORT_WRITTEN", f"all_videos.md | {payload['videos']}")
        if self.close_when_done:
            QTimer.singleShot(250, self.close)

    def _update_stats(self, done: int, total: int) -> None:
        elapsed = max(0, int(time.monotonic() - self.scan_started_at)) if self.scan_started_at else 0
        mins, secs = divmod(elapsed, 60)
        self.stats_label.setText(
            f"Channels: {done}/{total}   ·   Videos: {self.total_videos_found}   ·   "
            f"Errors: {self.error_count}   ·   Unknown dates: {self.unknown_date_count}   ·   "
            f"Unknown durations: {self.unknown_duration_count}   ·   Elapsed: {mins:02d}:{secs:02d}"
        )

    def _tick_timer(self) -> None:
        if self.scanning:
            self._update_stats(self.channels_completed, len(self.entries))

    def _open_path(self, path: Path | None, label: str) -> None:
        if path is None or not path.exists():
            self.statusBar().showMessage(f"{label} is not available yet.", 3500)
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self._log(core.LEVEL_ERROR, "OPEN_REPORT", f"Cannot open {label}: {path}")

    def _open_summary_report(self) -> None:
        self._open_path(self.summary_file_path, "Summary report")

    def _open_videos_report(self) -> None:
        self._open_path(self.videos_file_path, "Video details report")

    def _open_output_folder(self) -> None:
        folder = Path(self.output_label.text().strip())
        if not folder.exists():
            self.statusBar().showMessage("The reports folder does not exist yet.", 3500)
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self._log(core.LEVEL_ERROR, "OPEN_FOLDER", f"Cannot open reports folder: {folder}")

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
    window.showMaximized()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
