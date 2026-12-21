"""Standalone YouTube Data API v3 scanner. No yt-dlp import or invocation."""
from __future__ import annotations

import html
import json
import re
import statistics
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

API_ROOT = "https://youtube.googleapis.com/youtube/v3"
MAX_VIDEOS_PER_CHANNEL = 100
PAGE_SIZE = 50
STATUS_OK = "OK"
STATUS_PARTIAL = "PARTIAL"
STATUS_ERROR = "ERROR"
STATUS_CANCELLED = "CANCELLED"
STATUS_SKIPPED = "SKIPPED"
LEVEL_INFO = "info"
LEVEL_SUCCESS = "success"
LEVEL_WARNING = "warning"
LEVEL_ERROR = "error"
LogCallback = Callable[[str, str, str], None]
ProgressCallback = Callable[[int, int, str, int], None]


@dataclass
class ChannelEntry:
    name: str
    url: str
    category: str = "Unknown"
    interest_rate: str = "Unknown"
    handle: str = ""
    line_number: int = 0


@dataclass
class ParseStats:
    total_lines: int = 0
    channels_found: int = 0
    duplicates_skipped: int = 0
    non_channel_urls_skipped: int = 0
    unrecognized_lines: int = 0


@dataclass
class VideoInfo:
    video_id: str
    title: str
    url: str
    upload_date: Optional[date] = None
    duration_seconds: Optional[int] = None


@dataclass
class ChannelResult:
    entry: ChannelEntry
    videos: list[VideoInfo] = field(default_factory=list)
    status: str = STATUS_SKIPPED
    error_code: str = ""
    error_message: str = ""
    error_count: int = 0
    failed_video_ids: list[str] = field(default_factory=list)
    channel_title: str = ""
    notes: list[str] = field(default_factory=list)


@dataclass
class ScanResult:
    channels: list[ChannelResult]
    quota_units: int
    search_calls: int
    summary_path: Path
    videos_path: Path


