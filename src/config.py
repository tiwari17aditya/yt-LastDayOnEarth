"""Configuration settings loader for the Last Day on Earth pipeline."""

import os
from pathlib import Path
from typing import Optional, List
from pydantic import BaseModel, Field
from dotenv import load_dotenv

# Load .env file from project root if present
load_dotenv()


def _safe_int(val: Optional[str], default: int) -> int:
    """Safely converts an environment variable string to integer with fallback default."""
    if val is None or str(val).strip() == "":
        return default
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return default


def _safe_float(val: Optional[str], default: float) -> float:
    """Safely converts an environment variable string to float with fallback default."""
    if val is None or str(val).strip() == "":
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


class GoogleDriveSettings(BaseModel):
    parent_folder_name: str = Field(default_factory=lambda: os.getenv("GDRIVE_PARENT_FOLDER_NAME", "youtube-projects"))
    project_folder_name: str = Field(default_factory=lambda: os.getenv("GDRIVE_PROJECT_FOLDER_NAME", "LastDayOnEarth"))
    input_folder_name: str = Field(default_factory=lambda: os.getenv("GDRIVE_INPUT_FOLDER_NAME", "Input"))
    processed_folder_name: str = Field(default_factory=lambda: os.getenv("GDRIVE_PROCESSED_FOLDER_NAME", "Processed"))
    zone_input_folder_name: str = Field(default_factory=lambda: os.getenv("GDRIVE_ZONE_INPUT_FOLDER_NAME", "ZoneInput"))
    zone_processed_folder_name: str = Field(default_factory=lambda: os.getenv("GDRIVE_ZONE_PROCESSED_FOLDER_NAME", "ZoneProcessed"))
    output_folder_name: str = Field(default_factory=lambda: os.getenv("GDRIVE_OUTPUT_FOLDER_NAME", "Output"))
    output_retention_days: int = Field(default_factory=lambda: _safe_int(os.getenv("GDRIVE_OUTPUT_RETENTION_DAYS"), 7))
    client_id: Optional[str] = Field(default_factory=lambda: os.getenv("GCP_CLIENT_ID"))
    client_secret: Optional[str] = Field(default_factory=lambda: os.getenv("GCP_CLIENT_SECRET"))
    refresh_token: Optional[str] = Field(default_factory=lambda: os.getenv("GCP_REFRESH_TOKEN"))
    assets_folder_name: str = Field(default_factory=lambda: os.getenv("GDRIVE_ASSETS_FOLDER_NAME", "Assets"))
    credentials_file: str = Field(
        default_factory=lambda: os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "config/credentials.json")
    )


class GmailSettings(BaseModel):
    sender: str = Field(default_factory=lambda: os.getenv("GMAIL_SENDER", "me"))
    recipients: List[str] = Field(
        default_factory=lambda: [
            r.strip()
            for r in os.getenv("NOTIFICATION_RECIPIENTS", "").split(",")
            if r.strip()
        ]
    )


class GeminiSettings(BaseModel):
    api_key: Optional[str] = Field(default_factory=lambda: os.getenv("GEMINI_API_KEY"))
    model: str = Field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-2.5-flash"))


