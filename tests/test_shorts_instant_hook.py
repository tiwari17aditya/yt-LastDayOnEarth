"""Unit tests for Shorts Instant Frame-1 Hook (P4).

Validates:
- Frame-1 urgency indicator banner synthesis across all viral categories.
- High-contrast 1080x1920 overlay rendering with top urgency anchor.
- Zero-delay timestamp configuration (-avoid_negative_ts make_zero).
- Backward compatibility with existing viral moment extraction.
"""

from dataclasses import dataclass
from pathlib import Path
from unittest.mock import MagicMock, patch
from PIL import Image
from src.processor.shorts_generator import ShortsGenerator


@dataclass
class DummyEvent:
    description: str
    start_time: float = 0.0


def test_viral_moments_include_frame1_urgency_badge():
    gen = ShortsGenerator()

    # Fail / Panic
    fail_events = [DummyEvent("Frenzy Giant attack and death", start_time=45.0)]
    fail_data = gen.auto_detect_viral_moment(fail_events, min_start=30.0)
    assert "urgency_badge" in fail_data
    assert "MISTAKE" in fail_data["urgency_badge"]

    # Rare Loot
    loot_events = [DummyEvent("Opening red crate and found titanium", start_time=50.0)]
    loot_data = gen.auto_detect_viral_moment(loot_events, min_start=30.0)
    assert "urgency_badge" in loot_data
    assert "DROP" in loot_data["urgency_badge"]

    # Highlight
    gen_events = [DummyEvent("Chopping pine trees and woodcraft", start_time=35.0)]
    gen_data = gen.auto_detect_viral_moment(gen_events, min_start=30.0)
    assert "urgency_badge" in gen_data
    assert "WAIT FOR IT" in gen_data["urgency_badge"]


def test_create_shorts_overlay_with_urgency_badge(tmp_path):
    gen = ShortsGenerator(output_dir=tmp_path)
    overlay_path = tmp_path / "test_overlay.png"

    result = gen.create_shorts_overlay(
        output_png_path=overlay_path,
        top_title="DISASTER MOMENT?!",
        subtitle="RED ZONE CLOSE CALL",
        footer_text="WATCH FULL EPISODE 🎬",
        episode_number=148,
        urgency_badge="⚠️ DO NOT MAKE THIS MISTAKE! ⚠️",
    )

    assert result.exists()
    assert result.stat().st_size > 0

    with Image.open(result) as img:
        assert img.size == (1080, 1920)
        assert img.mode == "RGBA"


def test_generate_short_passes_zero_delay_flags(tmp_path):
    gen = ShortsGenerator(output_dir=tmp_path)
    dummy_video = tmp_path / "source.mp4"
    dummy_video.write_bytes(b"dummy_bytes")
    target_out = tmp_path / "short_out.mp4"

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0)
        gen.generate_short(
            input_video=dummy_video,
            output_path=target_out,
            start_time=45.0,
            duration=30.0,
            headline="DISASTER MOMENT?!",
            subtitle="RED ZONE CLOSE CALL",
            episode_number=148,
            urgency_badge="⚠️ DO NOT MAKE THIS MISTAKE! ⚠️",
        )

        assert mock_run.called
        cmd_args = mock_run.call_args[0][0]
        # Verify instant frame-1 seek and make_zero timestamp alignment
        assert "-avoid_negative_ts" in cmd_args
        assert "make_zero" in cmd_args
        assert "-ss" in cmd_args
        assert "45.0" in cmd_args
        # Verify unstretched 9:16 YouTube Shorts stream properties
        assert "-aspect" in cmd_args
        assert "9:16" in cmd_args
        assert "-pix_fmt" in cmd_args
        assert "yuv420p" in cmd_args
        fc_idx = cmd_args.index("-filter_complex")
        filter_complex = cmd_args[fc_idx + 1]
        assert "setsar=1" in filter_complex
        assert "force_original_aspect_ratio=increase,crop=1080:1920" in filter_complex
        assert "format=yuv420p" in filter_complex


