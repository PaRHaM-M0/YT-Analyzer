# YouTube Channel Analyzer — Data API Edition

A separate PySide6 app that reads a Markdown channel list and uses the official YouTube Data API v3 to produce `channel_summaries.md` and `all_videos.md`. It does not import or invoke yt-dlp, read browser cookies, sign in to YouTube, or download media.

## Start on Windows

1. Install Python 3.10+ from its official source.
2. Extract the ZIP and, if desired, inspect the plain-text source files.
3. In Command Prompt, open the extracted folder and install the GUI dependency once: `python -m pip install -r requirements-api.txt`.
4. Double-click `run_api.bat` to start the app. The launcher only checks for Python/PySide6 and starts the app; it does not install packages or download an executable.
5. Follow [the complete API key guide](docs/YOUTUBE_DATA_API_KEY_GUIDE.md), then paste your key into the app, choose an input `.md`, select channels, choose an output folder, and click **Start API scan**.

The ZIP contains source code and a plain-text `.bat` launcher, but no `.exe`, installer, or auto-start mechanism. See [`SECURITY-API.md`](SECURITY-API.md) for the package's network and file-access behavior.

The app does not save or log the API key. Public publication timestamps come from `snippet.publishedAt` and are displayed as UTC dates. If a timestamp is not returned, the report says `Unknown` rather than estimating it. It targets 100 eligible videos per channel (duration at least 65 seconds), scanning at most 180 recent candidates. The candidate cap adapts to the share under 180 seconds in the first sample. Results below 100 eligible videos are marked partial. Requests are serialized with a 0.5-second minimum interval.

Duration is only a practical filter, not YouTube's official Shorts classification. The scan reads the channel's official uploads playlist (not an undocumented `UULF` web/playlist filter), excludes live/replay items using `liveBroadcastContent` and `liveStreamingDetails`, and excludes items up to 180 seconds when `#short`/`#shorts` appears in their title or description. The Data API does not reliably label every Short; an unmarked Short can remain, while a tagged ordinary short video can be excluded. Duration under 65 seconds is also omitted. Every reported average uses a recency weight multiplied by a duration weight: the newest 15 eligible videos have recency weight 4, the next 30 weight 3, the next 30 weight 2, and the remainder weight 1 (ordered by exact UTC publication date). Eligible videos from 65 to under 150 seconds receive duration weight 0.5; videos at least 150 seconds receive 1.0. The summary is a single English table with a channel link, weighted duration, median duration across the latest 15–20 dated eligible videos (or unavailable if fewer than 15), latest public upload date in UTC, cadence estimate, weighted leading weekdays, weighted mean gap plus recent median gap, and the full observed gap range. Exact `publishedAt` timestamps describe public release, not necessarily the original/private upload time.

To reuse earlier results, choose an earlier `all_videos.md` in **Reuse previous data**. Only rows with a matching channel URL plus an exact UTC publication date and known duration from a trusted Data API report or the legacy app's exact-per-video-metadata report pair are reused. The app still checks each selected channel's current uploads list, fetches current video metadata to classify live/Shorts candidates, and only trusts videos still present in the public uploads playlist. If no report is selected, it can automatically reuse a valid report pair already in the output folder. Existing output files are still protected by a replace-confirmation prompt.

For direct source execution, install `requirements-api.txt`, then run:

```bat
python src\yt_api_analyzer.py
```

For quota accounting, key security, supported channel links, and troubleshooting, see the full [API key setup guide](docs/YOUTUBE_DATA_API_KEY_GUIDE.md).
