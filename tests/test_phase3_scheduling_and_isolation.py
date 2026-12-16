"""Phase 3 tests: conflict-free YouTube scheduling, distinct zone thumbnails, and playlist isolation."""

import io
import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

from src.config import get_settings
from src.processor.thumbnail_generator import ThumbnailGenerator
from src.processor.zone_packager import ZonePackager
from src.publisher.playlist_manager import PlaylistManager
from src.publisher.queue_manager import PublishingQueueManager
from src.publisher.youtube_client import VideoPublishMetadata, YouTubeClient
from src.subtitles.event_analyzer import GameplayEvent


def _make_jpg_bytes(width: int = 1280, height: int = 720, color=(45, 55, 65)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="JPEG")
    return buf.getvalue()


def test_zone_packager_reserves_distinct_scheduled_slots_across_multiple_zones(tmp_path):
    """Multi-zone batches receive strictly non-colliding publishAt timestamps and zone-tagged Shorts."""
    packager = ZonePackager()
    src = tmp_path / "source.mp4"
    src.write_bytes(b"video")

    settings = get_settings()
    settings.zone_splitting.output_dir = tmp_path / "zones"
    settings.zone_splitting.min_segment_seconds = 60.0
    settings.zone_splitting.merge_gap_seconds = 10.0
    settings.youtube.scheduled_publish = True
    settings.shorts.enabled = True
    settings.shorts.upload_shorts = True

    qfile = tmp_path / "publishing_queue.json"
    queue_mgr = PublishingQueueManager(queue_file=qfile)

    events = [
        GameplayEvent(10.0, 11.2, "navigation", "Entering Bunker Alfa"),
        GameplayEvent(90.0, 91.2, "loot", "Alfa Green Crate"),
        GameplayEvent(130.0, 131.2, "navigation", "Global Map"),
        GameplayEvent(160.0, 161.2, "navigation", "Entering Abandoned Factory"),
        GameplayEvent(250.0, 251.2, "loot", "Factory Basement"),
    ]

    processor = MagicMock()
    processor.render.side_effect = lambda **kw: (Path(kw["output_video"]).write_bytes(b"v"), Path(kw["output_video"]))[1]
    audio_mixer = MagicMock()
    audio_mixer.create_random_loop_sequence.side_effect = RuntimeError("skip")
    thumb_gen = MagicMock()
    thumb_gen.generate_thumbnail.side_effect = lambda **kw: (Path(kw["output_path"]).write_bytes(b"j"), Path(kw["output_path"]))[1]

    captured_zone_metas = []
    captured_short_metas = []
    publisher = MagicMock()
    publisher.generate_zone_metadata.side_effect = lambda **kw: captured_zone_metas.append(kw) or MagicMock(title=kw["segment"].zone_name)

    upload_counter = {"n": 0}

    def fake_upload(video_path, meta):
        upload_counter["n"] += 1
        if hasattr(meta, "zone_name") and hasattr(meta, "playlist_title") and "Shorts" in str(meta.playlist_title):
            captured_short_metas.append(meta)
        return f"https://youtu.be/VID{upload_counter['n']}"

    publisher.upload_video.side_effect = fake_upload

    short_clip = tmp_path / "short1.mp4"
    short_clip.write_bytes(b"short")
    with patch(
        "src.processor.shorts_generator.ShortsGenerator.extract_and_render_companion_shorts",
        return_value=[(short_clip, {"headline": "BOSS CLEAR", "subtitle": "Fast run"})],
    ):
        results = packager.package_segments(
            source_video_path=src,
            episode_number=176,
            main_youtube_url="https://youtu.be/MAIN176",
            events=events,
            video_duration=300.0,
            settings=settings,
            processor=processor,
            audio_mixer=audio_mixer,
            thumbnail_gen=thumb_gen,
            publisher=publisher,
            queue_mgr=queue_mgr,
            local_only=False,
            uploaded_to_youtube=True,
        )

    assert len(results) == 2
    publish_times = [m["publish_at"] for m in captured_zone_metas]
    assert all(m["privacy_status"] == "private" for m in captured_zone_metas)
    assert len(set(publish_times)) == 2  # Zero slot collisions!
    assert thumb_gen.generate_thumbnail.call_args_list[0].kwargs["badge_text"] == "ALFA"
    assert thumb_gen.generate_thumbnail.call_args_list[1].kwargs["badge_text"] == "FACTORY"
    assert all(m.zone_name in ("Bunker Alfa", "Abandoned Factory") and m.skip_episode_advance for m in captured_short_metas)


