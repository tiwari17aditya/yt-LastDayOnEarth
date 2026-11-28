"""Executes the user-approved YouTube channel and video hygiene plan.

Actions:
1. Delete unlisted 21s broken test fragment (zoHHxmqi5BA).
2. Retitle truncated 27s video (q0KYC82ziik) to '#Shorts' and assign to Shorts playlist.
3. Retitle orphan 35-minute Ep 8 duplicate (74QftMT7nDU) to 'Home Base Masterclass | LDoE Bonus'.
4. Delete 4 legacy 2019 PUBG Mobile streams (_qMkSbXr984, PZr3ncHDSNY, ftee2Pb1Fiw, Ue-chzIhFco).
5. Synchronize all current and historical Shorts into the dedicated Shorts playlist and prune from main.
"""

import sys
import json
from pathlib import Path

# Add project root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from googleapiclient.discovery import build
from src.config import get_settings
from src.logging_config import get_logger
from src.google_auth import get_google_credentials
from src.publisher.youtube_client import YouTubeClient
from src.publisher.playlist_manager import PlaylistManager

logger = get_logger(component="HygieneCleanup")


def execute_hygiene_cleanup(dry_run: bool = False):
    print("=" * 70)
    print(f"STARTING YOUTUBE HYGIENE CLEANUP (Dry-Run: {dry_run})")
    print("=" * 70)

    creds = get_google_credentials()
    if not creds:
        logger.error("Authentication failed. No valid Google OAuth credentials.")
        return False

    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    settings = get_settings()
    yt_client = YouTubeClient(
        token_file=getattr(settings.youtube, "token_file", "config/token.json"),
        client_secrets_file=getattr(settings.youtube, "client_secrets_file", "config/client_secrets.json"),
        playlist_title=settings.youtube.series_title,
    )
    pl_mgr = PlaylistManager(series_playlist_title=settings.youtube.series_title)

    # -------------------------------------------------------------
    # Action 1: Delete broken 21-second test fragment (zoHHxmqi5BA)
    # -------------------------------------------------------------
    vid_fragment = "zoHHxmqi5BA"
    print(f"\n[Action 1] Deleting broken 21s test fragment: {vid_fragment}")
    if not dry_run:
        try:
            youtube.videos().delete(id=vid_fragment).execute()
            print(f"  -> Successfully deleted {vid_fragment} from YouTube.")
        except Exception as e:
            print(f"  -> Could not delete {vid_fragment} ({e}). It may already be removed.")
    else:
        print(f"  -> [DRY-RUN] Would call videos().delete(id='{vid_fragment}')")

    # -------------------------------------------------------------
    # Action 2: Convert truncated 27s video (q0KYC82ziik) to Short
    # -------------------------------------------------------------
    vid_short_154 = "q0KYC82ziik"
    print(f"\n[Action 2] Converting 27s Ep 154 to Short: {vid_short_154}")
    if not dry_run:
        try:
            v_resp = youtube.videos().list(id=vid_short_154, part="snippet").execute()
            if v_resp.get("items"):
                snip = v_resp["items"][0]["snippet"]
                snip["title"] = "Wasteland Survival Sprint | LDoE #Shorts"
                if "#Shorts" not in snip.get("description", ""):
                    snip["description"] = f"Tactical sprint and survival mobility tips! #Shorts #LDoE #LastDayOnEarth\n\n{snip.get('description', '')}"
                if "Shorts" not in snip.get("tags", []):
                    snip["tags"] = (snip.get("tags") or []) + ["Shorts", "LDoE Shorts"]
                
                youtube.videos().update(
                    part="snippet",
                    body={
                        "id": vid_short_154,
                        "snippet": snip,
                    }
                ).execute()
                print(f"  -> Successfully updated title and tags for {vid_short_154}.")
            else:
                print(f"  -> Video {vid_short_154} not found on channel.")
        except Exception as e:
            print(f"  -> Failed updating {vid_short_154}: {e}")
    else:
        print(f"  -> [DRY-RUN] Would retitle '{vid_short_154}' to 'Wasteland Survival Sprint | LDoE #Shorts'")

    # -------------------------------------------------------------
    # Action 3: Retitle duplicate 35m Ep 8 (74QftMT7nDU) to Bonus Masterclass
    # -------------------------------------------------------------
    vid_dup_8 = "74QftMT7nDU"
    print(f"\n[Action 3] Retitling duplicate Ep 8 to Bonus Masterclass: {vid_dup_8}")
    if not dry_run:
        try:
            v_resp = youtube.videos().list(id=vid_dup_8, part="snippet").execute()
            if v_resp.get("items"):
                snip = v_resp["items"][0]["snippet"]
                snip["title"] = "Home Base Masterclass: 35-Min Workshop Operations! | LDoE Bonus"
                youtube.videos().update(
                    part="snippet",
                    body={
                        "id": vid_dup_8,
                        "snippet": snip,
                    }
                ).execute()
                print(f"  -> Successfully retitled {vid_dup_8} to Bonus Masterclass.")
            else:
                print(f"  -> Video {vid_dup_8} not found on channel.")
        except Exception as e:
            print(f"  -> Failed retitling {vid_dup_8}: {e}")
    else:
        print(f"  -> [DRY-RUN] Would retitle '{vid_dup_8}' to 'Home Base Masterclass: 35-Min Workshop Operations! | LDoE Bonus'")

    # -------------------------------------------------------------
    # Action 4: Delete 4 legacy 2019 PUBG Mobile streams
    # -------------------------------------------------------------
    pubg_vids = ["_qMkSbXr984", "PZr3ncHDSNY", "ftee2Pb1Fiw", "Ue-chzIhFco"]
    print(f"\n[Action 4] Deleting {len(pubg_vids)} legacy 2019 PUBG streams: {pubg_vids}")
    for p_id in pubg_vids:
        if not dry_run:
            try:
                youtube.videos().delete(id=p_id).execute()
                print(f"  -> Successfully deleted legacy stream {p_id}.")
            except Exception as e:
                print(f"  -> Could not delete {p_id} ({e}).")
        else:
            print(f"  -> [DRY-RUN] Would delete legacy PUBG stream: {p_id}")

    # -------------------------------------------------------------
    # Action 5: Synchronize Dedicated Shorts Playlist & Prune from Main
    # -------------------------------------------------------------
    print("\n[Action 5] Synchronizing dedicated Shorts playlist and pruning from main series...")
    main_pl_id = yt_client.get_or_create_playlist(
        youtube=youtube,
        title=settings.youtube.series_title,
    )
    shorts_pl_title = getattr(settings.shorts, "playlist_title", "Last Day on Earth: Survival — Shorts")
    
    # Known short IDs to sync
    explicit_shorts = ["9zkGll3rG1M", "WcNqModXavA", "-sOrpIqCdtI", "q0KYC82ziik"]

    if not dry_run:
        res = pl_mgr.sync_shorts_to_playlist(
            youtube=youtube,
            shorts_playlist_title=shorts_pl_title,
            known_short_ids=explicit_shorts,
            main_playlist_id=main_pl_id,
            prune_from_main=True,
            youtube_client=yt_client,
        )
        print(f"  -> Shorts Playlist: '{res['shorts_playlist_title']}' ({res['shorts_playlist_id']})")
        print(f"  -> Added Shorts: {len(res['added_shorts'])} {res['added_shorts']}")
        print(f"  -> Already Present: {len(res['already_present'])}")
        print(f"  -> Pruned from Main Series: {len(res['pruned_from_main'])} {res['pruned_from_main']}")
    else:
        print(f"  -> [DRY-RUN] Would sync {explicit_shorts} into '{shorts_pl_title}' and prune from main '{main_pl_id}'")

    print("\n" + "=" * 70)
    print("HYGIENE CLEANUP RUN FINISHED")
    print("=" * 70)
    return True


if __name__ == "__main__":
    is_dry = "--dry-run" in sys.argv
    execute_hygiene_cleanup(dry_run=is_dry)
