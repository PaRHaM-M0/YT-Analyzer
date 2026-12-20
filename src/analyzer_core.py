from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

APP_NAME = "YouTube Channel Analyzer"


@dataclass
class Channel:
    name: str
    url: str
    category: str = ""
    interest: str = ""


@dataclass
class Video:
    title: str
    url: str
    upload_date: str
    duration: int


def parse_channels(markdown: str) -> list[Channel]:
    """Read channel links from common Markdown list/table/link formats."""
    channels: list[Channel] = []
    seen: set[str] = set()
    category = ""
    interest = ""
    for line in markdown.splitlines():
        heading = re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", line)
        if heading:
            category = heading.group(1).strip()
            interest = ""
        interest_match = re.search(r"Interest\s+Rate\s*:\s*([^*_]+)", line, re.I)
        if interest_match:
            interest = interest_match.group(1).strip()
            if channels:
                channels[-1].interest = interest
        # The supplied list uses **Channel name** - URL; also support naked URLs.
        matches = list(re.finditer(r"https?://(?:www\.)?youtube\.com/[^\s)\]>]+", line, re.I))
        if not matches:
            continue
        for match in matches:
            url = match.group(0).rstrip(".,;\"'_")
            url = url.rstrip("*")
            key = url.casefold().rstrip("/")
            if key in seen:
                continue
            seen.add(key)
            before = line[:match.start()].strip()
            after = line[match.end():].strip()
            label = re.search(r"\*\*(.+?)\*\*\s*[-:]?\s*$", before)
            if label:
                name = label.group(1).strip()
            else:
                md_label = re.search(r"\[([^]]+)\]\(\s*$", before)
                name = md_label.group(1).strip() if md_label else ""
            if not name:
                name = after.strip(" -:*") or urlparse(url).path.strip("/").split("/")[-1] or url
            channels.append(Channel(name=name, url=url, category=category, interest=""))
            interest = ""
    return channels


def format_duration(seconds: int | None) -> str:
    if seconds is None or seconds < 0:
        return "Unknown"
    seconds = int(seconds)
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _md(value: str) -> str:
    return value.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def _weighted_group_mean(values: list[float]) -> float | None:
    """Tier-weighted mean: means of newest→oldest cohorts weighted 4,3,2,1."""
    cohorts = (values[:15], values[15:45], values[45:75], values[75:100])
    tier_weights = (4, 3, 2, 1)
    usable = [(sum(group) / len(group), weight) for group, weight in zip(cohorts, tier_weights) if group]
    return sum(mean * weight for mean, weight in usable) / sum(weight for _, weight in usable) if usable else None


