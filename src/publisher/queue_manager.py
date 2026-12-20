"""Publishing queue manager for automated YouTube release scheduling.

Provides queue management, slot calculation, and persistence for staged
video releases aligned with creator-specified Indian Standard Time (IST) rhythms.
- Weekdays (Mon-Fri): 2 videos per day (3:00 PM IST & 7:00 PM IST)
- Weekends (Sat-Sun): 3 videos per day (11:00 AM IST, 4:00 PM IST & 8:00 PM IST)
"""

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, asdict
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional
try:
    from zoneinfo import ZoneInfo
    IST = ZoneInfo("Asia/Kolkata")
except Exception:
    IST = timezone(timedelta(hours=5, minutes=30))

from src.logging_config import get_logger

logger = get_logger(component="PublishingQueueManager")


@dataclass
class PublishingQueueItem:
    """Represents a scheduled video item waiting or published in sequence."""
    episode_number: int
    video_id: str
    title: str
    scheduled_publish_time_utc: str  # RFC 3339 format, e.g. "2026-11-12T09:30:00Z"
    scheduled_publish_time_ist: str  # Human-readable IST string
    privacy_status: str = "private"
    status: str = "SCHEDULED"        # "SCHEDULED" or "PUBLISHED"
    youtube_url: str = ""
    enqueued_at_utc: str = ""
    comment_id: Optional[str] = None
    comment_status: str = "PENDING"  # "POSTED", "PENDING", "FAILED", "UNVERIFIED", "SKIPPED"
    playlist_url: str = ""
    comment_prompt: str = ""
    content_type: str = "episode"    # "episode", "zone", "zone_short", "short"
    playlist_title: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PublishingQueueItem":
        status = str(data.get("status", "SCHEDULED"))
        comment_id = data.get("comment_id")
        raw_comment_status = data.get("comment_status")
        if raw_comment_status:
            comment_status = str(raw_comment_status)
        elif comment_id:
            comment_status = "POSTED"
        elif status == "PUBLISHED":
            comment_status = "UNVERIFIED"
        else:
            comment_status = "PENDING"

        return cls(
            episode_number=int(data.get("episode_number", 0)),
            video_id=str(data.get("video_id", "")),
            title=str(data.get("title", "")),
            scheduled_publish_time_utc=str(data.get("scheduled_publish_time_utc", "")),
            scheduled_publish_time_ist=str(data.get("scheduled_publish_time_ist", "")),
            privacy_status=str(data.get("privacy_status", "private")),
            status=status,
            youtube_url=str(data.get("youtube_url", "")),
            enqueued_at_utc=str(data.get("enqueued_at_utc", "")),
            comment_id=str(comment_id) if comment_id else None,
            comment_status=comment_status,
            playlist_url=str(data.get("playlist_url", "") or ""),
            comment_prompt=str(data.get("comment_prompt", "") or ""),
            content_type=str(data.get("content_type", "episode") or "episode"),
            playlist_title=str(data.get("playlist_title", "") or ""),
        )


class BasePublishingQueue(ABC):
    """Abstract interface for release scheduling and deferred engagement comment persistence."""

    @abstractmethod
    def get_next_slot(
        self,
        reference_time: Optional[datetime] = None,
        slot_scope: str = "episode",
    ) -> datetime:
        """Compute the next chronological release slot in UTC."""

    @abstractmethod
    def add_scheduled_video(
        self,
        video_id: str,
        title: str,
        episode_number: int,
        publish_at_utc: datetime,
        youtube_url: str = "",
        privacy_status: str = "private",
        comment_id: Optional[str] = None,
        comment_status: Optional[str] = None,
        playlist_url: str = "",
        comment_prompt: str = "",
        content_type: str = "episode",
        playlist_title: str = "",
    ) -> PublishingQueueItem:
        """Persist a newly scheduled upload in the publishing queue."""

    @abstractmethod
    def sync_queue_status(self, youtube_service: Optional[Any] = None) -> List[PublishingQueueItem]:
        """Synchronize scheduled vs published state for queued items."""

    @abstractmethod
    def backfill_pending_comments(
        self,
        yt_client: Any,
        youtube_service: Any,
        default_playlist_url: Optional[str] = None,
        max_per_run: int = 10,
        lookback_days: int = 35,
    ) -> Dict[str, Any]:
        """Post deferred engagement comments once scheduled uploads become public."""


