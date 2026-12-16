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
    ZOOM_GAMEPLAY_Y: int = 470
    ZOOM_GAMEPLAY_HEIGHT: int = 640  # Mild ~12% center zoom keeping HUD & survivor sharper on phone

    def __init__(
        self,
        output_dir: Path = Path("data/shorts"),
        tracker_path: Optional[Path] = None,
    ) -> None:
        self.output_dir = output_dir
        self._explicit_tracker = tracker_path is not None
        self.tracker_path = tracker_path if tracker_path is not None else Path("data/shorts_tracker.json")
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
        crop_mode: str = "fit",
    ) -> Path:
        """Creates a 1080x1920 transparent PNG overlay respecting Mobile & Tablet YouTube Shorts Safe Zones."""
        W, H = self.CANVAS_WIDTH, self.CANVAS_HEIGHT
        is_zoom = (crop_mode or "fit").lower().strip() == "zoom"
        gameplay_y = self.ZOOM_GAMEPLAY_Y if is_zoom else self.GAMEPLAY_Y
        gameplay_h = self.ZOOM_GAMEPLAY_HEIGHT if is_zoom else self.GAMEPLAY_HEIGHT

        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # Top backdrop gradient (y=0 to gameplay_y) for legible header without obscuring gameplay
        for y in range(gameplay_y):
            progress = y / float(gameplay_y)
            alpha = int(235 - 75 * (progress ** 1.5))
            draw.line([(0, y), (W, y)], fill=(10, 12, 16, alpha))

        # Bottom backdrop gradient (gameplay bottom to 1920):
        # Enhances readability of burned-in captions (y=1100..1180), CTA pill (y=1186..1250),
        # and YouTube's native Channel Name + Subscribe + Description overlay (y>=1340)
        footer_top = gameplay_y + gameplay_h
        footer_span = H - footer_top
        for y in range(footer_top, H):
            dist = (y - footer_top) / float(footer_span)
            alpha = int(130 + 115 * (dist ** 0.85))
            draw.line([(0, y), (W, y)], fill=(10, 12, 16, alpha))

        # Accent border lines framing the centered gameplay box
        border_y_top = gameplay_y - 2
        border_y_bottom = footer_top
        draw.rectangle([0, border_y_top - 2, W, border_y_top + 1], fill=(220, 38, 38, 255))
        draw.rectangle([0, border_y_bottom, W, border_y_bottom + 3], fill=(220, 38, 38, 255))

        # ------------------------------------------------------------------
        # UPPER SAFE ZONE (y = SAFE_TOP_Y [210] to gameplay_y)
        # ------------------------------------------------------------------
        # 1. Urgency Badge Pill with crisp drawn vector accent (no emoji tofu boxes)
        raw_badge = urgency_badge or "WAIT FOR IT!"
        font_u, u_badge, uw_text, uh_text = self._fit_font_and_text(draw, raw_badge, 30, max_width=820)
        bbox_u = draw.textbbox((0, 0), u_badge, font=font_u)
        dot_pad = 30
        uw = uw_text + 52 + dot_pad
        uh = max(uh_text + 20, 44)
        ux = (W - uw) // 2
        uy = self.SAFE_TOP_Y + 4  # y = 214 (strictly inside Mobile/Tablet Safe Zone)
        draw.rounded_rectangle(
            [ux, uy, ux + uw, uy + uh],
            radius=10,
            fill=(220, 38, 38, 245),
            outline=(255, 214, 0, 245),
            width=3,
        )
        cx, cy = ux + 26, uy + uh // 2
        draw.polygon([(cx, cy - 9), (cx + 9, cy), (cx, cy + 9), (cx - 9, cy)], fill=(255, 214, 0, 255))
        draw.text(
            (ux + 46 - bbox_u[0], uy + (uh - uh_text) // 2 - bbox_u[1]),
            u_badge,
            fill=(255, 255, 255, 255),
            font=font_u,
        )

        # 2. Render Header Brand / Hook Text
        font_brand, brand_text, w_brand, _ = self._fit_font_and_text(draw, top_title, 52, max_width=940)
        brand_y = uy + uh + 10
        draw.text(((W - w_brand) // 2 + 3, brand_y + 3), brand_text, fill=(0, 0, 0, 240), font=font_brand)
        draw.text(((W - w_brand) // 2, brand_y), brand_text, fill=(255, 255, 255, 255), font=font_brand)

        # 3. Render Subtitle / Hook Text (high-contrast neon yellow)
        font_sub, sub_text, w_sub, _ = self._fit_font_and_text(draw, subtitle, 36, max_width=940)
        sub_y = brand_y + 60
        draw.text(((W - w_sub) // 2 + 2, sub_y + 2), sub_text, fill=(0, 0, 0, 225), font=font_sub)
        draw.text(((W - w_sub) // 2, sub_y), sub_text, fill=(255, 214, 0, 255), font=font_sub)

        # 4. Render Episode Badge cleanly above gameplay border
        if episode_number:
            font_badge = self._get_font(34)
            badge_text = f"EPISODE #{episode_number}"
            bbox_b = draw.textbbox((0, 0), badge_text, font=font_badge)
            bw_t = bbox_b[2] - bbox_b[0]
            bh_t = bbox_b[3] - bbox_b[1]
            bw = bw_t + 36
            bh = bh_t + 18
            bx = (W - bw) // 2
            by = min(sub_y + 50, gameplay_y - bh - 12)
            draw.rounded_rectangle(
                [bx, by, bx + bw, by + bh],
                radius=8,
                fill=(185, 28, 28, 235),
                outline=(255, 255, 255, 220),
                width=2,
            )
            draw.text(
                (bx + 18 - bbox_b[0], by + (bh - bh_t) // 2 - bbox_b[1]),
                badge_text,
                fill=(255, 255, 255, 255),
                font=font_badge,
            )

        # ------------------------------------------------------------------
        # LOWER SAFE ZONE (footer_top to SAFE_BOTTOM_Y [1340])
        # Reserves footer_top+6 .. footer_top+82 for burned-in Shorts captions,
        # places CTA pill cleanly below captions and ABOVE YouTube Channel Name/Desc,
        # and clamps right edge <= SAFE_RIGHT_X (890) away from Like/Comment stack.
        # ------------------------------------------------------------------
        font_footer, ft_text, w_ft, h_ft = self._fit_font_and_text(draw, footer_text, 34, max_width=700)
        bbox_ft = draw.textbbox((0, 0), ft_text, font=font_footer)
        icon_space = 34
        btn_w = w_ft + 60 + icon_space
        btn_h = max(h_ft + 28, 60)
        btn_x = min((W - btn_w) // 2, self.SAFE_RIGHT_X - btn_w)
        btn_y = footer_top + 92  # fit: y=1186..1246, zoom: y=1202..1262 (clears caption strip above)

        draw.rounded_rectangle(
            [btn_x, btn_y, btn_x + btn_w, btn_y + btn_h],
            radius=14,
            fill=(220, 38, 38, 245),
            outline=(255, 255, 255, 240),
            width=3,
        )
        tri_x = btn_x + 26
        tri_cy = btn_y + btn_h // 2
        draw.polygon(
            [(tri_x, tri_cy - 10), (tri_x + 18, tri_cy), (tri_x, tri_cy + 10)],
            fill=(255, 255, 255, 255),
        )
        draw.text(
            (btn_x + 26 + icon_space - bbox_ft[0], btn_y + (btn_h - h_ft) // 2 - bbox_ft[1]),
            ft_text,
            fill=(255, 255, 255, 255),
            font=font_footer,
        )

        # Channel retention hint directly beneath CTA, strictly < SAFE_BOTTOM_Y (1340)
        font_hint, hint_text, w_hint, h_hint = self._fit_font_and_text(
            draw, "SUBSCRIBE FOR DAILY SURVIVAL", 30, max_width=760
        )
        bbox_h = draw.textbbox((0, 0), hint_text, font=font_hint)
        dot_gap = 24
        total_hint_w = w_hint + dot_gap
        hint_x = min((W - total_hint_w) // 2, self.SAFE_RIGHT_X - total_hint_w)
        hint_y = btn_y + btn_h + 16  # fit: 1262..1294, zoom: 1278..1310 (< 1340)
        dot_cy = hint_y + bbox_h[1] + h_hint // 2
        draw.ellipse([hint_x, dot_cy - 7, hint_x + 14, dot_cy + 7], fill=(239, 68, 68, 255))
        draw.text((hint_x + dot_gap - bbox_h[0], hint_y), hint_text, fill=(229, 231, 235, 245), font=font_hint)

        output_png_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(output_png_path), format="PNG")
        logger.info(f"Generated Shorts overlay image at {output_png_path}")
        return output_png_path

    def _get_recent_short_headlines(self, limit: int = 12) -> List[str]:
        """Reads recently generated Shorts headlines/titles from shorts_tracker.json to avoid repetition."""
        if not self.tracker_path or not self.tracker_path.exists():
            return []
        try:
            import json
            data = json.loads(self.tracker_path.read_text(encoding="utf-8"))
            shorts = data.get("shorts", [])
            return [str(s.get("title", "")).upper() for s in shorts[-limit:] if s.get("title")]
        except Exception:
            return []

    @staticmethod
    def _pick_non_repetitive_variant(
        variants: List[Dict[str, str]],
        recent_headlines: List[str],
        exclude_headlines: Optional[List[str]] = None,
    ) -> Dict[str, str]:
        """Selects the first headline variant not recently published or excluded in this run."""
        blocked = " | ".join(recent_headlines + [h.upper() for h in (exclude_headlines or [])])
        for v in variants:
            head_up = v["headline"].upper()
            if head_up not in blocked:
                return v
        return variants[len(recent_headlines) % len(variants)]

    def create_shorts_captions_ass(
        self,
        output_ass_path: Path,
        start_time: float,
        duration: float,
        caption_cues: Optional[List[Any]] = None,
        events: Optional[List[Any]] = None,
        headline: str = "",
        subtitle: str = "",
        crop_mode: str = "fit",
    ) -> Optional[Path]:
        """Generates bold 1080x1920 ASS captions placed cleanly inside the Mobile/Tablet safe zone."""
        end_window = start_time + duration
        entries: List[Tuple[float, float, str]] = []

        def _clean_phrase(raw: str) -> str:
            txt = re.sub(r"\badistar656\b", "survivor", raw or "", flags=re.IGNORECASE)
            txt = self._strip_unsupported_emojis(txt)
            return txt.upper().strip()

        def _chunk_phrase(text: str, max_chars: int = 34) -> List[str]:
            words = text.split()
            if not words:
                return []
            chunks, cur = [], []
            for w in words:
                cand = " ".join(cur + [w])
                if len(cand) > max_chars and cur:
                    chunks.append(" ".join(cur))
                    cur = [w]
                else:
                    cur.append(w)
            if cur:
                chunks.append(" ".join(cur))
            return chunks

        # 1. Extract spoken commentary phrases overlapping [start_time, end_window]
        # Uses exact WordBoundary timings via CommentaryEngine.chunk_cue_to_phrases when present.
        if caption_cues:
            from src.audio.commentary_engine import CommentaryEngine
            for cue in caption_cues:
                c_start = float(getattr(cue, "start_time", 0.0))
                c_dur = float(getattr(cue, "duration", 0.0) or 0.0)
                if c_dur <= 0:
                    c_dur = max(3.0, len(getattr(cue, "text", "").split()) * 0.38)
                c_end = c_start + c_dur
                if c_end <= start_time or c_start >= end_window:
                    continue

                w_timings = getattr(cue, "word_timings", None) or []
                if w_timings:
                    raw_phrases = CommentaryEngine.chunk_cue_to_phrases(cue, max_words=5, max_chars=30)
                    for abs_s, abs_e, raw_txt in raw_phrases:
                        rel_s = max(0.0, abs_s - start_time)
                        rel_e = min(duration, abs_e - start_time)
                        if rel_e - rel_s >= 0.25:
                            clean_txt = _clean_phrase(raw_txt)
                            if clean_txt:
                                entries.append((round(rel_s, 3), round(rel_e, 3), clean_txt))
                else:
                    rel_s = max(0.0, c_start - start_time)
                    rel_e = min(duration, c_end - start_time)
                    if rel_e - rel_s < 0.6:
                        continue
                    cleaned = _clean_phrase(getattr(cue, "text", ""))
                    chunks = _chunk_phrase(cleaned)
                    if chunks:
                        total_chars = max(1, sum(len(ch) for ch in chunks))
                        cursor = rel_s
                        for ch in chunks:
                            slice_d = (rel_e - rel_s) * (len(ch) / float(total_chars))
                            entries.append((round(cursor, 3), round(cursor + slice_d, 3), ch))
                            cursor += slice_d

        # 2. Fallback to event highlights + punchy narrative hooks if commentary cues weren't active in window
        if not entries:
            if headline:
                entries.append((0.0, min(3.0, duration), _clean_phrase(headline)))
            if subtitle and duration > 3.5:
                entries.append((3.2, min(6.5, duration), _clean_phrase(subtitle)))
            if events:
                cursor = 7.0
                for ev in events:
                    desc = _clean_phrase(getattr(ev, "description", ""))
                    if desc and cursor < duration - 4.0:
                        entries.append((round(cursor, 2), round(min(duration - 3.5, cursor + 3.2), 2), desc))
                        cursor += 3.8
            if duration >= 10.0:
                entries.append((round(duration - 3.5, 2), round(duration - 0.2, 2), "WATCH FULL EPISODE NOW!"))

        if not entries:
            return None

        is_zoom = (crop_mode or "fit").lower().strip() == "zoom"
        # Place caption baseline just above the CTA button inside the safe viewport:
        # fit CTA y=1186 -> anchor caption bottom at y=1174 -> MarginV = 1920 - 1174 = 746
        # zoom CTA y=1202 -> anchor caption bottom at y=1190 -> MarginV = 1920 - 1190 = 730
        margin_v = 730 if is_zoom else 746

        def _fmt_ass(sec: float) -> str:
            sec = max(0.0, sec)
            hrs = int(sec // 3600)
            mins = int((sec % 3600) // 60)
            rem = sec % 60
            return f"{hrs:01d}:{mins:02d}:{rem:05.2f}"

        ass_lines = [
            "[Script Info]\n",
            "Title: LDoE Shorts Dynamic Captions\n",
            "ScriptType: v4.00+\n",
            "PlayResX: 1080\n",
            "PlayResY: 1920\n",
            "ScaledBorderAndShadow: yes\n\n",
            "[V4+ Styles]\n",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n",
            f"Style: ShortsCap,Arial,44,&H0000EAFF,&H00FFFFFF,&H00000000,&H99000000,-1,0,0,0,100,100,0,0,1,3,2,2,110,150,{margin_v},1\n\n",
            "[Events]\n",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n",
        ]
        for st_t, en_t, txt in entries:
            safe_txt = txt.replace("{", "(").replace("}", ")")
            ass_lines.append(
                f"Dialogue: 0,{_fmt_ass(st_t)},{_fmt_ass(en_t)},ShortsCap,,0,0,0,,{{\\fad(90,90)}}{safe_txt}\n"
            )

        output_ass_path.parent.mkdir(parents=True, exist_ok=True)
        output_ass_path.write_text("".join(ass_lines), encoding="utf-8")
        return output_ass_path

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
        exclude_windows: Optional[List[Tuple[float, float]]] = None,
        exclude_headlines: Optional[List[str]] = None,
        avoid_repetition: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Detects high-emotion viral moments with anti-repetition headline selection."""
        use_tracker = self._explicit_tracker if avoid_repetition is None else avoid_repetition
        recent_headlines = self._get_recent_short_headlines() if use_tracker else []

        def _overlaps(ts: float, dur: float) -> bool:
            if not exclude_windows:
                return False
            for w_start, w_end in exclude_windows:
                if ts < w_end and (ts + dur) > w_start:
                    return True
            return False

        fail_variants = [
            {
                "headline": "DISASTER MOMENT?!",
                "subtitle": "RED ZONE CLOSE CALL",
                "urgency_badge": "⚠️ DO NOT MAKE THIS MISTAKE! ⚠️",
            },
            {
                "headline": "NEAR-DEATH PANIC!",
                "subtitle": "BARELY ESCAPED ALIVE",
                "urgency_badge": "⚠️ ONE MISTAKE = GAME OVER! ⚠️",
            },
            {
                "headline": "1 HP CLUTCH SAVE!",
                "subtitle": "BRUTAL AMBUSH SURVIVED",
                "urgency_badge": "⚠️ COSTLY SURVIVAL MISTAKE! ⚠️",
            },
        ]
        loot_variants = [
            {
                "headline": "RAREST LOOT DROP?!",
                "subtitle": "OPENING RED CHEST",
                "urgency_badge": "🔥 1 IN A MILLION DROP?! 🔥",
            },
            {
                "headline": "RED CRATE JACKPOT!",
                "subtitle": "BUNKER ALFA REWARDS",
                "urgency_badge": "🔥 INSANE BUNKER DROP! 🔥",
            },
            {
                "headline": "MYTHIC GEAR FOUND?!",
                "subtitle": "HIGH-TIER LOOT UNBOXING",
                "urgency_badge": "🔥 TOP TIER DROP FOUND! 🔥",
            },
        ]
        highlight_variants = [
            {
                "headline": "SURVIVAL CLUTCH?!",
                "subtitle": "INTENSE WASTELAND RUN",
                "urgency_badge": "🚨 WAIT FOR IT... 🚨",
            },
            {
                "headline": "LAST DAY ON EARTH",
                "subtitle": "EPIC SURVIVAL MOMENT",
                "urgency_badge": "🚨 WAIT FOR THE CLUTCH! 🚨",
            },
            {
                "headline": "WASTELAND SHOWDOWN!",
                "subtitle": "HIGH-STAKES GAMEPLAY",
                "urgency_badge": "🚨 WAIT FOR THE ENDING! 🚨",
            },
        ]

        if not events:
            chosen = self._pick_non_repetitive_variant(highlight_variants, recent_headlines, exclude_headlines)
            fallback_headline = "LAST DAY ON EARTH" if not exclude_headlines else chosen["headline"]
            return {
                "start_time": min_start,
                "duration": default_duration,
                "headline": fallback_headline,
                "subtitle": "SURVIVAL INTENSIFIES",
                "hook_type": "standard_gameplay",
                "urgency_badge": chosen["urgency_badge"],
            }

        # Priority 1: High-stakes fail moments & intense combat panic
        fail_keywords = ["death", "dying", "frenzy giant", "alarm", "toxic spitter", "horde", "boss", "ambush"]
        for ev in events:
            desc = getattr(ev, "description", "").lower()
            st = float(getattr(ev, "start_time", 0.0))
            if any(k in desc for k in fail_keywords) and st >= min_start and not _overlaps(st, 30.0):
                chosen = self._pick_non_repetitive_variant(fail_variants, recent_headlines, exclude_headlines)
                return {
                    "start_time": st,
                    "duration": 30.0,
                    "headline": chosen["headline"],
                    "subtitle": chosen["subtitle"],
                    "hook_type": "fail_panic",
                    "urgency_badge": chosen["urgency_badge"],
                }

        # Priority 2: Rare loot unboxings and bunker raids
        loot_keywords = ["red crate", "chest", "titanium", "transmission", "chopper gas tank", "c4", "alfa", "bunker"]
        for ev in events:
            desc = getattr(ev, "description", "").lower()
            st = float(getattr(ev, "start_time", 0.0))
            if any(k in desc for k in loot_keywords) and st >= min_start and not _overlaps(st, 35.0):
                chosen = self._pick_non_repetitive_variant(loot_variants, recent_headlines, exclude_headlines)
                return {
                    "start_time": st,
                    "duration": 35.0,
                    "headline": chosen["headline"],
                    "subtitle": chosen["subtitle"],
                    "hook_type": "rare_loot",
                    "urgency_badge": chosen["urgency_badge"],
                }

        # Priority 3: General highlight avoiding excluded windows
        st = self.auto_detect_highlight_start(events, min_start=min_start)
        if _overlaps(st, default_duration):
            for ev in events:
                cand_st = float(getattr(ev, "start_time", 0.0))
                if cand_st >= min_start and not _overlaps(cand_st, default_duration):
                    st = cand_st
                    break
        chosen = self._pick_non_repetitive_variant(highlight_variants, recent_headlines, exclude_headlines)
        return {
            "start_time": st,
            "duration": default_duration,
            "headline": chosen["headline"],
            "subtitle": chosen["subtitle"],
            "hook_type": "highlight",
            "urgency_badge": chosen["urgency_badge"],
        }

    def detect_multiple_viral_moments(
        self,
        events: List[Any],
        video_duration: float,
        max_clips: int = 2,
        default_duration: float = 35.0,
    ) -> List[Dict[str, Any]]:
        """Extracts up to `max_clips` distinct, non-overlapping viral moments from a long-form episode."""
        moments: List[Dict[str, Any]] = []
        exclude_windows: List[Tuple[float, float]] = []
        exclude_headlines: List[str] = []

        # Require >= 300s (5 mins) for dual Shorts so clips never crowd each other
        target_count = max(1, max_clips) if video_duration >= 300.0 else 1

        for idx in range(target_count):
            min_st = 30.0 if idx == 0 else max(90.0, round(video_duration * 0.45, 1))
            if video_duration > 40.0 and min_st > video_duration - default_duration:
                min_st = max(20.0, video_duration - default_duration - 5.0)
            m = self.auto_detect_viral_moment(
                events=events,
                min_start=min_st,
                default_duration=default_duration,
                exclude_windows=exclude_windows,
                exclude_headlines=exclude_headlines,
                avoid_repetition=True,
            )
            st = float(m["start_time"])
            dur = float(m["duration"])
            # Ensure second clip starts strictly outside any excluded window if fallback hit the same ts
            if any(st < w_end and (st + dur) > w_st for w_st, w_end in exclude_windows):
                alt_st = max((w_end + 15.0 for _, w_end in exclude_windows), default=st)
                if alt_st + min(dur, 25.0) <= video_duration:
                    m["start_time"] = round(alt_st, 1)
                else:
                    break
            moments.append(m)
            # Reserve +/- 15s padding around each extracted clip
            exclude_windows.append((float(m["start_time"]) - 15.0, float(m["start_time"]) + dur + 15.0))
            exclude_headlines.append(str(m.get("headline", "")))

        return moments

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
        crop_mode: str = "fit",
        burn_captions: bool = True,
        caption_cues: Optional[List[Any]] = None,
        events: Optional[List[Any]] = None,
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
        resolved_crop = (crop_mode or "fit").lower().strip()
        is_zoom = resolved_crop == "zoom"

        overlay_png = self.output_dir / f"overlay_temp_{output_path.stem}.png"
        self.create_shorts_overlay(
            output_png_path=overlay_png,
            top_title=headline,
            subtitle=subtitle,
            footer_text="WATCH FULL EPISODE",
            episode_number=episode_number,
            urgency_badge=urgency_badge,
            crop_mode=resolved_crop,
        )

        ass_path: Optional[Path] = None
        if burn_captions:
            candidate_ass = self.output_dir / f"captions_temp_{output_path.stem}.ass"
            ass_path = self.create_shorts_captions_ass(
                output_ass_path=candidate_ass,
                start_time=start_time,
                duration=duration,
                caption_cues=caption_cues,
                events=events,
                headline=headline,
                subtitle=subtitle,
                crop_mode=resolved_crop,
            )

        w, h = self.CANVAS_WIDTH, self.CANVAS_HEIGHT
        gw = self.GAMEPLAY_WIDTH
        gh = self.ZOOM_GAMEPLAY_HEIGHT if is_zoom else self.GAMEPLAY_HEIGHT
        gy = self.ZOOM_GAMEPLAY_Y if is_zoom else self.GAMEPLAY_Y

        if is_zoom:
            fg_filter = (
                f"[fg]crop=trunc(iw*0.80/2)*2:trunc(ih*0.80/2)*2:(iw-ow)/2:(oh-ih)/2,"
                f"scale={gw}:{gh}:force_original_aspect_ratio=increase,crop={gw}:{gh},setsar=1[fgscaled];"
            )
        else:
            fg_filter = (
                f"[fg]scale={gw}:{gh}:force_original_aspect_ratio=decrease,format=rgba,"
                f"pad={gw}:{gh}:(ow-iw)/2:(oh-ih)/2:color=0x00000000,setsar=1[fgscaled];"
            )

        post_overlay = "[composed][1:v]overlay=0:0"
        if ass_path and ass_path.exists():
            escaped_ass = str(ass_path).replace("\\", "/").replace(":", "\\:")
            post_overlay += f",ass='{escaped_ass}'"
        post_overlay += ",setsar=1,format=yuv420p[outv]"

        # Preserve true square pixels (SAR 1:1, DAR 9:16) throughout all scale/crop stages
        # so YouTube and mobile/tablet players never stretch the vertical 1080x1920 output.
        filter_graph = (
            f"[0:v]scale=trunc(iw*sar/2)*2:ih,setsar=1,split=2[bg][fg];"
            f"[bg]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,"
            f"scale=108:192,boxblur=3:2,scale={w}:{h}:flags=bicubic,setsar=1,eq=brightness=-0.22[bgblur];"
            f"{fg_filter}"
            f"[bgblur][fgscaled]overlay=0:{gy}[composed];"
            f"{post_overlay}"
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

        logger.info(
            f"Rendering YouTube Short: {output_path} (Start: {start_time}s, Duration: {duration}s, Mode: {resolved_crop})"
        )
        try:
            result = subprocess.run(cmd, capture_output=True, text=True)
        finally:
            if overlay_png.exists():
                overlay_png.unlink()
            if ass_path and ass_path.exists():
                ass_path.unlink()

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
        zone_name: Optional[str] = None,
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
            skip_episode_advance=True,
            zone_name=zone_name,
        )

    def extract_and_render_companion_short(
        self,
        source_video_path: Path,
        output_path: Optional[Path] = None,
        events: Optional[List[Any]] = None,
        episode_number: Optional[int] = None,
        duration: float = 35.0,
        crop_mode: str = "fit",
        burn_captions: bool = True,
        caption_cues: Optional[List[Any]] = None,
    ) -> Tuple[Path, Dict[str, Any]]:
        """Extracts the peak viral moment from the source video and renders a 9:16 vertical Short."""
        if not source_video_path.exists():
            raise VideoProcessingError(
                operation="extract_and_render_companion_short",
                root_cause=f"Source video not found: {source_video_path}",
                recovery_action="Ensure source video is rendered before extracting Short.",
                file_path=str(source_video_path),
            )

        viral_info = self.auto_detect_viral_moment(
            events=events, min_start=30.0, default_duration=duration, avoid_repetition=True
        )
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
            crop_mode=crop_mode,
            burn_captions=burn_captions,
            caption_cues=caption_cues,
            events=events,
        )

        return rendered_short, viral_info

    def extract_and_render_companion_shorts(
        self,
        source_video_path: Path,
        video_duration: float,
        events: Optional[List[Any]] = None,
        episode_number: Optional[int] = None,
        duration: float = 35.0,
        max_clips: int = 2,
        crop_mode: str = "fit",
        burn_captions: bool = True,
        caption_cues: Optional[List[Any]] = None,
    ) -> List[Tuple[Path, Dict[str, Any]]]:
        """Extracts and renders up to `max_clips` non-overlapping companion Shorts for an episode."""
        if not source_video_path.exists():
            raise VideoProcessingError(
                operation="extract_and_render_companion_shorts",
                root_cause=f"Source video not found: {source_video_path}",
                recovery_action="Ensure source video is rendered before extracting Shorts.",
                file_path=str(source_video_path),
            )

        moments = self.detect_multiple_viral_moments(
            events=events or [],
            video_duration=video_duration,
            max_clips=max_clips,
            default_duration=duration,
        )
        results: List[Tuple[Path, Dict[str, Any]]] = []
        for idx, viral_info in enumerate(moments, start=1):
            ep_tag = f"_ep{episode_number}" if episode_number else ""
            clip_suffix = "" if idx == 1 else f"_clip{idx}"
            target_output = self.output_dir / f"short{ep_tag}{clip_suffix}_{source_video_path.stem}.mp4"
            rendered = self.generate_short(
                input_video=source_video_path,
                output_path=target_output,
                start_time=float(viral_info.get("start_time", 30.0)),
                duration=float(viral_info.get("duration", duration)),
                headline=str(viral_info.get("headline", "LAST DAY ON EARTH")),
                subtitle=str(viral_info.get("subtitle", "SURVIVAL INTENSIFIES")),
                episode_number=episode_number,
                urgency_badge=viral_info.get("urgency_badge"),
                crop_mode=crop_mode,
                burn_captions=burn_captions,
                caption_cues=caption_cues,
                events=events,
            )
            results.append((rendered, viral_info))
        return results
