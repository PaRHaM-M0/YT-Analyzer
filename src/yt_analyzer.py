from __future__ import annotations

import sys
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QProgressBar, QPushButton, QPlainTextEdit, QVBoxLayout, QWidget,
)

from analyzer_core import Channel, Video, parse_channels, render_reports

APP_NAME = "YouTube Channel Analyzer"


class YtDlpLogBridge:
    """Forward yt-dlp diagnostics to the GUI's thread-safe Qt signal."""

    def __init__(self, signal):
        self.signal = signal
        self.count = 0

    def _write(self, level: str, message: str):
        if not message:
            return
        if level == "DEBUG":
            lowered = message.lower()
            useful_terms = ("downloading", "extracting", "found", "searching", "api", "playlist", "webpage", "video", "client", "retry", "request")
            if not any(term in lowered for term in useful_terms):
                return
        self.count += 1
        if self.count <= 5000 or level in ("WARNING", "ERROR"):
            code = {"DEBUG": "YTDLP_DIAGNOSTIC", "WARNING": "YTDLP_WARNING", "ERROR": "YTDLP_ERROR"}[level]
            self.signal.emit(f"{level} [{code}] {message}")
        elif self.count == 5001:
            self.signal.emit("INFO: Further yt-dlp debug lines are suppressed; warnings and errors will still be shown.")

    def debug(self, message: str):
        self._write("DEBUG", message)

    def warning(self, message: str):
        self._write("WARNING", message)

    def error(self, message: str):
        self._write("ERROR", message)


def error_code(exc: Exception) -> str:
    if isinstance(exc, ModuleNotFoundError):
        return "DEPENDENCY_MISSING"
    if isinstance(exc, PermissionError):
        return "OUTPUT_PERMISSION_DENIED"
    text = str(exc).lower()
    if "429" in text or "too many requests" in text or "rate limit" in text:
        return "YOUTUBE_RATE_LIMITED"
    if "timed out" in text or "timeout" in text or "connection reset" in text or "network is unreachable" in text:
        return "NETWORK_TIMEOUT"
    if "private video" in text or "members-only" in text or "sign in" in text or "login required" in text:
        return "VIDEO_PRIVATE_OR_RESTRICTED"
    if "unsupported url" in text or "not a valid url" in text:
        return "CHANNEL_URL_INVALID"
    return "YTDLP_EXTRACTION_ERROR"


