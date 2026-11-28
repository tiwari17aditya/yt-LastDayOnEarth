"""Deep dive quality and hygiene analysis specifically for all Last Day on Earth videos

across channel uploads, series tracker, publishing queue, and execution history.
"""

import sys
import json
import re
from pathlib import Path
from collections import defaultdict, Counter

def analyze_ldoe_videos():
    # 1. Load channel video audit
    with open("data/channel_video_audit.json", "r", encoding="utf-8") as f:
        channel_videos = json.load(f)

    # Filter for LDoE videos
    ldoe_channel_videos = []
    for v in channel_videos:
        title = v.get("title", "")
        desc = v.get("description", "")
        combined = f"{title} {desc}".lower()
        if "last day on earth" in combined or "ldoe" in combined:
            ldoe_channel_videos.append(v)

    print(f"Total LDoE videos found on YouTube channel: {len(ldoe_channel_videos)}")

    # 2. Load series tracker
    with open("data/series_tracker.json", "r", encoding="utf-8") as f:
        st = json.load(f)
    st_episodes = st.get("completed_episodes", [])
    print(f"Total episodes in series_tracker.json: {len(st_episodes)}")

    # 3. Load history
    with open("data/history.json", "r", encoding="utf-8") as f:
        history = json.load(f)
    print(f"Total history entries: {len(history)}")

    # Map video_id to history entry
    hist_by_vid = {}
    for h in history:
        vid = h.get("video_id") or h.get("details", {}).get("video_id")
        if vid:
            hist_by_vid[vid] = h
        cs = h.get("details", {}).get("companion_short")
        cs_vid = cs.get("video_id") if isinstance(cs, dict) else None
        if cs_vid:
            hist_by_vid[cs_vid] = h

    # Check LDoE channel videos for specific hygiene categories:
    # A. Abnormally Short Videos (< 60s for full episode, or < 15s for shorts)
    # B. Videos with Missing Custom Thumbnails
    # C. Duplicate or Repetitive Titles / Content
    # D. Zero-view or Dead Engagement Videos
    # E. Privacy or Unlisted / Private Videos
    # F. Historical Audio/Visual Issues from History Log (e.g. before mute_raw_audio, ad excision, etc.)

    audit_findings = {
        "abnormally_short": [],
        "missing_thumbnails": [],
        "repetitive_titles": defaultdict(list),
        "zero_views": [],
        "shorts_in_longform": [],
        "sd_resolution": [],
        "audio_leak_candidates": [], # Earliest episodes before mute_raw_audio and commentary
        "unlisted_or_private": [],
    }

    # Regex for episode number
    def parse_ep(t):
        m = re.search(r"#(\d+)", t)
        return int(m.group(1)) if m else None

    # Parse ISO duration (e.g. PT4M15S -> seconds)
    def parse_iso_dur(dur_str):
        m = re.match(r"PT(?:(\d+)M)?(?:(\d+)S)?", dur_str)
        if m:
            mins = int(m.group(1) or 0)
            secs = int(m.group(2) or 0)
            return mins * 60 + secs
        return 0

    for v in ldoe_channel_videos:
        vid = v["video_id"]
        title = v["title"]
        dur_secs = parse_iso_dur(v.get("duration_iso", ""))
        views = v["view_count"]
        privacy = v["privacy_status"]
        ep_num = parse_ep(title)
        is_short = "#shorts" in title.lower() or dur_secs < 60

        # Check SD
        if v.get("definition") == "sd":
            audit_findings["sd_resolution"].append(v)

        # Check privacy
        if privacy in ("private", "unlisted"):
            audit_findings["unlisted_or_private"].append(v)

        # Check abnormally short longform videos
        if not is_short and dur_secs < 90 and dur_secs > 0:
            audit_findings["abnormally_short"].append({
                "video_id": vid,
                "title": title,
                "duration_seconds": dur_secs,
                "views": views,
                "privacy": privacy,
            })
        elif is_short and "#shorts" not in title.lower():
            audit_findings["shorts_in_longform"].append({
                "video_id": vid,
                "title": title,
                "duration_seconds": dur_secs,
                "views": views,
            })

        # Check zero views
        if views == 0 and privacy == "public":
            audit_findings["zero_views"].append({
                "video_id": vid,
                "title": title,
                "published_at": v["published_at"],
            })

        # Group titles for repetition
        norm_title = re.sub(r"#\d+", "#X", title).strip()
        audit_findings["repetitive_titles"][norm_title].append(v)

        # Check early episodes (Ep 1 - 25) for raw audio / mic noise / early crude pipeline
        if ep_num and ep_num <= 20:
            hist_entry = hist_by_vid.get(vid)
            audit_findings["audio_leak_candidates"].append({
                "episode": ep_num,
                "video_id": vid,
                "title": title,
                "views": views,
                "duration": dur_secs,
                "has_history": hist_entry is not None,
            })

    print("\n" + "=" * 70)
    print("AUDIT FINDINGS SUMMARY FOR LAST DAY ON EARTH")
    print("=" * 70)

    print(f"\n1. Abnormally Short Long-Form Videos (<90s): {len(audit_findings['abnormally_short'])}")
    for x in audit_findings["abnormally_short"]:
        print(f"   - Ep/Title: {x['title']} | ID: {x['video_id']} | Dur: {x['duration_seconds']}s | Views: {x['views']} | Privacy: {x['privacy']}")

    print(f"\n2. Vertical/Short Videos Missing #Shorts Tag (under 60s): {len(audit_findings['shorts_in_longform'])}")
    for x in audit_findings["shorts_in_longform"]:
        print(f"   - Title: {x['title']} | ID: {x['video_id']} | Dur: {x['duration_seconds']}s | Views: {x['views']}")

    print(f"\n3. Public Videos with 0 Views: {len(audit_findings['zero_views'])}")
    for x in audit_findings["zero_views"][:10]:
        print(f"   - Title: {x['title']} | ID: {x['video_id']} | Published: {x['published_at']}")

    print(f"\n4. Unlisted or Private Videos: {len(audit_findings['unlisted_or_private'])}")
    for x in audit_findings["unlisted_or_private"]:
        print(f"   - Title: {x['title']} | ID: {x['video_id']} | Privacy: {x['privacy_status']} | Views: {x['view_count']}")

    print(f"\n5. Repetitive Title Templates (uploaded 3+ times):")
    for tmpl, v_list in audit_findings["repetitive_titles"].items():
        if len(v_list) >= 3:
            print(f"   - Template: '{tmpl}' (Used {len(v_list)} times)")
            for item in v_list[:3]:
                print(f"     -> {item['title']} ({item['video_id']})")

    print(f"\n6. Early Franchise Episodes (Ep 1 - 20) Audio/Visual Quality Profile:")
    for x in audit_findings["audio_leak_candidates"]:
        print(f"   - Ep #{x['episode']} | ID: {x['video_id']} | Views: {x['views']} | Dur: {x['duration']}s | Title: {x['title']}")

    # Save detailed audit report JSON
    with open("data/ldoe_hygiene_audit_report.json", "w", encoding="utf-8") as f:
        json.dump(audit_findings, f, indent=2)
    print("\nSaved detailed findings to data/ldoe_hygiene_audit_report.json")

    # Inspect specific anomalous targets
    target_ids = {"zoHHxmqi5BA", "q0KYC82ziik", "74QftMT7nDU", "Wf50vxO0NHs", "8xxktvZUF2k"}
    print("\n" + "=" * 70)
    print("DEEP DIVE ON SUSPICIOUS / DEFECTIVE TARGET VIDEOS")
    print("=" * 70)
    for h in history:
        vid = h.get("video_id")
        if vid in target_ids:
            d = h.get("details", {})
            print(f"Video ID: {vid} | Job: {h.get('job_id')} | File: {h.get('input_filename')}")
            print(f"  Duration: {d.get('duration_seconds')}s | Status: {h.get('status')}")
            print(f"  Ads: {d.get('ads_removed_count')} | BGM: {d.get('soundtrack_tracks') or d.get('music_track')}")
            print(f"  Subtitles Burned: {d.get('subtitles_burned')} | Privacy Redacted: {d.get('privacy_redacted')}")


if __name__ == "__main__":
    analyze_ldoe_videos()
