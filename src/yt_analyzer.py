from __future__ import annotations

import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal, Slot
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
            import yt_dlp
            results: dict[str, list[Video]] = {}
            errors: dict[str, str] = {}
            for i, channel in enumerate(self.channels, 1):
                self.progress.emit(i - 1, len(self.channels), channel.name)
                self.log.emit(f"[{i}/{len(self.channels)}] بررسی: {channel.name}")
                try:
                    opts = {
                        "quiet": True, "no_warnings": True, "ignoreerrors": True,
                        "extract_flat": False, "skip_download": True,
                        "playlistend": 100, "noplaylist": False,
                        "socket_timeout": 25, "retries": 2, "fragment_retries": 1,
                        "extractor_retries": 2, "cachedir": False,
                    }
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        info = ydl.extract_info(channel.url.rstrip("/") + "/videos", download=False)
                    entries = (info or {}).get("entries") or []
                    found: list[Video] = []
                    for entry in entries:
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
                        found.append(Video(str(entry.get("title") or "(بدون عنوان)"), video_url, upload_date, int(entry["duration"]) if entry.get("duration") is not None else -1))
                    results[channel.url] = found[:100]
                    if not found:
                        errors[channel.url] = "کانال ویدیوی عمومی پیدا نکرد یا یوتیوب اطلاعاتی برنگرداند."
                except Exception as exc:
                    errors[channel.url] = f"{type(exc).__name__}: {str(exc)[:240]}"
                    results[channel.url] = []
                    self.log.emit(f"  خطا: {errors[channel.url]}")
            p1, p2 = render_reports(self.channels, results, errors, self.output)
            self.progress.emit(len(self.channels), len(self.channels), "پایان")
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
        intro = QLabel("فایل فهرست کانال‌های Markdown را انتخاب کنید. برنامه تا ۱۰۰ ویدیوی عمومی اخیر هر کانال را بررسی و دو گزارش Markdown می‌سازد.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        row = QHBoxLayout()
        self.path_box = QLineEdit()
        self.path_box.setReadOnly(True)
        self.path_box.setPlaceholderText("فایل .md را انتخاب کنید")
        self.choose_btn = QPushButton("انتخاب فایل فهرست…")
        self.choose_btn.clicked.connect(self.choose_file)
        row.addWidget(self.path_box, 1)
        row.addWidget(self.choose_btn)
        layout.addLayout(row)
        outrow = QHBoxLayout()
        outrow.addWidget(QLabel("پوشهٔ خروجی:"))
        self.out_box = QLineEdit(str(Path.home() / "YouTube-Reports"))
        outrow.addWidget(self.out_box, 1)
        self.out_btn = QPushButton("انتخاب…")
        self.out_btn.clicked.connect(self.choose_output)
        outrow.addWidget(self.out_btn)
        layout.addLayout(outrow)
        self.progress = QProgressBar()
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.status = QLabel("آماده")
        layout.addWidget(self.status)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("گزارش پیشرفت در اینجا نمایش داده می‌شود.")
        layout.addWidget(self.log_view, 1)
        self.start_btn = QPushButton("شروع بررسی")
        self.start_btn.setMinimumHeight(42)
        self.start_btn.clicked.connect(self.start_scan)
        layout.addWidget(self.start_btn)
        self.setCentralWidget(root)

    @Slot()
    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "انتخاب فهرست کانال‌ها", "", "Markdown (*.md *.markdown);;همهٔ فایل‌ها (*.*)")
        if path:
            self.input_path = Path(path)
            self.path_box.setText(path)

    @Slot()
    def choose_output(self):
        path = QFileDialog.getExistingDirectory(self, "انتخاب پوشهٔ خروجی", self.out_box.text())
        if path:
            self.out_box.setText(path)

    @Slot()
    def start_scan(self):
        if not self.input_path or not self.input_path.exists():
            QMessageBox.warning(self, "فایل انتخاب نشده", "لطفاً فایل Markdown کانال‌ها را انتخاب کنید.")
            return
        try:
            channels = parse_channels(self.input_path.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            QMessageBox.critical(self, "خطای خواندن فایل", str(exc))
            return
        if not channels:
            QMessageBox.warning(self, "کانالی پیدا نشد", "در فایل لینک youtube.com قابل‌شناسایی پیدا نشد.")
            return
        answer = QMessageBox.question(self, "شروع بررسی", f"{len(channels)} کانال پیدا شد. بررسی هر کانال ممکن است چند ثانیه تا چند دقیقه طول بکشد. ادامه می‌دهید؟")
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
        self.thread.start()

    @Slot(int, int, str)
    def on_progress(self, current, total, name):
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(current)
        self.status.setText(f"{current}/{total} — {name}")

    @Slot(str, str)
    def on_done(self, summary, videos):
        self.start_btn.setEnabled(True)
        self.choose_btn.setEnabled(True)
        self.status.setText("گزارش‌ها آماده شدند")
        self.log_view.append(f"\nگزارش خلاصه: {summary}\nفهرست ویدیوها: {videos}")
        QMessageBox.information(self, "پایان بررسی", f"دو گزارش ساخته شد:\n\n{summary}\n{videos}")

    @Slot(str)
    def on_failed(self, details):
        self.start_btn.setEnabled(True)
        self.choose_btn.setEnabled(True)
        self.status.setText("بررسی با خطا متوقف شد")
        self.log_view.append(details)
        QMessageBox.critical(self, "خطای برنامه", details[-1800:])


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
