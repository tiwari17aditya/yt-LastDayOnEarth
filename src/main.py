"""Main entry point and orchestrator for the Last Day on Earth video pipeline."""

import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from src.config import get_settings
from src.logging_config import get_logger
from src.exceptions import (
    PipelineError,
    IngestionError,
    VideoProcessingError,
    PublishingError,
    QuotaExceededError,
)

def is_in_quota_cooldown(cooldown_file: Optional[Path] = None) -> bool:
    """Checks whether the daily YouTube API quota is currently marked as exhausted."""
    if cooldown_file is None:
        try:
            cooldown_file = get_settings().processing.temp_dir / "quota_cooldown.json"
        except Exception:
            cooldown_file = Path("temp/quota_cooldown.json")
    if cooldown_file.exists():
        try:
            data = json.loads(cooldown_file.read_text(encoding="utf-8"))
            today_str = datetime.now().strftime("%Y-%m-%d")
            return data.get("date") == today_str
        except Exception:
            pass
    return False


def set_quota_cooldown(cooldown_file: Optional[Path] = None) -> None:
    """Persists quota exhaustion cooldown marker for today."""
    if cooldown_file is None:
        try:
            cooldown_file = get_settings().processing.temp_dir / "quota_cooldown.json"
        except Exception:
            cooldown_file = Path("temp/quota_cooldown.json")
    cooldown_file.parent.mkdir(parents=True, exist_ok=True)
    today_str = datetime.now().strftime("%Y-%m-%d")
    try:
        cooldown_file.write_text(json.dumps({"date": today_str, "marked_at": datetime.now().isoformat()}, indent=2), encoding="utf-8")
    except Exception as e:
        logger.warning(f"Could not persist quota cooldown marker: {e}")


def clear_quota_cooldown(cooldown_file: Optional[Path] = None) -> None:
    """Clears the quota exhaustion cooldown marker."""
    if cooldown_file is None:
        try:
            cooldown_file = get_settings().processing.temp_dir / "quota_cooldown.json"
        except Exception:
            cooldown_file = Path("temp/quota_cooldown.json")
    if cooldown_file.exists():
        try:
            cooldown_file.unlink()
        except Exception:
            pass


def calculate_file_md5(file_path: Path) -> str:
    """Calculates MD5 hash for a local file to ensure reliable duplicate detection."""
    hasher = hashlib.md5()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()
from src.privacy.detector import PrivacyDetector
from src.privacy.ad_detector import AdDetector
from src.processor.ad_remover import AdRemover
from src.subtitles.event_analyzer import SubtitleGenerator
from src.audio.selector import AudioMixer
from src.processor.video_processor import VideoProcessor
from src.processor.thumbnail_generator import ThumbnailGenerator
from src.publisher.youtube_client import YouTubeClient, is_quota_exceeded_error
from src.publisher.title_manager import TitleManager
from src.publisher.peertube_client import PeerTubeClient
from src.publisher.fediverse_broadcaster import FediverseBroadcaster
from src.publisher.multi_publisher import MultiPlatformPublisher
from src.publisher.queue_manager import PublishingQueueManager
from src.notifications.email_client import EmailNotifier
from src.notifications.gmail_client import GmailNotifier
from src.notifications.report_generator import WeeklyReportGenerator
from src.storage.history_tracker import HistoryTracker
from src.storage.processing_lock import ProcessingLock
from src.ingestion.drive_client import GoogleDriveClient

logger = get_logger(component="PipelineOrchestrator")


class RenderResult(type(Path())):
    """Path subclass returned by run_pipeline carrying YouTube upload verification details."""
    youtube_url: str = ""
    uploaded_to_youtube: bool = False
    video_id: str = ""
    publish_at: Optional[str] = None
    scheduled_slot_ist: Optional[str] = None
    zone_videos: List[Dict[str, Any]] = []


def get_notifier(settings):
    """Instantiates GmailNotifier if configured, with fallback to SMTP EmailNotifier."""
    recipients = settings.gmail.recipients or settings.smtp.recipients
    try:
        gmail_notifier = GmailNotifier(recipients=recipients, sender=settings.gmail.sender)
        return gmail_notifier
    except Exception as e:
        logger.warning(f"Falling back to SMTP notifier: {e}")
        return EmailNotifier(
            host=settings.smtp.host,
            port=settings.smtp.port,
            user=settings.smtp.user,
            password=settings.smtp.password,
            recipients=recipients,
        )


def process_zone_segments_for_episode(
    source_video_path: Path,
    episode_number: Optional[int],
    main_youtube_url: str,
    events: List[Any],
    video_duration: float,
    settings: Any,
    processor: Any,
    audio_mixer: Any,
    thumbnail_gen: Any,
    publisher: Any,
    queue_mgr: Any = None,
    blur_filter: Optional[str] = None,
    local_only: bool = True,
    uploaded_to_youtube: bool = False,
) -> List[Dict[str, Any]]:
    """Extracts, packages, and optionally publishes standalone zone videos & zone Shorts."""
    from src.processor.zone_splitter import ZoneSplitter
    from src.subtitles.event_analyzer import SubtitleGenerator

    zs_cfg = getattr(settings, "zone_splitting", None)
    splitter = ZoneSplitter(
        gemini_api_key=settings.gemini.api_key,
        gemini_model=settings.gemini.model,
        min_segment_seconds=getattr(zs_cfg, "min_segment_seconds", 90.0),
        merge_gap_seconds=getattr(zs_cfg, "merge_gap_seconds", 20.0),
        boundary_pad_seconds=getattr(zs_cfg, "boundary_pad_seconds", 2.0),
        include_event_zones=getattr(zs_cfg, "include_event_zones", True),
        include_resource_zones=getattr(zs_cfg, "include_resource_zones", False),
        max_segments_per_video=getattr(zs_cfg, "max_zone_videos_per_episode", 3),
    )

    segments = splitter.detect_zone_segments(
        video_path=source_video_path,
        events=events,
        video_duration=video_duration,
    )
    if not segments:
        logger.info("ZoneSplitter found no standalone zone segments meeting threshold; skipping.")
        return []

    out_root = Path(getattr(zs_cfg, "output_dir", "data/zone_splits"))
    out_root.mkdir(parents=True, exist_ok=True)
    sub_engine = SubtitleGenerator(gemini_api_key=settings.gemini.api_key, model_name=settings.gemini.model)
    results: List[Dict[str, Any]] = []

    for idx, seg in enumerate(segments, start=1):
        ep_tag = f"ep{episode_number:03d}" if episode_number else "ep"
        clip_stem = f"{ep_tag}_{seg.zone_id}_{idx}"
        raw_clip_path = out_root / f"{clip_stem}_raw.mp4"
        rendered_clip_path = out_root / f"{clip_stem}_rendered.mp4"

        try:
            splitter.extract_zone_clip(
                source_video=source_video_path,
                segment=seg,
                output_path=raw_clip_path,
                preset="ultrafast",
            )

            # Generate fresh subtitles & audio mix for the isolated zone clip
            seg_ass_path = out_root / f"{clip_stem}.ass"
            seg_srt_path = out_root / f"{clip_stem}.srt"
            sub_engine.generate_subtitles(seg.events, seg_ass_path)
            sub_engine.generate_srt(seg.events, seg_srt_path)
            seg_captions = {"en": (seg_srt_path, "English (Gameplay Actions)")}

            seg_audio_track = None
            try:
                seg_bgm_path = out_root / f"{clip_stem}_bgm.m4a"
                seg_audio_track, _ = audio_mixer.create_random_loop_sequence(
                    target_duration=seg.duration,
                    output_path=seg_bgm_path,
                )
            except Exception as audio_err:
                logger.warning(f"Zone clip audio build degraded ({audio_err}); preserving source audio.")
                seg_audio_track = None

            processor.render(
                input_video=raw_clip_path,
                output_video=rendered_clip_path,
                subtitle_file=seg_ass_path if getattr(settings.processing, "burn_in_subtitles", False) else None,
                music_file=seg_audio_track,
                privacy_filter=blur_filter,
                ducking_db=settings.processing.audio_ducking_db,
                preset=settings.processing.video_preset,
                mute_raw_audio=settings.processing.mute_raw_audio,
            )
            if raw_clip_path.exists():
                raw_clip_path.unlink(missing_ok=True)
            if seg_audio_track and Path(seg_audio_track).exists():
                Path(seg_audio_track).unlink(missing_ok=True)

            # Generate dedicated zone thumbnail
            zone_thumb_path = out_root / f"{clip_stem}_thumbnail.jpg"
            try:
                thumbnail_gen.generate_thumbnail(
                    video_path=rendered_clip_path,
                    output_path=zone_thumb_path,
                    events=seg.events,
                    duration=seg.duration,
                    episode_number=episode_number,
                )
            except Exception as te:
                logger.warning(f"Zone thumbnail generation degraded for {seg.zone_name}: {te}")
                zone_thumb_path = None

            zone_publish_at = None
            zone_privacy = settings.youtube.privacy_status
            if not local_only and queue_mgr and getattr(settings.youtube, "scheduled_publish", True):
                slot_utc = queue_mgr.get_next_slot()
                zone_publish_at = slot_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
                zone_privacy = "private"

            zone_meta = splitter.build_zone_metadata(
                segment=seg,
                episode_number=episode_number,
                main_video_url=main_youtube_url,
                thumbnail_path=zone_thumb_path,
                privacy_status=zone_privacy,
                publish_at=zone_publish_at,
                caption_tracks=seg_captions,
            )
            try:
                publisher.export_metadata_json(zone_meta, out_root / f"{clip_stem}_metadata.json")
            except Exception as eme:
                logger.warning(f"Could not export zone metadata JSON for {clip_stem}: {eme}")

            zone_url = "N/A (Local execution)"
            zone_video_id = ""
            if not local_only and uploaded_to_youtube:
                zone_url = publisher.upload_video(rendered_clip_path, zone_meta)
                if zone_url and "youtu" in zone_url:
                    cleaned_id = zone_url.rstrip("/").split("/")[-1].split("?v=")[-1]
                    if cleaned_id and cleaned_id not in ("N/A (Local execution)", "mock_ldoe_video"):
                        zone_video_id = cleaned_id

            # Generate companion Short(s) for this standalone zone clip + route to zone Shorts playlist
            zone_shorts: List[Dict[str, Any]] = []
            shorts_cfg = getattr(settings, "shorts", None)
            if (
                getattr(zs_cfg, "generate_zone_shorts", True)
                and shorts_cfg
                and shorts_cfg.enabled
                and seg.duration >= getattr(shorts_cfg, "min_video_duration_for_shorts", 60.0)
                and rendered_clip_path.exists()
            ):
                from src.processor.shorts_generator import ShortsGenerator
                shorts_gen = ShortsGenerator(output_dir=out_root / "shorts")
                rendered_zone_shorts = shorts_gen.extract_and_render_companion_shorts(
                    source_video_path=rendered_clip_path,
                    video_duration=seg.duration,
                    events=seg.events,
                    episode_number=episode_number,
                    duration=shorts_cfg.duration,
                    max_clips=1,
                    crop_mode=shorts_cfg.crop_mode,
                    burn_captions=shorts_cfg.burn_captions,
                )
                for s_path, v_meta in rendered_zone_shorts:
                    s_url = "N/A (Local execution)"
                    s_vid = ""
                    if not local_only and shorts_cfg.upload_shorts and uploaded_to_youtube:
                        target_s_pl = (
                            seg.shorts_playlist_title
                            if getattr(zs_cfg, "separate_shorts_playlists", True)
                            else shorts_cfg.playlist_title
                        )
                        delay = timedelta(hours=shorts_cfg.schedule_delay_hours)
                        s_pub_at = None
                        if zone_publish_at:
                            s_pub_at = (datetime.fromisoformat(zone_publish_at.replace("Z", "+00:00")) + delay).strftime("%Y-%m-%dT%H:%M:%SZ")
                        elif getattr(settings.youtube, "scheduled_publish", True):
                            s_pub_at = (datetime.now(timezone.utc) + delay).strftime("%Y-%m-%dT%H:%M:%SZ")
                        s_meta = shorts_gen.build_shorts_metadata(
                            headline=v_meta.get("headline", seg.zone_name.upper()),
                            subtitle=v_meta.get("subtitle", f"{seg.zone_name} Highlights"),
                            episode_number=episode_number,
                            main_video_url=zone_url if "http" in zone_url else main_youtube_url,
                            playlist_url=target_s_pl,
                            publish_at=s_pub_at,
                            privacy_status=shorts_cfg.privacy_status,
                            playlist_title=target_s_pl,
                        )
                        s_url = publisher.upload_video(s_path, s_meta)
                        if s_url and "youtu" in s_url:
                            s_vid = s_url.rstrip("/").split("/")[-1].split("?v=")[-1]
                    zone_shorts.append({
                        "path": str(s_path),
                        "youtube_url": s_url,
                        "video_id": s_vid,
                        "playlist_title": (
                            seg.shorts_playlist_title
                            if getattr(zs_cfg, "separate_shorts_playlists", True)
                            else (shorts_cfg.playlist_title if shorts_cfg else "")
                        ),
                    })

            entry = {
                **seg.to_dict(),
                "rendered_path": str(rendered_clip_path),
                "youtube_url": zone_url,
                "video_id": zone_video_id,
                "title": zone_meta.title,
                "shorts": zone_shorts,
            }
            results.append(entry)
            logger.info(
                f"Zone cut '{seg.zone_name}' processed ({seg.duration:.1f}s) -> Playlist: '{seg.playlist_title}'"
            )
        except Exception as ze:
            logger.warning(
                f"Zone segment packaging degraded for '{seg.zone_name}': {ze}",
                extra_data={
                    "operation": "process_zone_segment",
                    "component": "ZoneSplitter",
                    "zone": seg.zone_name,
                    "root_cause": str(ze),
                    "status": "DEGRADED",
                },
            )

    return results


