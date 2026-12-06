"""Unit tests for PrivacyDetector OCR scanning, FFmpeg redaction filters, and profile privacy toggles."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.config import ProcessingSettings
from src.privacy.ad_detector import AdDetector
from src.privacy.detector import PrivacyDetector
from src.notifications.report_generator import WeeklyReportGenerator
from src.publisher.youtube_client import YouTubeClient
from src.exceptions import PrivacyRedactionError


def test_privacy_detector_missing_file_raises(tmp_path):
    detector = PrivacyDetector()
    missing = tmp_path / "does_not_exist.mp4"
    with pytest.raises(PrivacyRedactionError):
        detector.scan_video(missing)


def test_privacy_detector_detects_notifications_and_otp_without_false_positives():
    detector = PrivacyDetector()

    # Clean LDoE gameplay HUD should NOT trigger redaction by default
    clean_hud = "adistar656 #9045 INVENTORY USE 120 SKILLS SPLIT Entering Base"
    assert detector.detect_sensitive_categories(clean_hud) == []

    # Outro text containing generic "NOTIFICATIONS ON" must NOT false-trigger messaging_app / os_account_alert
    outro_text = "SURVIVAL COMPLETE SUBSCRIBE ALL NOTIFICATIONS ON!"
    assert detector.detect_sensitive_categories(outro_text) == []

    # In-game LDoE store / season inbox pricing MUST NOT false-positive as financial PII
    ingame_store = "SEASON 100 INR 330 BEST popular UNKNOWN BOX INBOX"
    assert detector.detect_sensitive_categories(ingame_store) == []

    # Real WhatsApp banner / OTP / personal email / phone number / trading alert MUST trigger
    assert "messaging_app" in detector.detect_sensitive_categories("WhatsApp • Messages from Mom: Reach home soon")
    assert "otp_or_auth" in detector.detect_sensitive_categories("Your OTP is 482910. Do not share this code.")
    assert "email" in detector.detect_sensitive_categories("Gmail addytiwari3@gmail.com new login alert")
    assert "phone_number" in detector.detect_sensitive_categories("Incoming call +91 9876543210")
    assert "phone_number" in detector.detect_sensitive_categories("+91 160-0314603 India Missed call 20m ago")
    assert "incoming_call" in detector.detect_sensitive_categories("Incoming call from Home Slide to answer")
    assert "os_account_alert" in detector.detect_sensitive_categories("Muhurat Trading starts soon! 5m ago")

    # Explicit opt-in can also redact player profile identifiers
    assert detector.detect_sensitive_categories(
        clean_hud,
        player_identifiers=["adistar656", "#9045"],
        redact_player_profile=True,
    ) == ["player_profile"]


def test_privacy_detector_ocr_batching_and_tesseract_fallback(tmp_path):
    detector = PrivacyDetector()
    assert detector.max_frames >= 900

    # Verify pytesseract fallback works on non-Windows platforms
    img_path = tmp_path / "frame.png"
    from PIL import Image
    Image.new("RGB", (100, 40), color=(255, 255, 255)).save(img_path)

    with (
        patch("src.privacy.detector.platform.system", return_value="Linux"),
        patch("pytesseract.image_to_string", return_value="WhatsApp\nNew message") as mock_tess,
    ):
        res = detector._run_ocr_batch([img_path])
    assert mock_tess.called
    assert res[str(img_path.resolve())] == "WhatsApp New message"

    # Verify Windows OCR chunks >80 frames into multiple sub-batches
    many_frames = []
    for i in range(85):
        fp = tmp_path / f"f_{i:03d}.jpg"
        fp.write_bytes(b"jpg")
        many_frames.append(fp)

    calls = []

    def fake_run(cmd, **kwargs):
        out_idx = cmd.index("-OutputFile") + 1
        in_idx = cmd.index("-FileList") + 1
        lines = Path(cmd[in_idx]).read_text(encoding="utf-8").splitlines()
        calls.append(len(lines))
        Path(cmd[out_idx]).write_text(json.dumps({line: "ok" for line in lines}), encoding="utf-8")
        return MagicMock(returncode=0)

    with (
        patch("src.privacy.detector.platform.system", return_value="Windows"),
        patch("src.privacy.detector.subprocess.run", side_effect=fake_run),
    ):
        batched = detector._run_ocr_batch(many_frames, batch_size=80)
    assert calls == [80, 5]
    assert len(batched) == 85


def test_privacy_detector_scan_video_merges_windows_and_generates_ffmpeg_filter(tmp_path):
    dummy_vid = tmp_path / "gameplay.mp4"
    dummy_vid.write_bytes(b"\x00\x01")
    detector = PrivacyDetector(sample_interval_seconds=2.0)

    def fake_extract(video_path, duration, out_dir):
        f1 = out_dir / "priv_00001.jpg"
        f2 = out_dir / "priv_00002.jpg"
        f3 = out_dir / "priv_00003.jpg"
        for f in (f1, f2, f3):
            f.write_bytes(b"jpg")
        return [(4.0, f1), (6.0, f2), (30.0, f3)]

    with (
        patch.object(detector, "_probe_video_geometry", return_value=(1920, 1080, 60.0)),
        patch.object(detector, "_extract_scan_frames", side_effect=fake_extract),
        patch.object(
            detector,
            "_run_ocr_batch",
            side_effect=lambda paths: {
                str(paths[0].resolve()): "WhatsApp message from Alex",
                str(paths[1].resolve()): "WhatsApp message from Alex",
                str(paths[2].resolve()): "adistar656 INVENTORY SKILLS",
            },
        ),
    ):
        boxes = detector.scan_video(dummy_vid)

    # Adjacent detections at t=4s and t=6s merge into a single contiguous redaction box
    assert len(boxes) == 1
    assert boxes[0].start_time == 2.5
    assert boxes[0].end_time == 10.0
    assert "messaging_app" in boxes[0].reason
    assert boxes[0].y == 0

    ffmpeg_filter = detector.generate_ffmpeg_blur_filter(boxes)
    assert "drawbox=" in ffmpeg_filter
    assert "between(t,2.5,10.0)" in ffmpeg_filter
    assert detector.generate_ffmpeg_blur_filter([]) == ""
    assert bool(detector.generate_ffmpeg_blur_filter([])) is False


def test_ad_detector_covers_fintech_and_long_video_sampling():
    assert "groww" in AdDetector.AD_KEYWORDS
    assert "demat" in AdDetector.AD_KEYWORDS
    assert "app store" in AdDetector.AD_KEYWORDS

    detector = AdDetector(gemini_api_key="")
    # Ensure 1800s video scales max_frames above the old hardcoded 60-frame cap
    captured = {}

    def fake_extract(video_path, interval_seconds=2.0, max_frames=60):
        captured["max_frames"] = max_frames
        return []

    with patch.object(detector, "extract_keyframes", side_effect=fake_extract):
        detector.detect_ads_heuristically(Path("dummy.mp4"), 1800.0)
    assert captured["max_frames"] >= 120


def test_expose_player_profile_toggle_controls_metadata_and_comments(monkeypatch, tmp_path):
    settings_default = ProcessingSettings()
    assert settings_default.privacy_scan_enabled is True
    assert settings_default.expose_player_profile is True

    monkeypatch.setenv("EXPOSE_PLAYER_PROFILE", "false")
    monkeypatch.setenv("PRIVACY_REDACT_PLAYER_PROFILE", "true")
    settings_private = ProcessingSettings()
    assert settings_private.expose_player_profile is False
    assert settings_private.privacy_redact_player_profile is True

    client = YouTubeClient()
    meta = client.generate_metadata(video_title="Base Run", events=[], episode_number=165)
    assert "adistar656" not in meta.description
    assert "#9045" not in meta.description
    assert "Stark029" not in meta.description

    mock_yt = MagicMock()
    mock_yt.commentThreads.return_value.insert.return_value.execute.return_value = {"id": "c_1"}
    cid = client.post_engagement_comment(youtube=mock_yt, video_id="vid_1", episode_number=165)
    assert cid == "c_1"
    call_kwargs = mock_yt.commentThreads.return_value.insert.call_args.kwargs
    posted_text = call_kwargs["body"]["snippet"]["topLevelComment"]["snippet"]["textOriginal"]
    assert "#9045" not in posted_text
    assert "Stark029" not in posted_text


def test_weekly_report_distinguishes_scans_from_actual_redactions(tmp_path):
    history_file = tmp_path / "history.json"
    history_file.write_text(
        json.dumps([
            {
                "job_id": "j1",
                "timestamp": "2026-12-04T10:00:00+00:00",
                "status": "SUCCESS",
                "details": {
                    "duration_seconds": 600,
                    "privacy_scanned": True,
                    "privacy_redacted": False,
                    "privacy_redactions_count": 0,
                },
            },
            {
                "job_id": "j2",
                "timestamp": "2026-12-04T12:00:00+00:00",
                "status": "SUCCESS",
                "details": {
                    "duration_seconds": 600,
                    "privacy_scanned": True,
                    "privacy_redacted": True,
                    "privacy_redactions_count": 2,
                },
            },
        ]),
        encoding="utf-8",
    )
    gen = WeeklyReportGenerator(history_file=history_file, reports_dir=tmp_path)
    with patch("src.notifications.report_generator.ChannelGrowthMonitor") as m_mon:
        m_mon.return_value.compile_digest.return_value = {}
        summary = gen.compile_weekly_summary(days=7)

    pipe = summary["pipeline_metrics"]
    assert pipe["privacy_scanned_count"] == 2
    assert pipe["privacy_redacted_count"] == 1
