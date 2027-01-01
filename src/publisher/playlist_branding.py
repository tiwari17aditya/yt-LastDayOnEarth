"""Modular LDoE YouTube playlist branding, cover generation, and metadata synchronization.

Strictly targets playlists belonging to *Last Day on Earth: Survival* (LDoE) so that
unrelated channel franchises (e.g., Daily Current Affairs, Vedas, Wrestling Revolution)
are never inspected for mutation or modified.
"""

import os
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from googleapiclient.http import MediaFileUpload
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from src.exceptions import PublishingError
from src.logging_config import get_logger
from src.processor.cinematic_branding import (
    _load_font,
    draw_distressed_last_day_logo,
    draw_paint_splatter_badge,
)

logger = get_logger(component="PlaylistBranding")

# YouTube Data API v3 `playlistImages` requires strict 1:1 (square) artwork (width/height read-only).
DEFAULT_COVER_SIZE: Tuple[int, int] = (1080, 1080)

# Strictly rejected non-LDoE topic tokens (belt-and-suspenders isolation)
_NON_LDOE_BLOCKLIST: Tuple[str, ...] = (
    "current affairs",
    "brain teaser",
    "wrestling",
    "atharvaveda",
    "yajurveda",
    "samaveda",
    "rigveda",
    "vedas",
    "mahabharat",
    "ssc cgl",
    "tech stack",
    "financial",
    "logical puzzle",
)

