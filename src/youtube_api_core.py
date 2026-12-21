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
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

API_ROOT = "https://youtube.googleapis.com/youtube/v3"
BASE_CANDIDATE_VIDEOS = 100
MAX_CANDIDATE_VIDEOS = 180
EXCLUDE_BELOW_SECONDS = 65
LOW_DURATION_WEIGHT_BELOW_SECONDS = 150
SHORT_SHARE_CUTOFF_SECONDS = 180
LOW_DURATION_MULTIPLIER = 0.5
SHORT_TAG_DURATION_MAX_SECONDS = 180
RECENT_MEDIAN_WINDOW = 20
RECENT_MEDIAN_MINIMUM = 15
SHORT_TAG_RE = re.compile(r"(?<![\w])#shorts?(?![\w])", re.IGNORECASE)
MIN_REQUEST_INTERVAL_SECONDS = 0.5
PAGE_SIZE = 50
WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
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
    analysis_weight: float = 1.0
    is_live: Optional[bool] = None
    has_short_marker: Optional[bool] = None


@dataclass
class ChannelResult:
    entry: ChannelEntry
    videos: list[VideoInfo] = field(default_factory=list)
    channel_id: str = ""
    candidate_count: int = 0
    candidate_limit: int = BASE_CANDIDATE_VIDEOS
    excluded_under_65: int = 0
    excluded_live: int = 0
    excluded_tagged_shorts: int = 0
    unclassified_candidates: int = 0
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


def _report_duration_seconds(value: str) -> Optional[int]:
    value = value.strip()
    if not value or value.casefold() == "unknown":
        return None
    try:
        parts = [int(part) for part in value.split(":")]
    except ValueError:
        return None
    if len(parts) == 2 and parts[0] < 60:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return None


def _channel_match_key(url: str) -> str:
    parsed = urlsplit(url.strip())
    host = (parsed.hostname or "").casefold().removeprefix("www.")
    path = parsed.path.rstrip("/").casefold()
    for suffix in ("/videos", "/shorts", "/streams", "/playlists", "/community", "/about"):
        if path.endswith(suffix):
            path = path[:-len(suffix)]
            break
    return f"{host}{path}"


def load_cached_videos(report_path: str | Path, entries: list[ChannelEntry]) -> dict[str, list[VideoInfo]]:
    """Import exact date+duration rows from a matching Data API report pair.

    Trust either a Data API `snippet.publishedAt` report or the legacy app's
    exact-per-video-metadata marker in both reports. Relative-age and
    incomplete rows are ignored. Results use the normalized channel URL.
    """
    videos_path = Path(report_path)
    summary_path = videos_path.parent / "channel_summaries.md"
    if videos_path.name.casefold() != "all_videos.md" or not videos_path.is_file() or not summary_path.is_file():
        return {}
    source_marker = "YouTube Data API v3 `snippet.publishedAt`"
    videos_text = videos_path.read_text(encoding="utf-8-sig")
    summary_text = summary_path.read_text(encoding="utf-8-sig")
    exact_marker = "Upload date source: Exact per-video metadata"
    trusted_source = source_marker in videos_text or (exact_marker in videos_text and exact_marker in summary_text)
    if not trusted_source:
        return {}

    entry_keys = {_channel_match_key(entry.url): entry for entry in entries}
    imported: dict[str, list[VideoInfo]] = {}
    text = videos_text
    sections = re.finditer(r"^## (.+?)\s*$([\s\S]*?)(?=^## |\Z)", text, re.MULTILINE)
    for section in sections:
        block = section.group(2)
        channel = re.search(r"^Channel:\s*(https?://\S+)\s*$", block, re.MULTILINE)
        if not channel:
            continue
        key = _channel_match_key(channel.group(1))
        if key not in entry_keys:
            continue
        rows = imported.setdefault(key, [])
        for line in block.splitlines():
            if not line.startswith("|"):
                continue
            columns = [part.strip() for part in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
            if len(columns) < 4 or not columns[0].isdigit():
                continue
            raw_date, raw_duration = columns[1:3]
            date_value = None
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_date):
                date_value = parse_published_at(raw_date + "T00:00:00Z")
            duration = _report_duration_seconds(raw_duration)
            if len(columns) >= 5:
                title = columns[3]
                video_url = columns[4]
                title = title.replace(r"\|", "|").replace(r"\[", "[").replace(r"\]", "]").replace(r"\\", "\\")
            else:
                link = re.search(r"\[(.*)\]\((https?://[^)\s]+)\)", columns[3])
                if not link:
                    continue
                title = link.group(1).replace(r"\|", "|").replace(r"\[", "[").replace(r"\]", "]").replace(r"\\", "\\")
                video_url = link.group(2)
            if date_value is None or duration is None or not video_url.startswith(("http://", "https://")):
                continue
            parsed_video_url = urlsplit(video_url)
            video_id = parse_qs(parsed_video_url.query).get("v", [""])[0]
            if not video_id and (parsed_video_url.hostname or "").casefold().endswith("youtu.be"):
                video_id = parsed_video_url.path.strip("/").split("/", 1)[0]
            if not video_id:
                continue
            rows.append(VideoInfo(video_id, title, video_url, date_value, duration))
    return {key: videos for key, videos in imported.items() if videos}