class YouTubeSettings(BaseModel):
    client_id: Optional[str] = Field(default_factory=lambda: os.getenv("GCP_CLIENT_ID"))
    client_secret: Optional[str] = Field(default_factory=lambda: os.getenv("GCP_CLIENT_SECRET"))
    refresh_token: Optional[str] = Field(default_factory=lambda: os.getenv("GCP_REFRESH_TOKEN"))
    client_secrets_file: str = Field(
        default_factory=lambda: os.getenv("YOUTUBE_CLIENT_SECRETS_FILE", "config/client_secrets.json")
    )
    token_file: str = Field(default_factory=lambda: os.getenv("YOUTUBE_TOKEN_FILE", "config/token.json"))
    privacy_status: str = Field(default_factory=lambda: os.getenv("YOUTUBE_PRIVACY_STATUS", "private"))
    scheduled_publish: bool = Field(
        default_factory=lambda: os.getenv("YOUTUBE_SCHEDULED_PUBLISH", "true").lower() == "true"
    )
    publishing_queue_file: Path = Field(
        default_factory=lambda: Path(os.getenv("YOUTUBE_PUBLISHING_QUEUE_FILE", "data/publishing_queue.json"))
    )
    playlist_title: str = Field(
        default_factory=lambda: os.getenv("YOUTUBE_PLAYLIST_TITLE", "Last Day on Earth: Survival — Official Gameplay Series")
    )
    category_id: str = "20"  # Gaming category
    series_title: str = Field(
        default_factory=lambda: os.getenv("SERIES_TITLE", "Last Day on Earth: Survival")
    )
    series_prefix: str = Field(
        default_factory=lambda: os.getenv("SERIES_PREFIX", "LDoE")
    )
    title_style: str = Field(
        default_factory=lambda: os.getenv("TITLE_STYLE", "action_hook")
    )
    max_title_length: int = Field(
        default_factory=lambda: _safe_int(os.getenv("MAX_TITLE_LENGTH"), 55)
    )
    anti_repetition_lookback: int = Field(
        default_factory=lambda: _safe_int(os.getenv("ANTI_REPETITION_LOOKBACK"), 30)
    )
    episode_numbering: bool = Field(
        default_factory=lambda: os.getenv("EPISODE_NUMBERING_ENABLED", "true").lower() == "true"
    )
    series_tracker_file: Path = Field(
        default_factory=lambda: Path(os.getenv("SERIES_TRACKER_FILE", "data/series_tracker.json"))
    )
    sync_episode_with_youtube: bool = Field(
        default_factory=lambda: os.getenv("SYNC_EPISODE_WITH_YOUTUBE", "true").lower() == "true"
    )
    upload_thumbnail: bool = Field(
        default_factory=lambda: os.getenv("UPLOAD_CUSTOM_THUMBNAIL", "true").lower() == "true"
    )


class SMTPSettings(BaseModel):
    host: str = Field(default_factory=lambda: os.getenv("SMTP_HOST", "smtp.gmail.com"))
    port: int = Field(default_factory=lambda: _safe_int(os.getenv("SMTP_PORT"), 587))
    user: Optional[str] = Field(default_factory=lambda: os.getenv("SMTP_USER"))
    password: Optional[str] = Field(default_factory=lambda: os.getenv("SMTP_PASSWORD"))
    recipients: List[str] = Field(
        default_factory=lambda: [
            r.strip()
            for r in os.getenv("NOTIFICATION_RECIPIENTS", "").split(",")
            if r.strip()
        ]
    )


class PeerTubeSettings(BaseModel):
    enabled: bool = Field(default_factory=lambda: os.getenv("PEERTUBE_ENABLED", "false").lower() == "true")
    instance_url: Optional[str] = Field(default_factory=lambda: os.getenv("PEERTUBE_INSTANCE_URL"))
    username: Optional[str] = Field(default_factory=lambda: os.getenv("PEERTUBE_USERNAME"))
    password: Optional[str] = Field(default_factory=lambda: os.getenv("PEERTUBE_PASSWORD"))
    client_id: Optional[str] = Field(default_factory=lambda: os.getenv("PEERTUBE_CLIENT_ID"))
    client_secret: Optional[str] = Field(default_factory=lambda: os.getenv("PEERTUBE_CLIENT_SECRET"))
    access_token: Optional[str] = Field(default_factory=lambda: os.getenv("PEERTUBE_ACCESS_TOKEN"))
    channel_name: Optional[str] = Field(default_factory=lambda: os.getenv("PEERTUBE_CHANNEL_NAME"))
    privacy_status: int = Field(default_factory=lambda: _safe_int(os.getenv("PEERTUBE_PRIVACY_STATUS"), 1))


class FediverseSettings(BaseModel):
    enabled: bool = Field(default_factory=lambda: os.getenv("FEDIVERSE_ENABLED", "false").lower() == "true")
    mastodon_instance: Optional[str] = Field(default_factory=lambda: os.getenv("MASTODON_INSTANCE_URL"))
    mastodon_access_token: Optional[str] = Field(default_factory=lambda: os.getenv("MASTODON_ACCESS_TOKEN"))
    lemmy_instance: Optional[str] = Field(default_factory=lambda: os.getenv("LEMMY_INSTANCE_URL"))
    lemmy_auth_token: Optional[str] = Field(default_factory=lambda: os.getenv("LEMMY_AUTH_TOKEN"))
    lemmy_community_id: Optional[int] = Field(
        default_factory=lambda: _safe_int(os.getenv("LEMMY_COMMUNITY_ID"), None) if os.getenv("LEMMY_COMMUNITY_ID") else None
    )


