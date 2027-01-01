"""Advanced YouTube playlist management, chronological sorting, and deduplication.

Ensures series playlists maintain strict chronological ordering:
Episode #1 -> Episode #2 -> ... -> Episode #N
so viewer autoplay and algorithmic binge-watching flow naturally.
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Any, Optional
from src.logging_config import get_logger
from src.exceptions import PublishingError

logger = get_logger(component="PlaylistManager")


class PlaylistManager:
    """Manages YouTube series playlists, item positioning, deduplication, and synchronization."""

    def __init__(self, series_playlist_title: str = "Last Day on Earth: Survival — Official Gameplay Series") -> None:
        self.playlist_title = series_playlist_title

    def extract_episode_number(self, title: str) -> Optional[int]:
        """Extracts episode number from video title (e.g. '#12', 'Episode 12', 'Ep 12')."""
        match = re.search(r"#(\d+)", title)
        if match:
            return int(match.group(1))

        match = re.search(r"(?:Episode|Ep)\.?\s*(\d+)", title, re.IGNORECASE)
        if match:
            return int(match.group(1))

        return None

    def get_playlist_items(self, youtube: Any, playlist_id: str) -> List[Dict[str, Any]]:
        """Retrieves all items currently in a YouTube playlist with position and video details."""
        try:
            items = []
            req = youtube.playlistItems().list(
                playlistId=playlist_id,
                part="id,snippet,contentDetails",
                maxResults=50,
            )
            while req:
                resp = req.execute()
                for item in resp.get("items", []):
                    snippet = item.get("snippet", {})
                    v_id = snippet.get("resourceId", {}).get("videoId")
                    v_title = snippet.get("title", "")
                    pos = snippet.get("position", 0)
                    ep_num = self.extract_episode_number(v_title)

                    items.append({
                        "item_id": item.get("id"),
                        "video_id": v_id,
                        "title": v_title,
                        "position": pos,
                        "episode_number": ep_num,
                    })
                req = youtube.playlistItems().list_next(req, resp)

            return items
        except Exception as e:
            err_str = str(e).lower()
            if "playlistnotfound" in err_str or "not found" in err_str or "404" in err_str:
                logger.info(f"Playlist {playlist_id} not found or newly created ({e}); returning empty items list.")
                return []
            logger.error(f"Failed to fetch items for playlist {playlist_id}: {e}")
            raise PublishingError(
                operation="get_playlist_items",
                root_cause=str(e),
                recovery_action="Check YouTube API quota or playlist permissions.",
                file_path=playlist_id,
            )

    def audit_playlist(self, youtube: Any, playlist_id: str) -> Dict[str, Any]:
        """Audits the playlist for chronological ordering, duplicates, and missing episodes."""
        items = self.get_playlist_items(youtube, playlist_id)

        seen_videos = set()
        duplicates = []
        episode_order = []
        is_chronological = True

        last_ep = -1
        for it in items:
            vid = it["video_id"]
            ep = it["episode_number"]

            if vid in seen_videos:
                duplicates.append(it)
            seen_videos.add(vid)

            if ep is not None:
                episode_order.append(ep)
                if ep < last_ep:
                    is_chronological = False
                last_ep = ep

        return {
            "playlist_id": playlist_id,
            "total_items": len(items),
            "unique_videos": len(seen_videos),
            "is_chronological": is_chronological,
            "episode_order": episode_order,
            "duplicates": duplicates,
            "items": items,
        }

    def sort_playlist_chronological(self, youtube: Any, playlist_id: str) -> bool:
        """Reorders playlist items into strict ascending chronological order (Episode 1 to N)."""
        logger.info(f"Initiating chronological sort for playlist {playlist_id}...")
        items = self.get_playlist_items(youtube, playlist_id)
        if not items:
            logger.info("Playlist is empty; nothing to sort.")
            return True

        # Sort items: primary key = episode_number (defaulting to 9999 if unnumbered), secondary = original position
        sorted_items = sorted(
            items,
            key=lambda x: (x["episode_number"] if x["episode_number"] is not None else 9999, x["position"]),
        )

        # Update position for each item that is out of place
        updated_count = 0
        manual_sort_needed = False
        for target_pos, it in enumerate(sorted_items):
            current_pos = it["position"]
            if current_pos != target_pos:
                try:
                    update_body = {
                        "id": it["item_id"],
                        "snippet": {
                            "playlistId": playlist_id,
                            "resourceId": {
                                "kind": "youtube#video",
                                "videoId": it["video_id"],
                            },
                            "position": target_pos,
                        },
                    }
                    youtube.playlistItems().update(part="snippet", body=update_body).execute()
                    logger.info(
                        f"Moved Video '{it['title'][:40]}' to position {target_pos} (Episode #{it['episode_number']})"
                    )
                    updated_count += 1
                except Exception as ue:
                    err_str = str(ue).lower()
                    if "manualsortrequired" in err_str or "manual" in err_str:
                        logger.warning(
                            "YouTube playlist sort setting requires manual mode. "
                            "Switching to chronological re-insertion rebuild..."
                        )
                        manual_sort_needed = True
                        break
                    else:
                        logger.warning(f"Could not reposition item {it['item_id']} to {target_pos}: {ue}")

        if manual_sort_needed:
            return self.rebuild_playlist_chronological(youtube, playlist_id)

        logger.info(f"Playlist sorting complete. Repositioned {updated_count} item(s).")
        return True

    def rebuild_playlist_chronological(self, youtube: Any, playlist_id: str) -> bool:
        """Rebuilds playlist by clearing and re-inserting items sequentially from Episode 1 to N.

        Bypasses YouTube's 'manualSortRequired' restriction by inserting items in chronological order.
        """
        logger.info(f"Rebuilding playlist {playlist_id} in chronological order...")
        items = self.get_playlist_items(youtube, playlist_id)
        if not items:
            return True

        # Deduplicate and sort items by episode number ascending
        seen = set()
        unique_ordered_items = []
        # Sort items: primary key = episode_number (defaulting to 9999 if unnumbered), secondary = original position
        sorted_items = sorted(
            items,
            key=lambda x: (x["episode_number"] if x["episode_number"] is not None else 9999, x["position"]),
        )
        for it in sorted_items:
            if it["video_id"] not in seen:
                seen.add(it["video_id"])
                unique_ordered_items.append(it)

        logger.info(f"Deleting {len(items)} existing items to rebuild in ascending order...")
        for it in items:
            try:
                youtube.playlistItems().delete(id=it["item_id"]).execute()
            except Exception as de:
                logger.warning(f"Failed deleting playlist item {it['item_id']}: {de}")

        logger.info(f"Re-inserting {len(unique_ordered_items)} items sequentially in chronological order (#1 -> #N)...")
        for it in unique_ordered_items:
            try:
                body = {
                    "snippet": {
                        "playlistId": playlist_id,
                        "resourceId": {
                            "kind": "youtube#video",
                            "videoId": it["video_id"],
                        },
                    }
                }
                youtube.playlistItems().insert(part="snippet", body=body).execute()
                logger.info(f"Appended Video {it['video_id']} (Ep #{it['episode_number']}) - {it['title'][:40]}")
            except Exception as ie:
                logger.error(f"Failed to insert video {it['video_id']} into playlist: {ie}")


        logger.info("Successfully rebuilt playlist chronologically!")
        return True

    def deduplicate_playlist(self, youtube: Any, playlist_id: str) -> int:
        """Removes any duplicate occurrences of videos in the playlist, preserving the first instance."""
        items = self.get_playlist_items(youtube, playlist_id)
        seen = set()
        removed_count = 0

        for it in items:
            vid = it["video_id"]
            if vid in seen:
                try:
                    logger.info(f"Removing duplicate playlist item: {it['item_id']} (Video ID: {vid})")
                    youtube.playlistItems().delete(id=it["item_id"]).execute()
                    removed_count += 1
                except Exception as de:
                    logger.warning(f"Could not delete duplicate playlist item {it['item_id']}: {de}")
            else:
                seen.add(vid)

        logger.info(f"Playlist deduplication complete. Removed {removed_count} duplicate item(s).")
        return removed_count

    def add_video_sequentially(
        self,
        youtube: Any,
        video_id: str,
        playlist_id: str,
        episode_number: Optional[int] = None,
    ) -> bool:
        """Adds a video at the end of the playlist to preserve chronological order without duplicate."""
        try:
            # Check existing items
            items = self.get_playlist_items(youtube, playlist_id)
            for it in items:
                if it["video_id"] == video_id:
                    logger.info(f"Video {video_id} is already in playlist {playlist_id}")
                    return True

            target_pos = len(items)
            body = {
                "snippet": {
                    "playlistId": playlist_id,
                    "resourceId": {
                        "kind": "youtube#video",
                        "videoId": video_id,
                    },
                    "position": target_pos,
                }
            }
            try:
                youtube.playlistItems().insert(part="snippet", body=body).execute()
                logger.info(
                    f"Video {video_id} appended to playlist {playlist_id} at sequential position {target_pos} successfully"
                )
                return True
            except Exception as pos_err:
                err_str = str(pos_err)
                content_bytes = getattr(pos_err, "content", b"")
                content_str = content_bytes.decode("utf-8", errors="ignore") if isinstance(content_bytes, bytes) else str(content_bytes)
                details_str = str(getattr(pos_err, "error_details", ""))
                combined_err = f"{err_str} {content_str} {details_str}".lower()
                if "manualsortrequired" in combined_err or "manual" in combined_err or "position" in combined_err:
                    logger.warning(
                        f"Playlist {playlist_id} does not support manual position indexing ({pos_err}). "
                        f"Retrying playlist insertion without position property..."
                    )

                    fallback_body = {
                        "snippet": {
                            "playlistId": playlist_id,
                            "resourceId": {
                                "kind": "youtube#video",
                                "videoId": video_id,
                            },
                        }
                    }
                    youtube.playlistItems().insert(part="snippet", body=fallback_body).execute()
                    logger.info(
                        f"Video {video_id} appended to playlist {playlist_id} successfully (without position property)"
                    )
                    return True
                else:
                    raise pos_err
        except Exception as e:
            logger.warning(f"Could not add video {video_id} to playlist {playlist_id}: {e}")
            return False

    def get_local_known_short_ids(
        self,
        tracker_file: Optional[Path] = None,
        queue_file: Optional[Path] = None,
        history_file: Optional[Path] = None,
        shorts_tracker_file: Optional[Path] = None,
    ) -> List[str]:
        """Discovers video IDs of known YouTube Shorts from local tracking and publishing files."""
        tracker_p = tracker_file or Path("data/series_tracker.json")
        queue_p = queue_file or Path("data/publishing_queue.json")
        history_p = history_file or Path("data/history.json")
        shorts_p = shorts_tracker_file or Path("data/shorts_tracker.json")

        discovered_ids = []
        seen = set()

        def _add(vid: Optional[str]) -> None:
            if vid and vid not in ("N/A (Local execution)", "mock_ldoe_video") and vid not in seen:
                seen.add(vid)
                discovered_ids.append(vid)

        # 0. Scan dedicated shorts tracker
        if shorts_p.exists():
            try:
                with open(shorts_p, "r", encoding="utf-8") as f:
                    s_data = json.load(f)
                for item in s_data.get("shorts", []):
                    _add(item.get("video_id"))
            except Exception as e:
                logger.warning(f"Could not parse shorts tracker for Shorts IDs: {e}")

        # 1. Scan series tracker
        if tracker_p.exists():
            try:
                with open(tracker_p, "r", encoding="utf-8") as f:
                    t_data = json.load(f)
                for ep in t_data.get("completed_episodes", []):
                    title = str(ep.get("title", "")).lower()
                    if "#shorts" in title or "#short" in title or "shorts" in title:
                        _add(ep.get("video_id"))
            except Exception as e:
                logger.warning(f"Could not parse series tracker for Shorts IDs: {e}")

        # 2. Scan publishing queue
        if queue_p.exists():
            try:
                with open(queue_p, "r", encoding="utf-8") as f:
                    q_data = json.load(f)
                for q_item in q_data.get("queue", []):
                    # Zone companion Shorts belong exclusively to <Zone> Shorts playlists,
                    # so keep them out of the main series generic Shorts sync sweep.
                    if str(q_item.get("content_type", "")).lower() == "zone_short":
                        continue
                    title = str(q_item.get("title", "")).lower()
                    if "#shorts" in title or "#short" in title or "shorts" in title:
                        _add(q_item.get("video_id"))
            except Exception as e:
                logger.warning(f"Could not parse publishing queue for Shorts IDs: {e}")

        # 3. Scan execution history
        if history_p.exists():
            try:
                with open(history_p, "r", encoding="utf-8") as f:
                    h_data = json.load(f)
                for entry in h_data:
                    details = entry.get("details", {})
                    cs = details.get("companion_short")
                    if isinstance(cs, dict) and cs.get("video_id"):
                        _add(cs.get("video_id"))
                    out_f = str(entry.get("output_filename", "")).lower()
                    if "short" in out_f:
                        _add(entry.get("video_id"))
            except Exception as e:
                logger.warning(f"Could not parse execution history for Shorts IDs: {e}")

        logger.info(f"Discovered {len(discovered_ids)} local known Short(s): {discovered_ids}")
        return discovered_ids

    def find_channel_shorts(
        self,
        youtube: Any,
        max_results: int = 100,
        keyword_filter: Optional[str] = None,
    ) -> List[Dict[str, str]]:
        """Discovers Shorts uploaded on the authenticated YouTube channel via YouTube Data API."""
        shorts: List[Dict[str, str]] = []
        try:
            ch_resp = youtube.channels().list(mine=True, part="contentDetails").execute()
            if not ch_resp.get("items"):
                return []
            uploads_pl_id = ch_resp["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]

            req = youtube.playlistItems().list(
                playlistId=uploads_pl_id,
                part="snippet",
                maxResults=min(max_results, 50),
            )
            count = 0
            while req and count < max_results:
                resp = req.execute()
                for item in resp.get("items", []):
                    snippet = item.get("snippet", {})
                    v_id = snippet.get("resourceId", {}).get("videoId")
                    title = snippet.get("title", "")
                    desc = snippet.get("description", "")
                    combined = f"{title} {desc}".lower()
                    is_short_tag = "#shorts" in combined or "#short" in combined or "vertical short" in combined
                    matches_filter = True
                    if keyword_filter:
                        kw = keyword_filter.lower()
                        matches_filter = kw in combined or "last day on earth" in combined or "ldoe" in combined
                    if is_short_tag and matches_filter:
                        shorts.append({
                            "video_id": v_id,
                            "title": title,
                        })
                    count += 1
                    if count >= max_results:
                        break
                req = youtube.playlistItems().list_next(req, resp)
            logger.info(f"Discovered {len(shorts)} YouTube Short(s) from channel uploads.")
            return shorts
        except Exception as e:
            logger.warning(f"Could not discover Shorts from channel uploads: {e}")
            return shorts

    def sync_shorts_to_playlist(
        self,
        youtube: Any,
        shorts_playlist_title: str = "Last Day on Earth: Survival — Shorts",
        known_short_ids: Optional[List[str]] = None,
        main_playlist_id: Optional[str] = None,
        prune_from_main: bool = True,
        youtube_client: Any = None,
    ) -> Dict[str, Any]:
        """Ensures all historical and current Shorts are added to the dedicated Shorts playlist.

        Optionally removes Shorts from the main long-form gameplay playlist to keep it pure.
        """
        logger.info(f"Starting YouTube Shorts playlist synchronization for '{shorts_playlist_title}'...")

        # 1. Resolve dedicated Shorts playlist ID
        shorts_playlist_id = None
        if youtube_client and hasattr(youtube_client, "get_or_create_playlist"):
            shorts_playlist_id = youtube_client.get_or_create_playlist(
                youtube=youtube,
                title=shorts_playlist_title,
                privacy_status="public",
            )
        else:
            try:
                req = youtube.playlists().list(part="snippet", mine=True, maxResults=50)
                while req:
                    res = req.execute()
                    for item in res.get("items", []):
                        i_title = item.get("snippet", {}).get("title", "")
                        if i_title.strip().lower() == shorts_playlist_title.strip().lower():
                            shorts_playlist_id = item["id"]
                            break
                        if "short" in i_title.lower() and ("ldoe" in i_title.lower() or "last day on earth" in i_title.lower()):
                            shorts_playlist_id = item["id"]
                            break
                    if shorts_playlist_id:
                        break
                    req = youtube.playlists().list_next(req, res)

                if not shorts_playlist_id:
                    create_body = {
                        "snippet": {
                            "title": shorts_playlist_title,
                            "description": (
                                "Official YouTube Shorts for Last Day on Earth: Survival! 🧟‍♂️⚡\n\n"
                                "#Shorts #LastDayOnEarth #LDoE #SurvivalGaming #ShortsFeed"
                            ),
                            "defaultLanguage": "en",
                        },
                        "status": {"privacyStatus": "public"},
                    }
                    create_resp = youtube.playlists().insert(part="snippet,status", body=create_body).execute()
                    shorts_playlist_id = create_resp.get("id")
            except Exception as e:
                logger.error(f"Failed to find or create Shorts playlist: {e}")

        if not shorts_playlist_id:
            raise PublishingError(
                operation="sync_shorts_to_playlist",
                root_cause=f"Unable to resolve or create dedicated Shorts playlist '{shorts_playlist_title}'",
                recovery_action="Check YouTube API quota or oauth credentials.",
                file_path=shorts_playlist_title,
            )

        # 2. Get existing videos in Shorts playlist
        existing_items = self.get_playlist_items(youtube, shorts_playlist_id)
        existing_vids = {it["video_id"] for it in existing_items if it.get("video_id")}
        logger.info(f"Shorts playlist '{shorts_playlist_title}' currently has {len(existing_vids)} video(s).")

        # 3. Aggregate all candidate Short video IDs
        candidate_ids: List[str] = []
        seen = set()

        def _add_candidate(vid: Optional[str]) -> None:
            if vid and vid not in ("N/A (Local execution)", "mock_ldoe_video") and vid not in seen:
                seen.add(vid)
                candidate_ids.append(vid)

        # Local files
        local_ids = known_short_ids if known_short_ids is not None else self.get_local_known_short_ids()
        for vid in local_ids:
            _add_candidate(vid)

        # Channel uploads (filtered for LDoE)
        ch_shorts = self.find_channel_shorts(youtube, keyword_filter="ldoe")
        for s in ch_shorts:
            _add_candidate(s.get("video_id"))

        logger.info(f"Identified {len(candidate_ids)} candidate Short(s) to verify in Shorts playlist.")

        # 4. Insert missing shorts into dedicated Shorts playlist
        added_shorts: List[str] = []
        already_present: List[str] = []
        for vid in candidate_ids:
            if vid in existing_vids:
                already_present.append(vid)
            else:
                success = self.add_video_sequentially(
                    youtube=youtube,
                    video_id=vid,
                    playlist_id=shorts_playlist_id,
                )
                if success:
                    added_shorts.append(vid)
                    existing_vids.add(vid)
                    logger.info(f"Added Short {vid} to dedicated Shorts playlist '{shorts_playlist_title}'")
                else:
                    logger.warning(f"Failed adding Short {vid} to dedicated Shorts playlist")

        # 5. Prune Shorts from main long-form gameplay playlist if requested
        pruned_from_main: List[Dict[str, str]] = []
        if prune_from_main and main_playlist_id:
            try:
                main_items = self.get_playlist_items(youtube, main_playlist_id)
                for it in main_items:
                    vid = it.get("video_id")
                    title = it.get("title", "")
                    if vid in candidate_ids or "#shorts" in title.lower():
                        try:
                            youtube.playlistItems().delete(id=it["item_id"]).execute()
                            pruned_from_main.append({"video_id": vid, "title": title})
                            logger.info(
                                f"Pruned Short from main long-form playlist: '{title}' ({vid})"
                            )
                        except Exception as de:
                            logger.warning(f"Could not prune Short {vid} from main playlist: {de}")
            except Exception as pe:
                logger.warning(f"Error while auditing main playlist for Short pruning: {pe}")

        summary = {
            "shorts_playlist_id": shorts_playlist_id,
            "shorts_playlist_title": shorts_playlist_title,
            "added_shorts": added_shorts,
            "already_present": already_present,
            "pruned_from_main": pruned_from_main,
        }
        logger.info(
            f"Shorts playlist sync complete: {len(added_shorts)} added, "
            f"{len(already_present)} already present, {len(pruned_from_main)} pruned from main."
        )
        return summary

    @staticmethod
    def check_hygiene_cadence(
        ledger_path: Optional[Path] = None,
        interval_days: int = 30,
    ) -> Dict[str, Any]:
        """Checks whether the monthly channel and video hygiene audit is due."""
        p = ledger_path or Path("data/hygiene_ledger.json")
        now = datetime.now(timezone.utc)
        if not p.exists():
            return {
                "due": True,
                "days_since": None,
                "last_run_utc": None,
                "message": "Channel hygiene audit has never been recorded. Run /channel-hygiene.",
            }

        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            last_run_str = data.get("last_hygiene_run_utc")
            if not last_run_str:
                return {
                    "due": True,
                    "days_since": None,
                    "last_run_utc": None,
                    "message": "No recorded hygiene run found in ledger. Run /channel-hygiene.",
                }

            last_run_dt = datetime.fromisoformat(last_run_str.replace("Z", "+00:00"))
            elapsed_days = (now - last_run_dt).total_seconds() / 86400.0
            is_due = elapsed_days >= interval_days

            if is_due:
                msg = (
                    f"Monthly Channel Hygiene is due ({elapsed_days:.1f} days since last audit). "
                    f"Run /channel-hygiene to audit and clean videos."
                )
            else:
                remaining = interval_days - elapsed_days
                msg = (
                    f"Channel Hygiene is healthy. Next audit recommended in {remaining:.1f} day(s) "
                    f"(last run: {last_run_str})."
                )

            return {
                "due": is_due,
                "days_since": round(elapsed_days, 1),
                "last_run_utc": last_run_str,
                "message": msg,
            }
        except Exception as e:
            logger.warning(f"Could not parse hygiene ledger: {e}")
            return {
                "due": True,
                "days_since": None,
                "last_run_utc": None,
                "message": f"Error reading hygiene ledger ({e}). Run /channel-hygiene.",
            }

    @staticmethod
    def sync_ldoe_playlist_branding(
        youtube: Any,
        update_descriptions: bool = True,
        update_covers: bool = True,
        dry_run: bool = False,
        playlist_ids: Optional[List[str]] = None,
        output_dir: Path = Path("data/thumbnails/playlists"),
        use_stitch_api: bool = False,
    ) -> Dict[str, Any]:
        """Updates SEO descriptions and 1280x720 cover banners strictly for LDoE playlists."""
        from src.publisher.playlist_branding import (
            CinematicPlaylistCoverBuilder,
            LDoEPlaylistBrandingService,
        )

        service = LDoEPlaylistBrandingService(
            cover_builder=CinematicPlaylistCoverBuilder(use_stitch_api=use_stitch_api)
        )
        return service.sync_playlists(
            youtube=youtube,
            update_descriptions=update_descriptions,
            update_covers=update_covers,
            dry_run=dry_run,
            playlist_ids=playlist_ids,
            output_dir=output_dir,
        )


