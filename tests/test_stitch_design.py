"""Unit tests for Google Stitch AI Design Engine integration and fallbacks."""

import io
from dataclasses import dataclass
from unittest.mock import MagicMock, patch

from PIL import Image

from src.config import StitchSettings
from src.design.stitch_client import DesignAssetType, DesignSpec, StitchDesignClient
from src.processor.thumbnail_generator import ThumbnailGenerator
from src.processor.video_processor import VideoProcessor


def _make_png_bytes(width: int = 800, height: int = 600) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(25, 35, 45)).save(buf, format="PNG")
    return buf.getvalue()


def test_stitch_settings_defaults(monkeypatch):
    monkeypatch.delenv("STITCH_ENABLED", raising=False)
    monkeypatch.delenv("STITCH_API_KEY", raising=False)
    monkeypatch.delenv("STITCH_PROJECT_ID", raising=False)
    monkeypatch.delenv("STITCH_OUTPUT_DIR", raising=False)
    cfg = StitchSettings()
    assert cfg.enabled is False
    assert cfg.api_key == ""
    assert cfg.endpoint == "https://stitch.googleapis.com/mcp"


def test_stitch_prompt_respects_anonymity_toggle():
    anon_spec = DesignSpec(
        asset_type=DesignAssetType.INTRO_CARD,
        title="Bunker Raid",
        episode_number=165,
        player_name="adistar656",
        player_id="#9045",
        clan_name="Stark029",
        expose_player_profile=False,
    )
    anon_prompt = StitchDesignClient.build_prompt(anon_spec)
    assert "adistar656" not in anon_prompt
    assert "#9045" not in anon_prompt
    assert "Stark029" not in anon_prompt
    assert "ANONYMOUS SURVIVOR" in anon_prompt

    pub_spec = DesignSpec(
        asset_type=DesignAssetType.GAMING_PROFILE,
        title="Bunker Raid",
        episode_number=165,
        player_name="adistar656",
        player_id="#9045",
        clan_name="Stark029",
        expose_player_profile=True,
    )
    pub_prompt = StitchDesignClient.build_prompt(pub_spec)
    assert "adistar656" in pub_prompt
    assert "#9045" in pub_prompt
    assert "Stark029" in pub_prompt


def test_stitch_client_mcp_generation_and_resize(monkeypatch, tmp_path):
    monkeypatch.delenv("STITCH_PROJECT_ID", raising=False)
    client = StitchDesignClient(api_key="test-stitch-key", enabled=True, project_id="")
    png_bytes = _make_png_bytes(800, 450)

    def fake_post(url, headers=None, json=None, timeout=None):
        tool = json["params"]["name"]
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        if tool == "create_project":
            resp.json.return_value = {"result": {"structuredContent": {"projectId": "proj_1"}}}
        elif tool == "generate_screen_from_text":
            resp.json.return_value = {"result": {"structuredContent": {"screenId": "scr_1"}}}
        elif tool == "get_screen":
            assert "name" in json["params"]["arguments"]
            resp.json.return_value = {
                "result": {
                    "structuredContent": {
                        "screenshot": {"downloadUrl": "https://cdn.example/screen.png"},
                        "htmlCode": {"downloadUrl": "https://cdn.example/screen.html"},
                    }
                }
            }
        return resp

    def fake_get(url, headers=None, timeout=None):
        resp = MagicMock()
        resp.ok = True
        resp.raise_for_status.return_value = None
        if url.endswith(".png"):
            resp.content = png_bytes
        else:
            resp.text = "<html><body><h1>LDoE</h1></body></html>"
        return resp

    with (
        patch("src.design.stitch_client.requests.post", side_effect=fake_post),
        patch("src.design.stitch_client.requests.get", side_effect=fake_get),
    ):
        design = client.generate_design(
            DesignSpec(asset_type=DesignAssetType.THUMBNAIL, title="RED CRATE", episode_number=165),
            output_dir=tmp_path,
        )

    assert design is not None
    assert design.source == "stitch_mcp"
    assert design.project_id == "proj_1"
    assert design.screen_id == "scr_1"
    assert design.image_path.exists()
    assert design.html_path is not None and design.html_path.exists()
    with Image.open(design.image_path) as im:
        assert im.size == (1280, 720)


