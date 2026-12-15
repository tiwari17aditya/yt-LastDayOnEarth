"""Zone/location segmentation and standalone playlist routing for Last Day on Earth: Survival.

Detects fixed locations (Crooked Creek Farm, Blackport Police Station, Bunker Alfa/Bravo,
Motel, Gas Station, Port & Sewers) and dynamic wasteland events (Airdrops, Rest Stops, Raids)
within long multi-zone recordings, isolates clean location boundaries excluding Home Base chores
and unrelated zones, and extracts standalone MP4 segments ready for dedicated Zone Playlists.
"""

import json
import os
import re
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.exceptions import VideoProcessingError
from src.logging_config import get_logger
from src.subtitles.event_analyzer import GameplayEvent

logger = get_logger(component="ZoneSplitter")


@dataclass(frozen=True)
class ZoneDefinition:
    """Metadata specification for a canonical LDoE zone or activity class."""

    zone_id: str
    zone_name: str
    category: str  # "fixed" | "event" | "resource" | "excluded"
    playlist_title: str
    shorts_playlist_title: str
    keywords: Tuple[str, ...]
    priority: int = 10  # Lower value = higher priority when ranking top clips


ZONE_REGISTRY: Tuple[ZoneDefinition, ...] = (
    ZoneDefinition(
        zone_id="crooked_creek_farm",
        zone_name="Crooked Creek Farm",
        category="fixed",
        playlist_title="Last Day on Earth: Survival — Crooked Creek Farm",
        shorts_playlist_title="Last Day on Earth: Survival — Crooked Creek Farm Shorts",
        keywords=(
            "crooked creek",
            "farmland",
            "farm",
            "ravager",
            "barn loot",
            "blue chest",
            "rotten yokel",
            "savage giant",
            "infected bull",
            "scarecrow",
        ),
        priority=1,
    ),
    ZoneDefinition(
        zone_id="blackport_police_station",
        zone_name="Blackport Police Station",
        category="fixed",
        playlist_title="Last Day on Earth: Survival — Blackport Police Station",
        shorts_playlist_title="Last Day on Earth: Survival — Blackport Police Station Shorts",
        keywords=(
            "blackport",
            "police department",
            "police station",
            "pd arena",
            "pd waves",
            "badge crate",
            "captain badge",
            "lieutenant",
            "riot zombie",
            "brawler",
            "inspector",
            "armored zombie",
        ),
        priority=1,
    ),
    ZoneDefinition(
        zone_id="bunker_alfa",
        zone_name="Bunker Alfa",
        category="fixed",
        playlist_title="Last Day on Earth: Survival — Bunker Alfa",
        shorts_playlist_title="Last Day on Earth: Survival — Bunker Alfa Shorts",
        keywords=(
            "bunker alfa",
            "alfa lobby",
            "floor 1",
            "floor 2",
            "floor 3",
            "floor 4",
            "the blind one",
            "blind one",
            "frenzied giant",
            "terminal code",
            "red coupon",
            "red crate",
            "red ticket",
            "yellow crate",
            "green crate",
            "coupon crate",
        ),
        priority=1,
    ),
    ZoneDefinition(
        zone_id="bunker_bravo",
        zone_name="Bunker Bravo",
        category="fixed",
        playlist_title="Last Day on Earth: Survival — Bunker Bravo",
        shorts_playlist_title="Last Day on Earth: Survival — Bunker Bravo Shorts",
        keywords=(
            "bunker bravo",
            "dr. dread",
            "dr dread",
            "cocoon",
            "liquidator",
            "radiation room",
            "bunker turret",
        ),
        priority=1,
    ),
    ZoneDefinition(
        zone_id="motel",
        zone_name="Motel",
        category="fixed",
        playlist_title="Last Day on Earth: Survival — Motel",
        shorts_playlist_title="Last Day on Earth: Survival — Motel Shorts",
        keywords=("motel", "motel basement", "grenade room"),
        priority=2,
    ),
    ZoneDefinition(
        zone_id="gas_station",
        zone_name="Gas Station",
        category="fixed",
        playlist_title="Last Day on Earth: Survival — Gas Station",
        shorts_playlist_title="Last Day on Earth: Survival — Gas Station Shorts",
        keywords=("gas station", "slot machine", "jane bike", "garage cap"),
        priority=3,
    ),
    ZoneDefinition(
        zone_id="port_sewers",
        zone_name="Port & Sewers",
        category="fixed",
        playlist_title="Last Day on Earth: Survival — Port & Sewers",
        shorts_playlist_title="Last Day on Earth: Survival — Port & Sewers Shorts",
        keywords=("port sewer", "sewers", "port laboratory", "genesis", "carrion", "berserker"),
        priority=2,
    ),
    ZoneDefinition(
        zone_id="abandoned_factory",
        zone_name="Abandoned Factory",
        category="fixed",
        playlist_title="Last Day on Earth: Survival — Abandoned Factory",
        shorts_playlist_title="Last Day on Earth: Survival — Abandoned Factory Shorts",
        keywords=("abandoned factory",),
        priority=2,
    ),
    ZoneDefinition(
        zone_id="transport_hub",
        zone_name="Transport Hub",
        category="fixed",
        playlist_title="Last Day on Earth: Survival — Transport Hub",
        shorts_playlist_title="Last Day on Earth: Survival — Transport Hub Shorts",
        keywords=("transport hub", "armored transport", "freight terminal"),
        priority=1,
    ),
    ZoneDefinition(
        zone_id="event_rest_stop",
        zone_name="Rest Stop",
        category="event",
        playlist_title="Last Day on Earth: Survival — Wasteland Events",
        shorts_playlist_title="Last Day on Earth: Survival — Wasteland Events Shorts",
        keywords=("rest stop", "chopper event", "abandoned bike"),
        priority=4,
    ),
    ZoneDefinition(
        zone_id="event_airdrop",
        zone_name="Humanitarian Airdrop",
        category="event",
        playlist_title="Last Day on Earth: Survival — Wasteland Events",
        shorts_playlist_title="Last Day on Earth: Survival — Wasteland Events Shorts",
        keywords=("airdrop", "supply drop", "flare crate"),
        priority=4,
    ),
    ZoneDefinition(
        zone_id="event_wasteland",
        zone_name="Wasteland Event & Raid",
        category="event",
        playlist_title="Last Day on Earth: Survival — Wasteland Events",
        shorts_playlist_title="Last Day on Earth: Survival — Wasteland Events Shorts",
        keywords=(
            "raider camp",
            "raid",
            "raiding",
            "smuggler",
            "dealer",
            "plane crash",
            "abandoned convoy",
            "convoy",
            "season event",
            "commune",
            "hunter's instinct",
        ),
        priority=4,
    ),
    ZoneDefinition(
        zone_id="resource_zones",
        zone_name="Resource Farming Zones",
        category="resource",
        playlist_title="Last Day on Earth: Survival — Resource Farming Zones",
        shorts_playlist_title="Last Day on Earth: Survival — Resource Farming Shorts",
        keywords=(
            "pine woods",
            "pine grove",
            "pine bushes",
            "pine zone",
            "limestone cliffs",
            "limestone ridge",
            "limestone spires",
            "oak grove",
            "oak bushes",
            "red zone",
        ),
        priority=6,
    ),
    ZoneDefinition(
        zone_id="home_base",
        zone_name="Home Base",
        category="excluded",
        playlist_title="",
        shorts_playlist_title="",
        keywords=(
            "home base",
            "workshop",
            "workbench",
            "smelting",
            "furnace",
            "storage vault",
            "organizing storage",
            "chest",
            "garden",
            "chopper garage",
            "dog crate",
            "perimeter",
            "base defense",
            "base expansion",
            "shelter",
            "blueprint",
            "crafting planks",
            "assemble the drone",
            "docking station",
            "recycler",
            "campfire",
            "chopper luggage",
            "rooms limit",
            "moulder",
            "home walls",
            "settlement",
        ),
        priority=99,
    ),
    ZoneDefinition(
        zone_id="global_map",
        zone_name="Global Map Transit",
        category="excluded",
        playlist_title="",
        shorts_playlist_title="",
        keywords=("global map", "world map", "wasteland transit", "loading screen"),
        priority=99,
    ),
)

