# YouTube Channel Analyzer — Data API Edition

A separate PySide6 app that reads a Markdown channel list and uses the official YouTube Data API v3 to produce `channel_summaries.md` and `all_videos.md`. It does not import or invoke yt-dlp, read browser cookies, sign in to YouTube, or download media.

## Start on Windows (source-only package)

1. Install Python 3.10+ from its official source.
2. Extract the ZIP and inspect the plain-text source files before running them.
3. In Command Prompt, open the extracted folder and install the single declared GUI dependency yourself:

   ```bat
   python -m pip install -r requirements-api.txt
   ```

4. Start the app explicitly:

   ```bat
   python src\yt_api_analyzer.py
   ```

5. Follow [the complete API key guide](docs/YOUTUBE_DATA_API_KEY_GUIDE.md), then paste your key into the app, choose an input `.md`, use **Review channels…** to select channels, choose an output folder, and click **Start API scan**.

The source ZIP deliberately contains no `.bat`, `.exe`, installer, or auto-install launcher. Installing Python packages and starting the app are separate commands you run yourself. See [`SECURITY-API.md`](SECURITY-API.md) for a concise description of the package's network and file-access behavior.

The app does not save or log the API key. Public publication timestamps come from `snippet.publishedAt` and are displayed as UTC dates. If a timestamp is not returned, the report says `Unknown` rather than estimating it. It targets 100 eligible videos per channel (duration at least 65 seconds), scanning at most 180 recent candidates. The candidate cap adapts to the share under 180 seconds in the first sample. Results below 100 eligible videos are marked partial. Requests are serialized with a 0.5-second minimum interval.

Duration is only a practical filter, not YouTube's official Shorts classification: videos under 65 seconds are omitted, while longer Shorts can remain. Every reported average uses a recency weight multiplied by a duration weight: the newest 15 eligible videos have recency weight 4, the next 30 weight 3, the next 30 weight 2, and the remainder weight 1 (ordered by exact UTC publication date). Eligible videos from 65 to under 150 seconds receive duration weight 0.5; videos at least 150 seconds receive 1.0. The summary is a single English table with a channel link, weighted duration, latest public upload date in UTC, an understandable cadence estimate, weighted leading weekdays, a weighted typical gap and the full observed gap range. Exact `publishedAt` timestamps describe public release, not necessarily the original/private upload time.

To reuse earlier results, choose an earlier `all_videos.md` in **Reuse previous data**. Only rows with a matching channel URL plus an exact UTC publication date and known duration from a trusted Data API report or the legacy app's exact-per-video-metadata report pair are reused. The app still checks each selected channel's current uploads list, fetches uncached metadata as needed, and only trusts videos still present in the public uploads playlist. If no report is selected, it can automatically reuse a valid report pair already in the output folder. Existing output files are still protected by a replace-confirmation prompt.

For direct source execution, install `requirements-api.txt`, then run:

```bat
python src\yt_api_analyzer.py
```

For quota accounting, key security, supported channel links, and troubleshooting, see the full [API key setup guide](docs/YOUTUBE_DATA_API_KEY_GUIDE.md).
