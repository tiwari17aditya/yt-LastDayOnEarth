"""Unit tests for modular Last Day on Earth YouTube playlist branding and strict isolation."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from src.exceptions import PublishingError
from src.publisher.playlist_branding import (
    DEFAULT_COVER_SIZE,
    CinematicPlaylistCoverBuilder,
    LDoEPlaylistBrandingService,
    build_ldoe_playlist_description,
    is_ldoe_playlist,
)
from src.publisher.playlist_manager import PlaylistManager
from src.publisher.youtube_client import YouTubeClient


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Last Day on Earth: Survival — Official Gameplay Series", True),
        ("Last Day on Earth: Survival — Shorts", True),
        ("Last Day on Earth: Survival — Bunker Alfa", True),
        ("Last Day on Earth: Survival — Bunker Alfa Shorts", True),
        ("LDoE Shorts", True),
        ("Daily Current Affairs", False),
        ("Daily Brain Teasers", False),
        ("Wrestling Revolution", False),
        ("Atharvaveda", False),
        ("Yajurveda", False),
        ("Vedas", False),
        ("Mahabharat", False),
        ("SSC CGL", False),
        ("Tech Stack", False),
        ("", False),
    ],
)
def test_is_ldoe_playlist_strict_isolation(title, expected):
    assert is_ldoe_playlist(title) is expected


def test_build_ldoe_playlist_description_variants_and_rejection():
    series_desc = build_ldoe_playlist_description(
        "Last Day on Earth: Survival — Official Gameplay Series"
    )
    assert "Chronological" in series_desc
    assert "#LastDayOnEarth" in series_desc

    shorts_desc = build_ldoe_playlist_description(
        "Last Day on Earth: Survival — Shorts"
    )
    assert "#Shorts" in shorts_desc

    alfa_desc = build_ldoe_playlist_description(
        "Last Day on Earth: Survival — Bunker Alfa"
    )
    assert "Bunker Alfa" in alfa_desc
    assert "Blind One" in alfa_desc

    alfa_shorts_desc = build_ldoe_playlist_description(
        "Last Day on Earth: Survival — Bunker Alfa Shorts"
    )
    assert "Bunker Alfa" in alfa_shorts_desc
    assert "#Shorts" in alfa_shorts_desc

    with pytest.raises(PublishingError):
        build_ldoe_playlist_description("Wrestling Revolution")


def test_cinematic_playlist_cover_builder_outputs_square_1080(tmp_path):
    builder = CinematicPlaylistCoverBuilder()
    titles = [
        "Last Day on Earth: Survival — Official Gameplay Series",
        "Last Day on Earth: Survival — Shorts",
        "Last Day on Earth: Survival — Bunker Alfa",
        "Last Day on Earth: Survival — Bunker Alfa Shorts",
    ]
    for idx, title in enumerate(titles):
        out = tmp_path / f"cover_{idx}.jpg"
        result = builder.build_cover(title, out, item_count=12)
        assert result.exists()
        with Image.open(result) as im:
            assert im.size == DEFAULT_COVER_SIZE
            assert im.size[0] == im.size[1] == 1080
            assert im.mode == "RGB"

    with pytest.raises(PublishingError):
        builder.build_cover("Daily Current Affairs", tmp_path / "forbidden.jpg")


def test_branding_service_ignores_unrelated_playlists_and_updates_only_ldoe(tmp_path):
    mock_yt = MagicMock()
    mock_list = MagicMock()
    mock_list.execute.return_value = {
        "items": [
            {
                "id": "PL_WRESTLING",
                "snippet": {"title": "Wrestling Revolution", "description": "Old", "defaultLanguage": "en"},
                "status": {"privacyStatus": "public"},
                "contentDetails": {"itemCount": 14},
            },
            {
                "id": "PL_LDOE_SERIES",
                "snippet": {
                    "title": "Last Day on Earth: Survival — Official Gameplay Series",
                    "description": "Old LDoE",
                },
                "status": {"privacyStatus": "public"},
                "contentDetails": {"itemCount": 204},
            },
            {
                "id": "PL_VEDAS",
                "snippet": {"title": "Vedas", "description": "Sacred texts"},
                "status": {"privacyStatus": "public"},
                "contentDetails": {"itemCount": 9},
            },
        ]
    }
    mock_yt.playlists().list.return_value = mock_list
    mock_yt.playlists().list_next.return_value = None

    # First playlist has no existing cover; mock list -> empty items, insert -> id
    mock_img_list = MagicMock()
    mock_img_list.execute.return_value = {"items": []}
    mock_yt.playlistImages().list.return_value = mock_img_list

    mock_img_insert = MagicMock()
    mock_img_insert.execute.return_value = {
        "id": "PL_LDOE_SERIES.1",
        "snippet": {"playlistId": "PL_LDOE_SERIES", "type": "hero", "width": 1080, "height": 1080},
    }
    mock_yt.playlistImages().insert.return_value = mock_img_insert

    summary = PlaylistManager.sync_ldoe_playlist_branding(
        youtube=mock_yt,
        dry_run=False,
        output_dir=tmp_path,
    )

    assert summary["total_ldoe_playlists"] == 1
    assert summary["playlists"][0]["playlist_id"] == "PL_LDOE_SERIES"
    assert summary["playlists"][0]["description_status"] == "updated"
    assert summary["playlists"][0]["cover_status"] == "inserted"

    # Confirm playlists().update called ONLY for PL_LDOE_SERIES
    update_calls = mock_yt.playlists().update.call_args_list
    assert len(update_calls) == 1
    assert update_calls[0].kwargs["body"]["id"] == "PL_LDOE_SERIES"

    # Confirm playlistImages.insert body omits read-only width/height fields
    insert_calls = mock_yt.playlistImages().insert.call_args_list
    assert len(insert_calls) == 1
    sent_snippet = insert_calls[0].kwargs["body"]["snippet"]
    assert sent_snippet == {"playlistId": "PL_LDOE_SERIES", "type": "hero"}


def test_branding_service_refuses_explicit_non_ldoe_playlist_id(tmp_path):
    mock_yt = MagicMock()
    mock_list = MagicMock()
    mock_list.execute.return_value = {
        "items": [
            {
                "id": "PL_CA",
                "snippet": {"title": "Daily Current Affairs"},
                "status": {"privacyStatus": "public"},
                "contentDetails": {"itemCount": 5},
            }
        ]
    }
    mock_yt.playlists().list.return_value = mock_list
    mock_yt.playlists().list_next.return_value = None

    service = LDoEPlaylistBrandingService()
    with pytest.raises(PublishingError):
        service.fetch_ldoe_playlists(mock_yt, playlist_ids=["PL_CA"])


def test_upload_playlist_cover_replaces_existing_hero_image(tmp_path):
    cover_file = tmp_path / "cover.jpg"
    Image.new("RGB", (1080, 1080), color=(20, 20, 20)).save(cover_file, format="JPEG")

    mock_yt = MagicMock()
    mock_img_list = MagicMock()
    mock_img_list.execute.return_value = {
        "items": [{"id": "PL_ABC.1", "snippet": {"playlistId": "PL_ABC", "type": "hero"}}]
    }
    mock_yt.playlistImages().list.return_value = mock_img_list

    mock_img_insert = MagicMock()
    mock_img_insert.execute.return_value = {
        "id": "PL_ABC.2",
        "snippet": {"playlistId": "PL_ABC", "type": "hero", "width": 1080, "height": 1080},
    }
    mock_yt.playlistImages().insert.return_value = mock_img_insert

    res = LDoEPlaylistBrandingService.upload_playlist_cover(mock_yt, "PL_ABC", cover_file)
    assert res["action"] == "replaced"
    assert res["image_id"] == "PL_ABC.2"
    mock_yt.playlistImages().delete.assert_called_once_with(id="PL_ABC.1")
    insert_body = mock_yt.playlistImages().insert.call_args.kwargs["body"]
    assert insert_body == {"snippet": {"playlistId": "PL_ABC", "type": "hero"}}


def test_youtube_client_get_or_create_playlist_attaches_cover_for_new_ldoe(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    mock_yt = MagicMock()

    mock_list = MagicMock()
    mock_list.execute.return_value = {"items": []}
    mock_yt.playlists().list.return_value = mock_list
    mock_yt.playlists().list_next.return_value = None

    mock_insert = MagicMock()
    mock_insert.execute.return_value = {"id": "PL_NEW_ZONE"}
    mock_yt.playlists().insert.return_value = mock_insert

    mock_img_list = MagicMock()
    mock_img_list.execute.return_value = {"items": []}
    mock_yt.playlistImages().list.return_value = mock_img_list

    mock_img_insert = MagicMock()
    mock_img_insert.execute.return_value = {"id": "PL_NEW_ZONE.1"}
    mock_yt.playlistImages().insert.return_value = mock_img_insert

    client = YouTubeClient(playlist_title="Last Day on Earth: Survival — Crooked Creek Farm")
    pl_id = client.get_or_create_playlist(mock_yt)
    assert pl_id == "PL_NEW_ZONE"

    created_desc = mock_yt.playlists().insert.call_args.kwargs["body"]["snippet"]["description"]
    assert "Crooked Creek Farm" in created_desc
    assert mock_yt.playlistImages().insert.called