ZONE_BY_ID: Dict[str, ZoneDefinition] = {z.zone_id: z for z in ZONE_REGISTRY}


@dataclass
class TimelineSample:
    """Single timestamp sample classified to a game zone."""

    timestamp: float
    zone_id: str
    zone_name: str
    category: str
    confidence: float
    description: str = ""


@dataclass
class ZoneSegment:
    """Isolated contiguous zone gameplay block extracted from a full recording."""

    zone_id: str
    zone_name: str
    category: str
    playlist_title: str
    shorts_playlist_title: str
    start_time: float
    end_time: float
    duration: float
    confidence: float = 0.85
    detection_source: str = "event_keywords"
    events: List[GameplayEvent] = field(default_factory=list)
    notes: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "zone_id": self.zone_id,
            "zone_name": self.zone_name,
            "category": self.category,
            "playlist_title": self.playlist_title,
            "shorts_playlist_title": self.shorts_playlist_title,
            "start_time": round(self.start_time, 2),
            "end_time": round(self.end_time, 2),
            "duration": round(self.duration, 2),
            "confidence": round(self.confidence, 2),
            "detection_source": self.detection_source,
            "notes": self.notes,
            "events_count": len(self.events),
        }


class BaseZoneSegmenter(ABC):
    """Abstract interface for LDoE location detection and clip extraction."""

    @abstractmethod
    def detect_zone_segments(
        self,
        video_path: Path,
        events: Optional[List[GameplayEvent]] = None,
        video_duration: Optional[float] = None,
    ) -> List[ZoneSegment]:
        """Detect isolated zone segments suitable for standalone videos."""
        pass

    @abstractmethod
    def extract_zone_clip(
        self,
        source_video: Path,
        segment: ZoneSegment,
        output_path: Path,
        preset: str = "veryfast",
    ) -> Path:
        """Cut the detected segment window cleanly into a standalone video file."""
        pass