class ProcessingSettings(BaseModel):
    resolution: str = Field(default_factory=lambda: os.getenv("VIDEO_RESOLUTION", "1920x1080"))
    target_fps: int = Field(default_factory=lambda: _safe_int(os.getenv("VIDEO_TARGET_FPS"), 60))
    audio_ducking_db: str = Field(default_factory=lambda: os.getenv("VIDEO_AUDIO_DUCKING_DB", "-15dB"))
    mute_raw_audio: bool = Field(
        default_factory=lambda: os.getenv("MUTE_RAW_AUDIO", "true").lower() == "true"
    )
    video_preset: str = Field(default_factory=lambda: os.getenv("VIDEO_PRESET", "veryfast"))
    temp_dir: Path = Field(default_factory=lambda: Path(os.getenv("TEMP_PROCESSING_DIR", "temp")))
    output_dir: Path = Field(default_factory=lambda: Path(os.getenv("OUTPUT_DIR", "output")))
    music_library_file: Path = Field(default=Path("config/music_library.json"))
    history_file: Path = Field(default=Path("data/history.json"))
    delete_input_after_processing: bool = Field(
        default_factory=lambda: os.getenv("DELETE_INPUT_AFTER_PROCESSING", "true").lower() == "true"
    )
    generate_thumbnail: bool = Field(
        default_factory=lambda: os.getenv("GENERATE_THUMBNAIL", "true").lower() == "true"
    )
    outro_tail_enabled: bool = Field(
        default_factory=lambda: os.getenv("OUTRO_TAIL_ENABLED", "true").lower() == "true"
    )
    outro_tail_path: Path = Field(
        default_factory=lambda: Path(os.getenv("OUTRO_TAIL_PATH", "assets/animations/like_share_subscribe_endcredits.mp4"))
    )
    outro_tail_duration: float = Field(
        default_factory=lambda: _safe_float(os.getenv("OUTRO_TAIL_DURATION"), 9.5)
    )
    remove_ads: bool = Field(
        default_factory=lambda: os.getenv("REMOVE_ADS", "true").lower() == "true"
    )
    min_ad_duration: float = Field(
        default_factory=lambda: _safe_float(os.getenv("MIN_AD_DURATION"), 4.0)
    )
    max_ad_duration: float = Field(
        default_factory=lambda: _safe_float(os.getenv("MAX_AD_DURATION"), 120.0)
    )
    ldoe_player_name: str = Field(
        default_factory=lambda: os.getenv("LDOE_PLAYER_NAME", "adistar656")
    )
    ldoe_player_id: str = Field(
        default_factory=lambda: os.getenv("LDOE_PLAYER_ID", "#9045")
    )
    ldoe_clan_name: str = Field(
        default_factory=lambda: os.getenv("LDOE_CLAN_NAME", "Stark029")
    )
    intro_style: str = Field(
        default_factory=lambda: os.getenv("INTRO_STYLE", "bumper")
    )
    intro_duration: float = Field(
        default_factory=lambda: _safe_float(os.getenv("INTRO_DURATION"), 3.5)
    )
    intro_bg_path: Path = Field(
        default_factory=lambda: Path(os.getenv("INTRO_BG_PATH", "assets/backgrounds/ldoe_cover_art.jpg"))
    )
    intro_audio_enabled: bool = Field(
        default_factory=lambda: os.getenv("INTRO_AUDIO_ENABLED", "false").lower() == "true"
    )
    intro_audio_language: str = Field(
        default_factory=lambda: os.getenv("INTRO_AUDIO_LANGUAGE", "en")
    )
    remove_idle_segments: bool = Field(
        default_factory=lambda: os.getenv("REMOVE_IDLE_SEGMENTS", "true").lower() == "true"
    )
    min_idle_duration: float = Field(
        default_factory=lambda: _safe_float(os.getenv("MIN_IDLE_DURATION"), 15.0)
    )
    idle_motion_threshold: float = Field(
        default_factory=lambda: _safe_float(os.getenv("IDLE_MOTION_THRESHOLD"), 0.015)
    )
    motion_fast_stream_copy: bool = Field(
        default_factory=lambda: os.getenv("MOTION_FAST_STREAM_COPY", "true").lower() == "true"
    )
    burn_in_subtitles: bool = Field(
        default_factory=lambda: os.getenv("BURN_IN_SUBTITLES", "false").lower() == "true"
    )
    like_prompt_enabled: bool = Field(
        default_factory=lambda: os.getenv("ENABLE_LIKE_PROMPT", "true").lower() == "true"
    )
    like_prompt_duration: float = Field(
        default_factory=lambda: _safe_float(os.getenv("LIKE_PROMPT_DURATION"), 4.5)
    )
    premiere_enabled: bool = Field(
        default_factory=lambda: os.getenv("ENABLE_PREMIERE_MODE", "false").lower() == "true"
    )
    premiere_countdown_seconds: float = Field(
        default_factory=lambda: _safe_float(os.getenv("PREMIERE_COUNTDOWN_SECONDS"), 15.0)
    )


