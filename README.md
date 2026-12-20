# YouTube Channel Analyzer

A Windows desktop app that analyzes up to the 100 most recent public videos for each YouTube channel and creates two clean, English-language Markdown reports. It uses the `yt-dlp` Python package to read public YouTube metadata; it does not download video files or require a paid API key.

## Two-part distribution (recommended)

The app is split into **code** and **dependencies** so code fixes do not require downloading the large Qt/runtime dependencies again:

1. Download `YouTubeAnalyzer-Code.zip` and the separate `YouTubeAnalyzer-Dependencies-Windows` artifact from the same GitHub Actions run.
2. Select both ZIPs and extract them to the same parent directory. Both archives use the same top-level `YouTubeChannelAnalyzer` folder, so their contents merge into the intended locations: `src/` for code and `dependencies/wheelhouse/` for dependency wheels.
3. Run `YouTubeChannelAnalyzer/run.bat`. It checks whether PySide6 and yt-dlp are already importable. If both are present, it launches immediately and downloads nothing. If a package is missing, it installs only that package, using the local wheelhouse first.

For future code updates, extract the new code ZIP to the same parent directory and let it replace the existing `src` files. Keep the `dependencies` folder. No large dependency download is needed for a code-only update. Python 3.11 or newer is required.

The repository also builds a standalone Windows app for users who prefer an executable. The recommended split-package workflow above is smaller to update: the Python source ZIP is about 13 KB, while the dependency wheelhouse is a one-time download. GitHub Actions publishes the standalone app as `YouTubeChannelAnalyzer-Windows` and dependencies as `YouTubeAnalyzer-Dependencies-Windows`. During a scan, the window shows timestamped activity, current channel/video stage, elapsed time, yt-dlp diagnostics, warnings, and stable error codes such as `YOUTUBE_RATE_LIMITED`, `NETWORK_TIMEOUT`, `VIDEO_PRIVATE_OR_RESTRICTED`, `CHANNEL_URL_INVALID`, and `YTDLP_EXTRACTION_ERROR`.

## Reports

The selected output folder receives:

- `channel_summaries.md` — each channel's name, link, category/interest label (when available), weighted average video length, weighted average gap between uploads, common upload weekdays, and estimated cadence.
- `all_videos.md` — a section per channel, with up to 100 videos listed newest first. Each row includes publication date, duration, linked video title, and sequence number.

All report headings, labels, statuses, and estimates are in English. Dates use `YYYY-MM-DD`. Durations use `M:SS` or `H:MM:SS`.

## Weighting

Each cohort's mean is calculated, then cohort means are combined with weights: newest 15 videos = 4, next 30 = 3, next 30 = 2, oldest 25 = 1. This applies to duration and upload-gap estimates. Weekday frequencies use the same cohort weighting. Each gap is attributed to the newer video in its pair. Both weighted and unweighted upload-gap averages are reported.

## Input and limitations

Choose a Markdown file containing YouTube links. The parser supports entries such as `**Channel name** - https://www.youtube.com/@handle`; it also reads category headings and `Interest Rate: ...` metadata when present.

Retrieval depends on YouTube's public pages and yt-dlp compatibility. YouTube may rate-limit requests or change its pages; failures are reported per channel while scanning continues. Processing 103 channels may take a while. Dates are YouTube-reported public publication dates, not necessarily original upload times. Exact time-of-day estimates are intentionally omitted.