class ZoneSplitter(BaseZoneSegmenter):
    """Detects location transitions, isolates contiguous zone runs, and renders zone cuts."""

    def __init__(
        self,
        gemini_api_key: Optional[str] = None,
        gemini_model: str = "gemini-2.5-flash",
        min_segment_seconds: float = 90.0,
        merge_gap_seconds: float = 20.0,
        boundary_pad_seconds: float = 2.0,
        include_event_zones: bool = True,
        include_resource_zones: bool = False,
        max_segments_per_video: int = 3,
    ) -> None:
        self.gemini_api_key = gemini_api_key or os.getenv("GEMINI_API_KEY", "")
        self.gemini_model = gemini_model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        self.min_segment_seconds = float(min_segment_seconds)
        self.merge_gap_seconds = float(merge_gap_seconds)
        self.boundary_pad_seconds = float(boundary_pad_seconds)
        self.include_event_zones = include_event_zones
        self.include_resource_zones = include_resource_zones
        self.max_segments_per_video = max(1, int(max_segments_per_video))

    @staticmethod
    def classify_text_to_zone(text: str) -> Optional[ZoneDefinition]:
        """Maps a location label, HUD banner OCR string, or event title to a ZoneDefinition."""
        cleaned = re.sub(r"\s+", " ", (text or "").lower()).strip()
        if not cleaned:
            return None

        best_zone: Optional[ZoneDefinition] = None
        best_score = 0
        for z in ZONE_REGISTRY:
            for kw in z.keywords:
                if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", cleaned):
                    # Prefer longer/more specific phrase matches (e.g. "crooked creek" > "farm")
                    score = len(kw) + (20 if z.category in ("fixed", "event") else 5)
                    if score > best_score:
                        best_score = score
                        best_zone = z
        return best_zone

    @staticmethod
    def _probe_duration(video_path: Path) -> float:
        if not video_path.exists():
            return 0.0
        cmd = [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=10)
            return max(0.0, float(res.stdout.strip()))
        except Exception:
            return 0.0

    @staticmethod
    def _extract_frame_bytes(video_path: Path, timestamp: float) -> Optional[bytes]:
        cmd = [
            "ffmpeg",
            "-y",
            "-ss", f"{max(0.0, timestamp):.2f}",
            "-i", str(video_path),
            "-vframes", "1",
            "-f", "image2",
            "-vcodec", "mjpeg",
            "-",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=10)
            if proc.stdout and len(proc.stdout) > 500:
                return proc.stdout
        except Exception:
            pass
        return None

    def _sample_zone_timeline_gemini(
        self,
        video_path: Path,
        duration: float,
    ) -> Optional[List[TimelineSample]]:
        """Uses Gemini Vision keyframes to detect exact zone transitions across the recording."""
        api_key = self.gemini_api_key or os.getenv("GEMINI_API_KEY", "")
        if not api_key or not video_path.exists() or duration <= 0:
            return None

        try:
            from google import genai
            from google.genai import types

            # Sample ~1 frame per 20s up to 24 frames for accurate zone boundaries
            target_count = min(24, max(6, int(round(duration / 20.0))))
            step = duration / float(target_count)
            sample_times = [round(i * step, 1) for i in range(target_count)]

            contents: List[Any] = []
            extracted_times: List[Tuple[int, float]] = []
            for idx, ts in enumerate(sample_times, start=1):
                frame_bytes = self._extract_frame_bytes(video_path, ts)
                if frame_bytes:
                    contents.append(types.Part.from_bytes(data=frame_bytes, mime_type="image/jpeg"))
                    extracted_times.append((idx, ts))

            if len(extracted_times) < 3:
                return None

            valid_ids = ", ".join([z.zone_id for z in ZONE_REGISTRY])
            frame_desc = ", ".join([f"Frame {idx}@{ts:.1f}s" for idx, ts in extracted_times])
            prompt = (
                "You are segmenting a Last Day on Earth: Survival (LDoE) recording by in-game location.\n"
                f"Analyze these {len(extracted_times)} sequential keyframes ({frame_desc}).\n\n"
                "Look at the top-left/top-center HUD banner text, minimap geometry, enemies, and environment:\n"
                "- Crooked Creek Farm ('crooked_creek_farm'): cornfield, blue wooden barn, creek bridge, bulls, scarecrows.\n"
                "- Blackport Police Station ('blackport_police_station'): "
                "concrete PD precinct, wave arena courtyard, prison cells, riot zombies.\n"
                "- Bunker Alfa ('bunker_alfa'): concrete bunker vault, keypad terminal, coupon crates, Frenzied Giants.\n"
                "- Bunker Bravo ('bunker_bravo'): radiation bunker floors, spore enemies.\n"
                "- Motel ('motel'), Gas Station ('gas_station'), Port & Sewers ('port_sewers').\n"
                "- Event locations: Rest Stop ('event_rest_stop'), Humanitarian Airdrop ('event_airdrop'), "
                "Raid/Event ('event_wasteland').\n"
                "- Pine/Limestone/Oak farming zones ('resource_zones').\n"
                "- Player Home Base / craft benches / chests ('home_base'), or Global travel map / loading ('global_map').\n\n"
                f"Valid zone_id values: {valid_ids}\n\n"
                "Return ONLY a JSON array (one object per frame in exact order):\n"
                '[{"frame_index": 1, "timestamp": 0.0, "zone_id": "crooked_creek_farm", "confidence": 0.95, "note": "Farm gate"}]\n'
                "No markdown fences, no extra text."
            )
            contents.append(prompt)

            client = genai.Client(api_key=api_key)
            resp = client.models.generate_content(model=self.gemini_model, contents=contents)
            raw = (getattr(resp, "text", "") or "").strip()
            if not raw:
                return None
            if raw.startswith("```"):
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:].strip()

            parsed = json.loads(raw)
            if not isinstance(parsed, list):
                return None

            samples: List[TimelineSample] = []
            for item in parsed:
                zid = str(item.get("zone_id", "home_base")).strip()
                zdef = ZONE_BY_ID.get(zid) or self.classify_text_to_zone(
                    f"{zid} {item.get('note', '')}"
                ) or ZONE_BY_ID["home_base"]
                samples.append(
                    TimelineSample(
                        timestamp=float(item.get("timestamp", 0.0)),
                        zone_id=zdef.zone_id,
                        zone_name=zdef.zone_name,
                        category=zdef.category,
                        confidence=float(item.get("confidence", 0.85)),
                        description=str(item.get("note", "")),
                    )
                )
            samples.sort(key=lambda s: s.timestamp)
            return samples
        except Exception as err:
            logger.warning(
                f"Gemini zone timeline analysis degraded ({err}); falling back to event/OCR classification.",
                extra_data={
                    "operation": "sample_zone_timeline_gemini",
                    "component": "ZoneSplitter",
                    "root_cause": str(err),
                    "status": "DEGRADED",
                },
            )
            return None

    def _samples_from_events(
        self,
        events: Optional[List[GameplayEvent]],
        duration: float,
    ) -> List[TimelineSample]:
        """Builds coarse timeline samples from GameplayEvent captions."""
        if not events:
            return []
        sorted_evs = sorted(events, key=lambda e: float(getattr(e, "start_time", 0.0)))
        samples: List[TimelineSample] = []
        for ev in sorted_evs:
            desc = str(getattr(ev, "description", ""))
            ts = max(0.0, min(duration, float(getattr(ev, "start_time", 0.0))))
            zdef = self.classify_text_to_zone(desc)
            if zdef is None:
                # Non-location cues between events inherit previous adventure zone if ambiguous, else excluded
                if samples and samples[-1].category in ("fixed", "event"):
                    zdef = ZONE_BY_ID[samples[-1].zone_id]
                    conf = 0.65
                else:
                    zdef = ZONE_BY_ID["home_base"]
                    conf = 0.50
            else:
                conf = 0.85
            samples.append(
                TimelineSample(
                    timestamp=ts,
                    zone_id=zdef.zone_id,
                    zone_name=zdef.zone_name,
                    category=zdef.category,
                    confidence=conf,
                    description=desc,
                )
            )
        return samples

    def merge_and_filter_segments(
        self,
        samples: List[TimelineSample],
        duration: float,
        source_label: str,
        events: Optional[List[GameplayEvent]] = None,
    ) -> List[ZoneSegment]:
        """Converts timeline samples into isolated, cleanly bounded ZoneSegments."""
        if not samples or duration <= 0:
            return []

        ordered = sorted(samples, key=lambda s: s.timestamp)

        # Build raw contiguous spans from ordered samples
        raw_spans: List[Dict[str, Any]] = []
        for idx, samp in enumerate(ordered):
            span_start = samp.timestamp
            span_end = ordered[idx + 1].timestamp if idx + 1 < len(ordered) else duration
            if span_end <= span_start:
                continue
            if (
                raw_spans
                and raw_spans[-1]["zone_id"] == samp.zone_id
                and span_start <= raw_spans[-1]["end"] + 0.5
            ):
                raw_spans[-1]["end"] = span_end
                raw_spans[-1]["confs"].append(samp.confidence)
                if samp.description:
                    raw_spans[-1]["notes"].append(samp.description)
            else:
                raw_spans.append(
                    {
                        "zone_id": samp.zone_id,
                        "category": samp.category,
                        "start": span_start,
                        "end": span_end,
                        "confs": [samp.confidence],
                        "notes": [samp.description] if samp.description else [],
                    }
                )

        # Merge across tiny non-competing gaps (e.g. brief inventory/global map blip inside one run)
        consolidated: List[Dict[str, Any]] = []
        for span in raw_spans:
            if span["category"] == "excluded":
                # Keep Home Base / Global Map as strict separator UNLESS short transit <= merge_gap
                consolidated.append(span)
                continue

            # Look back over at most 1 excluded gap <= merge_gap_seconds
            if (
                len(consolidated) >= 2
                and consolidated[-1]["category"] == "excluded"
                and (consolidated[-1]["end"] - consolidated[-1]["start"]) <= self.merge_gap_seconds
                and consolidated[-2]["zone_id"] == span["zone_id"]
            ):
                consolidated.pop()  # drop tiny excluded bridge

            if (
                consolidated
                and consolidated[-1]["zone_id"] == span["zone_id"]
                and (span["start"] - consolidated[-1]["end"]) <= self.merge_gap_seconds
            ):
                consolidated[-1]["end"] = span["end"]
                consolidated[-1]["confs"].extend(span["confs"])
                consolidated[-1]["notes"].extend(span["notes"])
            else:
                consolidated.append(span)

        allowed_categories = {"fixed"}
        if self.include_event_zones:
            allowed_categories.add("event")
        if self.include_resource_zones:
            allowed_categories.add("resource")

        segments: List[ZoneSegment] = []
        for span in consolidated:
            if span["category"] not in allowed_categories:
                continue
            zdef = ZONE_BY_ID.get(span["zone_id"])
            if not zdef or not zdef.playlist_title:
                continue

            padded_start = max(0.0, span["start"] - self.boundary_pad_seconds)
            padded_end = min(duration, span["end"] + self.boundary_pad_seconds)
            # Clamp padding so it never overlaps adjacent existing segment
            if segments and padded_start < segments[-1].end_time:
                padded_start = max(span["start"], segments[-1].end_time)

            seg_dur = padded_end - padded_start
            if seg_dur < self.min_segment_seconds:
                continue

            # Slice & re-zero gameplay events that fall within this zone segment
            seg_events: List[GameplayEvent] = []
            for ev in (events or []):
                ev_t = float(getattr(ev, "start_time", 0.0))
                if padded_start <= ev_t <= padded_end:
                    rel_t = max(0.0, round(ev_t - padded_start, 2))
                    seg_events.append(
                        GameplayEvent(
                            start_time=rel_t,
                            end_time=min(seg_dur, round(rel_t + 1.2, 2)),
                            action_type=str(getattr(ev, "action_type", "combat")),
                            description=str(getattr(ev, "description", zdef.zone_name)),
                        )
                    )
            if not seg_events:
                seg_events = [
                    GameplayEvent(
                        start_time=0.0,
                        end_time=min(seg_dur, 1.2),
                        action_type="navigation",
                        description=f"{zdef.zone_name} Entry & Strategy",
                    ),
                    GameplayEvent(
                        start_time=round(seg_dur * 0.45, 1),
                        end_time=min(seg_dur, round(seg_dur * 0.45 + 1.2, 1)),
                        action_type="combat",
                        description=f"{zdef.zone_name} Combat Clear",
                    ),
                    GameplayEvent(
                        start_time=round(seg_dur * 0.80, 1),
                        end_time=min(seg_dur, round(seg_dur * 0.80 + 1.2, 1)),
                        action_type="loot",
                        description=f"{zdef.zone_name} Loot Extraction",
                    ),
                ]

            avg_conf = sum(span["confs"]) / max(1, len(span["confs"]))
            note_str = "; ".join(dict.fromkeys(span["notes"]))[:160]
            segments.append(
                ZoneSegment(
                    zone_id=zdef.zone_id,
                    zone_name=zdef.zone_name,
                    category=zdef.category,
                    playlist_title=zdef.playlist_title,
                    shorts_playlist_title=zdef.shorts_playlist_title,
                    start_time=padded_start,
                    end_time=padded_end,
                    duration=seg_dur,
                    confidence=avg_conf,
                    detection_source=source_label,
                    events=seg_events,
                    notes=note_str,
                )
            )

        # Rank by zone importance & segment duration if over cap, preserving timeline order for kept clips
        if len(segments) > self.max_segments_per_video:
            ranked = sorted(
                segments,
                key=lambda s: (ZONE_BY_ID[s.zone_id].priority, -s.duration),
            )[: self.max_segments_per_video]
            ranked.sort(key=lambda s: s.start_time)
            return ranked

        return segments

    @staticmethod
    def _clean_ocr_noise(raw_text: str) -> str:
        """Strips iOS Control Center phrases and pinned quest log lines that appear on every HUD."""
        txt = re.sub(r"\s+", " ", (raw_text or "").lower()).strip()
        if any(p in txt for p in ("airdrop receiving off", "airdrop receiving on", "bluetooth not connected")):
            txt = txt.replace("airdrop receiving off", "").replace("airdrop receiving on", "")
        return txt

    @classmethod
    def classify_ocr_frame(cls, raw_text: str) -> Tuple[Optional[ZoneDefinition], bool]:
        """Classifies a raw frame OCR string into `(ZoneDefinition | None, is_explicit_boundary)`.

        Distinguishes Global Map (`Energy XX/200`), Home/Settlement crafting HUD, loading-screen
        location banners (`Abandoned factory`, `Crooked Creek Farm`, etc.) from neutral inventory/combat frames.
        """
        txt = cls._clean_ocr_noise(raw_text)
        if not txt:
            return None, False

        # Ignore mobile OS popups / full-screen ad screens so they never split an active zone run
        if any(m in txt for m in ("app store", "google gemini", "game overlay", "wi-fi", "mobile data")):
            return None, False

        # Global map travel screen detection (handles OCR mangling '/200' -> '/20', '/20v', timer '6h 40m')
        if "global map" in txt or (
            "energy" in txt
            and (
                re.search(r"\b\d{1,3}/20\w*\b", txt)
                or re.search(r"\b\d+h\s+\d+m\b", txt)
                or "find the stolen caps" in txt
                or "another day" in txt
            )
        ):
            return ZONE_BY_ID["global_map"], True

        # Loading screen explicitly naming Home or Settlement
        if ("settlement" in txt and any(t in txt for t in ("acid", "spores", "infect", "temperature"))) or (
            "home" in txt and any(t in txt for t in ("walls", "horde", "raiders"))
        ):
            return ZONE_BY_ID["home_base"], True

        # Specific fixed/event loading banner or exclusive combat/location keywords
        zdef = cls.classify_text_to_zone(txt)
        if zdef is not None:
            is_boundary = zdef.category == "excluded" or any(
                tip in txt for tip in ("snowstorm", "temperature", "loading", "basement", "floor")
            ) or zdef.category in ("fixed", "event")
            return zdef, is_boundary

        # Strong Home Base HUD markers (drone quest & base crafting/furniture)
        if any(
            h in txt
            for h in (
                "assemble the drone",
                "melting",
                "campfire",
                "recycler",
                "chopper luggage",
                "cat tree",
                "unknown box",
                "military locker",
            )
        ):
            return ZONE_BY_ID["home_base"], True

        # Neutral combat / inventory frame (CHEST, INVENTORY, Floater Bloater, AUTO)
        return None, False

    @classmethod
    def propagate_ocr_brackets(
        cls,
        frame_ocr_pairs: List[Tuple[float, str]],
    ) -> List[TimelineSample]:
        """Propagates zone labels across neutral combat/inventory frames inside map-bounded brackets."""
        samples: List[TimelineSample] = []
        active_zone: Optional[ZoneDefinition] = None
        pending_enter_zone: Optional[ZoneDefinition] = None
        last_boundary_idx = 0

        for ts, raw_text in frame_ocr_pairs:
            cleaned = cls._clean_ocr_noise(raw_text)
            zdef, _ = cls.classify_ocr_frame(raw_text)

            # On Global Map, record any zone mentioned with "CURRENT LOCATION: <ZONE> ... ENTER"
            if zdef is not None and zdef.zone_id == "global_map":
                if "current location" in cleaned and "enter" in cleaned:
                    loc_part = cleaned.split("current location", 1)[1]
                    entered = cls.classify_text_to_zone(loc_part)
                    if entered and entered.category in ("fixed", "event", "resource"):
                        pending_enter_zone = entered
                elif "destination" in cleaned:
                    pending_enter_zone = None
            elif zdef is not None and zdef.category == "excluded":
                pending_enter_zone = None

            if zdef is not None:
                if zdef.category in ("fixed", "event", "resource"):
                    # Wait: if "Energy" / "Global Map" wasn't on screen yet (e.g. truncated HUD banner with CURRENT LOCATION + ENTER)
                    if "current location" in cleaned and "enter" in cleaned:
                        pending_enter_zone = zdef
                    # Back-label neutral outside frames in current bracket if they were unclassified
                    for k in range(last_boundary_idx, len(samples)):
                        if samples[k].description == "__neutral__":
                            samples[k] = TimelineSample(
                                timestamp=samples[k].timestamp,
                                zone_id=zdef.zone_id,
                                zone_name=zdef.zone_name,
                                category=zdef.category,
                                confidence=0.75,
                                description=f"{zdef.zone_name} (bracket)",
                            )
                    active_zone = zdef
                else:
                    # Global Map or Home Base terminates active outside-zone bracket
                    active_zone = zdef
                    last_boundary_idx = len(samples) + 1

                samples.append(
                    TimelineSample(
                        timestamp=ts,
                        zone_id=zdef.zone_id,
                        zone_name=zdef.zone_name,
                        category=zdef.category,
                        confidence=0.90,
                        description=raw_text[:80],
                    )
                )
            else:
                if active_zone is not None and active_zone.zone_id == "global_map" and pending_enter_zone is not None:
                    active_zone = pending_enter_zone
                    pending_enter_zone = None

                if active_zone is not None and active_zone.category in ("fixed", "event", "resource"):
                    samples.append(
                        TimelineSample(
                            timestamp=ts,
                            zone_id=active_zone.zone_id,
                            zone_name=active_zone.zone_name,
                            category=active_zone.category,
                            confidence=0.80,
                            description=f"{active_zone.zone_name} active",
                        )
                    )
                else:
                    samples.append(
                        TimelineSample(
                            timestamp=ts,
                            zone_id="home_base",
                            zone_name="Home Base",
                            category="excluded",
                            confidence=0.50,
                            description="__neutral__",
                        )
                    )
        return samples

    def _sample_zone_timeline_ocr(
        self,
        video_path: Path,
        duration: float,
        interval_sec: float = 20.0,
    ) -> Optional[List[TimelineSample]]:
        """Offline fast-seek FFmpeg + chunked OCR zone detector (zero Gemini API cost)."""
        if not video_path.exists() or duration <= 0:
            return None

        import shutil
        import uuid
        from concurrent.futures import ThreadPoolExecutor
        from src.privacy.ad_detector import AdDetector

        scan_dir = video_path.parent / f".zone_ocr_{uuid.uuid4().hex[:8]}"
        scan_dir.mkdir(parents=True, exist_ok=True)
        try:
            timestamps = []
            cur_t = 0.0
            while cur_t < duration:
                timestamps.append(round(cur_t, 2))
                cur_t += interval_sec

            def _extract_and_ocr(ts_list: List[float], prefix: str) -> List[Tuple[float, str]]:
                def _grab(idx_ts: Tuple[int, float]) -> Optional[Tuple[int, float, Path]]:
                    idx, ts = idx_ts
                    fp = scan_dir / f"{prefix}_{idx:05d}.jpg"
                    cmd = [
                        "ffmpeg",
                        "-y",
                        "-ss", f"{ts:.2f}",
                        "-i", str(video_path),
                        "-vframes", "1",
                        "-vf", "scale=1280:-1",
                        "-q:v", "4",
                        str(fp),
                    ]
                    subprocess.run(cmd, capture_output=True, check=False, timeout=15)
                    if fp.exists() and fp.stat().st_size > 500:
                        return idx, ts, fp
                    return None

                with ThreadPoolExecutor(max_workers=6) as pool:
                    extracted = [r for r in pool.map(_grab, enumerate(ts_list)) if r is not None]
                if not extracted:
                    return []

                det = AdDetector()
                frame_files = [fp for _, _, fp in extracted]
                ocr_map: Dict[str, str] = {}
                for i in range(0, len(frame_files), 20):
                    chunk = frame_files[i:i + 20]
                    ocr_map.update(det._run_windows_native_ocr(chunk))

                if not ocr_map:
                    try:
                        import easyocr  # type: ignore
                        reader = easyocr.Reader(["en"], gpu=False, verbose=False)
                        for fp in frame_files:
                            res = reader.readtext(str(fp), detail=0)
                            ocr_map[str(fp.resolve())] = " ".join(res)
                    except Exception:
                        return []

                return [
                    (ts, ocr_map.get(str(fp.resolve()), "").strip())
                    for _, ts, fp in extracted
                ]

            pairs = _extract_and_ocr(timestamps, "coarse")
            if len(pairs) < 2:
                return None

            # Fine 2.5s refinement around any transition into/out of global_map or home_base
            # so brief 2-4s loading banners ("Abandoned factory", "Crooked Creek Farm") are never missed.
            refine_ts: List[float] = []
            seen_ts = {ts for ts, _ in pairs}
            prev_cls = None
            for i, (ts, raw) in enumerate(pairs):
                cur_z, _ = self.classify_ocr_frame(raw)
                cur_id = cur_z.zone_id if cur_z else None
                if i > 0 and prev_cls in ("global_map", "home_base") and cur_id != prev_cls:
                    win_start = pairs[i - 1][0]
                    win_end = ts
                    t_cur = win_start + 2.5
                    while t_cur < win_end:
                        rt = round(t_cur, 2)
                        if rt not in seen_ts:
                            refine_ts.append(rt)
                            seen_ts.add(rt)
                        t_cur += 2.5
                prev_cls = cur_id

            if refine_ts:
                fine_pairs = _extract_and_ocr(sorted(refine_ts), "fine")
                pairs.extend(fine_pairs)
                pairs.sort(key=lambda p: p[0])

            return self.propagate_ocr_brackets(pairs)
        except Exception as err:
            logger.warning(f"Offline OCR zone timeline scan degraded ({err})")
            return None
        finally:
            shutil.rmtree(scan_dir, ignore_errors=True)

    def detect_zone_segments(
        self,
        video_path: Path,
        events: Optional[List[GameplayEvent]] = None,
        video_duration: Optional[float] = None,
    ) -> List[ZoneSegment]:
        """Detects clean, standalone zone segments within ``video_path``."""
        duration = float(video_duration) if video_duration else self._probe_duration(video_path)
        if duration <= 0 and events:
            duration = max(float(getattr(e, "end_time", 0.0)) for e in events) + 30.0
        if duration <= 0:
            return []

        gemini_samples = self._sample_zone_timeline_gemini(video_path, duration)
        if gemini_samples:
            segments = self.merge_and_filter_segments(
                samples=gemini_samples,
                duration=duration,
                source_label="gemini_timeline",
                events=events,
            )
            if segments:
                logger.info(
                    f"ZoneSplitter detected {len(segments)} standalone zone clip(s) via Gemini Vision",
                    extra_data={"segments": [s.to_dict() for s in segments]},
                )
                return segments

        ocr_samples = self._sample_zone_timeline_ocr(video_path, duration)
        if ocr_samples:
            segments = self.merge_and_filter_segments(
                samples=ocr_samples,
                duration=duration,
                source_label="local_ocr_scan",
                events=events,
            )
            if segments:
                logger.info(
                    f"ZoneSplitter detected {len(segments)} standalone zone clip(s) via local OCR scan",
                    extra_data={"segments": [s.to_dict() for s in segments]},
                )
                return segments

        ev_samples = self._samples_from_events(events, duration)
        segments = self.merge_and_filter_segments(
            samples=ev_samples,
            duration=duration,
            source_label="event_keywords",
            events=events,
        )
        logger.info(
            f"ZoneSplitter detected {len(segments)} standalone zone clip(s) via timeline events",
            extra_data={"segments": [s.to_dict() for s in segments]},
        )
        return segments

    def extract_zone_clip(
        self,
        source_video: Path,
        segment: ZoneSegment,
        output_path: Path,
        preset: str = "veryfast",
    ) -> Path:
        """Extracts frame-accurate standalone MP4 clip for a single ``ZoneSegment``."""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        seg_duration = max(1.0, segment.end_time - segment.start_time)
        cmd = [
            "ffmpeg",
            "-y",
            "-ss", f"{segment.start_time:.2f}",
            "-i", str(source_video),
            "-t", f"{seg_duration:.2f}",
            "-c:v", "libx264",
            "-preset", preset,
            "-crf", "20",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            str(output_path),
        ]
        try:
            subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=600)
            logger.info(
                f"Extracted {segment.zone_name} segment ({segment.start_time:.1f}s -> {segment.end_time:.1f}s) to {output_path.name}",
                extra_data=segment.to_dict(),
            )
            return output_path
        except Exception as err:
            raise VideoProcessingError(
                operation="extract_zone_clip",
                root_cause=str(err),
                recovery_action="Verify FFmpeg availability, source video integrity, and disk space.",
                file_path=str(source_video),
                status="FAILED",
            )

    @staticmethod
    def build_zone_metadata(
        segment: ZoneSegment,
        episode_number: Optional[int] = None,
        main_video_url: Optional[str] = None,
        thumbnail_path: Optional[Path] = None,
        music_track: Optional[Any] = None,
        privacy_status: str = "private",
        publish_at: Optional[str] = None,
        caption_tracks: Optional[Dict[str, Tuple[Path, str]]] = None,
    ) -> Any:
        """Builds dedicated VideoPublishMetadata tailored to an isolated LDoE Zone video."""
        from src.publisher.youtube_client import VideoPublishMetadata

        slug_tag = re.sub(r"[^A-Za-z0-9]", "", segment.zone_name)
        ep_ref = f" (From Ep #{episode_number})" if episode_number else ""
        title = f"{segment.zone_name} Full Clear & Loot Run! | LDoE Guide"
        if episode_number:
            candidate_with_ep = f"{segment.zone_name} Clear & Loot! | LDoE #{episode_number}"
            if len(candidate_with_ep) <= 60:
                title = candidate_with_ep

        chapter_lines = []
        has_zero = False
        for ev in segment.events:
            st = float(getattr(ev, "start_time", 0.0))
            if st < 1.0:
                has_zero = True
                st = 0.0
            mins = int(st // 60)
            secs = int(st % 60)
            chapter_lines.append(f"{mins:02d}:{secs:02d} 📍 {getattr(ev, 'description', segment.zone_name)}")
        if not has_zero:
            chapter_lines.insert(0, f"00:00 📍 Entering {segment.zone_name}")

        desc_lines = [
            f"Standalone {segment.zone_name} Guide & Walkthrough in Last Day on Earth: Survival! 🧟‍♂️🔥",
            "",
            (
                f"Isolated {segment.zone_name} run{ep_ref} — zero filler, "
                "focused strictly on location strategy, combat clear, and loot extraction."
            ),
            "",
        ]
        if main_video_url and "http" in main_video_url:
            desc_lines.extend([f"📺 Watch the full survival episode here: {main_video_url}", ""])

        desc_lines.extend(
            [
                "⏱️ TIMESTAMPS & CHAPTERS:",
                *chapter_lines,
                "",
                "💬 Drop your best loot pull or wall-trick tips in the comments!",
                "",
                f"#LastDayOnEarth #LDoE #{slug_tag} #LDoEGuide #ZombieSurvival",
            ]
        )

        tags = [
            "Last Day on Earth",
            "Last Day on Earth Survival",
            "LDoE",
            segment.zone_name,
            f"LDoE {segment.zone_name}",
            f"{segment.zone_name} guide",
            f"{segment.zone_name} walkthrough",
            "Last Day on Earth zone guide",
            "Zombie Survival",
        ]

        return VideoPublishMetadata(
            title=title,
            description="\n".join(desc_lines),
            tags=tags,
            category_id="20",
            privacy_status=privacy_status,
            thumbnail_path=str(thumbnail_path) if thumbnail_path else None,
            title_candidates={"action": title},
            episode_number=episode_number,
            events=segment.events,
            publish_at=publish_at,
            caption_tracks=caption_tracks,
            playlist_title=segment.playlist_title,
            skip_episode_advance=True,
            zone_name=segment.zone_name,
        )