class CommentarySettings(BaseModel):
    enabled: bool = Field(
        default_factory=lambda: os.getenv("ENABLE_VOICE_COMMENTARY", "true").lower() == "true"
    )
    language: str = Field(
        default_factory=lambda: os.getenv("COMMENTARY_LANGUAGE", "hi").lower().strip()
    )
    persona: str = Field(default_factory=lambda: os.getenv("COMMENTARY_PERSONA", "casual"))
    voice: str = Field(default_factory=lambda: os.getenv("COMMENTARY_VOICE", "en-US-BrianMultilingualNeural"))
    rate: str = Field(default_factory=lambda: os.getenv("COMMENTARY_RATE", "+0%"))
    pitch: str = Field(default_factory=lambda: os.getenv("COMMENTARY_PITCH", "+0Hz"))
    volume_boost_db: str = Field(default_factory=lambda: os.getenv("COMMENTARY_VOLUME_BOOST_DB", "+1dB"))
    include_bgm: bool = Field(
        default_factory=lambda: os.getenv("COMMENTARY_INCLUDE_BGM", "true").lower() == "true"
    )
    bgm_volume_db: str = Field(
        default_factory=lambda: os.getenv("COMMENTARY_BGM_VOLUME_DB", "-22dB")
    )
    ducking_ratio: float = Field(
        default_factory=lambda: _safe_float(os.getenv("COMMENTARY_DUCKING_RATIO"), 3.5)
    )
    min_cue_interval: float = Field(
        default_factory=lambda: _safe_float(os.getenv("COMMENTARY_MIN_CUE_INTERVAL"), 25.0)
    )
    multilingual_enabled: bool = Field(
        default_factory=lambda: os.getenv("COMMENTARY_MULTILINGUAL_ENABLED", "true").lower() == "true"
    )
    multilingual_languages: List[str] = Field(
        default_factory=lambda: [
            l.strip().lower()
            for l in os.getenv("COMMENTARY_MULTILINGUAL_LANGUAGES", "de,es,ru,fr,hi").split(",")
            if l.strip()
        ]
    )
    voice_cloning_enabled: bool = Field(
        default_factory=lambda: os.getenv("VOICE_CLONING_ENABLED", "false").lower() == "true"
    )
    voice_cloning_endpoint: Optional[str] = Field(
        default_factory=lambda: os.getenv("VOICE_CLONING_ENDPOINT")
    )
    voice_cloning_timeout_sec: float = Field(
        default_factory=lambda: _safe_float(os.getenv("VOICE_CLONING_TIMEOUT_SEC"), 10.0)
    )
    regional_hinglish_voice: str = Field(
        default_factory=lambda: os.getenv("REGIONAL_HINGLISH_VOICE", "en-IN-PrabhatNeural")
    )
    regional_hinglish_rate: str = Field(
        default_factory=lambda: os.getenv("REGIONAL_HINGLISH_RATE", "+2%")
    )
    regional_hinglish_pitch: str = Field(
        default_factory=lambda: os.getenv("REGIONAL_HINGLISH_PITCH", "+0Hz")
    )

    @property
    def effective_voice(self) -> str:
        """Resolve the active synthesis voice based on language switch and voice overrides."""
        explicit_voice = os.getenv("COMMENTARY_VOICE")
        if self.language in ("hi", "hinglish"):
            if explicit_voice and any(explicit_voice.startswith(p) for p in ("en-IN-", "hi-IN-", "hi-")):
                return explicit_voice
            return self.regional_hinglish_voice
        return explicit_voice if explicit_voice else self.voice

    @property
    def effective_rate(self) -> str:
        """Resolve the active speech rate based on language switch."""
        explicit_rate = os.getenv("COMMENTARY_RATE")
        if self.language in ("hi", "hinglish"):
            return os.getenv("REGIONAL_HINGLISH_RATE") or self.regional_hinglish_rate
        return explicit_rate if explicit_rate else self.rate

    @property
    def effective_pitch(self) -> str:
        """Resolve the active speech pitch based on language switch."""
        explicit_pitch = os.getenv("COMMENTARY_PITCH")
        if self.language in ("hi", "hinglish"):
            return os.getenv("REGIONAL_HINGLISH_PITCH") or self.regional_hinglish_pitch
        return explicit_pitch if explicit_pitch else self.pitch


