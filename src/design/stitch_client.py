"""Google Stitch AI Design client for intros, gaming profiles, thumbnails, playlist covers, and end-screens.

Google Stitch (`stitch.withgoogle.com`, endpoint `https://stitch.googleapis.com/mcp`) is a
free-to-use Google Labs service (not open-source; rate-limited by daily/monthly free Labs quota).
When `STITCH_ENABLED=true` and `STITCH_API_KEY` is configured, this client calls Stitch's MCP
JSON-RPC tools (`create_project`, `generate_screen_from_text`, `get_screen`), downloads the
rendered PNG screenshot and HTML/Tailwind source, and resizes the graphic to exact YouTube/FFmpeg
dimensions. Whenever Stitch is disabled, unconfigured, or rate-limited, callers degrade smoothly
to the built-in Pillow/FFmpeg rendering pipeline.
"""

import base64
import json
import os
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import requests
from PIL import Image, ImageDraw, ImageFont

from src.logging_config import get_logger

logger = get_logger(component="StitchDesignClient")


class DesignAssetType(str, Enum):
    INTRO_CARD = "intro_card"
    GAMING_PROFILE = "gaming_profile"
    THUMBNAIL = "thumbnail"
    PLAYLIST_COVER = "playlist_cover"
    ENDSCREEN_SLATE = "endscreen_slate"


ASSET_DIMENSIONS: Dict[DesignAssetType, Tuple[int, int]] = {
    DesignAssetType.INTRO_CARD: (1920, 1080),
    DesignAssetType.GAMING_PROFILE: (1920, 1080),
    DesignAssetType.THUMBNAIL: (1280, 720),
    DesignAssetType.PLAYLIST_COVER: (1280, 720),
    DesignAssetType.ENDSCREEN_SLATE: (1920, 1080),
}


@dataclass
class DesignSpec:
    """Parameters describing a visual asset to generate."""

    asset_type: DesignAssetType
    title: str
    subtitle: str = ""
    episode_number: Optional[int] = None
    player_name: str = "Survivor"
    player_id: str = "CLASSIFIED"
    clan_name: str = "Wasteland Unit"
    expose_player_profile: bool = False
    theme_accent: str = "#E5A93C"
    extra_context: str = ""


@dataclass
class GeneratedDesign:
    """Result returned after generating/downloading a design asset."""

    asset_type: DesignAssetType
    image_path: Path
    html_path: Optional[Path] = None
    source: str = "stitch_mcp"  # "stitch_mcp" | "local_fallback"
    screen_id: Optional[str] = None
    project_id: Optional[str] = None


class BaseDesignClient(ABC):
    """Interface for automated visual asset design generators."""

    @abstractmethod
    def generate_design(
        self,
        spec: DesignSpec,
        output_dir: Path,
        allow_local_fallback: bool = False,
    ) -> Optional[GeneratedDesign]:
        """Generates a visual asset matching `spec` and saves it under `output_dir`."""
        pass


