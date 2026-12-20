# YouTube Channel Analyzer

A Windows desktop app that analyzes up to the 100 most recent public videos for each YouTube channel and creates two clean, English-language Markdown reports.

## Run from source

1. Install Python 3.11 or newer.
2. From the project folder, run:
   ```bat
   py -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   python src\yt_analyzer.py
   ```
3. Select your Markdown channel list, choose an output folder, and click **Start analysis**.

## Build for Windows

Double-click `build.bat`. It creates a virtual environment, installs dependencies, and builds an onedir app in `dist\YouTubeChannelAnalyzer\`. Keep the entire folder together and run `YouTubeChannelAnalyzer.exe` inside it. The onedir layout avoids packing every dependency into a single executable; it may reduce antivirus false positives compared with one-file packaging, but it cannot guarantee that Microsoft Defender will not warn.

GitHub Actions builds and smoke-tests the Windows app on pushes to this development branch. Open the workflow run and download the `YouTubeChannelAnalyzer-Windows` artifact. During a scan, the window shows timestamped activity, the current channel/video stage, elapsed time, yt-dlp diagnostics, warnings, and stable error codes such as `YOUTUBE_RATE_LIMITED`, `NETWORK_TIMEOUT`, `VIDEO_PRIVATE_OR_RESTRICTED`, `CHANNEL_URL_INVALID`, and `YTDLP_EXTRACTION_ERROR`. Raw yt-dlp debug messages are filtered for useful retrieval events; excessive debug output is capped, while warnings and errors remain visible.

## Reports

The selected output folder receives:

- `channel_summaries.md` — each channel's name, link, source-list category/interest label (when available), weighted average video length, weighted average gap between uploads, common upload weekdays, and estimated cadence.
- `all_videos.md` — a section per channel, with up to 100 videos listed newest first. Each row includes the publication date, duration, linked video title, and sequence number.

All report headings, labels, statuses, and estimates are in English. Dates use `YYYY-MM-DD`. Durations use `M:SS` or `H:MM:SS`.

## Weighting

Each cohort's mean is calculated, then cohort means are combined with weights: newest 15 videos = 4, next 30 = 3, next 30 = 2, oldest 25 = 1. This applies to duration and upload-gap estimates. Weekday frequencies use the same cohort weighting. Each gap is attributed to the newer video in its pair. The reports include both weighted and unweighted average upload gaps for comparison.

## Input and limitations

Choose a Markdown file containing YouTube links. The parser supports entries such as `**Channel name** - https://www.youtube.com/@handle`; it also reads category headings and `Interest Rate: ...` metadata when present. The app only retrieves public metadata—it does not download videos and does not require a paid API key.

Retrieval depends on YouTube's public pages and yt-dlp compatibility. YouTube may rate-limit requests or change its pages; failures are reported per channel while the scan continues. Processing 103 channels may take a while. Reported dates are public publication dates, which may differ from the original upload time. Exact time-of-day estimates are intentionally omitted.
