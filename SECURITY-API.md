# Security notes — Data API source package

This is a source-code package, not a Windows executable. It intentionally contains no `.exe`, `.dll`, `.bat`, PowerShell script, installer, or auto-start mechanism. Review the plain-text Python files before running them.

## What the application does

- Sends HTTPS requests to the fixed YouTube Data API v3 endpoint `youtube.googleapis.com/youtube/v3` to read public channel/video metadata.
- Sends the API key only as the API's request parameter while the scan runs. The app does not save it or include it in logs/reports; the in-memory field is cleared at completion.
- Reads the channel list and optional previous Markdown reports selected by the user, and writes the two Markdown reports to the output folder selected by the user.
- Uses the separately declared `PySide6-Essentials` dependency for its desktop interface.

## What it does not do

- It does not invoke a shell or start another process.
- It does not read browser cookies, access browser profiles, sign in to Google/YouTube, download media, or install itself/start automatically.

These notes describe the reviewed source behavior; they are not a guarantee that every antivirus product will produce no heuristic alerts. There is no compiled binary or code-signing certificate in this package. For the exact archive digest, compare the accompanying `.sha256` file after downloading over HTTPS.