def test_zone_thumbnail_uses_stitch_template_without_touching_main_episode_archive(tmp_path, monkeypatch):
    """Zone thumbnails use Stitch zone templates & custom badge without writing into data/thumbnails."""
    monkeypatch.chdir(tmp_path)
    stitch_dir = tmp_path / "data" / "thumbnails" / "stitch_templates"
    stitch_dir.mkdir(parents=True, exist_ok=True)
    for name in ("base_template.jpg", "workshop_template.jpg"):
        (stitch_dir / name).write_bytes(_make_jpg_bytes())

    tgen = ThumbnailGenerator(output_dir=tmp_path / "zone_out", stitch_min_episode=167)
    vid = tmp_path / "factory.mp4"
    vid.write_bytes(b"mp4")
    out_thumb = tmp_path / "zone_out" / "factory_thumb.jpg"

    res = tgen.generate_thumbnail(
        video_path=vid,
        output_path=out_thumb,
        events=[GameplayEvent(10.0, 11.2, "loot", "Factory Workbench")],
        duration=180.0,
        episode_number=None,
        badge_text="FACTORY",
        zone_name="Abandoned Factory",
    )

    assert res.exists()
    with Image.open(res) as im:
        assert im.size == (1280, 720)
    assert not (tmp_path / "data" / "thumbnails" / "stitch_episodes").exists()


def test_youtube_client_creates_public_playlist_for_scheduled_zone_and_isolates_zone_shorts(tmp_path):
    """Scheduled zone playlists stay public, and zone Shorts stay excluded from generic Shorts sync."""
    clip = tmp_path / "alfa_short.mp4"
    clip.write_bytes(b"mp4")
    qfile = tmp_path / "queue.json"
    q_mgr = PublishingQueueManager(queue_file=qfile)

    title_mgr = MagicMock()
    title_mgr.get_current_episode.return_value = 176
    client = YouTubeClient(
        title_manager=title_mgr,
        queue_manager=q_mgr,
        privacy_status="private",
        playlist_title="Last Day on Earth: Survival — Official Gameplay Series",
    )

    mock_yt = MagicMock()
    mock_yt.channels().list().execute.return_value = {"items": []}
    mock_yt.videos().insert().next_chunk.return_value = (None, {"id": "ZONE_SH_1"})
    mock_yt.playlists().list().execute.return_value = {"items": []}
    mock_yt.playlists().list_next.return_value = None
    mock_yt.playlists().insert().execute.return_value = {"id": "PL_ALFA_SHORTS"}
    mock_yt.playlistItems().list().execute.return_value = {"items": []}
    mock_yt.playlistItems().list_next.return_value = None
    mock_yt.playlistItems().insert().execute.return_value = {"id": "PLI_1"}

    meta = VideoPublishMetadata(
        title="BOSS FIGHT! - Ep #176 | LDoE Survival #Shorts",
        description="Bunker Alfa highlight",
        tags=["LDoE", "Shorts"],
        privacy_status="private",
        episode_number=176,
        publish_at="2026-12-20T09:30:00Z",
        playlist_title="Last Day on Earth: Survival — Bunker Alfa Shorts",
        skip_episode_advance=True,
        zone_name="Bunker Alfa",
    )

    with (
        patch("src.google_auth.get_google_credentials", return_value=MagicMock()),
        patch("googleapiclient.discovery.build", return_value=mock_yt),
    ):
        url = client.upload_video(clip, meta)

    assert url == "https://youtu.be/ZONE_SH_1"
    pl_insert_body = mock_yt.playlists().insert.call_args.kwargs["body"]
    assert pl_insert_body["status"]["privacyStatus"] == "public"

    saved_q = json.loads(qfile.read_text(encoding="utf-8"))["queue"]
    assert len(saved_q) == 1
    assert saved_q[0]["content_type"] == "zone_short"
    assert saved_q[0]["playlist_title"] == "Last Day on Earth: Survival — Bunker Alfa Shorts"

    # Also test main Short still appears while zone_short is excluded in sync_shorts helper
    q_mgr.add_scheduled_video(
        video_id="MAIN_SH_1",
        title="CRAZY LOOT | LDoE #Shorts",
        episode_number=176,
        publish_at_utc=datetime(2026, 12, 20, 13, 30, tzinfo=timezone.utc),
        content_type="short",
        playlist_title="Last Day on Earth: Survival — Shorts",
    )
    pl_mgr = PlaylistManager()
    known_main_shorts = pl_mgr.get_local_known_short_ids(
        tracker_file=tmp_path / "missing_t.json",
        queue_file=qfile,
        history_file=tmp_path / "missing_h.json",
        shorts_tracker_file=tmp_path / "missing_s.json",
    )
    assert "MAIN_SH_1" in known_main_shorts
    assert "ZONE_SH_1" not in known_main_shorts


def test_youtube_client_get_youtube_service_passes_valid_token_file_kwarg(tmp_path):
    """Ensure get_youtube_service passes token_file (never invalid token_path kwarg) and quota check calls it."""
    token_p = tmp_path / "token.json"
    client = YouTubeClient(token_file=token_p)
    mock_svc = MagicMock()
    mock_svc.channels.return_value.list.return_value.execute.return_value = {"items": [{"id": "UC_TEST"}]}

    with (
        patch("src.google_auth.get_google_credentials", return_value=MagicMock()) as mock_creds,
        patch("googleapiclient.discovery.build", return_value=mock_svc),
    ):
        svc = client.get_youtube_service()
        assert svc is mock_svc
        assert mock_creds.call_args.kwargs["token_file"] == token_p
        assert "token_path" not in mock_creds.call_args.kwargs
        assert client.check_quota_available() is True