def test_stitch_client_degrades_gracefully_on_rate_limit_or_missing_key(tmp_path):
    unconfigured = StitchDesignClient(api_key="", enabled=False)
    assert unconfigured.generate_design(
        DesignSpec(asset_type=DesignAssetType.INTRO_CARD, title="Test"),
        output_dir=tmp_path,
        allow_local_fallback=False,
    ) is None

    fallback_design = unconfigured.generate_design(
        DesignSpec(asset_type=DesignAssetType.PLAYLIST_COVER, title="LDoE Series"),
        output_dir=tmp_path,
        allow_local_fallback=True,
    )
    assert fallback_design is not None
    assert fallback_design.source == "local_fallback"
    assert fallback_design.image_path.exists()

    rate_limited = StitchDesignClient(api_key="test-key", enabled=True, project_id="proj_1")
    mock_429 = MagicMock(status_code=429)
    with patch("src.design.stitch_client.requests.post", return_value=mock_429):
        res = rate_limited.generate_design(
            DesignSpec(asset_type=DesignAssetType.ENDSCREEN_SLATE, title="Outro"),
            output_dir=tmp_path,
            allow_local_fallback=True,
        )
    assert res is not None
    assert res.source == "local_fallback"


def test_playlist_cover_and_prebuilt_intro_integration(tmp_path):
    thumb_gen = ThumbnailGenerator(output_dir=tmp_path)
    cover = thumb_gen.generate_playlist_cover(
        playlist_title="Last Day on Earth: Survival",
        output_path=tmp_path / "cover.png",
        stitch_client=StitchDesignClient(api_key="", enabled=False),
    )
    assert cover.exists()
    with Image.open(cover) as im:
        assert im.size == (1280, 720)

    proc = VideoProcessor(output_dir=tmp_path)
    main_v = tmp_path / "main.mp4"
    main_v.write_bytes(b"video")
    bg_img = tmp_path / "stitch_intro.png"
    bg_img.write_bytes(_make_png_bytes(1920, 1080))
    out_v = tmp_path / "out.mp4"

    with patch("src.processor.video_processor.subprocess.run", return_value=MagicMock(returncode=0)) as mock_run:
        proc.apply_intro(
            main_video=main_v,
            output_video=out_v,
            intro_style="bumper",
            intro_bg_image=bg_img,
            use_prebuilt_bumper_image=True,
        )
    cmd_str = " ".join(mock_run.call_args.args[0])
    assert "drawtext=" not in cmd_str
    assert "scale=1920:1080" in cmd_str


def test_stitch_templates_apply_only_after_min_episode_cutoff(tmp_path, monkeypatch):
    """Historical episodes <=166 stay untouched while >=167 automatically adapt Google Stitch templates."""
    monkeypatch.chdir(tmp_path)

    legacy_dir = tmp_path / "data" / "thumbnails"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    # Historical episode 166 vs stale pre-baked episode 167 placeholder
    ep166_bytes = _make_png_bytes(1280, 720)
    (legacy_dir / "episode_166.jpg").write_bytes(ep166_bytes)
    legacy_167 = tmp_path / "legacy_167.jpg"
    Image.new("RGB", (1280, 720), color=(200, 10, 10)).save(legacy_167, format="JPEG")
    (legacy_dir / "episode_167.jpg").write_bytes(legacy_167.read_bytes())

    # Distinct Stitch bunker template color so we can confirm it was used instead of legacy_167
    stitch_dir = legacy_dir / "stitch_templates"
    stitch_dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1280, 720), color=(15, 95, 165)).save(stitch_dir / "bunker_template.jpg", format="JPEG")

    tg = ThumbnailGenerator(output_dir=tmp_path / "out", stitch_min_episode=167)

    # 1. Episode 166 keeps legacy curated file untouched
    out_166 = tmp_path / "out" / "ep166.jpg"
    tg.generate_thumbnail(video_path=tmp_path / "missing.mp4", output_path=out_166, episode_number=166)
    assert out_166.read_bytes() == ep166_bytes
    assert not (legacy_dir / "stitch_episodes" / "episode_166.jpg").exists()

    # 2. Episode 167 bypasses stale pre-baked episode_167.jpg and uses Stitch bunker_template
    @dataclass
    class _Ev:
        description: str
        start_time: float = 10.0

    out_167 = tmp_path / "out" / "ep167.jpg"
    tg.generate_thumbnail(
        video_path=tmp_path / "missing.mp4",
        output_path=out_167,
        events=[_Ev("Bunker Alfa Floor 3 Clear")],
        episode_number=167,
    )
    assert out_167.exists()
    assert out_167.read_bytes() != (legacy_dir / "episode_167.jpg").read_bytes()
    assert (legacy_dir / "stitch_episodes" / "episode_167.jpg").exists()