# Zone-specific highlights used in SEO descriptions and cover subtitles
_ZONE_PROFILE_MAP: Dict[str, Dict[str, Any]] = {
    "bunker alfa": {
        "subtitle": "FLOORS 1-4 • BOSSES & CRATES",
        "badge": "ALFA",
        "badge_color": (215, 25, 28),
        "template": "bunker_template.jpg",
        "highlights": [
            "Floors 1–4 full walkthroughs & optimal wall-trick clearing routes",
            "Frenzied Giant, Turret, and The Blind One boss fight tactics",
            "Green, Yellow, Red Coupon Crate openings & floppy disk coordinates",
            "Armor & weapon durability budgeting for F2P and mid-game players",
        ],
        "hashtags": "#LastDayOnEarth #LDoE #BunkerAlfa #ZombieSurvival #LDoEGuide",
    },
    "bunker bravo": {
        "subtitle": "RADIATION CLEARS & BOSSES",
        "badge": "BRAVO",
        "badge_color": (200, 20, 40),
        "template": "bunker_template.jpg",
        "highlights": [
            "Full terminal perk activation strategies (Patrol Cancel, Turret Deactivation)",
            "Fast clears against Liquidator, Cocoon, and Dr. Dread bosses",
            "Radiation pill usage, ATV part drops, and modded weapon loadouts",
        ],
        "hashtags": "#LastDayOnEarth #LDoE #BunkerBravo #ZombieSurvival #LDoEGuide",
    },
    "crooked creek farm": {
        "subtitle": "RAVAGER • BARN & BLUE CRATE",
        "badge": "FARM",
        "badge_color": (230, 160, 20),
        "template": "storage_template.jpg",
        "highlights": [
            "Full Crooked Creek Farm clear routes and Ravager melee dodging",
            "Blue Chest saw-cut timing, Barn door RNG drops, and Chopper parts",
            "Minimal gun usage & cost-effective melee loadout setups",
        ],
        "hashtags": "#LastDayOnEarth #LDoE #CrookedCreekFarm #ZombieSurvival #LDoEGuide",
    },
    "blackport police station": {
        "subtitle": "99 WAVES • BADGE CRATES",
        "badge": "PD",
        "badge_color": (15, 115, 215),
        "template": "defense_template.jpg",
        "highlights": [
            "Blackport Police Department interior clear & card exchange strategy",
            "Arena Wave progression (Lieutenant, Captain, and Inspector badges)",
            "Grenade / MGL grouping tricks for weapon blueprints & rare mods",
        ],
        "hashtags": "#LastDayOnEarth #LDoE #BlackportPD #ZombieSurvival #LDoEGuide",
    },
    "motel": {
        "subtitle": "GRENADE ROOM & SPEED CLEARS",
        "badge": "MOTEL",
        "badge_color": (235, 85, 20),
        "template": "defense_template.jpg",
        "highlights": [
            "Fast early-game & mid-game Motel clear routes",
            "Guaranteed grenade room unlocking and Burglar skill chest runs",
        ],
        "hashtags": "#LastDayOnEarth #LDoE #LDoEMotel #ZombieSurvival #LDoEGuide",
    },
    "gas station": {
        "subtitle": "CHOPPER UPGRADES & CAPS",
        "badge": "GAS",
        "badge_color": (230, 160, 20),
        "template": "chopper_template.jpg",
        "highlights": [
            "Jane's Chopper upgrade mechanics, blueprints, and bike skins",
            "Slot Machine cap strategy and Highway rest-area scavenging",
        ],
        "hashtags": "#LastDayOnEarth #LDoE #Chopper #GasStation #ZombieSurvival",
    },
    "port & sewers": {
        "subtitle": "LAB • SEWERS & SUNKEN CRATES",
        "badge": "PORT",
        "badge_color": (0, 185, 220),
        "template": "storage_template.jpg",
        "highlights": [
            "Port Sewers ladder floors, Motor Boat parts, and Genesis Reputation",
            "Genesis Laboratory sector clears, Carrion/Berserker tips & Sunken Crates",
        ],
        "hashtags": "#LastDayOnEarth #LDoE #PortSewers #LDoELab #ZombieSurvival",
    },
    "abandoned factory": {
        "subtitle": "WORKBENCH • ANTENNA & LOOT",
        "badge": "FACTORY",
        "badge_color": (125, 35, 165),
        "template": "workshop_template.jpg",
        "highlights": [
            "Abandoned Factory roof antenna parts & Settlement materials",
            "Transistor, valve, and basement stealth clear walkthroughs",
        ],
        "hashtags": "#LastDayOnEarth #LDoE #AbandonedFactory #Settlement #LDoEGuide",
    },
    "transport hub": {
        "subtitle": "FREIGHT CRATES & BOSSES",
        "badge": "HUB",
        "badge_color": (34, 155, 60),
        "template": "defense_template.jpg",
        "highlights": [
            "Transport Hub crane crate selection (Genesis, PD, Settlement, Mechanic)",
            "Butcher and Miner boss clears with high-tier drone upgrades",
        ],
        "hashtags": "#LastDayOnEarth #LDoE #TransportHub #Drone #ZombieSurvival",
    },
    "wasteland events": {
        "subtitle": "AIRDROPS • REST STOPS & RAIDS",
        "badge": "EVENTS",
        "badge_color": (235, 85, 20),
        "template": "chopper_template.jpg",
        "highlights": [
            "Humanitarian Airdrops, Chopper Rest Stops, and Raider Revenge Raids",
            "Maximum inventory value optimization on timed map events",
        ],
        "hashtags": "#LastDayOnEarth #LDoE #LDoERaid #Wasteland #ZombieSurvival",
    },
}


def is_ldoe_playlist(title: str) -> bool:
    """Returns True strictly when `title` belongs to *Last Day on Earth: Survival*."""
    if not title or not isinstance(title, str):
        return False
    lowered = title.strip().lower()
    if any(blocked in lowered for blocked in _NON_LDOE_BLOCKLIST):
        return False
    if "last day on earth" in lowered:
        return True
    if re.search(r"\bldoe\b", lowered):
        return True
    return False


def _match_zone_profile(title: str) -> Optional[Tuple[str, Dict[str, Any]]]:
    """Finds the matching `_ZONE_PROFILE_MAP` entry for a playlist title, if any."""
    lowered = title.lower()
    for zone_key, profile in _ZONE_PROFILE_MAP.items():
        if zone_key in lowered:
            return zone_key, profile
    return None


def _is_shorts_playlist(title: str) -> bool:
    return "short" in title.lower()


