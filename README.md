# YouTube Channel Analyzer

A Windows desktop app that reads your Markdown channel list, checks up to the 100 newest public videos per channel, and writes exactly two English Markdown reports:

- `channel_summaries.md` — channel metadata, scan status, weighted duration and publishing estimates.
- `all_videos.md` — collected video dates, durations, titles and links grouped by channel.

The app uses `yt-dlp` to read channel listings and then makes sequential, throttled metadata requests for each video so the upload date comes from full video metadata rather than a relative-age estimate. It does not download video or audio files and does not use a paid API. Exact dates take priority over scan speed.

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

- At most 100 newest videos are identified from the channel listing. Each video is then checked through yt-dlp's full metadata extractor; relative-age dates are not accepted as exact upload dates. Video/audio media is never downloaded. Requests are sequential with a 1-second yt-dlp request delay to reduce rate-limit risk. This can take a long time for large channel lists, by design.
- The weighted recency groups are 15 newest × 4, next 30 × 3, next 30 × 2, and oldest 25 × 1.
- Weighted average duration and publishing interval use the recency weights; weekday frequencies are also weighted.
- Missing dates or durations are shown as `Unknown`. Sparse data is identified as insufficient or low-confidence instead of being overstated.
- Login/bot checks, rate limits, network problems, cookie problems, and unavailable channels receive stable error codes and actionable messages. On a rate-limit response, the current channel's remaining metadata lookups stop; a later retry can continue only the failed video lookups.
- The desktop uses a compact two-column layout with a large, scrollable activity log. **Copy log** copies the complete log (including entries beyond the visible area); **Clear** resets it.
- Progress, elapsed time, channel counts, video totals, scan errors, and Unknown date/duration totals are shown live. Both Markdown reports include aggregate Unknown counts and scan-error totals. Logs use blue for information, yellow for warnings, red for errors and green for success, with timestamps, severity, error code and session ID. Each channel records its URL, status, retrieved count, date/duration coverage, error count and elapsed time.
- **Resume completed channels from previous scan** is enabled by default. A checkpoint is matched to the exact channel-list contents and reports folder, and stored atomically in the user's application data folder (not in the reports or code ZIP). Use **Load previous reports…** to select either Markdown report from a previous report pair; completed channels are restored, failed channels are retried, and unmatched channels are scanned. **Retry failed items only** uses the matching checkpoint or report pair and does not fall back to a fresh scan; failed video lookups are retried without rescanning their channel listing. Legacy reports without an exact-date marker have their saved dates discarded and video metadata rechecked before use. **Choose previous scan state…** selects an app checkpoint explicitly; **Auto** returns to automatic matching. Turn resume off to start without prior state. A complete error-free run clears its checkpoint automatically.
- Enable **Detailed video-level log** to include every returned video's ID, verified date, duration and title. The **Cancel** button (or Esc) stops work cooperatively and still writes partial reports.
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

## Separate edition: official YouTube Data API (no yt-dlp)

A second PySide6 application uses YouTube Data API v3 for public metadata, independently of the yt-dlp edition. It does not use browser cookies or download media. The app masks the API key, keeps it in memory only, never logs it, and clears it when the run finishes. The Data API edition is distributed as source plus a simple `.bat` launcher; it includes no installer or compiled executable.

For a full Google Cloud project/API-key walkthrough, quotas, key restrictions, channel URL formats, and troubleshooting, open [`docs/YOUTUBE_DATA_API_KEY_GUIDE.md`](docs/YOUTUBE_DATA_API_KEY_GUIDE.md) or click **Open API-key setup guide** in the app. Review channels in the six-column grid and choose exactly which channels to scan (all selected by default). The public `snippet.publishedAt` field is the publication timestamp, shown as a UTC date. Default quota is unit-based rather than per-request billing; check the current Google quota page before a large run. Legacy `/c/` links may require costly search resolution, so prefer `@handle` or `/channel/UC…` links.

Install the declared GUI dependency once, then double-click `run_api.bat`:

```bat
python -m pip install -r requirements-api.txt
```

## Tests

Run the offline unit tests with:

```bat
python -m unittest discover -s tests -v
```

The test suite covers Markdown parsing and deduplication, YouTube channel URL handling, weighted calculations, error classification, the YouTube Data API client with mocked responses, and both report formats. Tests make no live YouTube requests.

## Build and artifacts

On Windows, extract the source ZIP and double-click `build_windows.bat` to create a distributable PyInstaller application. The script creates an isolated `.venv-build`, installs the declared runtime and build dependencies, builds the app, and creates both `dist\\YouTubeChannelAnalyzer\\YouTubeChannelAnalyzer.exe` (with its required `_internal` folder) and `dist\\YouTubeChannelAnalyzer-windows.zip`. Share or move the complete folder/ZIP; do not copy the EXE by itself.

The GitHub Actions workflow `.github/workflows/windows-build.yml` runs tests on Windows, builds the PyInstaller onedir app, and publishes separate artifacts:

- `YouTubeChannelAnalyzer-code.zip` — source, docs, tests, workflow and launch scripts for the yt-dlp edition.
- `YouTubeChannelAnalyzer-DataAPI-Windows.zip` — source plus a plain-text launcher for the official YouTube Data API edition; it contains no installer or compiled executable. `SECURITY-API.md` summarizes the permitted network and file access.
- `YouTubeChannelAnalyzer-dependencies.zip` — `requirements.txt`, setup script, and a Windows `wheelhouse/` when generated by the GitHub Actions workflow. If no wheelhouse is present, setup downloads only missing packages from PyPI.
- `YouTubeChannelAnalyzer-windows-onedir` — standalone PyInstaller onedir output for the yt-dlp edition.

The yt-dlp code and dependency ZIPs use the common archive root `YouTubeChannelAnalyzer/` and are designed to be extracted together. The Data API Windows ZIP is a separate app with its own `YouTubeChannelAnalyzer-DataAPI/` root; it is not extracted into the other edition. No private channel list is copied into build artifacts.
