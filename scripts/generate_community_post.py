#!/usr/bin/env python3
"""Generate and optionally dispatch a YouTube Community Tab poll & teaser draft."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.publisher.community_manager import CommunityEngagementManager


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate non-repetitive LDoE Community Tab poll & teaser.")
    parser.add_argument("--episode", type=int, default=None, help="Target episode number (defaults to latest)")
    parser.add_argument("--url", type=str, default=None, help="Episode YouTube URL")
    parser.add_argument("--no-save", action="store_true", help="Preview draft without writing to ledger")
    args = parser.parse_args()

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


if __name__ == "__main__":
    main()