class StitchDesignClient(BaseDesignClient):
    """Calls Google Stitch MCP (`https://stitch.googleapis.com/mcp`) with safe local degradation."""

    DEFAULT_ENDPOINT = "https://stitch.googleapis.com/mcp"

    def __init__(
        self,
        api_key: Optional[str] = None,
        enabled: bool = False,
        project_id: Optional[str] = None,
        model_id: str = "",
        endpoint: str = DEFAULT_ENDPOINT,
        timeout_sec: float = 90.0,
    ) -> None:
        self.api_key = (api_key if api_key is not None else os.getenv("STITCH_API_KEY", "")).strip()
        self.enabled = enabled
        self.project_id = (project_id if project_id is not None else os.getenv("STITCH_PROJECT_ID", "")).strip()
        self.model_id = model_id
        self.endpoint = endpoint or self.DEFAULT_ENDPOINT
        self.timeout_sec = timeout_sec
        self._rpc_id = 0

    def is_configured(self) -> bool:
        """Returns True only when Stitch is enabled and an API key is available."""
        return bool(self.enabled and self.api_key)

    @staticmethod
    def build_prompt(spec: DesignSpec) -> str:
        """Constructs a high-contrast tactical design prompt respecting player anonymity."""
        w, h = ASSET_DIMENSIONS.get(spec.asset_type, (1920, 1080))
        ep_tag = f"EPISODE #{spec.episode_number}" if spec.episode_number is not None else "SURVIVAL SERIES"
        if spec.expose_player_profile:
            identity_block = (
                f"Survivor Name: {spec.player_name} | Player ID: {spec.player_id} | Clan: {spec.clan_name}"
            )
        else:
            identity_block = "Survivor Name: ANONYMOUS SURVIVOR | Status: VERIFIED | Sector: CLASSIFIED"

        base_style = (
            f"Dark post-apocalyptic tactical military HUD aesthetic for 'Last Day on Earth: Survival'. "
            f"Canvas {w}x{h} (16:9 widescreen), charcoal steel background (#0F1419), distressed amber-gold "
            f"borders ({spec.theme_accent}), sharp stencil typography, subtle warning stripes, zero clutter."
        )

        if spec.asset_type == DesignAssetType.INTRO_CARD:
            return (
                f"Design a full-screen {w}x{h} YouTube video intro splash card. {base_style} "
                f"Center header: 'LAST DAY ON EARTH: SURVIVAL'. Subheader: '{ep_tag} — {spec.title}'. "
                f"Include a sleek tactical dossier footer card displaying: {identity_block}."
            )
        if spec.asset_type == DesignAssetType.GAMING_PROFILE:
            return (
                f"Design a {w}x{h} gaming survivor dossier & squad recruitment card. {base_style} "
                f"Showcase {identity_block}, mission badge '{spec.title}', survival rank meter, and bunker clearance."
            )
        if spec.asset_type == DesignAssetType.THUMBNAIL:
            return (
                f"Design a high-CTR {w}x{h} YouTube gaming thumbnail layout frame. {base_style} "
                f"Include bold distressed badge '{ep_tag}', punchy 2-4 word hook '{spec.title}', "
                f"and transparent/dark-tinted center zone for gameplay action. {spec.extra_context}".strip()
            )
        if spec.asset_type == DesignAssetType.PLAYLIST_COVER:
            return (
                f"Design a {w}x{h} YouTube playlist cover artwork for '{spec.title}'. {base_style} "
                f"Subtitle: '{spec.subtitle or 'Official Survival Walkthroughs'}'. Bold emblem, clean series branding."
            )
        return (
            f"Design a {w}x{h} YouTube end-screen slate with two framed 16:9 placeholder boxes "
            f"('NEXT EPISODE' & 'FULL PLAYLIST') and a centered 'SUBSCRIBE' tactical badge. {base_style}"
        )

    def _call_mcp_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Executes a JSON-RPC 2.0 `tools/call` request against Stitch MCP."""
        self._rpc_id += 1
        payload = {
            "jsonrpc": "2.0",
            "id": self._rpc_id,
            "method": "tools/call",
            "params": {
                "name": tool_name,
                "arguments": arguments,
            },
        }
        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self.api_key,
        }
        resp = requests.post(
            self.endpoint,
            headers=headers,
            json=payload,
            timeout=self.timeout_sec,
        )
        if resp.status_code == 429:
            raise RuntimeError("Stitch MCP RATE_LIMITED (HTTP 429): free tier daily/minute limit reached.")
        resp.raise_for_status()
        body = resp.json()
        if "error" in body and body["error"]:
            raise RuntimeError(f"Stitch MCP error on {tool_name}: {body['error']}")
        result = body.get("result") or {}
        if result.get("isError"):
            raise RuntimeError(f"Stitch MCP tool {tool_name} returned error: {result.get('content')}")
        return self._extract_structured_result(result)

    @staticmethod
    def _extract_structured_result(result: Dict[str, Any]) -> Dict[str, Any]:
        """Normalizes MCP `structuredContent` or JSON text payload inside `content`."""
        if isinstance(result.get("structuredContent"), dict):
            return result["structuredContent"]
        for item in result.get("content", []):
            if isinstance(item, dict) and item.get("type") == "text":
                raw = (item.get("text") or "").strip()
                if raw.startswith("{"):
                    try:
                        parsed = json.loads(raw)
                        if isinstance(parsed, dict):
                            return parsed
                    except json.JSONDecodeError:
                        pass
        return result

    @staticmethod
    def _extract_id(data: Dict[str, Any], keys: Tuple[str, ...]) -> Optional[str]:
        for k in keys:
            val = data.get(k)
            if isinstance(val, str) and val.strip():
                return val.strip().split("/")[-1]
        return None

    @staticmethod
    def _resize_image_to_target(image_path: Path, target_size: Tuple[int, int]) -> Path:
        """Resizes/crops downloaded Stitch PNG cleanly to exact target dimensions."""
        with Image.open(image_path) as im:
            rgb = im.convert("RGB")
            if rgb.size != target_size:
                rgb = rgb.resize(target_size, Image.Resampling.LANCZOS)
            rgb.save(image_path, format="PNG")
        return image_path

    def _render_local_fallback(self, spec: DesignSpec, output_dir: Path) -> GeneratedDesign:
        """Generates a clean local Pillow tactical graphic when Stitch is unavailable."""
        output_dir.mkdir(parents=True, exist_ok=True)
        w, h = ASSET_DIMENSIONS.get(spec.asset_type, (1920, 1080))
        slug = re.sub(r"[^a-z0-9_-]+", "_", f"{spec.asset_type.value}_{spec.episode_number or 'series'}".lower())
        out_img = output_dir / f"{slug}_fallback.png"

        img = Image.new("RGB", (w, h), color=(15, 20, 25))
        draw = ImageDraw.Draw(img)
        accent = (229, 169, 60)

        # Tactical frame & accent top bar
        margin = max(24, int(w * 0.03))
        draw.rectangle([margin, margin, w - margin, h - margin], outline=accent, width=4)
        draw.rectangle([margin, margin, w - margin, margin + 10], fill=accent)

        font_lg = ImageFont.load_default()
        font_md = ImageFont.load_default()
        for font_cand, sz in (
            ("C:/Windows/Fonts/impact.ttf", int(h * 0.065)),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", int(h * 0.065)),
        ):
            if Path(font_cand).exists():
                font_lg = ImageFont.truetype(font_cand, sz)
                font_md = ImageFont.truetype(font_cand, max(20, int(sz * 0.48)))
                break

        ep_str = f"EPISODE #{spec.episode_number} — " if spec.episode_number is not None else ""
        header = "LAST DAY ON EARTH : SURVIVAL"
        title_line = f"{ep_str}{spec.title}".upper()[:64]
        identity_line = (
            f"{spec.player_name} | {spec.player_id} | {spec.clan_name}"
            if spec.expose_player_profile
            else "SURVIVOR DOSSIER // ANONYMOUS MODE"
        )

        draw.text((w // 2, int(h * 0.30)), header, fill=accent, font=font_lg, anchor="mm")
        draw.text((w // 2, int(h * 0.48)), title_line, fill=(245, 247, 250), font=font_md, anchor="mm")
        draw.text((w // 2, int(h * 0.68)), identity_line, fill=(176, 190, 197), font=font_md, anchor="mm")

        img.save(out_img, format="PNG")
        return GeneratedDesign(
            asset_type=spec.asset_type,
            image_path=out_img,
            source="local_fallback",
        )

    def generate_design(
        self,
        spec: DesignSpec,
        output_dir: Path,
        allow_local_fallback: bool = False,
    ) -> Optional[GeneratedDesign]:
        """Generates a Stitch UI/graphic asset and downloads its screenshot + HTML locally."""
        output_dir.mkdir(parents=True, exist_ok=True)
        target_size = ASSET_DIMENSIONS.get(spec.asset_type, (1920, 1080))

        if not self.is_configured():
            logger.info(
                "Google Stitch disabled or STITCH_API_KEY missing; skipping remote Stitch call.",
                extra_data={"asset_type": spec.asset_type.value, "enabled": self.enabled},
            )
            return self._render_local_fallback(spec, output_dir) if allow_local_fallback else None

        try:
            proj_id = self.project_id
            if not proj_id:
                proj_res = self._call_mcp_tool("create_project", {"title": "LDoE Survival Design Studio"})
                proj_id = self._extract_id(proj_res, ("projectId", "id", "name")) or ""
                if not proj_id:
                    raise RuntimeError(f"Stitch create_project returned no projectId: {proj_res}")
                self.project_id = proj_id

            prompt = self.build_prompt(spec)
            gen_args: Dict[str, Any] = {
                "projectId": proj_id,
                "prompt": prompt,
                "deviceType": "DESKTOP",
            }
            if self.model_id and self.model_id != "MODEL_ID_UNSPECIFIED":
                gen_args["modelId"] = self.model_id
            gen_res = self._call_mcp_tool("generate_screen_from_text", gen_args)
            screen_data = gen_res
            # Stitch MCP returns screen objects inside outputComponents -> design -> screens
            if "screenshot" not in screen_data:
                for comp in gen_res.get("outputComponents", []) or []:
                    design_obj = comp.get("design") if isinstance(comp, dict) else None
                    screens = (design_obj or {}).get("screens", []) if isinstance(design_obj, dict) else []
                    if screens:
                        screen_data = screens[0]
                        break
                    if isinstance(comp, dict) and "screenshot" in comp:
                        screen_data = comp
                        break

            screen_id = self._extract_id(screen_data, ("screenId", "id", "name"))
            if screen_id and "screenshot" not in screen_data:
                screen_data = self._call_mcp_tool(
                    "get_screen",
                    {"name": f"projects/{proj_id}/screens/{screen_id}"},
                )

            screenshot_url = (screen_data.get("screenshot") or {}).get("downloadUrl")
            html_url = (screen_data.get("htmlCode") or {}).get("downloadUrl")
            if not screenshot_url:
                raise RuntimeError(f"Stitch get_screen returned no screenshot.downloadUrl: {screen_data}")

            slug = re.sub(r"[^a-z0-9_-]+", "_", f"{spec.asset_type.value}_{spec.episode_number or 'series'}".lower())
            img_path = output_dir / f"{slug}_stitch.png"
            dl_headers = {"X-Goog-Api-Key": self.api_key} if self.api_key else {}
            img_resp = requests.get(screenshot_url, headers=dl_headers, timeout=self.timeout_sec)
            img_resp.raise_for_status()
            raw_bytes = img_resp.content
            if raw_bytes[:1] == b"{":
                try:
                    envelope = json.loads(raw_bytes.decode("utf-8"))
                    if isinstance(envelope, dict) and "dataString" in envelope:
                        raw_bytes = base64.b64decode(envelope["dataString"])
                except Exception:
                    pass
            img_path.write_bytes(raw_bytes)
            self._resize_image_to_target(img_path, target_size)

            html_path: Optional[Path] = None
            if html_url:
                html_resp = requests.get(html_url, headers=dl_headers, timeout=self.timeout_sec)
                if html_resp.ok:
                    html_text = html_resp.text
                    if html_text.lstrip().startswith("{"):
                        try:
                            env_html = json.loads(html_text)
                            if isinstance(env_html, dict) and "dataString" in env_html:
                                html_text = base64.b64decode(env_html["dataString"]).decode("utf-8", errors="replace")
                        except Exception:
                            pass
                    html_path = output_dir / f"{slug}_stitch.html"
                    html_path.write_text(html_text, encoding="utf-8")

            logger.info(
                "Generated Google Stitch design asset",
                extra_data={"asset_type": spec.asset_type.value, "image_path": str(img_path), "screen_id": screen_id},
            )
            return GeneratedDesign(
                asset_type=spec.asset_type,
                image_path=img_path,
                html_path=html_path,
                source="stitch_mcp",
                screen_id=screen_id,
                project_id=proj_id,
            )
        except Exception as e:
            logger.warning(
                f"Google Stitch design generation degraded: {e}",
                extra_data={
                    "operation": "generate_design",
                    "component": "StitchDesignClient",
                    "file": str(output_dir),
                    "root_cause": str(e),
                    "recovery_action": "Using local Pillow/FFmpeg rendering fallback.",
                    "status": "DEGRADED",
                },
            )
            return self._render_local_fallback(spec, output_dir) if allow_local_fallback else None
