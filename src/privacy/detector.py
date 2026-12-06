"""Privacy and personal information redaction module for Last Day on Earth gameplay."""

import json
import platform
import re
import subprocess
import tempfile
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from src.logging_config import get_logger
from src.exceptions import PrivacyRedactionError

logger = get_logger(component="PrivacyGuard")

# High-precision patterns identifying real personal information / external alerts
SENSITIVE_PATTERNS: Dict[str, re.Pattern] = {
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "phone_number": re.compile(
        r"(?<!\d)(?:\+91[\s-]?)?(?:[6-9]\d{9}|\d{3}[\s-]\d{7})(?!\d)|(?<!\d)\+\d{1,3}[\s.-]?\d{3,5}[\s.-]?\d{4,7}(?!\d)"
    ),
    "messaging_app": re.compile(
        r"\b(?:whatsapp|telegram|imessage|truecaller|messages?\s+from|new\s+message|replied\s+to\s+you|unread\s+messages?)\b",
        re.I,
    ),
    "incoming_call": re.compile(
        r"\b(?:incoming\s+call|missed\s+call|facetime|slide\s+to\s+answer|voice\s+call|video\s+call|calling\.\.\.|swipe\s+to\s+answer)\b",
        re.I,
    ),
    "otp_or_auth": re.compile(
        r"\b(?:otp|one[\s-]time\s+password|verification\s+code|two[\s-]factor|security\s+code|do\s+not\s+share\s+this)\b",
        re.I,
    ),
    "os_account_alert": re.compile(
        r"\b(?:apple\s+id|icloud|google\s+account|gmail|bank\s+alert|upi\s+payment|upi\s*id|debited\s+by|credited\s+by|"
        r"gpay|google\s*pay|phonepe|paytm|bhim|a/c\s*xx|transaction\s*(?:id|successful)|"
        r"muhurat\s*trading|trading\s+starts\s+soon|groww|zerodha|upstox|angel\s*one)\b",
        re.I,
    ),
}


@dataclass
class BoundingBox:
    start_time: float  # In seconds
    end_time: float    # In seconds
    x: int
    y: int
    width: int
    height: int
    reason: str
    filter_type: str = "box"  # "delogo" or "box"


class BasePrivacyDetector(ABC):
    """Abstract interface for personal data detection."""

    @abstractmethod
    def scan_video(self, video_path: Path) -> List[BoundingBox]:
        """Scan video frames to detect sensitive regions."""
        pass

    @abstractmethod
    def generate_ffmpeg_blur_filter(self, boxes: List[BoundingBox]) -> str:
        """Generate FFmpeg filtergraph string for applying blur/redaction to identified regions."""
        pass


