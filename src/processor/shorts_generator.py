"""YouTube Shorts (9:16) auto-clipper and generator.

Extracts peak gameplay moments and renders optimized 1080x1920 vertical video
with blurred gameplay backdrop, centered high-def gameplay, and custom branding banners.
"""

import subprocess
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
from PIL import Image, ImageDraw, ImageFont

from src.logging_config import get_logger
from src.exceptions import VideoProcessingError

logger = get_logger(component="ShortsGenerator")


class ShortsGenerator:
    """Generates high-engagement 9:16 vertical YouTube Shorts from 16:9 gameplay footage."""

    def __init__(self, output_dir: Path = Path("data/shorts")) -> None:
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def create_shorts_overlay(
        self,
        output_png_path: Path,
        top_title: str = "LAST DAY ON EARTH",
        subtitle: str = "SURVIVAL INTENSIFIES",
        footer_text: str = "EPISODE • WATCH FULL VIDEO",
        episode_number: Optional[int] = None,
        urgency_badge: Optional[str] = None,
    ) -> Path:
        """Creates a high-contrast 1080x1920 transparent PNG overlay with branding and callouts."""
        img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # Header Banner background (top 420px)
        for y in range(420):
            alpha = int(240 * (1.0 - (y / 420.0) ** 2))
            draw.line([(0, y), (1080, y)], fill=(12, 14, 18, alpha))

        # Footer Banner background (bottom 400px)
        for y in range(1520, 1920):
            dist = (y - 1520) / 400.0
            alpha = int(235 * dist)
            draw.line([(0, y), (1080, y)], fill=(12, 14, 18, alpha))

        # Accent border lines separating gameplay box (gameplay is at y=656 to 1264)
        border_y_top = 654
        border_y_bottom = 1266
        draw.rectangle([0, border_y_top - 2, 1080, border_y_top + 1], fill=(220, 38, 38, 255))
        draw.rectangle([0, border_y_bottom - 1, 1080, border_y_bottom + 2], fill=(220, 38, 38, 255))

        # Load fonts (fallback to default if system font not available)
        def _get_font(size: int):
            for name in ["impact.ttf", "arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf", "arial.ttf"]:
                try:
                    return ImageFont.truetype(name, size)
                except Exception:
                    continue
            return ImageFont.load_default()

        font_urgency = _get_font(38)
        font_brand = _get_font(60)
        font_sub = _get_font(42)
        font_badge = _get_font(44)
        font_footer = _get_font(40)

        # 1. Render Instant Frame-1 Urgency Badge Banner (Top-most visual anchor)
        u_badge = (urgency_badge or "⚠️ WAIT FOR IT! ⚠️").upper().strip()
        bbox_u = draw.textbbox((0, 0), u_badge, font=font_urgency)
        uw = bbox_u[2] - bbox_u[0] + 44
        uh = bbox_u[3] - bbox_u[1] + 20
        ux = (1080 - uw) // 2
        uy = 80
        draw.rounded_rectangle([ux, uy, ux + uw, uy + uh], radius=10, fill=(220, 38, 38, 245), outline=(255, 235, 59, 240), width=3)
        draw.text((ux + 22, uy + 8), u_badge, fill=(255, 255, 255, 255), font=font_urgency)

        # 2. Render Header Brand Text
        brand_text = top_title.upper()
        bbox = draw.textbbox((0, 0), brand_text, font=font_brand)
        w = bbox[2] - bbox[0]
        # Text shadow
        draw.text(((1080 - w) // 2 + 3, 165 + 3), brand_text, fill=(0, 0, 0, 240), font=font_brand)
        draw.text(((1080 - w) // 2, 165), brand_text, fill=(255, 255, 255, 255), font=font_brand)

        # 3. Render Subtitle / Hook Text (High-contrast neon yellow)
        sub_text = subtitle.upper()
        bbox_sub = draw.textbbox((0, 0), sub_text, font=font_sub)
        w_sub = bbox_sub[2] - bbox_sub[0]
        draw.text(((1080 - w_sub) // 2 + 2, 248 + 2), sub_text, fill=(0, 0, 0, 220), font=font_sub)
        draw.text(((1080 - w_sub) // 2, 248), sub_text, fill=(255, 214, 0, 255), font=font_sub)

        # 4. Render Episode Badge if available
        if episode_number:
            badge_text = f"EPISODE #{episode_number}"
            bbox_b = draw.textbbox((0, 0), badge_text, font=font_badge)
            bw = bbox_b[2] - bbox_b[0] + 40
            bh = bbox_b[3] - bbox_b[1] + 20
            bx = (1080 - bw) // 2
            by = 325
            draw.rectangle([bx, by, bx + bw, by + bh], fill=(185, 28, 28, 230), outline=(255, 255, 255, 200), width=2)
            draw.text((bx + 20, by + 8), badge_text, fill=(255, 255, 255, 255), font=font_badge)

        # Render Footer Call-To-Action
        ft_text = footer_text.upper()
        bbox_ft = draw.textbbox((0, 0), ft_text, font=font_footer)
        w_ft = bbox_ft[2] - bbox_ft[0]
        btn_w = w_ft + 60
        btn_h = bbox_ft[3] - bbox_ft[1] + 30
        btn_x = (1080 - btn_w) // 2
        btn_y = 1680

        # CTA Button
        draw.rounded_rectangle(
            [btn_x, btn_y, btn_x + btn_w, btn_y + btn_h],
            radius=15,
            fill=(220, 38, 38, 240),
            outline=(255, 255, 255, 230),
            width=3,
        )
        draw.text((btn_x + 30, btn_y + 12), ft_text, fill=(255, 255, 255, 255), font=font_footer)

        # Bottom channel hint
        hint = "🔴 SUBSCRIBE FOR DAILY SURVIVAL"
        bbox_h = draw.textbbox((0, 0), hint, font=font_sub)
        wh = bbox_h[2] - bbox_h[0]
        draw.text(((1080 - wh) // 2, 1780), hint, fill=(209, 213, 219, 230), font=font_sub)

        output_png_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(output_png_path), format="PNG")
        logger.info(f"Generated Shorts overlay image at {output_png_path}")
        return output_png_path

    def auto_detect_highlight_start(self, events: List[Any], min_start: float = 30.0) -> float:
        """Finds the most intense gameplay event timestamp from detected game events."""
        if not events:
            return min_start

        keywords_priority = ["horde", "zombie", "attack", "bunker", "boss", "craft", "loot"]
        for kw in keywords_priority:
            for ev in events:
                desc = getattr(ev, "description", "").lower()
                st = getattr(ev, "start_time", 0.0)
                if kw in desc and st >= min_start:
                    return float(st)

        # Fallback to the first event after min_start
        for ev in events:
            st = getattr(ev, "start_time", 0.0)
            if st >= min_start:
                return float(st)

        return min_start

    def auto_detect_viral_moment(
        self,
        events: List[Any],
        min_start: float = 30.0,
        default_duration: float = 35.0,
    ) -> Dict[str, Any]:
        """Detects high-emotion viral moments (fails, near-death escapes, rare crate openings)."""
        if not events:
            return {
                "start_time": min_start,
                "duration": default_duration,
                "headline": "LAST DAY ON EARTH",
                "subtitle": "SURVIVAL INTENSIFIES",
                "hook_type": "standard_gameplay",
                "urgency_badge": "⚠️ WAIT FOR IT! ⚠️",
            }

        # Priority 1: High-stakes fail moments & intense combat panic
        fail_keywords = ["death", "dying", "frenzy giant", "alarm", "toxic spitter", "horde", "boss", "ambush"]
        for ev in events:
            desc = getattr(ev, "description", "").lower()
            st = getattr(ev, "start_time", 0.0)
            if any(k in desc for k in fail_keywords) and st >= min_start:
                return {
                    "start_time": float(st),
                    "duration": 30.0,
                    "headline": "DISASTER MOMENT?!",
                    "subtitle": "RED ZONE CLOSE CALL",
                    "hook_type": "fail_panic",
                    "urgency_badge": "⚠️ DO NOT MAKE THIS MISTAKE! ⚠️",
                }

        # Priority 2: Rare loot unboxings and bunker raids
        loot_keywords = ["red crate", "chest", "titanium", "transmission", "chopper gas tank", "c4", "alfa", "bunker"]
        for ev in events:
            desc = getattr(ev, "description", "").lower()
            st = getattr(ev, "start_time", 0.0)
            if any(k in desc for k in loot_keywords) and st >= min_start:
                return {
                    "start_time": float(st),
                    "duration": 35.0,
                    "headline": "RAREST LOOT DROP?!",
                    "subtitle": "OPENING RED CHEST",
                    "hook_type": "rare_loot",
                    "urgency_badge": "🔥 1 IN A MILLION DROP?! 🔥",
                }

        # Priority 3: General highlight
        st = self.auto_detect_highlight_start(events, min_start=min_start)
        return {
            "start_time": st,
            "duration": default_duration,
            "headline": "LAST DAY ON EARTH",
            "subtitle": "EPIC SURVIVAL MOMENT",
            "hook_type": "highlight",
            "urgency_badge": "🚨 WAIT FOR IT... 🚨",
        }

    def generate_short(
        self,
        input_video: Path,
        output_path: Path,
        start_time: float = 60.0,
        duration: float = 35.0,
        headline: str = "LAST DAY ON EARTH",
        subtitle: str = "BASE SURVIVAL INTENSIFIES",
        episode_number: Optional[int] = None,
        urgency_badge: Optional[str] = None,
    ) -> Path:
        """Renders a vertical 1080x1920 YouTube Short clip using FFmpeg."""
        if not input_video.exists():
            raise VideoProcessingError(
                operation="generate_short",
                root_cause=f"Source video not found: {input_video}",
                recovery_action="Ensure source gameplay video exists before generating Short.",
                file_path=str(input_video),
            )

        duration = min(duration, 58.0)  # YouTube Shorts hard cap
        overlay_png = self.output_dir / f"overlay_temp_{output_path.stem}.png"
        self.create_shorts_overlay(
            output_png_path=overlay_png,
            top_title=headline,
            subtitle=subtitle,
            footer_text="WATCH FULL EPISODE 🎬",
            episode_number=episode_number,
            urgency_badge=urgency_badge,
        )

        filter_graph = (
            "[0:v]split=2[bg][fg];"
            "[bg]scale=108:192,boxblur=2:2,scale=1080:1920:flags=bicubic,eq=brightness=-0.20[bgblur];"
            "[fg]scale=1080:608:force_original_aspect_ratio=decrease,pad=1080:608:(ow-iw)/2:(oh-ih)/2[fgscaled];"
            "[bgblur][fgscaled]overlay=0:656[composed];"
            "[composed][1:v]overlay=0:0[outv]"
        )

        output_path.parent.mkdir(parents=True, exist_ok=True)

        cmd = [
            "ffmpeg",
            "-y",
            "-ss", str(start_time),
            "-t", str(duration),
            "-i", str(input_video),
            "-i", str(overlay_png),
            "-filter_complex", filter_graph,
            "-map", "[outv]",
            "-map", "0:a?",
            "-avoid_negative_ts", "make_zero",
            "-c:v", "libx264",
            "-preset", "faster",
            "-crf", "22",
            "-c:a", "aac",
            "-b:a", "192k",
            str(output_path),
        ]

        logger.info(f"Rendering YouTube Short: {output_path} (Start: {start_time}s, Duration: {duration}s)")
        result = subprocess.run(cmd, capture_output=True, text=True)

        # Cleanup overlay image
        if overlay_png.exists():
            overlay_png.unlink()

        if result.returncode != 0:
            logger.error(f"FFmpeg Shorts rendering failed: {result.stderr}")
            raise VideoProcessingError(
                operation="render_short",
                root_cause=result.stderr[-500:] if result.stderr else "Unknown FFmpeg error",
                recovery_action="Check FFmpeg installation and video codec compatibility.",
                file_path=str(input_video),
            )

        logger.info(f"Successfully generated YouTube Short: {output_path}")
        return output_path

    def build_shorts_metadata(
        self,
        headline: str,
        subtitle: str,
        episode_number: Optional[int] = None,
        main_video_url: Optional[str] = None,
        playlist_url: Optional[str] = None,
        publish_at: Optional[str] = None,
        privacy_status: str = "scheduled",
        playlist_title: Optional[str] = "Last Day on Earth: Survival — Shorts",
    ) -> Any:
        """Constructs optimized YouTube Shorts publishing metadata with CTA links back to the full episode."""
        from src.publisher.youtube_client import VideoPublishMetadata

        ep_tag = f" - Ep #{episode_number}" if episode_number else ""
        raw_title = f"{headline.strip()}{ep_tag} | LDoE Survival #Shorts"
        # Strictly clamp title <= 100 chars (YouTube max title limit is 100 characters)
        if len(raw_title) > 100:
            allowed_len = 100 - len(f"{ep_tag} | LDoE Survival #Shorts")
            raw_title = f"{headline.strip()[:allowed_len].strip()}{ep_tag} | LDoE Survival #Shorts"

        desc_lines = [
            f"🔥 {headline.upper()}: {subtitle}",
            "",
        ]
        if main_video_url and "youtu" in str(main_video_url):
            ep_ref = f"Episode #{episode_number}" if episode_number else "full walkthrough"
            desc_lines.append(f"🎬 Watch the FULL {ep_ref} here:")
            desc_lines.append(f"👉 {main_video_url}")
            desc_lines.append("")

        if playlist_url:
            desc_lines.append("🏆 Watch the Entire Survival Series Playlist:")
            desc_lines.append(f"👉 {playlist_url}")
            desc_lines.append("")

        desc_lines.extend([
            "🔴 Subscribe for daily Last Day on Earth survival guides and base builds!",
            "",
            "#Shorts #LastDayOnEarth #LDoE #SurvivalGaming #ZombieSurvival #ShortsFeed",
        ])

        description = "\n".join(desc_lines)
        tags = [
            "Shorts",
            "Last Day on Earth",
            "LDoE",
            "Last Day on Earth Survival",
            "Survival Gaming",
            "Zombie Survival",
            "Mobile Gaming",
            "ShortsFeed",
        ]

        actual_privacy = "private" if publish_at else privacy_status

        return VideoPublishMetadata(
            title=raw_title,
            description=description,
            tags=tags,
            category_id="20",
            privacy_status=actual_privacy,
            episode_number=episode_number,
            publish_at=publish_at,
            playlist_title=playlist_title,
        )

    def extract_and_render_companion_short(
        self,
        source_video_path: Path,
        output_path: Optional[Path] = None,
        events: Optional[List[Any]] = None,
        episode_number: Optional[int] = None,
        duration: float = 35.0,
    ) -> Tuple[Path, Dict[str, Any]]:
        """Extracts the peak viral moment from the source video and renders a 9:16 vertical Short."""
        if not source_video_path.exists():
            raise VideoProcessingError(
                operation="extract_and_render_companion_short",
                root_cause=f"Source video not found: {source_video_path}",
                recovery_action="Ensure source video is rendered before extracting Short.",
                file_path=str(source_video_path),
            )

        viral_info = self.auto_detect_viral_moment(events=events, min_start=30.0, default_duration=duration)
        start_time = float(viral_info.get("start_time", 30.0))
        clip_duration = float(viral_info.get("duration", duration))
        headline = str(viral_info.get("headline", "LAST DAY ON EARTH"))
        subtitle = str(viral_info.get("subtitle", "SURVIVAL INTENSIFIES"))

        if not output_path:
            ep_tag = f"_ep{episode_number}" if episode_number else ""
            target_output = self.output_dir / f"short{ep_tag}_{source_video_path.stem}.mp4"
        else:
            target_output = output_path

        rendered_short = self.generate_short(
            input_video=source_video_path,
            output_path=target_output,
            start_time=start_time,
            duration=clip_duration,
            headline=headline,
            subtitle=subtitle,
            episode_number=episode_number,
            urgency_badge=viral_info.get("urgency_badge"),
        )

        return rendered_short, viral_info
