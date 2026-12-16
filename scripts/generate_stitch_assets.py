"""CLI utility to generate YouTube design assets via Google Stitch MCP (with Pillow fallback)."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import get_settings  # noqa: E402
from src.design.stitch_client import DesignAssetType, DesignSpec, StitchDesignClient  # noqa: E402


ASSET_MAP = {
    "intro": DesignAssetType.INTRO_CARD,
    "profile": DesignAssetType.GAMING_PROFILE,
    "thumbnail": DesignAssetType.THUMBNAIL,
    "playlist_cover": DesignAssetType.PLAYLIST_COVER,
    "endscreen": DesignAssetType.ENDSCREEN_SLATE,
}


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate LDoE visual assets via Google Stitch")
    ap.add_argument(
        "--asset",
        choices=[*ASSET_MAP.keys(), "all"],
        default="all",
        help="Target design asset type (default: all)",
    )
    ap.add_argument("--episode", type=int, default=165, help="Episode number for intro/thumbnail designs")
    ap.add_argument("--title", type=str, default="Bunker Alfa Raid & Base Upgrade", help="Asset title/hook")
    ap.add_argument("--output-dir", type=str, default=None, help="Output directory (defaults to STITCH_OUTPUT_DIR)")
    ap.add_argument("--dry-run", action="store_true", help="Print generated Stitch prompts without network calls")
    args = ap.parse_args()

    settings = get_settings()
    stitch_cfg = settings.stitch
    proc_cfg = settings.processing
    out_dir = Path(args.output_dir) if args.output_dir else stitch_cfg.output_dir

    client = StitchDesignClient(
        api_key=stitch_cfg.api_key,
        enabled=stitch_cfg.enabled,
        project_id=stitch_cfg.project_id,
        model_id=stitch_cfg.model_id,
        endpoint=stitch_cfg.endpoint,
        timeout_sec=stitch_cfg.timeout_sec,
    )

    targets = list(ASSET_MAP.values()) if args.asset == "all" else [ASSET_MAP[args.asset]]
    expose = getattr(proc_cfg, "expose_player_profile", False)
    results = []

    for asset_type in targets:
        spec = DesignSpec(
            asset_type=asset_type,
            title=args.title if asset_type != DesignAssetType.PLAYLIST_COVER else settings.youtube.series_title,
            subtitle="Official Survival Walkthroughs" if asset_type == DesignAssetType.PLAYLIST_COVER else "",
            episode_number=args.episode,
            player_name=proc_cfg.ldoe_player_name if expose else "Survivor",
            player_id=proc_cfg.ldoe_player_id if expose else "CLASSIFIED",
            clan_name=proc_cfg.ldoe_clan_name if expose else "Wasteland Unit",
            expose_player_profile=expose,
        )
        if args.dry_run:
            results.append({"asset_type": asset_type.value, "prompt": client.build_prompt(spec)})
        else:
            generated = client.generate_design(spec, output_dir=out_dir, allow_local_fallback=True)
            results.append(
                {
                    "asset_type": asset_type.value,
                    "source": generated.source if generated else "none",
                    "image_path": str(generated.image_path) if generated else None,
                    "html_path": str(generated.html_path) if (generated and generated.html_path) else None,
                }
            )

    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
