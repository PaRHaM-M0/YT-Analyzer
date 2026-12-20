import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from analyzer_core import Channel, Video, analyze_channel, format_duration, parse_channels, render_reports


def test_parser_handles_long_channel_lists():
    lines = ["## Educational"]
    for i in range(103):
        lines.extend([f"{i + 1}. **Channel {i + 1}** - https://www.youtube.com/@channel{i + 1}", "   Interest Rate : High"])
    channels = parse_channels("\n".join(lines))
    assert len(channels) == 103
    assert channels[0].name == "Channel 1"
    assert channels[0].category == "Educational"
    assert channels[0].interest == "High"
    assert channels[-1].url == "https://www.youtube.com/@channel103"


def test_parser_deduplicates_and_handles_markdown_links():
    channels = parse_channels("## My channels\n- **Alpha** - https://www.youtube.com/@alpha\n- [Beta](https://www.youtube.com/@beta)\n- https://www.youtube.com/@alpha\n")
    assert [c.name for c in channels] == ["Alpha", "Beta"]


def test_weighted_duration_favors_recent_cohort():
    videos = []
    # Newest 15 are 60 seconds, all older videos 600 seconds.
    for i in range(100):
        videos.append(Video(str(i), f"https://youtube.com/watch?v={i}", f"2026{(12 - i // 28):02d}{max(1, 28 - i % 28):02d}", 60 if i < 15 else 600))
    result = analyze_channel(videos)
    assert result["weighted_duration"] < 600
    assert result["weighted_duration"] > 60


def test_report_writes_two_markdown_files(tmp_path):
    channels = [Channel("Demo", "https://www.youtube.com/@demo")]
    videos = [Video("Example | title", "https://www.youtube.com/watch?v=abc", "20260108", 90)]
    summary_path, list_path = render_reports(channels, {channels[0].url: videos}, {}, tmp_path)
    assert summary_path.exists() and list_path.exists()
    assert "Demo" in summary_path.read_text(encoding="utf-8")
    content = list_path.read_text(encoding="utf-8")
    assert "2026-01-08" in content and "1:30" in content and "\\|" in content


def test_duration_format():
    assert format_duration(90) == "1:30"
    assert format_duration(3723) == "1:02:03"
    assert format_duration(-1) == "Unknown"
