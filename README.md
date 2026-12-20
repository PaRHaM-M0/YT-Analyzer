# YouTube Channel Analyzer

A Windows desktop app that analyzes up to the 100 most recent public videos for each YouTube channel and creates two clean, English-language Markdown reports. It uses the `yt-dlp` Python package to read public YouTube metadata; it does not download video files or require a paid API key.

## Two-part distribution (recommended)

The app is split into **code** and **dependencies** so code fixes do not require downloading the large Qt/runtime dependencies again:

1. Download and extract `YouTubeAnalyzer-Code.zip`.
2. Download the separate `YouTubeAnalyzer-Dependencies-Windows` artifact from the matching GitHub Actions run and extract it into the same folder, preserving its `dependencies\wheelhouse` path.
3. Run `setup_dependencies.bat` once. It creates `.venv` and installs the local wheelhouse; if no wheelhouse is present, it installs dependencies from PyPI instead.
4. Start the program with `run.bat`.

For later code updates, replace only the `src` folder with the one from the updated code ZIP, then run `run.bat`. Keep `.venv` and `dependencies` in place. Re-run setup only when `requirements.txt` changes. Python 3.11 or newer is required.

## Optional standalone Windows build

Double-click `build.bat` to create an onedir bundle in `dist\YouTubeChannelAnalyzer\`. Keep the whole folder together and run its `YouTubeChannelAnalyzer.exe`. This is convenient for a standalone copy, but it must be rebuilt when the app code changes. The onedir layout may reduce antivirus false positives compared with a single packed executable, but cannot guarantee that Microsoft Defender will not warn.

GitHub Actions builds and smoke-tests the Windows app and publishes two separate artifacts: `YouTubeChannelAnalyzer-Windows` (standalone app) and `YouTubeAnalyzer-Dependencies-Windows` (one-time dependency wheelhouse). During a scan, the window shows timestamped activity, current channel/video stage, elapsed time, yt-dlp diagnostics, warnings, and stable error codes such as `YOUTUBE_RATE_LIMITED`, `NETWORK_TIMEOUT`, `VIDEO_PRIVATE_OR_RESTRICTED`, `CHANNEL_URL_INVALID`, and `YTDLP_EXTRACTION_ERROR`.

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
