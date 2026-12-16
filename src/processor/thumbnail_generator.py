"""Automated high-CTR thumbnail generation from video gameplay keyframes."""

import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional, List, Any
from PIL import Image, ImageDraw, ImageFont
from src.logging_config import get_logger
from src.exceptions import VideoProcessingError

logger = get_logger(component="ThumbnailGenerator")


class ThumbnailGenerator:
    """Extracts high-impact gameplay frames, enhances colors, and adds clean branding badges."""

    def __init__(
        self,
        output_dir: Path = Path("output"),
        stitch_min_episode: Optional[int] = None,
    ) -> None:
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)
        if stitch_min_episode is not None:
            self.stitch_min_episode = int(stitch_min_episode)
        else:
            try:
                self.stitch_min_episode = int(os.getenv("STITCH_THUMBNAIL_MIN_EPISODE", "167"))
            except ValueError:
                self.stitch_min_episode = 167

    def select_best_timestamp(self, events: Optional[List[Any]] = None, duration: float = 180.0) -> float:
        """Picks optimal timestamp featuring prominent gameplay action rather than loading screens or menus."""
        if events:
            # Look for active crafting or interaction events occurring once player is in base (>= 30.0s)
            action_keywords = ["bench", "crafting", "smelting", "storage", "chests", "defense", "raid", "workshop"]
            for ev in events:
                desc = getattr(ev, "description", "").lower()
                st = getattr(ev, "start_time", 0.0)
                if any(kw in desc for kw in action_keywords) and st >= 30.0:
                    # Give enough offset so menu/inventory screens have closed
                    if st < 35.0:
                        return min(float(st + 13.6), 45.0)
                    return float(st + 5.0)

            # Fallback to any action event > 15.0s
            for ev in events:
                desc = getattr(ev, "description", "").lower()
                st = getattr(ev, "start_time", 0.0)
                if any(kw in desc for kw in action_keywords) and st > 15.0:
                    return float(st + 5.0)

            # Fallback to second event if first is global map
            if len(events) > 1:
                return float(getattr(events[1], "start_time", 15.0) + 5.0)

        # Default to 25% of video duration (avoiding intro screen)
        if duration > 40.0:
            return min(duration * 0.25, 45.0)
        return max(5.0, duration * 0.2)

    def extract_enhanced_frame(
        self,
        video_path: Path,
        output_frame_path: Path,
        timestamp: float,
    ) -> Path:
        """Extracts 16:9 frame, crops out mobile HUD buttons, and applies cinematic color grading."""
        output_frame_path.parent.mkdir(parents=True, exist_ok=True)

        # 1. Crop to 16:9 centered (cuts extra ultrawide phone edges)
        # 2. Crop 28% symmetrically (crop=iw*0.72:ih*0.72) to eliminate mobile joystick & touch buttons
        # 3. Scale to YouTube standard 1280x720
        # 4. Color grade: +20% contrast, +30% saturation, unsharp filter for 1 clear focal point
        vf = (
            "crop=min(iw\\,ih*16/9):min(ih\\,iw*9/16),"
            "crop=iw*0.72:ih*0.72,"
            "scale=1280:720,"
            "eq=contrast=1.20:brightness=0.03:saturation=1.30,"
            "unsharp=5:5:1.0:5:5:0.0"
        )

        cmd = [
            "ffmpeg",
            "-y",
            "-ss", str(max(0.0, timestamp)),
            "-i", str(video_path),
            "-vf", vf,
            "-vframes", "1",
            "-q:v", "2",
            str(output_frame_path),
        ]

        logger.info(f"Extracting enhanced 16:9 thumbnail at {timestamp:.2f}s from {video_path.name}")
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=True)
            if not output_frame_path.exists():
                raise VideoProcessingError(
                    operation="extract_enhanced_frame",
                    root_cause=f"FFmpeg exited without writing thumbnail: {res.stderr}",
                    recovery_action="Check FFmpeg installation and video format.",
                    file_path=str(video_path),
                )
            return output_frame_path
        except subprocess.CalledProcessError as e:
            logger.error(f"FFmpeg thumbnail extraction failed: {e.stderr}")
            raise VideoProcessingError(
                operation="extract_enhanced_frame",
                root_cause=e.stderr or str(e),
                recovery_action="Ensure video has valid video stream and FFmpeg is in PATH.",
                file_path=str(video_path),
            )

    def _apply_cinematic_vignette(self, img: Image.Image) -> Image.Image:
        """Applies a smooth edge vignette to focus attention onto the gameplay action."""
        import numpy as np
        w, h = img.size
        mask = np.zeros((h, w), dtype=np.float32)
        cx, cy = w / 2.0, h / 2.0
        max_rx, max_ry = w / 1.6, h / 1.6

        y_indices, x_indices = np.indices((h, w))
        dist = np.sqrt(((x_indices - cx) / max_rx) ** 2 + ((y_indices - cy) / max_ry) ** 2)

        vignette_threshold = 0.55
        ramp = np.clip((dist - vignette_threshold) / (1.0 - vignette_threshold), 0.0, 1.0)
        mask = ramp * 175.0  # Max shadow alpha

        vig_arr = np.zeros((h, w, 4), dtype=np.uint8)
        vig_arr[..., 3] = mask.astype(np.uint8)
        vig_img = Image.fromarray(vig_arr, mode="RGBA")

        return Image.alpha_composite(img.convert("RGBA"), vig_img)

    def apply_badge_overlay(
        self,
        image_path: Path,
        badge_text: str,
        series_tag: str = "LAST DAY ON EARTH: SURVIVAL",
        hook_text: Optional[str] = None,
    ) -> Path:
        """Draws a premium studio gamer plate with series branding, episode pill, and hook."""
        try:
            with Image.open(image_path) as raw_img:
                img = self._apply_cinematic_vignette(raw_img)
                width, height = img.size

                overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
                draw = ImageDraw.Draw(overlay)

                # Load fonts with high-impact fallbacks
                def load_font(names: List[str], size: int) -> ImageFont.ImageFont:
                    bundled_dirs = [
                        Path("config/fonts"),
                        Path(__file__).resolve().parent.parent.parent / "config" / "fonts",
                        Path("assets/fonts"),
                    ]
                    extended_names = list(names)
                    for linux_alt in [
                        "DejaVuSans-Bold.ttf",
                        "LiberationSans-Bold.ttf",
                        "FreeSansBold.ttf",
                        "DejaVuSans.ttf",
                    ]:
                        if linux_alt not in extended_names:
                            extended_names.append(linux_alt)

                    for bdir in bundled_dirs:
                        if bdir.exists():
                            for name in extended_names:
                                fpath = bdir / name
                                if fpath.exists():
                                    try:
                                        return ImageFont.truetype(str(fpath), size)
                                    except Exception:
                                        pass

                    sys_dirs = [Path("C:/Windows/Fonts"), Path("/usr/share/fonts"), Path("/usr/local/share/fonts")]
                    for sdir in sys_dirs:
                        if sdir.exists():
                            for name in extended_names:
                                fpath = sdir / name
                                if fpath.exists():
                                    try:
                                        return ImageFont.truetype(str(fpath), size)
                                    except Exception:
                                        pass
                                try:
                                    matches = list(sdir.rglob(name))
                                    if matches:
                                        return ImageFont.truetype(str(matches[0]), size)
                                except Exception:
                                    pass
                    return ImageFont.load_default()

                font_brand = load_font(["segoeuib.ttf", "arialbd.ttf"], int(height * 0.030))
                font_ep = load_font(["impact.ttf", "arialbd.ttf"], int(height * 0.052))
                font_hook = load_font(["impact.ttf", "arialbd.ttf"], int(height * 0.072))

                px, py = int(width * 0.035), int(height * 0.06)
                brand_str = series_tag.upper()
                ep_str = badge_text.upper()
                hook_str = (hook_text or "").upper().strip()

                b_box = draw.textbbox((0, 0), brand_str, font=font_brand)
                e_box = draw.textbbox((0, 0), ep_str, font=font_ep)
                h_box = draw.textbbox((0, 0), hook_str, font=font_hook) if hook_str else (0, 0, 0, 0)

                brand_w = b_box[2] - b_box[0]
                ep_w = e_box[2] - e_box[0]
                hook_w = h_box[2] - h_box[0]

                plate_w = max(brand_w, ep_w + 30, hook_w) + 48
                plate_h = int(height * 0.23) if hook_str else int(height * 0.15)

                # Dark glassmorphic plate with gold border
                draw.rounded_rectangle(
                    [px, py, px + plate_w, py + plate_h],
                    radius=14,
                    fill=(12, 15, 20, 235),
                    outline=(255, 179, 0, 230),
                    width=3,
                )

                # Series brand tag (amber/gold)
                draw.text((px + 22, py + 14), brand_str, font=font_brand, fill=(255, 193, 7, 255))

                # Episode pill (Flame orange)
                ep_pill_w = ep_w + 22
                pill_y = py + int(height * 0.058)
                pill_h = int(height * 0.065)
                draw.rounded_rectangle(
                    [px + 20, pill_y, px + 20 + ep_pill_w, pill_y + pill_h],
                    radius=6,
                    fill=(230, 81, 0, 255),
                )
                draw.text((px + 30, pill_y + int(pill_h * 0.08)), ep_str, font=font_ep, fill=(255, 255, 255, 255))

                # Dynamic Action Hook (Crisp white with shadow)
                if hook_str:
                    hook_y = pill_y + pill_h + int(height * 0.015)
                    # Shadow
                    draw.text((px + 24, hook_y + 2), hook_str, font=font_hook, fill=(0, 0, 0, 200))
                    # Foreground
                    draw.text((px + 22, hook_y), hook_str, font=font_hook, fill=(255, 255, 255, 255))

                final_img = Image.alpha_composite(img, overlay).convert("RGB")
                final_img.save(image_path, "JPEG", quality=95)
                logger.info(f"Rendered studio thumbnail badge into {image_path.name}")
                return image_path

        except Exception as e:
            logger.warning(f"Could not apply badge overlay to thumbnail: {e}")
            return image_path

    def generate_complementary_badge_text(
        self,
        events: Optional[List[Any]] = None,
        title: Optional[str] = None,
        episode_number: Optional[int] = None,
    ) -> str:
        """Synthesizes exactly 2 to 3 high-contrast words complementing the title for Suggested Videos."""
        event_str = " ".join([getattr(ev, "description", "") for ev in (events or [])]).lower()
        title_str = (title or "").lower()
        combined = f"{event_str} {title_str}"

        # 1. High-danger Boss / Combat Encounters
        if any(k in combined for k in ["blind one", "ravager", "witch", "boss"]):
            return "BOSS FIGHT!"
        if any(k in combined for k in ["frenzy giant", "giant"]):
            return "DON'T DIE!"
        if any(k in combined for k in ["horde", "defense", "zombie wave"]):
            return "SURVIVE THIS?!"

        # 2. Zone-Specific Runs
        if any(k in combined for k in ["bunker", "alfa", "bravo"]):
            if "floor 3" in combined:
                return "FLOOR 3 RUN!"
            if "floor 2" in combined:
                return "FLOOR 2 CLEAR!"
            return "SOLO CLEAR!"
        if any(k in combined for k in ["farm", "crooked creek", "barn"]):
            return "FARM RUN!"
        if any(k in combined for k in ["police", "blackport", "waves"]):
            return "WAVE DEFENSE!"
        if any(k in combined for k in ["motel"]):
            return "SPEED CLEAR!"
        if any(k in combined for k in ["sewer", "laboratory"]):
            return "DEADLY SECTOR!"

        # 3. High-Value Loot / Crates / Rare Drops
        if any(k in combined for k in ["red crate", "yellow crate", "unboxing", "air drop"]):
            return "INSANE LOOT!"
        if any(k in combined for k in ["chopper", "motorcycle", "bike", "fuel"]):
            return "CHOPPER UNLOCKED!"
        if any(k in combined for k in ["c4", "titanium", "circuit"]):
            return "RAREST DROP!"

        # 4. Base Optimization & Crafting
        if any(k in combined for k in ["storage", "chest", "organize"]):
            return "MAX STORAGE!"
        if any(k in combined for k in ["smelt", "furnace", "iron"]):
            return "SPEED FARM!"
        if any(k in combined for k in ["weapon bench", "gunsmith", "blueprint", "mod"]):
            return "WEAPON MODS!"
        if any(k in combined for k in ["workshop", "craft", "build"]):
            return "BEST LAYOUT!"

        # 5. Default High-CTR Fallbacks
        fallbacks = ["PRO TIP!", "MUST WATCH!", "SURVIVE THIS!", "SOLO RUN!"]
        ep_idx = (episode_number or 1) % len(fallbacks)
        return fallbacks[ep_idx]

    def generate_thumbnail(
        self,
        video_path: Path,
        output_path: Path,
        events: Optional[List[Any]] = None,
        duration: float = 180.0,
        episode_number: Optional[int] = None,
        badge_text: Optional[str] = None,
        branding_style: str = "grunge",
        timestamp: Optional[float] = None,
        hook_text: Optional[str] = None,
    ) -> Path:
        """Full orchestration: checks pre-generated episode art, or extracts 16:9 focus frame and applies branding."""
        import shutil

        # 1. Determine 2-3 word complementary badge text if not explicitly provided
        if not hook_text:
            hook_text = self.generate_complementary_badge_text(
                events=events,
                title=None,
                episode_number=episode_number,
            )

        # 2. Check curated episode thumbnail:
        #    - Preserve historical thumbnails up to episode < stitch_min_episode (e.g. <= 166) untouched.
        #    - For future episodes (>= stitch_min_episode), prefer Stitch-rendered archive only,
        #      bypassing stale legacy pre-baked episode_167+ placeholders so Stitch templates apply.
        use_stitch_style = (episode_number is None) or (episode_number >= self.stitch_min_episode)
        if episode_number is not None:
            if not use_stitch_style:
                candidate_dirs = [
                    Path("data/thumbnails"),
                    Path("assets/thumbnails"),
                    self.output_dir / "thumbnails",
                ]
                for cdir in candidate_dirs:
                    curated_file = cdir / f"episode_{episode_number:02d}.jpg"
                    if curated_file.exists():
                        logger.info(f"Using historical episode thumbnail for Episode #{episode_number}: {curated_file}")
                        output_path.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(curated_file, output_path)
                        return output_path
            else:
                stitch_ep_cache = Path("data/thumbnails/stitch_episodes") / f"episode_{episode_number:02d}.jpg"
                if stitch_ep_cache.exists():
                    logger.info(f"Using Stitch-rendered thumbnail for Episode #{episode_number}: {stitch_ep_cache}")
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(stitch_ep_cache, output_path)
                    return output_path

        # 3. Check for thematic scenario template background
        #    For future episodes (>= stitch_min_episode), prioritize Google Stitch templates first.
        root_dir = Path(__file__).resolve().parent.parent.parent
        legacy_template_dirs = [
            Path("data/thumbnails/templates"),
            Path("assets/thumbnails/templates"),
            root_dir / "data" / "thumbnails" / "templates",
        ]
        stitch_template_dirs = [
            Path("data/thumbnails/stitch_templates"),
            Path("assets/design/stitch_templates"),
            root_dir / "data" / "thumbnails" / "stitch_templates",
        ]
        template_dirs = (
            stitch_template_dirs + legacy_template_dirs
            if use_stitch_style
            else legacy_template_dirs
        )
        chosen_template = None
        event_text = " ".join([getattr(ev, "description", "") for ev in (events or [])]).lower()

        for tdir in template_dirs:
            if not tdir.exists():
                continue
            if any(k in event_text for k in ["craft", "workbench", "smelt", "furnace", "blueprint", "workshop"]):
                cand = tdir / "workshop_template.jpg"
                if cand.exists():
                    chosen_template = cand
                    break
            elif any(k in event_text for k in ["defense", "zombie", "horde", "attack", "kill", "swarm"]):
                cand = tdir / "defense_template.jpg"
                if cand.exists():
                    chosen_template = cand
                    break
            elif any(k in event_text for k in ["storage", "chest", "inventory", "sort", "crate", "loot"]):
                cand = tdir / "storage_template.jpg"
                if cand.exists():
                    chosen_template = cand
                    break
            elif any(k in event_text for k in ["bunker", "alfa", "bravo", "raid"]):
                cand = tdir / "bunker_template.jpg"
                if cand.exists():
                    chosen_template = cand
                    break
            elif any(k in event_text for k in ["chopper", "bike", "highway"]):
                cand = tdir / "chopper_template.jpg"
                if cand.exists():
                    chosen_template = cand
                    break
            else:
                cand = tdir / "base_template.jpg"
                if cand.exists():
                    chosen_template = cand
                    break

        if chosen_template and chosen_template.exists():
            logger.info(f"Applying thematic scenario background template: {chosen_template.name}")
            output_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(chosen_template, output_path)
        else:
            # Fallback to extracting enhanced 16:9 focus frame from video
            ts = timestamp if timestamp is not None else self.select_best_timestamp(events=events, duration=duration)
            self.extract_enhanced_frame(video_path, output_path, ts)

        # 4. Apply branding overlay
        label = badge_text
        if not label and episode_number is not None:
            label = f"#{episode_number}"

        archive_dir = (
            Path("data/thumbnails/stitch_episodes")
            if use_stitch_style
            else Path("data/thumbnails")
        )

        if branding_style == "grunge":
            try:
                from src.processor.cinematic_branding import apply_cinematic_grunge_branding
                apply_cinematic_grunge_branding(
                    image_path=output_path,
                    episode_number=episode_number,
                    badge_text=label,
                    output_path=output_path,
                    hook_badge_text=hook_text,
                )
                logger.info(f"Applied cinematic grunge branding to {output_path.name}")
                if episode_number is not None:
                    archive_path = archive_dir / f"episode_{episode_number:02d}.jpg"
                    archive_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(output_path, archive_path)
                    logger.info(f"Archived episode thumbnail to {archive_path}")
                return output_path
            except Exception as ge:
                logger.warning(f"Could not apply grunge branding, falling back to studio badge: {ge}")

        # Fallback to studio plate
        if not label and episode_number is not None:
            label = f"EPISODE #{episode_number:02d}"

        if label:
            self.apply_badge_overlay(output_path, badge_text=label, hook_text=hook_text)

        if episode_number is not None:
            archive_path = archive_dir / f"episode_{episode_number:02d}.jpg"
            archive_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(output_path, archive_path)
            logger.info(f"Archived episode thumbnail to {archive_path}")

        logger.info(f"Custom 16:9 YouTube thumbnail generated successfully at: {output_path}")
        return output_path

    def generate_playlist_cover(
        self,
        playlist_title: str,
        subtitle: str = "Official Survival Walkthroughs",
        output_path: Optional[Path] = None,
        stitch_client: Optional[Any] = None,
    ) -> Path:
        """Generates a 1280x720 YouTube playlist cover using Google Stitch or local fallback."""
        from src.design.stitch_client import DesignAssetType, DesignSpec, StitchDesignClient

        target = output_path or (self.output_dir / "playlist_cover.png")
        client = stitch_client or StitchDesignClient()
        res = client.generate_design(
            DesignSpec(
                asset_type=DesignAssetType.PLAYLIST_COVER,
                title=playlist_title,
                subtitle=subtitle,
                expose_player_profile=False,
            ),
            output_dir=target.parent,
            allow_local_fallback=True,
        )
        if res and res.image_path != target and res.image_path.exists():
            shutil.copy2(res.image_path, target)
        return target
