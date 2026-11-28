"""Unit tests for dedicated YouTube Shorts playlist management and routing."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from src.config import get_settings
from src.publisher.playlist_manager import PlaylistManager
from src.publisher.youtube_client import YouTubeClient, VideoPublishMetadata
from src.processor.shorts_generator import ShortsGenerator


def test_shorts_settings_playlist_title_default():
    """Verifies that ShortsSettings has default playlist_title set to LDoE Shorts."""
    settings = get_settings()
    assert hasattr(settings.shorts, "playlist_title")
    assert "Shorts" in settings.shorts.playlist_title
    assert "Last Day on Earth" in settings.shorts.playlist_title


def test_shorts_settings_playlist_title_env_override(monkeypatch):
    """Verifies that SHORTS_PLAYLIST_TITLE overrides default playlist title."""
    monkeypatch.setenv("SHORTS_PLAYLIST_TITLE", "LDoE Shorts")
    settings = get_settings()
    assert settings.shorts.playlist_title == "LDoE Shorts"


def test_shorts_generator_metadata_includes_playlist_title():
    """Verifies build_shorts_metadata includes playlist_title in VideoPublishMetadata."""
    gen = ShortsGenerator()
    meta = gen.build_shorts_metadata(
        headline="EPIC KILL",
        subtitle="ZOMBIE DEFEAT",
        episode_number=150,
        main_video_url="https://youtu.be/dummy",
    )
    assert meta.playlist_title == "Last Day on Earth: Survival — Shorts"

    # Custom playlist title override
    custom_meta = gen.build_shorts_metadata(
        headline="EPIC KILL",
        subtitle="ZOMBIE DEFEAT",
        episode_number=150,
        main_video_url="https://youtu.be/dummy",
        playlist_title="LDoE Shorts",
    )
    assert custom_meta.playlist_title == "LDoE Shorts"


def test_youtube_client_get_or_create_playlist_flexible_shorts_match():
    """Verifies get_or_create_playlist matches variants like 'LDoE Shorts'."""
    client = YouTubeClient(playlist_title="Last Day on Earth: Survival — Official Gameplay Series")

    mock_yt = MagicMock()
    mock_playlists_list = MagicMock()
    mock_yt.playlists().list.return_value = mock_playlists_list

    # Mock an existing playlist named "LDOE shorts"
    mock_playlists_list.execute.return_value = {
        "items": [
            {
                "id": "PL_SHORTS_123",
                "snippet": {"title": "LDOE shorts"},
            }
        ]
    }
    mock_yt.playlists().list_next.return_value = None

    matched_id = client.get_or_create_playlist(
        youtube=mock_yt,
        title="Last Day on Earth: Survival — Shorts",
    )
    assert matched_id == "PL_SHORTS_123"


def test_youtube_client_get_or_create_playlist_creates_shorts_playlist():
    """Verifies creating new dedicated shorts playlist when none match."""
    client = YouTubeClient(playlist_title="Last Day on Earth: Survival — Official Gameplay Series")

    mock_yt = MagicMock()
    mock_playlists_list = MagicMock()
    mock_yt.playlists().list.return_value = mock_playlists_list
    mock_playlists_list.execute.return_value = {"items": []}
    mock_yt.playlists().list_next.return_value = None

    mock_insert = MagicMock()
    mock_yt.playlists().insert.return_value = mock_insert
    mock_insert.execute.return_value = {"id": "PL_NEW_SHORTS_789"}

    created_id = client.get_or_create_playlist(
        youtube=mock_yt,
        title="Last Day on Earth: Survival — Shorts",
    )
    assert created_id == "PL_NEW_SHORTS_789"
    # Verify description is shorts-focused
    call_kwargs = mock_yt.playlists().insert.call_args[1]
    body = call_kwargs["body"]
    assert "#Shorts" in body["snippet"]["description"]


def test_youtube_client_upload_routes_to_shorts_playlist(tmp_path):
    """Verifies upload_video routes video to metadata.playlist_title and skips episode advance for Shorts."""
    client = YouTubeClient(playlist_title="Last Day on Earth: Survival — Main Longform")

    video_file = tmp_path / "short_test.mp4"
    video_file.write_bytes(b"dummy short video")

    meta = VideoPublishMetadata(
        title="RAREST LOOT DROP?! #Shorts",
        description="Epic loot #Shorts",
        tags=["Shorts", "LDoE"],
        category_id="20",
        playlist_title="Last Day on Earth: Survival — Shorts",
        privacy_status="private",
    )

    mock_yt = MagicMock()
    mock_creds = MagicMock()

    # Channel duplicate check mock
    mock_yt.channels().list().execute.return_value = {
        "items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UPLOADS_PL"}}}]
    }
    mock_yt.playlistItems().list().execute.return_value = {"items": []}

    # Video upload mock
    mock_insert = MagicMock()
    mock_insert.next_chunk.return_value = (None, {"id": "VIDEO_SHORT_123"})
    mock_yt.videos().insert.return_value = mock_insert

    mock_title_mgr = MagicMock()
    client.title_manager = mock_title_mgr

    with patch("src.google_auth.get_google_credentials", return_value=mock_creds), \
         patch("googleapiclient.discovery.build", return_value=mock_yt), \
         patch.object(client, "get_or_create_playlist", return_value="PL_SHORTS_ID") as mock_get_pl, \
         patch.object(client, "add_video_to_playlist", return_value=True) as mock_add_pl:

        url = client.upload_video(video_file, meta)

        assert "VIDEO_SHORT_123" in url
        # Verify targeted playlist was the shorts playlist
        mock_get_pl.assert_called_with(
            youtube=mock_yt,
            title="Last Day on Earth: Survival — Shorts",
            privacy_status="private",
        )
        mock_add_pl.assert_called_with(
            youtube=mock_yt,
            video_id="VIDEO_SHORT_123",
            playlist_id="PL_SHORTS_ID",
            episode_number=None,
        )
        # Verify episode advancement was SKIPPED for the Short
        assert not mock_title_mgr.advance_episode.called


def test_playlist_manager_get_local_known_short_ids(tmp_path):
    """Verifies discovering local shorts IDs from tracking and queue files."""
    tracker_file = tmp_path / "series_tracker.json"
    tracker_file.write_text(
        json.dumps({
            "completed_episodes": [
                {"episode": 149, "title": "Base Fortification #149", "video_id": "VID_EP149"},
                {"episode": 150, "title": "RAREST LOOT DROP?! - Ep #150 #Shorts", "video_id": "VID_SHORT_1"},
            ]
        }),
        encoding="utf-8",
    )

    queue_file = tmp_path / "publishing_queue.json"
    queue_file.write_text(
        json.dumps({
            "queue": [
                {"video_id": "VID_SHORT_2", "title": "Frenzy Giant Ambush | LDoE #Shorts"},
                {"video_id": "VID_EP151", "title": "Crooked Creek Farm #151"},
            ]
        }),
        encoding="utf-8",
    )

    history_file = tmp_path / "history.json"
    history_file.write_text(
        json.dumps([
            {
                "video_id": "VID_EP150",
                "details": {
                    "companion_short": {
                        "video_id": "VID_SHORT_3",
                    }
                }
            }
        ]),
        encoding="utf-8",
    )

    shorts_file = tmp_path / "shorts_tracker.json"
    shorts_file.write_text(
        json.dumps({
            "shorts": [
                {"video_id": "VID_SHORT_4", "title": "Red Crate Mystery #Shorts"}
            ]
        }),
        encoding="utf-8",
    )

    mgr = PlaylistManager()
    ids = mgr.get_local_known_short_ids(
        tracker_file=tracker_file,
        queue_file=queue_file,
        history_file=history_file,
        shorts_tracker_file=shorts_file,
    )

    assert "VID_SHORT_1" in ids
    assert "VID_SHORT_2" in ids
    assert "VID_SHORT_3" in ids
    assert "VID_SHORT_4" in ids
    assert "VID_EP149" not in ids
    assert "VID_EP151" not in ids


def test_playlist_manager_find_channel_shorts():
    """Verifies channel uploads inspection for #Shorts."""
    mock_yt = MagicMock()
    mock_yt.channels().list().execute.return_value = {
        "items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UPLOADS_123"}}}]
    }

    mock_req = MagicMock()
    mock_yt.playlistItems().list.return_value = mock_req
    mock_req.execute.return_value = {
        "items": [
            {
                "snippet": {
                    "resourceId": {"videoId": "SHORT_VID_A"},
                    "title": "Bunker Alfa Infiltration #Shorts",
                    "description": "Watch full ep",
                }
            },
            {
                "snippet": {
                    "resourceId": {"videoId": "LONG_VID_B"},
                    "title": "Full Gameplay Episode 145",
                    "description": "Complete playthrough",
                }
            },
        ]
    }
    mock_yt.playlistItems().list_next.return_value = None

    mgr = PlaylistManager()
    channel_shorts = mgr.find_channel_shorts(mock_yt)

    assert len(channel_shorts) == 1
    assert channel_shorts[0]["video_id"] == "SHORT_VID_A"


