"""Unit & FFmpeg tests for YouTube Premiere Mode (#5) and Community Engagement Hub (#6)."""

import json
import shutil
import subprocess
import pytest
from PIL import Image

from src.processor.premiere_generator import PremiereSlateGenerator
from src.publisher.community_manager import CommunityEngagementManager


def test_premiere_milestone_detection():
    assert PremiereSlateGenerator.is_milestone_episode(25) is True
    assert PremiereSlateGenerator.is_milestone_episode(175) is True
    assert PremiereSlateGenerator.is_milestone_episode(200) is True
    assert PremiereSlateGenerator.is_milestone_episode(163) is False
    assert PremiereSlateGenerator.is_milestone_episode(None) is False


def test_premiere_slate_backdrop_render(tmp_path):
    gen = PremiereSlateGenerator()
    bg = tmp_path / "slate.png"
    res = gen.create_slate_backdrop(bg, episode_number=175, episode_title="Bunker Alfa Floor 3 Raid")
    assert res.exists()
    with Image.open(res) as img:
        assert img.size == (1920, 1080)


def test_premiere_countdown_slate_real_ffmpeg(tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg/ffprobe not installed")

    gen = PremiereSlateGenerator()
    slate_mp4 = tmp_path / "slate.mp4"
    gen.render_countdown_slate(
        output_mp4_path=slate_mp4,
        episode_number=175,
        episode_title="Bunker Alfa Raid",
        duration_seconds=3.0,
        preset="ultrafast",
    )
    assert slate_mp4.exists()
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,pix_fmt",
            "-of", "default=noprint_wrappers=1", str(slate_mp4),
        ],
        check=True, capture_output=True, text=True,
    )
    info = dict(line.split("=", 1) for line in probe.stdout.strip().splitlines() if "=" in line)
    assert info["width"] == "1920"
    assert info["height"] == "1080"
    assert info["pix_fmt"] == "yuv420p"


def test_community_manager_non_repetitive_poll_rotation(tmp_path):
    ledger = tmp_path / "community_posts.json"
    tracker = tmp_path / "series_tracker.json"
    tracker.write_text(
        json.dumps({
            "current_episode": 165,
            "completed_episodes": [
                {"episode": 164, "title": "Bunker Alfa Raid! | LDoE #164", "youtube_url": "https://youtu.be/abc123"}
            ],
        }),
        encoding="utf-8",
    )

    mgr = CommunityEngagementManager(ledger_path=ledger, series_tracker_path=tracker)
    prompts_seen = []
    for _ in range(len(mgr.POLL_TEMPLATES)):
        draft = mgr.generate_poll_draft()
        assert draft.episode_number == 164
        assert "https://youtu.be/abc123" in draft.format_studio_copy()
        assert len(draft.poll_options) >= 3
        prompts_seen.append(draft.prompt_text)

    # All templates rotated cleanly without immediate repeats
    assert len(set(prompts_seen)) == len(mgr.POLL_TEMPLATES)
