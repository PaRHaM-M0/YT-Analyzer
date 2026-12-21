"""Polished PySide6 desktop app for the YouTube Data API edition."""
from __future__ import annotations

import html
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import youtube_api_core as api_core  # noqa: E402
from ui_theme import COLORS, install_theme  # noqa: E402

APP_ROOT = Path(__file__).resolve().parents[1]
GUIDE_PATH = APP_ROOT / "docs" / "YOUTUBE_DATA_API_KEY_GUIDE.md"


class ChannelSelectionDialog(QDialog):
    """Searchable, sortable, accessible multi-select table for channel records."""

    def __init__(self, entries, selected_indices, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose channels")
        self.resize(970, 760)
        self.setMinimumSize(760, 560)
        install_theme(self)
        self.entries = list(entries)
        self.selected_indices = set(selected_indices)
        self._visible_indices: set[int] = set()

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(15)

        title = QLabel("Choose channels")
        title.setObjectName("PageTitle")
        root.addWidget(title)
        self.subtitle = QLabel("Select the channels to include in this scan.")
        self.subtitle.setObjectName("PageSubtitle")
        root.addWidget(self.subtitle)

        controls = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setPlaceholderText("Search channel name or handle")
        self.search_input.setAccessibleName("Search channels")
        self.search_input.textChanged.connect(self._apply_filters)
        controls.addWidget(self.search_input, 1)
        self.category_filter = QComboBox()
        self.category_filter.addItem("All categories", "")
        for category in sorted({str(entry.category).strip() for entry in self.entries if str(entry.category).strip()}, key=str.casefold):
            self.category_filter.addItem(category, category)
        self.category_filter.setMinimumWidth(165)
        self.category_filter.setAccessibleName("Filter channels by category")
        self.category_filter.currentIndexChanged.connect(self._apply_filters)
        controls.addWidget(self.category_filter)
        self.sort_combo = QComboBox()
        self.sort_combo.addItem("Name A–Z", "name")
        self.sort_combo.addItem("Original file order", "source")
        self.sort_combo.setAccessibleName("Sort channels")
        self.sort_combo.currentIndexChanged.connect(self._sort_rows)
        controls.addWidget(self.sort_combo)
        root.addLayout(controls)

        bulk = QHBoxLayout()
        self.select_visible_button = QPushButton("Select visible")
        self.select_visible_button.clicked.connect(lambda: self._set_visible(True))
        self.clear_visible_button = QPushButton("Clear visible")
        self.clear_visible_button.clicked.connect(lambda: self._set_visible(False))
        self.select_all_button = QPushButton("Select all channels")
        self.select_all_button.clicked.connect(lambda: self._set_all(True))
        self.clear_all_button = QPushButton("Clear selection")
        self.clear_all_button.setObjectName("QuietButton")
        self.clear_all_button.clicked.connect(lambda: self._set_all(False))
        bulk.addWidget(self.select_visible_button)
        bulk.addWidget(self.clear_visible_button)
        bulk.addStretch(1)
        bulk.addWidget(self.select_all_button)
        bulk.addWidget(self.clear_all_button)
        root.addLayout(bulk)

        self.table = QTableWidget(len(self.entries), 5, self)
        self.table.setHorizontalHeaderLabels(["", "Channel", "Handle", "Category", "Source order"])
        self.table.setColumnHidden(4, True)
        self.table.setColumnWidth(0, 58)
        self.table.setColumnWidth(1, 310)
        self.table.setColumnWidth(2, 190)
        self.table.setColumnWidth(3, 150)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSortIndicatorShown(True)
        self.table.setSortingEnabled(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(54)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.table.setAccessibleName("Channel selection table")
        self.table.itemChanged.connect(self._item_changed)
        self.table.cellClicked.connect(self._cell_clicked)
        for index, entry in enumerate(self.entries):
            self._populate_row(index, entry)
        root.addWidget(self.table, 1)

        self.empty_label = QLabel("No channels match. Clear the search or category filter.")
        self.empty_label.setObjectName("Helper")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.hide()
        root.addWidget(self.empty_label)

        footer = QHBoxLayout()
        self.count_label = QLabel()
        self.count_label.setObjectName("SelectedCount")
        footer.addWidget(self.count_label)
        footer.addStretch(1)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button)
        self.apply_button = QPushButton("Use selection")
        self.apply_button.setObjectName("PrimaryButton")
        self.apply_button.clicked.connect(self._apply)
        footer.addWidget(self.apply_button)
        root.addLayout(footer)
        self._sort_rows()
        self._update_count()

    def _populate_row(self, row: int, entry) -> None:
        source_index = row
        check = QTableWidgetItem()
        check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
        check.setCheckState(Qt.CheckState.Checked if source_index in self.selected_indices else Qt.CheckState.Unchecked)
        check.setData(Qt.ItemDataRole.UserRole, source_index)
        check.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        name = QTableWidgetItem(str(entry.name))
        handle = QTableWidgetItem(str(entry.handle or "—"))
        category = QTableWidgetItem(str(entry.category or "—"))
        source = QTableWidgetItem(f"{source_index:06d}")
        for item in (name, handle, category, source):
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            item.setData(Qt.ItemDataRole.UserRole, source_index)
            item.setToolTip(f"{entry.name}\n{entry.url}" + (f"\n{entry.category}" if entry.category else ""))
        name.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        self.table.setItem(row, 0, check)
        self.table.setItem(row, 1, name)
        self.table.setItem(row, 2, handle)
        self.table.setItem(row, 3, category)
        self.table.setItem(row, 4, source)

    def _source_index(self, row: int) -> int:
        item = self.table.item(row, 0)
        return int(item.data(Qt.ItemDataRole.UserRole)) if item else -1

    def _item_changed(self, item) -> None:
        if item.column() != 0:
            return
        index = int(item.data(Qt.ItemDataRole.UserRole))
        if item.checkState() == Qt.CheckState.Checked:
            self.selected_indices.add(index)
        else:
            self.selected_indices.discard(index)
        self._update_count()

    def _cell_clicked(self, row: int, column: int) -> None:
        if column == 0:
            return  # The native checkbox already toggled.
        check = self.table.item(row, 0)
        if check is not None:
            check.setCheckState(Qt.CheckState.Unchecked if check.checkState() == Qt.CheckState.Checked else Qt.CheckState.Checked)

    def _apply_filters(self, *_):
        needle = self.search_input.text().strip().casefold()
        category = str(self.category_filter.currentData() or "").casefold()
        visible = set()
        for row in range(self.table.rowCount()):
            idx = self._source_index(row)
            entry = self.entries[idx]
            matches_text = not needle or needle in " ".join((entry.name, entry.handle, entry.url, entry.category)).casefold()
            matches_category = not category or str(entry.category).casefold() == category
            show = matches_text and matches_category
            self.table.setRowHidden(row, not show)
            if show:
                visible.add(idx)
        self._visible_indices = visible
        self.empty_label.setVisible(not visible)
        self._update_count()

    def _sort_rows(self, *_):
        order = self.sort_combo.currentData() if hasattr(self, "sort_combo") else "name"
        self.table.setSortingEnabled(False)
        column = 1 if order == "name" else 4
        self.table.sortItems(column, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        self._apply_filters()

    def _set_visible(self, checked: bool):
        for row in range(self.table.rowCount()):
            if self.table.isRowHidden(row):
                continue
            item = self.table.item(row, 0)
            if item is not None:
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def _set_all(self, checked: bool):
        self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is None:
                continue
            index = int(item.data(Qt.ItemDataRole.UserRole))
            if checked:
                self.selected_indices.add(index)
                item.setCheckState(Qt.CheckState.Checked)
            else:
                self.selected_indices.discard(index)
                item.setCheckState(Qt.CheckState.Unchecked)
        self.table.blockSignals(False)
        self._update_count()

    def _update_count(self):
        visible_selected = len(self.selected_indices & self._visible_indices) if hasattr(self, "_visible_indices") else 0
        self.count_label.setText(
            f"{len(self.selected_indices)} selected of {len(self.entries)}"
            + (f" · {visible_selected} in view" if len(self._visible_indices) != len(self.entries) else "")
        )
        self.apply_button.setText(f"Use selection ({len(self.selected_indices)})")
        self.apply_button.setEnabled(bool(self.selected_indices))
        self.select_visible_button.setText(f"Select visible ({len(self._visible_indices)})")
        self.clear_visible_button.setText(f"Clear visible ({len(self._visible_indices)})")

    def _apply(self):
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
                self.entries, self.api_key, cancel_event=self.cancel_event,
                on_log=lambda level, code, message: self.log.emit(level, code, message),
                on_progress=lambda done, total, name, videos: self.progress.emit(done, total, name, videos),
                cached_videos=self.cached_videos,
            )
            summary_path, videos_path = api_core.write_reports(results, self.output_dir, self.source_name)
            self.completed.emit(results, quota_units, search_calls, str(summary_path), str(videos_path))
        except Exception as exc:
            self.failed.emit(str(exc))


class ApiAnalyzerApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("YouTube Channel Analyzer")
        self.resize(1120, 900)
        self.setMinimumSize(880, 680)
        self.entries = []
        self.selected_indices: set[int] = set()
        self.parse_stats = None
        self.source_path: Path | None = None
        self.cancel_event: threading.Event | None = None
        self.worker: ScanWorker | None = None
        self.last_results = None
        self.last_summary_path: Path | None = None
        self.last_videos_path: Path | None = None
        self.started_at = 0.0
        self._build_ui()
        self._set_busy(False)
        self.escape_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.escape_shortcut.activated.connect(self.cancel_scan)

    def _build_ui(self):
        install_theme(self)
        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 19, 24, 16)
        layout.setSpacing(13)

        header = QHBoxLayout()
        title_stack = QVBoxLayout()
        title = QLabel("YouTube Channel Analyzer")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Analyze public channel metadata and create clear, reusable reports")
        subtitle.setObjectName("PageSubtitle")
        title_stack.addWidget(title)
        title_stack.addWidget(subtitle)
        header.addLayout(title_stack, 1)
        edition = QLabel("DATA API")
        edition.setAlignment(Qt.AlignmentFlag.AlignCenter)
        edition.setStyleSheet("color:#185ABC;background:#EAF1FC;border-radius:10px;padding:7px 12px;font-size:8pt;font-weight:700;letter-spacing:1px;")
        header.addWidget(edition, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)

        self.tabs = QTabWidget()
        self.scan_page = QWidget()
        scan_layout = QVBoxLayout(self.scan_page)
        scan_layout.setContentsMargins(16, 16, 16, 15)
        scan_layout.setSpacing(12)

        channels_card = self._make_card("Channel list", "Choose a Markdown file, then review which channels to scan.")
        channels_layout = channels_card.layout()
        file_row = QHBoxLayout()
        self.file_input = QLineEdit()
        self.file_input.setReadOnly(True)
        self.file_input.setPlaceholderText("No channel list selected")
        self.file_input.setAccessibleName("Channel list file")
        self.browse_file = QPushButton("Choose file…")
        self.browse_file.clicked.connect(self.choose_file)
        file_row.addWidget(self.file_input, 1)
        file_row.addWidget(self.browse_file)
        channels_layout.addLayout(file_row)
        channel_footer = QHBoxLayout()
        self.parse_label = QLabel("No file loaded yet")
        self.parse_label.setObjectName("Helper")
        self.parse_label.setWordWrap(True)
        channel_footer.addWidget(self.parse_label, 1)
        self.review_channels_button = QPushButton("Review channels")
        self.review_channels_button.clicked.connect(self.review_channels)
        self.review_channels_button.setEnabled(False)
        channel_footer.addWidget(self.review_channels_button)
        channels_layout.addLayout(channel_footer)
        scan_layout.addWidget(channels_card)

        key_card = self._make_card("YouTube API key", "Used only in memory during this session; never written to reports or logs.")
        key_layout = key_card.layout()
        key_row = QHBoxLayout()
        self.key_input = QLineEdit()
        self.key_input.setPlaceholderText("Paste your YouTube Data API v3 key")
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_input.setAccessibleName("YouTube Data API key")
        self.key_input.textChanged.connect(self._update_readiness)
        self.show_key = QCheckBox("Show key")
        self.show_key.toggled.connect(lambda checked: self.key_input.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password))
        self.guide_button = QPushButton("How to get a key")
        self.guide_button.setObjectName("QuietButton")
        self.guide_button.clicked.connect(self.open_guide)
        key_row.addWidget(self.key_input, 1)
        key_row.addWidget(self.show_key)
        key_row.addWidget(self.guide_button)
        key_layout.addLayout(key_row)
        scan_layout.addWidget(key_card)

        output_card = self._make_card("Report destination", "Reports are created automatically when a scan finishes.")
        output_layout = output_card.layout()
        output_row = QHBoxLayout()
        self.output_input = QLineEdit(str(APP_ROOT / "api_reports"))
        self.output_input.setReadOnly(True)
        self.output_input.setAccessibleName("Report output folder")
        self.browse_output = QPushButton("Choose folder…")
        self.browse_output.clicked.connect(self.choose_output)
        output_row.addWidget(self.output_input, 1)
        output_row.addWidget(self.browse_output)
        output_layout.addLayout(output_row)
        self.advanced_toggle = QToolButton()
        self.advanced_toggle.setText("Advanced options")
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.advanced_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.advanced_toggle.toggled.connect(self._toggle_advanced)
        self.advanced_toggle.setStyleSheet("QToolButton { border:0; background:transparent; color:#185ABC; padding:7px 0; text-align:left; }")
        output_layout.addWidget(self.advanced_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.advanced_panel = QFrame()
        self.advanced_panel.setObjectName("AdvancedPanel")
        advanced_layout = QVBoxLayout(self.advanced_panel)
        advanced_layout.setContentsMargins(0, 5, 0, 0)
        self.reuse_report_input = QLineEdit()
        self.reuse_report_input.setReadOnly(True)
        self.reuse_report_input.setPlaceholderText("Optional: reuse verified metadata from a previous all_videos.md")
        self.reuse_report_input.setAccessibleName("Previous report for metadata reuse")
        self.browse_reuse_report = QPushButton("Choose previous report…")
        self.browse_reuse_report.clicked.connect(self.choose_reuse_report)
        reuse_row = QHBoxLayout()
        reuse_row.addWidget(self.reuse_report_input, 1)
        reuse_row.addWidget(self.browse_reuse_report)
        advanced_layout.addLayout(reuse_row)
        reuse_help = QLabel("Only exact dates and durations are reused. The current public uploads list is still checked.")
        reuse_help.setObjectName("Helper")
        reuse_help.setWordWrap(True)
        advanced_layout.addWidget(reuse_help)
        self.advanced_panel.hide()
        output_layout.addWidget(self.advanced_panel)
        scan_layout.addWidget(output_card)

        self.quota_note = QLabel("Choose channels to see a quota estimate. Legacy /c/ links may require an additional search request.")
        self.quota_note.setObjectName("Helper")
        self.quota_note.setWordWrap(True)
        self.quota_note.setStyleSheet("background:#F8FAFC;border:1px solid #E4E9F0;border-radius:9px;padding:10px 12px;color:#536273;")
        scan_layout.addWidget(self.quota_note)

        progress_card = self._make_card("Scan status")
        progress_layout = progress_card.layout()
        progress_top = QHBoxLayout()
        self.status_label = QLabel("Ready when your channel list and API key are set.")
        self.status_label.setObjectName("SectionTitle")
        self.status_label.setWordWrap(True)
        progress_top.addWidget(self.status_label, 1)
        self.progress_counts = QLabel("0 / 0 channels")
        self.progress_counts.setObjectName("Meta")
        progress_top.addWidget(self.progress_counts, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        progress_layout.addLayout(progress_top)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        progress_layout.addWidget(self.progress)
        self.current_channel_label = QLabel("No scan in progress")
        self.current_channel_label.setObjectName("Helper")
        progress_layout.addWidget(self.current_channel_label)
        self.result_counts = QLabel("Videos: 0   ·   Quota: 0 units")
        self.result_counts.setObjectName("Meta")
        progress_layout.addWidget(self.result_counts)
        scan_layout.addWidget(progress_card)

        results_card = self._make_card("Latest results", "Channel status and report links appear here after a scan.")
        results_layout = results_card.layout()
        self.results_table = QTableWidget(0, 5)
        self.results_table.setHorizontalHeaderLabels(["Channel", "Status", "Videos", "Latest upload", "Details"])
        self.results_table.verticalHeader().setVisible(False)
        self.results_table.setAlternatingRowColors(True)
        self.results_table.setShowGrid(False)
        self.results_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.results_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.results_table.setMinimumHeight(150)
        self.results_table.setMaximumHeight(235)
        self.results_table.horizontalHeader().setStretchLastSection(True)
        self.results_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        results_layout.addWidget(self.results_table)
        result_actions = QHBoxLayout()
        self.report_path_label = QLabel("No reports yet")
        self.report_path_label.setObjectName("Meta")
        self.report_path_label.setWordWrap(True)
        result_actions.addWidget(self.report_path_label, 1)
        self.open_summary_button = QPushButton("Open summary")
        self.open_summary_button.clicked.connect(self.open_summary)
        self.open_folder_button = QPushButton("Open folder")
        self.open_folder_button.clicked.connect(self.open_output_folder)
        self.export_button = QPushButton("Save a copy…")
        self.export_button.clicked.connect(self.export_latest_reports)
        for button in (self.open_summary_button, self.open_folder_button, self.export_button):
            button.setEnabled(False)
        result_actions.addWidget(self.open_summary_button)
        result_actions.addWidget(self.open_folder_button)
        result_actions.addWidget(self.export_button)
        results_layout.addLayout(result_actions)
        scan_layout.addWidget(results_card)
        scan_layout.addStretch(1)

        scan_scroll = QScrollArea()
        scan_scroll.setWidgetResizable(True)
        scan_scroll.setFrameShape(QFrame.Shape.NoFrame)
        scan_scroll.setWidget(self.scan_page)
        self.tabs.addTab(scan_scroll, "Scan & reports")

        self.activity_page = QWidget()
        activity_layout = QVBoxLayout(self.activity_page)
        activity_layout.setContentsMargins(16, 16, 16, 15)
        activity_layout.setSpacing(12)
        activity_header = QHBoxLayout()
        activity_title = QLabel("Activity")
        activity_title.setObjectName("SectionTitle")
        activity_header.addWidget(activity_title)
        self.log_count_label = QLabel("0 events")
        self.log_count_label.setObjectName("Meta")
        activity_header.addWidget(self.log_count_label)
        activity_header.addStretch(1)
        self.copy_log_button = QPushButton("Copy visible")
        self.copy_log_button.clicked.connect(self.copy_visible_log)
        self.clear_log_button = QPushButton("Clear")
        self.clear_log_button.clicked.connect(self.clear_log)
        activity_header.addWidget(self.copy_log_button)
        activity_header.addWidget(self.clear_log_button)
        activity_layout.addLayout(activity_header)
        filter_row = QHBoxLayout()
        self.log_search = QLineEdit()
        self.log_search.setClearButtonEnabled(True)
        self.log_search.setPlaceholderText("Filter activity by channel, message, or code")
        self.log_search.textChanged.connect(self._filter_logs)
        filter_row.addWidget(self.log_search, 1)
        self.log_level_filter = QComboBox()
        self.log_level_filter.addItems(["All levels", "Info", "Success", "Warning", "Error"])
        self.log_level_filter.currentIndexChanged.connect(self._filter_logs)
        filter_row.addWidget(self.log_level_filter)
        activity_layout.addLayout(filter_row)
        self.log_view = QListWidget()
        self.log_view.setAlternatingRowColors(True)
        self.log_view.setWordWrap(True)
        self.log_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        activity_layout.addWidget(self.log_view, 1)
        self.activity_empty_label = QLabel("Scan activity will appear here. Detailed API keys are never included.")
        self.activity_empty_label.setObjectName("Helper")
        activity_layout.addWidget(self.activity_empty_label)
        self.tabs.addTab(self.activity_page, "Activity")
        layout.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        self.readiness_label = QLabel("Choose a channel list and enter your API key to begin.")
        self.readiness_label.setObjectName("Helper")
        self.readiness_label.setWordWrap(True)
        footer.addWidget(self.readiness_label, 1)
        self.start_button = QPushButton("Start scan")
        self.start_button.setObjectName("PrimaryButton")
        self.start_button.clicked.connect(self.start_scan)
        self.cancel_button = QPushButton("Cancel scan")
        self.cancel_button.setObjectName("DangerButton")
        self.cancel_button.clicked.connect(self.cancel_scan)
        footer.addWidget(self.start_button)
        footer.addWidget(self.cancel_button)
        layout.addLayout(footer)
        self._append_log("Info", "APP_READY", "Data API edition ready. The API key stays in memory only.")
        self._update_readiness()

    @staticmethod
    def _make_card(title_text: str, helper_text: str = "") -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        box = QVBoxLayout(card)
        box.setContentsMargins(17, 15, 17, 15)
        box.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel(title_text)
        title.setObjectName("SectionTitle")
        header.addWidget(title)
        header.addStretch(1)
        box.addLayout(header)
        if helper_text:
            helper = QLabel(helper_text)
            helper.setObjectName("Helper")
            helper.setWordWrap(True)
            box.addWidget(helper)
        return card

    def _toggle_advanced(self, opened: bool):
        self.advanced_panel.setVisible(opened)
        self.advanced_toggle.setArrowType(Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow)

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose channel list", str(self.source_path.parent) if self.source_path else "", "Markdown files (*.md);;All files (*.*)")
        if not path:
            return
        try:
            entries, stats = api_core.parse_channels_file(path)
        except (OSError, UnicodeError, ValueError) as exc:
            self.parse_label.setText(f"Could not read this file: {exc}")
            self.parse_label.setStyleSheet("color:#B42332;")
            self._append_log("Error", "FILE_PARSE_FAILED", str(exc))
            return
        self.source_path = Path(path)
        self.entries = entries
        self.selected_indices = set(range(len(entries)))
        self.parse_stats = stats
        self.file_input.setText(path)
        self.review_channels_button.setEnabled(bool(entries))
        self.review_channels_button.setText(f"Review {len(entries)} channels")
        self.last_results = None
        self.last_summary_path = None
        self.last_videos_path = None
        self.results_table.setRowCount(0)
        self.report_path_label.setText("No reports for this channel list yet")
        for button in (self.open_summary_button, self.open_folder_button, self.export_button):
            button.setEnabled(False)
        self.parse_label.setStyleSheet("")
        self._update_channel_selection_label()
        self._update_readiness()
        self._append_log("Success", "INPUT_PARSED", f"Loaded {len(entries)} unique channels from {self.source_path.name}.")

    def review_channels(self):
        if not self.entries:
            return
        dialog = ChannelSelectionDialog(self.entries, self.selected_indices, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.selected_indices = dialog.selected_indices
            self._update_channel_selection_label()
            self._update_readiness()
            self._append_log("Info", "CHANNEL_SELECTION", f"Selected {len(self.selected_indices)} of {len(self.entries)} channels.")

    def _update_channel_selection_label(self):
        if self.parse_stats is None:
            self.parse_label.setText("No file loaded yet")
            self.quota_note.setText("Choose channels to see a quota estimate. Legacy /c/ links may require an additional search request.")
            return
        detail = []
        if self.parse_stats.duplicates_skipped:
            detail.append(f"{self.parse_stats.duplicates_skipped} duplicates skipped")
        if self.parse_stats.non_channel_urls_skipped:
            detail.append(f"{self.parse_stats.non_channel_urls_skipped} non-channel links skipped")
        if self.parse_stats.unrecognized_lines:
            detail.append(f"{self.parse_stats.unrecognized_lines} unrecognized lines")
        self.parse_label.setText(f"{len(self.entries)} unique channels · {len(self.selected_indices)} selected" + (" · " + " · ".join(detail) if detail else ""))
        count = len(self.selected_indices)
        self.quota_note.setText(
            f"Estimated quota: about {5 * count}–{9 * count} API units for {count} selected channel(s). "
            "A legacy /c/ URL may need an extra search call. Actual usage is shown after scanning."
        )

    def choose_reuse_report(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose prior all_videos.md", self.output_input.text(), "Markdown report (all_videos.md)")
        if not path:
            return
        if Path(path).name.casefold() != "all_videos.md":
            QMessageBox.warning(self, "Choose all_videos.md", "Select the all_videos.md file from the earlier report folder.")
            return
        self.reuse_report_input.setText(path)

    def choose_output(self):
        path = QFileDialog.getExistingDirectory(self, "Choose report folder", self.output_input.text())
        if path:
            self.output_input.setText(path)

    def open_guide(self):
        if GUIDE_PATH.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(GUIDE_PATH)))
        else:
            QMessageBox.information(self, "Setup guide", f"The guide file is missing:\n{GUIDE_PATH}")

    def _update_readiness(self, *_):
        ready = bool(self.entries and self.selected_indices and self.key_input.text().strip())
        self.start_button.setEnabled(ready and self.cancel_event is None)
        if self.cancel_event is not None:
            message = "Scanning… You can cancel; completed channels will be kept."
        elif not self.entries:
            message = "Choose a Markdown channel list to begin."
        elif not self.selected_indices:
            message = "No channels selected. Review the list and select at least one."
        elif not self.key_input.text().strip():
            message = "Add your YouTube Data API key to enable scanning."
        else:
            message = f"Ready to scan {len(self.selected_indices)} channel(s)."
        self.readiness_label.setText(message)
        self.cancel_button.setEnabled(self.cancel_event is not None and not self.cancel_event.is_set())
        self.review_channels_button.setEnabled(bool(self.entries) and self.cancel_event is None)
        if self.source_path is not None:
            self.review_channels_button.setText(f"Review {len(self.entries)} channels · {len(self.selected_indices)} selected")

    def start_scan(self):
        if not self.entries or self.source_path is None or not self.selected_indices or not self.key_input.text().strip():
            self._update_readiness()
            return
        selected_entries = [entry for index, entry in enumerate(self.entries) if index in self.selected_indices]
        api_key = self.key_input.text().strip()
        out = Path(self.output_input.text()).expanduser()
        out.mkdir(parents=True, exist_ok=True)
        requested_reuse = self.reuse_report_input.text().strip()
        reuse_path = Path(requested_reuse) if requested_reuse else out / "all_videos.md"
        try:
            cached_videos = api_core.load_cached_videos(reuse_path, selected_entries)
        except (OSError, UnicodeError, ValueError) as exc:
            self._append_log("Error", "PREVIOUS_REPORT_READ_FAILED", str(exc))
            QMessageBox.warning(self, "Could not read previous report", str(exc))
            return
        cached_count = sum(len(videos) for videos in cached_videos.values())
        if requested_reuse and not cached_count:
            QMessageBox.warning(self, "No reusable metadata", "No matching rows with an exact date and duration were found. No scan was started.")
            return
        present = [p.name for p in (out / "channel_summaries.md", out / "all_videos.md") if p.exists()]
        if present:
            answer = QMessageBox.question(
                self, "Replace existing reports?",
                "These report files already exist:\n\n" + "\n".join(present) + "\n\nReplace them with this scan?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.cancel_event = threading.Event()
        self.started_at = time.monotonic()
        self.progress.setValue(0)
        self.progress_counts.setText(f"0 / {len(selected_entries)} channels")
        self.current_channel_label.setText("Starting scan…")
        self.result_counts.setText("Videos: 0   ·   Quota: calculating")
        self.tabs.setCurrentIndex(0)
        self.worker = ScanWorker(selected_entries, api_key, out, self.source_path.name, self.cancel_event, cached_videos)
        if cached_count:
            self._append_log("Info", "REUSE_PREVIOUS_REPORT", f"Found {cached_count} exact date+duration rows; live and Shorts classification is refreshed from the API.")
        self.worker.log.connect(self._on_log)
        self.worker.progress.connect(self._on_progress)
        self.worker.completed.connect(self._on_completed)
        self.worker.failed.connect(self._on_failed)
        self._set_busy(True)
        self.worker.start()
        self._append_log("Info", "SCAN_START", f"Scanning {len(selected_entries)} selected channel(s).")

    def cancel_scan(self):
        if self.cancel_event is not None and not self.cancel_event.is_set():
            self.cancel_event.set()
            self.status_label.setText("Finishing the current API request before stopping…")
            self._append_log("Warning", "CANCEL_REQUESTED", "Cancellation requested; the current API request may finish first.")
            self._update_readiness()

    def _on_log(self, level, code, message):
        self._append_log(str(level).title(), code, message)

    def _on_progress(self, done, total, name, videos):
        self.progress.setValue(round(done * 100 / total) if total else 0)
        self.progress_counts.setText(f"{done} / {total} channels")
        self.current_channel_label.setText(f"Current channel: {name}")
        self.result_counts.setText(f"Videos collected: {videos}   ·   Scan in progress")

    def _populate_results(self, results):
        self.results_table.setRowCount(len(results))
        for row, result in enumerate(results):
            dates = [video.upload_date for video in result.videos if video.upload_date]
            latest = max(dates).isoformat() if dates else "—"
            detail = result.error_message or result.error_code or "Complete"
            values = [
                result.channel_title or result.entry.name,
                result.status.replace("_", " ").title(),
                str(len(result.videos)),
                latest,
                detail,
            ]
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setToolTip(str(text))
                if column == 1 and result.status in (api_core.STATUS_OK, api_core.STATUS_PARTIAL, api_core.STATUS_ERROR):
                    item.setForeground(QColor({api_core.STATUS_OK: COLORS["success"], api_core.STATUS_PARTIAL: COLORS["warning"], api_core.STATUS_ERROR: COLORS["danger"]}[result.status]))
                self.results_table.setItem(row, column, item)
        self.results_table.resizeRowsToContents()

    def _on_completed(self, results, quota_units, search_calls, summary_path, videos_path):
        self.last_results = results
        self.last_summary_path = Path(summary_path)
        self.last_videos_path = Path(videos_path)
        counts = {status: sum(result.status == status for result in results) for status in (api_core.STATUS_OK, api_core.STATUS_PARTIAL, api_core.STATUS_ERROR, api_core.STATUS_SKIPPED, api_core.STATUS_CANCELLED)}
        elapsed = time.monotonic() - self.started_at
        self.progress.setValue(self.progress.maximum())
        self.progress_counts.setText(f"{len(results)} / {len(results)} channels")
        self.current_channel_label.setText(f"Finished in {elapsed:.1f} seconds")
        self.result_counts.setText(f"Videos: {sum(len(r.videos) for r in results)}   ·   Quota: {quota_units} units   ·   Search calls: {search_calls}")
        self.status_label.setText(f"Complete · {counts[api_core.STATUS_OK]} successful · {counts[api_core.STATUS_PARTIAL]} partial · {counts[api_core.STATUS_ERROR]} errors")
        self._populate_results(results)
        self.report_path_label.setText(f"Reports saved in {Path(summary_path).parent}")
        for button in (self.open_summary_button, self.open_folder_button, self.export_button):
            button.setEnabled(bool(results))
        self._append_log("Success", "REPORT_WRITTEN", str(summary_path))
        self._append_log("Success", "REPORT_WRITTEN", str(videos_path))
        self._append_log("Info", "QUOTA_USAGE", f"Estimated quota used: {quota_units} units; search.list calls: {search_calls}.")
        self._set_busy(False)
        self.cancel_event = None
        self._update_readiness()

    def export_latest_reports(self):
        if not self.last_results:
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder for report copies", self.output_input.text())
        if not folder:
            return
        destination = Path(folder)
        current = Path(self.output_input.text()).expanduser().resolve()
        if destination.resolve() == current:
            self.status_label.setText("Reports are already saved in this folder.")
            return
        existing = [destination / "channel_summaries.md", destination / "all_videos.md"]
        present = [path.name for path in existing if path.exists()]
        if present:
            answer = QMessageBox.question(
                self, "Replace reports in this folder?",
                f"These files already exist in the selected folder:\n\n{', '.join(present)}\n\nReplace them?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        summary, videos = api_core.write_reports(self.last_results, destination, self.source_path.name if self.source_path else "manual export")
        self._append_log("Success", "REPORT_EXPORTED", f"Saved report copies to {destination}")
        self.status_label.setText("A copy of both reports was saved.")

    def open_summary(self):
        if self.last_summary_path and self.last_summary_path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_summary_path)))

    def open_output_folder(self):
        folder = self.last_summary_path.parent if self.last_summary_path else Path(self.output_input.text())
        if folder.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _on_failed(self, message):
        self._append_log("Error", "SCAN_FAILED", message)
        self.status_label.setText("Scan stopped with an error. See Activity for details.")
        self._set_busy(False)
        self.cancel_event = None
        self._update_readiness()

    def _append_log(self, level, code, message):
        stamp = time.strftime("%H:%M:%S")
        clean = str(message).replace("\n", " ").strip()
        item = QListWidgetItem(f"{stamp}   {level.upper():<7}   {code or '—'}   {clean}")
        item.setData(Qt.ItemDataRole.UserRole, (level.casefold(), clean, code))
        color = {"success": COLORS["success"], "warning": COLORS["warning"], "error": COLORS["danger"], "info": COLORS["muted"]}.get(level.casefold(), COLORS["muted"])
        item.setForeground(__import__("PySide6.QtGui", fromlist=["QColor"]).QColor(color))
        item.setToolTip(html.escape(clean))
        self.log_view.addItem(item)
        while self.log_view.count() > 3000:
            self.log_view.takeItem(0)
        self.log_view.scrollToBottom()
        self.log_count_label.setText(f"{self.log_view.count()} events")
        self.activity_empty_label.setVisible(self.log_view.count() == 0)
        self._filter_logs()

    def _filter_logs(self, *_):
        needle = self.log_search.text().strip().casefold()
        wanted = self.log_level_filter.currentText().casefold()
        visible = 0
        for index in range(self.log_view.count()):
            item = self.log_view.item(index)
            level, message, code = item.data(Qt.ItemDataRole.UserRole)
            match_text = not needle or needle in f"{message} {code}".casefold()
            match_level = wanted == "all levels" or wanted == level
            hide = not (match_text and match_level)
            item.setHidden(hide)
            visible += int(not hide)
        self.activity_empty_label.setVisible(self.log_view.count() == 0 or visible == 0)
        self.activity_empty_label.setText("No activity matches these filters." if self.log_view.count() and visible == 0 else "Scan activity will appear here.")

    def copy_visible_log(self):
        rows = [self.log_view.item(i).text() for i in range(self.log_view.count()) if not self.log_view.item(i).isHidden()]
        if not rows:
            return
        QApplication.clipboard().setText("\n".join(rows))
        self.statusBar().showMessage(f"Copied {len(rows)} visible activity events.", 3500)

    def clear_log(self):
        if self.log_view.count() == 0:
            return
        self.log_view.clear()
        self.log_count_label.setText("0 events")
        self._filter_logs()

    def _set_busy(self, busy):
        for widget in (self.key_input, self.show_key, self.file_input, self.browse_file, self.output_input, self.browse_output, self.guide_button, self.advanced_toggle, self.reuse_report_input, self.browse_reuse_report):
            widget.setEnabled(not busy)
        self.review_channels_button.setEnabled(not busy and bool(self.entries))
        self.start_button.setEnabled(not busy and bool(self.entries and self.selected_indices and self.key_input.text().strip()))
        self.cancel_button.setEnabled(busy)
        if busy:
            self.status_label.setText("Scanning selected channels…")
            self.current_channel_label.setText("Connecting to YouTube Data API…")

    def closeEvent(self, event):
        if self.worker is not None and self.worker.isRunning():
            self.cancel_scan()
            event.ignore()
            self.status_label.setText("The current request will finish before the window closes. Partial reports will be saved.")
            return
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("YouTube Channel Analyzer")
    app.setStyle("Fusion")
    install_theme(app)
    window = ApiAnalyzerApp()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
