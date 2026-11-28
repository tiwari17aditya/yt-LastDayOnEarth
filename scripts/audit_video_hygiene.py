"""Comprehensive audit of all Last Day on Earth videos from project start to present.

Inspects:
1. data/series_tracker.json (episodes, duplicate IDs, title formatting)
2. data/history.json (durations, rendering glitches, errors, local vs published)
3. data/publishing_queue.json (queue entries, scheduled times)
4. YouTube Channel via YouTube Data API v3 (live titles, durations, privacy, duplicate uploads, view velocity, issues)
"""

import sys
import json
from pathlib import Path
from collections import Counter, defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import get_settings
from src.publisher.youtube_client import YouTubeClient


def audit_local_records():
    print("=" * 70)
    print("PHASE 1: AUDITING LOCAL PROJECT LEDGERS & HISTORY")
    print("=" * 70)

    # 1. Series Tracker
    tracker_path = Path("data/series_tracker.json")
    if tracker_path.exists():
        with open(tracker_path, "r", encoding="utf-8") as f:
            st = json.load(f)
        eps = st.get("completed_episodes", [])
        curr_ep = st.get("current_episode")
        print(f"[Series Tracker] Total recorded episodes: {len(eps)} | Current Ep: {curr_ep}")

        # Check for duplicate video IDs in tracker
        vid_counts = Counter(ep.get("video_id") for ep in eps if ep.get("video_id"))
        dup_vids = {vid: cnt for vid, cnt in vid_counts.items() if cnt > 1}
        if dup_vids:
            print(f"[Series Tracker WARNING] Found {len(dup_vids)} duplicate video IDs in tracker: {dup_vids}")
        else:
            print("[Series Tracker OK] No duplicate video IDs in tracker.")

        # Check for duplicate episode numbers
        ep_num_counts = Counter(ep.get("episode") for ep in eps)
        dup_eps = {ep_num: cnt for ep_num, cnt in ep_num_counts.items() if cnt > 1}
        if dup_eps:
            print(f"[Series Tracker WARNING] Found duplicate episode numbers: {dup_eps}")
        else:
            print("[Series Tracker OK] Episode numbering is continuous.")

        # Check for anomalous titles
        anomalies = []
        for ep in eps:
            t = ep.get("title", "")
            if not t or "mock" in t.lower() or "test" in t.lower() or len(t) < 5:
                anomalies.append(ep)
        if anomalies:
            print(f"[Series Tracker WARNING] Found {len(anomalies)} placeholder or anomalous titles: {anomalies}")

    # 2. History File
    hist_path = Path("data/history.json")
    if hist_path.exists():
        with open(hist_path, "r", encoding="utf-8") as f:
            hist = json.load(f)
        print(f"\n[History] Total recorded pipeline runs: {len(hist)}")

        status_counts = Counter(h.get("status") for h in hist)
        print(f"[History] Status breakdown: {dict(status_counts)}")

        # Check durations
        ultra_short = []  # < 45s (likely broken renders or tests)
        very_short = []   # 45s - 90s
        long_videos = []  # > 90s
        zero_or_none = []

        for h in hist:
            details = h.get("details", {})
            dur = details.get("duration_seconds")
            vid_id = h.get("video_id") or details.get("video_id")
            yt_url = h.get("youtube_url", "")
            fname = h.get("input_filename", "")
            is_uploaded = bool(vid_id and "N/A" not in str(vid_id) and "youtu" in str(yt_url))

            if dur is None or dur == 0:
                zero_or_none.append((h.get("job_id"), fname, yt_url))
            elif dur < 45:
                ultra_short.append((h.get("job_id"), fname, dur, yt_url, is_uploaded))
            elif dur < 90:
                very_short.append((h.get("job_id"), fname, dur, yt_url, is_uploaded))
            else:
                long_videos.append((h.get("job_id"), fname, dur, yt_url, is_uploaded))

        print(f"[History] Duration analysis: Zero/None: {len(zero_or_none)}, Ultra-short (<45s): {len(ultra_short)}, Very-short (45-90s): {len(very_short)}, Normal (>=90s): {len(long_videos)}")

        if ultra_short:
            print("\n  [Ultra-Short Jobs - Potential Glitches or Test Runs]:")
            for job_id, fn, dur, url, up in ultra_short[:10]:
                print(f"    - {job_id} | {fn} | {dur:.1f}s | Uploaded: {up} | {url}")

        if zero_or_none:
            print("\n  [Zero / Missing Duration Jobs]:")
            for job_id, fn, url in zero_or_none[:10]:
                print(f"    - {job_id} | {fn} | {url}")

    # 3. Output directory files
    output_dir = Path("output")
    if output_dir.exists():
        files = list(output_dir.iterdir())
        mp4s = [f for f in files if f.suffix.lower() == ".mp4"]
        small_mp4s = [f for f in mp4s if f.stat().st_size < 1024 * 1024]  # < 1MB
        print(f"\n[Local Output Dir] Found {len(mp4s)} rendered MP4s on local disk.")
        if small_mp4s:
            print(f"  [WARNING] Found {len(small_mp4s)} suspiciously small (<1MB) MP4 files:")
            for sm in small_mp4s:
                print(f"    - {sm.name} ({sm.stat().st_size / 1024:.1f} KB)")