def test_overlay_respects_mobile_and_tablet_safe_zones(tmp_path):
    """Ensure top badge, CTA pill, and subscribe hint sit strictly inside [210, 1340] safe viewport."""
    gen = ShortsGenerator(output_dir=tmp_path)
    overlay_path = tmp_path / "safe_zone_overlay.png"

    gen.create_shorts_overlay(
        output_png_path=overlay_path,
        top_title="RAREST LOOT DROP?!",
        subtitle="OPENING RED CHEST IN BUNKER ALFA",
        footer_text="WATCH FULL EPISODE",
        episode_number=155,
        urgency_badge="🔥 1 IN A MILLION DROP?! 🔥",
    )

    with Image.open(overlay_path) as img:
        assert img.size == (1080, 1920)
        # In the top YouTube UI / notch zone (y < SAFE_TOP_Y=210), there must be NO opaque white/yellow/red badges (only dark translucent gradient R<=20)
        for y in range(0, gen.SAFE_TOP_Y):
            r, g, b, a = img.getpixel((540, y))
            assert r <= 20 and g <= 20 and b <= 20, f"Unexpected non-backdrop pixel at top unsafe y={y}: {(r, g, b, a)}"

        # In the bottom YouTube Channel Name + Description reserve (y >= SAFE_BOTTOM_Y=1340),
        # there must be NO CTA button or bright text pixels (only dark translucent gradient R<=20)
        for y in range(gen.SAFE_BOTTOM_Y, 1920):
            for x in (300, 480, 540, 700):
                r, g, b, a = img.getpixel((x, y))
                assert r <= 20 and g <= 20 and b <= 20, (
                    f"Unexpected bright CTA/text pixel at bottom unsafe ({x}, {y}): {(r, g, b, a)}"
                )

        # In the lower right engagement button column (x >= SAFE_RIGHT_X=890, y in 1100..1340),
        # ensure CTA pill does not collide with Like/Comment/Share buttons
        for y in range(1100, gen.SAFE_BOTTOM_Y):
            for x in range(gen.SAFE_RIGHT_X, 1060, 20):
                r, g, b, a = img.getpixel((x, y))
                assert r <= 20 and g <= 20 and b <= 20, (
                    f"CTA overlaps right-side YouTube engagement icons at ({x}, {y}): {(r, g, b, a)}"
                )

        # Verify bright CTA & urgency badge pixels DO exist cleanly inside safe zone [SAFE_TOP_Y, SAFE_BOTTOM_Y]
        has_safe_top_badge = any(img.getpixel((540, y))[0] > 150 for y in range(gen.SAFE_TOP_Y, 300))
        has_safe_cta = any(img.getpixel((450, y))[0] > 150 for y in range(1100, gen.SAFE_BOTTOM_Y))
        assert has_safe_top_badge is True
        assert has_safe_cta is True


def test_real_ffmpeg_short_aspect_ratio_no_stretch(tmp_path):
    """Render a real 1-second Short from a 16:9 synthetic clip and confirm SAR 1:1 & DAR 9:16 via ffprobe."""
    import shutil
    import subprocess
    import pytest

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg/ffprobe not installed")

    src_clip = tmp_path / "synthetic_16x9.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=30:duration=1.0",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo:d=1.0",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest",
            str(src_clip),
        ],
        check=True,
        capture_output=True,
    )

    gen = ShortsGenerator(output_dir=tmp_path)
    out_short = tmp_path / "rendered_short.mp4"
    gen.generate_short(
        input_video=src_clip,
        output_path=out_short,
        start_time=0.0,
        duration=1.0,
        headline="RAREST LOOT DROP?!",
        subtitle="OPENING RED CHEST",
        episode_number=155,
        urgency_badge="🔥 1 IN A MILLION DROP?! 🔥",
    )

    assert out_short.exists()
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height,sample_aspect_ratio,display_aspect_ratio,pix_fmt",
            "-of", "default=noprint_wrappers=1",
            str(out_short),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    info = dict(line.split("=", 1) for line in probe.stdout.strip().splitlines() if "=" in line)
    assert info["width"] == "1080"
    assert info["height"] == "1920"
    assert info["sample_aspect_ratio"] == "1:1"
    assert info["display_aspect_ratio"] == "9:16"
    assert info["pix_fmt"] == "yuv420p"


def test_shorts_anti_repetition_rotates_headlines(tmp_path):
    """Ensure consecutive Shorts rotate headlines when recent tracker entries match top variant."""
    import json
    tracker = tmp_path / "shorts_tracker.json"
    tracker.write_text(
        json.dumps({
            "shorts": [
                {"title": "RAREST LOOT DROP?! - Ep #155 | LDoE Survival #Shorts"},
                {"title": "DISASTER MOMENT?! - Ep #156 | LDoE Survival #Shorts"},
            ]
        }),
        encoding="utf-8",
    )
    gen = ShortsGenerator(output_dir=tmp_path, tracker_path=tracker)

    loot_res = gen.auto_detect_viral_moment([DummyEvent("Opening red crate", start_time=40.0)])
    assert loot_res["headline"] != "RAREST LOOT DROP?!"
    assert "JACKPOT" in loot_res["headline"]

    fail_res = gen.auto_detect_viral_moment([DummyEvent("Frenzy Giant ambush", start_time=45.0)])
    assert fail_res["headline"] != "DISASTER MOMENT?!"