def _is_live_or_replay(resource: dict) -> Optional[bool]:
    """Detect live broadcasts/replays via YouTube's live metadata, not title guesses."""
    if not isinstance(resource, dict):
        return None
    snippet = resource.get("snippet", {})
    broadcast = snippet.get("liveBroadcastContent") if isinstance(snippet, dict) else None
    if resource.get("liveStreamingDetails") or str(broadcast or "").casefold() in {"live", "upcoming"}:
        return True
    return False if broadcast is not None else None


def _has_short_tag(resource: dict, fallback_title: str = "") -> Optional[bool]:
    snippet = resource.get("snippet", {}) if isinstance(resource, dict) else {}
    if not isinstance(snippet, dict):
        return None
    title = snippet.get("title") or fallback_title
    description = snippet.get("description")
    if SHORT_TAG_RE.search(str(title)) or (description is not None and SHORT_TAG_RE.search(str(description))):
        return True
    return False if description is not None else None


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
        self._last_request_at = 0.0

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
            if self.cancel_event is not None and self.cancel_event.is_set():
                raise InterruptedError("Cancelled by user.")
            elapsed = time.monotonic() - self._last_request_at
            delay = MIN_REQUEST_INTERVAL_SECONDS - elapsed
            if delay > 0:
                if self.cancel_event is not None:
                    if self.cancel_event.wait(delay):
                        raise InterruptedError("Cancelled by user.")
                else:
                    time.sleep(delay)
            # Failed/invalid requests can consume quota too; retries are counted as separate calls.
            self.quota_units += quota_cost
            self.search_calls += int(search)
            self._last_request_at = time.monotonic()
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
                raise YouTubeAPIError("AMBIGUOUS_LEGACY_CHANNEL_URL", f"Legacy /c/{parts[1]} URL for {entry.name} did not uniquely resolve through YouTube search. No channel ID was assumed; replace it with the verified @handle or /channel/UC… URL.")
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

    @staticmethod
    def _candidate_limit(under_180_share: float) -> int:
        """Return the adaptive candidate window using the first 100 durations."""
        if under_180_share < 0.30:
            return 100
        if under_180_share < 0.40:
            return 120
        if under_180_share < 0.50:
            return 140
        if under_180_share < 0.60:
            return 150
        if under_180_share < 0.70:
            return 160
        if under_180_share < 0.80:
            return 170
        return MAX_CANDIDATE_VIDEOS

    @staticmethod
    def _recency_weight(index: int) -> float:
        if index < 15:
            return 4.0
        if index < 45:
            return 3.0
        if index < 75:
            return 2.0
        return 1.0

    def scan_channel(self, entry: ChannelEntry, *, on_log: Optional[LogCallback] = None, cached_videos: Optional[list[VideoInfo]] = None) -> ChannelResult:
        result = ChannelResult(entry=entry)
        if not self.api_key:
            result.status, result.error_code, result.error_message, result.error_count = STATUS_ERROR, "API_KEY_MISSING", "Enter a YouTube Data API key before scanning.", 1
            return result
        try:
            if self.cancel_event is not None and self.cancel_event.is_set():
                raise InterruptedError("Cancelled by user.")
            channel = self._resolve_channel(entry, on_log)
            result.channel_id = str(channel.get("id") or "")
            result.channel_title = str(channel.get("snippet", {}).get("title") or entry.name)
            playlist_id = channel["contentDetails"]["relatedPlaylists"]["uploads"]

            rows: list[tuple[str, str]] = []
            seen: set[str] = set()
            page_token = ""
            playlist_exhausted = False
            details: dict[str, dict] = {}
            cached_by_id = {video.video_id: video for video in (cached_videos or [])}
            requested_ids: set[str] = set()

            def extend_candidates(target: int) -> None:
                nonlocal page_token, playlist_exhausted
                while len(rows) < target and not playlist_exhausted:
                    if self.cancel_event is not None and self.cancel_event.is_set():
                        raise InterruptedError("Cancelled while reading uploads playlist.")
                    params = {
                        "part": "snippet,contentDetails",
                        "playlistId": playlist_id,
                        "maxResults": min(PAGE_SIZE, target - len(rows)),
                    }
                    if page_token:
                        params["pageToken"] = page_token
                    page = self._get("playlistItems", params)
                    for item in page.get("items", []):
                        snippet = item.get("snippet", {}) if isinstance(item, dict) else {}
                        video_id = str(snippet.get("resourceId", {}).get("videoId") or "")
                        if video_id and video_id not in seen:
                            seen.add(video_id)
                            rows.append((video_id, str(snippet.get("title") or "Unknown title")))
                            if len(rows) >= target:
                                break
                    page_token = str(page.get("nextPageToken") or "")
                    if not page_token:
                        playlist_exhausted = True

            def fetch_new_details() -> None:
                while True:
                    pending = [
                        video_id for video_id, _ in rows
                        if video_id not in details and video_id not in requested_ids
                    ]
                    if not pending:
                        return
                    if self.cancel_event is not None and self.cancel_event.is_set():
                        raise InterruptedError("Cancelled while retrieving video metadata.")
                    batch = pending[:PAGE_SIZE]
                    requested_ids.update(batch)
                    response = self._get("videos", {"part": "snippet,contentDetails,liveStreamingDetails", "id": ",".join(batch)})
                    for item in response.get("items", []):
                        if isinstance(item, dict) and item.get("id"):
                            details[str(item["id"])] = item

            # First inspect up to 100 newest candidates, then adapt the total window
            # from the observed share of videos shorter than 180 seconds.
            extend_candidates(BASE_CANDIDATE_VIDEOS)
            if not rows:
                result.status, result.error_code, result.error_message, result.error_count = STATUS_ERROR, "NO_PUBLIC_VIDEOS", "No public uploads were returned for this channel.", 1
                return result
            fetch_new_details()
            def duration_for(video_id: str) -> Optional[int]:
                cached = cached_by_id.get(video_id)
                if cached is not None:
                    return cached.duration_seconds
                return parse_iso_duration(str(details.get(video_id, {}).get("contentDetails", {}).get("duration") or ""))

            initial_durations = [duration_for(video_id) for video_id, _ in rows[:BASE_CANDIDATE_VIDEOS]]
            known_initial = [value for value in initial_durations if value is not None]
            under_180 = sum(value < SHORT_SHARE_CUTOFF_SECONDS for value in known_initial)
            under_180_share = under_180 / len(known_initial) if known_initial else 0.0
            unknown_initial = len(initial_durations) - len(known_initial)
            conservative_share = (under_180 + unknown_initial) / len(initial_durations) if initial_durations else 0.0
            result.candidate_limit = self._candidate_limit(max(under_180_share, conservative_share))

            def is_eligible_candidate(video_id: str, playlist_title: str) -> bool:
                duration = duration_for(video_id)
                resource = details.get(video_id)
                if duration is None or duration < EXCLUDE_BELOW_SECONDS or resource is None:
                    return False
                live = _is_live_or_replay(resource)
                if live is None or live:
                    return False
                tagged = _has_short_tag(resource, playlist_title)
                if duration <= SHORT_TAG_DURATION_MAX_SECONDS and tagged is not False:
                    return False
                return True

            def eligible_count() -> int:
                return sum(is_eligible_candidate(video_id, title) for video_id, title in rows)

            # Request more recent candidates only as needed to reach 100 qualifying
            # non-live videos, never exceeding the duration-share-based cap.
            while len(rows) < result.candidate_limit and eligible_count() < BASE_CANDIDATE_VIDEOS and not playlist_exhausted:
                extend_candidates(min(result.candidate_limit, len(rows) + 20))
                fetch_new_details()

            all_candidate_videos = self._videos_from_api(rows, details, cached_by_id)
            result.candidate_count = len(all_candidate_videos)
            excluded = [video for video in all_candidate_videos if video.duration_seconds is not None and video.duration_seconds < EXCLUDE_BELOW_SECONDS]
            unknown_duration = [video for video in all_candidate_videos if video.duration_seconds is None]
            excluded_live = [video for video in all_candidate_videos if video.is_live is True]
            excluded_tagged_shorts = [
                video for video in all_candidate_videos
                if video.duration_seconds is not None
                and EXCLUDE_BELOW_SECONDS <= video.duration_seconds <= SHORT_TAG_DURATION_MAX_SECONDS
                and video.has_short_marker is True
                and video.is_live is False
            ]
            unknown_classification = [
                video for video in all_candidate_videos
                if video.duration_seconds is not None
                and video.duration_seconds >= EXCLUDE_BELOW_SECONDS
                and (video.is_live is None or (video.duration_seconds <= SHORT_TAG_DURATION_MAX_SECONDS and video.has_short_marker is None))
            ]
            eligible = [
                video for video in all_candidate_videos
                if video.duration_seconds is not None
                and video.duration_seconds >= EXCLUDE_BELOW_SECONDS
                and video.is_live is False
                and (video.duration_seconds > SHORT_TAG_DURATION_MAX_SECONDS or video.has_short_marker is False)
            ]
            # Use exact UTC publication dates both to select the newest eligible
            # 100 and to assign recency weights; undated rows fall into the oldest band.
            eligible.sort(key=lambda video: (video.upload_date is None, -(video.upload_date.toordinal() if video.upload_date else 0)))
            eligible = eligible[:BASE_CANDIDATE_VIDEOS]
            for index, video in enumerate(eligible):
                recency = self._recency_weight(index)
                length = LOW_DURATION_MULTIPLIER if video.duration_seconds < LOW_DURATION_WEIGHT_BELOW_SECONDS else 1.0
                video.analysis_weight = recency * length
            result.videos = eligible
            result.excluded_under_65 = len(excluded) + len(unknown_duration)
            result.excluded_live = len(excluded_live)
            result.excluded_tagged_shorts = len(excluded_tagged_shorts)
            result.unclassified_candidates = len(unknown_classification)
            result.failed_video_ids = [video.video_id for video in eligible if video.upload_date is None]

            if unknown_duration:
                result.status = STATUS_PARTIAL
                result.error_code = "VIDEO_DURATION_MISSING"
                result.error_message = f"Duration metadata was missing for {len(unknown_duration)} candidate(s); those items could not be classified against the 65-second threshold."
                result.error_count = len(unknown_duration)
            elif unknown_classification:
                result.status = STATUS_PARTIAL
                result.error_code = "VIDEO_CLASSIFICATION_MISSING"
                result.error_message = f"Live/Shorts classification fields were missing for {len(unknown_classification)} candidate(s); they were excluded rather than assumed to be long-form."
                result.error_count = len(unknown_classification)
            elif result.failed_video_ids:
                result.status = STATUS_PARTIAL
                result.error_code = "VIDEO_METADATA_MISSING"
                result.error_message = f"Exact publishedAt dates were missing for {len(result.failed_video_ids)} eligible video(s)."
                result.error_count = len(result.failed_video_ids)
            elif len(eligible) < BASE_CANDIDATE_VIDEOS:
                result.status = STATUS_PARTIAL
                result.error_code = "ELIGIBLE_SAMPLE_BELOW_TARGET"
                if playlist_exhausted:
                    result.error_message = f"The public uploads list ended after {len(result.videos)} eligible video(s); the 100-video target was not met."
                else:
                    result.error_message = f"Only {len(result.videos)} eligible video(s) were found within the {result.candidate_limit}-candidate limit."
                result.error_count = 1
            else:
                result.status = STATUS_OK

            if on_log:
                level = LEVEL_SUCCESS if result.status == STATUS_OK else LEVEL_WARNING
                on_log(
                    level,
                    "CHANNEL_API_COMPLETE",
                    f"{entry.name}: checked {result.candidate_count}/{result.candidate_limit} candidates; "
                    f"reused exact date+duration metadata for {sum(video_id in cached_by_id for video_id, _ in rows)} row(s); "
                    f"excluded {result.excluded_under_65} under-65s/unknown-duration item(s), "
                    f"{result.excluded_live} live/replay item(s), and {result.excluded_tagged_shorts} <=180s #short(s) item(s); "
                    f"unclassified={result.unclassified_candidates}; analyzed {len(eligible)} eligible video(s); {len(eligible) - len(result.failed_video_ids)} exact dates; "
                    f"known under-180s share in initial sample={under_180_share:.0%}; "
                    f"unknown durations treated conservatively as under-180s for the cap ({unknown_initial}).",
                )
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
    def _videos_from_api(rows: list[tuple[str, str]], details: dict[str, dict], cached: Optional[dict[str, VideoInfo]] = None) -> list[VideoInfo]:
        videos = []
        cached = cached or {}
        for video_id, playlist_title in rows:
            if video_id in cached:
                prior = cached[video_id]
                resource = details.get(video_id)
                live = _is_live_or_replay(resource) if resource is not None else None
                tagged = _has_short_tag(resource, playlist_title) if resource is not None else None
                videos.append(VideoInfo(prior.video_id, prior.title or playlist_title, prior.url, prior.upload_date, prior.duration_seconds, prior.analysis_weight, live, tagged))
                continue
            resource = details.get(video_id, {})
            snippet = resource.get("snippet", {})
            content = resource.get("contentDetails", {})
            videos.append(VideoInfo(
                video_id=video_id,
                title=str(snippet.get("title") or playlist_title),
                url=f"https://www.youtube.com/watch?v={video_id}",
                upload_date=parse_published_at(str(snippet.get("publishedAt") or "")),
                duration_seconds=parse_iso_duration(str(content.get("duration") or "")),
                is_live=_is_live_or_replay(resource),
                has_short_marker=_has_short_tag(resource, playlist_title),
            ))
        return videos


