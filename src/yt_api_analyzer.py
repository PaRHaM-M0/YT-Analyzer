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
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHeaderView,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import youtube_api_core as api_core  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[1]
GUIDE_PATH = APP_ROOT / "docs" / "YOUTUBE_DATA_API_KEY_GUIDE.md"


class ChannelSelectionDialog(QDialog):
    """Six-column checkbox grid for choosing which parsed channels to scan."""

    COLUMN_COUNT = 6

    def __init__(self, entries, selected_indices, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Review and select channels")
        self.resize(1120, 700)
        self.setMinimumSize(860, 540)
        self.entries = list(entries)
        self.selected_indices = set(selected_indices)
        self.setStyleSheet("""
            QDialog { background:#f5f6fa; color:#20232b; font-family:'Segoe UI'; }
            QTableWidget { background:#fff; border:1px solid #dfe3eb; border-radius:8px; gridline-color:#e7eaf0; }
            QHeaderView::section { background:#edf2f9; color:#485466; padding:8px; border:0; border-right:1px solid #dfe3eb; font-weight:600; }
            QPushButton { background:#fff; border:1px solid #d8dce5; border-radius:7px; padding:8px 13px; font-weight:600; }
            QPushButton:hover { background:#edf4ff; }
            QPushButton#Apply { color:white; background:#1677e8; border-color:#1677e8; }
            QLabel#SelectedCount { color:#1557a0; font-weight:700; }
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 15, 16, 14)
        root.setSpacing(10)
        intro = QLabel("Choose which channels to include. All parsed channels are selected by default; click a cell to toggle it.")
        intro.setWordWrap(True)
        root.addWidget(intro)

        self.table = QTableWidget(self)
        self.table.setColumnCount(self.COLUMN_COUNT)
        self.table.setHorizontalHeaderLabels([f"Column {index}" for index in range(1, self.COLUMN_COUNT + 1)])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setMinimumHeight(380)
        self.table.setRowCount((len(self.entries) + self.COLUMN_COUNT - 1) // self.COLUMN_COUNT)
        for index, entry in enumerate(self.entries):
            row, column = divmod(index, self.COLUMN_COUNT)
            display_handle = entry.handle or entry.url
            item = QTableWidgetItem(f"{entry.name}\n{display_handle}")
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if index in self.selected_indices else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, index)
            item.setToolTip(f"{entry.url}\nCategory: {entry.category}")
            self.table.setItem(row, column, item)
            self.table.setRowHeight(row, 62)
        self.table.itemChanged.connect(self._update_count)
        root.addWidget(self.table, 1)

        footer = QHBoxLayout()
        self.select_all_button = QPushButton("Select all")
        self.select_all_button.clicked.connect(lambda: self._set_all(True))
        self.deselect_all_button = QPushButton("Deselect all")
        self.deselect_all_button.clicked.connect(lambda: self._set_all(False))
        footer.addWidget(self.select_all_button)
        footer.addWidget(self.deselect_all_button)
        self.count_label = QLabel()
        self.count_label.setObjectName("SelectedCount")
        footer.addWidget(self.count_label)
        footer.addStretch(1)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        self.apply_button = QPushButton("Apply selection")
        self.apply_button.setObjectName("Apply")
        self.apply_button.clicked.connect(self._apply)
        footer.addWidget(self.cancel_button)
        footer.addWidget(self.apply_button)
        root.addLayout(footer)
        self._update_count()

    def _set_all(self, checked):
        self.table.blockSignals(True)
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for row in range(self.table.rowCount()):
            for column in range(self.table.columnCount()):
                item = self.table.item(row, column)
                if item is not None:
                    item.setCheckState(state)
        self.table.blockSignals(False)
        self._update_count()

    def _update_count(self, *_):
        selected = 0
        indices = set()
        for row in range(self.table.rowCount()):
            for column in range(self.table.columnCount()):
                item = self.table.item(row, column)
                if item is not None and item.checkState() == Qt.CheckState.Checked:
                    selected += 1
                    indices.add(int(item.data(Qt.ItemDataRole.UserRole)))
        self.selected_indices = indices
        self.count_label.setText(f"Selected: {selected} / {len(self.entries)}")

    def _apply(self):
        self._update_count()
        self.accept()


class ScanWorker(QThread):
    log = Signal(str, str, str)
    progress = Signal(int, int, str, int)
    completed = Signal(object, int, int, str, str)
    failed = Signal(str)

    def __init__(self, entries, api_key, output_dir, source_name, cancel_event, cached_videos=None):
        super().__init__()
        self.entries = entries
        self.api_key = api_key
        self.output_dir = output_dir
        self.source_name = source_name
        self.cancel_event = cancel_event
        self.cached_videos = cached_videos or {}

    def run(self):
        try:
            results, quota_units, search_calls = api_core.scan_all_channels(
                self.entries,
                self.api_key,
                cancel_event=self.cancel_event,
                on_log=lambda level, code, message: self.log.emit(level, code, message),
                on_progress=lambda done, total, name, videos: self.progress.emit(done, total, name, videos),
                cached_videos=self.cached_videos,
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
        self.selected_indices: set[int] = set()
        self.parse_stats = None
        self.source_path: Path | None = None
        self.cancel_event: threading.Event | None = None
        self.worker: ScanWorker | None = None
        self.last_results = None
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
        self.review_channels_button = QPushButton("Review channels…")
        self.review_channels_button.clicked.connect(self.review_channels)
        self.review_channels_button.setEnabled(False)
        file_row.addWidget(self.file_input, 1)
        file_row.addWidget(self.browse_file)
        file_row.addWidget(self.review_channels_button)
        form.addRow("Channel list", file_row)

        out_row = QHBoxLayout()
        self.output_input = QLineEdit(str(APP_ROOT / "api_reports"))
        self.output_input.setReadOnly(True)
        self.browse_output = QPushButton("Choose folder…")
        self.browse_output.clicked.connect(self.choose_output)
        out_row.addWidget(self.output_input, 1)
        out_row.addWidget(self.browse_output)
        form.addRow("Reports folder", out_row)

        reuse_row = QHBoxLayout()
        self.reuse_report_input = QLineEdit()
        self.reuse_report_input.setReadOnly(True)
        self.reuse_report_input.setPlaceholderText("Optional: reuse exact dates and durations from a prior report pair")
        self.browse_reuse_report = QPushButton("Choose prior all_videos.md…")
        self.browse_reuse_report.clicked.connect(self.choose_reuse_report)
        reuse_row.addWidget(self.reuse_report_input, 1)
        reuse_row.addWidget(self.browse_reuse_report)
        form.addRow("Reuse previous data", reuse_row)
        root.addWidget(config)

        self.parse_label = QLabel("Choose a Markdown file to inspect its channel links.")
        self.parse_label.setWordWrap(True)
        self.parse_label.setStyleSheet("background:#eaf3ff; color:#1557a0; border-radius:7px; padding:8px;")
        root.addWidget(self.parse_label)

        self.quota_note = QLabel("Quota estimate: roughly 5–9 API units per selected channel, depending on how many candidates are needed (ID/handle URLs). Reused metadata can lower video-list requests. Public metadata only; API key is not saved.")
        self.quota_note.setWordWrap(True)
        self.quota_note.setStyleSheet("color:#535e70; background:#fff8e7; border:1px solid #f1dfab; border-radius:7px; padding:8px;")
        root.addWidget(self.quota_note)

        controls = QHBoxLayout()
        self.guide_button = QPushButton("Open API-key setup guide")
        self.guide_button.clicked.connect(self.open_guide)
        self.start_button = QPushButton("Start API scan")
        self.start_button.setObjectName("Start")
        self.start_button.clicked.connect(self.start_scan)
        self.export_button = QPushButton("Export latest reports")
        self.export_button.clicked.connect(self.export_latest_reports)
        self.export_button.setEnabled(False)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("Cancel")
        self.cancel_button.clicked.connect(self.cancel_scan)
        controls.addWidget(self.guide_button)
        controls.addStretch(1)
        controls.addWidget(self.export_button)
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
        self.selected_indices = set(range(len(entries)))
        self.parse_stats = stats
        self.file_input.setText(path)
        self.review_channels_button.setEnabled(bool(entries))
        self._update_channel_selection_label()
        self._append_log("INFO", "INPUT_PARSED", f"Loaded {len(entries)} unique channels from {self.source_path.name}.")

    def review_channels(self):
        if not self.entries:
            return
        dialog = ChannelSelectionDialog(self.entries, self.selected_indices, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.selected_indices = dialog.selected_indices
            self._update_channel_selection_label()
            self._append_log("INFO", "CHANNEL_SELECTION", f"Selected {len(self.selected_indices)} of {len(self.entries)} channel(s).")

    def _update_channel_selection_label(self):
        if self.parse_stats is None:
            return
        self.parse_label.setText(
            f"Parsed {len(self.entries)} unique channel(s) · selected: {len(self.selected_indices)} · "
            f"duplicates skipped: {self.parse_stats.duplicates_skipped} · "
            f"non-channel URLs skipped: {self.parse_stats.non_channel_urls_skipped} · "
            f"unrecognized lines: {self.parse_stats.unrecognized_lines}"
        )
        self.quota_note.setText(
            f"Quota estimate: about {5 * len(self.selected_indices)}–{9 * len(self.selected_indices)} units "
            f"for selected channels (5–9 each depending on candidate count; ID/handle URLs). "
            "Reused metadata may lower the videos.list portion; public metadata only and API key is not saved. "
            "Legacy /c/ links may require an extra expensive API search."
        )

    def choose_reuse_report(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose a previous exact-metadata report",
            self.output_input.text(),
            "Markdown report (all_videos.md)",
        )
        if not path:
            return
        if Path(path).name.casefold() != "all_videos.md":
            QMessageBox.warning(self, "Choose all_videos.md", "Select the all_videos.md file from the earlier report folder.")
            return
        self.reuse_report_input.setText(path)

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
        selected_entries = [entry for index, entry in enumerate(self.entries) if index in self.selected_indices]
        if not selected_entries:
            QMessageBox.warning(self, "No channels selected", "Select at least one channel with Review channels… before scanning.")
            return
        api_key = self.key_input.text().strip()
        if not api_key:
            QMessageBox.warning(self, "API key required", "Enter a YouTube Data API v3 key. Use the setup guide if needed.")
            self.key_input.setFocus()
            return
        out = Path(self.output_input.text())
        existing = [out / "channel_summaries.md", out / "all_videos.md"]
        present = [p.name for p in existing if p.exists()]
        requested_reuse = self.reuse_report_input.text().strip()
        reuse_path = Path(requested_reuse) if requested_reuse else out / "all_videos.md"
        try:
            cached_videos = api_core.load_cached_videos(reuse_path, selected_entries)
        except (OSError, UnicodeError, ValueError) as exc:
            QMessageBox.warning(self, "Could not read previous report", str(exc))
            return
        cached_count = sum(len(videos) for videos in cached_videos.values())
        if requested_reuse and not cached_count:
            QMessageBox.warning(
                self,
                "No reusable metadata found",
                "This report pair has no matching channel rows with both an exact UTC date and duration from a trusted metadata source. No scan was started.",
            )
            return
        if present:
            reuse_note = f"\n\n{cached_count} exact date+duration row(s) can be reused; the uploads list will still be checked for the 100-video target." if cached_count else "\n\nNo reusable exact date+duration rows were found."
            answer = QMessageBox.question(
                self,
                "Replace existing reports?",
                "These report files already exist:\n\n" + "\n".join(present) + reuse_note + "\n\nReplace them with this API scan?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.cancel_event = threading.Event()
        self.started_at = time.monotonic()
        self.progress.setRange(0, len(selected_entries))
        self.progress.setValue(0)
        self.status_label.setText(f"Starting · {len(selected_entries)} selected channel(s)")
        self.worker = ScanWorker(selected_entries, api_key, out, self.source_path.name, self.cancel_event, cached_videos)
        if cached_count:
            self._append_log("INFO", "REUSE_PREVIOUS_REPORT", f"Loaded {cached_count} exact date+duration video row(s); current uploads playlists will be checked and uncached IDs fetched from the API.")
        self.worker.log.connect(self._on_log)
        self.worker.progress.connect(self._on_progress)
        self.worker.completed.connect(self._on_completed)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()
        self._set_busy(True)
        self._append_log("INFO", "SCAN_START", f"Starting API scan for {len(selected_entries)} selected channel(s). Key is not logged or saved.")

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

    def export_latest_reports(self):
        if not self.last_results:
            return
        out = Path(self.output_input.text()).expanduser()
        summary = out / "channel_summaries.md"
        videos = out / "all_videos.md"
        if summary.exists() or videos.exists():
            answer = QMessageBox.question(
                self,
                "Replace reports?",
                f"Overwrite the latest report files in {out}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        summary_path, videos_path = api_core.write_reports(self.last_results, out, self.source_path.name if self.source_path else "manual export")
        self._append_log("SUCCESS", "REPORT_EXPORTED", f"Manually exported {summary_path} and {videos_path}")
        self.status_label.setText(f"Reports exported to {out}")

    def _on_completed(self, results, quota_units, search_calls, summary_path, videos_path):
        self.last_results = results
        self.export_button.setEnabled(bool(results))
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
        for widget in (self.key_input, self.show_key, self.file_input, self.browse_file, self.output_input, self.browse_output, self.reuse_report_input, self.browse_reuse_report, self.guide_button, self.start_button):
            widget.setEnabled(not busy)
        self.review_channels_button.setEnabled(not busy and bool(self.entries))
        self.export_button.setEnabled(not busy and bool(self.last_results))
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