class PublishingQueueManager(BasePublishingQueue):
    """Manages the series release schedule queue and calculates publication slots."""

    DEFAULT_WEEKDAY_SLOTS = [time(15, 0), time(19, 0)]          # 3:00 PM, 7:00 PM IST
    DEFAULT_WEEKEND_SLOTS = [time(11, 0), time(16, 0), time(20, 0)]  # 11:00 AM, 4:00 PM, 8:00 PM IST
    DEFAULT_ZONE_WEEKDAY_SLOTS = [time(13, 0), time(21, 30)]    # Off-peak zone release slots (Mon-Fri)
    DEFAULT_ZONE_WEEKEND_SLOTS = [time(13, 30), time(18, 0), time(22, 0)]  # Off-peak zone slots (Sat-Sun)

    def __init__(
        self,
        queue_file: Path = Path("data/publishing_queue.json"),
        weekday_slots: Optional[List[time]] = None,
        weekend_slots: Optional[List[time]] = None,
        zone_weekday_slots: Optional[List[time]] = None,
        zone_weekend_slots: Optional[List[time]] = None,
        min_lead_time_minutes: int = 45,
    ) -> None:
        self.queue_file = Path(queue_file)
        self.weekday_slots = sorted(weekday_slots or self.DEFAULT_WEEKDAY_SLOTS)
        self.weekend_slots = sorted(weekend_slots or self.DEFAULT_WEEKEND_SLOTS)
        self.zone_weekday_slots = sorted(zone_weekday_slots or self.DEFAULT_ZONE_WEEKDAY_SLOTS)
        self.zone_weekend_slots = sorted(zone_weekend_slots or self.DEFAULT_ZONE_WEEKEND_SLOTS)
        self.min_lead_time_minutes = min_lead_time_minutes
        self._ensure_queue_file()

    @staticmethod
    def _is_short_item(item: PublishingQueueItem) -> bool:
        """Return True if a queue entry represents a Companion/Zone Short rather than long-form."""
        ctype = (item.content_type or "episode").lower()
        if ctype in ("short", "zone_short"):
            return True
        title_l = (item.title or "").lower()
        pl_l = (item.playlist_title or "").lower()
        return (
            "#short" in title_l
            or "#shorts" in title_l
            or "ldoe survival #" in title_l
            or "shorts" in pl_l
        )

    @classmethod
    def _matches_slot_scope(cls, item: PublishingQueueItem, slot_scope: str) -> bool:
        """Filter queue entries so Shorts and Zone videos never push Main Series release slots."""
        if slot_scope == "all":
            return True
        is_short = cls._is_short_item(item)
        ctype = (item.content_type or "episode").lower()
        if slot_scope == "zone":
            return ctype == "zone" and not is_short
        # Default 'episode' scope tracks only Main Series long-form uploads
        return (not is_short) and ctype != "zone"

    def _ensure_queue_file(self) -> None:
        """Ensures the queue file exists with valid JSON structure."""
        if not self.queue_file.exists():
            self.queue_file.parent.mkdir(parents=True, exist_ok=True)
            initial_data = {
                "description": "Last Day on Earth Automated YouTube Publishing Release Queue",
                "weekday_slots_ist": [s.strftime("%H:%M") for s in self.weekday_slots],
                "weekend_slots_ist": [s.strftime("%H:%M") for s in self.weekend_slots],
                "queue": [],
                "last_updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            with open(self.queue_file, "w", encoding="utf-8") as f:
                json.dump(initial_data, f, indent=2)

    def load_queue(self) -> List[PublishingQueueItem]:
        """Loads and returns the list of queued items."""
        if not self.queue_file.exists():
            return []
        try:
            with open(self.queue_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            items = [PublishingQueueItem.from_dict(it) for it in data.get("queue", [])]
            return items
        except Exception as e:
            logger.warning(
                f"Could not load publishing queue from {self.queue_file}: {e}. Returning empty queue.",
                extra_data={"file": str(self.queue_file), "error": str(e)},
            )
            return []

    def save_queue(self, items: List[PublishingQueueItem]) -> None:
        """Saves queued items back to the JSON file."""
        self.queue_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "description": "Last Day on Earth Automated YouTube Publishing Release Queue",
            "weekday_slots_ist": [s.strftime("%H:%M") for s in self.weekday_slots],
            "weekend_slots_ist": [s.strftime("%H:%M") for s in self.weekend_slots],
            "queue": [it.to_dict() for it in items],
            "last_updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        with open(self.queue_file, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)

    def get_latest_scheduled_time(self, slot_scope: str = "episode") -> Optional[datetime]:
        """Returns the latest scheduled publish time in UTC for the requested slot scope."""
        items = self.load_queue()
        latest_dt: Optional[datetime] = None
        for it in items:
            if not it.scheduled_publish_time_utc or not self._matches_slot_scope(it, slot_scope):
                continue
            try:
                dt = datetime.fromisoformat(it.scheduled_publish_time_utc.replace("Z", "+00:00"))
                if latest_dt is None or dt > latest_dt:
                    latest_dt = dt
            except Exception:
                continue
        return latest_dt

    def get_next_slot(
        self,
        reference_time: Optional[datetime] = None,
        slot_scope: str = "episode",
    ) -> datetime:
        """Calculates the next open publication slot in UTC without Short/Zone overlap."""
        now_utc = datetime.now(timezone.utc)
        latest_queued_utc = self.get_latest_scheduled_time(slot_scope=slot_scope)

        # Determine reference point
        if reference_time is not None:
            ref_utc = reference_time if reference_time.tzinfo else reference_time.replace(tzinfo=timezone.utc)
        else:
            ref_utc = now_utc + timedelta(minutes=self.min_lead_time_minutes)

        if latest_queued_utc and latest_queued_utc > ref_utc:
            ref_utc = latest_queued_utc + timedelta(seconds=1)

        # Convert reference point to IST for slot matching
        ref_ist = ref_utc.astimezone(IST)
        candidate_date = ref_ist.date()

        wk_slots = self.zone_weekday_slots if slot_scope == "zone" else self.weekday_slots
        we_slots = self.zone_weekend_slots if slot_scope == "zone" else self.weekend_slots

        # Search for the earliest slot matching weekday/weekend matrix strictly >= ref_ist
        for _ in range(60):  # Check up to 60 days ahead
            is_weekend = candidate_date.weekday() in (5, 6)  # Saturday=5, Sunday=6
            day_slots = we_slots if is_weekend else wk_slots

            for slot_time in day_slots:
                candidate_dt_ist = datetime.combine(candidate_date, slot_time, tzinfo=IST)
                if candidate_dt_ist >= ref_ist:
                    candidate_dt_utc = candidate_dt_ist.astimezone(timezone.utc)
                    logger.info(
                        f"Allocated {slot_scope} publishing slot: {candidate_dt_ist.strftime('%d %b %Y, %I:%M %p IST')} "
                        f"({candidate_dt_utc.strftime('%Y-%m-%dT%H:%M:%SZ')})",
                        extra_data={
                            "slot_scope": slot_scope,
                            "slot_ist": candidate_dt_ist.isoformat(),
                            "slot_utc": candidate_dt_utc.isoformat(),
                            "is_weekend": is_weekend,
                        },
                    )
                    return candidate_dt_utc

            candidate_date += timedelta(days=1)

        # Fallback safeguard: ref_utc + 1 day
        return ref_utc + timedelta(days=1)

    def add_scheduled_video(
        self,
        video_id: str,
        title: str,
        episode_number: int,
        publish_at_utc: datetime,
        youtube_url: str = "",
        privacy_status: str = "private",
        comment_id: Optional[str] = None,
        comment_status: Optional[str] = None,
        playlist_url: str = "",
        comment_prompt: str = "",
        content_type: str = "episode",
        playlist_title: str = "",
    ) -> PublishingQueueItem:
        """Enqueues a newly scheduled video in the persistent queue."""
        publish_at_utc = publish_at_utc if publish_at_utc.tzinfo else publish_at_utc.replace(tzinfo=timezone.utc)
        dt_ist = publish_at_utc.astimezone(IST)
        formatted_ist = dt_ist.strftime("%d %b %Y, %I:%M %p IST")
        formatted_utc = publish_at_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        now_utc_str = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        if not youtube_url and video_id:
            youtube_url = f"https://youtu.be/{video_id}"

        resolved_comment_status = comment_status or ("POSTED" if comment_id else "PENDING")

        new_item = PublishingQueueItem(
            episode_number=episode_number,
            video_id=video_id,
            title=title,
            scheduled_publish_time_utc=formatted_utc,
            scheduled_publish_time_ist=formatted_ist,
            privacy_status=privacy_status,
            status="SCHEDULED",
            youtube_url=youtube_url,
            enqueued_at_utc=now_utc_str,
            comment_id=comment_id,
            comment_status=resolved_comment_status,
            playlist_url=playlist_url or "",
            comment_prompt=comment_prompt or "",
            content_type=content_type or "episode",
            playlist_title=playlist_title or "",
        )

        items = self.load_queue()
        # Prevent exact duplicate video_id entry
        items = [it for it in items if it.video_id != video_id]
        items.append(new_item)
        # Sort queue by episode_number and publish time
        items.sort(key=lambda x: (x.episode_number, x.scheduled_publish_time_utc))
        self.save_queue(items)

        logger.info(
            f"Successfully queued Episode #{episode_number} ('{title}') for scheduled release at {formatted_ist}",
            extra_data=new_item.to_dict(),
        )
        return new_item

    def sync_queue_status(self, youtube_service: Optional[Any] = None) -> List[PublishingQueueItem]:
        """Updates status of queued items based on current time and optional YouTube API query."""
        items = self.load_queue()
        now_utc = datetime.now(timezone.utc)
        modified = False

        for it in items:
            if it.status == "SCHEDULED":
                try:
                    dt = datetime.fromisoformat(it.scheduled_publish_time_utc.replace("Z", "+00:00"))
                    if now_utc >= dt:
                        it.status = "PUBLISHED"
                        it.privacy_status = "public"
                        modified = True
                        logger.info(f"Video {it.video_id} (Episode #{it.episode_number}) release time passed; marked as PUBLISHED.")
                except Exception:
                    pass

        # Optional YouTube API status verification
        if youtube_service and any(it.status == "SCHEDULED" for it in items):
            for it in items:
                if it.status == "SCHEDULED" and it.video_id:
                    try:
                        resp = youtube_service.videos().list(id=it.video_id, part="status").execute()
                        items_resp = resp.get("items", [])
                        if items_resp:
                            stat = items_resp[0].get("status", {})
                            current_privacy = stat.get("privacyStatus")
                            if current_privacy == "public":
                                it.status = "PUBLISHED"
                                it.privacy_status = "public"
                                modified = True
                    except Exception as yt_err:
                        logger.debug(f"Could not verify YouTube status for video {it.video_id}: {yt_err}")

        if modified:
            self.save_queue(items)

        return items

    def backfill_pending_comments(
        self,
        yt_client: Any,
        youtube_service: Any,
        default_playlist_url: Optional[str] = None,
        max_per_run: int = 10,
        lookback_days: int = 35,
    ) -> Dict[str, Any]:
        """Posts deferred creator engagement comments once scheduled videos go public.

        Covers both items explicitly marked ``PENDING``/``FAILED`` and legacy ``UNVERIFIED``
        published items within ``lookback_days`` after verifying no creator comment already exists.
        """
        from src.exceptions import QuotaExceededError
        from src.publisher.youtube_client import is_quota_exceeded_error

        summary: Dict[str, Any] = {
            "checked": 0,
            "posted": 0,
            "already_commented": 0,
            "skipped": 0,
            "failed": 0,
            "quota_exhausted": False,
            "video_ids_posted": [],
        }
        if not yt_client or not youtube_service:
            return summary

        items = self.sync_queue_status(youtube_service=youtube_service)
        now_utc = datetime.now(timezone.utc)
        cutoff = now_utc - timedelta(days=lookback_days)
        modified = False
        processed = 0

        candidates = [
            it for it in items
            if it.status == "PUBLISHED"
            and it.video_id
            and it.comment_status in ("PENDING", "FAILED", "UNVERIFIED")
        ]
        pending_first = sorted(
            [c for c in candidates if c.comment_status in ("PENDING", "FAILED")],
            key=lambda x: x.scheduled_publish_time_utc or "",
        )
        unverified_rest = sorted(
            [c for c in candidates if c.comment_status == "UNVERIFIED"],
            key=lambda x: x.scheduled_publish_time_utc or "",
            reverse=True,
        )
        ordered_candidates = pending_first + unverified_rest

        for it in ordered_candidates:
            if processed >= max_per_run:
                break

            if it.comment_status == "UNVERIFIED" and it.scheduled_publish_time_utc:
                try:
                    sched_dt = datetime.fromisoformat(it.scheduled_publish_time_utc.replace("Z", "+00:00"))
                    if sched_dt < cutoff:
                        continue
                except Exception:
                    pass

            summary["checked"] += 1
            processed += 1

            # Verify live YouTube privacy status before commenting
            try:
                vresp = youtube_service.videos().list(id=it.video_id, part="status").execute()
                vitems = vresp.get("items", [])
                if not vitems:
                    summary["skipped"] += 1
                    continue
                live_privacy = vitems[0].get("status", {}).get("privacyStatus", "")
                if live_privacy == "private":
                    it.status = "SCHEDULED"
                    it.privacy_status = "private"
                    modified = True
                    summary["skipped"] += 1
                    continue
            except Exception as status_err:
                if isinstance(status_err, QuotaExceededError) or is_quota_exceeded_error(status_err):
                    summary["quota_exhausted"] = True
                    logger.warning(
                        f"YouTube quota exhausted while checking status for {it.video_id}",
                        extra_data={
                            "operation": "backfill_pending_comments",
                            "component": "PublishingQueueManager",
                            "file": str(self.queue_file),
                            "root_cause": str(status_err),
                            "recovery_action": "stop comment backfill cleanly until quota resets",
                            "status": "quota_exhausted",
                        },
                    )
                    break
                logger.warning(
                    f"Could not inspect live status for {it.video_id}: {status_err}",
                    extra_data={
                        "operation": "backfill_pending_comments",
                        "component": "PublishingQueueManager",
                        "file": str(self.queue_file),
                        "root_cause": str(status_err),
                        "recovery_action": "continue comment check with cached queue status",
                        "status": "degraded",
                    },
                )

            try:
                # Check if creator/series comment already exists (prevents duplicates)
                if hasattr(yt_client, "has_creator_comment"):
                    existing_cid = yt_client.has_creator_comment(youtube_service, it.video_id)
                    if existing_cid:
                        it.comment_id = existing_cid
                        it.comment_status = "POSTED"
                        modified = True
                        summary["already_commented"] += 1
                        continue

                pl_url = it.playlist_url or default_playlist_url
                cid = yt_client.post_engagement_comment(
                    youtube=youtube_service,
                    video_id=it.video_id,
                    episode_number=it.episode_number,
                    playlist_url=pl_url,
                    custom_question=it.comment_prompt or None,
                )
            except Exception as comment_err:
                if isinstance(comment_err, QuotaExceededError) or is_quota_exceeded_error(comment_err):
                    summary["quota_exhausted"] = True
                    logger.warning(
                        f"YouTube quota exhausted while posting comment for {it.video_id}",
                        extra_data={
                            "operation": "post_engagement_comment",
                            "component": "PublishingQueueManager",
                            "file": str(self.queue_file),
                            "root_cause": str(comment_err),
                            "recovery_action": "save queue progress and retry next run",
                            "status": "quota_exhausted",
                        },
                    )
                    break
                cid = None
                logger.warning(
                    f"Engagement comment backfill exception for {it.video_id}: {comment_err}",
                    extra_data={
                        "operation": "post_engagement_comment",
                        "component": "PublishingQueueManager",
                        "file": str(self.queue_file),
                        "root_cause": str(comment_err),
                        "recovery_action": "mark comment status FAILED for retry",
                        "status": "failed",
                    },
                )

            if cid:
                it.comment_id = cid
                it.comment_status = "POSTED"
                modified = True
                summary["posted"] += 1
                summary["video_ids_posted"].append(it.video_id)
            else:
                it.comment_status = "FAILED"
                modified = True
                summary["failed"] += 1

        if modified:
            self.save_queue(items)

        return summary

    def get_scheduled_videos(self) -> List[PublishingQueueItem]:
        """Returns all videos currently scheduled (not yet published)."""
        return [it for it in self.load_queue() if it.status == "SCHEDULED"]

    def format_ist_time(self, dt: datetime) -> str:
        """Converts any datetime to readable IST format."""
        dt_ist = dt.astimezone(IST) if dt.tzinfo else dt.replace(tzinfo=timezone.utc).astimezone(IST)
        return dt_ist.strftime("%d %b %Y, %I:%M %p IST")

    def format_queue_summary(self) -> str:
        """Returns a formatted human-readable summary of the publishing queue."""
        items = self.load_queue()
        if not items:
            return "Publishing release queue is currently empty."

        lines = [
            f"YouTube Publishing Release Queue ({len(items)} items tracked):",
            "Weekday Cadence: 2 videos/day (3:00 PM & 7:00 PM IST)",
            "Weekend Cadence: 3 videos/day (11:00 AM, 4:00 PM & 8:00 PM IST)",
            "-" * 65,
        ]
        for it in items:
            status_symbol = "⏳ [SCHEDULED]" if it.status == "SCHEDULED" else "✅ [PUBLISHED]"
            lines.append(
                f"{status_symbol} Ep #{it.episode_number:03d} | {it.scheduled_publish_time_ist} | {it.video_id} | {it.title[:35]}..."
            )
        lines.append("-" * 65)
        return "\n".join(lines)
