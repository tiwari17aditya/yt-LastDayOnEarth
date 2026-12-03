"""YouTube Premiere Mode & Milestone Countdown Slate Generator.

Prepares milestone episodes (e.g. Ep #175, #200) or explicit `--premiere` runs with
a crisp 1080p 60fps tactical countdown slate smoothly crossfading into the episode.
"""

import subprocess
from pathlib import Path
from typing import Optional
from PIL import Image, ImageDraw, ImageFont

from src.logging_config import get_logger
from src.exceptions import VideoProcessingError

logger = get_logger(component="PremiereSlateGenerator")


class PremiereSlateGenerator:
    """Renders broadcast-ready 1080p countdown slates and prepends them to milestone episodes."""

    CANVAS_WIDTH: int = 1920
    CANVAS_HEIGHT: int = 1080
    FPS: int = 30

    @staticmethod
    def is_milestone_episode(episode_number: Optional[int], interval: int = 25) -> bool:
        """Returns True for milestone episode numbers (e.g., #25, #50, ..., #175, #200)."""
        if not episode_number or interval <= 0:
            return False
        return episode_number >= interval and (episode_number % interval == 0)

    @staticmethod
    def _get_font(size: int):
        for name in ["impact.ttf", "arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf", "arial.ttf"]:
            try:
                return ImageFont.truetype(name, size)
            except Exception:
                continue
        return ImageFont.load_default()

    def create_slate_backdrop(
        self,
        output_png_path: Path,
        episode_number: Optional[int] = None,
        episode_title: str = "",
    ) -> Path:
        """Creates the static 1920x1080 tactical backdrop onto which FFmpeg draws the ticking timer."""
        W, H = self.CANVAS_WIDTH, self.CANVAS_HEIGHT
        img = Image.new("RGB", (W, H), (10, 13, 18))
        draw = ImageDraw.Draw(img)

        # Radial-style dark tactical shading & crimson frame border
        for y in range(H):
            shade = int(10 + 12 * (1.0 - abs(y - H / 2) / (H / 2)))
            draw.line([(0, y), (W, y)], fill=(shade, shade + 3, shade + 8))

        draw.rectangle([40, 40, W - 40, H - 40], outline=(220, 38, 38), width=4)
        draw.rectangle([52, 52, W - 52, H - 52], outline=(255, 214, 0), width=1)

        font_badge = self._get_font(34)
        font_title = self._get_font(68)
        font_sub = self._get_font(38)

        badge_text = "MILESTONE PREMIERE EVENT"
        bb = draw.textbbox((0, 0), badge_text, font=font_badge)
        bw, bh = bb[2] - bb[0] + 54, bb[3] - bb[1] + 24
        bx, by = (W - bw) // 2, 160
        draw.rounded_rectangle([bx, by, bx + bw, by + bh], radius=10, fill=(220, 38, 38), outline=(255, 214, 0), width=3)
        draw.text((bx + 27 - bb[0], by + (bh - (bb[3] - bb[1])) // 2 - bb[1]), badge_text, fill=(255, 255, 255), font=font_badge)

        ep_label = f"LAST DAY ON EARTH  |  EPISODE #{episode_number}" if episode_number else "LAST DAY ON EARTH: SURVIVAL"
        bt = draw.textbbox((0, 0), ep_label, font=font_title)
        draw.text(((W - (bt[2] - bt[0])) // 2, 260), ep_label, fill=(255, 255, 255), font=font_title)

        sub = (episode_title or "SURVIVAL WALKTHROUGH BEGINS SHORTLY").upper()[:54]
        bs = draw.textbbox((0, 0), sub, font=font_sub)
        draw.text(((W - (bs[2] - bs[0])) // 2, 360), sub, fill=(255, 214, 0), font=font_sub)

        # Countdown panel frame (FFmpeg drawtext renders live T-00:XX digits inside)
        draw.rounded_rectangle([680, 480, 1240, 720], radius=22, fill=(18, 22, 30), outline=(220, 38, 38), width=4)

        footer = "GET READY SURVIVORS  •  DROP A LIKE WHILE WE WAIT!"
        bf = draw.textbbox((0, 0), footer, font=font_badge)
        draw.text(((W - (bf[2] - bf[0])) // 2, 820), footer, fill=(209, 213, 219), font=font_badge)

        output_png_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(output_png_path), format="PNG")
        return output_png_path

    def render_countdown_slate(
        self,
        output_mp4_path: Path,
        episode_number: Optional[int] = None,
        episode_title: str = "",
        duration_seconds: float = 15.0,
        preset: str = "veryfast",
    ) -> Path:
        """Renders a ticking countdown slate MP4 normalized to 1920x1080 60fps AAC stereo."""
        dur = max(3.0, min(float(duration_seconds), 120.0))
        backdrop_png = output_mp4_path.with_name(f"slate_bg_{output_mp4_path.stem}.png")
        self.create_slate_backdrop(backdrop_png, episode_number=episode_number, episode_title=episode_title)

        timer_expr = f"%{{eif\\:max(0\\,ceil({dur:.1f}-t))\\:d\\:2}}"
        vf = (
            f"fps=60,scale=1920:1080,setsar=1,"
            f"drawtext=text='STARTING IN\\: 00\\:{timer_expr}':"
            f"fontcolor=white:fontsize=64:x=(w-text_w)/2:y=568:"
            f"shadowcolor=black@0.8:shadowx=3:shadowy=3,"
            f"format=yuv420p"
        )

        output_mp4_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            "ffmpeg", "-y", "-nostdin",
            "-loop", "1", "-t", f"{dur:.2f}", "-i", str(backdrop_png),
            "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=stereo:d={dur:.2f}",
            "-vf", vf,
            "-map", "0:v", "-map", "1:a",
            "-c:v", "libx264", "-preset", preset, "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-shortest",
            "-movflags", "+faststart",
            str(output_mp4_path),
        ]

        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        finally:
            if backdrop_png.exists():
                backdrop_png.unlink(missing_ok=True)

        if res.returncode != 0:
            raise VideoProcessingError(
                operation="render_countdown_slate",
                root_cause=res.stderr[-400:] if res.stderr else "FFmpeg slate error",
                recovery_action="Verify FFmpeg drawtext font support and disk space.",
                file_path=str(output_mp4_path),
            )
        logger.info(f"Rendered {dur:.1f}s Premiere countdown slate at {output_mp4_path}")
        return output_mp4_path

    def prepend_countdown_slate(
        self,
        slate_video: Path,
        main_video: Path,
        output_video: Path,
        preset: str = "veryfast",
        fade_duration: float = 0.5,
    ) -> Path:
        """Prepends rendered countdown slate ahead of main_video with clean video/audio transition."""
        if not slate_video.exists() or not main_video.exists():
            return main_video

        filter_complex = (
            f"[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=60[vs];"
            f"[1:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=60,fade=t=in:st=0:d={fade_duration:.2f}[vm];"
            f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo[as];"
            f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,afade=t=in:st=0:d={fade_duration:.2f}[am];"
            f"[vs][as][vm][am]concat=n=2:v=1:a=1[vout][aout]"
        )
        cmd = [
            "ffmpeg", "-y", "-nostdin",
            "-i", str(slate_video),
            "-i", str(main_video),
            "-filter_complex", filter_complex,
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", preset, "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            str(output_video),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            raise VideoProcessingError(
                operation="prepend_countdown_slate",
                root_cause=res.stderr[-400:] if res.stderr else "FFmpeg concat failed",
                recovery_action="Check stream codecs on slate and main video.",
                file_path=str(output_video),
            )
        return output_video