def test_playlist_manager_sync_shorts_to_playlist():
    """Verifies end-to-end sync of shorts to dedicated playlist and pruning from main."""
    mock_yt = MagicMock()

    mgr = PlaylistManager(series_playlist_title="Main Series")

    # Mock existing items in shorts playlist: SHORT_1 already present, SHORT_2 missing
    def mock_get_playlist_items(yt, pl_id):
        if pl_id == "PL_SHORTS":
            return [{"item_id": "ITEM_S1", "video_id": "SHORT_1", "title": "Short 1", "position": 0}]
        elif pl_id == "PL_MAIN":
            return [
                {"item_id": "ITEM_M1", "video_id": "LONG_1", "title": "Episode #1", "position": 0},
                {"item_id": "ITEM_M2", "video_id": "SHORT_2", "title": "Accidental Short #Shorts", "position": 1},
            ]
        return []

    mock_client = MagicMock()
    mock_client.get_or_create_playlist.return_value = "PL_SHORTS"

    with patch.object(mgr, "get_playlist_items", side_effect=mock_get_playlist_items), \
         patch.object(mgr, "find_channel_shorts", return_value=[{"video_id": "SHORT_2", "title": "Short 2 #Shorts"}]), \
         patch.object(mgr, "add_video_sequentially", return_value=True) as mock_add_seq:

        mock_yt.playlistItems().delete().execute.return_value = {}

        res = mgr.sync_shorts_to_playlist(
            youtube=mock_yt,
            shorts_playlist_title="Last Day on Earth: Survival — Shorts",
            known_short_ids=["SHORT_1"],
            main_playlist_id="PL_MAIN",
            prune_from_main=True,
            youtube_client=mock_client,
        )

        assert res["shorts_playlist_id"] == "PL_SHORTS"
        assert "SHORT_2" in res["added_shorts"]
        assert "SHORT_1" in res["already_present"]
        # Verify SHORT_2 was added to PL_SHORTS
        mock_add_seq.assert_called_with(
            youtube=mock_yt,
            video_id="SHORT_2",
            playlist_id="PL_SHORTS",
        )
        # Verify SHORT_2 was pruned from main
        assert any(p["video_id"] == "SHORT_2" for p in res["pruned_from_main"])


