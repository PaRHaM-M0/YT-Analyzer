# Security notes — Data API Windows package

This is a source-code package, not a Windows executable. It contains one plain-text `.bat` launcher that checks Python/PySide6 and starts the app; it does not install packages or download an executable. The package contains no `.exe`, `.dll`, PowerShell script, installer, or auto-start mechanism. Review the plain-text files before running them.

## What the application does

- Sends HTTPS requests to the fixed YouTube Data API v3 endpoint `youtube.googleapis.com/youtube/v3` to read public channel/video metadata.
- Sends the API key only as the API's request parameter while the scan runs. The app does not save it or include it in logs/reports; the in-memory field is cleared at completion.
- Reads the channel list and optional previous Markdown reports selected by the user, and writes the two Markdown reports to the output folder selected by the user.
- Uses the separately declared `PySide6-Essentials` dependency for its desktop interface.

## What it does not do

- The Python application does not invoke a shell or spawn child processes. The `.bat` file starts the Python GUI only after the user double-clicks it.
- It does not read browser cookies, access browser profiles, sign in to Google/YouTube, download media, install packages automatically, or start automatically.

These notes describe the reviewed source behavior; they are not a guarantee that every antivirus product will produce no heuristic alerts. There is no compiled binary or code-signing certificate in this package. For the exact archive digest, compare the accompanying `.sha256` file after downloading over HTTPS.