_HEADER_RE = re.compile(r"^##\s+(.+?)\s*$")
_BOLD_RE = re.compile(r"^\s*(?:\d+[.)]\s*|[-*+]\s*)?\*\*(.+?)\*\*\s*[-–—:]\s*(https?://\S+)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_PLAIN_RE = re.compile(r"^\s*(?:\d+[.)]\s*|[-*+]\s*)(.+?)\s*[-–—]\s*(https?://\S+)")
_URL_RE = re.compile(r"https?://(?:www\.|m\.)?youtube\.com/\S+", re.I)
_INTEREST_RE = re.compile(r"Interest\s*Rate\s*:\s*(.+?)\s*$", re.I)
_PURPOSE_RE = re.compile(r"Purpose\s*:\s*(.+?)\s*$", re.I)


def _clean_url(value: str) -> str:
    return value.strip().strip("`'\"").rstrip(".,;)]")


def _handle(url: str) -> str:
    parts = [part for part in urlsplit(url).path.split("/") if part]
    if not parts:
        return ""
    if parts[0].startswith("@"):
        return parts[0]
    return parts[1] if len(parts) > 1 and parts[0].casefold() in {"channel", "c", "user"} else parts[-1]


def _channel_url(url: str) -> bool:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").casefold()
    path_parts = [part for part in parsed.path.split("/") if part]
    return (host == "youtube.com" or host.endswith(".youtube.com")) and bool(path_parts) and (
        path_parts[0].startswith("@") or (path_parts[0].casefold() in {"channel", "c", "user"} and len(path_parts) > 1)
    )


def parse_channels_file(path: str | Path) -> tuple[list[ChannelEntry], ParseStats]:
    """Read common Markdown channel lists; retain category and interest labels."""
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    stats = ParseStats(total_lines=len(lines))
    entries: list[ChannelEntry] = []
    seen: set[str] = set()
    category = "Unknown"
    last: Optional[ChannelEntry] = None
    for line_number, line in enumerate(lines, 1):
        header = _HEADER_RE.match(line)
        if header:
            category, last = header.group(1).strip(), None
            continue
        match = _INTEREST_RE.search(line)
        if match and last:
            last.interest_rate = match.group(1).strip()
            continue
        match = _PURPOSE_RE.search(line)
        if match and last:
            last.category = match.group(1).strip()
            continue
        parsed = _BOLD_RE.match(line)
        if parsed:
            name, url = parsed.group(1).strip(), _clean_url(parsed.group(2))
        else:
            parsed = _LINK_RE.search(line)
            if parsed:
                name, url = parsed.group(1).strip(), _clean_url(parsed.group(2))
            else:
                parsed = _PLAIN_RE.match(line)
                if parsed:
                    name, url = parsed.group(1).strip().strip("*").strip(), _clean_url(parsed.group(2))
                else:
                    parsed = _URL_RE.search(line)
                    if parsed:
                        url = _clean_url(parsed.group(0))
                        name = _handle(url) or url
                    else:
                        if line.strip() and not line.lstrip().startswith(("#", "**", "|")):
                            stats.unrecognized_lines += 1
                        continue
        if not _channel_url(url):
            stats.non_channel_urls_skipped += 1
            last = None
            continue
        normalized = urlsplit(url)
        key = (normalized.hostname or "").lower().removeprefix("www.") + normalized.path.rstrip("/").lower()
        for suffix in ("/videos", "/shorts", "/streams", "/playlists", "/community", "/about"):
            if key.endswith(suffix):
                key = key[:-len(suffix)]
                break
        if key in seen:
            stats.duplicates_skipped += 1
            last = None
            continue
        seen.add(key)
        last = ChannelEntry(name=name or _handle(url), url=url, category=category, handle=_handle(url), line_number=line_number)
        entries.append(last)
    stats.channels_found = len(entries)
    return entries, stats


def parse_iso_duration(value: str) -> Optional[int]:
    """Convert an ISO-8601 YouTube duration (PT1H2M3S) to whole seconds."""
    match = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?", value or "")
    if not match:
        return None
    days, hours, minutes, seconds = match.groups()
    return int(int(days or 0) * 86400 + int(hours or 0) * 3600 + int(minutes or 0) * 60 + float(seconds or 0))


def parse_published_at(value: str) -> Optional[date]:
    """Normalize YouTube's ISO 8601 snippet.publishedAt to a UTC calendar date."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).date()
    except ValueError:
        return None


class YouTubeAPIError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _api_error_code(reason: str, status: int) -> str:
    reason = reason.casefold()
    if reason in {"quotaexceeded", "dailylimitexceeded", "userratelimitexceeded"}:
        return "QUOTA_EXCEEDED"
    if reason in {"keyinvalid", "invalidkey"}:
        return "API_KEY_INVALID"
    if reason in {"accessnotconfigured", "servicedisabled"}:
        return "API_NOT_ENABLED"
    if reason in {"iprefererblocked", "refererblocked", "keyipaddressblocked"}:
        return "API_KEY_RESTRICTION"
    if reason in {"ratelimitexceeded", "backenderror"} or status == 429:
        return "API_RATE_LIMIT"
    if status >= 500:
        return "API_SERVER_ERROR"
    return "API_REQUEST_ERROR"


def _parse_api_error(payload: object, status: int) -> YouTubeAPIError:
    error = payload.get("error", {}) if isinstance(payload, dict) else {}
    message = str(error.get("message") or f"YouTube API returned HTTP {status}.")
    errors = error.get("errors", [])
    reason = str(errors[0].get("reason") or "") if isinstance(errors, list) and errors and isinstance(errors[0], dict) else ""
    if not reason:
        reason = str(error.get("status") or "")
    return YouTubeAPIError(_api_error_code(reason, status), message)


class YouTubeDataAPI:
    def __init__(self, api_key: str, *, cancel_event: Optional[threading.Event] = None) -> None:
        self.api_key = api_key.strip()
        self.cancel_event = cancel_event
        self.quota_units = 0
        self.search_calls = 0

    def _get(self, resource: str, params: dict, *, quota_cost: int = 1, search: bool = False) -> dict:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise InterruptedError("Cancelled by user.")
        query = dict(params)
        query["key"] = self.api_key
        request = Request(
            f"{API_ROOT}/{resource}?{urlencode(query)}",
            headers={"Accept": "application/json", "User-Agent": "YT-Analyzer-Data-API/1.0"},
            method="GET",
        )
        for attempt in range(4):
            # Failed/invalid requests can consume quota too; retries are counted as separate calls.
            self.quota_units += quota_cost
            self.search_calls += int(search)
            try:
                with urlopen(request, timeout=30) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                return payload if isinstance(payload, dict) else {}
            except HTTPError as exc:
                try:
                    payload = json.loads(exc.read().decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    payload = {}
                api_error = _parse_api_error(payload, exc.code)
                if self.api_key and self.api_key in api_error.message:
                    api_error.message = api_error.message.replace(self.api_key, "[redacted API key]")
                if api_error.code not in {"API_RATE_LIMIT", "API_SERVER_ERROR"} or attempt == 3:
                    raise api_error from None
                self._wait(attempt)
            except URLError as exc:
                if attempt == 3:
                    reason = str(getattr(exc, "reason", "Network connection failed."))
                    if self.api_key:
                        reason = reason.replace(self.api_key, "[redacted API key]")
                    raise YouTubeAPIError("NETWORK_ERROR", reason) from None
                self._wait(attempt)
        raise YouTubeAPIError("NETWORK_ERROR", "Network request failed after retries.")

    def _wait(self, attempt: int) -> None:
        delay = 2 ** attempt
        if self.cancel_event is not None:
            if self.cancel_event.wait(delay):
                raise InterruptedError("Cancelled by user.")
        else:
            time.sleep(delay)

    def _resolve_channel(self, entry: ChannelEntry, on_log: Optional[LogCallback]) -> dict:
        parts = [part for part in urlsplit(entry.url).path.split("/") if part]
        if not parts:
            raise YouTubeAPIError("UNSUPPORTED_CHANNEL_URL", "Channel URL has no recognizable channel identifier.")
        first = parts[0]
        if first.startswith("@"):
            params = {"forHandle": first, "part": "snippet,contentDetails"}
        elif first.casefold() == "channel" and len(parts) > 1:
            params = {"id": parts[1], "part": "snippet,contentDetails"}
        elif first.casefold() == "user" and len(parts) > 1:
            params = {"forUsername": parts[1], "part": "snippet,contentDetails"}
        elif first.casefold() == "c" and len(parts) > 1:
            if on_log:
                on_log(LEVEL_WARNING, "LEGACY_CHANNEL_URL", f"{entry.name}: legacy /c/ URL uses search.list (100 quota units).")
            response = self._get("search", {"part": "snippet", "type": "channel", "q": parts[1], "maxResults": 5}, quota_cost=100, search=True)
            candidates = [item for item in response.get("items", []) if isinstance(item, dict) and item.get("id", {}).get("channelId")]
            matches = [item for item in candidates if str(item.get("snippet", {}).get("title", "")).casefold() == entry.name.casefold()]
            if len(matches) != 1:
                raise YouTubeAPIError("AMBIGUOUS_LEGACY_CHANNEL_URL", "Could not uniquely match this /c/ URL. Replace it with an @handle or /channel/UC… URL.")
            params = {"id": matches[0]["id"]["channelId"], "part": "snippet,contentDetails"}
        else:
            raise YouTubeAPIError("UNSUPPORTED_CHANNEL_URL", "Use @handle, /channel/UC…, /user/, or an unambiguous legacy /c/ URL.")
        payload = self._get("channels", params)
        items = payload.get("items", [])
        if not items:
            raise YouTubeAPIError("CHANNEL_NOT_FOUND", "The API did not return a public channel for this URL.")
        channel = items[0]
        if not channel.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads"):
            raise YouTubeAPIError("UPLOADS_PLAYLIST_MISSING", "The API did not return the channel's uploads playlist.")
        return channel

    def scan_channel(self, entry: ChannelEntry, *, max_videos: int = MAX_VIDEOS_PER_CHANNEL, on_log: Optional[LogCallback] = None) -> ChannelResult:
        result = ChannelResult(entry=entry)
        limit = max(1, min(MAX_VIDEOS_PER_CHANNEL, int(max_videos)))
        if not self.api_key:
            result.status, result.error_code, result.error_message, result.error_count = STATUS_ERROR, "API_KEY_MISSING", "Enter a YouTube Data API key before scanning.", 1
            return result
        try:
            if self.cancel_event is not None and self.cancel_event.is_set():
                raise InterruptedError("Cancelled by user.")
            channel = self._resolve_channel(entry, on_log)
            result.channel_title = str(channel.get("snippet", {}).get("title") or entry.name)
            playlist_id = channel["contentDetails"]["relatedPlaylists"]["uploads"]
            playlist_rows: list[tuple[str, str]] = []
            seen: set[str] = set()
            page_token = ""
            while len(playlist_rows) < limit:
                if self.cancel_event is not None and self.cancel_event.is_set():
                    raise InterruptedError("Cancelled while reading uploads playlist.")
                params = {"part": "snippet,contentDetails", "playlistId": playlist_id, "maxResults": min(PAGE_SIZE, limit - len(playlist_rows))}
                if page_token:
                    params["pageToken"] = page_token
                page = self._get("playlistItems", params)
                for item in page.get("items", []):
                    snippet = item.get("snippet", {}) if isinstance(item, dict) else {}
                    video_id = str(snippet.get("resourceId", {}).get("videoId") or "")
                    if video_id and video_id not in seen:
                        seen.add(video_id)
                        playlist_rows.append((video_id, str(snippet.get("title") or "Unknown title")))
                        if len(playlist_rows) == limit:
                            break
                page_token = str(page.get("nextPageToken") or "")
                if not page_token:
                    break
            if not playlist_rows:
                result.status, result.error_code, result.error_message, result.error_count = STATUS_ERROR, "NO_PUBLIC_VIDEOS", "No public uploads were returned for this channel.", 1
                return result
            details: dict[str, dict] = {}
            ids = [video_id for video_id, _ in playlist_rows]
            for offset in range(0, len(ids), PAGE_SIZE):
                if self.cancel_event is not None and self.cancel_event.is_set():
                    raise InterruptedError("Cancelled while retrieving video metadata.")
                response = self._get("videos", {"part": "snippet,contentDetails", "id": ",".join(ids[offset:offset + PAGE_SIZE])})
                for item in response.get("items", []):
                    if isinstance(item, dict) and item.get("id"):
                        details[str(item["id"])] = item
            result.videos = self._videos_from_api(playlist_rows, details)
            dated = [video for video in result.videos if video.upload_date is not None]
            unknown = [video for video in result.videos if video.upload_date is None]
            dated.sort(key=lambda video: video.upload_date, reverse=True)
            result.videos = dated + unknown
            result.failed_video_ids = [video.video_id for video in unknown]
            if unknown:
                result.status = STATUS_PARTIAL
                result.error_code = "VIDEO_METADATA_MISSING"
                result.error_message = f"The API did not return publishedAt metadata for {len(unknown)} video(s)."
                result.error_count = len(unknown)
            else:
                result.status = STATUS_OK
            if on_log:
                level = LEVEL_SUCCESS if result.status == STATUS_OK else LEVEL_WARNING
                on_log(level, "CHANNEL_API_COMPLETE", f"{entry.name}: {len(result.videos)} video(s), {len(dated)} with publishedAt dates.")
            return result
        except InterruptedError:
            result.status = STATUS_CANCELLED
            result.error_message = "Scan cancelled by user."
            return result
        except YouTubeAPIError as exc:
            result.status = STATUS_ERROR
            result.error_code, result.error_message, result.error_count = exc.code, exc.message, 1
            return result
        except (KeyError, TypeError, ValueError) as exc:
            result.status = STATUS_ERROR
            result.error_code, result.error_message, result.error_count = "API_RESPONSE_INVALID", f"Unexpected API response: {exc}", 1
            return result

    @staticmethod
    def _videos_from_api(rows: list[tuple[str, str]], details: dict[str, dict]) -> list[VideoInfo]:
        videos = []
        for video_id, playlist_title in rows:
            resource = details.get(video_id, {})
            snippet = resource.get("snippet", {})
            content = resource.get("contentDetails", {})
            videos.append(VideoInfo(
                video_id=video_id,
                title=str(snippet.get("title") or playlist_title),
                url=f"https://www.youtube.com/watch?v={video_id}",
                upload_date=parse_published_at(str(snippet.get("publishedAt") or "")),
                duration_seconds=parse_iso_duration(str(content.get("duration") or "")),
            ))
        return videos


def scan_all_channels(entries: list[ChannelEntry], api_key: str, *, cancel_event: Optional[threading.Event] = None, on_log: Optional[LogCallback] = None, on_progress: Optional[ProgressCallback] = None, on_result: Optional[Callable[[int, ChannelResult], None]] = None) -> tuple[list[ChannelResult], int, int]:
    client = YouTubeDataAPI(api_key, cancel_event=cancel_event)
    results: list[ChannelResult] = []
    stop_code = ""
    total = len(entries)
    for index, entry in enumerate(entries, 1):
        if cancel_event is not None and cancel_event.is_set():
            result = ChannelResult(entry=entry, status=STATUS_SKIPPED, error_message="Not scanned (cancelled).")
        elif stop_code:
            result = ChannelResult(entry=entry, status=STATUS_SKIPPED, error_message=f"Not scanned because {stop_code} needs attention.")
        else:
            if on_log:
                on_log(LEVEL_INFO, "CHANNEL_START", f"Channel {index}/{total}: {entry.name}")
            result = client.scan_channel(entry, on_log=on_log)
            if result.error_code in {"QUOTA_EXCEEDED", "API_KEY_INVALID", "API_NOT_ENABLED", "API_KEY_RESTRICTION"}:
                stop_code = result.error_code
                if on_log:
                    on_log(LEVEL_ERROR, stop_code, f"Stopping further API requests; check the key, API setup, or quota.")
        results.append(result)
        if on_result:
            on_result(index, result)
        if on_progress:
            on_progress(index, total, entry.name, sum(len(item.videos) for item in results))
    return results, client.quota_units, client.search_calls


def _md(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def _format_duration(seconds: Optional[int]) -> str:
    if seconds is None:
        return "Unknown"
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _interval(videos: list[VideoInfo]) -> str:
    dates = sorted((video.upload_date for video in videos if video.upload_date), reverse=True)
    gaps = [(dates[index] - dates[index + 1]).days for index in range(len(dates) - 1)]
    if not gaps:
        return "Insufficient dates"
    return f"{statistics.mean(gaps):.1f} days (mean of {len(gaps)} gaps)"


def write_reports(results: list[ChannelResult], output_dir: str | Path, source_name: str) -> tuple[Path, Path]:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    summary_path, videos_path = out / "channel_summaries.md", out / "all_videos.md"
    total_videos = sum(len(result.videos) for result in results)
    unknown_dates = sum(video.upload_date is None for result in results for video in result.videos)
    counts = {status: sum(result.status == status for result in results) for status in (STATUS_OK, STATUS_PARTIAL, STATUS_ERROR, STATUS_CANCELLED, STATUS_SKIPPED)}
    header = [
        "# YouTube Channel Summaries", "", f"- Generated: {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S UTC}",
        "- Date source: YouTube Data API v3 `snippet.publishedAt` (public publication timestamp)",
        "- Date display: UTC calendar day", f"- Markdown source: {_md(source_name)}",
        f"- Channels: {len(results)} · OK: {counts[STATUS_OK]} · Partial: {counts[STATUS_PARTIAL]} · Errors: {counts[STATUS_ERROR]} · Skipped/cancelled: {counts[STATUS_SKIPPED] + counts[STATUS_CANCELLED]}",
        f"- Videos: {total_videos} · Unknown publication dates: {unknown_dates}", "",
        "| # | Channel | Category | Interest | Videos | Dates | Average gap | Status |",
        "|---:|---|---|---|---:|---:|---|---|",
    ]
    for index, result in enumerate(results, 1):
        dated = sum(video.upload_date is not None for video in result.videos)
        header.append(f"| {index} | {_md(result.channel_title or result.entry.name)} | {_md(result.entry.category)} | {_md(result.entry.interest_rate)} | {len(result.videos)} | {dated}/{len(result.videos)} | {_interval(result.videos)} | {result.status} |")
    header.extend(["", "## Channel details", ""])
    for index, result in enumerate(results, 1):
        header.extend([f"### {index}. {_md(result.channel_title or result.entry.name)}", "", f"- URL: {result.entry.url}", f"- Status: {result.status}", f"- API errors: {result.error_count}"])
        if result.error_code:
            header.append(f"- Error code: `{result.error_code}`")
        if result.error_message:
            header.append(f"- Error: {_md(result.error_message)}")
        header.append("")
    summary_path.write_text("\n".join(header), encoding="utf-8")

    video_lines = [
        "# All Videos", "", f"- Generated: {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S UTC}",
        "- Date source: YouTube Data API v3 `snippet.publishedAt` (public publication timestamp)",
        "- Date display: UTC calendar day", f"- Videos: {total_videos} · Unknown publication dates: {unknown_dates}", "",
    ]
    for result in results:
        video_lines.extend([f"## {_md(result.channel_title or result.entry.name)}", "", f"Channel: {result.entry.url}", "", "| # | Published (UTC) | Duration | Video |", "|---:|---|---:|---|"])
        if not result.videos:
            video_lines.append("| — | — | — | No videos returned |")
        for index, video in enumerate(result.videos, 1):
            date_text = video.upload_date.isoformat() if video.upload_date else "Unknown"
            title = _md(video.title)
            video_lines.append(f"| {index} | {date_text} | {_format_duration(video.duration_seconds)} | [{title}]({video.url}) |")
        video_lines.append("")
    videos_path.write_text("\n".join(video_lines), encoding="utf-8")
    return summary_path, videos_path
