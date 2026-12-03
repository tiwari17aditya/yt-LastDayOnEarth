"""Non-intrusive in-video Like & Subscribe reminder toast generator.

Generates sleek 1920x1080 transparent lower-left callout cards with crisp vector
icons (no emoji tofu glyphs) displayed briefly at strategic retention points
(default 25% and 70% runtime) to lift viewer Like & Subscribe conversion.
"""

from pathlib import Path
from typing import List, Tuple
from PIL import Image, ImageDraw, ImageFont

from src.logging_config import get_logger

logger = get_logger(component="LikePromptGenerator")


class LikePromptGenerator:
    """Creates non-intrusive 1080p overlay toasts prompting Likes & Subscriptions."""

    CANVAS_WIDTH: int = 1920
    CANVAS_HEIGHT: int = 1080

    @staticmethod
    def _get_font(size: int):
        for name in ["arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf", "impact.ttf", "arial.ttf"]:
            try:
                return ImageFont.truetype(name, size)
            except Exception:
                continue
        return ImageFont.load_default()

    @staticmethod
    def compute_trigger_windows(
        video_duration: float,
        show_duration: float = 4.5,
    ) -> List[Tuple[float, float]]:
        """Computes brief display windows spaced cleanly away from intro & outro."""
        if video_duration < 20.0 or show_duration <= 0.0:
            return []

        windows: List[Tuple[float, float]] = []
        max_end = max(12.0, video_duration - 12.0)

        if video_duration < 60.0:
            start = min(max(10.0, round(video_duration * 0.35, 1)), max_end)
            end = min(round(start + show_duration, 1), video_duration - 2.0)
            if end > start:
                windows.append((start, end))
            return windows

        # Long-form episodes: 2 brief appearances at 25% and 70% progress
        for ratio in (0.25, 0.70):
            start = round(max(15.0, min(video_duration * ratio, max_end)), 1)
            end = round(min(start + show_duration, video_duration - 4.0), 1)
            if end - start >= 1.5:
                windows.append((start, end))
        return windows

    @staticmethod
    def build_ffmpeg_enable_expr(windows: List[Tuple[float, float]]) -> str:
        """Converts trigger windows into an FFmpeg overlay `enable=` expression."""
        if not windows:
            return "0"
        return "+".join([f"between(t,{s:.2f},{e:.2f})" for s, e in windows])

    def create_like_toast_overlay(
        self,
        output_png_path: Path,
        headline: str = "ENJOYING THE SURVIVAL RUN?",
        cta_text: str = "HIT LIKE & SUBSCRIBE!",
    ) -> Path:
        """Renders a 1920x1080 transparent PNG toast positioned in the safe lower-left corner."""
        W, H = self.CANVAS_WIDTH, self.CANVAS_HEIGHT
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        font_title = self._get_font(22)
        font_cta = self._get_font(26)

        clean_head = headline.upper().strip()
        clean_cta = cta_text.upper().strip()

        b_head = draw.textbbox((0, 0), clean_head, font=font_title)
        b_cta = draw.textbbox((0, 0), clean_cta, font=font_cta)
        text_w = max(b_head[2] - b_head[0], b_cta[2] - b_cta[0])

        # Toast geometry: lower-left safe zone above YouTube progress bar (y=892..978)
        icon_zone_w = 68
        card_w = icon_zone_w + text_w + 52
        card_h = 84
        card_x = 48
        card_y = H - 104 - card_h  # y = 892

        # Dark frosted glass card with red accent left bar and gold outline
        draw.rounded_rectangle(
            [card_x, card_y, card_x + card_w, card_y + card_h],
            radius=14,
            fill=(14, 17, 23, 228),
            outline=(255, 214, 0, 220),
            width=2,
        )
        draw.rounded_rectangle(
            [card_x, card_y, card_x + 8, card_y + card_h],
            radius=4,
            fill=(220, 38, 38, 255),
        )

        # Crisp vector Thumbs-Up badge circle on left (no broken emoji glyph)
        cx, cy = card_x + 40, card_y + card_h // 2
        draw.ellipse([cx - 22, cy - 22, cx + 22, cy + 22], fill=(220, 38, 38, 245))
        # Vector thumbs-up silhouette
        # Cuff
        draw.rectangle([cx - 10, cy - 2, cx - 5, cy + 10], fill=(255, 255, 255, 255))
        # Fist + raised thumb
        draw.polygon(
            [
                (cx - 3, cy - 2),
                (cx + 1, cy - 12),
                (cx + 5, cy - 12),
                (cx + 4, cy - 3),
                (cx + 11, cy - 3),
                (cx + 11, cy + 9),
                (cx - 3, cy + 9),
            ],
            fill=(255, 255, 255, 255),
        )

        text_x = card_x + icon_zone_w + 8
        head_y = card_y + 15 - b_head[1]
        cta_y = card_y + 44 - b_cta[1]

        draw.text((text_x, head_y), clean_head, fill=(209, 213, 219, 255), font=font_title)
        draw.text((text_x, cta_y), clean_cta, fill=(255, 214, 0, 255), font=font_cta)

        output_png_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(output_png_path), format="PNG")
        logger.info(f"Generated in-video Like & Subscribe toast overlay: {output_png_path}")
        return output_png_path
