"""Independent Drive/CLI zone-splitter runner completely isolated from the main pipeline."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
import time

from src.audio.selector import AudioMixer
from src.config import get_settings
from src.exceptions import PipelineError, QuotaExceededError
from src.ingestion.drive_client import GoogleDriveClient
from src.logging_config import get_logger
from src.processor.motion_detector import MotionDetector
from src.processor.thumbnail_generator import ThumbnailGenerator
from src.processor.video_processor import VideoProcessor
from src.processor.zone_packager import ZonePackager
from src.publisher.multi_publisher import MultiPlatformPublisher
from src.publisher.queue_manager import PublishingQueueManager
from src.publisher.title_manager import TitleManager
from src.publisher.youtube_client import YouTubeClient, is_quota_exceeded_error
from src.storage.history_tracker import HistoryTracker
from src.storage.processing_lock import ProcessingLock
from src.subtitles.event_analyzer import SubtitleGenerator

logger = get_logger(component="ZoneCronRunner")


class BaseZoneCronRunner(ABC):
    """Abstract interface for independent remote/Drive zone-splitting cron execution."""

    @abstractmethod
    def run(
        self,
        dry_run: bool = False,
        limit: int = 1,
        upload: bool = False,
        force: bool = False,
        drive_file_id: Optional[str] = None,
        min_seconds: Optional[float] = None,
        max_zones: Optional[int] = None,
        trim_idle: bool = True,
    ) -> int:
        """Execute one isolated zone-splitter batch cycle and return exit code."""


class ZoneCronRunner(BaseZoneCronRunner):
    """Runs zone segmentation independently of `run_drive_cron` with zero resource overlap."""

    def __init__(self, settings: Optional[Any] = None) -> None:
        self.settings = settings or get_settings()

    def _resolve_pending_targets(
        self,
        drive_client: GoogleDriveClient,
        drive_file_id: Optional[str],
        tracker: HistoryTracker,
        force: bool,
        limit: int,
    ) -> List[Dict[str, Any]]:
        """Collect target Drive file(s) either by explicit ID or from dedicated ZoneInput folder."""
        if drive_file_id:
            if not drive_client.service:
                drive_client.connect()
            meta = (
                drive_client.service.files()
                .get(fileId=drive_file_id, fields="id, name, size, md5Checksum, mimeType")
                .execute()
            )
            return [{
                "id": meta.get("id", drive_file_id),
                "name": meta.get("name", f"{drive_file_id}.mp4"),
                "size": int(meta.get("size") or 0),
                "md5Checksum": meta.get("md5Checksum"),
                "explicit_id": True,
            }]

        pending = drive_client.list_pending_videos()
        filtered: List[Dict[str, Any]] = []
        for item in pending:
            if not force and tracker.is_duplicate(item["name"], md5_checksum=item.get("md5Checksum")):
                logger.info(f"Skipping already zone-processed Drive file: {item['name']}")
                continue
            filtered.append({**item, "explicit_id": False})
            if len(filtered) >= max(1, limit):
                break
        return filtered

    def run(
        self,
        dry_run: bool = False,
        limit: int = 1,
        upload: bool = False,
        force: bool = False,
        drive_file_id: Optional[str] = None,
        min_seconds: Optional[float] = None,
        max_zones: Optional[int] = None,
        trim_idle: bool = True,
    ) -> int:
        """Poll `ZoneInput` (or targeted `drive_file_id`), trim idles, and split zones cleanly."""
        zs_cfg = self.settings.zone_splitting
        if min_seconds is not None:
            zs_cfg.min_segment_seconds = float(min_seconds)
        if max_zones is not None:
            zs_cfg.max_zone_videos_per_episode = int(max_zones)

        lock = ProcessingLock(lock_file=zs_cfg.zone_lock_file)
        job_id = f"zone_cron_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
        if not lock.acquire(job_id=job_id):
            logger.warning(
                "Dedicated zone-splitter lock held by active job; skipping overlapping trigger.",
                extra_data={
                    "operation": "zone_cron.acquire_lock",
                    "component": "ZoneCronRunner",
                    "file": str(zs_cfg.zone_lock_file),
                    "root_cause": "zone lock already held",
                    "recovery_action": "skip trigger cleanly without affecting main pipeline",
                    "status": "skipped",
                },
            )
            return 0

        try:
            if upload and not dry_run and not force:
                from src.main import is_in_quota_cooldown

                if is_in_quota_cooldown():
                    logger.info("YouTube API daily quota cooldown active; skipping zone-cron uploads cleanly.")
                    return 0

            drive_client = GoogleDriveClient(
                input_folder_name=self.settings.drive.zone_input_folder_name,
                processed_folder_name=self.settings.drive.zone_processed_folder_name,
            )
            drive_client.connect()

            queue_mgr = (
                PublishingQueueManager(queue_file=self.settings.youtube.publishing_queue_file)
                if upload and getattr(self.settings.youtube, "scheduled_publish", True)
                else None
            )
            if upload and not dry_run and queue_mgr:
                try:
                    yt_sync = YouTubeClient(
                        client_secrets_file=self.settings.youtube.client_secrets_file,
                        token_file=self.settings.youtube.token_file,
                        playlist_title=self.settings.youtube.playlist_title,
                        queue_manager=queue_mgr,
                    )
                    yt_sync_service = yt_sync.get_youtube_service()
                    queue_mgr.sync_queue_status(youtube_service=yt_sync_service)
                    if yt_sync_service:
                        queue_mgr.backfill_pending_comments(
                            yt_client=yt_sync,
                            youtube_service=yt_sync_service,
                            max_per_run=5,
                        )
                except Exception as sync_err:
                    logger.warning(
                        f"Zone queue status sync/backfill skipped cleanly ({sync_err})",
                        extra_data={
                            "operation": "zone_cron.sync_queue",
                            "component": "ZoneCronRunner",
                            "file": str(self.settings.youtube.publishing_queue_file),
                            "root_cause": str(sync_err),
                            "recovery_action": "proceed with cached local queue",
                            "status": "degraded",
                        },
                    )

            tracker = HistoryTracker(history_file=zs_cfg.zone_history_file)
            targets = self._resolve_pending_targets(
                drive_client=drive_client,
                drive_file_id=drive_file_id,
                tracker=tracker,
                force=force,
                limit=limit,
            )
            if not targets:
                logger.info(
                    f"No new recordings found in Drive folder '{self.settings.drive.zone_input_folder_name}'. Zone cron complete."
                )
                return 0

            if dry_run:
                logger.info(f"[ZONE DRY RUN] Found {len(targets)} candidate recording(s):")
                for item in targets:
                    size_mb = float(item.get("size") or 0) / (1024 * 1024)
                    logger.info(f" - {item['name']} ({size_mb:.1f} MB, id={item['id']})")
                return 0

            sub_engine = SubtitleGenerator(
                gemini_api_key=self.settings.gemini.api_key,
                model_name=self.settings.gemini.model,
            )
            title_mgr = TitleManager(
                tracker_file=self.settings.youtube.series_tracker_file,
                episode_numbering=self.settings.youtube.episode_numbering,
            )
            yt_client = YouTubeClient(
                client_secrets_file=self.settings.youtube.client_secrets_file,
                token_file=self.settings.youtube.token_file,
                privacy_status=self.settings.youtube.privacy_status,
                playlist_title=self.settings.youtube.playlist_title,
                title_manager=title_mgr,
                gemini_api_key=self.settings.gemini.api_key,
                gemini_model=self.settings.gemini.model,
                queue_manager=queue_mgr,
            )
            publisher = MultiPlatformPublisher(youtube_client=yt_client)
            packager = ZonePackager()

            started_at = time.monotonic()
            max_runtime = int(getattr(zs_cfg, "max_cloud_runtime_seconds", 14400) or 14400)

            for idx, item in enumerate(targets):
                if idx > 0 and max_runtime > 0 and (time.monotonic() - started_at) >= max_runtime:
                    logger.warning("Zone runner cloud budget reached before starting next file; exiting cleanly.")
                    break

                file_id = item["id"]
                file_name = item["name"]
                local_raw = self.settings.processing.temp_dir / file_name
                working_video = local_raw
                trimmed_temp: Optional[Path] = None

                try:
                    if item.get("explicit_id"):
                        drive_client.download_file_by_id(file_id=file_id, destination_path=local_raw)
                    else:
                        drive_client.download_video(file_id=file_id, destination_path=local_raw)

                    duration = sub_engine.get_video_duration(working_video)
                    events = sub_engine.analyze_events(working_video)

                    if trim_idle and getattr(self.settings.processing, "remove_idle_segments", True):
                        try:
                            motion = MotionDetector(
                                temp_dir=self.settings.processing.temp_dir,
                                fast_stream_copy=getattr(self.settings.processing, "motion_fast_stream_copy", True),
                            )
                            idle_segs = motion.detect_idle_segments(
                                video_path=working_video,
                                min_idle_duration=getattr(self.settings.processing, "min_idle_duration", 15.0),
                                motion_threshold=getattr(self.settings.processing, "idle_motion_threshold", 0.015),
                            )
                            if idle_segs:
                                candidate = self.settings.processing.temp_dir / f"{local_raw.stem}_zone_active{local_raw.suffix}"
                                working_video = motion.remove_idle_segments(
                                    input_video=working_video,
                                    idle_segments=idle_segs,
                                    output_video=candidate,
                                )
                                if working_video != local_raw and working_video.exists():
                                    trimmed_temp = working_video
                                    events = motion.adjust_event_timestamps(events, idle_segs)
                                    duration = sub_engine.get_video_duration(working_video)
                        except Exception as idle_err:
                            logger.warning(
                                f"Zone cron idle trim degraded ({idle_err}); continuing with raw input",
                                extra_data={
                                    "operation": "zone_cron.trim_idle",
                                    "component": "ZoneCronRunner",
                                    "file": str(local_raw),
                                    "root_cause": str(idle_err),
                                    "recovery_action": "use raw downloaded clip without idle trim",
                                    "status": "degraded",
                                },
                            )
                            working_video = local_raw

                    results = packager.package_segments(
                        source_video_path=working_video,
                        episode_number=title_mgr.get_current_episode(),
                        main_youtube_url="",
                        events=events,
                        video_duration=duration,
                        settings=self.settings,
                        processor=VideoProcessor(output_dir=zs_cfg.output_dir),
                        audio_mixer=AudioMixer(library_path=self.settings.processing.music_library_file),
                        thumbnail_gen=ThumbnailGenerator(
                            output_dir=zs_cfg.output_dir,
                            stitch_min_episode=self.settings.stitch.thumbnail_min_episode,
                        ),
                        publisher=publisher,
                        queue_mgr=queue_mgr,
                        local_only=not upload,
                        uploaded_to_youtube=bool(upload),
                    )

                    tracker.record_job(
                        job_id=f"{job_id}_{idx + 1}",
                        input_filename=file_name,
                        output_filename=f"{len(results)}_zone_cuts",
                        status="SUCCESS",
                        youtube_url=results[0].get("youtube_url", "") if results else "",
                        details={"zones": results, "drive_file_id": file_id},
                        md5_checksum=item.get("md5Checksum"),
                    )

                    if upload and results:
                        self._notify_zone_published(file_name=file_name, results=results)

                    # Preserve caller-supplied file IDs and local dry/non-upload runs untouched on Drive.
                    if upload and not item.get("explicit_id") and any(r.get("video_id") for r in results):
                        try:
                            drive_client.mark_as_processed(file_id)
                        except Exception as mv_err:
                            logger.warning(f"Could not move Drive ZoneInput file to ZoneProcessed: {mv_err}")

                except Exception as err:
                    if isinstance(err, QuotaExceededError) or is_quota_exceeded_error(err):
                        from src.main import set_quota_cooldown

                        set_quota_cooldown()
                        logger.warning(
                            "YouTube quota exhausted during zone-cron; stopping cleanly.",
                            extra_data={
                                "operation": "zone_cron.process_file",
                                "component": "ZoneCronRunner",
                                "file": file_name,
                                "root_cause": str(err),
                                "recovery_action": "preserve Drive source and retry next scheduled run",
                                "status": "quota_exhausted",
                            },
                        )
                        return 0
                    err_details = {
                        "operation": "zone_cron.process_file",
                        "component": "ZoneCronRunner",
                        "file": file_name,
                        "root_cause": str(err),
                        "recovery_action": "check zone logs and inspect source video",
                        "status": "FAILED",
                    }
                    logger.error(
                        f"Zone cron processing failed for '{file_name}': {err}",
                        extra_data=err_details,
                    )
                    self._notify_zone_failure(file_name=file_name, error_details=err_details)
                    return 1
                finally:
                    if trimmed_temp and trimmed_temp.exists():
                        trimmed_temp.unlink(missing_ok=True)
                    if local_raw.exists():
                        local_raw.unlink(missing_ok=True)

            return 0
        except Exception as fatal_err:
            err_payload = (
                fatal_err.to_dict()
                if isinstance(fatal_err, PipelineError)
                else {
                    "operation": "zone_cron.run",
                    "component": "ZoneCronRunner",
                    "file": str(zs_cfg.zone_history_file),
                    "root_cause": str(fatal_err),
                    "recovery_action": "verify Drive credentials and workflow configuration",
                    "status": "FAILED",
                }
            )
            logger.critical(f"Fatal error in ZoneCronRunner: {fatal_err}", extra_data=err_payload, exc_info=True)
            self._notify_zone_failure(file_name="Zone Cron Authentication / Connection", error_details=err_payload)
            return 1
        finally:
            lock.release()

    def _get_notifier(self) -> Any:
        """Reuse central notification factory lazily without creating import cycles."""
        from src.main import get_notifier

        return get_notifier(self.settings)

    def _notify_zone_published(self, file_name: str, results: List[Dict[str, Any]]) -> None:
        """Send separate per-zone publishing email notification via Gmail/SMTP."""
        try:
            notifier = self._get_notifier()
            today_str = datetime.now(timezone.utc).strftime("%d/%m/%Y")
            for res in results:
                yt_url = str(res.get("youtube_url", "") or "")
                if not yt_url.startswith("http"):
                    continue
                shorts_list = res.get("shorts") or []
                short_url = shorts_list[0].get("youtube_url", "") if shorts_list else ""
                notifier.send_zone_published_notification(
                    zone_name=res.get("zone_name", "Zone"),
                    video_title=res.get("title", res.get("zone_name", "Zone Cut")),
                    youtube_url=yt_url,
                    processing_date=today_str,
                    details={
                        "duration_seconds": res.get("duration", 0),
                        "playlist_title": res.get("playlist_title", ""),
                        "scheduled_release": res.get("scheduled_publish_time_ist", "Scheduled"),
                        "privacy_status": res.get("privacy_status", "private"),
                        "short_youtube_url": short_url,
                        "source_recording": file_name,
                    },
                )
        except Exception as exc:
            logger.warning(
                f"Zone publishing email notification skipped ({exc})",
                extra_data={
                    "operation": "notify_zone_published",
                    "component": "ZoneCronRunner",
                    "file": file_name,
                    "root_cause": str(exc),
                    "recovery_action": "verify Gmail/SMTP notification settings",
                    "status": "degraded",
                },
            )

    def _notify_zone_failure(self, file_name: str, error_details: Dict[str, Any]) -> None:
        """Dispatch Zone Pipeline error alert email safely."""
        try:
            notifier = self._get_notifier()
            notifier.send_failure_notification(
                video_title=f"[ZONE] {file_name}",
                error_details=error_details,
            )
        except Exception as exc:
            logger.warning(f"Zone failure email alert skipped: {exc}")
