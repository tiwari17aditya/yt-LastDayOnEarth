"""Modular packager for standalone LDoE Zone/Location videos and companion Shorts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple

from src.exceptions import QuotaExceededError
from src.logging_config import get_logger
from src.processor.zone_splitter import ZoneSplitter
from src.subtitles.event_analyzer import SubtitleGenerator

logger = get_logger(component="ZonePackager")

ZONE_BADGE_MAP: Dict[str, str] = {
    "bunker_alfa": "ALFA",
    "bunker_bravo": "BRAVO",
    "crooked_creek_farm": "FARM",
    "blackport_police_station": "PD WAVES",
    "motel": "MOTEL",
    "gas_station": "GAS STN",
    "port_sewers": "SEWERS",
    "abandoned_factory": "FACTORY",
    "rest_stop": "REST STOP",
    "humanitarian_airdrop": "AIRDROP",
    "wasteland_event": "RAID",
}


def _zone_badge_label(zone_id: str, zone_name: str) -> str:
    """Resolve compact uppercase splatter-badge text for a standalone zone thumbnail."""
    if zone_id in ZONE_BADGE_MAP:
        return ZONE_BADGE_MAP[zone_id]
    cleaned = "".join(ch if ch.isalnum() or ch == " " else " " for ch in zone_name).strip().upper()
    return (cleaned.split()[0] if cleaned else "ZONE")[:10]


class BaseZonePackager(ABC):
    """Abstract interface for standalone zone segment rendering and publishing."""

    @abstractmethod
    def package_segments(
        self,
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
        """Detect, render, thumbnail, and optionally upload standalone zone clips."""


class ZonePackager(BaseZonePackager):
    """Cloud-optimized packager that renders zone segments in a single bounded FFmpeg pass."""

    def package_segments(
        self,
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
        """Package isolated zone episodes & zone Shorts with quota & cloud-timeout guards."""
        started_at = time.monotonic()
        zs_cfg = getattr(settings, "zone_splitting", None)
        max_runtime_seconds = int(getattr(zs_cfg, "max_cloud_runtime_seconds", 14400) or 14400)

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
        sub_engine = SubtitleGenerator(
            gemini_api_key=settings.gemini.api_key,
            model_name=settings.gemini.model,
        )

        results: List[Dict[str, Any]] = []
        quota_exhausted = False
        reserved_slots_utc: set[str] = set()
        next_slot_ref: Optional[datetime] = None

        for idx, seg in enumerate(segments, start=1):
            elapsed = time.monotonic() - started_at
            if max_runtime_seconds > 0 and elapsed >= max_runtime_seconds:
                logger.warning(
                    "Cloud runtime budget reached during zone packaging; stopping remaining segments cleanly",
                    extra_data={
                        "operation": "package_segments",
                        "component": "ZonePackager",
                        "file": str(source_video_path),
                        "root_cause": f"Elapsed {elapsed:.1f}s >= budget {max_runtime_seconds}s",
                        "recovery_action": "stop starting additional zone clips and return completed outputs",
                        "status": "budget_reached",
                    },
                )
                break

            ep_tag = f"ep{episode_number:03d}" if episode_number else "ep"
            clip_stem = f"{ep_tag}_{seg.zone_id}_{idx}"
            rendered_clip_path = out_root / f"{clip_stem}_rendered.mp4"
            seg_audio_track: Optional[Path] = None

            try:
                seg_ass_path = out_root / f"{clip_stem}.ass"
                seg_srt_path = out_root / f"{clip_stem}.srt"
                sub_engine.generate_subtitles(seg.events, seg_ass_path)
                sub_engine.generate_srt(seg.events, seg_srt_path)
                seg_captions = {"en": (seg_srt_path, "English (Gameplay Actions)")}

                try:
                    seg_bgm_path = out_root / f"{clip_stem}_bgm.m4a"
                    seg_audio_track, _ = audio_mixer.create_random_loop_sequence(
                        target_duration=seg.duration,
                        output_path=seg_bgm_path,
                    )
                except Exception as audio_err:
                    logger.warning(
                        f"Zone clip audio build degraded ({audio_err}); preserving source audio.",
                        extra_data={
                            "operation": "build_zone_audio",
                            "component": "ZonePackager",
                            "file": str(source_video_path),
                            "root_cause": str(audio_err),
                            "recovery_action": "render clip with original gameplay audio only",
                            "status": "degraded",
                        },
                    )
                    seg_audio_track = None

                # Single-pass bounded FFmpeg composite render directly from source range
                # (eliminates intermediate _raw.mp4 re-encode + quality loss).
                processor.render(
                    input_video=source_video_path,
                    output_video=rendered_clip_path,
                    subtitle_file=seg_ass_path if getattr(settings.processing, "burn_in_subtitles", False) else None,
                    music_file=seg_audio_track,
                    privacy_filter=blur_filter,
                    ducking_db=settings.processing.audio_ducking_db,
                    preset=settings.processing.video_preset,
                    mute_raw_audio=settings.processing.mute_raw_audio,
                    start_time=seg.start_time,
                    duration=seg.duration,
                )

                # Distinct zone thumbnail (episode_number=None avoids mirroring main curated ep JPG)
                zone_thumb_path: Optional[Path] = out_root / f"{clip_stem}_thumbnail.jpg"
                try:
                    thumbnail_gen.generate_thumbnail(
                        video_path=rendered_clip_path,
                        output_path=zone_thumb_path,
                        events=seg.events,
                        duration=seg.duration,
                        episode_number=None,
                        badge_text=_zone_badge_label(seg.zone_id, seg.zone_name),
                        zone_name=seg.zone_name,
                    )
                except Exception as thumb_err:
                    logger.warning(
                        f"Zone thumbnail generation degraded for {seg.zone_name}: {thumb_err}",
                        extra_data={
                            "operation": "generate_zone_thumbnail",
                            "component": "ZonePackager",
                            "file": str(rendered_clip_path),
                            "root_cause": str(thumb_err),
                            "recovery_action": "continue packaging without custom thumbnail",
                            "status": "degraded",
                        },
                    )
                    zone_thumb_path = None

                zone_publish_at = None
                zone_privacy = settings.youtube.privacy_status
                if not local_only and queue_mgr and getattr(settings.youtube, "scheduled_publish", True):
                    slot_utc = (
                        queue_mgr.get_next_slot(reference_time=next_slot_ref, slot_scope="zone")
                        if next_slot_ref
                        else queue_mgr.get_next_slot(slot_scope="zone")
                    )
                    candidate_str = slot_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
                    while candidate_str in reserved_slots_utc:
                        bump_ref = slot_utc + timedelta(minutes=1)
                        slot_utc = queue_mgr.get_next_slot(reference_time=bump_ref, slot_scope="zone")
                        candidate_str = slot_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
                    reserved_slots_utc.add(candidate_str)
                    next_slot_ref = slot_utc + timedelta(minutes=1)
                    zone_publish_at = candidate_str
                    zone_privacy = "private"

                zone_meta = publisher.generate_zone_metadata(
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
                except Exception as meta_err:
                    logger.warning(
                        f"Could not export zone metadata JSON for {clip_stem}: {meta_err}",
                        extra_data={
                            "operation": "export_zone_metadata",
                            "component": "ZonePackager",
                            "file": str(out_root / f"{clip_stem}_metadata.json"),
                            "root_cause": str(meta_err),
                            "recovery_action": "continue packaging without sidecar metadata JSON",
                            "status": "degraded",
                        },
                    )

                zone_url = "N/A (Local execution)"
                zone_video_id = ""
                if not local_only and uploaded_to_youtube and not quota_exhausted:
                    try:
                        zone_url = publisher.upload_video(rendered_clip_path, zone_meta)
                        if zone_url and "youtu" in zone_url:
                            cleaned_id = zone_url.rstrip("/").split("/")[-1].split("?v=")[-1]
                            if cleaned_id and cleaned_id not in ("N/A (Local execution)", "mock_ldoe_video"):
                                zone_video_id = cleaned_id
                    except QuotaExceededError as q_err:
                        quota_exhausted = True
                        logger.warning(
                            f"YouTube quota exhausted while uploading zone '{seg.zone_name}'; entering upload cooldown",
                            extra_data={
                                "operation": "upload_zone_video",
                                "component": "ZonePackager",
                                "file": str(rendered_clip_path),
                                "root_cause": str(q_err),
                                "recovery_action": "keep remaining zone renders local cleanly",
                                "status": "quota_exhausted",
                            },
                        )

                zone_shorts, quota_exhausted = self._package_companion_shorts(
                    seg=seg,
                    rendered_clip_path=rendered_clip_path,
                    out_root=out_root,
                    episode_number=episode_number,
                    zone_url=zone_url,
                    main_youtube_url=main_youtube_url,
                    zone_publish_at=zone_publish_at,
                    settings=settings,
                    publisher=publisher,
                    local_only=local_only,
                    uploaded_to_youtube=uploaded_to_youtube,
                    quota_exhausted=quota_exhausted,
                )

                scheduled_ist_str = "Immediate"
                if zone_publish_at and queue_mgr:
                    try:
                        slot_dt = datetime.fromisoformat(zone_publish_at.replace("Z", "+00:00"))
                        scheduled_ist_str = queue_mgr.format_ist_time(slot_dt)
                    except Exception:
                        scheduled_ist_str = zone_publish_at

                results.append({
                    **seg.to_dict(),
                    "rendered_path": str(rendered_clip_path),
                    "youtube_url": zone_url,
                    "video_id": zone_video_id,
                    "title": zone_meta.title,
                    "scheduled_publish_time_utc": zone_publish_at or "",
                    "scheduled_publish_time_ist": scheduled_ist_str,
                    "privacy_status": zone_privacy,
                    "shorts": zone_shorts,
                })
                logger.info(
                    f"Zone cut '{seg.zone_name}' processed ({seg.duration:.1f}s) -> Playlist: '{seg.playlist_title}'"
                )
            except Exception as err:
                logger.warning(
                    f"Zone segment packaging failed for '{seg.zone_name}': {err}",
                    extra_data={
                        "operation": "package_segments",
                        "component": "ZonePackager",
                        "file": str(source_video_path),
                        "zone": seg.zone_name,
                        "root_cause": str(err),
                        "recovery_action": "skip failed zone cut and continue remaining zones",
                        "status": "degraded",
                    },
                )
            finally:
                if seg_audio_track and Path(seg_audio_track).exists():
                    Path(seg_audio_track).unlink(missing_ok=True)

        return results

    def _package_companion_shorts(
        self,
        seg: Any,
        rendered_clip_path: Path,
        out_root: Path,
        episode_number: Optional[int],
        zone_url: str,
        main_youtube_url: str,
        zone_publish_at: Optional[str],
        settings: Any,
        publisher: Any,
        local_only: bool,
        uploaded_to_youtube: bool,
        quota_exhausted: bool,
    ) -> Tuple[List[Dict[str, Any]], bool]:
        """Render and optionally upload zone companion Shorts in complete isolation."""
        zs_cfg = getattr(settings, "zone_splitting", None)
        shorts_cfg = getattr(settings, "shorts", None)
        if not (
            getattr(zs_cfg, "generate_zone_shorts", True)
            and shorts_cfg
            and shorts_cfg.enabled
            and seg.duration >= getattr(shorts_cfg, "min_video_duration_for_shorts", 60.0)
            and rendered_clip_path.exists()
        ):
            return [], quota_exhausted

        zone_shorts: List[Dict[str, Any]] = []
        try:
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
                target_s_pl = (
                    seg.shorts_playlist_title
                    if getattr(zs_cfg, "separate_shorts_playlists", True)
                    else shorts_cfg.playlist_title
                )
                if not local_only and shorts_cfg.upload_shorts and uploaded_to_youtube and not quota_exhausted:
                    try:
                        delay = timedelta(hours=shorts_cfg.schedule_delay_hours)
                        s_pub_at = None
                        if zone_publish_at:
                            s_pub_at = (
                                datetime.fromisoformat(zone_publish_at.replace("Z", "+00:00")) + delay
                            ).strftime("%Y-%m-%dT%H:%M:%SZ")
                        elif getattr(settings.youtube, "scheduled_publish", True):
                            s_pub_at = (datetime.now(timezone.utc) + delay).strftime("%Y-%m-%dT%H:%M:%SZ")

                        s_meta = shorts_gen.build_shorts_metadata(
                            headline=v_meta.get("headline", seg.zone_name.upper()),
                            subtitle=v_meta.get("subtitle", f"{seg.zone_name} Highlights"),
                            episode_number=episode_number,
                            main_video_url=zone_url if "http" in zone_url else main_youtube_url,
                            playlist_url=target_s_pl,
                            publish_at=s_pub_at,
                            privacy_status="private" if s_pub_at else shorts_cfg.privacy_status,
                            playlist_title=target_s_pl,
                            zone_name=seg.zone_name,
                        )
                        s_url = publisher.upload_video(s_path, s_meta)
                        if s_url and "youtu" in s_url:
                            s_vid = s_url.rstrip("/").split("/")[-1].split("?v=")[-1]
                    except QuotaExceededError as sq_err:
                        quota_exhausted = True
                        logger.warning(
                            f"YouTube quota exhausted while uploading Short for '{seg.zone_name}'",
                            extra_data={
                                "operation": "upload_zone_short",
                                "component": "ZonePackager",
                                "file": str(s_path),
                                "root_cause": str(sq_err),
                                "recovery_action": "keep Short local without dropping zone MP4",
                                "status": "quota_exhausted",
                            },
                        )

                zone_shorts.append({
                    "path": str(s_path),
                    "youtube_url": s_url,
                    "video_id": s_vid,
                    "playlist_title": target_s_pl,
                })
        except Exception as short_err:
            logger.warning(
                f"Companion Short degraded for zone '{seg.zone_name}': {short_err}",
                extra_data={
                    "operation": "package_companion_shorts",
                    "component": "ZonePackager",
                    "file": str(rendered_clip_path),
                    "root_cause": str(short_err),
                    "recovery_action": "preserve main zone video result without companion Short",
                    "status": "degraded",
                },
            )
        return zone_shorts, quota_exhausted
