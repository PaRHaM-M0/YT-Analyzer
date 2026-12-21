# YouTube Channel Analyzer — Data API Edition

A separate PySide6 app that reads a Markdown channel list and uses the official YouTube Data API v3 to produce `channel_summaries.md` and `all_videos.md`. It does not import or invoke yt-dlp, read browser cookies, sign in to YouTube, or download media.

## Start on Windows

1. Install Python 3.10+.
2. Run `run_api.bat`. It checks only for PySide6 Essentials; it does not require yt-dlp.
3. Follow [the complete API key guide](docs/YOUTUBE_DATA_API_KEY_GUIDE.md).
4. Paste your key into the app, choose an input `.md`, use **Review channels…** to select the channels to scan (all are selected by default), choose an output folder, and click **Start API scan**.

The app does not save or log the API key. Public publication timestamps come from `snippet.publishedAt` and are displayed as UTC dates. If a timestamp is not returned, the report says `Unknown` rather than estimating it. A maximum of 100 recent videos is requested per channel.

For direct source execution, install `requirements-api.txt`, then run:

```bat
python src\yt_api_analyzer.py
```

For quota accounting, key security, supported channel links, and troubleshooting, see the full [API key setup guide](docs/YOUTUBE_DATA_API_KEY_GUIDE.md).