def test_shorts_captions_ass_and_privacy_sanitization(tmp_path):
    """Ensure Shorts burned-in ASS captions stay inside Mobile/Tablet safe zone and scrub username."""
    from types import SimpleNamespace
    gen = ShortsGenerator(output_dir=tmp_path)
    ass_out = tmp_path / "caps.ass"
    cues = [
        SimpleNamespace(start_time=46.0, duration=3.0, text="adistar656 barely dodges the Frenzy Giant!"),
    ]
    res = gen.create_shorts_captions_ass(
        output_ass_path=ass_out,
        start_time=45.0,
        duration=30.0,
        caption_cues=cues,
        headline="1 HP CLUTCH SAVE!",
        crop_mode="fit",
    )
    assert res is not None and res.exists()
    content = res.read_text(encoding="utf-8")
    assert "PlayResX: 1080" in content
    assert "PlayResY: 1920" in content
    assert "adistar656" not in content.lower()
    assert "SURVIVOR" in content


def test_shorts_captions_use_exact_word_boundary_timings(tmp_path):
    """Verify Shorts ASS captions align strictly to WordBoundary offsets when provided."""
    from src.audio.commentary_engine import CommentaryCue
    gen = ShortsGenerator(output_dir=tmp_path)
    ass_out = tmp_path / "synced_short_caps.ass"
    cue = CommentaryCue(
        start_time=44.0,
        text="Hold on zombies closing in fast right now",
        duration=5.0,
        word_timings=[
            {"text": "Hold", "offset": 0.0, "duration": 0.3},
            {"text": "on", "offset": 0.4, "duration": 0.2},
            {"text": "zombies", "offset": 1.2, "duration": 0.5},  # lands at 45.2s -> 0.2s in Short starting at 45.0s
            {"text": "closing", "offset": 1.8, "duration": 0.4},
            {"text": "in", "offset": 2.3, "duration": 0.2},
            {"text": "fast", "offset": 2.6, "duration": 0.4},
            {"text": "right", "offset": 3.2, "duration": 0.3},
            {"text": "now", "offset": 3.6, "duration": 0.5},
        ],
    )
    res = gen.create_shorts_captions_ass(
        output_ass_path=ass_out,
        start_time=45.0,
        duration=20.0,
        caption_cues=[cue],
        crop_mode="fit",
    )
    assert res is not None and res.exists()
    content = res.read_text(encoding="utf-8")
    # Second chunk starts at 44.0 + 2.6 = 46.6s -> 1.60s into Short!
    assert "0:00:01.60" in content
    assert "FAST RIGHT NOW" in content


def test_shorts_zoom_mode_real_ffmpeg_no_stretch(tmp_path):
    """Render a zoom-crop 1s Short with captions and confirm SAR 1:1 & DAR 9:16."""
    import shutil
    import subprocess
    import pytest

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg/ffprobe not installed")

    src_clip = tmp_path / "synthetic_zoom.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=30:duration=1.0",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo:d=1.0",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest",
            str(src_clip),
        ],
        check=True,
        capture_output=True,
    )

    gen = ShortsGenerator(output_dir=tmp_path)
    out_zoom = tmp_path / "zoom_short.mp4"
    gen.generate_short(
        input_video=src_clip,
        output_path=out_zoom,
        start_time=0.0,
        duration=1.0,
        headline="1 HP CLUTCH SAVE!",
        subtitle="BARELY ESCAPED ALIVE",
        episode_number=164,
        crop_mode="zoom",
        burn_captions=True,
    )
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,sample_aspect_ratio,display_aspect_ratio,pix_fmt",
            "-of", "default=noprint_wrappers=1", str(out_zoom),
        ],
        check=True, capture_output=True, text=True,
    )
    info = dict(line.split("=", 1) for line in probe.stdout.strip().splitlines() if "=" in line)
    assert info["width"] == "1080"
    assert info["height"] == "1920"
    assert info["sample_aspect_ratio"] == "1:1"
    assert info["display_aspect_ratio"] == "9:16"
    assert info["pix_fmt"] == "yuv420p"
