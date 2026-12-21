"""
YouTube Channel Analyzer — core logic.

This module contains every non-GUI part of the application:

* Markdown channel-list parsing (names, URLs, categories, interest rates)
* Channel scanning with yt-dlp: flat channel listings plus throttled exact
  per-video metadata requests; no media downloads and no paid API
* Weighted recency analysis (15/30/30/25 groups with weights 4/3/2/1)
* Markdown report generation (exactly two files)
* Actionable error classification with stable error codes

Design notes
------------
* ``yt-dlp`` is imported optionally so the module (and its tests) keep
  working on machines where the dependency is not installed yet.  In that
  case every scan simply reports the ``MISSING_DEPENDENCY`` error code.
* Channel listings are read flat, then each video is queried for its exact
  upload date. No media is downloaded. Requests are sequential and throttled
  because date accuracy is more important than scan speed.
* Cancellation is cooperative: a ``threading.Event`` is checked between
  channels, and the capturing logger raises ``DownloadCancelled`` (which
  yt-dlp always re-raises, even with ``ignoreerrors``) as soon as the
  user asks to stop.  Each channel extraction also runs in a daemon
  sub-thread so a stuck network call can never block cancellation.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
from functools import lru_cache
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, urlsplit

# ---------------------------------------------------------------------------
# Optional yt-dlp import
# ---------------------------------------------------------------------------

try:  # pragma: no cover - exercised implicitly by the GUI/tests
    import yt_dlp
    from yt_dlp.utils import DownloadCancelled

    YTDLP_AVAILABLE = True
except ImportError:  # pragma: no cover - depends on environment
    yt_dlp = None  # type: ignore[assignment]
    DownloadCancelled = None  # type: ignore[assignment]
    YTDLP_AVAILABLE = False


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAX_VIDEOS_PER_CHANNEL = 100
REQUEST_SLEEP_INTERVAL_SECONDS = 1.0

# (number of videos, weight) groups, newest first.  15 newest videos get
# weight 4, the next 30 get weight 3, the next 30 get weight 2 and the
# remaining 25 get weight 1.
WEIGHT_GROUPS: tuple[tuple[int, int], ...] = ((15, 4), (30, 3), (30, 2), (25, 1))

WEEKDAYS: tuple[str, ...] = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)

UNKNOWN = "Unknown"
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def strip_terminal_codes(message: object) -> str:
    """Remove ANSI terminal formatting from logs and Markdown reports."""
    return _ANSI_ESCAPE_RE.sub("", str(message))


# Channel status values used in results and reports.
STATUS_OK = "OK"
STATUS_PARTIAL = "PARTIAL"
STATUS_ERROR = "ERROR"
STATUS_CANCELLED = "CANCELLED"
STATUS_SKIPPED = "SKIPPED"

# Log levels understood by the GUI.
LEVEL_INFO = "info"
LEVEL_SUCCESS = "success"
LEVEL_WARNING = "warning"
LEVEL_ERROR = "error"
LEVEL_DEBUG = "debug"

# Callback signatures used across the module.
LogCallback = Callable[[str, str, str], None]  # (level, code, message)
ProgressCallback = Callable[[int, int, str, int], None]  # (done, total, name, videos)
ResultCallback = Callable[[int, "ChannelResult"], None]  # (1-based index, result)


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class ChannelEntry:
    """One channel parsed from the Markdown list."""

    name: str
    url: str
    category: str = UNKNOWN
    interest_rate: str = UNKNOWN
    handle: str = ""
    line_number: int = 0

    @property
    def videos_url(self) -> str:
        """URL of the channel's videos tab (newest public videos first)."""
        return videos_tab_url(self.url)


@dataclass
class ParseStats:
    """Book-keeping produced while parsing a channel list."""

    total_lines: int = 0
    channels_found: int = 0
    duplicates_skipped: int = 0
    non_channel_urls_skipped: int = 0
    unrecognized_lines: int = 0


@dataclass
class VideoInfo:
    """Metadata of a single video (flat playlist data only)."""

    video_id: str
    title: str
    url: str
    upload_date: Optional[date] = None
    duration_seconds: Optional[int] = None


@dataclass
class ChannelResult:
    """Scan outcome for one channel."""

    entry: ChannelEntry
    videos: list[VideoInfo] = field(default_factory=list)
    status: str = STATUS_SKIPPED
    error_code: str = ""
    error_message: str = ""
    error_count: int = 0
    exact_dates_verified: bool = False
    failed_video_ids: list[str] = field(default_factory=list)
    channel_title: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == STATUS_OK


@dataclass
class WeightedStats:
    """Result of the weighted recency analysis for one channel."""

    total_videos: int = 0
    dated_videos: int = 0
    undated_videos: int = 0
    videos_with_duration: int = 0
    group_counts: dict[int, int] = field(default_factory=dict)
    weighted_avg_duration_seconds: Optional[float] = None
    weighted_avg_interval_days: Optional[float] = None
    median_interval_days: Optional[float] = None
    weekday_scores: dict[str, float] = field(default_factory=dict)
    top_weekdays: list[str] = field(default_factory=list)
    sufficient_for_interval: bool = False
    sufficient_for_weekday: bool = False
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Markdown channel-list parsing
# ---------------------------------------------------------------------------

_HEADER_RE = re.compile(r"^##\s+(.+?)\s*$")
_BOLD_CHANNEL_RE = re.compile(
    r"^\s*(?:\d+[.)]\s*|[-*+]\s*)?\*\*(.+?)\*\*\s*[-–—:]\s*(https?://\S+)"
)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_PLAIN_CHANNEL_RE = re.compile(
    r"^\s*(?:\d+[.)]\s*|[-*+]\s*)(.+?)\s*[-–—]\s*(https?://\S+)"
)
_BARE_URL_RE = re.compile(r"(https?://(?:www\.|m\.)?youtube\.com/\S+)")
_INTEREST_RE = re.compile(r"Interest\s*Rate\s*:\s*(.+?)\s*$", re.IGNORECASE)
_PURPOSE_RE = re.compile(r"Purpose\s*:\s*(.+?)\s*$", re.IGNORECASE)
_YOUTUBE_HOSTS = ("youtube.com", "youtu.be")
_TAB_SUFFIXES = (
    "/videos",
    "/shorts",
    "/streams",
    "/playlists",
    "/community",
    "/featured",
    "/about",
    "/join",
    "/membership",
)


def _clean_url(raw: str) -> str:
    """Strip Markdown/punctuation artefacts from a captured URL."""
    url = raw.strip().strip("`'\"")
    url = url.rstrip(".,;)]")
    return url


def _url_host(url: str) -> str:
    match = re.match(r"https?://([^/]+)", url, re.IGNORECASE)
    return match.group(1).lower() if match else ""