def scan_all_channels(entries: list[ChannelEntry], api_key: str, *, cancel_event: Optional[threading.Event] = None, on_log: Optional[LogCallback] = None, on_progress: Optional[ProgressCallback] = None, on_result: Optional[Callable[[int, ChannelResult], None]] = None, cached_videos: Optional[dict[str, list[VideoInfo]]] = None) -> tuple[list[ChannelResult], int, int]:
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
            seed = (cached_videos or {}).get(_channel_match_key(entry.url), [])
            result = client.scan_channel(entry, on_log=on_log, cached_videos=seed)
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


def _format_duration(seconds: Optional[float]) -> str:
    if seconds is None:
        return "Unknown"
    whole = max(0, int(round(seconds)))
    hours, rem = divmod(whole, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _weighted_mean(values: list[tuple[float, float]]) -> Optional[float]:
    valid = [(value, weight) for value, weight in values if weight > 0]
    total_weight = sum(weight for _, weight in valid)
    return sum(value * weight for value, weight in valid) / total_weight if total_weight else None


def _weighted_quantile(values: list[tuple[float, float]], quantile: float) -> Optional[float]:
    valid = sorted((value, weight) for value, weight in values if weight > 0)
    total_weight = sum(weight for _, weight in valid)
    if not valid or total_weight <= 0:
        return None
    target = min(1.0, max(0.0, quantile)) * total_weight
    cumulative = 0.0
    for value, weight in valid:
        cumulative += weight
        if cumulative >= target:
            return value
    return valid[-1][0]


def _gap_data(videos: list[VideoInfo]) -> tuple[list[tuple[float, float]], Optional[float], Optional[float], Optional[float]]:
    dated = sorted((video for video in videos if video.upload_date is not None), key=lambda video: video.upload_date)
    gaps: list[tuple[float, float]] = []
    for previous, current in zip(dated, dated[1:]):
        gap = float((current.upload_date - previous.upload_date).days)
        weight = (previous.analysis_weight + current.analysis_weight) / 2.0
        gaps.append((gap, weight))
    return gaps, _weighted_mean(gaps), _weighted_quantile(gaps, 0.25), _weighted_quantile(gaps, 0.75)


def _cadence_label(weighted_gap_days: Optional[float]) -> str:
    if weighted_gap_days is None:
        return "Insufficient dated uploads"
    if weighted_gap_days <= 0:
        return "Multiple uploads on some UTC days"
    per_week = 7.0 / weighted_gap_days
    per_month = 30.44 / weighted_gap_days
    def number(value: float) -> str:
        return str(int(round(value))) if abs(value - round(value)) < 0.08 else f"{value:.1f}"
    if 6.0 <= weighted_gap_days <= 8.5:
        phrase = "About once a week"
    elif 12.0 <= weighted_gap_days <= 16.0:
        phrase = "About once every two weeks"
    elif 26.0 <= weighted_gap_days <= 35.0:
        phrase = "About once a month"
    elif 3.0 <= weighted_gap_days <= 4.5:
        phrase = f"About {number(per_week)} videos/week"
    elif 8.0 <= weighted_gap_days < 12.0:
        phrase = f"About {number(per_month)} videos/month"
    elif per_week > 1.0:
        phrase = f"About {number(per_week)} videos/week"
    elif per_month >= 1.0:
        phrase = f"About {number(per_month)} videos/month"
    else:
        phrase = f"About every {weighted_gap_days:.0f} days"
    return f"{phrase} (weighted mean gap {weighted_gap_days:.1f} days)"


def _top_weekdays(videos: list[VideoInfo]) -> str:
    scores = [0.0] * 7
    for video in videos:
        if video.upload_date is not None:
            scores[video.upload_date.weekday()] += video.analysis_weight
    total = sum(scores)
    if total <= 0:
        return "Insufficient dated uploads"
    ranked = sorted(range(7), key=lambda day: (-scores[day], day))[:2]
    return "; ".join(f"{WEEKDAY_NAMES[day][:3]} {scores[day] / total:.0%}" for day in ranked if scores[day] > 0)


def _weighted_duration(videos: list[VideoInfo]) -> Optional[float]:
    return _weighted_mean([
        (float(video.duration_seconds), video.analysis_weight)
        for video in videos if video.duration_seconds is not None
    ])


def _recent_videos(videos: list[VideoInfo]) -> list[VideoInfo]:
    dated = sorted((v for v in videos if v.upload_date is not None), key=lambda v: v.upload_date, reverse=True)
    return dated[:RECENT_MEDIAN_WINDOW]


def _recent_median_duration(videos: list[VideoInfo]) -> Optional[float]:
    durations = [float(v.duration_seconds) for v in _recent_videos(videos) if v.duration_seconds is not None]
    return float(statistics.median(durations)) if len(durations) >= RECENT_MEDIAN_MINIMUM else None


def _recent_median_gap(videos: list[VideoInfo]) -> Optional[float]:
    recent = sorted(_recent_videos(videos), key=lambda v: v.upload_date)
    gaps = [(current.upload_date - previous.upload_date).days for previous, current in zip(recent, recent[1:])]
    return float(statistics.median(gaps)) if len(gaps) >= RECENT_MEDIAN_MINIMUM - 1 else None


def _format_gap_summary(videos: list[VideoInfo]) -> str:
    gaps, mean_gap, q1, q3 = _gap_data(videos)
    median_gap = _recent_median_gap(videos)
    if mean_gap is None:
        return "Insufficient dated uploads"
    middle = f"; middle 50% {q1:g}–{q3:g}d" if q1 is not None and q3 is not None else ""
    median_text = f"; recent median ({min(len(_recent_videos(videos)), RECENT_MEDIAN_WINDOW)} videos) {median_gap:g}d" if median_gap is not None else "; recent median unavailable (<15 dated videos)"
    return f"Weighted mean {mean_gap:.1f}d{middle}{median_text}"


def _format_observed_range(videos: list[VideoInfo]) -> str:
    gaps, _, _, _ = _gap_data(videos)
    if not gaps:
        return "Insufficient dates"
    observed = [gap for gap, _ in gaps]
    return f"{min(observed):g}–{max(observed):g} days"


def _md(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").replace("[", "\\[").replace("]", "\\]").strip()


def _channel_link(result: ChannelResult) -> str:
    channel_url = f"https://www.youtube.com/channel/{result.channel_id}" if result.channel_id else result.entry.url
    return f"[{_md(result.channel_title or result.entry.name)}]({channel_url})"


def write_reports(results: list[ChannelResult], output_dir: str | Path, source_name: str) -> tuple[Path, Path]:
    """Write a table-only channel summary and a filtered video detail report."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    summary_path, videos_path = out / "channel_summaries.md", out / "all_videos.md"

    # The summary file intentionally contains only one table: no metadata
    # preamble, repeated channel-detail section, or trailing list.
    summary_lines = [
        "| # | Channel | Weighted avg duration | Recent median duration (15–20 eligible videos) | Latest upload (UTC) | Estimated cadence | Top upload weekdays (weighted) | Typical gap (weighted + recent median) | Observed gap range |",
        "|---:|---|---:|---:|---|---|---|---|---|",
    ]
    for index, result in enumerate(results, 1):
        duration = _format_duration(_weighted_duration(result.videos))
        recent_median = _recent_median_duration(result.videos)
        recent_duration_text = _format_duration(recent_median) if recent_median is not None else "Unavailable (<15)"
        exact_dates = [video.upload_date for video in result.videos if video.upload_date is not None]
        latest = max(exact_dates).isoformat() if exact_dates else "Unknown"
        _, weighted_gap, _, _ = _gap_data(result.videos)
        cadence = _cadence_label(weighted_gap)
        if len(result.videos) < BASE_CANDIDATE_VIDEOS and result.status in {STATUS_PARTIAL, STATUS_ERROR}:
            cadence += f" · Partial sample: {len(result.videos)}/100 eligible"
            if result.status == STATUS_PARTIAL and result.error_code != "ELIGIBLE_SAMPLE_BELOW_TARGET":
                cadence += "; metadata incomplete"
            elif result.status == STATUS_ERROR:
                cadence += f"; scan error: {result.error_code or 'unknown'}"
        elif result.status == STATUS_PARTIAL:
            cadence += " · Partial metadata"
        elif result.status == STATUS_ERROR:
            cadence += f" · Scan error: {result.error_code or 'unknown'}"
        elif result.status == STATUS_SKIPPED:
            cadence += " · Not scanned"
        elif result.status == STATUS_CANCELLED:
            cadence += " · Cancelled"
        summary_lines.append(
            f"| {index} | {_channel_link(result)} | {duration} | {recent_duration_text} | {latest} | {cadence} | "
            f"{_top_weekdays(result.videos)} | {_format_gap_summary(result.videos)} | {_format_observed_range(result.videos)} |"
        )
    summary_path.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")

    total_videos = sum(len(result.videos) for result in results)
    unknown_dates = sum(video.upload_date is None for result in results for video in result.videos)
    video_lines = [
        "# All Videos", "", f"- Generated: {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S UTC}",
        "- Date source: YouTube Data API v3 `snippet.publishedAt` (public publication timestamp)",
        "- Date display: UTC calendar day", "- Shorts/live filtering: uploads playlist + `liveBroadcastContent`/`liveStreamingDetails`; <=180s items with #short/#shorts in title/description are excluded. Unmarked Shorts cannot be reliably identified from Data API metadata; duration is only a fallback signal.",
        "- UULF: the YouTube web filter is not exposed as a supported YouTube Data API v3 uploads filter, so this app does not treat it as a reliable API solution or scrape it; metadata checks above are the fallback and limitation.",
        "- Videos shorter than 65 seconds are excluded; duration is only a proxy and does not identify every official YouTube Short.",
        "- Weighting: recency weight × duration weight; newest 15 eligible videos weight 4, next 30 weight 3, next 30 weight 2, remainder weight 1; 65–under-150s duration weight is 0.5 (otherwise 1.0).",
        f"- Videos: {total_videos} · Unknown publication dates: {unknown_dates}", "",
    ]
    for result in results:
        video_lines.extend([f"## {_md(result.channel_title or result.entry.name)}", "", f"Channel: {result.entry.url}", "", "| # | Published (UTC) | Duration | Video |", "|---:|---|---:|---|"])
        if not result.videos:
            video_lines.append("| — | — | — | No eligible videos returned |")
        for index, video in enumerate(result.videos, 1):
            date_text = video.upload_date.isoformat() if video.upload_date else "Unknown"
            title = _md(video.title)
            video_lines.append(f"| {index} | {date_text} | {_format_duration(video.duration_seconds)} | [{title}]({video.url}) |")
        video_lines.append("")
    videos_path.write_text("\n".join(video_lines), encoding="utf-8")
    return summary_path, videos_path