class PrivacyDetector(BasePrivacyDetector):
    """Detects personal information (incoming calls, push notifications, OTPs, emails)

    using FFmpeg keyframe extraction and cross-platform OCR (Windows.Media.Ocr on Windows
    or EasyOCR on Linux/CI), while preserving game HUD and in-game chat by default.
    """

    def __init__(
        self,
        sample_interval_seconds: float = 3.0,
        max_frames: int = 900,
        redact_player_profile: bool = False,
        player_identifiers: Optional[List[str]] = None,
    ) -> None:
        self.sample_interval = sample_interval_seconds
        self.max_frames = max_frames
        self.redact_player_profile = redact_player_profile
        self.player_identifiers = [p.strip().lower() for p in (player_identifiers or []) if p and p.strip()]

    def _probe_video_geometry(self, video_path: Path) -> Tuple[int, int, float]:
        """Returns (width, height, duration_seconds) via ffprobe, with safe 1080p fallback."""
        cmd = [
            "ffprobe",
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height:format=duration",
            "-of", "json",
            str(video_path),
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=20)
            data = json.loads(res.stdout or "{}")
            streams = data.get("streams", [])
            w = int(streams[0].get("width", 1920)) if streams else 1920
            h = int(streams[0].get("height", 1080)) if streams else 1080
            dur = float(data.get("format", {}).get("duration", 0.0) or 0.0)
            return w, h, dur
        except Exception as e:
            logger.debug(f"ffprobe geometry fallback for {video_path}: {e}")
            return 1920, 1080, 0.0

    def _extract_scan_frames(self, video_path: Path, duration: float, out_dir: Path) -> List[Tuple[float, Path]]:
        """Extracts evenly spaced keyframes using single-pass FFmpeg keyframe decode with fallback."""
        if duration <= 0.0:
            return []

        effective_interval = max(self.sample_interval, duration / max(1, self.max_frames))
        out_pattern = str(out_dir / "priv_%05d.jpg")
        fast_cmd = [
            "ffmpeg",
            "-y",
            "-loglevel", "error",
            "-skip_frame", "nokey",
            "-i", str(video_path),
            "-vf", f"fps=1/{effective_interval:g},scale=-2:720",
            "-q:v", "4",
            out_pattern,
        ]
        try:
            subprocess.run(fast_cmd, capture_output=True, check=True, timeout=600)
            extracted = sorted(out_dir.glob("priv_*.jpg"))
            fast_frames: List[Tuple[float, Path]] = []
            for idx, img_path in enumerate(extracted):
                if img_path.stat().st_size > 0 and len(fast_frames) < self.max_frames:
                    ts = round(min(duration, (idx + 0.5) * effective_interval), 2)
                    fast_frames.append((ts, img_path))
            if fast_frames:
                return self._deduplicate_frames(fast_frames)
        except Exception as fe:
            logger.debug(f"Single-pass keyframe extraction fallback for {video_path}: {fe}")

        timestamps: List[float] = []
        t = 0.5
        while t < duration - 0.3 and len(timestamps) < self.max_frames:
            timestamps.append(round(t, 2))
            t += effective_interval

        def _grab(idx_ts: Tuple[int, float]) -> Optional[Tuple[float, Path]]:
            idx, ts = idx_ts
            out_img = out_dir / f"priv_{idx:05d}.jpg"
            cmd = [
                "ffmpeg",
                "-y",
                "-loglevel", "error",
                "-ss", f"{ts:.2f}",
                "-i", str(video_path),
                "-vframes", "1",
                "-vf", "scale=-2:720",
                "-q:v", "4",
                str(out_img),
            ]
            try:
                subprocess.run(cmd, capture_output=True, check=True, timeout=20)
                if out_img.exists() and out_img.stat().st_size > 0:
                    return (ts, out_img)
            except Exception as fe:
                logger.debug(f"Frame extraction failed at {ts}s: {fe}")
            return None

        import concurrent.futures

        frames: List[Tuple[float, Path]] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            for res in executor.map(_grab, enumerate(timestamps)):
                if res:
                    frames.append(res)
        return self._deduplicate_frames(frames)

    @staticmethod
    def _deduplicate_frames(
        frames: List[Tuple[float, Path]],
        top_mad_thresh: float = 2.5,
        full_mad_thresh: float = 4.0,
    ) -> List[Tuple[float, Path]]:
        """Skips consecutive frames with unchanged top notification strip and body."""
        if len(frames) <= 1:
            return frames
        try:
            import cv2  # type: ignore
            import numpy as np  # type: ignore
        except ImportError:
            return frames

        kept: List[Tuple[float, Path]] = []
        prev_top = None
        prev_full = None
        for ts, p in frames:
            img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
            if img is None:
                kept.append((ts, p))
                continue
            h, _ = img.shape
            top = cv2.resize(img[: max(1, int(h * 0.25)), :], (128, 32))
            full = cv2.resize(img, (128, 72))
            if prev_top is None:
                kept.append((ts, p))
                prev_top, prev_full = top, full
                continue
            top_mad = float(np.mean(np.abs(top.astype(np.int16) - prev_top.astype(np.int16))))
            full_mad = float(np.mean(np.abs(full.astype(np.int16) - prev_full.astype(np.int16))))
            if top_mad >= top_mad_thresh or full_mad >= full_mad_thresh:
                kept.append((ts, p))
                prev_top, prev_full = top, full
        return kept

    def _run_ocr_batch(self, frame_paths: List[Path], batch_size: int = 80) -> Dict[str, str]:
        """Runs batch OCR using Windows Native OCR on Windows, or Tesseract/EasyOCR fallback."""
        if not frame_paths:
            return {}

        if platform.system() == "Windows":
            script_path = Path(__file__).parent / "windows_ocr.ps1"
            if script_path.exists():
                results: Dict[str, str] = {}
                windows_ok = True
                step = max(1, batch_size)
                for i in range(0, len(frame_paths), step):
                    sub_batch = frame_paths[i:i + step]
                    with tempfile.NamedTemporaryFile("w", delete=False, suffix=".txt", encoding="utf-8") as tf:
                        tf.write("\n".join(str(p.resolve()) for p in sub_batch))
                        tmp_in = tf.name
                    tmp_out = tmp_in + ".json"
                    try:
                        subprocess.run(
                            [
                                "powershell",
                                "-NoProfile",
                                "-ExecutionPolicy", "Bypass",
                                "-File", str(script_path),
                                "-FileList", tmp_in,
                                "-OutputFile", tmp_out,
                            ],
                            capture_output=True,
                            check=True,
                            timeout=120,
                        )
                        if Path(tmp_out).exists():
                            with open(tmp_out, "r", encoding="utf-8-sig") as f:
                                batch_map = json.load(f)
                                if isinstance(batch_map, dict):
                                    results.update(batch_map)
                    except Exception as e:
                        windows_ok = False
                        logger.warning(
                            f"Windows OCR batch error: {e}",
                            extra_data={
                                "operation": "windows_ocr_batch",
                                "component": "PrivacyDetector",
                                "file": str(script_path),
                                "root_cause": str(e),
                                "recovery_action": "Falling back to pytesseract/EasyOCR for remaining frames.",
                                "status": "DEGRADED",
                            },
                        )
                        break
                    finally:
                        Path(tmp_in).unlink(missing_ok=True)
                        Path(tmp_out).unlink(missing_ok=True)
                if windows_ok and results:
                    return results

        # Cross-platform Tesseract OCR fallback (lightweight, runs on Ubuntu GitHub Actions runners)
        try:
            import pytesseract  # type: ignore
            from PIL import Image  # type: ignore

            results_tess: Dict[str, str] = {}
            for p in frame_paths:
                with Image.open(p) as im:
                    # Crop top notification strip + full frame text quickly via pytesseract
                    txt = pytesseract.image_to_string(im)
                results_tess[str(p.resolve())] = " ".join(txt.split())
            if results_tess:
                return results_tess
        except Exception as te:
            logger.debug(f"pytesseract OCR fallback unavailable: {te}")

        # Final EasyOCR fallback
        try:
            import easyocr  # type: ignore

            reader = easyocr.Reader(["en"], gpu=False, verbose=False)
            results_easy: Dict[str, str] = {}
            for p in frame_paths:
                txt = reader.readtext(str(p), detail=0)
                results_easy[str(p.resolve())] = " ".join(txt)
            return results_easy
        except Exception:
            return {}

    @staticmethod
    def detect_sensitive_categories(
        text: str,
        player_identifiers: Optional[List[str]] = None,
        redact_player_profile: bool = False,
    ) -> List[str]:
        """Returns matched PII/notification category names from extracted frame text."""
        if not text:
            return []
        matches: List[str] = []
        for cat, pat in SENSITIVE_PATTERNS.items():
            if pat.search(text):
                matches.append(cat)

        if redact_player_profile and player_identifiers:
            lowered = text.lower()
            if any(pid in lowered for pid in player_identifiers):
                matches.append("player_profile")
        return matches

    @staticmethod
    def merge_boxes(boxes: List[BoundingBox], max_gap_seconds: float = 4.0) -> List[BoundingBox]:
        """Merges consecutive overlapping/adjacent redaction boxes with the same region."""
        if not boxes:
            return []
        sorted_boxes = sorted(boxes, key=lambda b: (b.reason, b.start_time))
        merged: List[BoundingBox] = [sorted_boxes[0]]
        for cur in sorted_boxes[1:]:
            prev = merged[-1]
            if (
                cur.x == prev.x
                and cur.y == prev.y
                and cur.width == prev.width
                and cur.height == prev.height
                and cur.start_time <= prev.end_time + max_gap_seconds
            ):
                prev.end_time = max(prev.end_time, cur.end_time)
                if cur.reason not in prev.reason:
                    prev.reason = f"{prev.reason},{cur.reason}"
            else:
                merged.append(cur)
        return sorted(merged, key=lambda b: b.start_time)

    def scan_video(self, video_path: Path) -> List[BoundingBox]:
        logger.info("Scanning video for sensitive personal alerts and OS notifications", extra_data={"path": str(video_path)})
        if not video_path.exists():
            raise PrivacyRedactionError(
                operation="scan_video",
                root_cause=f"File not found: {video_path}",
                recovery_action="Verify video path and ingestion download step.",
                file_path=str(video_path),
            )

        width, height, duration = self._probe_video_geometry(video_path)
        if duration <= 0.0:
            logger.info("Skipping privacy OCR scan (video duration could not be probed or empty)")
            return []

        raw_boxes: List[BoundingBox] = []
        with tempfile.TemporaryDirectory() as tmp_dir:
            frames = self._extract_scan_frames(video_path, duration, Path(tmp_dir))
            if not frames:
                return []

            path_to_ts = {str(p.resolve()): ts for ts, p in frames}
            ocr_map = self._run_ocr_batch([p for _, p in frames])

            banner_x = int(width * 0.15)
            banner_y = 0
            banner_w = max(160, int(width * 0.70))
            banner_h = max(80, int(height * 0.18))

            for path_str, text in ocr_map.items():
                cats = self.detect_sensitive_categories(
                    text=text,
                    player_identifiers=self.player_identifiers,
                    redact_player_profile=self.redact_player_profile,
                )
                if not cats:
                    continue

                ts = path_to_ts.get(path_str, 0.0)
                st = max(0.0, ts - 1.5)
                et = min(duration, ts + 4.0)

                if "player_profile" in cats and len(cats) == 1:
                    # Cover top-left player HUD nameplate cleanly if explicit opt-in is enabled
                    raw_boxes.append(
                        BoundingBox(
                            start_time=round(st, 2),
                            end_time=round(et, 2),
                            x=0,
                            y=0,
                            width=int(width * 0.25),
                            height=int(height * 0.14),
                            reason="player_profile",
                            filter_type="box",
                        )
                    )
                else:
                    # Cover top OS notification banner / call overlay bar
                    raw_boxes.append(
                        BoundingBox(
                            start_time=round(st, 2),
                            end_time=round(et, 2),
                            x=banner_x,
                            y=banner_y,
                            width=banner_w,
                            height=banner_h,
                            reason=",".join(cats),
                            filter_type="box",
                        )
                    )

        detected_boxes = self.merge_boxes(raw_boxes)
        if detected_boxes:
            logger.warning(
                f"Detected {len(detected_boxes)} sensitive privacy redaction window(s)",
                extra_data={"redaction_count": len(detected_boxes)},
            )
        else:
            logger.info("Privacy OCR scan clean: 0 personal notifications/OTP/PII alerts found.")
        return detected_boxes

    def generate_ffmpeg_blur_filter(self, boxes: List[BoundingBox]) -> str:
        if not boxes:
            return ""

        filter_parts = []
        for box in boxes:
            if box.filter_type == "delogo":
                filter_parts.append(
                    f"delogo=x={box.x}:y={box.y}:w={box.width}:h={box.height}:enable='between(t,{box.start_time},{box.end_time})'"
                )
            else:
                filter_parts.append(
                    f"drawbox=x={box.x}:y={box.y}:w={box.width}:h={box.height}:"
                    f"color=black@0.92:t=fill:enable='between(t,{box.start_time},{box.end_time})'"
                )

        return ",".join(filter_parts)