def _normalize_url_key(url: str) -> str:
    """Case-insensitive dedup key: host without www./m. + path, no query."""
    cleaned = _clean_url(url).split("?", 1)[0].split("#", 1)[0]
    host = _url_host(cleaned)
    for prefix in ("www.", "m."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
            break
    path = cleaned[len("https://" + _url_host(cleaned)) :] if _url_host(cleaned) else ""
    # Recompute path robustly from the original string.
    scheme_end = cleaned.find("://")
    if scheme_end != -1:
        slash = cleaned.find("/", scheme_end + 3)
        path = cleaned[slash:] if slash != -1 else ""
    path = path.rstrip("/")
    for suffix in _TAB_SUFFIXES:
        if path.lower().endswith(suffix):
            path = path[: -len(suffix)].rstrip("/")
            break
    return (host + path).lower()


def _channel_path(url: str) -> bool:
    """Return whether a YouTube URL has a recognizable channel path."""
    parsed = urlsplit(_clean_url(url))
    parts = [part for part in parsed.path.split("/") if part]
    if not parts:
        return False
    first = parts[0].lower()
    if first.startswith("@"):
        return True
    if first in {"channel", "c", "user"}:
        return len(parts) >= 2 and parts[1].lower() not in {
            "videos", "shorts", "streams", "playlists", "community", "about"
        }
    return False


def _handle_from_url(url: str) -> str:
    """Best-effort display handle: @handle, UC… id, or /c/ /user/ name."""
    cleaned = _clean_url(url).split("?", 1)[0].split("#", 1)[0].rstrip("/")
    scheme_end = cleaned.find("://")
    path = cleaned[scheme_end + 3 :] if scheme_end != -1 else cleaned
    parts = [p for p in path.split("/") if p]
    if len(parts) >= 2 and parts[0].lower() in ("c", "user", "channel"):
        return parts[1]
    if parts and parts[0].startswith("@"):
        return parts[0]
    if parts:
        return parts[-1]
    return ""


def videos_tab_url(url: str) -> str:
    """Return the videos-tab URL for a channel URL (newest first)."""
    cleaned = _clean_url(url).split("?", 1)[0].split("#", 1)[0].rstrip("/")
    lowered = cleaned.lower()
    for suffix in _TAB_SUFFIXES:
        if lowered.endswith(suffix):
            cleaned = cleaned[: -len(suffix)].rstrip("/")
            break
    return cleaned + "/videos"


def _match_channel_line(line: str) -> Optional[tuple[str, str]]:
    """Return (name, url) if the line describes a channel, else None."""
    match = _BOLD_CHANNEL_RE.match(line)
    if match:
        return match.group(1).strip(), _clean_url(match.group(2))
    match = _MD_LINK_RE.search(line)
    if match:
        return match.group(1).strip(), _clean_url(match.group(2))
    match = _PLAIN_CHANNEL_RE.match(line)
    if match:
        name = match.group(1).strip().strip("*").strip()
        if name:
            return name, _clean_url(match.group(2))
    match = _BARE_URL_RE.search(line)
    if match:
        url = _clean_url(match.group(1))
        return _handle_from_url(url) or url, url
    return None


def parse_channels_file(path: str | Path) -> tuple[list[ChannelEntry], ParseStats]:
    """
    Parse a Markdown channel list.

    Supported entry formats (all common Markdown list styles)::

        1. **Channel Name** - https://www.youtube.com/@handle
        - [Channel Name](https://www.youtube.com/@handle)
        1. Channel Name - https://www.youtube.com/@handle
        - https://www.youtube.com/@handle

    Optional ``Interest Rate : …`` and ``Purpose : …`` lines following an
    entry are attached to it.  The current ``## Section`` header provides
    the category when no ``Purpose`` line is present.  Duplicate channels
    (same normalized URL) are skipped, keeping the first occurrence.
    """
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    stats = ParseStats(total_lines=len(lines))

    entries: list[ChannelEntry] = []
    seen_keys: set[str] = set()
    current_category = UNKNOWN
    last_entry: Optional[ChannelEntry] = None

    for line_number, line in enumerate(lines, start=1):
        header = _HEADER_RE.match(line)
        if header:
            current_category = header.group(1).strip()
            last_entry = None
            continue

        interest = _INTEREST_RE.search(line)
        if interest and last_entry is not None:
            last_entry.interest_rate = interest.group(1).strip()
            continue

        purpose = _PURPOSE_RE.search(line)
        if purpose and last_entry is not None:
            last_entry.category = purpose.group(1).strip()
            continue

        matched = _match_channel_line(line)
        if matched is None:
            if line.strip() and not line.lstrip().startswith(("#", "**", "|")):
                stats.unrecognized_lines += 1
            continue

        name, url = matched
        host = _url_host(url)
        if (
            not any(host == h or host.endswith("." + h) for h in _YOUTUBE_HOSTS)
            or not _channel_path(url)
        ):
            stats.non_channel_urls_skipped += 1
            last_entry = None
            continue

        key = _normalize_url_key(url)
        if key in seen_keys:
            stats.duplicates_skipped += 1
            last_entry = None
            continue
        seen_keys.add(key)

        entry = ChannelEntry(
            name=name or _handle_from_url(url) or url,
            url=url,
            category=current_category,
            handle=_handle_from_url(url),
            line_number=line_number,
        )
        entries.append(entry)
        last_entry = entry

    stats.channels_found = len(entries)
    return entries, stats


# ---------------------------------------------------------------------------
# Error classification
# ---------------------------------------------------------------------------

# (error code, [regex patterns], friendly explanation)
_ERROR_RULES: tuple[tuple[str, tuple[str, ...], str], ...] = (
    (
        "LOGIN_REQUIRED",
        (
            r"sign in to confirm",
            r"not a bot",
            r"login required",
            r"please sign in",
            r"verify (that )?you are (a )?human",
            r"captcha",
            r"unusual traffic",
            r"automated (access|requests)",
            r"consent",
        ),
        "YouTube requires sign-in (anti-bot check). Try enabling browser "
        "cookies in Options, or run the scan again later.",
    ),
    (
        "RATE_LIMIT",
        (
            r"rate.?limit",
            r"\b429\b",
            r"too many requests",
            r"throttl",
            r"slow down",
        ),
        "YouTube is rate-limiting requests. Wait a while and run the scan "
        "again; browser cookies can also help.",
    ),
    (
        "NETWORK_ERROR",
        (
            r"unable to connect",
            r"network is unreachable",
            r"timed out",
            r"\btimeout\b",
            r"temporary failure in name resolution",
            r"connection (reset|aborted|refused)",
            r"remote end closed",
            r"urlopen error",
            r"\bssl\b",
            r"eof occurred",
            r"name or service not known",
            r"getaddrinfo failed",
            r"network error",
        ),
        "A network problem prevented reaching YouTube. Check your internet "
        "connection and try again.",
    ),
    (
        "COOKIE_ERROR",
        (
            r"failed to load cookies",
            r"cookies from browser",
            r"could not find.*cookies",
            r"keyring",
            r"failed to decrypt",
            r"cookie",
        ),
        "Browser cookies could not be read. Make sure the browser is closed "
        "while scanning, or disable the cookie option.",
    ),
    (
        "PRIVATE_VIDEO",
        (r"private video", r"this video is private", r"video is private"),
        "The content is private and cannot be read.",
    ),
    (
        # Must precede VIDEO_UNAVAILABLE: "not available in your country"
        # also matches the generic "not available" pattern.
        "GEO_BLOCKED",
        (
            r"not available in your country",
            r"geo.?restricted",
            r"blocked in your country",
        ),
        "The content is blocked in your region.",
    ),
    (
        "VIDEO_UNAVAILABLE",
        (
            r"video unavailable",
            r"not available",
            r"removed by the uploader",
            r"taken down",
            r"no longer available",
            r"has been deleted",
        ),
        "The content is unavailable (removed or restricted).",
    ),
    (
        "INVALID_URL",
        (
            r"unsupported url",
            r"unable to extract",
            r"no video could be found",
            r"no suitable extractor",
            r"url not supported",
            r"invalid url",
        ),
        "The URL could not be recognized as a YouTube channel. Check the "
        "channel list for a broken link.",
    ),
    (
        "MISSING_DEPENDENCY",
        (
            r"no module named",
            r"javascript runtime",
            r"node\.js",
            r"\bdeno\b",
            r"not found in path",
        ),
        "A required dependency or supported JavaScript runtime is missing. "
        "Run setup_dependencies.bat, then install a supported runtime if the "
        "YouTube extraction still fails.",
    ),
    (
        "AGE_RESTRICTED",
        (r"age.?restricted", r"age confirm", r"age gate"),
        "The content is age-restricted and needs sign-in to be read.",
    ),
)

_COMPILED_ERROR_RULES = tuple(
    (code, tuple(re.compile(p, re.IGNORECASE) for p in patterns), friendly)
    for code, patterns, friendly in _ERROR_RULES
)


def classify_error(message: str) -> tuple[str, str]:
    """
    Map a raw yt-dlp / network error message to ``(error_code, friendly)``.

    The friendly text is always English and tells the user what to do next.
    Unknown messages fall back to ``UNKNOWN_ERROR`` with the raw text kept.
    """
    text = strip_terminal_codes(message or "").strip()
    for code, patterns, friendly in _COMPILED_ERROR_RULES:
        if any(pattern.search(text) for pattern in patterns):
            return code, friendly
    return "UNKNOWN_ERROR", text or "Unknown error"


# ---------------------------------------------------------------------------
# Resumable scan checkpoint storage (outside the report folder)
# ---------------------------------------------------------------------------


CHECKPOINT_SCHEMA_VERSION = 2
_CHECKPOINT_STATUSES = {STATUS_OK, STATUS_PARTIAL, STATUS_ERROR}


def checkpoint_directory() -> Path:
    """Return the per-user checkpoint directory."""
    base = os.environ.get("LOCALAPPDATA")
    state_root = Path(base) if base else Path.home() / ".local" / "share"
    return state_root / "YouTubeChannelAnalyzer" / "checkpoints"


def scan_checkpoint_path(
    channel_file: str | Path,
    output_dir: str | Path,
    entries: list[ChannelEntry],
) -> Path:
    """Return a stable per-input/per-output checkpoint path in user data."""
    source_digest = hashlib.sha256(Path(channel_file).read_bytes()).hexdigest()
    channel_rows = [
        (entry.name, entry.url, entry.category, entry.interest_rate)
        for entry in entries
    ]
    channels_digest = hashlib.sha256(
        json.dumps(channel_rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    output_identity = os.path.normcase(str(Path(output_dir).expanduser().resolve()))
    checkpoint_key = hashlib.sha256(
        f"{source_digest}:{channels_digest}:{output_identity}".encode("utf-8")
    ).hexdigest()
    return checkpoint_directory() / f"{checkpoint_key}.json"


def _checkpoint_result_to_dict(index: int, result: ChannelResult) -> dict:
    return {
        "index": index,
        "status": result.status,
        "error_code": result.error_code,
        "error_message": result.error_message,
        "error_count": result.error_count,
        "exact_dates_verified": result.exact_dates_verified,
        "failed_video_ids": result.failed_video_ids,
        "channel_title": result.channel_title,
        "notes": result.notes,
        "videos": [
            {
                "video_id": video.video_id,
                "title": video.title,
                "url": video.url,
                "upload_date": video.upload_date.isoformat() if video.upload_date else None,
                "duration_seconds": video.duration_seconds,
            }
            for video in result.videos
        ],
    }


def save_scan_checkpoint(
    checkpoint_path: str | Path,
    results_by_index: dict[int, ChannelResult],
) -> None:
    """Atomically persist completed channel results for crash-safe resumption."""
    path = Path(checkpoint_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": CHECKPOINT_SCHEMA_VERSION,
        "checkpoint_id": path.stem,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "results": [
            _checkpoint_result_to_dict(index, result)
            for index, result in sorted(results_by_index.items())
            if result.status in _CHECKPOINT_STATUSES
        ],
    }
    temp_path = path.with_suffix(path.suffix + ".tmp")
    try:
        with temp_path.open("w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
    finally:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass


def load_scan_checkpoint(
    checkpoint_path: str | Path,
    entries: list[ChannelEntry],
) -> dict[int, ChannelResult]:
    """Load checkpoint results, validating schema, indices and field types."""
    path = Path(checkpoint_path)
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)
    schema_version = payload.get("schema_version")
    if schema_version not in {1, CHECKPOINT_SCHEMA_VERSION}:
        raise ValueError("Checkpoint version is not supported.")
    if payload.get("checkpoint_id") != path.stem:
        raise ValueError("Checkpoint identity does not match its file name.")
    loaded: dict[int, ChannelResult] = {}
    for item in payload.get("results", []):
        index = int(item["index"])
        if index < 0 or index >= len(entries) or index in loaded:
            raise ValueError("Checkpoint contains an invalid channel index.")
        status = str(item.get("status", ""))
        if status not in _CHECKPOINT_STATUSES:
            raise ValueError("Checkpoint contains an invalid channel status.")
        videos: list[VideoInfo] = []
        for raw_video in item.get("videos", []):
            raw_date = raw_video.get("upload_date")
            upload_date = (
                date.fromisoformat(raw_date)
                if schema_version >= 2 and raw_date else None
            )
            raw_duration = raw_video.get("duration_seconds")
            duration = int(raw_duration) if raw_duration is not None else None
            videos.append(
                VideoInfo(
                    video_id=str(raw_video["video_id"]),
                    title=str(raw_video.get("title") or UNKNOWN),
                    url=str(raw_video.get("url") or ""),
                    upload_date=upload_date,
                    duration_seconds=duration,
                )
            )
        loaded[index] = ChannelResult(
            entry=entries[index],
            videos=videos,
            status=status,
            error_code=str(item.get("error_code") or ""),
            error_message=str(item.get("error_message") or ""),
            error_count=max(0, int(item.get("error_count", 0))),
            exact_dates_verified=bool(item.get("exact_dates_verified", False)) if schema_version >= 2 else False,
            failed_video_ids=[str(video_id) for video_id in item.get("failed_video_ids", [])],
            channel_title=str(item.get("channel_title") or ""),
            notes=[str(note) for note in item.get("notes", [])],
        )
    return loaded


def clear_scan_checkpoint(checkpoint_path: str | Path) -> None:
    """Remove persisted resume state after a fully successful scan or reset."""
    try:
        Path(checkpoint_path).unlink(missing_ok=True)
    except OSError:
        pass


def _report_duration_seconds(value: str) -> Optional[int]:
    value = value.strip()
    if not value or value == UNKNOWN:
        return None
    try:
        parts = [int(part) for part in value.split(":")]
    except ValueError:
        return None
    if len(parts) == 2:
        minutes, seconds = parts
        return minutes * 60 + seconds
    if len(parts) == 3:
        hours, minutes, seconds = parts
        return hours * 3600 + minutes * 60 + seconds
    return None


def load_previous_reports(
    selected_report: str | Path,
    entries: list[ChannelEntry],
) -> dict[int, ChannelResult]:
    """Import the summary/video report pair and map results by channel URL.

    Reports without the exact-date marker are treated as legacy: their saved
    dates are discarded and must be refreshed from per-video metadata.
    """
    selected = Path(selected_report)
    if selected.name.lower() == "channel_summaries.md":
        summary_path = selected
        videos_path = selected.parent / "all_videos.md"
    elif selected.name.lower() == "all_videos.md":
        videos_path = selected
        summary_path = selected.parent / "channel_summaries.md"
    else:
        raise ValueError("Select channel_summaries.md or all_videos.md from the previous report folder.")
    if not summary_path.is_file() or not videos_path.is_file():
        raise ValueError("Both channel_summaries.md and all_videos.md must be in the same folder.")

    summary_text = summary_path.read_text(encoding="utf-8-sig")
    videos_text = videos_path.read_text(encoding="utf-8-sig")
    exact_marker = "Upload date source: Exact per-video metadata" in summary_text and "Upload date source: Exact per-video metadata" in videos_text

    summary_records: dict[str, dict] = {}
    details_start = summary_text.find("## Channel Details")
    detail_text = summary_text[details_start:] if details_start >= 0 else ""
    detail_pattern = re.compile(r"^### \d+\. (.+?)\s*$([\s\S]*?)(?=^### \d+\. |\Z)", re.MULTILINE)
    ansi_pattern = re.compile(r"\x1b\[[0-9;]*m")
    for match in detail_pattern.finditer(detail_text):
        display_name, block = match.groups()
        block = ansi_pattern.sub("", block)
        values: dict[str, str] = {}
        notes: list[str] = []
        for line in block.splitlines():
            if line.startswith("- Note: "):
                notes.append(line[len("- Note: "):])
            elif line.startswith("- ") and ": " in line:
                key, value = line[2:].split(": ", 1)
                values[key] = value
        channel_url = values.get("Channel URL", "")
        if not channel_url:
            continue
        key = _normalize_url_key(channel_url)
        summary_records[key] = {
            "name": display_name,
            "status": values.get("Status", STATUS_ERROR),
            "error_code": values.get("Error code", ""),
            "error_message": values.get("Error", ""),
            "error_count": max(0, int(values.get("Scan errors", "0") or 0)),
            "expected_videos": int(values.get("Videos collected", "0") or 0),
            "notes": notes,
        }

    videos_records: dict[str, dict] = {}
    section_pattern = re.compile(r"^## (.+?)\s*$([\s\S]*?)(?=^## |\Z)", re.MULTILINE)
    row_pattern = re.compile(
        r"^\|\s*(\d+)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*(.*?)\s*\|\s*(https?://[^|\s]+)\s*\|\s*$"
    )
    for match in section_pattern.finditer(videos_text):
        display_name, block = match.groups()
        channel_match = re.search(r"^Channel:\s*(https?://\S+)\s*$", block, re.MULTILINE)
        if not channel_match:
            continue
        key = _normalize_url_key(channel_match.group(1))
        videos: list[VideoInfo] = []
        for line in block.splitlines():
            row = row_pattern.match(line)
            if not row:
                continue
            _number, raw_date, raw_duration, raw_title, video_url = row.groups()
            parsed_url = urlsplit(video_url)
            video_id = parse_qs(parsed_url.query).get("v", [""])[0]
            if not video_id and parsed_url.netloc.lower().endswith("youtu.be"):
                video_id = parsed_url.path.strip("/").split("/", 1)[0]
            if not video_id:
                continue
            upload_date = None
            if exact_marker and raw_date != UNKNOWN:
                try:
                    upload_date = date.fromisoformat(raw_date.strip())
                except ValueError:
                    upload_date = None
            title = raw_title.replace(r"\|", "|").replace("\\\\", "\\").strip()
            videos.append(
                VideoInfo(
                    video_id=video_id,
                    title=title or UNKNOWN,
                    url=video_url,
                    upload_date=upload_date,
                    duration_seconds=_report_duration_seconds(raw_duration),
                )
            )
        videos_records[key] = {"name": display_name, "videos": videos}

    imported: dict[int, ChannelResult] = {}
    for index, entry in enumerate(entries):
        key = _normalize_url_key(entry.url)
        summary = summary_records.get(key)
        if summary is None:
            continue
        videos_section = videos_records.get(key, {"videos": [], "name": summary["name"]})
        videos = videos_section["videos"]
        status = summary["status"]
        error_code = summary["error_code"]
        expected = summary["expected_videos"]
        notes = list(summary["notes"])
        if len(videos) != expected:
            status = STATUS_PARTIAL
            error_code = "REPORT_DATA_MISMATCH"
            notes.append(
                f"Previous reports declare {expected} video(s), but {len(videos)} row(s) were imported; channel will be rescanned."
            )
        imported[index] = ChannelResult(
            entry=entry,
            videos=videos,
            status=status,
            error_code=error_code,
            error_message=summary["error_message"],
            error_count=summary["error_count"] or int(status == STATUS_ERROR or bool(error_code)),
            exact_dates_verified=exact_marker,
            failed_video_ids=(
                [video.video_id for video in videos if video.upload_date is None]
                if exact_marker and error_code else []
            ),
            channel_title=str(videos_section.get("name") or summary["name"]),
            notes=notes,
        )
    if not imported:
        raise ValueError("No channels in the selected reports match the current channel list.")
    return imported


# ---------------------------------------------------------------------------
# yt-dlp scanning
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def detect_js_runtimes() -> dict[str, dict[str, str]]:
    """Return installed, version-supported yt-dlp JS runtimes and their paths."""
    if not YTDLP_AVAILABLE:
        return {}
    try:
        from yt_dlp.globals import supported_js_runtimes
    except (ImportError, AttributeError):
        return {}

    executable_names = {
        "deno": ("deno",),
        "node": ("node", "node.exe"),
        "bun": ("bun", "bun.exe"),
        "quickjs": ("qjs", "qjs.exe"),
    }
    detected: dict[str, dict[str, str]] = {}
    for runtime_name, runtime_class in supported_js_runtimes.value.items():
        for executable in executable_names.get(runtime_name, (runtime_name,)):
            executable_path = shutil.which(executable)
            if not executable_path:
                continue
            try:
                info = runtime_class(path=executable_path).info
            except Exception:  # Runtime present but broken/unsupported; keep scanning without it.
                info = None
            if info is not None and info.supported:
                detected[runtime_name] = {"path": executable_path}
                break
    return detected


class _CapturingLogger:
    """
    yt-dlp logger that records messages instead of printing them.

    When a custom logger is supplied, yt-dlp routes *all* of its output
    (screen, warnings, errors) through it and nothing reaches the console.
    Raising ``DownloadCancelled`` here aborts extraction immediately —
    yt-dlp re-raises it even when ``ignoreerrors`` is enabled.
    """

    def __init__(
        self,
        cancel_event: Optional[threading.Event] = None,
        on_log: Optional[LogCallback] = None,
        verbose: bool = False,
    ) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.debug_messages: list[str] = []
        self._cancel_event = cancel_event
        self._on_log = on_log
        self._verbose = verbose

    def _check_cancel(self) -> None:
        if self._cancel_event is not None and self._cancel_event.is_set():
            raise DownloadCancelled("Scan cancelled by user")

    def debug(self, message: object) -> None:
        self._check_cancel()
        text = strip_terminal_codes(message)
        self.debug_messages.append(text)
        if self._verbose and self._on_log is not None:
            self._on_log(LEVEL_DEBUG, "", text)

    def info(self, message: object) -> None:
        self._check_cancel()
        if self._verbose and self._on_log is not None:
            self._on_log(LEVEL_DEBUG, "", strip_terminal_codes(message))

    def warning(self, message: object) -> None:
        self._check_cancel()
        text = strip_terminal_codes(message)
        self.warnings.append(text)
        if self._on_log is not None:
            self._on_log(LEVEL_WARNING, "", text)

    def error(self, message: object) -> None:
        self._check_cancel()
        text = strip_terminal_codes(message)
        self.errors.append(text)
        if self._on_log is not None:
            self._on_log(LEVEL_ERROR, "", text)


def _entry_to_video(entry: dict) -> Optional[VideoInfo]:
    """Convert one flat playlist entry into a :class:`VideoInfo`."""
    video_id = str(entry.get("id") or "").strip()
    if not video_id:
        return None

    title = str(entry.get("title") or "").strip() or UNKNOWN
    url = str(entry.get("webpage_url") or entry.get("url") or "").strip()
    parsed_url = urlsplit(url) if url else None
    if (
        parsed_url is None
        or parsed_url.scheme not in {"http", "https"}
        or not parsed_url.netloc
    ):
        # Flat YouTube playlist entries may expose the video ID in `url`
        # instead of a fully qualified watch URL.
        url = f"https://www.youtube.com/watch?v={video_id}"

    raw_date = str(entry.get("upload_date") or entry.get("release_date") or "")
    upload_date = _parse_yyyymmdd(raw_date)

    duration: Optional[int] = None
    raw_duration = entry.get("duration")
    if isinstance(raw_duration, (int, float)) and raw_duration >= 0:
        try:
            duration = int(round(raw_duration))
        except (OverflowError, ValueError):
            duration = None

    return VideoInfo(
        video_id=video_id,
        title=title,
        url=url,
        upload_date=upload_date,
        duration_seconds=duration,
    )


def _parse_yyyymmdd(raw: str) -> Optional[date]:
    raw = raw.strip()
    if re.fullmatch(r"\d{8}", raw):
        try:
            return datetime.strptime(raw, "%Y%m%d").date()
        except ValueError:
            return None
    return None


def _exact_upload_date(info: dict) -> Optional[date]:
    """Accept only dates backed by YouTube's full-precision upload timestamp.

    yt-dlp may fall back to parsing a relative-age label when the exact
    timestamp is absent. Requiring the full-precision timestamp prevents
    those synthesized dates from entering the publishing-rate analysis.
    """
    timestamp = info.get("timestamp")
    if not isinstance(timestamp, (int, float)) or timestamp <= 0:
        return None
    for key in ("upload_date", "release_date"):
        raw = str(info.get(key) or "").strip()
        parsed = _parse_yyyymmdd(raw)
        if parsed is not None:
            return parsed
        if raw:
            try:
                return date.fromisoformat(raw[:10])
            except ValueError:
                pass
    try:
        return datetime.fromtimestamp(timestamp, tz=timezone.utc).date()
    except (OverflowError, OSError, ValueError):
        return None


def _sort_videos_newest_first(videos: list[VideoInfo]) -> list[VideoInfo]:
    """Dated videos newest-first, undated videos last (stable order)."""
    dated = [v for v in videos if v.upload_date is not None]
    undated = [v for v in videos if v.upload_date is None]
    dated.sort(key=lambda v: v.upload_date, reverse=True)  # type: ignore[arg-type]
    return dated + undated


def _fetch_exact_video_metadata(
    entry: ChannelEntry,
    videos: list[VideoInfo],
    *,
    cookies_from_browser: Optional[tuple],
    cancel_event: Optional[threading.Event],
    on_log: Optional[LogCallback],
) -> dict:
    """Fetch each video's full metadata sequentially; no media is downloaded."""
    if not videos:
        return {"verified": True, "attempted": 0, "errors": [], "cancelled": False}
    logger = _CapturingLogger(cancel_event=cancel_event, on_log=on_log, verbose=False)
    ydl_opts: dict = {
        "quiet": True,
        "no_warnings": False,
        "extract_flat": False,
        "ignoreerrors": True,
        "skip_download": True,
        "socket_timeout": 30,
        "retries": 5,
        "extractor_retries": 5,
        "sleep_interval_requests": REQUEST_SLEEP_INTERVAL_SECONDS,
        "logger": logger,
        "js_runtimes": detect_js_runtimes(),
    }
    if cookies_from_browser is not None:
        ydl_opts["cookiesfrombrowser"] = cookies_from_browser

    attempted = 0
    synthetic_errors: list[str] = []
    failed_video_ids: list[str] = []
    cancelled = False
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:  # type: ignore[union-attr]
            # Separate the channel-list request from the first video-page request too.
            if cancel_event is not None:
                cancelled = cancel_event.wait(REQUEST_SLEEP_INTERVAL_SECONDS)
            else:
                time.sleep(REQUEST_SLEEP_INTERVAL_SECONDS)
            for number, video in enumerate(videos, start=1):
                if cancelled:
                    failed_video_ids.extend(item.video_id for item in videos[number - 1:])
                    break
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    failed_video_ids.extend(item.video_id for item in videos[number - 1:])
                    break
                error_start = len(logger.errors)
                details = ydl.extract_info(video.url, download=False)
                attempted += 1
                if isinstance(details, dict):
                    returned_id = str(details.get("id") or video.video_id)
                    if returned_id != video.video_id:
                        failed_video_ids.append(video.video_id)
                        synthetic_errors.append(
                            f"Metadata ID mismatch for {video.video_id}: received {returned_id}."
                        )
                    else:
                        video.upload_date = _exact_upload_date(details)
                        raw_duration = details.get("duration")
                        if isinstance(raw_duration, (int, float)) and raw_duration >= 0:
                            video.duration_seconds = int(round(raw_duration))
                else:
                    failed_video_ids.append(video.video_id)
                    synthetic_errors.append(f"No detailed metadata returned for {video.video_id}.")

                if on_log is not None and (
                    number == len(videos) or number % 10 == 0
                ):
                    dates_found = sum(item.upload_date is not None for item in videos[:number])
                    on_log(
                        LEVEL_INFO,
                        "EXACT_DATE_PROGRESS",
                        f"{entry.name} | metadata lookups={number}/{len(videos)} | "
                        f"exact upload dates={dates_found}/{number} | requests are sequential and throttled",
                    )

                new_errors = logger.errors[error_start:]
                if new_errors:
                    failed_video_ids.append(video.video_id)
                stop_codes = {"RATE_LIMIT", "LOGIN_REQUIRED"}
                if any(classify_error(message)[0] in stop_codes for message in new_errors):
                    # Repeated requests after a bot challenge/rate limit are unlikely
                    # to help; preserve all remaining IDs for a later retry.
                    failed_video_ids.extend(item.video_id for item in videos[number - 1:])
                    break
    except DownloadCancelled as exc:
        failed_video_ids.extend(item.video_id for item in videos[attempted:])
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
        else:
            synthetic_errors.append(str(exc))
    except Exception as exc:  # expected network/extractor failures are reported in the result
        failed_video_ids.extend(item.video_id for item in videos[attempted:])
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
        else:
            synthetic_errors.append(str(exc))

    failed_video_ids = list(dict.fromkeys(failed_video_ids))
    errors = [*logger.errors, *synthetic_errors]
    verified = not cancelled and attempted == len(videos) and not failed_video_ids and not synthetic_errors and not logger.errors
    if not errors:
        return {"verified": verified, "attempted": attempted, "errors": [], "failed_video_ids": failed_video_ids, "cancelled": cancelled}
    first_error = errors[0]
    code, friendly = classify_error(first_error)
    if synthetic_errors and not logger.errors:
        code = "METADATA_LOOKUP_FAILED"
        friendly = f"Exact video metadata could not be verified for {len(synthetic_errors)} video(s)."
    return {
        "verified": verified,
        "attempted": attempted,
        "errors": errors,
        "failed_video_ids": failed_video_ids,
        "error_count": len(errors),
        "error_code": code,
        "error_message": friendly,
        "cancelled": cancelled,
    }


def scan_channel(
    entry: ChannelEntry,
    *,
    max_videos: int = MAX_VIDEOS_PER_CHANNEL,
    cookies_from_browser: Optional[tuple] = None,
    verbose: bool = False,
    cancel_event: Optional[threading.Event] = None,
    on_log: Optional[LogCallback] = None,
) -> ChannelResult:
    """
    Scan one channel and return its :class:`ChannelResult`.

    Read the channel's newest entries flat, then query full metadata for
    every returned video to obtain exact upload dates. The ``download=False``
    flag prevents media downloads; requests are sequential and throttled.
    Expected failures are reported in the result instead of being raised.
    """
    result = ChannelResult(entry=entry)

    if not YTDLP_AVAILABLE:
        result.status = STATUS_ERROR
        result.error_count = 1
        result.error_code = "MISSING_DEPENDENCY"
        result.error_message = (
            "yt-dlp is not installed. Run setup_dependencies.bat first."
        )
        return result

    if cancel_event is not None and cancel_event.is_set():
        result.status = STATUS_CANCELLED
        result.error_message = "Scan cancelled by user."
        return result

    # Honor the product limit even if another caller passes a larger value.
    video_limit = min(MAX_VIDEOS_PER_CHANNEL, max(1, int(max_videos)))
    logger = _CapturingLogger(cancel_event=cancel_event, on_log=on_log, verbose=verbose)
    ydl_opts: dict = {
        "quiet": True,
        "no_warnings": False,
        "extract_flat": "in_playlist",
        "playlist_end": video_limit,
        "ignoreerrors": True,
        "skip_download": True,
        "socket_timeout": 30,
        "retries": 5,
        "extractor_retries": 5,
        "sleep_interval_requests": REQUEST_SLEEP_INTERVAL_SECONDS,
        "logger": logger,
        "js_runtimes": detect_js_runtimes(),
    }
    if cookies_from_browser is not None:
        ydl_opts["cookiesfrombrowser"] = cookies_from_browser

    holder: dict = {}

    def _run() -> None:
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:  # type: ignore[union-attr]
                holder["info"] = ydl.extract_info(entry.videos_url, download=False)
        except BaseException as exc:  # noqa: BLE001 - classified below
            holder["error"] = exc

    worker = threading.Thread(target=_run, daemon=True, name=f"scan-{entry.handle or 'channel'}")
    worker.start()
    while worker.is_alive():
        if cancel_event is not None and cancel_event.is_set():
            # Do not wait for a possibly stuck network call: the daemon
            # worker finishes on its own and its result is discarded.
            result.status = STATUS_CANCELLED
            result.error_message = "Scan cancelled by user."
            return result
        worker.join(timeout=0.2)

    error = holder.get("error")
    if error is not None:
        if DownloadCancelled is not None and isinstance(error, DownloadCancelled):
            result.status = STATUS_CANCELLED
            result.error_message = "Scan cancelled by user."
            return result
        code, friendly = classify_error(str(error))
        result.status = STATUS_ERROR
        result.error_count = 1
        result.error_code = code
        result.error_message = friendly
        result.notes.append(f"Raw error: {str(error)[:300]}")
        return result

    info = holder.get("info")
    if not info:
        # Fatal extraction failure with ignoreerrors: extract_info returns
        # None and the real message lives in the captured logger output.
        raw = logger.errors[0] if logger.errors else "No data returned by yt-dlp."
        code, friendly = classify_error(raw)
        result.status = STATUS_ERROR
        result.error_count = max(1, len(logger.errors))
        result.error_code = code
        result.error_message = friendly
        result.notes.append(f"Raw error: {raw[:300]}")
        return result

    result.channel_title = str(info.get("title") or info.get("uploader") or "").strip()

    raw_entries = info.get("entries") or []
    videos: list[VideoInfo] = []
    seen_ids: set[str] = set()
    for raw in raw_entries:
        if not isinstance(raw, dict):
            continue
        video = _entry_to_video(raw)
        if video is None or video.video_id in seen_ids:
            continue
        # A channel-list timestamp may be a relative-age estimate; exact dates
        # are filled only by the direct video metadata lookup below.
        video.upload_date = None
        seen_ids.add(video.video_id)
        videos.append(video)
        if len(videos) >= video_limit:
            break
    result.videos = videos

    if not result.videos:
        raw = logger.errors[0] if logger.errors else "No videos found on the channel."
        code, friendly = classify_error(raw)
        result.status = STATUS_ERROR
        result.error_count = max(1, len(logger.errors))
        result.error_code = code
        result.error_message = friendly
        result.notes.append(f"Raw error: {raw[:300]}")
        return result

    metadata = _fetch_exact_video_metadata(
        entry,
        result.videos,
        cookies_from_browser=cookies_from_browser,
        cancel_event=cancel_event,
        on_log=on_log,
    )
    result.exact_dates_verified = bool(metadata.get("verified"))
    result.failed_video_ids = [str(video_id) for video_id in metadata.get("failed_video_ids", [])]
    result.videos = _sort_videos_newest_first(result.videos)
    if metadata.get("cancelled"):
        result.status = STATUS_CANCELLED
        result.error_message = "Scan cancelled while retrieving exact video metadata."
        return result

    undated = sum(1 for v in result.videos if v.upload_date is None)
    without_duration = sum(1 for v in result.videos if v.duration_seconds is None)
    if verbose and on_log is not None:
        for video_number, video in enumerate(result.videos, start=1):
            on_log(
                LEVEL_DEBUG,
                "VIDEO_METADATA",
                f"{entry.name} | {video_number}/{len(result.videos)} | "
                f"id={video.video_id} | date={format_date(video.upload_date)} | "
                f"duration={format_duration_table(video.duration_seconds)} | "
                f"title={video.title}",
            )
    if undated:
        result.notes.append(
            f"{undated} video(s) have no exact upload date in per-video metadata "
            "(shown as Unknown)."
        )
    if without_duration:
        result.notes.append(
            f"{without_duration} video(s) have no duration in metadata "
            "(shown as Unknown)."
        )

    metadata_errors = int(metadata.get("error_count", 0))
    if logger.errors or metadata_errors:
        result.status = STATUS_PARTIAL
        result.error_count = len(logger.errors) + metadata_errors
        if logger.errors:
            first = logger.errors[0]
            code, friendly = classify_error(first)
        else:
            first = str(metadata.get("error_message") or "Exact video metadata lookup failed.")
            code = str(metadata.get("error_code") or "METADATA_LOOKUP_FAILED")
            friendly = first
        result.error_code = code
        result.error_message = friendly
        result.notes.append(
            f"Partial data: {result.error_count} metadata extraction error(s); "
            f"first: {first[:200]}"
        )
    elif undated or without_duration:
        result.status = STATUS_PARTIAL
    else:
        result.status = STATUS_OK

    return result


def scan_all_channels(
    entries: list[ChannelEntry],
    *,
    max_videos: int = MAX_VIDEOS_PER_CHANNEL,
    cookies_from_browser: Optional[tuple] = None,
    verbose: bool = False,
    cancel_event: Optional[threading.Event] = None,
    on_log: Optional[LogCallback] = None,
    on_progress: Optional[ProgressCallback] = None,
    on_result: Optional[ResultCallback] = None,
    checkpoint_path: Optional[str | Path] = None,
    resume_results: Optional[dict[int, ChannelResult]] = None,
) -> list[ChannelResult]:
    """
    Scan every channel in order, emitting log/progress events.

    ``on_log(level, code, message)`` may be called from the worker thread;
    GUI code must marshal it through a queue.  ``on_progress`` receives
    ``(done, total, current_channel_name, total_videos_found)``.
    """
    completed = dict(resume_results or {})
    if checkpoint_path is not None and resume_results is None:
        completed.update(load_scan_checkpoint(checkpoint_path, entries))
    elif checkpoint_path is not None and completed:
        save_scan_checkpoint(checkpoint_path, completed)
    results: list[ChannelResult] = []
    total = len(entries)
    videos_found = sum(
        len(result.videos) for result in completed.values()
        if result.status in (STATUS_OK, STATUS_PARTIAL)
    )
    done_count = 0
    cancelled = False

    for zero_index, entry in enumerate(entries):
        index = zero_index + 1
        previous = completed.get(zero_index)
        if cancelled or (cancel_event is not None and cancel_event.is_set()):
            cancelled = True
            if previous is not None:
                results.append(previous)
                done_count += 1
                if on_result is not None:
                    on_result(index, previous)
                if on_progress is not None:
                    on_progress(done_count, total, entry.name, videos_found)
            else:
                skipped = ChannelResult(entry=entry)
                skipped.status = STATUS_SKIPPED
                skipped.error_message = "Not scanned (scan was cancelled)."
                results.append(skipped)
            continue
        previous_is_complete = previous is not None and (
            previous.status == STATUS_OK or
            (previous.status == STATUS_PARTIAL and not previous.error_code)
        )
        if previous is not None and previous.failed_video_ids:
            failed_ids = set(previous.failed_video_ids)
            retry_videos = [video for video in previous.videos if video.video_id in failed_ids]
            if retry_videos and {video.video_id for video in retry_videos} == failed_ids:
                if on_log is not None:
                    on_log(
                        LEVEL_INFO,
                        "RETRY_FAILED_VIDEOS",
                        f"Channel {index}/{total} | retrying {len(retry_videos)} failed video metadata lookup(s), not the channel listing",
                    )
                metadata = _fetch_exact_video_metadata(
                    entry,
                    retry_videos,
                    cookies_from_browser=cookies_from_browser,
                    cancel_event=cancel_event,
                    on_log=on_log,
                )
                previous.failed_video_ids = [str(video_id) for video_id in metadata.get("failed_video_ids", [])]
                previous.exact_dates_verified = bool(metadata.get("verified"))
                previous.error_count = int(metadata.get("error_count", 0))
                if metadata.get("cancelled"):
                    previous.status = STATUS_CANCELLED
                    previous.error_message = "Scan cancelled while retrying failed video metadata."
                    cancelled = True
                elif metadata.get("errors"):
                    previous.status = STATUS_PARTIAL
                    previous.error_code = str(metadata.get("error_code") or "METADATA_LOOKUP_FAILED")
                    previous.error_message = str(metadata.get("error_message") or "Exact metadata lookup failed.")
                else:
                    previous.error_code = ""
                    previous.error_message = ""
                    previous.status = (
                        STATUS_PARTIAL
                        if any(video.upload_date is None or video.duration_seconds is None for video in previous.videos)
                        else STATUS_OK
                    )
                results.append(previous)
                completed[zero_index] = previous
                if previous.status != STATUS_CANCELLED and checkpoint_path is not None:
                    save_scan_checkpoint(checkpoint_path, completed)
                done_count += 1
                if on_result is not None:
                    on_result(index, previous)
                if on_progress is not None:
                    on_progress(done_count, total, entry.name, videos_found)
                continue
        if previous_is_complete:
            if previous.exact_dates_verified or not previous.videos:
                results.append(previous)
                done_count += 1
                if on_log is not None:
                    on_log(LEVEL_INFO, "RESUME_SKIP", f"Channel {index}/{total} | {entry.name} | restored exact metadata")
            else:
                if on_log is not None:
                    on_log(LEVEL_INFO, "EXACT_DATE_REFRESH", f"Channel {index}/{total} | verifying dates from previous report")
                metadata = _fetch_exact_video_metadata(
                    entry,
                    previous.videos,
                    cookies_from_browser=cookies_from_browser,
                    cancel_event=cancel_event,
                    on_log=on_log,
                )
                previous.exact_dates_verified = bool(metadata.get("verified"))
                previous.failed_video_ids = [str(video_id) for video_id in metadata.get("failed_video_ids", [])]
                previous.error_count = int(metadata.get("error_count", 0))
                if metadata.get("cancelled"):
                    previous.status = STATUS_CANCELLED
                    previous.error_message = "Scan cancelled while verifying exact upload dates."
                    cancelled = True
                elif metadata.get("errors"):
                    previous.status = STATUS_PARTIAL
                    previous.error_code = str(metadata.get("error_code") or "METADATA_LOOKUP_FAILED")
                    previous.error_message = str(metadata.get("error_message") or "Exact metadata lookup failed.")
                    previous.notes.append(previous.error_message)
                else:
                    previous.error_code = ""
                    previous.error_message = ""
                    previous.status = (
                        STATUS_PARTIAL
                        if any(video.upload_date is None or video.duration_seconds is None for video in previous.videos)
                        else STATUS_OK
                    )
                results.append(previous)
                completed[zero_index] = previous
                if previous.status != STATUS_CANCELLED and checkpoint_path is not None:
                    save_scan_checkpoint(checkpoint_path, completed)
                done_count += 1
            if on_result is not None:
                on_result(index, previous)
            if on_progress is not None:
                on_progress(done_count, total, entry.name, videos_found)
            continue
        channel_started = time.monotonic()
        if on_log is not None:
            on_log(
                LEVEL_INFO,
                "CHANNEL_START",
                f"Channel {index}/{total} | name={entry.name} | "
                f"category={entry.category} | interest={entry.interest_rate} | "
                f"metadata_url={entry.videos_url}",
            )

        result = scan_channel(
            entry,
            max_videos=max_videos,
            cookies_from_browser=cookies_from_browser,
            verbose=verbose,
            cancel_event=cancel_event,
            on_log=on_log,
        )
        elapsed = time.monotonic() - channel_started
        results.append(result)
        completed[zero_index] = result
        if result.status != STATUS_CANCELLED and checkpoint_path is not None:
            save_scan_checkpoint(checkpoint_path, completed)
        videos_found += len(result.videos)
        done_count += 1
        dated_count = sum(video.upload_date is not None for video in result.videos)
        duration_count = sum(video.duration_seconds is not None for video in result.videos)
        summary = (
            f"Channel {index}/{total} | status={result.status} | "
            f"videos={len(result.videos)} | dates={dated_count}/{len(result.videos)} | "
            f"durations={duration_count}/{len(result.videos)} | errors={result.error_count} | "
            f"elapsed={elapsed:.1f}s"
        )

        if result.status == STATUS_CANCELLED:
            cancelled = True
            if on_log is not None:
                on_log(LEVEL_WARNING, "CANCELLED", f"{summary} | cancellation requested")
        elif result.status == STATUS_OK:
            if on_log is not None:
                on_log(LEVEL_SUCCESS, "CHANNEL_COMPLETE", f"{entry.name} | {summary}")
        elif result.status == STATUS_PARTIAL:
            if on_log is not None:
                on_log(
                    LEVEL_WARNING,
                    result.error_code or "PARTIAL",
                    f"{entry.name} | {summary} | {result.error_message}",
                )
        else:
            if on_log is not None:
                on_log(
                    LEVEL_ERROR,
                    result.error_code or "ERROR",
                    f"{entry.name} | {summary} | {result.error_message}",
                )

        if on_result is not None:
            on_result(index, result)
        if on_progress is not None:
            on_progress(done_count, total, entry.name, videos_found)

    return results


# ---------------------------------------------------------------------------
# Weighted recency analysis
# ---------------------------------------------------------------------------


def assign_weights(videos: list[VideoInfo]) -> list[tuple[VideoInfo, int]]:
    """
    Pair each video (newest first) with its recency weight.

    Groups: 15 newest → 4, next 30 → 3, next 30 → 2, remaining 25 → 1.
    Any video beyond the first 100 (should not happen) also gets weight 1.
    """
    weighted: list[tuple[VideoInfo, int]] = []
    index = 0
    for count, weight in WEIGHT_GROUPS:
        for _ in range(count):
            if index >= len(videos):
                break
            weighted.append((videos[index], weight))
            index += 1
    while index < len(videos):
        weighted.append((videos[index], 1))
        index += 1
    return weighted


def compute_weighted_stats(videos: list[VideoInfo]) -> WeightedStats:
    """
    Compute weighted duration / publish-interval / weekday statistics.

    Videos are ordered newest-first before weighting.  Gaps between
    consecutive dated videos inherit the weight of the newer video of the
    pair, so recent publishing behaviour dominates the estimates.
    """
    ordered = _sort_videos_newest_first(list(videos))
    weighted = assign_weights(ordered)
    stats = WeightedStats(total_videos=len(ordered))
    stats.group_counts = {weight: 0 for _, weight in WEIGHT_GROUPS}
    for _, weight in weighted:
        stats.group_counts[weight] = stats.group_counts.get(weight, 0) + 1

    dated = [(v, w) for v, w in weighted if v.upload_date is not None]
    stats.dated_videos = len(dated)
    stats.undated_videos = stats.total_videos - stats.dated_videos

    # --- weighted average duration -------------------------------------
    duration_pairs = [(v.duration_seconds, w) for v, w in weighted if v.duration_seconds is not None]
    stats.videos_with_duration = len(duration_pairs)
    if duration_pairs:
        total_weight = sum(w for _, w in duration_pairs)
        stats.weighted_avg_duration_seconds = (
            sum(d * w for d, w in duration_pairs) / total_weight
        )
    else:
        stats.notes.append("No duration data available for any video.")

    # --- publish interval ----------------------------------------------
    gaps: list[tuple[float, int]] = []
    for (newer, w_newer), (older, _) in zip(dated, dated[1:]):
        gap_days = (newer.upload_date - older.upload_date).days  # type: ignore[operator]
        if gap_days >= 0:
            gaps.append((float(gap_days), w_newer))
    if len(dated) >= 2 and gaps:
        total_weight = sum(w for _, w in gaps)
        stats.weighted_avg_interval_days = sum(g * w for g, w in gaps) / total_weight
        sorted_gaps = sorted(g for g, _ in gaps)
        mid = len(sorted_gaps) // 2
        stats.median_interval_days = (
            sorted_gaps[mid]
            if len(sorted_gaps) % 2 == 1
            else (sorted_gaps[mid - 1] + sorted_gaps[mid]) / 2
        )
        stats.sufficient_for_interval = True
    else:
        stats.notes.append(
            "Fewer than 2 dated videos — publish interval cannot be estimated."
        )

    # --- weekday pattern -------------------------------------------------
    scores = {day: 0.0 for day in WEEKDAYS}
    for video, weight in dated:
        scores[WEEKDAYS[video.upload_date.weekday()]] += float(weight)  # type: ignore[union-attr]
    stats.weekday_scores = scores
    stats.top_weekdays = [
        day for day, _ in sorted(scores.items(), key=lambda kv: kv[1], reverse=True) if scores[day] > 0
    ]
    if len(dated) >= 5:
        stats.sufficient_for_weekday = True
    elif dated:
        stats.notes.append(
            f"Weekday pattern is based on only {len(dated)} dated video(s) "
            "and should be treated as low-confidence."
        )
    else:
        stats.notes.append("No dated videos — weekday pattern unavailable.")

    if stats.undated_videos:
        stats.notes.append(
            f"{stats.undated_videos} video(s) have no upload date and were "
            "excluded from date-based analysis."
        )

    return stats


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------


def format_duration(seconds: Optional[float]) -> str:
    """Human duration for summaries, e.g. ``12m 34s`` / ``1h 02m 03s``."""
    if seconds is None:
        return UNKNOWN
    total = int(round(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def format_duration_table(seconds: Optional[int]) -> str:
    """Compact duration for tables, e.g. ``14:22`` / ``1:02:03``."""
    if seconds is None:
        return UNKNOWN
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def format_date(value: Optional[date]) -> str:
    return value.isoformat() if value is not None else UNKNOWN


def format_interval(days: Optional[float]) -> str:
    if days is None:
        return UNKNOWN
    if days < 1:
        return f"{days * 24:.1f} hours"
    return f"{days:.1f} days"


def escape_md(text: str) -> str:
    """Escape text for safe inclusion in Markdown tables."""
    return (
        str(text)
        .replace("\r", " ")
        .replace("\n", " ")
        .replace("|", "\\|")
        .strip()
    )


# ---------------------------------------------------------------------------
# Report generation (exactly two Markdown files)
# ---------------------------------------------------------------------------


def _status_counts(results: list[ChannelResult]) -> dict[str, int]:
    counts = {
        STATUS_OK: 0,
        STATUS_PARTIAL: 0,
        STATUS_ERROR: 0,
        STATUS_CANCELLED: 0,
        STATUS_SKIPPED: 0,
    }
    for result in results:
        counts[result.status] = counts.get(result.status, 0) + 1
    return counts


def _generated_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def write_channel_summaries(
    results: list[ChannelResult],
    output_dir: str | Path,
    source_name: str = "",
) -> Path:
    """Write ``channel_summaries.md`` and return its path."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "channel_summaries.md"

    counts = _status_counts(results)
    total_videos = sum(len(r.videos) for r in results)
    unknown_dates = sum(video.upload_date is None for result in results for video in result.videos)
    unknown_durations = sum(video.duration_seconds is None for result in results for video in result.videos)
    error_channels = sum(
        result.status == STATUS_ERROR or bool(result.error_code)
        for result in results
    )
    total_scan_errors = sum(
        result.error_count or int(result.status == STATUS_ERROR or bool(result.error_code))
        for result in results
    )
    lines: list[str] = []
    lines.append("# YouTube Channel Summaries")
    lines.append("")
    lines.append(f"- Generated: {_generated_stamp()}")
    lines.append("- Upload date source: Exact per-video metadata; relative-age approximations disabled")
    lines.append("- Upload date timezone: UTC")
    if source_name:
        lines.append(f"- Source file: {escape_md(source_name)}")
    lines.append(f"- Channels in list: {len(results)}")
    lines.append(f"- Channels scanned OK: {counts[STATUS_OK]}")
    lines.append(f"- Channels partial: {counts[STATUS_PARTIAL]}")
    lines.append(f"- Channels with errors: {error_channels}")
    lines.append(f"- Scan errors: {total_scan_errors}")
    if counts[STATUS_CANCELLED] or counts[STATUS_SKIPPED]:
        lines.append(
            f"- Channels not scanned (cancelled): "
            f"{counts[STATUS_CANCELLED] + counts[STATUS_SKIPPED]}"
        )
    lines.append(f"- Total videos collected: {total_videos:,}")
    lines.append(f"- Videos with Unknown upload date: {unknown_dates:,}")
    lines.append(f"- Videos with Unknown duration: {unknown_durations:,}")
    lines.append("")
    lines.append(
        "Analysis uses the newest 100 videos per channel, grouped as "
        "15 (weight 4), 30 (weight 3), 30 (weight 2), 25 (weight 1)."
    )
    lines.append("")

    lines.append("## Overview")
    lines.append("")
    lines.append(
        "| # | Channel | Category | Interest | Videos | Avg Duration (weighted) "
        "| Est. Publish Interval | Top Publish Days | Status |"
    )
    lines.append(
        "|---|---------|----------|----------|--------|-------------------------"
        "|----------------------|------------------|--------|"
    )
    for index, result in enumerate(results, start=1):
        stats = compute_weighted_stats(result.videos)
        top_days = ", ".join(stats.top_weekdays[:2]) if stats.top_weekdays else UNKNOWN
        lines.append(
            f"| {index} | {escape_md(result.entry.name)} "
            f"| {escape_md(result.entry.category)} "
            f"| {escape_md(result.entry.interest_rate)} "
            f"| {len(result.videos)} "
            f"| {format_duration(stats.weighted_avg_duration_seconds)} "
            f"| {format_interval(stats.weighted_avg_interval_days)} "
            f"| {escape_md(top_days)} "
            f"| {result.status} |"
        )
    lines.append("")

    lines.append("## Channel Details")
    lines.append("")
    for index, result in enumerate(results, start=1):
        stats = compute_weighted_stats(result.videos)
        display_name = result.channel_title or result.entry.name
        lines.append(f"### {index}. {display_name}")
        lines.append("")
        lines.append(f"- Channel URL: {result.entry.url}")
        lines.append(f"- Category: {result.entry.category}")
        lines.append(f"- Interest Rate: {result.entry.interest_rate}")
        lines.append(f"- Status: {result.status}")
        lines.append(f"- Scan errors: {result.error_count}")
        if result.error_code:
            lines.append(f"- Error code: {result.error_code}")
        if result.error_message:
            lines.append(f"- Error: {result.error_message}")
        lines.append(f"- Videos collected: {len(result.videos)}")
        if result.videos:
            lines.append(
                f"- Dated videos: {stats.dated_videos} "
                f"(undated: {stats.undated_videos})"
            )
            lines.append(
                f"- Videos with duration: {stats.videos_with_duration}"
            )
            lines.append(
                "- Weighted average duration: "
                f"{format_duration(stats.weighted_avg_duration_seconds)}"
            )
            lines.append(
                "- Estimated publish interval: "
                f"{format_interval(stats.weighted_avg_interval_days)}"
                + (
                    f" (median {format_interval(stats.median_interval_days)})"
                    if stats.median_interval_days is not None
                    else ""
                )
            )
            if stats.top_weekdays:
                top = ", ".join(
                    f"{day} ({stats.weekday_scores[day]:.0f})"
                    for day in stats.top_weekdays[:3]
                )
                lines.append(f"- Top publish days: {top}")
            else:
                lines.append(f"- Top publish days: {UNKNOWN}")
            groups = ", ".join(
                f"{stats.group_counts.get(w, 0)} video(s) ×{w}"
                for _, w in WEIGHT_GROUPS
            )
            lines.append(f"- Weight groups: {groups}")
        for note in result.notes:
            lines.append(f"- Note: {note}")
        for note in stats.notes:
            lines.append(f"- Note: {note}")
        lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def write_all_videos(
    results: list[ChannelResult],
    output_dir: str | Path,
) -> Path:
    """Write ``all_videos.md`` and return its path."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "all_videos.md"

    total_videos = sum(len(r.videos) for r in results)
    channels_with_videos = sum(1 for r in results if r.videos)
    unknown_dates = sum(video.upload_date is None for result in results for video in result.videos)
    unknown_durations = sum(video.duration_seconds is None for result in results for video in result.videos)
    lines: list[str] = []
    lines.append("# All Videos")
    lines.append("")
    lines.append(f"- Generated: {_generated_stamp()}")
    lines.append("- Upload date source: Exact per-video metadata; relative-age approximations disabled")
    lines.append("- Upload date timezone: UTC")
    lines.append(f"- Total videos: {total_videos:,} across {channels_with_videos} channel(s)")
    lines.append(f"- Videos with Unknown upload date: {unknown_dates:,}")
    lines.append(f"- Videos with Unknown duration: {unknown_durations:,}")
    lines.append(f"- Scan errors: {sum(result.error_count or int(result.status == STATUS_ERROR or bool(result.error_code)) for result in results)}")
    lines.append("")

    for result in results:
        display_name = result.channel_title or result.entry.name
        lines.append(f"## {display_name}")
        lines.append("")
        lines.append(f"Channel: {result.entry.url}")
        lines.append("")
        if not result.videos:
            code = f" ({result.error_code})" if result.error_code else ""
            lines.append(f"No videos collected{code}.")
            if result.error_message:
                lines.append("")
                lines.append(f"Error: {result.error_message}")
            lines.append("")
            continue
        lines.append("| # | Date | Duration | Title | Link |")
        lines.append("|---|------|----------|-------|------|")
        for number, video in enumerate(result.videos, start=1):
            lines.append(
                f"| {number} | {format_date(video.upload_date)} "
                f"| {format_duration_table(video.duration_seconds)} "
                f"| {escape_md(video.title)} "
                f"| {video.url} |"
            )
        lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")
    return path


__all__ = [
    "MAX_VIDEOS_PER_CHANNEL",
    "WEIGHT_GROUPS",
    "WEEKDAYS",
    "UNKNOWN",
    "STATUS_OK",
    "STATUS_PARTIAL",
    "STATUS_ERROR",
    "STATUS_CANCELLED",
    "STATUS_SKIPPED",
    "LEVEL_INFO",
    "LEVEL_SUCCESS",
    "LEVEL_WARNING",
    "LEVEL_ERROR",
    "LEVEL_DEBUG",
    "YTDLP_AVAILABLE",
    "ChannelEntry",
    "ParseStats",
    "VideoInfo",
    "ChannelResult",
    "WeightedStats",
    "parse_channels_file",
    "videos_tab_url",
    "detect_js_runtimes",
    "classify_error",
    "scan_channel",
    "scan_all_channels",
    "checkpoint_directory",
    "scan_checkpoint_path",
    "save_scan_checkpoint",
    "load_scan_checkpoint",
    "clear_scan_checkpoint",
    "load_previous_reports",
    "assign_weights",
    "compute_weighted_stats",
    "format_duration",
    "format_duration_table",
    "format_date",
    "format_interval",
    "escape_md",
    "write_channel_summaries",
    "write_all_videos",
]
