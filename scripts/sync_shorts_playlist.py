"""Dedicated CLI utility to synchronize all current, historical, and future Shorts

into the dedicated YouTube Shorts playlist ('Last Day on Earth: Survival — Shorts' / 'LDoE Shorts').
Optionally removes Shorts from the main long-form playlist so the main series remains pure.
"""

import sys
import argparse
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import get_settings
from src.logging_config import get_logger
from src.publisher.youtube_client import YouTubeClient
from src.publisher.playlist_manager import PlaylistManager

logger = get_logger(component="ShortsPlaylistSync")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Sync current and historical YouTube Shorts into dedicated Shorts playlist."
    )
    parser.add_argument(
        "--playlist-title",
        type=str,
        default=None,
        help="Custom title for dedicated Shorts playlist (default: from settings or 'Last Day on Earth: Survival — Shorts')",
    )
    parser.add_argument(
        "--keep-in-main",
        action="store_true",
        help="Preserve Shorts in the main gameplay series playlist (by default, Shorts are pruned from the main playlist)",
    )
    parser.add_argument(
        "--known-id",
        action="append",
        dest="known_ids",
        default=[],
        help="Explicit Short video ID to include (can specify multiple)",
    )

    args = parser.parse_args()

    settings = get_settings()
    shorts_title = args.playlist_title or getattr(
        settings.shorts, "playlist_title", "Last Day on Earth: Survival — Shorts"
    )

    logger.info("=" * 65)
    logger.info("Starting Dedicated YouTube Shorts Playlist Synchronization")
    logger.info(f"Target Shorts Playlist: '{shorts_title}'")
    logger.info(f"Prune from Main Long-form Series: {not args.keep_in_main}")
    logger.info("=" * 65)

    try:
        yt_client = YouTubeClient(
            credentials_file=settings.youtube.credentials_file,
            client_secrets_file=settings.youtube.client_secrets_file,
            playlist_title=settings.youtube.series_title,
        )
        service = yt_client.get_authenticated_service()
        if not service:
            logger.error("Failed to authenticate with YouTube API. Check OAuth credentials.")
            return 1

        pl_mgr = PlaylistManager(series_playlist_title=settings.youtube.series_title)

        # Retrieve main playlist ID if pruning is enabled
        main_pl_id = None
        if not args.keep_in_main:
            main_pl_id = yt_client.get_or_create_playlist(
                youtube=service,
                title=settings.youtube.series_title,
            )

        known_shorts = args.known_ids if args.known_ids else None
        res = pl_mgr.sync_shorts_to_playlist(
            youtube=service,
            shorts_playlist_title=shorts_title,
            known_short_ids=known_shorts,
            main_playlist_id=main_pl_id,
            prune_from_main=not args.keep_in_main,
            youtube_client=yt_client,
        )

        logger.info("=" * 65)
        logger.info("Shorts Playlist Synchronization Results:")
        logger.info(f"  Playlist ID: {res['shorts_playlist_id']}")
        logger.info(f"  Playlist Title: {res['shorts_playlist_title']}")
        logger.info(f"  Added Shorts: {len(res['added_shorts'])} {res['added_shorts']}")
        logger.info(f"  Already Present: {len(res['already_present'])} {res['already_present']}")
        logger.info(f"  Pruned from Main: {len(res['pruned_from_main'])} {res['pruned_from_main']}")
        logger.info("=" * 65)

        return 0

    except Exception as e:
        logger.critical(f"Shorts playlist sync failed: {e}", exc_info=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