def analyze_channel(videos: list[Video]) -> dict:
    # API/yt-dlp returns latest first. Weight durations by video rank.
    durations = [float(video.duration) for video in videos if video.duration is not None and video.duration > 0]
    weighted_duration = _weighted_group_mean(durations)
    valid_dates: list[tuple[int, date]] = []
    for idx, video in enumerate(videos):
        try:
            valid_dates.append((idx, date.fromisoformat(f"{video.upload_date[:4]}-{video.upload_date[4:6]}-{video.upload_date[6:8]}")))
        except (ValueError, TypeError, IndexError):
            continue
    intervals: list[tuple[int, float]] = []
    # Pair adjacent dated uploads in newest-to-oldest sequence; interval is assigned to newer video.
    for (new_idx, newer), (_, older) in zip(valid_dates, valid_dates[1:]):
        gap = abs((newer - older).days)
        if gap > 0:
            intervals.append((new_idx, float(gap)))
    # Apply the same rank cohorts to gaps, omitting missing/zero date gaps.
    gap_groups: list[list[float]] = [[], [], [], []]
    for index, gap in intervals:
        bucket = 0 if index < 15 else 1 if index < 45 else 2 if index < 75 else 3
        gap_groups[bucket].append(gap)
    weights = (4, 3, 2, 1)
    usable = [(sum(g) / len(g), w) for g, w in zip(gap_groups, weights) if g]
    weighted_gap = sum(m * w for m, w in usable) / sum(w for _, w in usable) if usable else None
    simple_gap = sum(g for _, g in intervals) / len(intervals) if intervals else None
    weekday_groups: list[dict[int, int]] = [dict() for _ in range(4)]
    for index, day in valid_dates:
        bucket = 0 if index < 15 else 1 if index < 45 else 2 if index < 75 else 3
        weekday_groups[bucket][day.weekday()] = weekday_groups[bucket].get(day.weekday(), 0) + 1
    weekday_score = {i: 0.0 for i in range(7)}
    for group, weight in zip(weekday_groups, weights):
        count = sum(group.values())
        if count:
            for day, occurrences in group.items():
                weekday_score[day] += weight * occurrences / count
    weekdays = [name for _, name in sorted(((score, ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")[day]) for day, score in weekday_score.items() if score > 0), reverse=True)]
    weekday_names = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    if weekdays and max(weekday_score.values()) > 0:
        top_score = max(weekday_score.values())
        top_days = [weekday_names[i] for i, score in weekday_score.items() if score == top_score]
    else:
        top_days = []
    cadence = "Not enough data to estimate"
    if weighted_gap is not None:
        if weighted_gap <= 9:
            cadence = f"About every {max(1, round(weighted_gap))} days"
        elif weighted_gap <= 18:
            cadence = "About every two weeks"
        elif weighted_gap <= 45:
            cadence = "About once a month"
        elif weighted_gap <= 75:
            cadence = "About every two months"
        else:
            cadence = f"Infrequent; about every {round(weighted_gap)} days"
    if len(intervals) >= 10:
        gaps = [gap for _, gap in intervals]
        median = sorted(gaps)[len(gaps) // 2]
        dispersion = sum(abs(g - median) for g in gaps) / len(gaps)
        regularity = "Fairly regular" if dispersion <= max(5, median * 0.6) else "Variable / irregular"
    else:
        regularity = "Limited upload history"
    return {
        "weighted_duration": weighted_duration,
        "weighted_gap": weighted_gap,
        "simple_gap": simple_gap,
        "top_days": top_days,
        "cadence": cadence,
        "regularity": regularity,
        "valid_dates": len(valid_dates),
        "weighted_weekdays": weekdays,
    }


def seconds_as_minutes(seconds: float | None) -> str:
    return "Unknown" if seconds is None else f"{seconds / 60:.1f} min"


def render_reports(channels: list[Channel], results: dict[str, list[Video]], errors: dict[str, str], out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "channel_summaries.md"
    videos_path = out_dir / "all_videos.md"
    successful = sum(1 for channel in channels if results.get(channel.url))
    summary = ["# YouTube Channel Analysis Report", "", f"- Report generated: {date.today().isoformat()}", f"- Channels in input: {len(channels)}", f"- Channels with results: {successful}", f"- Failed or empty channels: {len(channels) - successful}", "- Weighting: cohort averages × tier weight; newest 15 videos = 4, next 30 = 3, next 30 = 2, oldest 25 = 1.", "- Dates are YouTube-reported public publication dates. Exact time of day and timezone are not estimated.", "", "---", ""]
    listing = ["# Recent Videos by Channel", "", f"- Report generated: {date.today().isoformat()}", f"- Channels: {len(channels)}", "- Videos are listed newest first within each channel.", ""]
    for number, channel in enumerate(channels, 1):
        videos = results.get(channel.url, [])
        stats = analyze_channel(videos)
        summary += [f"## {number}. {_md(channel.name)}", "", f"- **Channel URL:** <{channel.url}>"]
        if channel.category:
            summary.append(f"- **Category:** {_md(channel.category)}")
        if channel.interest:
            summary.append(f"- **Interest Rate:** {_md(channel.interest)}")
        weighted_gap_text = f"About {stats['weighted_gap']:.1f} days" if stats['weighted_gap'] is not None else "Unknown"
        simple_gap_text = f"About {stats['simple_gap']:.1f} days" if stats['simple_gap'] is not None else "Unknown"
        weekday_text = ', '.join(stats['top_days']) if stats['top_days'] else 'Unknown'
        summary += [f"- **Videos found:** {len(videos)}", f"- **Weighted average video length:** {seconds_as_minutes(stats['weighted_duration'])}", f"- **Weighted average between uploads:** {weighted_gap_text}", f"- **Unweighted average between uploads (comparison):** {simple_gap_text}", f"- **Most common upload weekdays (weighted):** {weekday_text}", f"- **Estimated cadence:** {stats['cadence']} — {stats['regularity']}", ""]
        if channel.url in errors:
            summary += [f"- **Status:** Could not retrieve data — {_md(errors[channel.url])}", ""]
        summary += ["---", ""]
        listing += [f"## {number}. {_md(channel.name)}", "", f"**Channel:** <{channel.url}>  ", f"**Videos listed:** {len(videos)}", "", "| # | Published | Duration | Video title |", "|---:|---|---:|---|"]
        for i, video in enumerate(videos, 1):
            d = f"{video.upload_date[:4]}-{video.upload_date[4:6]}-{video.upload_date[6:8]}" if len(video.upload_date) == 8 else "Unknown"
            title = _md(video.title or "(Untitled)")
            target = video.url or ""
            linked_title = f"[{title}](<{target}>)" if target.startswith("https://") else title
            listing.append(f"| {i} | {d} | {format_duration(video.duration)} | {linked_title} |")
        if not videos and channel.url in errors:
            listing += ["", f"> Could not retrieve data: {_md(errors[channel.url])}"]
        listing += [""]
    summary_path.write_text("\n".join(summary), encoding="utf-8")
    videos_path.write_text("\n".join(listing), encoding="utf-8")
    return summary_path, videos_path


def _clean_url(url: str) -> str:
    # Accept @handles, channel URLs and standard channel links.
    url = url.strip()
    if url.startswith("@"):
        return "https://www.youtube.com/" + url
    return url