def test_check_hygiene_cadence_healthy(tmp_path):
    """Verifies check_hygiene_cadence returns healthy when last run was recent."""
    from datetime import datetime, timezone
    ledger_file = tmp_path / "hygiene_ledger.json"
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ledger_file.write_text(
        json.dumps({
            "last_hygiene_run_utc": now_iso,
            "monthly_interval_days": 30,
        }),
        encoding="utf-8",
    )

    mgr = PlaylistManager()
    cadence = mgr.check_hygiene_cadence(ledger_path=ledger_file, interval_days=30)
    assert cadence["due"] is False
    assert "healthy" in cadence["message"].lower()


def test_check_hygiene_cadence_due(tmp_path):
    """Verifies check_hygiene_cadence returns due when >30 days have elapsed."""
    ledger_file = tmp_path / "hygiene_ledger.json"
    # 40 days ago
    old_iso = "2026-10-15T00:00:00Z"
    ledger_file.write_text(
        json.dumps({
            "last_hygiene_run_utc": old_iso,
            "monthly_interval_days": 30,
        }),
        encoding="utf-8",
    )

    mgr = PlaylistManager()
    cadence = mgr.check_hygiene_cadence(ledger_path=ledger_file, interval_days=30)
    assert cadence["due"] is True
    assert "due" in cadence["message"].lower()
    assert cadence["days_since"] > 35
