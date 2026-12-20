from __future__ import annotations

import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QProgressBar, QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

from analyzer_core import Channel, Video, parse_channels, render_reports

APP_NAME = "YouTube Channel Analyzer"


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
            self.log.emit("Loading the YouTube metadata engine. The first scan may take longer while dependencies initialize.")
            import yt_dlp
            results: dict[str, list[Video]] = {}
            errors: dict[str, str] = {}
            for i, channel in enumerate(self.channels, 1):
                self.progress.emit(i - 1, len(self.channels), f"Channel {i}/{len(self.channels)} — {channel.name}; loading up to 100 recent videos…")
                self.log.emit(f"[{i}/{len(self.channels)}] Scanning: {channel.name}")
                try:
                    opts = {
                        "quiet": True, "no_warnings": True, "ignoreerrors": True,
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
                    self.log.emit(f"  Found {len(entries)} video entries; retrieving dates and durations…")
                    for video_index, entry in enumerate(entries, 1):
                        self.progress.emit(i - 1, len(self.channels), f"Channel {i}/{len(self.channels)} — video {video_index}/{len(entries)}: {channel.name}")
                        if not entry:
                            continue
                        # Non-flat channel extraction normally includes all fields; resolve sparse entries individually.
                        if not entry.get("duration") or not entry.get("upload_date"):
                            video_url = entry.get("webpage_url") or entry.get("url")
                            if video_url and not str(video_url).startswith("http"):
                                video_url = "https://www.youtube.com/watch?v=" + str(video_url)
                            if video_url:
                                try:
                                    with yt_dlp.YoutubeDL(opts | {"noplaylist": True}) as ydl:
                                        detailed = ydl.extract_info(video_url, download=False)
                                    if detailed:
                                        entry = detailed
                                except Exception:
                                    pass
                        vid = entry.get("id")
                        video_url = entry.get("webpage_url") or (f"https://www.youtube.com/watch?v={vid}" if vid else "")
                        upload_date = str(entry.get("upload_date") or "")
                        found.append(Video(str(entry.get("title") or "(Untitled)"), video_url, upload_date, int(entry["duration"]) if entry.get("duration") is not None else -1))
                    results[channel.url] = found[:100]
                    self.log.emit(f"  Completed: {len(found)} videos processed.")
                    if not found:
                        errors[channel.url] = "No public videos were found, or YouTube returned no channel data."
                except Exception as exc:
                    errors[channel.url] = f"{type(exc).__name__}: {str(exc)[:240]}"
                    results[channel.url] = []
                    self.log.emit(f"  Error: {errors[channel.url]}")
            p1, p2 = render_reports(self.channels, results, errors, self.output)
            self.progress.emit(len(self.channels), len(self.channels), "Complete")
            self.done.emit(str(p1), str(p2))
        except Exception:
            self.failed.emit(traceback.format_exc())


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(780, 590)
        self.input_path: Path | None = None
        self.thread: QThread | None = None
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
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Progress and per-channel status will appear here.")
        layout.addWidget(self.log_view, 1)
        self.start_btn = QPushButton("Start analysis")
        self.start_btn.setMinimumHeight(42)
        self.start_btn.clicked.connect(self.start_scan)
        layout.addWidget(self.start_btn)
        self.setCentralWidget(root)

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
            QMessageBox.warning(self, "No input file", "Please select a Markdown file containing channel links.")
            return
        try:
            channels = parse_channels(self.input_path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            QMessageBox.critical(self, "Could not read file", str(exc))
            return
        if not channels:
            QMessageBox.warning(self, "No channels found", "No recognizable youtube.com links were found in the selected file.")
            return
        answer = QMessageBox.question(self, "Start analysis", f"Found {len(channels)} channels. Scanning may take several seconds to several minutes per channel. Continue?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.start_btn.setEnabled(False)
        self.choose_btn.setEnabled(False)
        self.log_view.clear()
        self.progress.setMaximum(len(channels))
        self.progress.setValue(0)
        self.thread = QThread(self)
        worker = ScanWorker(channels, Path(self.out_box.text()).expanduser())
        worker.moveToThread(self.thread)
        self.thread.started.connect(worker.run)
        worker.progress.connect(self.on_progress)
        worker.log.connect(self.log_view.append)
        worker.done.connect(self.on_done)
        worker.failed.connect(self.on_failed)
        worker.done.connect(self.thread.quit)
        worker.failed.connect(self.thread.quit)
        self.thread.finished.connect(worker.deleteLater)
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
        self.log_view.append(f"\nSummary report: {summary}\nVideo list: {videos}")
        QMessageBox.information(self, "Analysis complete", f"The two reports have been created:\n\n{summary}\n{videos}")

    @Slot(str)
    def on_failed(self, details):
        self.elapsed_timer.stop()
        self.start_btn.setEnabled(True)
        self.choose_btn.setEnabled(True)
        self.status.setText("Analysis stopped with an error")
        self.log_view.append(details)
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
