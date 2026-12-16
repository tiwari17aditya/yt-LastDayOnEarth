"""Phase 1 unit tests: cross-platform OCR, splice intro, HUD-cropped motion trim, and ZonePackager."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.exceptions import QuotaExceededError
from src.privacy.ocr_provider import BaseOCRProvider, UnifiedOCRProvider
from src.processor.motion_detector import IdleSegment, MotionDetector
from src.processor.video_processor import VideoProcessor
from src.processor.zone_packager import BaseZonePackager, ZonePackager
from src.processor.zone_splitter import ZoneSplitter
from src.publisher.queue_manager import BasePublishingQueue, PublishingQueueManager


def test_unified_ocr_provider_tesseract_cli(tmp_path, monkeypatch):
    """UnifiedOCRProvider executes cross-platform tesseract CLI across batches cleanly."""
    img = tmp_path / "frame_001.jpg"
    img.write_bytes(b"\xff\xd8\xff\xe0dummy")

    provider = UnifiedOCRProvider(preferred_backend="tesseract", max_workers=2)
    assert isinstance(provider, BaseOCRProvider)

    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/tesseract" if name == "tesseract" else None)
    mock_res = MagicMock(returncode=0, stdout="Abandoned factory\nSNOWSTORM")
    with patch("src.privacy.ocr_provider.subprocess.run", return_value=mock_res) as mock_run:
        res = provider.extract_text_batch([img])

    assert mock_run.called
    cmd = mock_run.call_args.args[0]
    assert "/usr/bin/tesseract" in cmd
    assert res[str(img.resolve())] == "Abandoned factory\nSNOWSTORM"


def test_video_processor_render_bounded_start_and_duration(tmp_path):
    """VideoProcessor.render passes -ss and -t before -i for zero-double-encode zone clips."""
    proc = VideoProcessor(output_dir=tmp_path)
    src = tmp_path / "source.mp4"
    src.write_bytes(b"video")
    out = tmp_path / "zone.mp4"

    cmd = proc.build_ffmpeg_command(
        input_video=src,
        output_video=out,
        start_time=750.25,
        duration=180.50,
    )
    i_idx = cmd.index("-i")
    assert cmd[i_idx - 4:i_idx] == ["-ss", "750.25", "-t", "180.50"]


def test_video_processor_apply_intro_fast_splice(tmp_path):
    """For long 1080p h264+aac videos, apply_intro splices only the head and stream-copies the tail."""
    proc = VideoProcessor(output_dir=tmp_path)
    main_v = tmp_path / "long_ep.mp4"
    main_v.write_bytes(b"0" * (1200 * 1024))  # >1MB triggers fast splice eligibility
    bg = tmp_path / "cover.jpg"
    bg.write_bytes(b"img")
    out = tmp_path / "long_ep_intro.mp4"

    probe_json = json.dumps({
        "format": {"duration": "3200.0"},
        "streams": [
            {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080},
            {"codec_type": "audio", "codec_name": "aac", "sample_rate": "44100", "channels": 2},
        ],
    })

    calls = []

    def fake_run(cmd, *args, **kwargs):
        calls.append(cmd)
        if cmd[0] == "ffprobe" and "-of" in cmd and "json" in cmd:
            return MagicMock(returncode=0, stdout=probe_json, stderr="")
        if cmd[0] == "ffprobe" and "-skip_frame" in cmd:
            return MagicMock(returncode=0, stdout="2.0\n6.125\n10.0\n", stderr="")
        # Touch intermediate / final outputs so existence checks pass
        target = Path(cmd[-1])
        target.write_bytes(b"mp4-ts-bytes")
        return MagicMock(returncode=0, stdout="", stderr="")

    with patch("src.processor.video_processor.subprocess.run", side_effect=fake_run):
        res = proc.apply_intro(
            main_video=main_v,
            output_video=out,
            intro_style="bumper",
            intro_bg_image=bg,
            fast_splice=True,
        )

    assert res == out
    ffmpeg_calls = [c for c in calls if c[0] == "ffmpeg"]
    # 1) head bumper+trim encode -> .ts, 2) tail -ss 6.125 -c copy -> .ts, 3) -f concat -c copy -> out
    assert len(ffmpeg_calls) == 3
    assert "trim=start=0:end=6.125000" in " ".join(ffmpeg_calls[0])
    assert "-c copy" in " ".join(ffmpeg_calls[1])
    assert "-f concat" in " ".join(ffmpeg_calls[2])


def test_motion_detector_hud_crop_and_fast_copy_fallback(tmp_path, monkeypatch):
    """MotionDetector crops outer HUD in freezedetect and falls back cleanly if stream-copy fails."""
    md = MotionDetector(temp_dir=tmp_path, fast_stream_copy=True)
    src = tmp_path / "gameplay.mp4"
    src.write_bytes(b"video")
    out = tmp_path / "active.mp4"

    # Verify HUD center crop filter is present in freezedetect command
    captured = []

    def fake_freeze(cmd, *args, **kwargs):
        captured.append(cmd)
        return MagicMock(returncode=0, stderr="")

    monkeypatch.setattr("subprocess.run", fake_freeze)
    md._detect_with_ffmpeg_freezedetect(src, min_idle_duration=10.0, keyframe_only=True)
    vf_arg = captured[0][captured[0].index("-vf") + 1]
    assert "crop=iw*0.55:ih*0.55:iw*0.22:ih*0.22" in vf_arg
    assert "-skip_frame" in captured[0]

    # Verify fast stream copy failure triggers libx264 fallback cleanly
    monkeypatch.setattr(md, "get_video_duration", lambda _p: 90.0)
    trim_calls = []

    def fake_trim(cmd, *args, **kwargs):
        trim_calls.append(cmd)
        if "-c" in cmd and cmd[cmd.index("-c") + 1] == "copy":
            return MagicMock(returncode=1, stderr="copy failed")
        return MagicMock(returncode=0, stderr="")

    monkeypatch.setattr("subprocess.run", fake_trim)
    res = md.remove_idle_segments(src, [IdleSegment(start_time=30.0, end_time=90.0)], output_video=out)
    assert res == out
    assert any("-c" in c and c[c.index("-c") + 1] == "copy" for c in trim_calls)
    assert any("-c:v" in c and c[c.index("-c:v") + 1] == "libx264" for c in trim_calls)


def test_zone_splitter_corroboration_ignores_stray_single_frame_misread():
    """Single stray 'Motel' OCR glitch inside Abandoned Factory must not split the zone."""
    pairs = [
        (0.0, "Global Map Energy 80/200"),
        (20.0, "Abandoned factory SNOWSTORM loading"),
        (60.0, "INVENTORY USE SPLIT TAKE ALL"),
        (100.0, "Motel flyer tooltip glitch"),  # stray uncorroborated hit!
        (140.0, "Floater Bloater AUTO tap to chat"),
        (220.0, "Global Map Energy 65/200"),
    ]
    samples = ZoneSplitter.propagate_ocr_brackets(pairs)
    splitter = ZoneSplitter(min_segment_seconds=60.0, merge_gap_seconds=10.0, boundary_pad_seconds=0.0)
    segs = splitter.merge_and_filter_segments(samples=samples, duration=260.0, source_label="local_ocr_scan")
    assert len(segs) == 1
    assert segs[0].zone_id == "abandoned_factory"
    assert segs[0].start_time == 20.0
    assert segs[0].end_time == 220.0


def test_zone_packager_single_pass_isolation_and_quota_guard(tmp_path):
    """ZonePackager renders bounded ranges in one pass, isolates Short errors, and guards quota."""
    packager = ZonePackager()
    assert isinstance(packager, BaseZonePackager)

    src = tmp_path / "full_ep.mp4"
    src.write_bytes(b"video")

    from src.config import get_settings
    settings = get_settings()
    settings.zone_splitting.output_dir = tmp_path / "zones"
    settings.zone_splitting.min_segment_seconds = 90.0
    settings.shorts.enabled = True

    from src.subtitles.event_analyzer import GameplayEvent
    events = [
        GameplayEvent(100.0, 101.2, "navigation", "Entering Bunker Alfa"),
        GameplayEvent(220.0, 221.2, "loot", "Alfa Green Crate"),
        GameplayEvent(400.0, 401.2, "navigation", "Global Map"),
    ]

    render_calls = []
    thumb_ep_nums = []

    processor = MagicMock()

    def fake_render(**kwargs):
        render_calls.append(kwargs)
        Path(kwargs["output_video"]).write_bytes(b"rendered")
        return Path(kwargs["output_video"])

    processor.render.side_effect = fake_render

    audio_mixer = MagicMock()
    audio_mixer.create_random_loop_sequence.side_effect = RuntimeError("no music track")

    thumbnail_gen = MagicMock()

    def fake_thumb(**kwargs):
        thumb_ep_nums.append(kwargs.get("episode_number"))
        Path(kwargs["output_path"]).write_bytes(b"jpg")
        return Path(kwargs["output_path"])

    thumbnail_gen.generate_thumbnail.side_effect = fake_thumb

    publisher = MagicMock()
    publisher.generate_zone_metadata.return_value = MagicMock(title="Bunker Alfa Clear")
    publisher.upload_video.side_effect = QuotaExceededError("upload", "daily quota hit")

    with patch(
        "src.processor.shorts_generator.ShortsGenerator.extract_and_render_companion_shorts",
        side_effect=RuntimeError("short encoder hiccup"),
    ):
        results = packager.package_segments(
            source_video_path=src,
            episode_number=176,
            main_youtube_url="https://youtu.be/MAIN176",
            events=events,
            video_duration=500.0,
            settings=settings,
            processor=processor,
            audio_mixer=audio_mixer,
            thumbnail_gen=thumbnail_gen,
            publisher=publisher,
            local_only=False,
            uploaded_to_youtube=True,
        )

    # 1) Single-pass bounded render called directly on source video with start_time & duration
    assert len(render_calls) == 1
    assert render_calls[0]["input_video"] == src
    assert render_calls[0]["start_time"] is not None
    assert render_calls[0]["duration"] >= 90.0
    # 2) Distinct zone thumbnails do NOT mirror episode_number=176
    assert thumb_ep_nums == [None]
    # 3) Short error + QuotaExceededError did not abort zone MP4 entry
    assert len(results) == 1
    assert results[0]["shorts"] == []
    assert results[0]["youtube_url"] == "N/A (Local execution)"


def test_publishing_queue_manager_interface_and_quota_guard(tmp_path):
    """PublishingQueueManager implements BasePublishingQueue and halts cleanly on QuotaExceededError."""
    qfile = tmp_path / "queue.json"
    qfile.write_text(
        json.dumps({
            "queue": [
                {
                    "episode_number": 176,
                    "video_id": "VID_Q",
                    "title": "Ep 176",
                    "scheduled_publish_time_utc": "2026-12-01T10:00:00Z",
                    "scheduled_publish_time_ist": "01 Dec 2026, 03:30 PM IST",
                    "privacy_status": "public",
                    "status": "PUBLISHED",
                    "comment_status": "PENDING",
                }
            ]
        }),
        encoding="utf-8",
    )
    mgr = PublishingQueueManager(queue_file=qfile)
    assert isinstance(mgr, BasePublishingQueue)

    yt_service = MagicMock()
    yt_service.videos().list().execute.return_value = {"items": [{"status": {"privacyStatus": "public"}}]}
    yt_client = MagicMock()
    yt_client.has_creator_comment.return_value = None
    yt_client.post_engagement_comment.side_effect = QuotaExceededError("comment", "quotaExceeded")

    summary = mgr.backfill_pending_comments(yt_client=yt_client, youtube_service=yt_service)
    assert summary["quota_exhausted"] is True
    assert summary["posted"] == 0
