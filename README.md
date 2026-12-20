# YouTube Channel Analyzer

A Windows desktop app that reads your Markdown channel list, checks up to the 100 newest public videos per channel, and writes exactly two English Markdown reports:

- `channel_summaries.md` — channel metadata, scan status, weighted duration and publishing estimates.
- `all_videos.md` — collected video dates, durations, titles and links grouped by channel.

The app uses `yt-dlp` to read playlist metadata only. It does not download video or audio files, does not use a paid API, and deliberately avoids separate detail requests for each video.

## Windows quick start

1. Extract `YouTubeChannelAnalyzer-code.zip`.
2. Extract `YouTubeChannelAnalyzer-dependencies.zip` into the same location and allow Windows to merge the `YouTubeChannelAnalyzer` folders.
3. Install **Python 3.10 or newer** from [python.org](https://www.python.org/downloads/) and enable **Add Python to PATH** during installation. Run `setup_dependencies.bat`; it checks the PySide6 Qt Widgets runtime and yt-dlp independently and installs only what is missing. The dependencies ZIP contains compatible Windows wheels, so installation can run offline.
4. Run `run.bat`, choose your private `.md` channel list, confirm the detected channel count, choose an output folder, and click **Start Scan**.

This application uses **PySide6** for its Windows desktop interface. The source ZIP runs with Python. GitHub Actions also publishes a separate PyInstaller **onedir** Windows build artifact, which can be used without a separate Python installation; it is distributed separately from these two source/dependency ZIPs. Do not close the app while it is scanning unless you want to cancel; partial reports are written after a cancellation.

Your personal channel-list file is not included in either public package. Keep it in a private location and select it in the app.

## Supported channel-list format

The parser supports entries such as:

```markdown
1. **Channel name** - https://www.youtube.com/@handle

   Interest Rate : Very High
   Purpose : Educational
```

It also recognizes Markdown links, plain numbered channel names and URLs, YouTube `@handle`, `/channel/…`, `/c/…`, and `/user/…` channel paths. Duplicate normalized channel URLs are skipped (first occurrence wins). A `Purpose` value overrides the current `##` section category; otherwise the section heading is used. YouTube video links and non-YouTube URLs are not treated as channels.

The detected unique channel count is shown before a scan starts. The provided private list is expected to parse to 103 channels.

## Scan behavior and analysis

- At most 100 newest videos are requested per channel using flat playlist metadata.
- The weighted recency groups are 15 newest × 4, next 30 × 3, next 30 × 2, and oldest 25 × 1.
- Weighted average duration and publishing interval use the recency weights; weekday frequencies are also weighted.
- Missing dates or durations are shown as `Unknown`. Sparse data is identified as insufficient or low-confidence instead of being overstated.
- Login/bot checks, rate limits, network problems, cookie problems, and unavailable channels receive stable error codes and actionable messages. The app does not make repeated per-video detail requests when YouTube blocks a scan.
- The desktop uses a compact two-column layout with a large, scrollable activity log. **Copy log** copies the complete log (including entries beyond the visible area); **Clear** resets it.
- Progress, elapsed time, channel counts, video totals, scan errors, and Unknown date/duration totals are shown live. Both Markdown reports include aggregate Unknown counts and scan-error totals. Logs use blue for information, yellow for warnings, red for errors and green for success, with timestamps, severity, error code and session ID. Each channel records its URL, status, retrieved count, date/duration coverage, error count and elapsed time.
- **Resume completed channels from previous scan** is enabled by default. A checkpoint is matched to the exact channel-list contents and reports folder, and stored atomically in the user's application data folder (not in the reports or code ZIP). When the same input and output folder are used again, completed channels are reused, channels with errors are retried, and unfinished channels are scanned. **Choose previous scan state…** lets you select a saved checkpoint explicitly; it is accepted only when its identity matches the current channel-list contents and reports folder. **Auto** returns to automatic matching. Turn resume off to start without prior state. A complete error-free run clears its checkpoint automatically.
- Enable **Detailed video-level log** to include every returned video's ID, date, duration and title. This is flat metadata already returned by the channel scan, not an extra request. The **Cancel** button (or Esc) stops work cooperatively and still writes partial reports.
- Optional browser cookies are available for Chrome, Edge, Firefox, Brave, Opera and Vivaldi. Close the selected browser before scanning so its cookie database can be read.
- Supported Node.js, Deno, Bun and QuickJS runtimes are checked against yt-dlp's own version support, then detected runtimes are explicitly configured for scans. If none is available, the app warns that some YouTube extraction may be limited.

The scan requires an internet connection. YouTube may change its public web interface or restrict automated access; incomplete results are reported rather than silently presented as complete.

## Run from source

```bat
setup_dependencies.bat
run.bat
```

Or, with Python and dependencies already installed:

```bat
python src\yt_analyzer.py
```

`requirements.txt` lists `PySide6-Essentials` (the official Qt for Python package containing the Qt Widgets modules used by this app) and yt-dlp. The setup script checks both imports independently and does not reinstall dependencies that are already present.

## Tests

Run the offline unit tests with:

```bat
python -m unittest discover -s tests -v
```

The test suite covers Markdown parsing and deduplication, YouTube channel URL handling, weighted calculations, error classification, and the exact two-report output. Scanning tests use a fake yt-dlp interface and make no live YouTube requests.

## Build and artifacts

The GitHub Actions workflow `.github/workflows/windows-build.yml` runs tests on Windows, builds the PyInstaller onedir app, and publishes separate artifacts:

- `YouTubeChannelAnalyzer-code.zip` — source, docs, tests, workflow and launch scripts.
- `YouTubeChannelAnalyzer-dependencies.zip` — `requirements.txt`, setup script, and a Windows `wheelhouse/` when generated by the GitHub Actions workflow. If no wheelhouse is present, setup downloads only missing packages from PyPI.
- `YouTubeChannelAnalyzer-windows-onedir` — standalone PyInstaller onedir output for convenience.

Both ZIPs use the common archive root `YouTubeChannelAnalyzer/` and are designed to be extracted together. No private channel list is copied into the build artifacts.