def run_pipeline(
    input_video_path: Path,
    local_only: bool = True,
    force: bool = False,
    delete_input: Optional[bool] = None,
    advance_tracker: bool = False,
    premiere: bool = False,
    split_zones: Optional[bool] = None,
) -> RenderResult:
    """Executes the complete video processing workflow for a single video file."""
    settings = get_settings()
    if delete_input is None:
        delete_input = settings.processing.delete_input_after_processing
    logger.info("Initiating video processing workflow", extra_data={"input": str(input_video_path)})

    if not input_video_path.exists():
        logger.error(f"Input file not found: {input_video_path}")
        raise IngestionError(
            operation="validate_input",
            root_cause=f"Input video file does not exist: {input_video_path}",
            recovery_action="Ensure the specified video path exists before execution.",
            file_path=str(input_video_path),
        )

    if not input_video_path.is_file() or input_video_path.stat().st_size == 0:
        logger.error(f"Input file is empty or invalid: {input_video_path}")
        raise IngestionError(
            operation="validate_input",
            root_cause=f"Input video file is 0 bytes or not a regular file: {input_video_path}",
            recovery_action="Verify video recording was completed successfully.",
            file_path=str(input_video_path),
        )

    # Initialize subsystems
    privacy_guard = PrivacyDetector()
    ad_detector = AdDetector(
        gemini_api_key=settings.gemini.api_key or "",
        gemini_model=settings.gemini.model,
        min_ad_duration=getattr(settings.processing, "min_ad_duration", 4.0),
        max_ad_duration=getattr(settings.processing, "max_ad_duration", 120.0),
    )
    ad_remover = AdRemover(output_dir=settings.processing.temp_dir)
    subtitle_engine = SubtitleGenerator(gemini_api_key=settings.gemini.api_key or "", model_name=settings.gemini.model)
    audio_mixer = AudioMixer(library_path=settings.processing.music_library_file)
    processor = VideoProcessor(output_dir=settings.processing.output_dir)
    title_mgr = TitleManager(
        tracker_file=settings.youtube.series_tracker_file,
        series_name=settings.youtube.series_title,
        series_prefix=settings.youtube.series_prefix,
        title_style=settings.youtube.title_style,
        episode_numbering=settings.youtube.episode_numbering,
        max_title_length=getattr(settings.youtube, "max_title_length", 55),
        anti_repetition_lookback=getattr(settings.youtube, "anti_repetition_lookback", 30),
        sync_youtube=settings.youtube.sync_episode_with_youtube,
    )
    thumbnail_gen = ThumbnailGenerator(
        output_dir=settings.processing.output_dir,
        stitch_min_episode=getattr(getattr(settings, "stitch", None), "thumbnail_min_episode", 167),
    )
    queue_mgr = (
        PublishingQueueManager(queue_file=settings.youtube.publishing_queue_file)
        if getattr(settings.youtube, "scheduled_publish", True)
        else None
    )
    youtube_pub = YouTubeClient(
        client_secrets_file=settings.youtube.client_secrets_file,
        token_file=settings.youtube.token_file,
        privacy_status=settings.youtube.privacy_status,
        playlist_title=settings.youtube.playlist_title,
        title_manager=title_mgr,
        gemini_api_key=settings.gemini.api_key,
        gemini_model=settings.gemini.model,
        queue_manager=queue_mgr,
    )

    peertube_pub = (
        PeerTubeClient(
            instance_url=settings.peertube.instance_url,
            username=settings.peertube.username,
            password=settings.peertube.password,
            client_id=settings.peertube.client_id,
            client_secret=settings.peertube.client_secret,
            access_token=settings.peertube.access_token,
            channel_name=settings.peertube.channel_name,
            privacy_status=settings.peertube.privacy_status,
        )
        if settings.peertube.enabled
        else None
    )

    fediverse_broadcaster = (
        FediverseBroadcaster(
            mastodon_instance=settings.fediverse.mastodon_instance,
            mastodon_access_token=settings.fediverse.mastodon_access_token,
            lemmy_instance=settings.fediverse.lemmy_instance,
            lemmy_auth_token=settings.fediverse.lemmy_auth_token,
            lemmy_community_id=settings.fediverse.lemmy_community_id,
        )
        if settings.fediverse.enabled
        else None
    )

    publisher = MultiPlatformPublisher(
        youtube_client=youtube_pub,
        peertube_client=peertube_pub,
        fediverse_broadcaster=fediverse_broadcaster,
        enable_peertube=settings.peertube.enabled,
        enable_fediverse_broadcast=settings.fediverse.enabled,
    )

    # Pre-flight quota check when publishing to YouTube
    if not local_only and not publisher.check_quota_available():
        set_quota_cooldown()
        raise QuotaExceededError(
            operation="preflight_quota_check",
            root_cause="YouTube Data API daily quota limit (10,000 units) currently exhausted.",
            recovery_action="Wait for quota reset at midnight PST (07:00 UTC). Video preserved in Drive.",
            file_path=str(input_video_path),
        )

    notifier = get_notifier(settings)
    tracker = HistoryTracker(history_file=settings.processing.history_file)

    # Duplicate input detection
    file_md5 = calculate_file_md5(input_video_path)
    if not force and tracker.is_duplicate(input_video_path.name, md5_checksum=file_md5):
        logger.warning(
            f"Input video '{input_video_path.name}' (MD5: {file_md5}) was already successfully processed. "
            f"Skipping duplicate execution. (Use --force to reprocess)"
        )
        output_path = processor.get_output_path(input_video_path.name)
        return output_path

    try:
        # Step 0: In-Game Mobile Advertisement Detection & Excision
        working_video_path = input_video_path
        detected_ads = []
        if getattr(settings.processing, "remove_ads", True):
            try:
                logger.info("Step 0/6: Scanning video for in-game advertisements...")
                detected_ads = ad_detector.detect_ads(input_video_path)
                if detected_ads:
                    logger.info(f"Detected {len(detected_ads)} in-game advertisement(s). Excising commercials...")
                    clean_output_path = settings.processing.temp_dir / f"{input_video_path.stem}_clean{input_video_path.suffix}"
                    working_video_path = ad_remover.remove_ads(
                        input_video=input_video_path,
                        ad_segments=detected_ads,
                        output_video=clean_output_path,
                    )
                    logger.info(f"Clean video ready for downstream processing: {working_video_path}")
            except Exception as ade:
                logger.warning(
                    f"Ad detection/removal degraded: {ade}. Proceeding with original video.",
                    extra_data={
                        "operation": "remove_ads",
                        "component": "AdDetector",
                        "file": str(input_video_path),
                        "root_cause": str(ade),
                        "status": "DEGRADED",
                    },
                )
                working_video_path = input_video_path

        # Step 0b: Inactive / Idle Gameplay Motion Trimming
        if getattr(settings.processing, "remove_idle_segments", True):
            pre_idle_path = working_video_path
            try:
                logger.info("Step 0b/6: Scanning video for idle/frozen gameplay intervals...")
                from src.processor.motion_detector import MotionDetector
                motion_detector = MotionDetector(temp_dir=settings.processing.temp_dir)
                idle_segments = motion_detector.detect_idle_segments(
                    video_path=working_video_path,
                    min_idle_duration=getattr(settings.processing, "min_idle_duration", 7.0),
                    motion_threshold=getattr(settings.processing, "idle_motion_threshold", 0.015),
                )
                if idle_segments:
                    logger.info(f"Detected {len(idle_segments)} inactivity segment(s). Trimming motionless footage...")
                    active_output_path = settings.processing.temp_dir / f"{working_video_path.stem}_active{working_video_path.suffix}"
                    trimmed_video = motion_detector.remove_idle_segments(
                        input_video=working_video_path,
                        idle_segments=idle_segments,
                        output_video=active_output_path,
                    )
                    # Free prior intermediate file if ad-cleaner created one
                    if pre_idle_path != input_video_path and pre_idle_path.exists():
                        try:
                            pre_idle_path.unlink()
                        except Exception:
                            pass
                    working_video_path = trimmed_video
                    logger.info(f"Active gameplay video ready for downstream processing: {working_video_path}")
            except Exception as ide:
                working_video_path = pre_idle_path
                logger.warning(
                    f"Idle motion trimming degraded: {ide}. Proceeding with current video.",
                    extra_data={
                        "operation": "remove_idle_segments",
                        "component": "MotionDetector",
                        "file": str(working_video_path),
                        "root_cause": str(ide),
                        "status": "DEGRADED",
                    },
                )

        # Step 1: Privacy Protection (Redacting sensitive popups, preserving username & chat)
        blur_filter = None
        try:
            logger.info("Step 1/6: Scanning for sensitive personal data")
            bboxes = privacy_guard.scan_video(working_video_path)
            blur_filter = privacy_guard.generate_ffmpeg_blur_filter(bboxes)
            logger.info(f"Generated privacy filter: {blur_filter}")
        except Exception as pe:
            logger.warning(
                f"Privacy scan degraded: {pe}. Proceeding without frame blur.",
                extra_data={
                    "operation": "privacy_scan",
                    "component": "PrivacyDetector",
                    "file": str(working_video_path),
                    "root_cause": str(pe),
                    "recovery_action": "Check easyocr dependencies; continuing execution without redaction.",
                    "status": "DEGRADED",
                },
            )
            blur_filter = None

        # Step 2: Gameplay Context & Subtitle Generation (Sleek 1-sec action cues)
        sub_path = None
        caption_tracks = {}
        events = []
        try:
            logger.info("Step 2/6: Analyzing gameplay events and generating action cues")
            events = subtitle_engine.analyze_events(working_video_path)
            settings.processing.temp_dir.mkdir(parents=True, exist_ok=True)
            sub_path = settings.processing.temp_dir / f"{input_video_path.stem}.ass"
            srt_path = settings.processing.temp_dir / f"{input_video_path.stem}.srt"
            subtitle_engine.generate_subtitles(events, sub_path)
            subtitle_engine.generate_srt(events, srt_path)
            caption_tracks["en"] = (srt_path, "English (Gameplay Actions)")
            logger.info(f"Subtitles generated: ASS at {sub_path}, SRT CC at {srt_path}")
        except Exception as se:
            logger.warning(
                f"Subtitle generation degraded: {se}. Using fallback event markers.",
                extra_data={
                    "operation": "subtitle_generation",
                    "component": "SubtitleEngine",
                    "file": str(working_video_path),
                    "root_cause": str(se),
                    "recovery_action": "Check Gemini API quota or network connection. Using default events.",
                    "status": "DEGRADED",
                },
            )
            from src.subtitles.event_analyzer import GameplayEvent
            events = [
                GameplayEvent(0.0, 5.0, "nav", "Entering Wasteland Base"),
                GameplayEvent(30.0, 35.0, "craft", "Workshop & Inventory Management"),
                GameplayEvent(90.0, 95.0, "defense", "Perimeter Defense & Survival Run"),
            ]
            sub_path = None

        # Step 3: Soothing Royalty-Free Music Looping (Random tracks until video ends)
        video_duration = processor.get_video_duration(working_video_path)
        music_file = None
        track_sequence = []
        try:
            logger.info("Step 3/6: Generating randomized soothing royalty-free background audio loop")
            stitched_audio_path = settings.processing.temp_dir / f"{input_video_path.stem}_bgm_loop.m4a"
            music_file, track_sequence = audio_mixer.create_random_loop_sequence(
                target_duration=video_duration,
                output_path=stitched_audio_path,
            )
            logger.info(
                f"Sequenced {len(track_sequence)} random soothing tracks covering {video_duration:.1f}s loop",
                extra_data={"track_titles": [t["title"] for t in track_sequence]},
            )
        except Exception as ae:
            logger.warning(
                f"Audio loop synthesis failed: {ae}. Falling back to default ambient track.",
                extra_data={
                    "operation": "audio_loop_sequence",
                    "component": "AudioMixer",
                    "file": str(input_video_path),
                    "root_cause": str(ae),
                    "recovery_action": "Check config/music_library.json and audio directory. Falling back to default track.",
                    "status": "DEGRADED",
                },
            )
            default_ambient = Path("config/audio/decisions.mp3")
            if default_ambient.exists():
                music_file = default_ambient
                track_sequence = [{
                    "title": "Decisions",
                    "attribution_text": "Music: 'Decisions' by Kevin MacLeod (incompetech.com) Licensed under Creative Commons: By Attribution 4.0 License",
                }]

        # Step 3b: AI Spoken Commentary Walkthrough Integration
        if getattr(settings, "commentary", None) and settings.commentary.enabled:
            try:
                logger.info(
                    "Step 3b/6: Synthesizing AI spoken commentary walkthrough",
                    extra_data={
                        "persona": settings.commentary.persona,
                        "voice": settings.commentary.voice,
                        "include_bgm": settings.commentary.include_bgm,
                    },
                )
                from src.audio.commentary_engine import CommentaryEngine, CommentaryPersona

                # Match configured persona enum safely
                persona_enum = CommentaryPersona.CASUAL
                try:
                    persona_enum = CommentaryPersona(settings.commentary.persona.lower())
                except ValueError:
                    persona_enum = CommentaryPersona.CASUAL

                commentary_engine = CommentaryEngine(
                    temp_dir=settings.processing.temp_dir / "commentary"
                )
                commentary_output_path = settings.processing.temp_dir / f"{input_video_path.stem}_commentary_master.m4a"

                current_ep_num = title_mgr.get_current_episode()
                active_lang = getattr(settings.commentary, "language", "hi")

                final_commentary_track = commentary_engine.generate_commentary_track(
                    duration=video_duration,
                    output_path=commentary_output_path,
                    events=events,
                    episode_number=current_ep_num,
                    persona=persona_enum,
                    include_bgm=settings.commentary.include_bgm,
                    bgm_audio=music_file,
                    volume_boost_db=settings.commentary.volume_boost_db,
                    bgm_volume_db=getattr(settings.commentary, "bgm_volume_db", "-22dB"),
                    ducking_ratio=getattr(settings.commentary, "ducking_ratio", 3.5),
                    min_cue_interval=getattr(settings.commentary, "min_cue_interval", 25.0),
                    language=active_lang,
                    voice=settings.commentary.effective_voice,
                    rate=settings.commentary.effective_rate,
                    pitch=settings.commentary.effective_pitch,
                )

                if final_commentary_track and final_commentary_track.exists():
                    music_file = final_commentary_track
                    commentary_ass = final_commentary_track.with_suffix(".ass")
                    if commentary_ass.exists():
                        sub_path = commentary_ass
                        logger.info(f"Attached synchronized commentary subtitles for video render: {sub_path}")
                    logger.info(
                        f"AI voice commentary synthesized and attached successfully: {music_file}",
                        extra_data={
                            "duration": video_duration,
                            "persona": persona_enum.value,
                            "language": active_lang,
                            "voice": settings.commentary.effective_voice,
                        },
                    )

                    # Multi-Lingual Companion Dubs & Closed Captions (German, Spanish, Russian, French, English)
                    caption_tracks = {}
                    primary_srt = final_commentary_track.with_suffix(".srt")
                    if primary_srt.exists():
                        if active_lang in ("hi", "hinglish"):
                            caption_tracks["hi"] = (primary_srt, "Hindi / Hinglish (Audio Walkthrough)")
                        else:
                            caption_tracks["en"] = (primary_srt, "English (Original Walkthrough)")

                    if getattr(settings.commentary, "multilingual_enabled", True) and getattr(commentary_engine, "last_cues", None):
                        try:
                            logger.info("Generating multi-lingual companion audio tracks and closed captions...")
                            multilingual_dir = settings.processing.output_dir / "multilingual" / f"ep_{current_ep_num}"
                            all_configured = getattr(settings.commentary, "multilingual_languages", ["de", "es", "ru", "fr", "hi"])
                            target_langs = [l for l in all_configured if l != active_lang]
                            bgm_track_file = stitched_audio_path if ('stitched_audio_path' in locals() and stitched_audio_path.exists()) else None
                            multi_pkg = commentary_engine.generate_multilingual_package(
                                duration=video_duration,
                                base_cues=commentary_engine.last_cues,
                                output_dir=multilingual_dir,
                                target_languages=target_langs,
                                bgm_audio=bgm_track_file,
                                events=events,
                                gemini_api_key=settings.gemini.api_key,
                            )
                            track_name_map = {
                                "de": "Deutsch (Deutsche Untertitel)",
                                "es": "Español (Subtítulos en español)",
                                "ru": "Русский (Русские субтитры)",
                                "fr": "Français (Sous-titres français)",
                                "en": "English (English Subtitles)",
                                "hi": "Hindi (Hindi Subtitles)",
                            }
                            for lang_code, lang_assets in multi_pkg.items():
                                if "srt" in lang_assets and lang_assets["srt"].exists():
                                    caption_tracks[lang_code] = (
                                        lang_assets["srt"],
                                        track_name_map.get(lang_code, lang_code.upper()),
                                    )
                            logger.info(
                                f"Multi-lingual asset package ready: {len(multi_pkg)} dub tracks, {len(caption_tracks)} caption tracks",
                                extra_data={"languages": list(multi_pkg.keys())},
                            )
                        except Exception as mle:
                            logger.warning(
                                f"Multi-lingual companion packaging degraded: {mle}. Primary video unaffected.",
                                extra_data={"operation": "multilingual_package", "root_cause": str(mle)},
                            )
            except Exception as ce:
                logger.warning(
                    f"Commentary synthesis degraded: {ce}. Falling back seamlessly to standard background audio.",
                    extra_data={
                        "operation": "synthesize_commentary",
                        "component": "CommentaryEngine",
                        "file": str(input_video_path),
                        "root_cause": str(ce),
                        "recovery_action": "Proceeding with standard BGM audio loop; video render is unaffected.",
                        "status": "DEGRADED",
                    },
                )

        # Step 4: Video Composite Rendering via FFmpeg
        logger.info("Step 4/6: Executing FFmpeg composite video render")
        output_path = processor.get_output_path(input_video_path.name)
        logger.info(f"Target processed video: {output_path}")

        # Check and prepare animated outro tail (Priority 7)
        outro_tail_clip = None
        if settings.processing.outro_tail_enabled:
            outro_path = settings.processing.outro_tail_path
            if not outro_path.exists():
                try:
                    logger.info(f"Outro tail not found locally at {outro_path}; checking Google Drive Assets folder...")
                    drive_client = GoogleDriveClient(
                        input_folder_name=settings.drive.input_folder_name,
                        processed_folder_name=settings.drive.processed_folder_name,
                        output_folder_name=settings.drive.output_folder_name,
                        assets_folder_name=settings.drive.assets_folder_name,
                    )
                    drive_client.sync_static_assets_from_drive(local_assets_dir=Path("assets"))
                except Exception as de:
                    logger.warning(f"Could not sync assets from Google Drive: {de}")

            if not outro_path.exists():
                try:
                    logger.info("Outro tail animation not found; generating animated outro tail...")
                    from src.processor.outro_generator import OutroTailGenerator
                    outro_gen = OutroTailGenerator(
                        assets_dir=outro_path.parent,
                        audio_library_dir=settings.processing.music_library_file.parent / "audio",
                    )
                    outro_gen.render_outro_clip(
                        output_mp4_path=outro_path,
                        duration=settings.processing.outro_tail_duration,
                        series_title=settings.youtube.series_title,
                    )
                except Exception as oe:
                    logger.warning(f"Could not generate animated outro tail: {oe}. Proceeding without tail.")
            if outro_path.exists():
                outro_tail_clip = outro_path

        burn_in = getattr(settings.processing, "burn_in_subtitles", False)
        subtitle_file_for_render = sub_path if burn_in else None
        if not burn_in and sub_path:
            logger.info("In-game caption burning disabled (BURN_IN_SUBTITLES=false). Subtitles will be attached as YouTube Closed Captions (CC) only.")

        like_prompt_png = None
        like_prompt_enable = None
        if getattr(settings.processing, "like_prompt_enabled", True):
            try:
                from src.processor.like_prompt import LikePromptGenerator
                lp_gen = LikePromptGenerator()
                lp_wins = lp_gen.compute_trigger_windows(
                    video_duration=video_duration,
                    show_duration=getattr(settings.processing, "like_prompt_duration", 4.5),
                )
                if lp_wins:
                    like_prompt_png = settings.processing.temp_dir / f"like_prompt_{input_video_path.stem}.png"
                    lp_gen.create_like_toast_overlay(like_prompt_png)
                    like_prompt_enable = lp_gen.build_ffmpeg_enable_expr(lp_wins)
                    logger.info(f"Prepared non-intrusive Like & Subscribe toast windows: {lp_wins}")
            except Exception as lpe:
                logger.warning(f"Could not generate Like & Subscribe toast overlay ({lpe}); continuing cleanly.")
                like_prompt_png = None
                like_prompt_enable = None

        try:
            processor.render(
                input_video=working_video_path,
                output_video=output_path,
                subtitle_file=subtitle_file_for_render,
                music_file=music_file,
                privacy_filter=blur_filter,
                ducking_db=settings.processing.audio_ducking_db,
                preset=settings.processing.video_preset,
                outro_tail=outro_tail_clip,
                mute_raw_audio=settings.processing.mute_raw_audio,
                like_prompt_png=like_prompt_png,
                like_prompt_enable=like_prompt_enable,
            )
        except Exception as ve:
            raise VideoProcessingError(
                operation="composite_render",
                root_cause=str(ve),
                recovery_action="Check FFmpeg filters, codecs, input video corruption, and disk space.",
                file_path=str(input_video_path),
                status="FAILED",
                details={"sub_path": str(sub_path), "music_file": str(music_file)},
            )
        finally:
            if like_prompt_png and like_prompt_png.exists():
                like_prompt_png.unlink(missing_ok=True)

        # Track cumulative timeline shift introduced after Step 4 (e.g. bumper intro & Premiere slate)
        # so YouTube CC (.srt) and Shorts captions match the final rendered audio/video timeline 1:1.
        timeline_shift_seconds = 0.0

        # Step 4.5: Apply Intro Bumper Card / HUD Overlay (if configured)
        intro_style = getattr(settings.processing, "intro_style", "bumper").lower()
        if intro_style != "none" and output_path.exists():
            staged_intro_path = output_path.parent / f"intro_{output_path.name}"
            try:
                current_ep = title_mgr.get_current_episode()
                intro_dur = getattr(settings.processing, "intro_duration", 3.5)
                intro_bg_image = getattr(settings.processing, "intro_bg_path", None)
                use_prebuilt_bumper = False

                stitch_cfg = getattr(settings, "stitch", None)
                if stitch_cfg and getattr(stitch_cfg, "enabled", False) and intro_style == "bumper":
                    try:
                        from src.design.stitch_client import DesignAssetType, DesignSpec, StitchDesignClient

                        stitch_client = StitchDesignClient(
                            api_key=stitch_cfg.api_key,
                            enabled=stitch_cfg.enabled,
                            project_id=stitch_cfg.project_id,
                            model_id=stitch_cfg.model_id,
                            endpoint=stitch_cfg.endpoint,
                            timeout_sec=stitch_cfg.timeout_sec,
                        )
                        design = stitch_client.generate_design(
                            DesignSpec(
                                asset_type=DesignAssetType.INTRO_CARD,
                                title=getattr(title_mgr, "series_name", "Survival Frontier"),
                                episode_number=current_ep,
                                expose_player_profile=False,
                            ),
                            output_dir=stitch_cfg.output_dir,
                            allow_local_fallback=False,
                        )
                        if design and design.image_path.exists():
                            intro_bg_image = design.image_path
                            use_prebuilt_bumper = True
                    except Exception as se:
                        logger.warning(f"Stitch intro card skipped; using default FFmpeg bumper: {se}")

                processor.apply_intro(
                    main_video=output_path,
                    output_video=staged_intro_path,
                    intro_style=intro_style,
                    intro_bg_image=intro_bg_image,
                    episode_number=current_ep,
                    player_name=getattr(settings.processing, "ldoe_player_name", "adistar656"),
                    player_id=getattr(settings.processing, "ldoe_player_id", "#9045"),
                    clan_name=getattr(settings.processing, "ldoe_clan_name", "Stark029"),
                    duration=intro_dur,
                    preset=settings.processing.video_preset,
                    intro_audio_enabled=getattr(settings.processing, "intro_audio_enabled", False),
                    intro_audio_language=getattr(settings.processing, "intro_audio_language", "en"),
                    use_prebuilt_bumper_image=use_prebuilt_bumper,
                )
                if staged_intro_path.exists() and staged_intro_path.stat().st_size > 0:
                    shutil.move(str(staged_intro_path), str(output_path))
                    if intro_style == "bumper":
                        timeline_shift_seconds += max(1.0, float(intro_dur) - 0.5)
                    logger.info(f"Successfully applied {intro_style.upper()} intro to {output_path.name}")
            except Exception as ie:
                logger.warning(f"Could not apply intro screen ({ie}); continuing with base rendered video.")
                if staged_intro_path.exists():
                    staged_intro_path.unlink(missing_ok=True)

        # Step 4.75: YouTube Premiere Countdown Slate (Explicit --premiere or Milestone Episode % 25)
        from src.processor.premiere_generator import PremiereSlateGenerator
        current_ep_for_premiere = title_mgr.get_current_episode()
        is_premiere_run = bool(premiere) or (
            getattr(settings.processing, "premiere_enabled", False)
            and PremiereSlateGenerator.is_milestone_episode(current_ep_for_premiere)
        )
        if is_premiere_run and output_path.exists():
            slate_mp4 = settings.processing.temp_dir / f"premiere_slate_{output_path.name}"
            staged_premiere_path = output_path.parent / f"premiere_{output_path.name}"
            try:
                p_gen = PremiereSlateGenerator()
                p_dur = getattr(settings.processing, "premiere_countdown_seconds", 15.0)
                p_gen.render_countdown_slate(
                    output_mp4_path=slate_mp4,
                    episode_number=current_ep_for_premiere,
                    episode_title=input_video_path.stem.replace("_", " "),
                    duration_seconds=p_dur,
                    preset=settings.processing.video_preset,
                )
                p_gen.prepend_countdown_slate(
                    slate_video=slate_mp4,
                    main_video=output_path,
                    output_video=staged_premiere_path,
                    preset=settings.processing.video_preset,
                )
                if staged_premiere_path.exists() and staged_premiere_path.stat().st_size > 0:
                    shutil.move(str(staged_premiere_path), str(output_path))
                    timeline_shift_seconds += float(p_dur)
                    logger.info(f"Prepended {p_dur:.0f}s Premiere countdown slate for Episode #{current_ep_for_premiere}")
            except Exception as pe:
                logger.warning(f"Premiere countdown slate degraded ({pe}); preserving rendered episode.")
                if staged_premiere_path.exists():
                    staged_premiere_path.unlink(missing_ok=True)
            finally:
                if slate_mp4.exists():
                    slate_mp4.unlink(missing_ok=True)

        # Re-align commentary cues, events & SRT closed captions to final post-intro/post-premiere timeline
        if timeline_shift_seconds > 0.0:
            video_duration += timeline_shift_seconds
            comm_eng_ref = locals().get("commentary_engine")
            active_cues_ref = getattr(comm_eng_ref, "last_cues", None) if comm_eng_ref else None
            try:
                from src.audio.commentary_engine import CommentaryEngine
                CommentaryEngine.shift_cues_and_events(active_cues_ref, events, timeline_shift_seconds)
                if comm_eng_ref and active_cues_ref and 'final_commentary_track' in locals() and final_commentary_track:
                    comm_eng_ref.generate_subtitles(
                        cues=active_cues_ref,
                        output_path=final_commentary_track.with_suffix(".ass"),
                        events=events,
                    )
                if 'caption_tracks' in locals() and caption_tracks:
                    import re as _re
                    def _shift_srt(path_obj: Path, offset_s: float) -> None:
                        if not path_obj or not path_obj.exists():
                            return
                        text_s = path_obj.read_text(encoding="utf-8")
                        def _shift_ts(match):
                            h, m, s, ms = int(match.group(1)), int(match.group(2)), int(match.group(3)), int(match.group(4))
                            total = h * 3600 + m * 60 + s + ms / 1000.0 + offset_s
                            nh = int(total // 3600)
                            nm = int((total % 3600) // 60)
                            ns = int(total % 60)
                            nms = int(round((total - int(total)) * 1000))
                            return f"{nh:02d}:{nm:02d}:{ns:02d},{nms:03d}"
                        shifted = _re.sub(r"(\d{2}):(\d{2}):(\d{2}),(\d{3})", _shift_ts, text_s)
                        path_obj.write_text(shifted, encoding="utf-8")
                    prim_lang = locals().get("active_lang", "hi")
                    prim_key = "hi" if prim_lang in ("hi", "hinglish") else "en"
                    for lc, (srt_p, _) in caption_tracks.items():
                        if lc != prim_key:
                            _shift_srt(srt_p, timeline_shift_seconds)
                logger.info(
                    f"Synchronized commentary cues, events & captions by +{timeline_shift_seconds:.2f}s for intro/premiere offset."
                )
            except Exception as se:
                logger.warning(f"Timeline caption alignment warning: {se}")

        # Step 5: Custom HD Thumbnail & YouTube Publishing Metadata Generation
        logger.info("Step 5/6: Generating custom HD thumbnail and YouTube publishing metadata")
        current_ep = title_mgr.get_current_episode()
        ep_num_for_publishing = current_ep if settings.youtube.episode_numbering else None

        thumbnail_path = None
        if settings.processing.generate_thumbnail and output_path.exists():
            thumbnail_path = output_path.with_name(f"{output_path.stem}_thumbnail.jpg")
            try:
                thumbnail_gen.generate_thumbnail(
                    video_path=output_path,
                    output_path=thumbnail_path,
                    events=events,
                    duration=video_duration,
                    episode_number=ep_num_for_publishing,
                )
                logger.info(f"Custom YouTube thumbnail saved at: {thumbnail_path}")
            except Exception as te:
                logger.warning(
                    f"Could not generate custom thumbnail: {te}. Proceeding without custom thumbnail.",
                    extra_data={
                        "operation": "generate_thumbnail",
                        "component": "ThumbnailGenerator",
                        "file": str(thumbnail_path),
                        "root_cause": str(te),
                        "recovery_action": "Check Pillow font dependencies or pre-rendered thumbnail assets.",
                        "status": "DEGRADED",
                    },
                )
                thumbnail_path = None

        try:
            metadata = publisher.generate_metadata(
                video_title=input_video_path.stem,
                events=events,
                music_track=track_sequence,
                thumbnail_path=thumbnail_path,
                episode_number=ep_num_for_publishing,
            )
            if 'caption_tracks' in locals() and caption_tracks:
                metadata.caption_tracks = caption_tracks
        except Exception as me:
            raise PublishingError(
                operation="generate_metadata",
                root_cause=str(me),
                recovery_action="Review title templates and Gemini API configuration.",
                file_path=str(output_path),
                status="FAILED",
            )

        # Assign scheduled release slot if scheduled publishing is enabled
        scheduled_slot_utc = None
        scheduled_slot_ist_str = None
        if not local_only and queue_mgr and getattr(settings.youtube, "scheduled_publish", True):
            try:
                scheduled_slot_utc = queue_mgr.get_next_slot()
                scheduled_slot_ist_str = queue_mgr.format_ist_time(scheduled_slot_utc)
                metadata.publish_at = scheduled_slot_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
                metadata.privacy_status = "private"
                logger.info(
                    f"Assigned YouTube Scheduled Publishing Slot: {scheduled_slot_ist_str} "
                    f"({metadata.publish_at}) | Initial Privacy: private",
                    extra_data={
                        "publish_at": metadata.publish_at,
                        "slot_ist": scheduled_slot_ist_str,
                        "episode": ep_num_for_publishing,
                    },
                )
            except Exception as qse:
                logger.warning(f"Could not compute scheduled slot from queue manager: {qse}")

        metadata_json_path = output_path.with_name(f"{output_path.stem}_metadata.json")
        try:
            publisher.export_metadata_json(metadata, metadata_json_path)
        except Exception as ee:
            logger.warning(
                f"Could not export metadata JSON to {metadata_json_path}: {ee}. Proceeding with YouTube upload.",
                extra_data={
                    "operation": "export_metadata_json",
                    "component": "Publisher",
                    "file": str(metadata_json_path),
                    "root_cause": str(ee),
                    "recovery_action": "Check directory write permissions or disk space.",
                    "status": "DEGRADED",
                },
            )

        youtube_url = "N/A (Local execution)"
        uploaded_to_youtube = False
        video_id = ""
        if not local_only:
            try:
                logger.info("Uploading video to YouTube")
                youtube_url = publisher.upload_video(output_path, metadata)
                if youtube_url and "youtu" in youtube_url:
                    cleaned = youtube_url.rstrip("/").split("/")[-1].split("?v=")[-1]
                    if cleaned and cleaned not in ("N/A (Local execution)", "mock_ldoe_video"):
                        video_id = cleaned
                        uploaded_to_youtube = True

                if not uploaded_to_youtube:
                    raise PublishingError(
                        operation="upload_video",
                        root_cause=f"YouTube upload failed to return a verified published video ID (URL: {youtube_url}).",
                        recovery_action="Verify YouTube credentials, channel verification status, and API quota.",
                        file_path=str(output_path),
                        status="FAILED",
                    )
            except Exception as ue:
                if isinstance(ue, PublishingError):
                    if isinstance(ue, QuotaExceededError):
                        set_quota_cooldown()
                    raise ue
                if is_quota_exceeded_error(ue):
                    set_quota_cooldown()
                    raise QuotaExceededError(
                        operation="upload_video",
                        root_cause=str(ue),
                        recovery_action="Wait for daily YouTube Data API quota to reset at midnight PST (07:00 UTC).",
                        file_path=str(output_path),
                    )
                raise PublishingError(
                    operation="upload_video",
                    root_cause=str(ue),
                    recovery_action="Check YouTube API quota, channel status, or re-run scripts/setup_google_auth.py.",
                    file_path=str(output_path),
                    status="FAILED",
                )
        else:
            logger.info("Local execution: Output generated in project output/ folder without upload.")
            if advance_tracker:
                try:
                    title_mgr.advance_episode(title=metadata.title, job_id="local_execution")
                except Exception as se:
                    logger.warning(
                        f"Could not advance episode counter in local mode: {se}",
                        extra_data={
                            "operation": "advance_episode",
                            "component": "TitleManager",
                            "root_cause": str(se),
                            "recovery_action": "Check series_tracker.json permissions.",
                            "status": "DEGRADED",
                        },
                    )

        # Step 5.5: Automated Companion YouTube Shorts Pipeline Hook (Priority 8)
        companion_short_data = None
        shorts_settings = getattr(settings, "shorts", None)
        if shorts_settings and shorts_settings.enabled and output_path.exists():
            logger.info("Step 5.5/6: Processing automated companion YouTube Short (9:16 vertical)")
            try:
                min_src_dur = getattr(shorts_settings, "min_video_duration_for_shorts", 60.0)
                if video_duration >= min_src_dur:
                    from src.processor.shorts_generator import ShortsGenerator
                    shorts_gen = ShortsGenerator(output_dir=shorts_settings.output_dir)
                    active_cues = getattr(locals().get("commentary_engine"), "last_cues", None)
                    max_clips = getattr(shorts_settings, "max_shorts_per_episode", 2)
                    crop_mode = getattr(shorts_settings, "crop_mode", "fit")
                    burn_caps = getattr(shorts_settings, "burn_captions", True)

                    rendered_clips = shorts_gen.extract_and_render_companion_shorts(
                        source_video_path=output_path,
                        video_duration=video_duration,
                        events=events,
                        episode_number=ep_num_for_publishing,
                        duration=shorts_settings.duration,
                        max_clips=max_clips,
                        crop_mode=crop_mode,
                        burn_captions=burn_caps,
                        caption_cues=active_cues,
                    )

                    all_shorts_meta = []
                    for clip_idx, (short_path, viral_meta) in enumerate(rendered_clips, start=1):
                        short_youtube_url = "N/A (Local execution)"
                        short_video_id = ""
                        if not local_only and shorts_settings.upload_shorts and uploaded_to_youtube:
                            delay_hours = (
                                shorts_settings.schedule_delay_hours
                                if clip_idx == 1
                                else getattr(shorts_settings, "second_short_delay_hours", 18.0)
                            )
                            delay = timedelta(hours=delay_hours)
                            short_publish_at = None
                            if getattr(metadata, "publish_at", None):
                                try:
                                    base_time = datetime.fromisoformat(metadata.publish_at.replace("Z", "+00:00"))
                                    short_publish_at = (base_time + delay).strftime("%Y-%m-%dT%H:%M:%SZ")
                                except Exception as pe:
                                    logger.warning(f"Could not calculate publish_at for companion Short #{clip_idx}: {pe}")
                            if not short_publish_at:
                                short_publish_at = (datetime.now(timezone.utc) + delay).strftime("%Y-%m-%dT%H:%M:%SZ")

                            target_playlist_title = getattr(
                                shorts_settings, "playlist_title", "Last Day on Earth: Survival — Shorts"
                            )
                            short_metadata = shorts_gen.build_shorts_metadata(
                                headline=viral_meta.get("headline", "LAST DAY ON EARTH"),
                                subtitle=viral_meta.get("subtitle", "SURVIVAL INTENSIFIES"),
                                episode_number=ep_num_for_publishing,
                                main_video_url=youtube_url,
                                playlist_url=target_playlist_title,
                                publish_at=short_publish_at,
                                privacy_status=shorts_settings.privacy_status,
                                playlist_title=target_playlist_title,
                            )

                            logger.info(f"Uploading companion Short #{clip_idx} to YouTube: {short_path.name}")
                            short_youtube_url = publisher.upload_video(short_path, short_metadata)
                            if short_youtube_url and "youtu" in short_youtube_url:
                                cleaned_sid = short_youtube_url.rstrip("/").split("/")[-1].split("?v=")[-1]
                                if cleaned_sid and cleaned_sid not in ("N/A (Local execution)", "mock_ldoe_video"):
                                    short_video_id = cleaned_sid
                                    short_is_scheduled = bool(short_publish_at) or str(
                                        shorts_settings.privacy_status
                                    ).lower() in ("private", "scheduled")
                                    already_commented = (
                                        getattr(publisher, "last_comment_status", "") == "POSTED"
                                    )
                                    if not short_is_scheduled and not already_commented:
                                        try:
                                            if hasattr(publisher, "post_engagement_comment"):
                                                publisher.post_engagement_comment(
                                                    video_id=short_video_id,
                                                    episode_number=ep_num_for_publishing,
                                                    events=events,
                                                    clan_name=getattr(settings.processing, "ldoe_clan_name", "Stark029"),
                                                    player_id=getattr(settings.processing, "ldoe_player_id", "#9045"),
                                                    playlist_url=youtube_url,
                                                )
                                        except Exception as pce:
                                            logger.warning(
                                                f"Could not post engagement comment on Short {short_video_id}: {pce}"
                                            )

                        all_shorts_meta.append({
                            "path": str(short_path),
                            "youtube_url": short_youtube_url,
                            "video_id": short_video_id,
                            "viral_moment": viral_meta,
                        })
                        logger.info(f"Companion Short #{clip_idx} processed successfully: {short_youtube_url}")

                    if all_shorts_meta:
                        companion_short_data = {
                            "path": all_shorts_meta[0]["path"],
                            "youtube_url": all_shorts_meta[0]["youtube_url"],
                            "video_id": all_shorts_meta[0]["video_id"],
                            "viral_moment": all_shorts_meta[0]["viral_moment"],
                            "all_shorts": all_shorts_meta,
                        }
                else:
                    logger.info(
                        f"Video duration ({video_duration:.1f}s) is below threshold "
                        f"({min_src_dur:.1f}s) for Shorts; skipping."
                    )
            except Exception as se:
                logger.warning(
                    f"Automated companion Short generation degraded: {se}. Main long-form video unaffected.",
                    extra_data={
                        "operation": "generate_companion_short",
                        "component": "ShortsGenerator",
                        "file": str(output_path),
                        "root_cause": str(se),
                        "recovery_action": "Check FFmpeg filters or disk space. Main video is preserved.",
                        "status": "DEGRADED",
                    },
                )

        # Step 5.6: Optional Zone/Location Segmentation & Dedicated Zone Playlists
        zone_videos_data: List[Dict[str, Any]] = []
        should_split_zones = (
            split_zones
            if split_zones is not None
            else getattr(getattr(settings, "zone_splitting", None), "enabled", False)
        )
        if should_split_zones and working_video_path.exists():
            logger.info("Step 5.6/6: Detecting isolated location segments for dedicated Zone Playlists")
            try:
                zone_videos_data = process_zone_segments_for_episode(
                    source_video_path=working_video_path,
                    episode_number=ep_num_for_publishing,
                    main_youtube_url=youtube_url,
                    events=events,
                    video_duration=video_duration,
                    settings=settings,
                    processor=processor,
                    audio_mixer=audio_mixer,
                    thumbnail_gen=thumbnail_gen,
                    publisher=publisher,
                    queue_mgr=queue_mgr,
                    blur_filter=blur_filter,
                    local_only=local_only,
                    uploaded_to_youtube=uploaded_to_youtube,
                )
            except Exception as zpe:
                logger.warning(
                    f"Zone segmentation stage degraded: {zpe}. Main episode output preserved.",
                    extra_data={
                        "operation": "process_zone_segments_for_episode",
                        "component": "ZoneSplitter",
                        "root_cause": str(zpe),
                        "status": "DEGRADED",
                    },
                )

        # Step 6: History Logging & Notifications
        logger.info("Step 6/6: Recording job execution to history")
        if not video_id and youtube_url and "youtu" in youtube_url:
            cleaned = youtube_url.rstrip("/").split("/")[-1].split("?v=")[-1]
            if cleaned and cleaned != "N/A (Local execution)":
                video_id = cleaned

        try:
            tracker.record_job(
                job_id=f"job_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
                input_filename=input_video_path.name,
                output_filename=output_path.name,
                status="SUCCESS",
                youtube_url=youtube_url,
                video_id=video_id,
                md5_checksum=file_md5,
                details={
                    "video_id": video_id,
                    "youtube_url": youtube_url,
                    "scheduled_publish_time_utc": getattr(metadata, "publish_at", None),
                    "scheduled_publish_time_ist": scheduled_slot_ist_str,
                    "privacy_status": metadata.privacy_status,
                    "video_output": str(output_path),
                    "metadata_output": str(metadata_json_path),
                    "thumbnail_output": str(thumbnail_path) if thumbnail_path else None,
                    "title_candidates": metadata.title_candidates,
                    "duration_seconds": video_duration,
                    "soundtrack_tracks": [t["title"] for t in track_sequence],
                    "subtitles_burned": sub_path is not None,
                    "privacy_redacted": blur_filter is not None,
                    "ads_removed_count": len(detected_ads),
                    "ads_removed": [a.to_dict() for a in detected_ads],
                    "companion_short": companion_short_data,
                    "engagement_comment_id": getattr(publisher, "last_comment_id", None) if uploaded_to_youtube else None,
                    "engagement_comment_status": (
                        getattr(publisher, "last_comment_status", "PENDING") if uploaded_to_youtube else "LOCAL"
                    ),
                    "zone_videos": zone_videos_data,
                },
            )
        except Exception as he:
            logger.warning(
                f"Failed to record job to history tracker: {he}",
                extra_data={
                    "operation": "record_job",
                    "component": "HistoryTracker",
                    "root_cause": str(he),
                    "recovery_action": "Inspect history file permissions.",
                    "status": "DEGRADED",
                },
            )

        try:
            notifier.send_video_published_notification(
                video_title=metadata.title,
                youtube_url=youtube_url,
                processing_date=datetime.now().strftime("%d/%m/%Y"),
                details={
                    "duration_seconds": video_duration,
                    "soundtrack_tracks": [t["title"] for t in track_sequence],
                    "scheduled_release": scheduled_slot_ist_str or "Immediate",
                    "privacy_status": metadata.privacy_status,
                    "companion_short": companion_short_data.get("youtube_url") if companion_short_data else None,
                },
            )
        except Exception as ne:
            logger.warning(
                f"Failed to send email notification: {ne}",
                extra_data={
                    "operation": "send_notification",
                    "component": "Notifier",
                    "root_cause": str(ne),
                    "recovery_action": "Check recipient list or Gmail credentials.",
                    "status": "DEGRADED",
                },
            )

        logger.info("Workflow execution completed successfully!")

        # Step 7: Delete input video if configured to prevent duplicate processing
        if delete_input:
            if input_video_path.exists():
                try:
                    input_video_path.unlink()
                    logger.info(f"Successfully deleted processed input video: {input_video_path}")
                except Exception as de:
                    logger.warning(
                        f"Could not delete input video {input_video_path}: {de}",
                        extra_data={
                            "operation": "delete_input_video",
                            "component": "PipelineOrchestrator",
                            "file": str(input_video_path),
                            "root_cause": str(de),
                            "recovery_action": "Check file system permissions.",
                            "status": "DEGRADED",
                        },
                    )

        if working_video_path != input_video_path and working_video_path.exists():
            try:
                working_video_path.unlink()
                logger.info(f"Cleaned temporary ad-excised working video: {working_video_path}")
            except Exception as we:
                logger.warning(f"Could not remove temporary ad-excised video: {we}")

        result = RenderResult(output_path)
        result.youtube_url = youtube_url
        result.uploaded_to_youtube = uploaded_to_youtube
        result.video_id = video_id
        result.publish_at = getattr(metadata, "publish_at", None)
        result.scheduled_slot_ist = scheduled_slot_ist_str
        result.zone_videos = zone_videos_data
        return result

    except PipelineError as pe:
        logger.error(f"Pipeline error occurred: {pe}", extra_data=pe.to_dict())
        notifier.send_failure_notification(input_video_path.stem, pe.to_dict())
        raise
    except Exception as e:
        logger.critical(f"Unhandled exception during pipeline execution: {e}", exc_info=True)
        notifier.send_failure_notification(
            input_video_path.stem,
            {"component": "PipelineOrchestrator", "operation": "run_pipeline", "root_cause": str(e)},
        )
        raise


def run_drive_cron(dry_run: bool = False, limit: int = 1, upload: bool = True, force: bool = False) -> int:
    """Scheduled task runner: checks Drive Input, downloads, processes, uploads, and archives."""
    settings = get_settings()
    notifier = get_notifier(settings)

    # Concurrency Lock: Ensure scheduled checks never overlap with active video processing jobs
    lock = ProcessingLock()
    if not lock.acquire(job_id=f"cron_{datetime.now().strftime('%Y%m%d_%H%M%S')}"):
        logger.warning(
            "⚠️ Video processing job is currently running. Skipping this scheduled check "
            "to prevent overlap while strictly maintaining designated scheduled timing for new runs."
        )
        return 0

    try:
        if upload and not force and is_in_quota_cooldown():
            logger.info(
                "⏸️ YouTube API daily quota limit is exhausted for today. "
                "Safely holding pending recordings in Google Drive Input until quota resets at midnight PST (07:00 UTC)."
            )
            return 0

        logger.info("=" * 60)
        logger.info("Starting Google Drive scheduled scan for new gameplay recordings")
        logger.info(f"Target path: MyDrive -> {settings.drive.parent_folder_name} -> {settings.drive.project_folder_name}")
        logger.info("=" * 60)

        drive_client = GoogleDriveClient(
            input_folder_name=settings.drive.input_folder_name,
            processed_folder_name=settings.drive.processed_folder_name,
        )

        try:
            drive_client.connect()

            # Step A: Daily cleanup of Drive Processed folder
            try:
                drive_client.cleanup_processed_folder()
            except Exception as ce:
                logger.warning(f"Drive Processed folder cleanup skipped: {ce}")

            # Step B: 7-day retention cleanup of Drive Output videos
            try:
                drive_client.cleanup_old_output_videos(retention_days=settings.drive.output_retention_days)
            except Exception as oe:
                logger.warning(f"Drive Output video retention cleanup skipped: {oe}")

            # Step C: Sync publishing queue status and backfill deferred engagement comments
            try:
                queue_mgr = PublishingQueueManager(queue_file=settings.youtube.publishing_queue_file)
                yt_sync_service = None
                yt_sync_client = None
                if upload and not dry_run:
                    try:
                        yt_sync_client = YouTubeClient(
                            client_secrets_file=settings.youtube.client_secrets_file,
                            token_file=settings.youtube.token_file,
                            playlist_title=settings.youtube.playlist_title,
                            queue_manager=queue_mgr,
                        )
                        yt_sync_service = yt_sync_client.get_youtube_service()
                    except Exception as yte:
                        logger.debug(f"Could not initialize YouTube client for queue backfill: {yte}")

                queue_mgr.sync_queue_status(youtube_service=yt_sync_service)
                if yt_sync_client and yt_sync_service:
                    backfill_summary = queue_mgr.backfill_pending_comments(
                        yt_client=yt_sync_client,
                        youtube_service=yt_sync_service,
                        max_per_run=5,
                    )
                    if backfill_summary.get("posted") or backfill_summary.get("already_commented"):
                        logger.info(
                            f"Engagement comment backfill: posted={backfill_summary['posted']}, "
                            f"already_present={backfill_summary['already_commented']}, "
                            f"skipped={backfill_summary['skipped']}"
                        )
            except Exception as qse:
                logger.debug(f"Queue status sync/backfill encountered: {qse}")

            pending_videos = drive_client.list_pending_videos()

            if not pending_videos:
                logger.info("✅ No pending videos found in Drive Input folder. Pipeline check complete.")
                return 0

            logger.info(f"Found {len(pending_videos)} pending video(s) ready for processing.")

            if dry_run:
                logger.info("[DRY RUN] Inspection only; no files will be downloaded or modified:")
                for v in pending_videos:
                    logger.info(f" - File: {v['name']} (Size: {v['size'] / (1024 * 1024):.1f} MB, ID: {v['id']})")
                return 0

            # Process up to limit with elapsed runner time safety guard
            to_process = pending_videos[:limit]
            cron_start_time = time.time()
            MAX_RUNNER_DURATION_SEC = 3000  # 50 minutes guard before starting another video

            for i, video in enumerate(to_process):
                if i > 0 and (time.time() - cron_start_time) > MAX_RUNNER_DURATION_SEC:
                    logger.warning(
                        f"Runner time safety threshold reached ({int(time.time() - cron_start_time)}s elapsed). "
                        f"Concluding batch gracefully to prevent runner timeout. Remaining {len(to_process) - i} video(s) "
                        f"will be processed in the next scheduled execution."
                    )
                    break

                file_id = video["id"]
                file_name = video["name"]
                logger.info(f"Processing remote file: {file_name} ({file_id}) [Job {i+1}/{len(to_process)}]")

                # Download chunk-by-chunk to temp directory
                local_download_path = settings.processing.temp_dir / file_name
                drive_client.download_video(file_id=file_id, destination_path=local_download_path)

                try:
                    # Run full video pipeline (delete_input=False because temp file cleanup is managed explicitly below)
                    rendered_output = run_pipeline(local_download_path, local_only=not upload, force=force, delete_input=False)

                    # STRICT CONFIRMATION: NEVER delete raw video from Google Drive Input until confirmed uploaded to YouTube,
                    # UNLESS it is verified as already published in history (prevents head-of-line deadlock)
                    is_uploaded = upload and getattr(rendered_output, "uploaded_to_youtube", False)
                    tracker = HistoryTracker(history_file=settings.processing.history_file)
                    is_already_published = tracker.is_duplicate(file_name, md5_checksum=video.get("md5Checksum"))

                    if is_uploaded:
                        logger.info(
                            f"Video confirmed uploaded to YouTube ({getattr(rendered_output, 'youtube_url', '')}). "
                            f"Deleting raw video '{file_name}' ({file_id}) from Google Drive Input..."
                        )
                        try:
                            drive_client.delete_video(file_id)
                            logger.info(f"Confirmed: raw video '{file_name}' ({file_id}) deleted from Google Drive Input after verified YouTube upload.")
                        except Exception as de:
                            logger.error(f"Failed to delete video from Drive Input: {de}", extra_data={"file_id": file_id})
                    elif is_already_published and not force:
                        logger.info(
                            f"Duplicate detected: Raw video '{file_name}' ({file_id}) is confirmed already processed & published in history. "
                            f"Cleaning up duplicate from Google Drive Input to prevent queue blockage..."
                        )
                        try:
                            drive_client.delete_video(file_id)
                            logger.info(f"Confirmed: duplicate video '{file_name}' ({file_id}) deleted from Google Drive Input.")
                        except Exception as de:
                            logger.error(f"Failed to delete duplicate video from Drive Input: {de}", extra_data={"file_id": file_id})
                    else:
                        logger.warning(
                            f"SAFETY LOCK: Preserving raw video '{file_name}' ({file_id}) in Google Drive Input. "
                            f"Video will NOT be deleted from Drive Input until successfully uploaded to YouTube (upload={upload}, is_uploaded={is_uploaded})."
                        )

                    # Upload processed video & metadata to Google Drive Output (Year -> Month -> video_ddmmyyyy)
                    if is_uploaded and hasattr(rendered_output, "exists") and rendered_output.exists():
                        try:
                            meta_json = rendered_output.with_name(f"{rendered_output.stem}_metadata.json")
                            logger.info("Uploading processed video to Google Drive Output organized by Year/Month...")
                            drive_client.upload_processed_video(
                                local_video_path=rendered_output,
                                metadata_path=meta_json if meta_json.exists() else None,
                            )
                        except Exception as ue:
                            logger.error(f"Google Drive Output upload failed: {ue}. (YouTube upload was already completed successfully).")

                    # Clean up local raw download to save runner disk space
                    if local_download_path.exists():
                        local_download_path.unlink()
                        logger.info(f"Cleaned temporary downloaded file: {local_download_path}")

                except Exception as pe:
                    if isinstance(pe, QuotaExceededError) or is_quota_exceeded_error(pe):
                        set_quota_cooldown()
                        logger.warning(
                            "YouTube API daily quota exhaustion detected. Activated quota cooldown for today. "
                            "Raw video preserved in Drive Input. Scheduled runs will pause upload attempts until quota resets."
                        )

                    err_dict = pe.to_dict() if isinstance(pe, PipelineError) else {
                        "operation": "process_drive_video",
                        "component": "CronRunner",
                        "file_path": str(local_download_path),
                        "root_cause": str(pe),
                        "recovery_action": "Investigate runner logs. Raw video is safely preserved in Drive Input.",
                        "status": "FAILED",
                    }
                    logger.error(
                        f"Failed to process video '{file_name}' ({file_id}): {pe}. "
                        f"Raw video will NOT be deleted from Google Drive Input.",
                        extra_data=err_dict,
                    )
                    # Only dispatch notification if run_pipeline did NOT already send it (avoid duplicate email alerts)
                    if not isinstance(pe, PipelineError):
                        try:
                            notifier.send_failure_notification(video_title=file_name, error_details=err_dict)
                        except Exception as n_err:
                            logger.warning(f"Could not dispatch failure notification: {n_err}")

                    if local_download_path.exists():
                        try:
                            local_download_path.unlink()
                        except Exception:
                            pass
                    return 1

            # Post-processing routine: ensure Processed folder is empty
            try:
                drive_client.cleanup_processed_folder()
            except Exception as ce:
                logger.warning(f"Post-processing Processed folder cleanup skipped: {ce}")

            logger.info("All pending jobs processed successfully.")
            return 0

        except IngestionError as ie:
            logger.error(f"Google Drive Ingestion Error: {ie}")
            return 1
        except Exception as e:
            logger.critical(f"Fatal error during drive-cron execution: {e}", exc_info=True)
            return 1
    finally:
        lock.release()


def run_watcher(interval: int = 60, limit: int = 1, upload: bool = True, force: bool = False) -> None:
    """Continuous polling daemon: watches Google Drive Input folder and triggers automated processing."""
    import time

    logger.info("=" * 65)
    logger.info("Starting Last Day on Earth Continuous Background Watcher Daemon")
    logger.info(f"Polling Interval: {interval}s | Auto-Upload to YouTube: {upload}")
    logger.info("Press Ctrl+C to terminate the watcher daemon.")
    logger.info("=" * 65)

    cycle = 1
    while True:
        try:
            logger.info(f"--- Watcher Cycle #{cycle}: Polling Google Drive Input ---")
            run_drive_cron(dry_run=False, limit=limit, upload=upload, force=force)
        except KeyboardInterrupt:
            logger.info("Watcher daemon stopped by user (Ctrl+C). Exiting cleanly.")
            break
        except Exception as e:
            logger.error(f"Watcher cycle #{cycle} encountered error: {e}. Retrying in {interval}s...")

        cycle += 1
        try:
            time.sleep(interval)
        except KeyboardInterrupt:
            logger.info("Watcher daemon stopped by user during sleep. Exiting cleanly.")
            break


def _safe_int_arg(val: str) -> int:
    """Safely converts string or float inputs (such as '3.0' from GitHub Actions) to integer."""
    try:
        return int(float(val))
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError(f"Invalid integer value: {val}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Last Day on Earth Automated Video Pipeline")
    subparsers = parser.add_subparsers(dest="command")

    # Local processing command
    process_parser = subparsers.add_parser("process", help="Process a local gameplay video")
    process_parser.add_argument("--input", "-i", type=str, required=True, help="Path to input video file")
    process_parser.add_argument("--local", action="store_true", default=True, help="Run locally without uploading to YouTube")
    process_parser.add_argument("--upload", action="store_true", help="Upload to YouTube after processing")
    process_parser.add_argument("--force", action="store_true", help="Force processing even if duplicate is detected")
    process_parser.add_argument("--delete-input", dest="delete_input", action="store_true", default=None, help="Delete input video file after successful processing")
    process_parser.add_argument("--keep-input", dest="delete_input", action="store_false", help="Preserve input video file after processing")
    process_parser.add_argument("--premiere", action="store_true", help="Prepend a Premiere countdown slate for milestone/event episodes")
    process_parser.add_argument("--split-zones", action="store_true", default=None, help="Segment fixed/event locations into standalone Zone Playlist videos")

    # Scheduled Google Drive CRON command
    cron_parser = subparsers.add_parser("drive-cron", help="Poll Google Drive for pending recordings and process")
    cron_parser.add_argument("--dry-run", action="store_true", help="Inspect Drive Input folder without processing")
    cron_parser.add_argument("--limit", type=_safe_int_arg, default=1, help="Max videos to process in this run (default: 1)")
    cron_parser.add_argument("--no-upload", action="store_true", help="Do not upload to YouTube")
    cron_parser.add_argument("--force", action="store_true", help="Force processing even if duplicate is detected")

    # Continuous Watcher Daemon command
    watch_parser = subparsers.add_parser("watch", help="Run continuous background daemon watching Drive Input")
    watch_parser.add_argument("--interval", type=_safe_int_arg, default=60, help="Polling interval in seconds (default: 60)")
    watch_parser.add_argument("--limit", type=_safe_int_arg, default=1, help="Max videos to process per cycle")
    watch_parser.add_argument("--no-upload", action="store_true", help="Do not upload to YouTube")
    watch_parser.add_argument("--force", action="store_true", help="Force processing even if duplicate is detected")

    # Weekly & Periodic Reporting command
    report_parser = subparsers.add_parser("report", help="Generate pipeline execution and channel growth reports")
    report_parser.add_argument("--weekly", action="store_true", default=True, help="Generate weekly report (default)")
    report_parser.add_argument("--days", type=_safe_int_arg, default=7, help="Number of past days to aggregate (default: 7)")
    report_parser.add_argument("--email", action="store_true", help="Send formatted HTML report via Gmail/SMTP")
    report_parser.add_argument("--output", type=str, help="Destination markdown path for report")

    # Assets Sync command (Google Drive Assets <-> local assets/)
    assets_parser = subparsers.add_parser("sync-assets", help="Sync static video & audio assets with Google Drive")
    assets_parser.add_argument("--download", action="store_true", default=True, help="Download static assets from Google Drive Assets (default)")
    assets_parser.add_argument("--upload", action="store_true", help="Upload local assets to Google Drive Assets folder")

    # Publishing Release Queue command
    queue_parser = subparsers.add_parser("queue-status", help="Inspect scheduled YouTube release queue and upcoming timetable")
    queue_parser.add_argument("--sync", action="store_true", help="Sync status with current time and YouTube API")

    # Dedicated YouTube Shorts Playlist Sync command
    shorts_pl_parser = subparsers.add_parser("sync-shorts", help="Sync current and past Shorts into dedicated YouTube Shorts playlist")
    shorts_pl_parser.add_argument("--playlist-title", type=str, default=None, help="Custom title for Shorts playlist (default: from config)")
    shorts_pl_parser.add_argument("--keep-in-main", action="store_true", help="Keep shorts in main series playlist (do not prune)")

    # Channel Hygiene Cadence command
    hygiene_parser = subparsers.add_parser("hygiene", help="Check monthly channel and video hygiene cadence")
    hygiene_parser.add_argument("--interval-days", type=_safe_int_arg, default=30, help="Cadence threshold in days (default: 30)")

    # Community Engagement Hub command
    comm_parser = subparsers.add_parser("community-post", help="Generate non-repetitive YouTube Community Tab poll & teaser draft")
    comm_parser.add_argument("--episode", type=_safe_int_arg, default=None, help="Target episode number (defaults to latest)")
    comm_parser.add_argument("--url", type=str, default=None, help="Episode YouTube URL")
    comm_parser.add_argument("--no-save", action="store_true", help="Preview without recording to data/community_posts.json")

    args = parser.parse_args()

    if args.command == "process":
        local_flag = not args.upload
        input_target = Path(args.input)
        if input_target.is_dir():
            from src.ingestion.drive_client import parse_recording_timestamp, VIDEO_EXTENSIONS
            # Collect all supported video files in the input directory
            video_files = [p for p in input_target.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS]
            # Sort chronologically by recording timestamp to guarantee strict series continuity
            def _local_sort_key(p: Path):
                dt = parse_recording_timestamp(p.name)
                if dt:
                    return (0, dt.timestamp(), p.name)
                return (1, p.stat().st_mtime, p.name)
            video_files.sort(key=_local_sort_key)
            logger.info(
                f"Discovered {len(video_files)} video(s) in local directory '{input_target}' to process serially in chronological sequence.",
                extra_data={
                    "total_videos": len(video_files),
                    "first_video": video_files[0].name if video_files else None,
                    "last_video": video_files[-1].name if video_files else None,
                },
            )
            for idx, vf in enumerate(video_files, start=1):
                logger.info(f"[{idx}/{len(video_files)}] Processing serial video: {vf.name}")
                run_pipeline(vf, local_only=local_flag, force=args.force, delete_input=args.delete_input, premiere=args.premiere, split_zones=args.split_zones)
        else:
            run_pipeline(input_target, local_only=local_flag, force=args.force, delete_input=args.delete_input, premiere=args.premiere, split_zones=args.split_zones)
    elif args.command == "drive-cron":
        upload_flag = not args.no_upload
        exit_code = run_drive_cron(dry_run=args.dry_run, limit=args.limit, upload=upload_flag, force=args.force)
        sys.exit(exit_code)
    elif args.command == "watch":
        upload_flag = not args.no_upload
        run_watcher(interval=args.interval, limit=args.limit, upload=upload_flag, force=args.force)
    elif args.command == "sync-assets":
        settings = get_settings()
        client = GoogleDriveClient(
            input_folder_name=settings.drive.input_folder_name,
            processed_folder_name=settings.drive.processed_folder_name,
            output_folder_name=settings.drive.output_folder_name,
            assets_folder_name=settings.drive.assets_folder_name,
        )
        if args.upload:
            print("Uploading static assets to Google Drive Assets folder...")
            uploaded = client.sync_static_assets_to_drive(local_assets_dir=Path("assets"))
            print(f"Uploaded {len(uploaded)} asset(s) to Google Drive.")
        else:
            print("Syncing static assets from Google Drive Assets folder...")
            synced = client.sync_static_assets_from_drive(local_assets_dir=Path("assets"))
            print(f"Downloaded {len(synced)} missing asset(s) from Google Drive.")
    elif args.command == "report":
        gen = WeeklyReportGenerator()
        summary = gen.compile_weekly_summary(days=args.days)
        out_file = gen.generate_markdown_report(summary=summary, output_path=Path(args.output) if args.output else None)
        print(f"Weekly report generated: {out_file}")
        from src.publisher.playlist_manager import PlaylistManager
        cadence = PlaylistManager.check_hygiene_cadence()
        if cadence.get("due"):
            print(f"\n[HYGIENE REMINDER] {cadence['message']}")
        if args.email:
            sent = gen.send_weekly_report(summary)
            print("Weekly report email dispatched successfully." if sent else "Failed to send weekly report email.")
    elif args.command == "queue-status":
        settings = get_settings()
        mgr = PublishingQueueManager(queue_file=settings.youtube.publishing_queue_file)
        if args.sync:
            mgr.sync_queue_status()
        print(mgr.format_queue_summary())
    elif args.command == "sync-shorts":
        from src.publisher.playlist_manager import PlaylistManager
        from src.publisher.youtube_client import YouTubeClient
        settings = get_settings()
        yt_client = YouTubeClient(
            credentials_file=settings.youtube.credentials_file,
            client_secrets_file=settings.youtube.client_secrets_file,
            playlist_title=settings.youtube.series_title,
        )
        service = yt_client.get_authenticated_service()
        pl_mgr = PlaylistManager(series_playlist_title=settings.youtube.series_title)
        shorts_title = args.playlist_title or getattr(settings.shorts, "playlist_title", "Last Day on Earth: Survival — Shorts")
        prune = not args.keep_in_main
        main_pl_id = yt_client.get_or_create_playlist(youtube=service, title=settings.youtube.series_title)
        res = pl_mgr.sync_shorts_to_playlist(
            youtube=service,
            shorts_playlist_title=shorts_title,
            main_playlist_id=main_pl_id,
            prune_from_main=prune,
            youtube_client=yt_client,
        )
        print("Shorts Playlist Synchronization Complete:")
        print(f"  Shorts Playlist: {res['shorts_playlist_title']} ({res['shorts_playlist_id']})")
        print(f"  Added Shorts: {len(res['added_shorts'])} {res['added_shorts']}")
        print(f"  Already Present: {len(res['already_present'])}")
        print(f"  Pruned from Main Series: {len(res['pruned_from_main'])}")
    elif args.command == "hygiene":
        from src.publisher.playlist_manager import PlaylistManager
        cadence = PlaylistManager.check_hygiene_cadence(interval_days=args.interval_days)
        print("=" * 65)
        print("YouTube Channel & Video Hygiene Cadence")
        print("=" * 65)
        print(f"Status: {'DUE NOW' if cadence['due'] else 'HEALTHY'}")
        print(f"Message: {cadence['message']}")
        if cadence.get("last_run_utc"):
            print(f"Last Hygiene Run (UTC): {cadence['last_run_utc']}")
        print("\nTo perform a full hygiene scan and execution, use the /channel-hygiene skill or run:")
        print("  python scripts/audit_video_hygiene.py")
        print("  python scripts/execute_hygiene_cleanup.py")
        print("=" * 65)
    elif args.command == "community-post":
        from src.publisher.community_manager import CommunityEngagementManager
        mgr = CommunityEngagementManager()
        draft = mgr.generate_poll_draft(
            episode_number=args.episode,
            youtube_url=args.url,
            record=not args.no_save,
        )
        print("=" * 65)
        print("Community Engagement Draft (Ready for YouTube Studio -> Posts)")
        print("=" * 65)
        print(draft.format_studio_copy())
        print("=" * 65)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