class ScanWorker(QObject):
    progress = Signal(int, int, str)
    log = Signal(str)
    done = Signal(str, str)
    failed = Signal(str)

    def __init__(self, channels: list[Channel], output: Path):
        super().__init__()
        self.channels = channels
        self.output = output

    @Slot()
    def run(self):
        try:
            self.progress.emit(0, len(self.channels), "Loading yt-dlp metadata engine…")
            self.log.emit("INFO: Loading yt-dlp, the YouTube metadata engine used by this app. No video files are downloaded.")
            import yt_dlp
            results: dict[str, list[Video]] = {}
            errors: dict[str, str] = {}
            log_bridge = YtDlpLogBridge(self.log)
            for i, channel in enumerate(self.channels, 1):
                self.progress.emit(i - 1, len(self.channels), f"Channel {i}/{len(self.channels)} — {channel.name}; loading up to 100 recent videos…")
                self.log.emit(f"INFO: Channel {i}/{len(self.channels)} — {channel.name}: requesting the channel Videos tab.")
                try:
                    opts = {
                        "quiet": True, "no_warnings": False, "verbose": True, "logger": log_bridge, "ignoreerrors": True,
                        "extract_flat": "in_playlist", "skip_download": True,
                        "playlistend": 100, "noplaylist": False,
                        "socket_timeout": 25, "retries": 2, "fragment_retries": 1,
                        "extractor_retries": 2, "cachedir": False,
                    }
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        info = ydl.extract_info(channel.url.rstrip("/") + "/videos", download=False)
                    entries = (info or {}).get("entries") or []
                    entries = entries[:100]
                    found: list[Video] = []
                    self.log.emit(f"INFO: Channel tab loaded; found {len(entries)} video entries. Checking each video for its publication date and duration.")
                    for video_index, entry in enumerate(entries, 1):
                        self.progress.emit(i - 1, len(self.channels), f"Channel {i}/{len(self.channels)} — video {video_index}/{len(entries)}: {channel.name}")
                        if not entry:
                            self.log.emit(f"WARNING: Video entry {video_index}/{len(entries)} was empty; skipping it.")
                            continue
                        video_title = str(entry.get("title") or entry.get("id") or "Untitled")
                        if not entry.get("duration") or not entry.get("upload_date"):
                            self.progress.emit(i - 1, len(self.channels), f"Channel {i}/{len(self.channels)} — video {video_index}/{len(entries)}: retrieving metadata")
                            self.log.emit(f"INFO: Video {video_index}/{len(entries)} — retrieving details: {video_title}")
                            video_url = entry.get("webpage_url") or entry.get("url")
                            if video_url and not str(video_url).startswith("http"):
                                video_url = "https://www.youtube.com/watch?v=" + str(video_url)
                            if video_url:
                                try:
                                    with yt_dlp.YoutubeDL(opts | {"noplaylist": True}) as ydl:
                                        detailed = ydl.extract_info(video_url, download=False)
                                    if detailed:
                                        entry = detailed
                                        self.log.emit(f"INFO: Video {video_index}/{len(entries)} — metadata retrieved.")
                                    else:
                                        self.log.emit(f"WARNING [VIDEO_METADATA_UNAVAILABLE]: No detailed metadata returned for {video_title}.")
                                except Exception as video_exc:
                                    code = error_code(video_exc)
                                    self.log.emit(f"ERROR [{code}] Video {video_index}/{len(entries)} ({video_title}): {str(video_exc)[:300]}")
                        else:
                            self.log.emit(f"INFO: Video {video_index}/{len(entries)} — date and duration already available: {video_title}")
                        vid = entry.get("id")
                        video_url = entry.get("webpage_url") or (f"https://www.youtube.com/watch?v={vid}" if vid else "")
                        upload_date = str(entry.get("upload_date") or "")
                        found.append(Video(str(entry.get("title") or "(Untitled)"), video_url, upload_date, int(entry["duration"]) if entry.get("duration") is not None else -1))
                    results[channel.url] = found[:100]
                    self.log.emit(f"INFO: Channel complete — {len(found)} video records collected for {channel.name}.")
                    if not found:
                        errors[channel.url] = "[YTDLP_NO_PUBLIC_VIDEOS] No public videos were found, or YouTube returned no channel data."
                except Exception as exc:
                    code = error_code(exc)
                    errors[channel.url] = f"[{code}] {type(exc).__name__}: {str(exc)[:240]}"
                    results[channel.url] = []
                    self.log.emit(f"ERROR [{code}] Channel {channel.name}: {type(exc).__name__}: {str(exc)[:500]}")
            self.log.emit("INFO: Writing channel summary and video-list Markdown reports…")
            p1, p2 = render_reports(self.channels, results, errors, self.output)
            self.log.emit(f"INFO: Reports saved: {p1} and {p2}")
            self.progress.emit(len(self.channels), len(self.channels), "Complete")
            self.done.emit(str(p1), str(p2))
        except Exception as exc:
            details = traceback.format_exc()
            code = error_code(exc)
            self.log.emit(f"FATAL [{code}]: {type(exc).__name__}: {exc}\n{details}")
            self.failed.emit(f"[{code}] {type(exc).__name__}: {exc}\n\n{details}")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(780, 590)
        self.input_path: Path | None = None
        self.thread: QThread | None = None
        self.worker: ScanWorker | None = None
        root = QWidget()
        layout = QVBoxLayout(root)
        intro = QLabel("Choose a Markdown file containing YouTube channel links. The app checks up to the 100 most recent public videos per channel and creates two Markdown reports.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        row = QHBoxLayout()
        self.path_box = QLineEdit()
        self.path_box.setReadOnly(True)
        self.path_box.setPlaceholderText("Select a .md file")
        self.choose_btn = QPushButton("Choose channel list…")
        self.choose_btn.clicked.connect(self.choose_file)
        row.addWidget(self.path_box, 1)
        row.addWidget(self.choose_btn)
        layout.addLayout(row)
        outrow = QHBoxLayout()
        outrow.addWidget(QLabel("Output folder:"))
        self.out_box = QLineEdit(str(Path.home() / "YouTube-Reports"))
        outrow.addWidget(self.out_box, 1)
        self.out_btn = QPushButton("Browse…")
        self.out_btn.clicked.connect(self.choose_output)
        outrow.addWidget(self.out_btn)
        layout.addLayout(outrow)
        self.progress = QProgressBar()
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        status_row = QHBoxLayout()
        self.status = QLabel("Ready")
        self.elapsed = QLabel("Elapsed: 00:00")
        status_row.addWidget(self.status, 1)
        status_row.addWidget(self.elapsed)
        layout.addLayout(status_row)
        self.elapsed_seconds = 0
        self.elapsed_timer = QTimer(self)
        self.elapsed_timer.setInterval(1000)
        self.elapsed_timer.timeout.connect(self.update_elapsed)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(12000)
        self.log_view.setPlaceholderText("Live activity, yt-dlp diagnostics, warnings, and error codes will appear here.")
        layout.addWidget(self.log_view, 1)
        self.start_btn = QPushButton("Start analysis")
        self.start_btn.setMinimumHeight(42)
        self.start_btn.clicked.connect(self.start_scan)
        layout.addWidget(self.start_btn)
        self.setCentralWidget(root)

    @Slot()
    def release_worker(self):
        self.worker = None
        self.thread = None

    @Slot(str)
    def append_log(self, message):
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_view.appendPlainText(f"[{timestamp}] {message}")

    @Slot()
    def update_elapsed(self):
        self.elapsed_seconds += 1
        minutes, seconds = divmod(self.elapsed_seconds, 60)
        self.elapsed.setText(f"Elapsed: {minutes:02d}:{seconds:02d}")

    @Slot()
    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select channel list", "", "Markdown files (*.md *.markdown);;All files (*.*)")
        if path:
            self.input_path = Path(path)
            self.path_box.setText(path)

    @Slot()
    def choose_output(self):
        path = QFileDialog.getExistingDirectory(self, "Select output folder", self.out_box.text())
        if path:
            self.out_box.setText(path)

    @Slot()
    def start_scan(self):
        if not self.input_path or not self.input_path.exists():
            QMessageBox.warning(self, "No input file", "[INPUT_FILE_REQUIRED] Please select a Markdown file containing channel links.")
            return
        try:
            channels = parse_channels(self.input_path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            QMessageBox.critical(self, "Could not read file", f"[INPUT_READ_ERROR] {type(exc).__name__}: {exc}")
            return
        if not channels:
            QMessageBox.warning(self, "No channels found", "[INPUT_NO_CHANNELS] No recognizable youtube.com links were found in the selected file.")
            return
        answer = QMessageBox.question(self, "Start analysis", f"Found {len(channels)} channels. Scanning may take several seconds to several minutes per channel. Continue?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.start_btn.setEnabled(False)
        self.choose_btn.setEnabled(False)
        self.log_view.clear()
        self.progress.setMaximum(len(channels))
        self.progress.setValue(0)
        self.status.setText("Starting scan worker…")
        self.append_log(f"INFO: Scan requested for {len(channels)} channels.")
        self.thread = QThread(self)
        worker = ScanWorker(channels, Path(self.out_box.text()).expanduser())
        self.worker = worker  # Keep a strong Python reference for the entire worker-thread lifetime.
        worker.moveToThread(self.thread)
        self.thread.started.connect(worker.run)
        worker.progress.connect(self.on_progress)
        worker.log.connect(self.append_log)
        worker.done.connect(self.on_done)
        worker.failed.connect(self.on_failed)
        worker.done.connect(self.thread.quit)
        worker.failed.connect(self.thread.quit)
        self.thread.finished.connect(worker.deleteLater)
        self.thread.finished.connect(self.release_worker)
        self.thread.finished.connect(self.thread.deleteLater)
        self.elapsed_seconds = 0
        self.elapsed.setText("Elapsed: 00:00")
        self.elapsed_timer.start()
        self.thread.start()

    @Slot(int, int, str)
    def on_progress(self, current, total, name):
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(current)
        self.status.setText(f"{current}/{total} — {name}")

    @Slot(str, str)
    def on_done(self, summary, videos):
        self.elapsed_timer.stop()
        self.start_btn.setEnabled(True)
        self.choose_btn.setEnabled(True)
        self.status.setText("Reports are ready")
        self.log_view.appendPlainText(f"\nSUCCESS: Summary report: {summary}\nSUCCESS: Video list: {videos}")
        QMessageBox.information(self, "Analysis complete", f"The two reports have been created:\n\n{summary}\n{videos}")

    @Slot(str)
    def on_failed(self, details):
        self.elapsed_timer.stop()
        self.start_btn.setEnabled(True)
        self.choose_btn.setEnabled(True)
        self.status.setText("Analysis stopped with an error")
        self.log_view.appendPlainText(f"FATAL [APPLICATION_ERROR]:\n{details}")
        QMessageBox.critical(self, "Application error", details[-1800:])


def main():
    if "--self-test" in sys.argv:
        import tempfile
        channels = parse_channels("## Test\\n- **Smoke test channel** - https://www.youtube.com/@smoketest")
        if len(channels) != 1 or channels[0].name != "Smoke test channel":
            raise RuntimeError("Input parser self-test failed")
        with tempfile.TemporaryDirectory() as folder:
            paths = render_reports(channels, {channels[0].url: [Video("Smoke test video", "https://www.youtube.com/watch?v=test", "20260101", 90)]}, {}, Path(folder))
            if not all(path.exists() and path.stat().st_size for path in paths):
                raise RuntimeError("Report generation self-test failed")
        return 0
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