class ShortsSettings(BaseModel):
    enabled: bool = Field(
        default_factory=lambda: os.getenv("ENABLE_AUTOGENERATE_SHORTS", "true").lower() == "true"
    )
    upload_shorts: bool = Field(
        default_factory=lambda: os.getenv("UPLOAD_AUTOGENERATED_SHORTS", "true").lower() == "true"
    )
    privacy_status: str = Field(
        default_factory=lambda: os.getenv("SHORTS_PRIVACY_STATUS", "scheduled")
    )
    schedule_delay_hours: float = Field(
        default_factory=lambda: _safe_float(os.getenv("SHORTS_SCHEDULE_DELAY_HOURS"), 8.0)
    )
    output_dir: Path = Field(
        default_factory=lambda: Path(os.getenv("SHORTS_OUTPUT_DIR", "data/shorts"))
    )
    duration: float = Field(
        default_factory=lambda: _safe_float(os.getenv("SHORTS_DEFAULT_DURATION"), 35.0)
    )
    min_video_duration_for_shorts: float = Field(
        default_factory=lambda: _safe_float(os.getenv("SHORTS_MIN_SOURCE_DURATION"), 60.0)
    )
    playlist_title: str = Field(
        default_factory=lambda: os.getenv("SHORTS_PLAYLIST_TITLE", "Last Day on Earth: Survival — Shorts")
    )
    crop_mode: str = Field(
        default_factory=lambda: os.getenv("SHORTS_CROP_MODE", "fit").lower().strip()
    )
    burn_captions: bool = Field(
        default_factory=lambda: os.getenv("SHORTS_BURN_CAPTIONS", "true").lower() == "true"
    )
    max_shorts_per_episode: int = Field(
        default_factory=lambda: _safe_int(os.getenv("MAX_SHORTS_PER_EPISODE"), 2)
    )
    second_short_delay_hours: float = Field(
        default_factory=lambda: _safe_float(os.getenv("SECOND_SHORT_DELAY_HOURS"), 18.0)
    )


class StitchSettings(BaseModel):
    enabled: bool = Field(
        default_factory=lambda: os.getenv("STITCH_ENABLED", "false").lower() == "true"
    )
    api_key: str = Field(default_factory=lambda: os.getenv("STITCH_API_KEY", ""))
    project_id: str = Field(default_factory=lambda: os.getenv("STITCH_PROJECT_ID", ""))
    model_id: str = Field(default_factory=lambda: os.getenv("STITCH_MODEL_ID", ""))
    endpoint: str = Field(
        default_factory=lambda: os.getenv("STITCH_ENDPOINT", "https://stitch.googleapis.com/mcp")
    )
    timeout_sec: float = Field(
        default_factory=lambda: _safe_float(os.getenv("STITCH_TIMEOUT_SEC"), 90.0)
    )
    output_dir: Path = Field(
        default_factory=lambda: Path(os.getenv("STITCH_OUTPUT_DIR", "assets/design/stitch"))
    )
    thumbnail_min_episode: int = Field(
        default_factory=lambda: _safe_int(os.getenv("STITCH_THUMBNAIL_MIN_EPISODE"), 167)
    )
    generate_per_episode: bool = Field(
        default_factory=lambda: os.getenv("STITCH_GENERATE_PER_EPISODE", "false").lower() == "true"
    )


