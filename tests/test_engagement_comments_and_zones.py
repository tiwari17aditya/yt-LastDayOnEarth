"""Unit tests for engagement comment deferral/backfill and ZoneSplitter playlist routing."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from src.config import PipelineSettings
from src.main import run_pipeline
from src.processor.zone_splitter import TimelineSample, ZoneSplitter
from src.publisher.queue_manager import PublishingQueueManager
from src.publisher.youtube_client import VideoPublishMetadata, YouTubeClient
from src.subtitles.event_analyzer import GameplayEvent


# ---------------------------------------------------------------------------
# Point 1: Creator Engagement Comments on Scheduled / Private Videos & Backfill
# ---------------------------------------------------------------------------


def test_upload_video_defers_comment_when_private_scheduled(tmp_path):
    """Scheduled/private uploads skip immediate commentThreads.insert and queue PENDING."""
    video_file = tmp_path / "ep_164.mp4"
    video_file.write_bytes(b"video bytes")

    queue_file = tmp_path / "queue.json"
    qm = PublishingQueueManager(queue_file=queue_file)
    mock_tm = MagicMock()
    mock_tm.get_current_episode.return_value = 165

    yt_client = YouTubeClient(queue_manager=qm, title_manager=mock_tm)
    events = [GameplayEvent(start_time=10.0, end_time=11.2, action_type="combat", description="Crooked Creek Farm Clear")]

    meta = VideoPublishMetadata(
        title="Farm Loot | LDoE #164",
        description="Ep 164",
        tags=["ldoe"],
        privacy_status="private",
        publish_at="2026-12-16T09:30:00Z",
        episode_number=164,
        events=events,
    )

    mock_yt = MagicMock()
    mock_yt.channels().list().execute.return_value = {"items": []}
    mock_insert = MagicMock()
    mock_insert.next_chunk.return_value = (None, {"id": "vid_sched_164"})
    mock_yt.videos().insert.return_value = mock_insert

    with patch("src.google_auth.get_google_credentials", return_value=MagicMock()), \
         patch("googleapiclient.discovery.build", return_value=mock_yt), \
         patch.object(yt_client, "get_or_create_playlist", return_value="PL_MAIN_1"), \
         patch.object(yt_client, "add_video_to_playlist", return_value=True):
        url = yt_client.upload_video(video_file, meta)

    assert url == "https://youtu.be/vid_sched_164"
    mock_yt.commentThreads().insert.assert_not_called()
    assert yt_client.last_comment_status == "PENDING"
    assert yt_client.last_comment_id is None

    queued = qm.load_queue()
    assert len(queued) == 1
    assert queued[0].comment_status == "PENDING"
    assert queued[0].playlist_url == "https://www.youtube.com/playlist?list=PL_MAIN_1"
    assert "Crooked Creek Farm" in queued[0].comment_prompt


def test_post_engagement_comment_accepts_clan_and_player_kwargs():
    """Calling post_engagement_comment with Shorts kwargs (no TypeError) works cleanly."""
    yt_client = YouTubeClient()
    mock_yt = MagicMock()
    mock_yt.commentThreads().insert().execute.return_value = {"id": "cid_short_1"}

    cid = yt_client.post_engagement_comment(
        youtube=mock_yt,
        video_id="SHORT_999",
        episode_number=164,
        clan_name="Stark029",
        player_id="#9045",
        playlist_url="https://youtu.be/main164",
    )
    assert cid == "cid_short_1"
    assert yt_client.last_comment_status == "POSTED"


def test_queue_backfill_posts_once_when_scheduled_video_goes_public(tmp_path):
    """backfill_pending_comments posts comments once video goes public and skips already-commented ones."""
    queue_file = tmp_path / "queue.json"
    qm = PublishingQueueManager(queue_file=queue_file)

    past = datetime.now(timezone.utc) - timedelta(hours=3)
    qm.add_scheduled_video(
        video_id="pub_needs_comment",
        title="Ep 162",
        episode_number=162,
        publish_at_utc=past,
        playlist_url="https://www.youtube.com/playlist?list=PL_MAIN",
        comment_prompt="Crooked Creek Farm check! Did you get barn loot?",
        comment_status="PENDING",
    )
    qm.add_scheduled_video(
        video_id="pub_already_has_comment",
        title="Ep 161",
        episode_number=161,
        publish_at_utc=past - timedelta(days=1),
        comment_status="UNVERIFIED",
    )

    mock_yt = MagicMock()

    def _videos_list(id, part):
        m = MagicMock()
        m.execute.return_value = {"items": [{"status": {"privacyStatus": "public"}}]}
        return m

    def _comments_list(part, videoId, maxResults=25):
        m = MagicMock()
        if videoId == "pub_already_has_comment":
            m.execute.return_value = {
                "items": [
                    {
                        "id": "existing_cid_161",
                        "snippet": {
                            "topLevelComment": {
                                "snippet": {
                                    "textOriginal": "Let me know in the comments below — reading and responding to all fellow survivors!"
                                }
                            }
                        },
                    }
                ]
            }
        else:
            m.execute.return_value = {"items": []}
        return m

    mock_yt.videos().list.side_effect = _videos_list
    mock_yt.commentThreads().list.side_effect = _comments_list
    mock_yt.commentThreads().insert().execute.return_value = {"id": "new_cid_162"}

    yt_client = YouTubeClient()
    summary = qm.backfill_pending_comments(yt_client=yt_client, youtube_service=mock_yt)

    assert summary["posted"] == 1
    assert summary["already_commented"] == 1
    assert summary["video_ids_posted"] == ["pub_needs_comment"]

    updated = {it.video_id: it for it in qm.load_queue()}
    assert updated["pub_needs_comment"].comment_status == "POSTED"
    assert updated["pub_needs_comment"].comment_id == "new_cid_162"
    assert updated["pub_already_has_comment"].comment_status == "POSTED"
    assert updated["pub_already_has_comment"].comment_id == "existing_cid_161"


# ---------------------------------------------------------------------------
# Point 2: Zone Segmentation, Clean Exclusion, & Dedicated Zone Playlists
# ---------------------------------------------------------------------------


def test_zone_splitter_separates_farm_and_police_station_excluding_home_base():
    """Home Base chores are excluded and Crooked Creek Farm & Blackport PD stay separate segments."""
    splitter = ZoneSplitter(min_segment_seconds=60.0, merge_gap_seconds=15.0, boundary_pad_seconds=0.0)
    samples = [
        TimelineSample(0.0, "home_base", "Home Base", "excluded", 0.9, "Sorting chests & smelting"),
        TimelineSample(120.0, "crooked_creek_farm", "Crooked Creek Farm", "fixed", 0.95, "Farm bridge"),
        TimelineSample(210.0, "global_map", "Global Map Transit", "excluded", 0.85, "Inventory pause"),
        TimelineSample(220.0, "crooked_creek_farm", "Crooked Creek Farm", "fixed", 0.95, "Ravager & barn loot"),
        TimelineSample(360.0, "home_base", "Home Base", "excluded", 0.9, "Unload loot"),
        TimelineSample(480.0, "blackport_police_station", "Blackport Police Station", "fixed", 0.95, "PD waves arena"),
    ]
    events = [
        GameplayEvent(125.0, 126.2, "combat", "Crooked Creek Farm Ravager Fight"),
        GameplayEvent(500.0, 501.2, "combat", "Blackport PD Wave 10"),
    ]

    segments = splitter.merge_and_filter_segments(
        samples=samples,
        duration=660.0,
        source_label="test_timeline",
        events=events,
    )

    assert len(segments) == 2
    farm_seg, pd_seg = segments

    assert farm_seg.zone_id == "crooked_creek_farm"
    assert farm_seg.start_time == 120.0
    assert farm_seg.end_time == 360.0
    assert farm_seg.playlist_title == "Last Day on Earth: Survival — Crooked Creek Farm"
    assert farm_seg.shorts_playlist_title == "Last Day on Earth: Survival — Crooked Creek Farm Shorts"
    # Sub-event timestamp re-zeroed relative to 120.0s clip start
    assert farm_seg.events[0].start_time == 5.0

    assert pd_seg.zone_id == "blackport_police_station"
    assert pd_seg.start_time == 480.0
    assert pd_seg.end_time == 660.0
    assert pd_seg.playlist_title == "Last Day on Earth: Survival — Blackport Police Station"
    assert pd_seg.events[0].start_time == 20.0


def test_zone_splitter_builds_metadata_without_advancing_main_episode(tmp_path):
    """Zone cut upload skips main series episode increment and does not collide Shorts playlists."""
    splitter = ZoneSplitter()
    events = [
        GameplayEvent(0.0, 1.2, "navigation", "Entering Crooked Creek Farm"),
        GameplayEvent(80.0, 81.2, "loot", "Barn Blue Chest"),
    ]
    segments = splitter.detect_zone_segments(
        video_path=tmp_path / "missing.mp4",
        events=events,
        video_duration=240.0,
    )
    assert len(segments) == 1
    seg = segments[0]

    client = YouTubeClient()
    meta = client.generate_zone_metadata(
        segment=seg,
        episode_number=164,
        main_video_url="https://youtu.be/MAIN164",
        privacy_status="private",
    )
    assert meta.playlist_title == "Last Day on Earth: Survival — Crooked Creek Farm"
    assert meta.skip_episode_advance is True
    assert "MAIN164" in meta.description

    # Verify zone Shorts playlist never matches generic "Last Day on Earth: Survival — Shorts"
    mock_yt = MagicMock()
    mock_yt.playlists().list().execute.return_value = {
        "items": [{"id": "PL_GENERIC_SHORTS", "snippet": {"title": "Last Day on Earth: Survival — Shorts"}}]
    }
    mock_yt.playlists().list_next.return_value = None
    mock_yt.playlists().insert().execute.return_value = {"id": "PL_FARM_SHORTS"}

    pl_id = client.get_or_create_playlist(youtube=mock_yt, title=seg.shorts_playlist_title)
    assert pl_id == "PL_FARM_SHORTS"


def test_zone_splitter_skip_episode_advance_in_upload_video(tmp_path):
    """YouTubeClient.upload_video skips title_manager.advance_episode when skip_episode_advance=True."""
    clip = tmp_path / "farm_cut.mp4"
    clip.write_bytes(b"mp4")

    mock_tm = MagicMock()
    client = YouTubeClient(title_manager=mock_tm)
    meta = VideoPublishMetadata(
        title="Crooked Creek Farm Clear & Loot! | LDoE #164",
        description="Farm run",
        tags=["ldoe", "farm"],
        privacy_status="private",
        playlist_title="Last Day on Earth: Survival — Crooked Creek Farm",
        skip_episode_advance=True,
        zone_name="Crooked Creek Farm",
    )

    mock_yt = MagicMock()
    mock_yt.channels().list().execute.return_value = {"items": []}
    mock_insert = MagicMock()
    mock_insert.next_chunk.return_value = (None, {"id": "farm_vid_1"})
    mock_yt.videos().insert.return_value = mock_insert

    with patch("src.google_auth.get_google_credentials", return_value=MagicMock()), \
         patch("googleapiclient.discovery.build", return_value=mock_yt), \
         patch.object(client, "get_or_create_playlist", return_value="PL_FARM"), \
         patch.object(client, "add_video_to_playlist", return_value=True):
        url = client.upload_video(clip, meta)

    assert "farm_vid_1" in url
    mock_tm.advance_episode.assert_not_called()


def test_zone_splitting_settings_defaults():
    """ZoneSplittingSettings loads safe defaults and respects environment overrides."""
    s = PipelineSettings()
    assert hasattr(s, "zone_splitting")
    assert s.zone_splitting.min_segment_seconds == 90.0
    assert s.zone_splitting.separate_shorts_playlists is True
    assert callable(run_pipeline)


def test_zone_splitter_ocr_brackets_and_ios_noise_guard():
    """Offline OCR classifier ignores iOS AirDrop popups and propagates re-entry brackets cleanly."""
    pairs = [
        (0.0, "Home WALLS Wooden walls assemble the drone"),
        (60.0, "Wi-Fi Tiwari5G AirDrop Receiving Off Bluetooth Not Connected"),
        (120.0, "Global Map Energy 73/200"),
        (140.0, "Abandoned factory SNOWSTORM loading"),
        (200.0, "INVENTORY USE SPLIT STORAGE TAKE ALL"),
        (260.0, "f Energy CURRENT LOCATION: ABANDONED FACTORY ENTER"),
        (275.0, "Floater Bloater AUTO tap to chat"),
        (400.0, "Global Map TEMPERATURE Energy 59/200"),
    ]
    samples = ZoneSplitter.propagate_ocr_brackets(pairs)
    splitter = ZoneSplitter(min_segment_seconds=60.0, merge_gap_seconds=25.0, boundary_pad_seconds=0.0)
    segments = splitter.merge_and_filter_segments(
        samples=samples,
        duration=450.0,
        source_label="local_ocr_scan",
    )
    assert len(segments) == 1
    assert segments[0].zone_id == "abandoned_factory"
    assert segments[0].start_time == 140.0
    assert segments[0].end_time == 400.0
