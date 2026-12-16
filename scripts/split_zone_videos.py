#!/usr/bin/env python3
"""Inspect, extract, and publish standalone LDoE Zone/Location videos from a multi-zone recording.

Examples:
    # Preview detected Farm / Police Station / Bunker Alfa boundaries without writing videos:
    python scripts/split_zone_videos.py --video input/recording.mp4 --dry-run

    # Render standalone local zone videos & thumbnails (no YouTube upload):
    python scripts/split_zone_videos.py --video input/recording.mp4 --episode 164

    # Render and upload standalone zone videos + Shorts to dedicated Zone Playlists:
    python scripts/split_zone_videos.py --video input/recording.mp4 --episode 164 --upload
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.audio.selector import AudioMixer
from src.config import get_settings
from src.logging_config import get_logger
from src.main import process_zone_segments_for_episode
from src.processor.motion_detector import MotionDetector
from src.processor.thumbnail_generator import ThumbnailGenerator
from src.processor.video_processor import VideoProcessor
from src.processor.zone_splitter import ZoneSplitter
from src.publisher.multi_publisher import MultiPlatformPublisher
from src.publisher.queue_manager import PublishingQueueManager
from src.publisher.title_manager import TitleManager
from src.publisher.youtube_client import YouTubeClient
from src.subtitles.event_analyzer import SubtitleGenerator

logger = get_logger(component="SplitZoneCLI")


def _fmt_mmss(sec: float) -> str:
    mins = int(sec // 60)
    rem = int(sec % 60)
    return f"{mins:02d}:{rem:02d}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Detect and extract standalone LDoE Zone videos.")
    parser.add_argument("--video", "-i", type=str, required=True, help="Path to source multi-zone gameplay MP4")
    parser.add_argument("--episode", type=int, default=None, help="Source episode number for description reference")
    parser.add_argument("--dry-run", action="store_true", help="Inspect zone timestamps and playlists without rendering")
    parser.add_argument("--upload", action="store_true", help="Upload extracted zone videos & Shorts to dedicated Zone Playlists")
    parser.add_argument("--min-seconds", type=float, default=None, help="Override minimum zone duration threshold (seconds)")
    parser.add_argument("--include-resources", action="store_true", help="Also isolate Pine/Limestone/Oak farming runs")
    parser.add_argument("--no-trim-idle", action="store_true", help="Skip automatic idle/stuck screen trimming before splitting")
    args = parser.parse_args()

    video_path = Path(args.video)
    if not video_path.exists():
        print(f"Error: Video file not found: {video_path}")
        return 1

    settings = get_settings()
    zs_cfg = settings.zone_splitting
    working_video = video_path
    trimmed_temp_path: Path | None = None

    sub_engine = SubtitleGenerator(
        gemini_api_key=settings.gemini.api_key,
        model_name=settings.gemini.model,
    )
    duration = sub_engine.get_video_duration(working_video)
    events = sub_engine.analyze_events(working_video)

    should_trim_idle = (
        not args.dry_run
        and not args.no_trim_idle
        and getattr(settings.processing, "remove_idle_segments", True)
    )
    if should_trim_idle:
        try:
            motion = MotionDetector(
                temp_dir=settings.processing.temp_dir,
                fast_stream_copy=getattr(settings.processing, "motion_fast_stream_copy", True),
            )
            idle_segs = motion.detect_idle_segments(
                video_path=working_video,
                min_idle_duration=getattr(settings.processing, "min_idle_duration", 15.0),
                motion_threshold=getattr(settings.processing, "idle_motion_threshold", 0.015),
            )
            if idle_segs:
                trimmed_candidate = settings.processing.temp_dir / f"{working_video.stem}_zone_active{working_video.suffix}"
                working_video = motion.remove_idle_segments(
                    input_video=working_video,
                    idle_segments=idle_segs,
                    output_video=trimmed_candidate,
                )
                if working_video != video_path and working_video.exists():
                    trimmed_temp_path = working_video
                    events = motion.adjust_event_timestamps(events, idle_segs)
                    duration = sub_engine.get_video_duration(working_video)
        except Exception as exc:
            logger.warning(
                f"Standalone zone CLI idle trim degraded ({exc}); continuing with untrimmed input",
                extra_data={
                    "operation": "trim_idle_segments",
                    "component": "SplitZoneCLI",
                    "file": str(video_path),
                    "root_cause": str(exc),
                    "recovery_action": "continue splitting with original video",
                    "status": "degraded",
                },
            )
            working_video = video_path

    splitter = ZoneSplitter(
        gemini_api_key=settings.gemini.api_key,
        gemini_model=settings.gemini.model,
        min_segment_seconds=args.min_seconds if args.min_seconds is not None else zs_cfg.min_segment_seconds,
        merge_gap_seconds=zs_cfg.merge_gap_seconds,
        boundary_pad_seconds=zs_cfg.boundary_pad_seconds,
        include_event_zones=zs_cfg.include_event_zones,
        include_resource_zones=args.include_resources or zs_cfg.include_resource_zones,
        max_segments_per_video=zs_cfg.max_zone_videos_per_episode,
    )

    try:
        segments = splitter.detect_zone_segments(
            video_path=working_video,
            events=events,
            video_duration=duration,
        )

        print("=" * 72)
        print(f"Zone Segmentation Preview: {video_path.name} ({_fmt_mmss(duration)} total)")
        print("=" * 72)
        if not segments:
            print("No isolated location segments met the minimum duration threshold.")
            return 0

        for idx, seg in enumerate(segments, start=1):
            print(
                f"[{idx}] {seg.zone_name} ({seg.category.upper()}) | "
                f"{_fmt_mmss(seg.start_time)} -> {_fmt_mmss(seg.end_time)} ({seg.duration:.0f}s) | "
                f"Source: {seg.detection_source}"
            )
            print(f"    Video Playlist : {seg.playlist_title}")
            print(f"    Shorts Playlist: {seg.shorts_playlist_title}")

        if args.dry_run:
            print("\n[DRY RUN] No clips were extracted or uploaded.")
            return 0

        title_mgr = TitleManager(
            tracker_file=settings.youtube.series_tracker_file,
            episode_numbering=settings.youtube.episode_numbering,
        )
        ep_num = args.episode or title_mgr.get_current_episode()
        queue_mgr = (
            PublishingQueueManager(queue_file=settings.youtube.publishing_queue_file)
            if getattr(settings.youtube, "scheduled_publish", True)
            else None
        )
        yt_pub = YouTubeClient(
            client_secrets_file=settings.youtube.client_secrets_file,
            token_file=settings.youtube.token_file,
            privacy_status=settings.youtube.privacy_status,
            playlist_title=settings.youtube.playlist_title,
            title_manager=title_mgr,
            gemini_api_key=settings.gemini.api_key,
            gemini_model=settings.gemini.model,
            queue_manager=queue_mgr,
        )
        publisher = MultiPlatformPublisher(youtube_client=yt_pub)

        results = process_zone_segments_for_episode(
            source_video_path=working_video,
            episode_number=ep_num,
            main_youtube_url="",
            events=events,
            video_duration=duration,
            settings=settings,
            processor=VideoProcessor(output_dir=zs_cfg.output_dir),
            audio_mixer=AudioMixer(library_path=settings.processing.music_library_file),
            thumbnail_gen=ThumbnailGenerator(output_dir=zs_cfg.output_dir),
            publisher=publisher,
            queue_mgr=queue_mgr,
            local_only=not args.upload,
            uploaded_to_youtube=bool(args.upload),
        )
        print(f"\nCompleted {len(results)} standalone zone video(s).")
        return 0
    finally:
        if trimmed_temp_path and trimmed_temp_path.exists():
            trimmed_temp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
