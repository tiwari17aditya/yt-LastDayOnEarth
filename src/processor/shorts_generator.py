"""YouTube Shorts (9:16) auto-clipper and generator.

Extracts peak gameplay moments and renders optimized 1080x1920 vertical video
with blurred gameplay backdrop, centered high-def gameplay, and custom branding banners.
"""

import re
import subprocess
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
from PIL import Image, ImageDraw, ImageFont

from src.logging_config import get_logger
from src.exceptions import VideoProcessingError

logger = get_logger(component="ShortsGenerator")


class ShortsGenerator:
    """Generates high-engagement 9:16 vertical YouTube Shorts from 16:9 gameplay footage."""

    # Standard 9:16 YouTube Shorts canvas & Mobile/Tablet UI Safe Zone coordinates
    CANVAS_WIDTH: int = 1080
    CANVAS_HEIGHT: int = 1920
    SAFE_TOP_Y: int = 210       # Clears notch, status bar, & YouTube top nav on mobile/tablet
    SAFE_BOTTOM_Y: int = 1340   # Clears YouTube channel name, Subscribe, title/description, & bottom bar
    SAFE_RIGHT_X: int = 890     # Clears right-side Like/Dislike/Comment/Share icon stack in lower zone
    GAMEPLAY_Y: int = 486       # Centered cleanly inside [SAFE_TOP_Y, SAFE_BOTTOM_Y]
    GAMEPLAY_WIDTH: int = 1080
    GAMEPLAY_HEIGHT: int = 608  # True unstretched 16:9 aspect ratio (1080x608)

    def __init__(self, output_dir: Path = Path("data/shorts")) -> None:
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _strip_unsupported_emojis(text: str) -> str:
        """Remove non-ASCII symbol/emoji characters that render as tofu boxes in standard fonts."""
        cleaned = re.sub(r"[^\x20-\x7E]", "", text or "")
        return re.sub(r"\s+", " ", cleaned).strip()

    @staticmethod
    def _get_font(size: int):
        """Load bold display font with cross-platform fallback."""
        for name in ["impact.ttf", "arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf", "arial.ttf"]:
            try:
                return ImageFont.truetype(name, size)
            except Exception:
                continue
        return ImageFont.load_default()

    def _fit_font_and_text(
        self, draw: ImageDraw.ImageDraw, text: str, base_size: int, max_width: int, min_size: int = 24
    ) -> Tuple[Any, str, int, int]:
        """Scale font size down cleanly so headline/CTA text never overflows horizontal bounds."""
        clean = self._strip_unsupported_emojis(text).upper() or "LAST DAY ON EARTH"
        for size in range(base_size, min_size - 1, -2):
            font = self._get_font(size)
            bbox = draw.textbbox((0, 0), clean, font=font)
            w = bbox[2] - bbox[0]
            h = bbox[3] - bbox[1]
            if w <= max_width:
                return font, clean, w, h
        font = self._get_font(min_size)
        bbox = draw.textbbox((0, 0), clean, font=font)
        return font, clean, bbox[2] - bbox[0], bbox[3] - bbox[1]

    def create_shorts_overlay(
        self,
        output_png_path: Path,
        top_title: str = "LAST DAY ON EARTH",
        subtitle: str = "SURVIVAL INTENSIFIES",
        footer_text: str = "WATCH FULL EPISODE",
        episode_number: Optional[int] = None,
        urgency_badge: Optional[str] = None,
    ) -> Path:
        """Creates a 1080x1920 transparent PNG overlay respecting Mobile & Tablet YouTube Shorts Safe Zones."""
        W, H = self.CANVAS_WIDTH, self.CANVAS_HEIGHT
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # Top backdrop gradient (y=0 to GAMEPLAY_Y) for legible header without obscuring gameplay
        header_bottom = self.GAMEPLAY_Y
        for y in range(header_bottom):
            progress = y / float(header_bottom)
            alpha = int(235 - 75 * (progress ** 1.5))
            draw.line([(0, y), (W, y)], fill=(10, 12, 16, alpha))

        # Bottom backdrop gradient (y=GAMEPLAY_Y+GAMEPLAY_HEIGHT to 1920):
        # Enhances readability of both our CTA (y=1130..1290) and YouTube's native Channel Name + Description (y>=1340)
        footer_top = self.GAMEPLAY_Y + self.GAMEPLAY_HEIGHT
        footer_span = H - footer_top
        for y in range(footer_top, H):
            dist = (y - footer_top) / float(footer_span)
            alpha = int(130 + 115 * (dist ** 0.85))
            draw.line([(0, y), (W, y)], fill=(10, 12, 16, alpha))

        # Accent border lines framing the centered 16:9 gameplay box (y=486..1094)
        border_y_top = self.GAMEPLAY_Y - 2
        border_y_bottom = self.GAMEPLAY_Y + self.GAMEPLAY_HEIGHT
        draw.rectangle([0, border_y_top - 2, W, border_y_top + 1], fill=(220, 38, 38, 255))
        draw.rectangle([0, border_y_bottom, W, border_y_bottom + 3], fill=(220, 38, 38, 255))

        # ------------------------------------------------------------------
        # UPPER SAFE ZONE (y = SAFE_TOP_Y [210] to GAMEPLAY_Y [486])
        # ------------------------------------------------------------------
        # 1. Urgency Badge Pill with crisp drawn vector accent (no emoji tofu boxes)
        raw_badge = urgency_badge or "WAIT FOR IT!"
        font_u, u_badge, uw_text, uh_text = self._fit_font_and_text(draw, raw_badge, 32, max_width=820)
        bbox_u = draw.textbbox((0, 0), u_badge, font=font_u)
        dot_pad = 30
        uw = uw_text + 52 + dot_pad
        uh = max(uh_text + 22, 48)
        ux = (W - uw) // 2
        uy = self.SAFE_TOP_Y + 6  # y = 216 (strictly inside Mobile/Tablet Safe Zone)
        draw.rounded_rectangle(
            [ux, uy, ux + uw, uy + uh],
            radius=10,
            fill=(220, 38, 38, 245),
            outline=(255, 214, 0, 245),
            width=3,
        )
        # Draw crisp gold accent diamond/dot on left inside badge
        cx, cy = ux + 26, uy + uh // 2
        draw.polygon([(cx, cy - 9), (cx + 9, cy), (cx, cy + 9), (cx - 9, cy)], fill=(255, 214, 0, 255))
        draw.text(
            (ux + 46 - bbox_u[0], uy + (uh - uh_text) // 2 - bbox_u[1]),
            u_badge,
            fill=(255, 255, 255, 255),
            font=font_u,
        )

        # 2. Render Header Brand / Hook Text (y = 278)
        font_brand, brand_text, w_brand, _ = self._fit_font_and_text(draw, top_title, 54, max_width=940)
        brand_y = uy + uh + 14
        draw.text(((W - w_brand) // 2 + 3, brand_y + 3), brand_text, fill=(0, 0, 0, 240), font=font_brand)
        draw.text(((W - w_brand) // 2, brand_y), brand_text, fill=(255, 255, 255, 255), font=font_brand)

        # 3. Render Subtitle / Hook Text (y = 346, high-contrast neon yellow)
        font_sub, sub_text, w_sub, _ = self._fit_font_and_text(draw, subtitle, 38, max_width=940)
        sub_y = brand_y + 66
        draw.text(((W - w_sub) // 2 + 2, sub_y + 2), sub_text, fill=(0, 0, 0, 225), font=font_sub)
        draw.text(((W - w_sub) // 2, sub_y), sub_text, fill=(255, 214, 0, 255), font=font_sub)

        # 4. Render Episode Badge cleanly above gameplay border (y = 406..458)
        if episode_number:
            font_badge = self._get_font(36)
            badge_text = f"EPISODE #{episode_number}"
            bbox_b = draw.textbbox((0, 0), badge_text, font=font_badge)
            bw_t = bbox_b[2] - bbox_b[0]
            bh_t = bbox_b[3] - bbox_b[1]
            bw = bw_t + 38
            bh = bh_t + 20
            bx = (W - bw) // 2
            by = sub_y + 56
            draw.rounded_rectangle(
                [bx, by, bx + bw, by + bh],
                radius=8,
                fill=(185, 28, 28, 235),
                outline=(255, 255, 255, 220),
                width=2,
            )
            draw.text(
                (bx + 19 - bbox_b[0], by + (bh - bh_t) // 2 - bbox_b[1]),
                badge_text,
                fill=(255, 255, 255, 255),
                font=font_badge,
            )

        # ------------------------------------------------------------------
        # LOWER SAFE ZONE (y = footer_top [1094] to SAFE_BOTTOM_Y [1340])
        # Positioned ABOVE YouTube's Channel Name, Subscribe, & Description UI,
        # and clamped left of x = SAFE_RIGHT_X (890) to avoid Like/Comment icons.
        # ------------------------------------------------------------------
        font_footer, ft_text, w_ft, h_ft = self._fit_font_and_text(draw, footer_text, 36, max_width=700)
        bbox_ft = draw.textbbox((0, 0), ft_text, font=font_footer)
        icon_space = 34
        btn_w = w_ft + 64 + icon_space
        btn_h = max(h_ft + 30, 64)
        btn_x = min((W - btn_w) // 2, self.SAFE_RIGHT_X - btn_w)
        btn_y = footer_top + 42  # y = 1136

        draw.rounded_rectangle(
            [btn_x, btn_y, btn_x + btn_w, btn_y + btn_h],
            radius=14,
            fill=(220, 38, 38, 245),
            outline=(255, 255, 255, 240),
            width=3,
        )
        # Draw crisp vector play triangle (replaces broken emoji glyph)
        tri_x = btn_x + 28
        tri_cy = btn_y + btn_h // 2
        draw.polygon(
            [(tri_x, tri_cy - 10), (tri_x + 18, tri_cy), (tri_x, tri_cy + 10)],
            fill=(255, 255, 255, 255),
        )
        draw.text(
            (btn_x + 28 + icon_space - bbox_ft[0], btn_y + (btn_h - h_ft) // 2 - bbox_ft[1]),
            ft_text,
            fill=(255, 255, 255, 255),
            font=font_footer,
        )

        # Channel retention hint directly beneath CTA, still cleanly above y=1340
        font_hint, hint_text, w_hint, h_hint = self._fit_font_and_text(
            draw, "SUBSCRIBE FOR DAILY SURVIVAL", 32, max_width=760
        )
        bbox_h = draw.textbbox((0, 0), hint_text, font=font_hint)
        dot_gap = 26
        total_hint_w = w_hint + dot_gap
        hint_x = min((W - total_hint_w) // 2, self.SAFE_RIGHT_X - total_hint_w)
        hint_y = btn_y + btn_h + 22  # y ~ 1222..1265 (< SAFE_BOTTOM_Y 1340)
        dot_cy = hint_y + bbox_h[1] + h_hint // 2
        draw.ellipse([hint_x, dot_cy - 8, hint_x + 16, dot_cy + 8], fill=(239, 68, 68, 255))
        draw.text((hint_x + dot_gap - bbox_h[0], hint_y), hint_text, fill=(229, 231, 235, 245), font=font_hint)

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
            footer_text="WATCH FULL EPISODE",
            episode_number=episode_number,
            urgency_badge=urgency_badge,
        )

        w, h = self.CANVAS_WIDTH, self.CANVAS_HEIGHT
        gw, gh = self.GAMEPLAY_WIDTH, self.GAMEPLAY_HEIGHT
        gy = self.GAMEPLAY_Y

        # Preserve true square pixels (SAR 1:1, DAR 9:16) throughout all scale/crop stages
        # so YouTube and mobile/tablet players never stretch the vertical 1080x1920 output.
        filter_graph = (
            f"[0:v]scale=trunc(iw*sar/2)*2:ih,setsar=1,split=2[bg][fg];"
            f"[bg]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,"
            f"scale=108:192,boxblur=3:2,scale={w}:{h}:flags=bicubic,setsar=1,eq=brightness=-0.22[bgblur];"
            f"[fg]scale={gw}:{gh}:force_original_aspect_ratio=decrease,format=rgba,"
            f"pad={gw}:{gh}:(ow-iw)/2:(oh-ih)/2:color=0x00000000,setsar=1[fgscaled];"
            f"[bgblur][fgscaled]overlay=0:{gy}[composed];"
            f"[composed][1:v]overlay=0:0,setsar=1,format=yuv420p[outv]"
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
            "-aspect", "9:16",
            "-pix_fmt", "yuv420p",
            "-c:v", "libx264",
            "-preset", "faster",
            "-crf", "22",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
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
