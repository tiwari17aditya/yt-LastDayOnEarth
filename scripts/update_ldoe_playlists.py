"""CLI utility to audit, generate covers, and update Last Day on Earth YouTube playlists.

Strictly operates ONLY on playlists matching *Last Day on Earth* (`is_ldoe_playlist`).
Unrelated playlists on the channel are ignored cleanly.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv
from googleapiclient.discovery import build

from src.google_auth import get_google_credentials
from src.logging_config import get_logger
from src.publisher.playlist_manager import PlaylistManager

logger = get_logger(component="UpdateLDoEPlaylistsCLI")


def main(argv: Optional[List[str]] = None) -> int:
    load_dotenv()

    parser = argparse.ArgumentParser(
        description="Update descriptions and 1280x720 cover banners ONLY for Last Day on Earth YouTube playlists."
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Generate cover previews locally and print planned metadata updates without calling YouTube mutations (default).",
    )
    mode_group.add_argument(
        "--apply",
        action="store_true",
        help="Apply live YouTube updates (descriptions + cover images) to matching LDoE playlists.",
    )
    parser.add_argument(
        "--descriptions-only",
        action="store_true",
        help="Update only playlist descriptions/metadata (skip cover generation and upload).",
    )
    parser.add_argument(
        "--covers-only",
        action="store_true",
        help="Generate and upload only playlist cover banners (skip description updates).",
    )
    parser.add_argument(
        "--playlist-id",
        action="append",
        dest="playlist_ids",
        help="Optional specific LDoE playlist ID(s) to target. Rejected if not an LDoE playlist.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/thumbnails/playlists"),
        help="Directory where generated 1280x720 cover JPEGs are saved.",
    )
    parser.add_argument(
        "--use-stitch-api",
        action="store_true",
        help="Use live Google Stitch MCP API if STITCH_ENABLED=true before falling back to local templates.",
    )

    args = parser.parse_args(argv)
    if args.descriptions_only and args.covers_only:
        parser.error("Cannot combine --descriptions-only and --covers-only.")

    dry_run = not args.apply
    creds = get_google_credentials()
    if not creds:
        print("[ERROR] Failed to resolve Google API credentials (.env GCP_REFRESH_TOKEN or config/token.json).")
        return 1

    youtube = build("youtube", "v3", credentials=creds)
    summary = PlaylistManager.sync_ldoe_playlist_branding(
        youtube=youtube,
        update_descriptions=not args.covers_only,
        update_covers=not args.descriptions_only,
        dry_run=dry_run,
        playlist_ids=args.playlist_ids,
        output_dir=args.output_dir,
        use_stitch_api=args.use_stitch_api,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