def _extract_zone_display_name(title: str) -> str:
    """Extracts readable zone label from `Last Day on Earth: Survival — <Zone> [Shorts]`."""
    cleaned = title.strip()
    if "—" in cleaned:
        cleaned = cleaned.split("—", 1)[1].strip()
    elif "-" in cleaned:
        cleaned = cleaned.split("-", 1)[1].strip()
    cleaned = re.sub(r"\s*shorts\s*$", "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned or "Official Gameplay"


def _slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
    return slug or "ldoe_playlist"


def build_ldoe_playlist_description(title: str) -> str:
    """Builds a high-clarity, privacy-safe SEO description tailored to an LDoE playlist."""
    if not is_ldoe_playlist(title):
        raise PublishingError(
            operation="build_ldoe_playlist_description",
            root_cause=f"Refusing to build LDoE description for non-LDoE playlist '{title}'.",
            recovery_action="Filter target playlists through is_ldoe_playlist() before calling.",
        )

    is_shorts = _is_shorts_playlist(title)
    zone_match = _match_zone_profile(title)

    # 1. Zone-Specific Shorts Playlist
    if is_shorts and zone_match:
        zone_key, profile = zone_match
        zone_name = _extract_zone_display_name(title)
        bullets = "\n".join(f"• {item}" for item in profile["highlights"][:3])
        zone_tag = "#" + re.sub(r"[^A-Za-z0-9]", "", zone_name)
        return (
            f"⚡ {zone_name} — YouTube Shorts | Last Day on Earth: Survival 🧟‍♂️\n\n"
            f"Fast, high-intensity vertical clips spotlighting clutch plays, boss fights, and rare loot drops inside {zone_name}.\n\n"
            f"📌 What you'll see in these {zone_name} Shorts:\n"
            f"{bullets}\n\n"
            f"🎬 Want the full uncut clear? Check out our dedicated '{zone_name}' long-form playlist on the channel!\n"
            f"🔔 Subscribe for daily LDoE episodes, zone clears, and tactical survival guides.\n\n"
            f"#Shorts #LastDayOnEarth #LDoE {zone_tag} #ZombieSurvival #SurvivalGaming"
        )

    # 2. Zone-Specific Longform Playlist
    if zone_match:
        zone_key, profile = zone_match
        zone_name = _extract_zone_display_name(title)
        bullets = "\n".join(f"• {item}" for item in profile["highlights"])
        return (
            f"🗺️ {zone_name} Complete Walkthroughs — Last Day on Earth: Survival 🧟‍♂️🔥\n\n"
            f"Focused gameplay runs, tactical clears, boss strategies, and high-value loot paths inside {zone_name}. "
            "Every clip is paced cleanly with idle downtime trimmed out so you get straight to the action.\n\n"
            f"📌 Inside this {zone_name} playlist:\n"
            f"{bullets}\n\n"
            "⚡ Also check our matching Shorts playlist for 60-second boss highlights and crate openings!\n"
            "🔔 Subscribe and hit the bell for daily Last Day on Earth survival episodes.\n\n"
            f"{profile['hashtags']}"
        )

    # 3. Generic Zone Playlist (future zones not yet in _ZONE_PROFILE_MAP)
    if not is_shorts and ("—" in title or "-" in title) and "series" not in title.lower():
        zone_name = _extract_zone_display_name(title)
        zone_tag = "#" + re.sub(r"[^A-Za-z0-9]", "", zone_name)
        return (
            f"🗺️ {zone_name} Survival Runs — Last Day on Earth: Survival 🧟‍♂️\n\n"
            f"Dedicated walkthroughs, full clears, boss tactics, and high-value loot runs inside {zone_name}.\n\n"
            "🔔 Subscribe for daily LDoE survival guides, zone breakdowns, and new episode drops!\n\n"
            f"#LastDayOnEarth #LDoE {zone_tag} #ZombieSurvival #SurvivalGame #LDoEGuide"
        )

    # 4. Main Channel Shorts Playlist
    if is_shorts:
        return (
            "⚡ Official YouTube Shorts — Last Day on Earth: Survival 🧟‍♂️🔥\n\n"
            "Fast-paced vertical gameplay highlights from across the Wasteland — rare crate openings, "
            "clutch boss escapes, wall-trick plays, brutal zombie ambushes, and rapid base-building tips!\n\n"
            "📌 Featured Shorts Moments:\n"
            "• High-tier loot drops & coupon crate unboxings\n"
            "• Clutch combat dodges against Frenzy Giants, Ravagers & bosses\n"
            "• Quick tactical tips for F2P survival & inventory efficiency\n\n"
            "📺 Prefer full walkthroughs? Watch the 'Official Gameplay Series' playlist for complete daily episodes!\n"
            "🔔 Subscribe for daily LDoE Shorts & full survival episodes.\n\n"
            "#Shorts #LastDayOnEarth #LDoE #LDoEShorts #ZombieSurvival #SurvivalGaming"
        )

    # 5. Main Chronological Gameplay Series Playlist
    return (
        "🧟‍♂️ Last Day on Earth: Survival — Official Gameplay Series (Chronological) 🔨🔥\n\n"
        "Follow our complete chronological journey through the post-apocalyptic Wasteland — from early base setup "
        "and resource hoarding to Bunker Alfa clears, Crooked Creek Farm runs, Blackport Police Station waves, "
        "and advanced weapon modding!\n\n"
        "📌 Featured in this Official Series:\n"
        "• Chronological episodes ordered Episode #1 → Latest so autoplay & binge-watching flow seamlessly\n"
        "• Home Base defense layouts, storage chest organization & workbench optimization\n"
        "• High-stakes dungeon clears (Bunker Alfa, Farm, Motel, Police Station, Port & Wasteland Events)\n"
        "• Cleanly paced gameplay with dead-air/idle screens trimmed & AI tactical commentary\n\n"
        "📅 New Episodes Scheduled Regularly (Daily Weekdays + Double Weekend Drops)!\n"
        "🔔 Subscribe so you never miss the next supply run.\n\n"
        "#LastDayOnEarth #LDoE #ZombieSurvival #SurvivalGame #LDoEGameplay #SurvivalGaming"
    )


class BasePlaylistCoverBuilder(ABC):
    """Interface for LDoE 1080x1080 (1:1) playlist cover generators."""

    @abstractmethod
    def build_cover(
        self,
        playlist_title: str,
        output_path: Path,
        item_count: Optional[int] = None,
    ) -> Path:
        """Generates a 1080x1080 (1:1 square) cover image for `playlist_title`."""
        pass


class CinematicPlaylistCoverBuilder(BasePlaylistCoverBuilder):
    """Builds bold 1280x720 LDoE playlist covers using curated Stitch art + grunge typography."""

    def __init__(
        self,
        template_dirs: Optional[List[Path]] = None,
        use_stitch_api: bool = False,
    ) -> None:
        root_dir = Path(__file__).resolve().parent.parent.parent
        self.template_dirs = template_dirs or [
            Path("data/thumbnails/stitch_templates"),
            root_dir / "data" / "thumbnails" / "stitch_templates",
            Path("data/thumbnails/templates"),
            root_dir / "data" / "thumbnails" / "templates",
        ]
        self.use_stitch_api = use_stitch_api

    def _resolve_template_path(self, title: str) -> Optional[Path]:
        zone_match = _match_zone_profile(title)
        preferred = zone_match[1]["template"] if zone_match else (
            "defense_template.jpg" if _is_shorts_playlist(title) else "base_template.jpg"
        )
        for tdir in self.template_dirs:
            if not tdir.exists():
                continue
            cand = tdir / preferred
            if cand.exists():
                return cand
            fallback = tdir / "base_template.jpg"
            if fallback.exists():
                return fallback
        return None

    def _maybe_generate_stitch_background(self, title: str, subtitle: str, out_dir: Path) -> Optional[Path]:
        if not self.use_stitch_api:
            return None
        try:
            from src.design.stitch_client import DesignAssetType, DesignSpec, StitchDesignClient

            enabled = os.getenv("STITCH_ENABLED", "false").lower() == "true"
            client = StitchDesignClient(enabled=enabled)
            if not client.is_configured():
                return None
            res = client.generate_design(
                DesignSpec(
                    asset_type=DesignAssetType.PLAYLIST_COVER,
                    title=title,
                    subtitle=subtitle,
                    expose_player_profile=False,
                ),
                output_dir=out_dir,
                allow_local_fallback=False,
            )
            if res and res.image_path.exists():
                return res.image_path
        except Exception as exc:
            logger.warning(f"Optional Stitch playlist cover call skipped cleanly: {exc}")
        return None

    @staticmethod
    def _resolve_visual_metadata(title: str, item_count: Optional[int]) -> Dict[str, Any]:
        is_shorts = _is_shorts_playlist(title)
        zone_match = _match_zone_profile(title)

        if is_shorts and zone_match:
            zone_name = _extract_zone_display_name(title).upper()
            return {
                "headline": f"{zone_name}",
                "sub_banner": "VERTICAL SHORTS COLLECTION",
                "kicker": "LDOE // SHORTS FEED",
                "badge_text": "SHORTS",
                "badge_color": zone_match[1]["badge_color"],
                "accent_color": (255, 193, 7),
            }
        if zone_match:
            zone_name = _extract_zone_display_name(title).upper()
            return {
                "headline": zone_name,
                "sub_banner": zone_match[1]["subtitle"],
                "kicker": "ZONE WALKTHROUGHS",
                "badge_text": zone_match[1]["badge"],
                "badge_color": zone_match[1]["badge_color"],
                "accent_color": (255, 179, 0),
            }
        if is_shorts:
            ep_str = f" • {item_count}+ CLIPS" if item_count and item_count > 1 else ""
            return {
                "headline": "SURVIVAL SHORTS",
                "sub_banner": f"HIGHLIGHTS • CRATES & BOSS CLUTCHES{ep_str}",
                "kicker": "LDOE // VERTICAL ACTION",
                "badge_text": "SHORTS",
                "badge_color": (235, 85, 20),
                "accent_color": (255, 87, 34),
            }
        ep_str = f"{item_count}+ EPISODES • " if item_count and item_count > 1 else ""
        return {
            "headline": "OFFICIAL SERIES",
            "sub_banner": f"{ep_str}BASE, BUNKER & RAID WALKTHROUGHS",
            "kicker": "CHRONOLOGICAL PLAYLIST",
            "badge_text": "SERIES",
            "badge_color": (215, 25, 28),
            "accent_color": (255, 179, 0),
        }

    def build_cover(
        self,
        playlist_title: str,
        output_path: Path,
        item_count: Optional[int] = None,
    ) -> Path:
        if not is_ldoe_playlist(playlist_title):
            raise PublishingError(
                operation="build_cover",
                root_cause=f"Refusing to build LDoE cover for non-LDoE playlist '{playlist_title}'.",
                recovery_action="Verify playlist title passes is_ldoe_playlist().",
                file_path=str(output_path),
            )

        meta = self._resolve_visual_metadata(playlist_title, item_count)
        w, h = DEFAULT_COVER_SIZE
        output_path.parent.mkdir(parents=True, exist_ok=True)

        bg_path = self._maybe_generate_stitch_background(
            playlist_title, meta["sub_banner"], output_path.parent
        ) or self._resolve_template_path(playlist_title)

        if bg_path and bg_path.exists():
            with Image.open(bg_path) as raw:
                base = ImageOps.fit(
                    raw.convert("RGB"),
                    (w, h),
                    method=Image.Resampling.LANCZOS,
                    centering=(0.55, 0.5),
                )
                base = ImageEnhance.Contrast(base).enhance(1.16)
                base = ImageEnhance.Color(base).enhance(1.12)
        else:
            base = Image.new("RGB", (w, h), color=(18, 22, 28))

        base_rgba = base.convert("RGBA")

        # Directional atmospheric gradient (darkens left & bottom for ultra-crisp text contrast)
        grad = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(grad)
        for x in range(w):
            ratio = max(0.0, min(1.0, 1.0 - (x / (w * 0.78))))
            alpha = int(195 * (ratio ** 1.35))
            gdraw.line([(x, 0), (x, h)], fill=(10, 12, 16, alpha))
        for y in range(int(h * 0.50), h):
            ratio = max(0.0, min(1.0, (y - h * 0.50) / (h * 0.50)))
            alpha = int(218 * (ratio ** 1.15))
            gdraw.line([(0, y), (w, y)], fill=(8, 10, 14, alpha))

        composed = Image.alpha_composite(base_rgba, grad)
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        # Crisp tactical border accents (top & bottom caution bars)
        accent = meta["accent_color"]
        draw.rectangle([0, 0, w, 10], fill=(*accent, 255))
        draw.rectangle([0, h - 10, w, h], fill=(*accent, 255))

        # Upper-left distressed LAST DAY ON EARTH branding
        draw_distressed_last_day_logo(draw=draw, top_left=(52, 62), scale=0.92)

        # Upper-right paint splatter category badge
        draw_paint_splatter_badge(
            draw=draw,
            center=(int(w * 0.805), int(h * 0.165)),
            badge_text=meta["badge_text"],
            color=meta["badge_color"],
            badge_w=int(w * 0.25),
            badge_h=int(h * 0.155),
        )

        # Bottom cinematic title plate sized cleanly for 1080x1080 square display
        plate_x = 52
        plate_y = int(h * 0.62)
        plate_w = w - (plate_x * 2)
        plate_h = int(h * 0.305)
        draw.rounded_rectangle(
            [plate_x, plate_y, plate_x + plate_w, plate_y + plate_h],
            radius=18,
            fill=(14, 17, 22, 232),
            outline=(*accent, 240),
            width=4,
        )
        # Left accent stripe inside plate
        draw.rounded_rectangle(
            [plate_x, plate_y, plate_x + 16, plate_y + plate_h],
            radius=6,
            fill=(*accent, 255),
        )

        font_kicker = _load_font(["arialbd.ttf", "segoeuib.ttf"], 28)
        font_headline = _load_font(["impact.ttf", "arialbd.ttf"], 78)
        font_sub = _load_font(["arialbd.ttf", "segoeuib.ttf"], 30)

        # Auto-shrink headline if long zone name
        headline_size = 78
        headline_text = meta["headline"]
        hb = draw.textbbox((0, 0), headline_text, font=font_headline)
        while (hb[2] - hb[0]) > (plate_w - 72) and headline_size > 40:
            headline_size -= 4
            font_headline = _load_font(["impact.ttf", "arialbd.ttf"], headline_size)
            hb = draw.textbbox((0, 0), headline_text, font=font_headline)

        sub_size = 30
        sub_text = meta["sub_banner"]
        sb = draw.textbbox((0, 0), sub_text, font=font_sub)
        while (sb[2] - sb[0]) > (plate_w - 72) and sub_size > 18:
            sub_size -= 2
            font_sub = _load_font(["arialbd.ttf", "segoeuib.ttf"], sub_size)
            sb = draw.textbbox((0, 0), sub_text, font=font_sub)

        tx = plate_x + 38
        draw.text((tx, plate_y + 28), meta["kicker"], font=font_kicker, fill=(*accent, 255))
        draw.text((tx + 2, plate_y + 78), headline_text, font=font_headline, fill=(0, 0, 0, 220))
        draw.text((tx, plate_y + 76), headline_text, font=font_headline, fill=(255, 255, 255, 255))
        draw.text((tx, plate_y + 206), sub_text, font=font_sub, fill=(220, 226, 232, 255))

        final_img = Image.alpha_composite(composed, overlay).convert("RGB")
        final_img.save(output_path, "JPEG", quality=94, optimize=True)
        logger.info(
            f"Generated {w}x{h} LDoE playlist cover for '{playlist_title}' at {output_path}",
            extra_data={"playlist_title": playlist_title, "cover_path": str(output_path), "size": f"{w}x{h}"},
        )
        return output_path


class LDoEPlaylistBrandingService:
    """Discovers and updates metadata + cover banners strictly for LDoE YouTube playlists."""

    def __init__(
        self,
        cover_builder: Optional[BasePlaylistCoverBuilder] = None,
    ) -> None:
        self.cover_builder = cover_builder or CinematicPlaylistCoverBuilder()

    def fetch_ldoe_playlists(
        self,
        youtube: Any,
        playlist_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Lists channel playlists and filters strictly via `is_ldoe_playlist`."""
        wanted_ids = set(playlist_ids) if playlist_ids else None
        matched: List[Dict[str, Any]] = []
        skipped_non_ldoe: List[str] = []

        req = youtube.playlists().list(
            part="snippet,status,contentDetails",
            mine=True,
            maxResults=50,
        )
        while req:
            resp = req.execute()
            for item in resp.get("items", []):
                pl_id = item.get("id", "")
                snippet = item.get("snippet", {})
                title = snippet.get("title", "")
                if wanted_ids is not None and pl_id not in wanted_ids:
                    continue
                if not is_ldoe_playlist(title):
                    if wanted_ids is not None and pl_id in wanted_ids:
                        raise PublishingError(
                            operation="fetch_ldoe_playlists",
                            root_cause=(
                                f"Playlist '{title}' ({pl_id}) is NOT a Last Day on Earth playlist "
                                "and cannot be modified under strict LDoE isolation."
                            ),
                            recovery_action="Provide only playlist IDs matching Last Day on Earth.",
                        )
                    skipped_non_ldoe.append(title)
                    continue
                matched.append({
                    "id": pl_id,
                    "title": title,
                    "description": snippet.get("description", ""),
                    "defaultLanguage": snippet.get("defaultLanguage"),
                    "privacyStatus": item.get("status", {}).get("privacyStatus", "public"),
                    "itemCount": int(item.get("contentDetails", {}).get("itemCount", 0)),
                })
            req = youtube.playlists().list_next(req, resp)

        logger.info(
            f"Discovered {len(matched)} LDoE playlist(s); safely ignored {len(skipped_non_ldoe)} unrelated playlist(s).",
            extra_data={"ldoe_ids": [p["id"] for p in matched], "ignored_count": len(skipped_non_ldoe)},
        )
        return matched

    @staticmethod
    def upload_playlist_cover(
        youtube: Any,
        playlist_id: str,
        cover_path: Path,
    ) -> Dict[str, Any]:
        """Uploads or updates the playlist's `hero` cover image via YouTube Data API v3."""
        if not cover_path.exists():
            raise PublishingError(
                operation="upload_playlist_cover",
                root_cause=f"Generated playlist cover file not found: {cover_path}",
                recovery_action="Generate cover file before invoking upload_playlist_cover().",
                file_path=str(cover_path),
            )

        existing_img_id: Optional[str] = None
        try:
            img_list = youtube.playlistImages().list(
                part="snippet",
                parent=playlist_id,
                maxResults=10,
            ).execute()
            for img_item in img_list.get("items", []):
                if img_item.get("snippet", {}).get("type", "hero") == "hero":
                    existing_img_id = img_item.get("id")
                    break
        except Exception as list_err:
            logger.debug(f"Could not inspect existing playlistImages for {playlist_id}: {list_err}")

        media = MediaFileUpload(str(cover_path), mimetype="image/jpeg", resumable=True)
        action = "inserted"
        if existing_img_id:
            # YouTube Data API v3 `playlistImages.update` rejects `part="snippet"` (`unexpectedPart`),
            # so deleting the previous hero image before inserting guarantees idempotent replacement.
            youtube.playlistImages().delete(id=existing_img_id).execute()
            action = "replaced"

        resp = youtube.playlistImages().insert(
            part="snippet",
            body={
                "snippet": {
                    "playlistId": playlist_id,
                    "type": "hero",
                },
            },
            media_body=media,
        ).execute()

        return {
            "action": action,
            "image_id": resp.get("id"),
            "snippet": resp.get("snippet", {}),
        }

    def sync_playlists(
        self,
        youtube: Any,
        update_descriptions: bool = True,
        update_covers: bool = True,
        dry_run: bool = False,
        playlist_ids: Optional[List[str]] = None,
        output_dir: Path = Path("data/thumbnails/playlists"),
    ) -> Dict[str, Any]:
        """Generates covers/descriptions and updates strictly LDoE playlists."""
        playlists = self.fetch_ldoe_playlists(youtube, playlist_ids=playlist_ids)
        output_dir.mkdir(parents=True, exist_ok=True)
        results: List[Dict[str, Any]] = []

        for pl in playlists:
            pl_id = pl["id"]
            title = pl["title"]
            item_count = pl["itemCount"]
            new_desc = build_ldoe_playlist_description(title)
            cover_path = output_dir / f"{_slugify(title)}.jpg"

            entry: Dict[str, Any] = {
                "playlist_id": pl_id,
                "title": title,
                "item_count": item_count,
                "privacy_status": pl["privacyStatus"],
                "description_status": "skipped",
                "cover_status": "skipped",
                "cover_path": str(cover_path),
                "description_preview": new_desc[:140] + "...",
            }

            if update_covers:
                try:
                    self.cover_builder.build_cover(title, cover_path, item_count=item_count)
                    entry["cover_status"] = "generated_dry_run" if dry_run else "generated"
                except Exception as cover_err:
                    entry["cover_status"] = "generation_failed"
                    entry["cover_error"] = str(cover_err)
                    logger.error(
                        f"Cover generation failed for '{title}' ({pl_id}): {cover_err}",
                        extra_data={
                            "operation": "build_cover",
                            "component": "PlaylistBranding",
                            "file": str(cover_path),
                            "root_cause": str(cover_err),
                            "recovery_action": "Check Pillow fonts and template directory permissions.",
                            "status": "failed",
                        },
                    )

            if dry_run:
                if update_descriptions:
                    entry["description_status"] = "planned_dry_run"
                results.append(entry)
                continue

            if update_descriptions:
                try:
                    update_body = {
                        "id": pl_id,
                        "snippet": {
                            "title": title,
                            "description": new_desc,
                            "defaultLanguage": pl.get("defaultLanguage") or "en",
                        },
                        "status": {
                            "privacyStatus": pl["privacyStatus"] or "public",
                        },
                    }
                    youtube.playlists().update(part="snippet,status", body=update_body).execute()
                    entry["description_status"] = "updated"
                    logger.info(f"Updated playlist description/metadata for '{title}' ({pl_id})")
                except Exception as desc_err:
                    entry["description_status"] = "failed"
                    entry["description_error"] = str(desc_err)
                    logger.error(
                        f"Playlist metadata update failed for '{title}' ({pl_id}): {desc_err}",
                        extra_data={
                            "operation": "playlists.update",
                            "component": "PlaylistBranding",
                            "file": "src/publisher/playlist_branding.py",
                            "root_cause": str(desc_err),
                            "recovery_action": "Verify youtube.force-ssl OAuth scope and quota.",
                            "status": "failed",
                        },
                    )

            if update_covers and cover_path.exists():
                try:
                    upload_info = self.upload_playlist_cover(youtube, pl_id, cover_path)
                    entry["cover_status"] = upload_info["action"]
                    entry["cover_image_id"] = upload_info.get("image_id")
                    logger.info(
                        f"Uploaded playlist cover ({upload_info['action']}) for '{title}' ({pl_id})"
                    )
                except Exception as img_err:
                    err_str = str(img_err)
                    entry["cover_status"] = (
                        "api_restricted"
                        if any(tok in err_str.lower() for tok in ("403", "forbidden", "permission", "not allowed", "invalid"))
                        else "failed"
                    )
                    entry["cover_error"] = err_str
                    logger.warning(
                        f"Playlist cover upload via YouTube Data API failed for '{title}' ({pl_id}): {err_str}",
                        extra_data={
                            "operation": "playlistImages.insert",
                            "component": "PlaylistBranding",
                            "file": str(cover_path),
                            "root_cause": err_str,
                            "recovery_action": (
                                "Upload cover banner via YouTube Studio UI if playlistImages is channel-restricted."
                            ),
                            "status": entry["cover_status"],
                        },
                    )

            results.append(entry)

        return {
            "total_ldoe_playlists": len(results),
            "dry_run": dry_run,
            "playlists": results,
        }