class ZoneSplittingSettings(BaseModel):
    enabled: bool = Field(
        default_factory=lambda: os.getenv("ENABLE_ZONE_SPLITTING", "false").lower() == "true"
    )
    output_dir: Path = Field(
        default_factory=lambda: Path(os.getenv("ZONE_SPLITS_OUTPUT_DIR", "data/zone_splits"))
    )
    min_segment_seconds: float = Field(
        default_factory=lambda: _safe_float(os.getenv("ZONE_MIN_SEGMENT_SECONDS"), 90.0)
    )
    merge_gap_seconds: float = Field(
        default_factory=lambda: _safe_float(os.getenv("ZONE_MERGE_GAP_SECONDS"), 20.0)
    )
    boundary_pad_seconds: float = Field(
        default_factory=lambda: _safe_float(os.getenv("ZONE_BOUNDARY_PAD_SECONDS"), 2.0)
    )
    include_event_zones: bool = Field(
        default_factory=lambda: os.getenv("ZONE_INCLUDE_EVENTS", "true").lower() == "true"
    )
    include_resource_zones: bool = Field(
        default_factory=lambda: os.getenv("ZONE_INCLUDE_RESOURCE_ZONES", "false").lower() == "true"
    )
    generate_zone_shorts: bool = Field(
        default_factory=lambda: os.getenv("ZONE_GENERATE_SHORTS", "true").lower() == "true"
    )
    separate_shorts_playlists: bool = Field(
        default_factory=lambda: os.getenv("ZONE_SEPARATE_SHORTS_PLAYLISTS", "true").lower() == "true"
    )
    max_zone_videos_per_episode: int = Field(
        default_factory=lambda: _safe_int(os.getenv("MAX_ZONE_VIDEOS_PER_EPISODE"), 3)
    )
    max_cloud_runtime_seconds: int = Field(
        default_factory=lambda: _safe_int(os.getenv("ZONE_MAX_RUNTIME_SECONDS"), 14400)
    )
    zone_history_file: Path = Field(
        default_factory=lambda: Path(os.getenv("ZONE_HISTORY_FILE", "data/zone_history.json"))
    )
    zone_lock_file: Path = Field(
        default_factory=lambda: Path(os.getenv("ZONE_LOCK_FILE", "data/.zone_processing_lock.json"))
    )


class PipelineSettings(BaseModel):
    environment: str = Field(default_factory=lambda: os.getenv("ENVIRONMENT", "development"))
    log_level: str = Field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    drive: GoogleDriveSettings = Field(default_factory=GoogleDriveSettings)
    gmail: GmailSettings = Field(default_factory=GmailSettings)
    gemini: GeminiSettings = Field(default_factory=GeminiSettings)
    youtube: YouTubeSettings = Field(default_factory=YouTubeSettings)
    peertube: PeerTubeSettings = Field(default_factory=PeerTubeSettings)
    fediverse: FediverseSettings = Field(default_factory=FediverseSettings)
    smtp: SMTPSettings = Field(default_factory=SMTPSettings)
    processing: ProcessingSettings = Field(default_factory=ProcessingSettings)
    commentary: CommentarySettings = Field(default_factory=CommentarySettings)
    shorts: ShortsSettings = Field(default_factory=ShortsSettings)
    stitch: StitchSettings = Field(default_factory=StitchSettings)
    zone_splitting: ZoneSplittingSettings = Field(default_factory=ZoneSplittingSettings)


def get_settings() -> PipelineSettings:
    """Return loaded settings instance."""
    return PipelineSettings()
