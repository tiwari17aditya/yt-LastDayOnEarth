"""Phase 2 tests: independent zone-splitter workflow YAML, triggers, and ZoneCronRunner isolation."""

from pathlib import Path
from unittest.mock import patch

import yaml

from src.config import get_settings
from src.processor.zone_runner import BaseZoneCronRunner, ZoneCronRunner


def test_zone_splitter_workflow_yaml_isolated_from_main_pipeline():
    """Verify zone_splitter_pipeline.yml uses separate concurrency, Drive folder, cron, and ledger."""
    main_wf = yaml.safe_load(Path(".github/workflows/scheduled_pipeline.yml").read_text(encoding="utf-8"))
    zone_wf = yaml.safe_load(Path(".github/workflows/zone_splitter_pipeline.yml").read_text(encoding="utf-8"))

    # Note: PyYAML parses unquoted `on:` as boolean True key in YAML 1.1
    on_block = zone_wf.get("on") or zone_wf.get(True)
    main_on = main_wf.get("on") or main_wf.get(True)
    assert "schedule" in on_block
    assert "workflow_dispatch" in on_block

    # Separate concurrency group so neither workflow blocks/cancels the other
    assert zone_wf["concurrency"]["group"] != main_wf["concurrency"]["group"]
    assert zone_wf["concurrency"]["cancel-in-progress"] is False

    # Staggered cron times differ from main pipeline
    zone_crons = {c["cron"] for c in on_block["schedule"]}
    main_crons = {c["cron"] for c in main_on["schedule"]}
    assert zone_crons.isdisjoint(main_crons)

    steps = zone_wf["jobs"]["zone-split-and-render"]["steps"]
    install_step = next(s for s in steps if "Install FFmpeg" in s["name"])
    assert "tesseract-ocr" in install_step["run"]

    exec_step = next(s for s in steps if "Execute Scheduled Zone Splitter Cron" in s["name"])
    env = exec_step["env"]
    assert env["GDRIVE_ZONE_INPUT_FOLDER_NAME"] == "ZoneInput"
    assert env["ZONE_HISTORY_FILE"] == "data/zone_history.json"
    assert env["ZONE_LOCK_FILE"] == "data/.zone_processing_lock.json"
    assert env["YOUTUBE_PRIVACY_STATUS"] == "private"
    assert env["YOUTUBE_SCHEDULED_PUBLISH"] == "true"
    assert "--upload" in exec_step["run"]

    persist_step = next(s for s in steps if "Persist Isolated Zone History & Publishing Queue" in s["name"])
    assert "data/zone_history.json" in persist_step["run"]
    assert "data/publishing_queue.json" in persist_step["run"]
    assert "data/series_tracker.json" not in persist_step["run"]


def test_zone_cron_runner_dry_run_and_isolated_state(tmp_path):
    """ZoneCronRunner inspects ZoneInput cleanly and never touches main history or deletes source."""
    settings = get_settings()
    settings.processing.temp_dir = tmp_path / "temp"
    settings.zone_splitting.output_dir = tmp_path / "zone_splits"
    settings.zone_splitting.zone_history_file = tmp_path / "zone_history.json"
    settings.zone_splitting.zone_lock_file = tmp_path / ".zone_lock.json"

    runner = ZoneCronRunner(settings=settings)
    assert isinstance(runner, BaseZoneCronRunner)

    with patch("src.processor.zone_runner.GoogleDriveClient") as mock_drive_cls:
        mock_drive = mock_drive_cls.return_value
        mock_drive.list_pending_videos.return_value = [
            {"id": "FILE_123", "name": "multi_zone_rec.mp4", "size": 524288000, "md5Checksum": "abc"}
        ]
        rc = runner.run(dry_run=True, limit=1)

    assert rc == 0
    mock_drive_cls.assert_called_once_with(
        input_folder_name=settings.drive.zone_input_folder_name,
        processed_folder_name=settings.drive.zone_processed_folder_name,
    )
    mock_drive.download_video.assert_not_called()
    mock_drive.delete_video.assert_not_called()


def test_zone_cron_runner_explicit_file_id_runs_locally_without_moving_drive_file(tmp_path):
    """Targeting explicit drive_file_id runs packaging, updates zone_history.json, and keeps Drive source."""
    settings = get_settings()
    settings.processing.temp_dir = tmp_path / "temp"
    settings.processing.temp_dir.mkdir(parents=True, exist_ok=True)
    settings.zone_splitting.output_dir = tmp_path / "zone_splits"
    settings.zone_splitting.zone_history_file = tmp_path / "zone_history.json"
    settings.zone_splitting.zone_lock_file = tmp_path / ".zone_lock.json"

    runner = ZoneCronRunner(settings=settings)

    with (
        patch("src.processor.zone_runner.GoogleDriveClient") as mock_drive_cls,
        patch("src.processor.zone_runner.SubtitleGenerator") as mock_sub_cls,
        patch("src.processor.zone_runner.MotionDetector") as mock_md_cls,
        patch("src.processor.zone_runner.ZonePackager") as mock_pkg_cls,
    ):
        mock_drive = mock_drive_cls.return_value
        mock_drive.service.files.return_value.get.return_value.execute.return_value = {
            "id": "DRV_99",
            "name": "farm_run.mp4",
            "size": "104857600",
            "md5Checksum": "deadbeef",
        }

        def fake_dl(file_id, destination_path):
            Path(destination_path).write_bytes(b"mp4")
            return Path(destination_path)

        mock_drive.download_file_by_id.side_effect = fake_dl
        mock_sub_cls.return_value.get_video_duration.return_value = 420.0
        mock_sub_cls.return_value.analyze_events.return_value = []
        mock_md_cls.return_value.detect_idle_segments.return_value = []
        mock_pkg_cls.return_value.package_segments.return_value = [
            {"zone_name": "Crooked Creek Farm", "duration": 200.0, "youtube_url": "N/A (Local execution)"}
        ]

        rc = runner.run(dry_run=False, upload=False, drive_file_id="DRV_99")

    assert rc == 0
    mock_drive.mark_as_processed.assert_not_called()
    mock_drive.delete_video.assert_not_called()
    assert settings.zone_splitting.zone_history_file.exists()
    assert "farm_run.mp4" in settings.zone_splitting.zone_history_file.read_text(encoding="utf-8")


def test_zone_cron_runner_skips_cleanly_when_lock_is_held(tmp_path):
    """Overlapping zone trigger returns 0 gracefully when zone lock is already held."""
    settings = get_settings()
    settings.zone_splitting.zone_lock_file = tmp_path / ".zone_lock.json"

    runner = ZoneCronRunner(settings=settings)
    with patch("src.processor.zone_runner.ProcessingLock") as mock_lock_cls:
        mock_lock_cls.return_value.acquire.return_value = False
        rc = runner.run(dry_run=False)

    assert rc == 0