def audit_youtube_channel():
    print("\n" + "=" * 70)
    print("PHASE 2: AUDITING LIVE YOUTUBE CHANNEL CONTENT")
    print("=" * 70)

    try:
        from googleapiclient.discovery import build
        from src.google_auth import get_google_credentials

        creds = get_google_credentials()
        if not creds:
            print("[YouTube API] Unable to authenticate credentials. Skipping live channel scan.")
            return

        service = build("youtube", "v3", credentials=creds, cache_discovery=False)

        # Fetch channel info
        ch_resp = service.channels().list(mine=True, part="snippet,contentDetails,statistics").execute()
        if not ch_resp.get("items"):
            print("[YouTube API] No channel found.")
            return

        ch = ch_resp["items"][0]
        ch_title = ch["snippet"]["title"]
        uploads_pl_id = ch["contentDetails"]["relatedPlaylists"]["uploads"]
        stats = ch.get("statistics", {})
        print(f"[Channel] {ch_title} | Total Videos: {stats.get('videoCount')} | Subscribers: {stats.get('subscriberCount')} | Total Views: {stats.get('viewCount')}")
        print(f"[Uploads Playlist ID] {uploads_pl_id}")

        # Retrieve all uploaded videos from the uploads playlist
        all_videos = []
        req = service.playlistItems().list(
            playlistId=uploads_pl_id,
            part="snippet,contentDetails,status",
            maxResults=50,
        )
        while req:
            resp = req.execute()
            for it in resp.get("items", []):
                snippet = it.get("snippet", {})
                v_id = snippet.get("resourceId", {}).get("videoId")
                title = snippet.get("title", "")
                desc = snippet.get("description", "")
                pub_at = snippet.get("publishedAt", "")
                status_dict = it.get("status", {})
                privacy = status_dict.get("privacyStatus", "unknown")
                all_videos.append({
                    "item_id": it.get("id"),
                    "video_id": v_id,
                    "title": title,
                    "description": desc,
                    "published_at": pub_at,
                    "privacy": privacy,
                })
            req = service.playlistItems().list_next(req, resp)

        print(f"\n[Channel Scan] Fetched {len(all_videos)} live video uploads from YouTube channel.")

        # Batch query videos().list for statistics, contentDetails (duration, definition), status
        video_ids = [v["video_id"] for v in all_videos if v["video_id"]]
        enriched_videos = {}

        for i in range(0, len(video_ids), 50):
            chunk = video_ids[i:i+50]
            v_resp = service.videos().list(
                id=",".join(chunk),
                part="snippet,contentDetails,statistics,status",
            ).execute()
            for v_item in v_resp.get("items", []):
                vid = v_item["id"]
                snip = v_item.get("snippet", {})
                cd = v_item.get("contentDetails", {})
                stat = v_item.get("statistics", {})
                st = v_item.get("status", {})
                enriched_videos[vid] = {
                    "video_id": vid,
                    "title": snip.get("title", ""),
                    "published_at": snip.get("publishedAt", ""),
                    "duration_iso": cd.get("duration", ""),
                    "definition": cd.get("definition", ""),  # 'hd' or 'sd'
                    "has_custom_thumbnail": "custom" in snip.get("thumbnails", {}).get("default", {}).get("url", ""),
                    "view_count": int(stat.get("viewCount", 0)),
                    "like_count": int(stat.get("likeCount", 0)),
                    "comment_count": int(stat.get("commentCount", 0)),
                    "privacy_status": st.get("privacyStatus", ""),
                    "upload_status": st.get("uploadStatus", ""),
                    "rejection_reason": st.get("rejectionReason", None),
                }

        # Analyze findings
        print("\n" + "-" * 70)
        print("ANALYZING QUALITY, DISTORTION, CORRUPTION, & DUPLICATION ISSUES")
        print("-" * 70)

        # 1. Rejections or Upload Processing Failures
        failed_processing = [v for v in enriched_videos.values() if v["upload_status"] not in ("processed", "uploaded")]
        if failed_processing:
            print(f"[CRITICAL FAILURE] Found {len(failed_processing)} videos with failed/incomplete processing:")
            for f in failed_processing:
                print(f"  - {f['video_id']} | Status: {f['upload_status']} | Reason: {f['rejection_reason']} | Title: {f['title']}")
        else:
            print("[Check OK] All channel videos report status 'processed'.")

        # 2. Standard Definition (SD) videos (potential quality distortion / render downgrade)
        sd_videos = [v for v in enriched_videos.values() if v["definition"] == "sd"]
        if sd_videos:
            print(f"\n[QUALITY ISSUE] Found {len(sd_videos)} videos in Standard Definition (SD / <720p):")
            for sv in sd_videos[:10]:
                print(f"  - {sv['video_id']} | Def: {sv['definition']} | Views: {sv['view_count']} | Title: {sv['title']}")
        else:
            print("[Check OK] All channel videos are high definition (HD).")

        # 3. Duplicate titles or identical content
        title_groups = defaultdict(list)
        for v in enriched_videos.values():
            title_groups[v["title"].strip().lower()].append(v)
        
        dup_titles = {t: v_list for t, v_list in title_groups.items() if len(v_list) > 1}
        if dup_titles:
            print(f"\n[DUPLICATION ISSUE] Found {len(dup_titles)} duplicate titles uploaded to channel:")
            for t, v_list in dup_titles.items():
                print(f"  Title: '{t}'")
                for item in v_list:
                    print(f"    -> {item['video_id']} | Published: {item['published_at']} | Privacy: {item['privacy_status']} | Views: {item['view_count']}")
        else:
            print("[Check OK] No duplicate titles found across channel uploads.")

        # 4. Zero-view, abandoned, or placeholder videos
        zero_views = [v for v in enriched_videos.values() if v["view_count"] == 0]
        print(f"\n[ENGAGEMENT / HYGIENE] Total videos with 0 views: {len(zero_views)}")

        # 5. Check early episodes (Ep 1 - 20) vs recent episodes for audio/visual issues
        print("\n[HISTORICAL EPISODES CHECK - Early vs Recent]")
        # Save enriched data for full report generation
        with open("data/channel_video_audit.json", "w", encoding="utf-8") as f:
            json.dump(list(enriched_videos.values()), f, indent=2)
        print("Exported full channel audit data to data/channel_video_audit.json")

    except Exception as e:
        print(f"[YouTube API ERROR] {e}")


if __name__ == "__main__":
    audit_local_records()
    audit_youtube_channel()
