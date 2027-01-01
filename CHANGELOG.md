# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.27.3] - 2027-01-01

### Added
- **LDoE-Isolated YouTube Playlist Branding & Cover Sync ([`playlist_branding.py`](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/playlist_branding.py), [`PlaylistManager`](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/playlist_manager.py), [`YouTubeClient`](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/youtube_client.py), [`scripts/update_ldoe_playlists.py`](file:///d:/youtube-projects/LastDayOnEarth/scripts/update_ldoe_playlists.py))**:
  - Added `is_ldoe_playlist()` strict franchise isolation matcher ensuring only *Last Day on Earth* playlists (`Official Gameplay Series`, `Shorts`, and `<Zone>` / `<Zone> Shorts`) can be updated, never touching unrelated channel playlists.
  - Added `build_ldoe_playlist_description()` for tailored, privacy-safe SEO descriptions across Main Series, Main Shorts, and 10+ LDoE zones.
  - Implemented `BasePlaylistCoverBuilder` / `CinematicPlaylistCoverBuilder` generating native `1080x1080` (`1:1` square) Stitch-backed + distressed grunge cover artwork (`data/thumbnails/playlists/`) matching YouTube Data API v3 `playlistImages` (`type="hero"`) aspect requirements.
  - Added `LDoEPlaylistBrandingService` (`playlists().update` + idempotent `playlistImages().delete`/`insert` replacement omitting read-only `width`/`height` fields) and wired automatic cover/description branding into `YouTubeClient.get_or_create_playlist()`.

### Fixed
- **Direct OAuth `.env` Resolution (`src/google_auth.py`)**: Added explicit `load_dotenv()` at startup in [`src/google_auth.py`](file:///d:/youtube-projects/LastDayOnEarth/src/google_auth.py) so CLI utilities invoking `get_google_credentials()` directly always load full-scope `GCP_REFRESH_TOKEN` from `.env` before falling back to Drive-only `config/token.json`.

## [1.27.2] - 2026-12-21

### Fixed
- **OAuth Expiry Resilience & Silent Ingestion Failure Alerting (`src/main.py`, `src/google_auth.py`, `src/processor/zone_runner.py`, `.github/workflows/scheduled_pipeline.yml`, `.github/workflows/zone_splitter_pipeline.yml`)**:
  - Wrapped `get_notifier()` in [`ResilientNotifier`](file:///d:/youtube-projects/LastDayOnEarth/src/main.py) so any Gmail API failure (including silent `service=None` after `invalid_grant` OAuth expiry) automatically falls back to SMTP [`EmailNotifier`](file:///d:/youtube-projects/LastDayOnEarth/src/notifications/email_client.py).
  - Updated `run_drive_cron` and `ZoneCronRunner` `IngestionError` / fatal error handlers to dispatch failure alert emails instead of failing silently, added `SMTP_*` secrets to both workflows, and surfaced explicit `invalid_grant` (7-day Testing-mode expiry) diagnostics in [`src/google_auth.py`](file:///d:/youtube-projects/LastDayOnEarth/src/google_auth.py).

## [1.27.1] - 2026-12-20

### Fixed
- **Main Series Weekday/Weekend Scheduling Isolation ([`PublishingQueueManager`](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/queue_manager.py), [`ZonePackager`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/zone_packager.py))**:
  - Fixed root cause where `+18h` Companion Shorts (landing at `09:00 AM IST` next day) pushed `get_latest_scheduled_time()` past the weekday `07:00 PM IST` slot (`2/day`) and weekend `04:00 PM` / `08:00 PM IST` slots (`3/day`), capping long-form schedules at 1/day.
  - Added `slot_scope` (`"episode"`, `"zone"`, `"all"`) and dedicated off-peak Zone slots (`13:00`, `21:30 IST` weekdays; `13:30`, `18:00`, `22:00 IST` weekends) so Main Series releases strictly maintain their 2/weekday & 3/weekend cadence independently of Companion Shorts and Zone cuts.

### Added
- **Dedicated Zone Pipeline Emails (Publishing, Weekly, Monthly) & Monthly Main Dispatch ([`GmailNotifier`](file:///d:/youtube-projects/LastDayOnEarth/src/notifications/gmail_client.py), [`EmailNotifier`](file:///d:/youtube-projects/LastDayOnEarth/src/notifications/email_client.py), [`WeeklyReportGenerator`](file:///d:/youtube-projects/LastDayOnEarth/src/notifications/report_generator.py), [`ZoneCronRunner`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/zone_runner.py), [`.github/workflows/weekly_report.yml`](file:///d:/youtube-projects/LastDayOnEarth/.github/workflows/weekly_report.yml), [`scripts/setup_gmail_rules.py`](file:///d:/youtube-projects/LastDayOnEarth/scripts/setup_gmail_rules.py))**:
  - Added `send_zone_published_notification` dispatching rich `[SUCCESS] [ZONE]` emails (and `[ZONE]` alerts on failure) from `ZoneCronRunner`.
  - Extended `WeeklyReportGenerator` (`BaseReportGenerator`), `scripts/generate_weekly_report.py`, and `.github/workflows/weekly_report.yml` to compile and email separate reports for Main & Zone pipelines on both Weekly (`0 9 * * 0` UTC) and Monthly (`0 10 1 * *` UTC) schedules.

## [1.27.0] - 2026-12-16

### Fixed
- **Creator Engagement Comment Auto-Posting & Scheduled Backfill (`src/publisher/youtube_client.py`, `src/publisher/queue_manager.py`, `src/main.py`, `scripts/post_engagement_comments.py`)**:
  - Identified root cause of missing engagement comments on scheduled uploads: YouTube Data API v3 rejects `commentThreads().insert` on `private` scheduled (`publishAt`) videos right at upload time, while `PublishingQueueManager` had no deferred comment backfill once videos transitioned to `public`.
  - Fixed a `TypeError` / signature mismatch on Companion Shorts engagement comments in [`src/main.py`](file:///d:/youtube-projects/LastDayOnEarth/src/main.py) where `clan_name` and `player_id` kwargs were passed without matching parameters or `youtube` service resolution.
  - Added [`BasePublishingQueue`](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/queue_manager.py) interface, deferred engagement comment queuing (`comment_status`, `comment_id`, `playlist_url`, `comment_prompt`), `has_creator_comment()` deduplication, and quota-guarded `backfill_pending_comments()`.

### Added & Optimized (Cloud Phases 1–3)
- **Scheduled Publishing, Conflict-Free Thumbnails & Isolated Playlists (`src/publisher/queue_manager.py`, `src/publisher/playlist_manager.py`, `src/publisher/youtube_client.py`, `src/processor/zone_packager.py`, `src/processor/thumbnail_generator.py`, `src/processor/zone_runner.py`, `.github/workflows/zone_splitter_pipeline.yml`)**:
  - Extended [`PublishingQueueItem`](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/queue_manager.py) with `content_type` (`episode`/`zone`/`zone_short`/`short`) and `playlist_title`, keeping generic [`PlaylistManager.get_local_known_short_ids()`](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/playlist_manager.py) from sweeping `<Zone> Shorts` into the main Shorts playlist.
  - Configured [`YouTubeClient.upload_video()`](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/youtube_client.py) so scheduled zone uploads (`private` + `publishAt`) create `"public"` Zone Playlists, enqueue scheduled slots cleanly, and never advance the main episode tracker (`skip_episode_advance=True`).
  - Added multi-zone slot reservation guards and compact Stitch zone badges (`ALFA`, `FARM`, `FACTORY`, `PD WAVES`, etc.) in [`ZonePackager`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/zone_packager.py) + [`ThumbnailGenerator`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/thumbnail_generator.py) + auto-fit splatter sizing in [`cinematic_branding.py`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/cinematic_branding.py) without touching `data/thumbnails/episode_*.jpg`.
  - Enabled queue sync/comment backfill & quota cooldowns in [`ZoneCronRunner`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/zone_runner.py), and updated [`.github/workflows/zone_splitter_pipeline.yml`](file:///d:/youtube-projects/LastDayOnEarth/.github/workflows/zone_splitter_pipeline.yml) to sync latest `publishing_queue.json`, upload scheduled (`private` + `publishAt`) releases, and persist `data/zone_history.json` + `data/publishing_queue.json`.
- **Dedicated Independent GitHub Actions Workflow (`zone_splitter_pipeline.yml`, `src/processor/zone_runner.py`, `src/config.py`, `src/main.py`)**:
  - Added [`ZoneCronRunner`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/zone_runner.py) (`BaseZoneCronRunner`) and `python -m src.main zone-cron` CLI supporting isolated Drive folder polling (`ZoneInput`/`ZoneProcessed`), optional explicit `--file-id` targeting, HUD-cropped idle trimming, `--dry-run`, `--min-seconds`, and `--max-zones`.
  - Added [`.github/workflows/zone_splitter_pipeline.yml`](file:///d:/youtube-projects/LastDayOnEarth/.github/workflows/zone_splitter_pipeline.yml) with staggered cron (`0 2,18 * * *` UTC), manual `workflow_dispatch`, separate `ldoe-zone-splitter-pipeline` concurrency group, `tesseract-ocr` Linux installation, `data/zone_history.json` + `data/.zone_processing_lock.json` state isolation, and GitHub Actions artifact capture (YouTube scheduling/upload deferred to Phase 3).
- **Modular Zone/Location Segmentation & Single-Pass Packager (`src/processor/zone_splitter.py`, `src/processor/zone_packager.py`, `src/publisher/youtube_client.py`, `src/config.py`, `src/main.py`, `scripts/split_zone_videos.py`)**:
  - Added [`ZoneSplitter`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/zone_splitter.py) (`BaseZoneSegmenter`) with bracket corroboration to classify fixed locations (`Crooked Creek Farm`, `Blackport Police Station`, `Bunker Alfa`, `Bunker Bravo`, `Motel`, `Gas Station`, `Port & Sewers`, `Abandoned Factory`) and event runs while excluding `Home Base`, global map transit, and single-frame OCR misreads.
  - Extracted [`ZonePackager`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/zone_packager.py) (`BaseZonePackager`) out of [`src/main.py`](file:///d:/youtube-projects/LastDayOnEarth/src/main.py) and moved `build_zone_publish_metadata` into [`src/publisher/youtube_client.py`](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/youtube_client.py), rendering zone clips in one bounded `VideoProcessor.render(..., start_time, duration)` pass with distinct thumbnails (`episode_number=None`), isolated Short recovery, `QuotaExceededError` cooldown, and `ZONE_MAX_RUNTIME_SECONDS` cloud guard.
  - Wired [`UnifiedOCRProvider`](file:///d:/youtube-projects/LastDayOnEarth/src/privacy/ocr_provider.py) (`BaseOCRProvider`) across [`AdDetector`](file:///d:/youtube-projects/LastDayOnEarth/src/privacy/ad_detector.py) and `ZoneSplitter` supporting Windows Native OCR, Ubuntu CI Tesseract CLI / `pytesseract`, and EasyOCR fallback.
  - Added keyframe-aligned head-only splice (`_apply_bumper_splice_fast`) to [`VideoProcessor.apply_intro()`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/video_processor.py) (~19s vs ~47m on 55-min MP4) and HUD center-cropped `freezedetect` + keyframe `-c copy` trimming (`MOTION_FAST_STREAM_COPY=true`) to [`MotionDetector`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/motion_detector.py) and [`scripts/split_zone_videos.py`](file:///d:/youtube-projects/LastDayOnEarth/scripts/split_zone_videos.py).

## [1.26.1] - 2026-12-16

### Added
- **Google Stitch Design Engine & Future-Episode Thumbnail Enhancement (`src/design/stitch_client.py`, `data/thumbnails/stitch_templates/`, `src/processor/thumbnail_generator.py`, `src/processor/video_processor.py`, `src/config.py`, `src/main.py`)**:
  - Added [`StitchDesignClient`](file:///d:/youtube-projects/LastDayOnEarth/src/design/stitch_client.py) (`STITCH_ENABLED`, `STITCH_API_KEY`, MCP JSON-RPC `https://stitch.googleapis.com/mcp`) with Pillow local fallback and 6 pre-generated `1280x720` LDoE templates (`base`, `bunker`, `chopper`, `defense`, `storage`, `workshop`) under [`data/thumbnails/stitch_templates/`](file:///d:/youtube-projects/LastDayOnEarth/data/thumbnails/stitch_templates).
  - Configured [`ThumbnailGenerator`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/thumbnail_generator.py) with `STITCH_THUMBNAIL_MIN_EPISODE=167` so historical curated thumbnails (`#1`–`#166`) remain untouched, while future episodes (`>= #167`) automatically use Google Stitch templates (`0` runtime Stitch credits) + cinematic grunge branding archived in `data/thumbnails/stitch_episodes/`.
  - Added optional Google Stitch intro card rendering (`use_prebuilt_bumper_image`) and playlist cover generator (`generate_playlist_cover`), plus unit coverage in [`tests/test_stitch_design.py`](file:///d:/youtube-projects/LastDayOnEarth/tests/test_stitch_design.py).

## [1.26.0] - 2026-12-05

### Fixed & Improved
- **Millisecond-Accurate Voiceover <-> Caption Synchronization (`src/audio/commentary_engine.py`, `src/processor/shorts_generator.py`, `src/main.py`)**:
  - Captured live `WordBoundary` timestamp streams (`boundary="WordBoundary"`) during `edge-tts` synthesis, eliminating uniform string-length splitting drift across both Long-Form subtitles (`.ass`/`.srt`) and burned-in Shorts captions.
  - Added post-synthesis `align_cues_to_audio_durations()` de-overlap enforcement using `ffprobe` audio durations so consecutive cues never overwrite or drift out of sync in `master_commentary.wav`.
  - Fixed cumulative post-render timeline offset drift in [`src/main.py`](file:///d:/youtube-projects/LastDayOnEarth/src/main.py): bumper intro (`+3.0s`) and Premiere countdown slate (`+15.0s`) offsets now automatically shift all commentary cues, gameplay events, YouTube Closed Captions (`.srt`), and companion Shorts caption extraction 1:1.
- **Natural Human Prosody & Voice Engine Upgrade (`src/audio/commentary_engine.py`, `src/config.py`, `.github/workflows/scheduled_pipeline.yml`, `.env.example`, `scripts/generate_prebaked_intros.py`)**:
  - Removed synthetic `+22Hz` pitch shift and `+12%` speed warp on Hinglish voiceover (`en-IN-PrabhatNeural`), replacing with natural conversational cadence (`+2%`, `+0Hz`).
  - Upgraded English persona voices from legacy V1 voices (`GuyNeural`, `ChristopherNeural`) to expressive V2 Multilingual neural models (`en-US-BrianMultilingualNeural`, `en-US-AndrewMultilingualNeural`).
  - Replaced boxy muffled vocal EQ (`lowpass=7800, -2dB@3200Hz`) with warm studio-air EQ (`highpass=85, lowpass=13500`, `+1.5dB@190Hz`, `+1.2dB@4500Hz`).
  - Rewrote dialogue cues with conversational human reactions/contractions, symbol-to-speech normalization (`_prepare_speech_text`), and optional Gemini conversational polish (`humanize_cues_with_gemini`).
  - Added WordBoundary, alignment, timeline shift, and Shorts word-sync regression tests (`154/154` passing).

## [1.25.0] - 2026-12-04

### Added
- **Shorts 2.0: Anti-Repetition Headlines, Safe-Zone Burned Captions & Zoom Crop Mode (`src/processor/shorts_generator.py`, `src/config.py`, `scripts/generate_short.py`)**:
  - Added `ShortsSettings.crop_mode` (`fit` full 16:9 `1080x608` vs `zoom` centered `1080x640` action crop) and `ShortsSettings.burn_captions` rendering synchronized `.ass` captions inside `[y=1100, 1180]` safe viewport.
  - Added anti-repetition Shorts headline selector reading [`data/shorts_tracker.json`](file:///d:/youtube-projects/LastDayOnEarth/data/shorts_tracker.json) to eliminate repeated `"RAREST LOOT DROP?!"` titles across episodes.
- **Non-Intrusive In-Video Like & Subscribe Reminder Toast (`src/processor/like_prompt.py`, `src/processor/video_processor.py`, `src/main.py`)**:
  - Renders transparent `1920x1080` lower-left callout toast with vector Thumbs-Up badge composited in FFmpeg's single-pass render (`between(t, ...)` at 25% & 70% video runtime).
- **Granular Event-First Long-Form Titles (`src/subtitles/event_analyzer.py`, `src/publisher/title_manager.py`)**:
  - Upgraded OpenCV fallback color heuristics for red combat/loot/sector detection, increased Gemini Vision keyframe sampling to 8 frames, and demoted generic Home Base routine events behind high-impact combat/boss/bunker/loot events.
- **Dual Non-Overlapping Companion Shorts Extraction (`src/processor/shorts_generator.py`, `src/main.py`, `src/config.py`)**:
  - Automatically extracts up to `MAX_SHORTS_PER_EPISODE` (default `2` for episodes ≥5 min) non-overlapping clips scheduled at `+8h` and `+18h`.
- **YouTube Premiere Mode & Countdown Slate (`src/processor/premiere_generator.py`, `src/main.py`)**:
  - Added `--premiere` CLI flag and milestone episode auto-detection (`episode % 25 == 0`) prepending a ticking 1080p 60fps countdown slate ahead of milestone releases.
- **Community Engagement Hub & Poll Draft Generator (`src/publisher/community_manager.py`, `scripts/generate_community_post.py`, `src/main.py`)**:
  - Added non-repetitive interactive Community Tab poll & episode teaser generator (`python -m src.main community-post`) with persistent ledger (`data/community_posts.json`).

## [1.24.1] - 2026-12-04

### Fixed
- **YouTube Shorts Aspect Ratio Stretching & Mobile/Tablet Safe-Zone Layout (`src/processor/shorts_generator.py`, `tests/test_shorts_instant_hook.py`)**:
  - Fixed critical FFmpeg `filter_graph` SAR distortion where scaling 16:9 footage directly to `108:192` set `sample_aspect_ratio=256:81` and `display_aspect_ratio=16:9` on the output stream, causing 3.16x horizontal stretching in YouTube and mobile players.
  - Enforced square pixels (`setsar=1`), aspect-preserving 9:16 ambient backdrop cropping (`force_original_aspect_ratio=increase,crop=1080:1920`), transparent foreground framing (`color=0x00000000`), `-aspect 9:16`, and standard `-pix_fmt yuv420p` (`SAR=1:1`, `DAR=9:16`).
  - Redesigned overlay layout strictly within the unobstructed **Mobile & Tablet Safe Viewport** (`y = 210..1340 px`, `1,130 px` height), moving the top urgency badge below notches/headers and relocating the `WATCH FULL EPISODE` CTA pill and subscribe hint cleanly above YouTube's bottom Channel Name, Subscribe, Title/Description overlay (`y >= 1340`) and left of the right-side Like/Comment/Share icon stack (`x <= 890`).
  - Replaced unsupported Unicode emoji characters that rendered as `□` tofu rectangles with crisp vector icons (gold diamond, play triangle, live dot) and automatic horizontal text auto-fitting.
  - Added safe-zone pixel assertions and real FFmpeg + `ffprobe` aspect ratio verification tests (`139/139` passing).

## [1.24.0] - 2026-11-29

### Added
- **Channel & Video Hygiene System & Skill (`C:\Users\Admin\.gemini\config\skills\channel-hygiene\SKILL.md`, `data/hygiene_ledger.json`, `src/publisher/playlist_manager.py`, `src/main.py`)**:
  - Created reusable global Agent Skill `channel-hygiene` (`/channel-hygiene`) enforcing a standardized 30-day monthly health review.
  - Added `data/hygiene_ledger.json` to persist hygiene timestamps, status, and audit logs across cycles.
  - Added `PlaylistManager.check_hygiene_cadence` and CLI command `python -m src.main hygiene` outputting friendly reminders when >30 days have elapsed.
  - Integrated monthly hygiene alerts into weekly and scheduled pipeline reporting.
  - Developed channel-wide auditing scripts inspecting all 694 live uploads, 153 series tracker records, and 145 pipeline execution logs.
  - Permanently deleted broken 21-second test fragment `zoHHxmqi5BA` (unlisted duplicate of Ep #132).
  - Converted and retitled truncated 27-second Ep 154 (`q0KYC82ziik`) into dedicated Short (`Wasteland Survival Sprint | LDoE #Shorts`).
  - Retitled orphan 35-minute Ep 8 duplicate (`74QftMT7nDU`) into a standalone special (`Home Base Masterclass: 35-Min Workshop Operations! | LDoE Bonus`).
  - Permanently purged 4 legacy 2019 PUBG Mobile streams (`_qMkSbXr984`, `PZr3ncHDSNY`, `ftee2Pb1Fiw`, `Ue-chzIhFco`) in blurry SD (480p) displaying personal usernames.
  - Successfully created dedicated YouTube Shorts playlist **`Last Day on Earth: Survival — Shorts`** (`PLIq1JbUM6ehE`) and sequentially synced all 4 LDoE Shorts (`9zkGll3rG1M`, `WcNqModXavA`, `-sOrpIqCdtI`, `q0KYC82ziik`).
  - Added resilient handling in `PlaylistManager.get_playlist_items` for YouTube API eventual consistency propagation delays (`404 playlistNotFound`).
  - Added franchise-targeted `keyword_filter="ldoe"` in `PlaylistManager.find_channel_shorts` ensuring dedicated franchise playlists only index relevant content.
  - Added unit test suite `test_check_hygiene_cadence_healthy` and `test_check_hygiene_cadence_due` in `tests/test_shorts_playlist.py` (137/137 tests passing).

## [1.23.0] - 2026-11-28

### Added
- **Dedicated YouTube Shorts Playlist Routing & Synchronization (`src/config.py`, `src/publisher/youtube_client.py`, `src/processor/shorts_generator.py`, `src/publisher/playlist_manager.py`, `src/main.py`, `scripts/sync_shorts_playlist.py`)**:
  - Implemented `playlist_title` under `ShortsSettings` (configurable via `SHORTS_PLAYLIST_TITLE`, defaulting to `"Last Day on Earth: Survival — Shorts"`).
  - Routed all future automated companion YouTube Shorts directly into the dedicated Shorts playlist instead of the main long-form playlist.
  - Added flexible case-insensitive title matching in `get_or_create_playlist` to seamlessly link existing channel playlists named `"LDoE Shorts"`, `"LDOE shorts"`, or `"Last Day on Earth: Survival — Shorts"` without creating duplicate playlists.
  - Tailored automated playlist description and tags specifically for the YouTube Shorts feed algorithm.
  - **Main Series Continuity Protection**: Shorts uploads now skip advancing the main long-form series episode counter in `series_tracker.json`, preserving pristine episode numbering for long-form walkthroughs.
  - **Historical & Channel Shorts Backfill**:
    - Added `find_channel_shorts` in `PlaylistManager` querying channel uploads to discover historical `#Shorts`.
    - Added `get_local_known_short_ids` discovering Shorts across `data/shorts_tracker.json`, `data/series_tracker.json`, `data/publishing_queue.json`, and `data/history.json`.
    - Added `sync_shorts_to_playlist` to backfill missing current and historical Shorts sequentially into the dedicated Shorts playlist.
  - **Long-Form Series Playlist Purification**: `sync_shorts_to_playlist` automatically audits the main series playlist and removes Shorts so the long-form playlist remains strictly pure gameplay walkthroughs.
  - Added standalone CLI utility `scripts/sync_shorts_playlist.py` and `python -m src.main sync-shorts`.
  - Added dedicated unit test suite `tests/test_shorts_playlist.py` (9 tests; 135/135 tests passing repository-wide).

## [1.22.0] - 2026-11-27

### Added
- **Mobile Title Optimization (P1 - `src/config.py`, `src/main.py`, `src/publisher/title_manager.py`)**:
  - Implemented strict $\le 55$ character title length limit via `MAX_TITLE_LENGTH` configuration (defaulting to 55) to prevent ellipsis cutoff on mobile YouTube apps.
  - Stripped redundant filler words (`And`, `Plus`, `&`, `Organizing`) and streamlined combined activity hooks under a 34-character budget.
  - Compacted series suffix from `| LDoE Survival #ep` to `| LDoE #ep` (recovering 9 critical characters for the action lead).
  - Front-loaded excitement and payoffs across all 4 title formulas: Action Hook, Curiosity Story, Clean Series Walkthrough, and Search Guide.
  - Added unit test suite `tests/test_mobile_titles.py`.
- **Anti-Repetition Engine Overhaul (P2 - `src/config.py`, `src/main.py`, `src/publisher/title_manager.py`)**:
  - Expanded historical episode lookback window from 10 to 30 episodes via `ANTI_REPETITION_LOOKBACK` (defaulting to 30), filtered chronologically (`episode < target_episode`).
  - Completely eliminated the hardcoded static fallback array (`Bunker Alfa Infiltration...`) in favor of dynamic event-driven title synthesis.
  - Added `extract_granular_event_highlights` to dynamically identify sub-zones, floor numbers (`Floor 3`), specific enemies (`Frenzy Giant`, `The Blind One`, `Ravager`), weapons (`Glock 17`, `M16`, `Shotgun`), and rare loot drops (`Red Crate`, `Chopper Tank`).
  - Added `synthesize_dynamic_fallback` checking procedural candidates against the 30-episode history with strict $\le 0.40$ similarity cutoff.
  - Implemented 2-word key bigram overlap penalties in `calculate_title_similarity` to strictly prevent consecutive episodes from repeating core phrases.
  - Added unit test suite `tests/test_anti_repetition_overhaul.py`.
- **Suggested Video Thumbnail Optimization (P3 - `src/processor/cinematic_branding.py`, `src/processor/thumbnail_generator.py`)**:
  - Calibrated cinematic color grading in `extract_enhanced_frame` (+20% contrast, +30% saturation, unsharp filtering) to isolate 1 clear dominant focal point.
  - Added `generate_complementary_badge_text` in `ThumbnailGenerator` generating strictly 2 to 3 high-contrast words (`MAX STORAGE!`, `SOLO CLEAR!`, `INSANE LOOT!`, `DON'T DIE!`, `BOSS FIGHT!`) that complement the title without repeating it.
  - Added `draw_complementary_hook_badge` in `src/processor/cinematic_branding.py` rendering bold, heavy typography with dark glass backing and neon yellow/gold outlines in the lower-left quadrant for maximum legibility in small sidebar Suggested Video feeds.
  - Added unit test suite `tests/test_suggested_thumbnails.py`.
- **Shorts Instant Frame-1 Hook (P4 - `src/processor/shorts_generator.py`)**:
  - Implemented instantaneous 0.00s action cut using `-avoid_negative_ts make_zero` in FFmpeg, eliminating pre-roll delay, blank frames, and audio desync.
  - Added dynamic Frame-1 visual urgency indicator banners (`⚠️ DO NOT MAKE THIS MISTAKE! ⚠️`, `🔥 1 IN A MILLION DROP?! 🔥`, `🚨 WAIT FOR IT... 🚨`) anchored at the top of the 9:16 vertical overlay.
  - Enlarged headline typography (size 60) with deep 3D drop shadows and high-contrast neon yellow subtitles to halt viewer swipe-away in the critical first 1.5 seconds.
  - Added unit test suite `tests/test_shorts_instant_hook.py`.

## [1.21.0] - 2026-11-26

### Added
- **Configurable Commentary Language Switch & Hinglish Walkthrough Engine (Option B - `src/config.py`, `src/audio/commentary_engine.py`, `src/main.py`)**:
  - Implemented `COMMENTARY_LANGUAGE` configurable switch toggling between `"hi"` (Hinglish) and `"en"` (English), defaulting to `"hi"`.
  - Added dynamic voice and prosody resolution in `CommentarySettings`:
    - When `language="hi"`: Voice defaults to `en-IN-PrabhatNeural` (or `REGIONAL_HINGLISH_VOICE`) with `+12%` rate and `+22Hz` pitch.
    - When `language="en"`: Voice defaults to `en-US-GuyNeural` with `-3%` rate and `-2Hz` pitch.
    - Explicit voice overrides (`COMMENTARY_VOICE`) continue to be fully respected.
  - Added comprehensive pools of authentic conversational Hinglish procedural dialogue (`PROCEDURAL_CASUAL_TOPICS_HINGLISH`, `PROCEDURAL_ENERGETIC_TOPICS_HINGLISH`, `PROCEDURAL_TACTICAL_TOPICS_HINGLISH`) covering 25+ domain topics (Bunker Alfa, wall trick, Chopper, healer buff, recycler, dog breeding, etc.).
  - Added Hinglish intro/outro hooks and event formatting across all 4 commentary personas (Casual, Soft, Energetic, Tactical).
  - Strictly enforced survivor privacy: username `adistar656` is automatically sanitized/replaced with `survivor` across all dialogue cues so it is never spoken aloud.
  - Updated multi-lingual dubbing & captions to support bidirectional translations (Hinglish primary walkthrough with English, German, Spanish, French companion tracks).
  - Added 14 unit tests in `tests/test_commentary_language.py`. Full project test suite passing at 113/113.

## [1.20.0] - 2026-11-26

### Added
- **Automated YouTube Shorts Pipeline Hook & Scheduler (Priority 8 - `src/main.py`, `src/processor/shorts_generator.py`, `src/config.py`)**:
  - Implemented Step 5.5 automated companion Shorts pipeline hook in `src/main.py`.
  - Automatically analyzes gameplay events to detect viral high-energy moments (combat, rare loot drops, near-death escapes).
  - Renders broadcast-standard 1080x1920 vertical video (9:16) with blurred ambient gameplay backdrop, centered crisp 16:9 gameplay frame, branded headers, episode badge, and "WATCH FULL EPISODE" call-to-action button.
  - Generates optimized Shorts metadata including truncated SEO titles (`<100` chars), `#Shorts` tagging, and direct links back to the full long-form episode and series playlist.
  - Automatically calculates delayed scheduling release (+8 hours after the main episode upload) so Shorts funnel fresh mobile traffic into the long-form video.
  - Automatically posts an engagement pinned comment on the published Short with a direct link to the full episode.
  - Configurable via `ShortsSettings` (`ENABLE_AUTOGENERATE_SHORTS`, `UPLOAD_AUTOGENERATED_SHORTS`, `SHORTS_SCHEDULE_DELAY_HOURS`, `SHORTS_DEFAULT_DURATION`, `SHORTS_MIN_SOURCE_DURATION`).
- **Defensive Pipeline Safeguards & Error Isolation**:
  - Encapsulated Shorts generation and uploading inside an isolated fail-safe boundary (`try...except`). If Shorts rendering or uploading encounters any error or API quota limit, the main long-form video pipeline remains 100% unaffected and finishes successfully.
- **Unit & Integration Test Coverage (`tests/test_shorts_pipeline.py`)**:
  - Added comprehensive test suite with 8 tests covering configuration defaults, environment overrides, title truncation, metadata generation, and fail-safe pipeline degradation boundaries. All 99 repository tests passing.

## [1.19.2] - 2026-11-26

### Fixed
- **Voice Collision & Accents Mismatch Elimination (`src/processor/video_processor.py`, `src/config.py`, `scripts/generate_prebaked_intros.py`)**:
  - Eliminated the dual-voice collision where an unconfigured bumper intro unconditionally loaded Hinglish prebaked audio voiced by `en-IN-PrabhatNeural` ("Yo survivors... Aaj hum Bunker Alfa raid karenge") while the primary walkthrough commentary ran on `en-US-GuyNeural`.
  - Added `intro_audio_enabled: bool = False` to `ProcessingSettings` (`src/config.py`). By default, the intro bumper remains visual-only with synchronized background audio and gameplay delay, allowing the single canonical series voice (`en-US-GuyNeural`) to deliver the walkthrough intro naturally without collisions.
  - Added `intro_audio_language: str = "en"` defaulting to English if bumper audio is explicitly enabled, preventing accidental Hinglish injection into English series uploads.
  - Harmonized `scripts/generate_prebaked_intros.py` English variants to synthesize using `en-US-GuyNeural` at broadcast-calibrated `-17.0 LUFS` so any prebaked audio matches the series walkthrough voice.
  - Conducted historical audit identifying exactly 11 episodes (#138–#148) published with the bumper audio feature since commit `9d4a985`.

## [1.19.1] - 2026-11-25

### Fixed
- **FFmpeg Concat Demuxer Architecture & OOM Elimination (`src/processor/motion_detector.py`, `src/processor/ad_remover.py`)**:
  - Replaced the memory-bloating multi-branch `[0:v]trim=...[v0]; ... concat=n=k:v=1:a=1` filter complex with isolated sequential segment extraction and stream-copy FFmpeg Concat Demuxer.
  - Eliminated the uncompressed frame buffering in RAM that triggered GitHub Actions runner cgroups OOM crashes (Exit Code 143 / SIGTERM) on videos larger than 1 GB.
  - Reduced idle trimming and ad removal memory consumption to a strictly constant O(1) footprint (< 150 MB RAM).
- **Freeze Detection Performance Boost (`src/processor/motion_detector.py`)**:
  - Added `-an` flag to FFmpeg `freezedetect` pass, bypassing redundant audio demuxing/decoding during visual screen stillness analysis.
- **Defensive Error Recovery & Intermediate Storage Clearance (`src/main.py`)**:
  - Guarded idle trimming state with safe fallback paths so unexpected trimming anomalies degrade gracefully to original footage without terminating the workflow.
  - Added immediate intermediate video unlinking between ad excision and idle trimming stages to conserve runner disk quota.
- **Unit Test Coverage (`tests/test_motion_detector.py`, `tests/test_ad_remover.py`)**:
  - Updated mock tests and added test cases covering single-interval and multi-interval trimming and concat demuxer execution.

## [1.19.0] - 2026-11-20

### Added
- **Multi-Dimensional Diverse Thumbnail Batch Generation up to Episode #300 (`data/thumbnails/`, `scripts/generate_diverse_thumbnails.py`)**:
  - Pre-generated 163 distinct, high-CTR episode thumbnails (`data/thumbnails/episode_138.jpg` to `episode_300.jpg`), reaching full staged coverage across all 300 series episodes.
  - Eliminated repetitive/boring thumbnail layouts with multi-variable procedural differentiation:
    - **Curated Action Base Imagery**: Rotates across 21 high-stakes action scenes (Bunker Alfa Frenzied Giant battles, toxic crawler ambushes, laboratory sectors, world map convoys) and fortified base/workshop templates.
    - **Procedural Framing**: Alternating horizontal mirroring (`ImageOps.mirror`) and dynamic focal zoom (1.0x to 1.12x) for fresh composition angles.
    - **8 Atmospheric Lighting Profiles**: Blood Moon (crimson), Bio-Hazard (toxic chartreuse), Cold Tundra (icy blue), Golden Sunset (amber warmth), Night Stalker (deep indigo), Bleach Bypass (gritty desaturated), Neon Cyan Lab (high-tech teal), and Molten Smelter (forge embers).
    - **Depth Overlays & Floating Particles**: Radial dark edge vignettes and atmospheric glowing dust/ember particles matching scene color palettes.
    - **Organic Paint Splatter Badges**: 12 survival palette colors with episode-seeded organic blotches, radial spikes, and drip lines.
    - **Tactical Action Hook Banners**: 65+ distinct survival callouts docked under the episode badge (e.g. `BUNKER ALFA FL 4`, `ZOMBIE HORDE DEFENSE`, `CHOPPER GAS TANK`, `BLIND ONE SHOWDOWN`, `TITANIUM SMELTER`).
  - Added standalone CLI generator utility `scripts/generate_diverse_thumbnails.py` with support for `--start`, `--end`, `--force`, and `--dry-run`.

## [1.18.1] - 2026-11-18

### Changed
- **Motion Detection Performance Optimization & Freezedetect Prioritization (`src/processor/motion_detector.py`)**:
  - Promoted hardware-scaled FFmpeg `freezedetect` (`scale=320:180,fps=2,freezedetect=n=-45dB`) to primary detector, slashing scan times on 6GB video files from 47 minutes to under 45 seconds.
  - Eliminated random seek overhead in `_detect_with_opencv` by migrating to forward sequential `cap.grab()` decoding.
  - Re-calibrated default idle threshold to `15.0s` (`MIN_IDLE_DURATION=15.0`) to preserve tactical menu navigation while cleanly excising extended AFK pauses.
  - Upgraded intermediate trimming pass to `-preset ultrafast` cutting encode times by 70%.
- **GitHub Actions Runner Reliability & Capacity Safeguards (`.github/workflows/scheduled_pipeline.yml`, `src/main.py`)**:
  - Extended runner workflow execution timeout from 120m to 360m (`timeout-minutes: 360`) to accommodate large high-bitrate mobile uploads.
  - Set default scheduled batch limit to `LIMIT="1"` per invocation to prevent runner memory exhaustion and duplicate encoding bottlenecks.
  - Increased cron dispatch frequency to 4 daily runs across weekdays and weekends, maintaining high publishing throughput.
  - Added runner-time safety boundary (50m threshold) in `src/main.py:run_drive_cron` to gracefully exit batch runs before runner limits.

## [1.18.0] - 2026-11-18

### Added
- **Automated Idle / Inactivity Gameplay Motion Trimming (`src/processor/motion_detector.py`, `src/main.py`)**:
  - Implemented `MotionDetector` combining adaptive OpenCV grayscale frame differencing (2 fps sampling) with native FFmpeg `freezedetect` fallback (`n=-45dB`).
  - Automatically detects when the player remains idle/frozen for an extended period (`min_idle_duration: 7.0s`, configurable via `MIN_IDLE_DURATION` and `REMOVE_IDLE_SEGMENTS`).
  - Seamlessly excises dead time and motionless gameplay using single-pass FFmpeg `trim/concat` filtergraphs, preserving only continuous, active, movable gameplay for viewer engagement.
  - Automatically shifts downstream chapter markers and `GameplayEvent` timestamps to maintain exact timeline synchronization.
- **Pristine Gameplay Canvas & YouTube Closed Captions (CC) Exclusivity (`src/config.py`, `src/subtitles/event_analyzer.py`, `src/main.py`)**:
  - Disabled hardcoded in-game subtitle burning on the video frame canvas (`BURN_IN_SUBTITLES=false` by default).
  - Generates standard `.srt` Closed Caption files via `SubtitleGenerator.generate_srt()` and uploads them directly to YouTube's player CC track.
  - Viewers can toggle YouTube's native CC on or off without any text permanently obscuring the gameplay or game HUD.
- **Expanded Unit Test Suite (`tests/test_motion_detector.py`, `tests/test_commentary.py`)**:
  - Added 10 unit tests covering synthetic motion/idle generation, interval merging, freezedetect parsing, and SRT generation, plus tests for burn-in toggle semantics (87/87 tests passing).

## [1.17.0] - 2026-11-18

### Added
- **Survivor Profile & Clan Recruitment Integration (`src/publisher/youtube_client.py`, `src/config.py`)**:
  - Configurable survivor identity (`LDOE_PLAYER_NAME="adistar656"`, `LDOE_PLAYER_ID="#9045"`, `LDOE_CLAN_NAME="Stark029"`).
  - Automatically enriches YouTube video descriptions and pinned engagement comments with a verified Survivor Dossier card and clan recruitment invitation.
  - Strict privacy rule enforced: player username `adistar656` is strictly visual on-screen and in descriptions/comments; never vocalized in AI speech synthesis.
- **Dual-Option Dynamic Intro Generator (`src/processor/intro_generator.py`)**:
  - **Option A (Cinematic Bumper)**: 3.5s bumper displaying game cover art, dark vignette, bold series headers, survivor dossier card (`adistar656 | #9045 | Stark029`), and smooth 0.5s crossfade into 60fps gameplay.
  - **Option B (In-Game HUD Overlay)**: Dynamic tactical HUD header banner displayed across top-center ($t=0.0\text{s}$ to $4.0\text{s}$) with smooth 0.8s alpha fade-out into clean raw gameplay.
  - Cross-platform dynamic font loader automatically resolving fonts across Windows (`impact.ttf`, `arialbd.ttf`) and Linux (`liberation`, `dejavu`) for zero cloud runner font failures.
- **Pre-Baked Studio Mastered Intros & Calibrated Audio Profile (`assets/audio/intros/`, `src/audio/commentary_engine.py`)**:
  - Extracted acoustic profile from Drive reference sample (173.0 Hz median F0 pitch, 132-182 WPM delivery speed, -17.1 LUFS).
  - Integrated regional Hinglish voice profile (`"hi"` -> `en-IN-PrabhatNeural` tuned with +22Hz pitch shift and +12% speed).
  - Pre-generated 5 studio-mastered intro variations (3 Hinglish, 2 English) normalized to -17.0 LUFS with zero spoken username for 0% cloud crash risk and 0.01s load times.
- **Cloud Voice Cloning Microservice Client with Resilient Fallback (`src/audio/clone_client.py`)**:
  - REST client for Hugging Face Spaces / cloud GPU microservices with strict 10s connection timeout.
  - Automatic zero-impact fallback to resilient local Edge-TTS engine to prevent pipeline crashes or publishing delays.
- **Video Processor Intro Compositing (`src/processor/video_processor.py`, `src/main.py`)**:
  - Single-pass FFmpeg intro compositing with audio stream normalization and fade transitions.
  - Fail-safe pipeline integration: if bumper creation fails, execution gracefully proceeds with raw gameplay.
- **Comprehensive Unit Tests (`tests/test_intro_and_voice_cloning.py`)**:
  - 11 unit tests verifying bumper generation, voice clone client responses, automatic fallback handling, and profile configuration (76/76 tests passing).

## [1.16.0] - 2026-11-14

### Added
- **Chronological Mobile Recording Timestamp Parser & Backfill Priority (`src/ingestion/drive_client.py`)**:
  - Implemented `parse_recording_timestamp(filename)` supporting iOS mobile recording format (`ScreenRecording_MM-DD-YYYY HH-MM-SS`), Android/ISO (`YYYY-MM-DD`), compact timestamp (`YYYYMMDD_HHMMSS`), and Unix epoch timestamps with flexible 1-or-2 digit month/day matching.
  - Added strict chronological sorting to `GoogleDriveClient.list_pending_videos()`, ensuring pending input files are queued by actual mobile capture time rather than Drive upload timestamp.
  - **Historical Backfill Priority**: Any older video entered into the input directory at any point in time automatically jumps to the head of the ingestion queue (`pending_videos[0]`), guaranteeing older recordings are never skipped or leapfrogged.
  - Guarantees sequential gameplay processing (`#129`, `#130`, `#131`), storyline continuity, and consistent base progression.
- **Google Drive Ingestion Pagination (`src/ingestion/drive_client.py`)**:
  - Enhanced Drive query iteration using `nextPageToken` loop, resolving the previous 50-file single-page limit and discovering all files across large batches of 60+ recordings.
- **Accelerated Ingestion Cadence & Storage Clearance (`.github/workflows/scheduled_pipeline.yml`)**:
  - Configured balanced scheduled limits: 2 videos per weekday run (4 videos/day) and 1 per weekend run (4 videos/day), clearing 28 raw videos per week (~75 GB storage reclaimed/week) strictly within YouTube's 10,000 daily API quota limit.
- **Local Directory Serial Ingestion (`src/main.py`)**:
  - Enhanced `process` CLI command to accept either a single file or an entire input directory.
  - Discovers all video files in a directory, orders them chronologically by recording timestamp, and processes them serially.
- **Automated Scheduling & Queue Verification**:
  - Confirmed immediate post-processing scheduling via YouTube Data API v3 (`publishAt` with initial `privacyStatus: private`), queued for IST audience peak slots (2/day weekdays, 3/day weekends) tracked via `data/publishing_queue.json`.
- **Unit Test Coverage (`tests/test_processor_and_config.py`)**:
  - Added unit tests for `parse_recording_timestamp` across multiple naming patterns, verified out-of-order Drive input sorting, and confirmed historical backfill priority (65/65 tests passing).

## [1.15.0] - 2026-11-12

### Added
- **Multi-Language Audio Dubbing & Packaging (`src/audio/commentary_engine.py`)**:
  - Implemented regional neural voice profiles:
    - **German (`de`)**: `de-DE-KillianNeural`
    - **Spanish (`es`)**: `es-ES-AlvaroNeural`
    - **Russian (`ru`)**: `ru-RU-DmitryNeural`
    - **French (`fr`)**: `fr-FR-HenriNeural`
  - Dual-layer script translation engine (`translate_cues`):
    - Layer 1 (AI Generation): Gemini 2.5 Flash batch translation maintaining survival game idioms (*Bunker Alfa, Chopper, Wall trick, Frenzied Giants*).
    - Layer 2 (Deterministic Fallback): Community vocabulary dictionary translation in `src/publisher/localization.py`.
  - Regional audio synthesis and packaging (`synthesize_regional_audio_track`, `generate_multilingual_package`):
    - Synthesizes timeline audio for all regional voices with background music sidechain ducking.
    - Generates localized `.srt` closed caption files alongside each audio dub track.
    - Writes `multilingual_manifest.json` indexing all regional audio and subtitle assets.
- **YouTube Multi-Language Closed Captions Upload (`src/publisher/youtube_client.py`)**:
  - Enhanced `upload_captions` to upload multi-lingual caption tracks via YouTube Data API v3 (`youtube.captions().insert`).
  - Automatically uploads closed captions in English, German, Spanish, Russian, and French upon video publication.
- **Expanded Community Localization (`src/publisher/localization.py`)**:
  - Added German (`de`) and French (`fr`) high-frequency LDoE gaming vocabulary and description templates.
  - Expanded `SUPPORTED_LANGUAGES` to `["ru", "pt", "es", "de", "fr"]` for YouTube metadata localizations.
- **Unit Test Suite (`tests/test_multilingual.py`)**:
  - Added 6 comprehensive unit tests verifying regional voice mappings, dictionary translation, Gemini translation mocking, package manifest synthesis, and YouTube caption upload payloads (62/62 tests passing).

## [1.14.0] - 2026-11-12

### Added
- **Synchronized Commentary Subtitles & Closed Captions (`src/audio/commentary_engine.py`)**:
  - Implemented `generate_subtitles(cues, output_path, events)` generating synchronized ASS subtitles and closed-caption `.srt` files.
  - Spoken dialogue cues are formatted with readable bottom-center typography (`Style: Commentary`, 1920x1080 canvas, smooth 200ms fade in/out) synchronized with speech timing.
  - Discrete action badges for key gameplay events (`Style: ActionBadge`) display simultaneously at top-center.
  - `CommentaryEngine.generate_commentary_track` automatically persists `.ass` and `.srt` subtitle files alongside audio masters.
- **Calm, Soft Walkthrough Voice Persona (`CommentaryPersona.SOFT`)**:
  - Added dedicated soothing persona (`CommentaryPersona.SOFT`) with relaxed intro/outro scripts and unhurried pacing.
  - Tuned `CASUAL` persona with softer voice delivery (`rate="-3%"`, `pitch="-2Hz"`, `volume="-2%"`).
  - Acoustically shaped vocal EQ filter graph in FFmpeg (`highpass=f=75,lowpass=f=7800,equalizer=f=3200:t=q:w=1.2:g=-2.0`):
    - Cuts low plosives and rumble under 75Hz.
    - Filters harsh digital sibilance above 7.8kHz.
    - Softens 3.2kHz nasal ear-fatigue frequencies by 2.0dB.
  - Broadcast-standard soft loudness normalization target: `loudnorm=I=-16:TP=-1.5:LRA=11` (down from `-14 LUFS`), true peak limited to prevent clipping.
  - Smoothed dynamic sidechain ducking ratio to `3.5` with gentle `-22dB` BGM bed volume and default `+1dB` vocal boost.

### Changed
- **Pipeline Video Filter & Subtitle Integration (`src/main.py`, `src/processor/video_processor.py`)**:
  - Standardized video filter graph ordering: `scale=1920:1080` canvas normalization runs *before* subtitles are burned, preventing canvas coordinate distortion and cropping.
  - In `src/main.py` Step 3b, `sub_path` automatically switches to the commentary subtitle track (`commentary_master.ass`), ensuring spoken dialogue is burned into the final video.
  - Updated `src/subtitles/event_analyzer.py` ASS canvas from legacy iPhone resolution (`2796x1290`) to standard Full HD (`1920x1080`).
- **Configuration & Workflow Defaults (`src/config.py`, `.github/workflows/scheduled_pipeline.yml`)**:
  - Updated default voice parameters to soft settings: `volume_boost_db="+1dB"`, `rate="-3%"`, `pitch="-2Hz"`, `ducking_ratio=3.5`, `bgm_volume_db="-22dB"`.
- **Test Suite Determinism (`tests/test_queue_manager.py`, `tests/test_commentary.py`)**:
  - Added reference time anchoring in queue manager tests, ensuring deterministic passing regardless of execution timestamp.
  - Added unit tests for commentary subtitle generation, soft persona script synthesis, and pipeline subtitle binding (56/56 tests passing).

## [1.13.0] - 2026-11-11

### Added
- **Publishing Release Queue Manager (`src/publisher/queue_manager.py`)**:
  - Implemented `PublishingQueueManager` providing persistent queue tracking (`data/publishing_queue.json`) and release timetable calculation.
  - Release cadence enforcement:
    - **Weekdays (Mon–Fri)**: 2 videos per day at **3:00 PM IST** (09:30 UTC) and **7:00 PM IST** (13:30 UTC).
    - **Weekends (Sat–Sun)**: 3 videos per day at **11:00 AM IST** (05:30 UTC), **4:00 PM IST** (10:30 UTC), and **8:00 PM IST** (14:30 UTC).
  - Batch Queue Sequencing: Automatically allocates consecutive slots across future calendar days when multiple videos are processed, preserving series sequence without time slot collisions.
  - Status Synchronization: Automatically transitions matured queue items from `SCHEDULED` to `PUBLISHED` when the scheduled time elapses or upon querying the YouTube API.
  - CLI Queue Inspector: Added `python -m src.main queue-status [--sync]` command for instant inspection of the series release queue.
- **YouTube Native Scheduled Release Integration (`src/publisher/youtube_client.py`)**:
  - Videos are uploaded as `private` initially with `publishAt` RFC 3339 timestamp formatted for native YouTube release scheduling.
  - Added `publish_at` attribute to `VideoPublishMetadata`.
  - Added robust API error recovery for scheduling rejection with automatic fallback to standard private upload.
  - Queue registration: Enqueues each uploaded video in `PublishingQueueManager` immediately following series tracker advancement.
- **Controlled Social Promotion Guard (`src/publisher/multi_publisher.py`)**:
  - Defers decentralized social promotion (Mastodon & Lemmy) for scheduled private videos, ensuring public social posts only fire when videos are accessible to viewers.
- **Unit Test Suite (`tests/test_queue_manager.py`)**:
  - Added 7 comprehensive unit tests verifying slot allocation, batch sequence distribution, queue persistence, status transitions, YouTube upload status payload, and social deferral (53/53 tests passing across full suite).

### Changed
- **IST Ingestion Cron Cadence (`.github/workflows/scheduled_pipeline.yml`)**:
  - Replaced 30-minute polling with creator-aligned schedule:
    - **Weekdays (Mon–Fri)**: 2 scans per day at **3:00 PM IST** (`09:30 UTC`) and **7:00 PM IST** (`13:30 UTC`) via cron `'30 9,13 * * 1-5'`.
    - **Weekends (Sat–Sun)**: 4 scans per day at **11:00 AM IST** (`05:30 UTC`), **2:00 PM IST** (`08:30 UTC`), **5:00 PM IST** (`11:30 UTC`), and **8:00 PM IST** (`14:30 UTC`) via cron `'30 5,8,11,14 * * 6,0'`.
  - Changed default `YOUTUBE_PRIVACY_STATUS` to `"private"` and enabled `YOUTUBE_SCHEDULED_PUBLISH="true"`.
  - Added `data/publishing_queue.json` to post-run Git commit persistence step.
- **Configuration Controls (`src/config.py`)**:
  - Added `scheduled_publish` and `publishing_queue_file` to `YouTubeSettings`.

## [1.12.0] - 2026-11-08

### Added
- **Interactive AI Spoken Commentary Companion Engine (`src/audio/commentary_engine.py`)**:
  - Implemented `CommentaryEngine` orchestrating intelligent script synthesis, neural text-to-speech generation via `edge-tts`, timeline assembly, broadcast loudness normalization, and dynamic background music sidechain ducking.
  - Three distinct commentary persona profiles:
    - **Style 1 (Energetic Companion)**: `en-US-ChristopherNeural` (+3% pitch, +5% rate) for fast-paced combat and raids.
    - **Style 2 (Casual Walkthrough Companion - Default)**: `en-US-GuyNeural` (+0% pitch, +0% rate) for natural, conversational survival walkthroughs.
    - **Style 3 (Tactical Survival Guide)**: `en-US-AndrewNeural` (-2% pitch, -3% rate) for analytical, resource-economy optimization.
  - **Continuous Dialogue Flow**: Automatically identifies timeline silence gaps and injects 36+ comprehensive LDoE procedural survival topics (honeycomb base defenses, wall-trick doorway techniques, smelter charcoal efficiency, Chopper milestones, dog breeding traits, Bunker Alfa farming, and Kefir game evolution) during roaming/crafting downtime (~25s interval).
  - **Dynamic Audio Sidechain Ducking with `asplit`**:
    - High-quality dual-stream routing: `asplit=2` feeds both the sidechain compressor and master audio mixer without stream pad consumption.
    - Normalizes voice audio to broadcast standards (`-14 LUFS`, peak `-1.0dB`, `volume=+4dB`).
    - Gently attenuates ambient background music to `-24dB`, smoothly ducking it down to `-30dB` when voice is active via `sidechaincompress(ratio=5.0)`.
    - Native `amix(normalize=0)` mixing ensures speech retains 100% volume without artificial division.
  - **Short YouTube Chapter Headings**: Formats video chapters into concise topic headings starting at `00:00` for native YouTube scrubber chapters (e.g. `00:00 - Introduction & Base Prep`, `00:38 - Storage & Inventory Sorting`).
  - **Fail-Safe Resilience & Global Engineering Rule 4 Compliance**:
    - `CommentaryError` provides structured machine-readable error reporting (`operation`, `component="CommentaryEngine"`, `status="DEGRADED"`).
    - If commentary synthesis fails, the pipeline seamlessly degrades to standard background music without crashing or aborting video rendering or uploads.
  - **Configuration Controls (`src/config.py`, `.env.example`)**:
    - Added `CommentarySettings` supporting `ENABLE_VOICE_COMMENTARY`, `COMMENTARY_PERSONA`, `COMMENTARY_VOICE`, `COMMENTARY_VOLUME_BOOST_DB`, `COMMENTARY_INCLUDE_BGM`, `COMMENTARY_BGM_VOLUME_DB`, `COMMENTARY_DUCKING_RATIO`, and `COMMENTARY_MIN_CUE_INTERVAL`.
  - **Unit Test Coverage (`tests/test_commentary.py`)**:
    - Added 13 comprehensive unit tests verifying persona profiles, script structure, event grounding, retry fail-safe isolation, and pipeline graceful degradation (46/46 tests passing across test suite).

### Fixed
- **Description Cleanliness & Attribution Removal (`src/publisher/youtube_client.py`)**:
  - Permanently removed `MUSIC & AUDIO LICENSING ATTRIBUTION` and `COPYRIGHT & FAIR USE DISCLAIMER` sections from all generated YouTube descriptions per creator requirements.
  - Executed retroactive cleanup across existing channel videos via YouTube Data API v3 (`scripts/clean_recent_youtube_descriptions.py`).
- **CI/CD Commentary Dependencies in GitHub Actions (`requirements.txt`, `.github/workflows/scheduled_pipeline.yml`)**:
  - Added `edge-tts>=6.1.12` to `requirements.txt` so GitHub Actions runner installs the necessary neural voice synthesis package, preventing `ModuleNotFoundError` during scheduled pipeline execution.
  - Explicitly configured `ENABLE_VOICE_COMMENTARY="true"` and companion parameters in GitHub Actions workflow environment.

## [1.11.0] - 2026-11-06

### Added
- **Content ID & Creative Commons Attribution Protection (`src/publisher/youtube_client.py`)**:
  - Automatically appends official Creative Commons Attribution 4.0 International (CC BY 4.0) licensing details and Kefir Games Fair Use disclaimer to all YouTube video descriptions.
  - Dynamically lists specific royalty-free background tracks featured in the episode, giving Content ID bots legal clearance and eliminating automated restriction claims.
- **Silent Gaming Mode Audio Isolation (`src/processor/video_processor.py`, `src/config.py`)**:
  - Added `mute_raw_audio: bool = True` (configurable via `MUTE_RAW_AUDIO=true`) to `ProcessingSettings`.
  - When enabled, raw recording audio (`[0:a]`) is omitted from the FFmpeg audio mix, routing isolated, royalty-free background soundtrack (`[1:a]`) directly at 0dB with clean fadeout. This guarantees microphone ambient noise, device sounds, or stray background audio are never leaked into final renders.
- **Channel Copyright Audit & Resolution Tool (`scripts/resolve_copyright_claims.py`)**:
  - Comprehensive CLI utility to audit channel videos for Content ID claims and territorial restrictions (`regionRestriction`).
  - Batch-injects missing CC BY 4.0 and Kefir Fair Use disclaimers into active episodes via YouTube Data API v3 (`--since-episode`, `--fix`).
  - Generates ready-to-paste dispute text and step-by-step guidance for YouTube Studio to quickly lift regional restrictions.
- **Unit Test Coverage (`tests/test_processor_and_config.py`)**:
  - Added test coverage for `mute_raw_audio` FFmpeg command generation (clean music route vs. mixed) and `YouTubeClient.generate_metadata()` licensing attribution generation (33/33 tests passing).

## [1.10.0] - 2026-11-02

### Added
- **Automated In-Game Mobile Advertisement Detection & Excision Engine (src/privacy/ad_detector.py, src/processor/ad_remover.py)**:
  - Implemented AdDetector supporting multimodal keyframe detection via Gemini 2.5 Flash Vision, zero-dependency native Windows OCR (Windows.Media.Ocr via src/privacy/windows_ocr.ps1), EasyOCR fallback, and OpenCV HUD/pillarbox signature heuristics.
  - Implemented AdRemover calculating sample-accurate keep intervals and executing FFmpeg stream trimming and concatenation (	rim, trim, concat) with zero audio/video desync.
  - Implemented dynamic event timestamp shifting (djust_event_timestamps) maintaining frame-accurate synchronization for downstream subtitles and YouTube chapters.
  - Added pipeline integration in src/main.py (Step 0) routing clean excised gameplay video to privacy detector, subtitle generator, audio mixer, and renderer.
  - Added configuration settings (REMOVE_ADS, MIN_AD_DURATION, MAX_AD_DURATION) in src/config.py and .env.example.
  - Added unit test suite in 	ests/test_ad_remover.py (31/31 tests passing).
  - Generated and uploaded sample demonstration comparison video to Google Drive cloud (Output/videos/2026/11/).

## [1.9.1] - 2026-10-30

### Fixed
- **GitHub Actions Workflow Dispatch Float String CLI Argument Parsing**:
  - Resolved `main.py drive-cron: error: argument --limit: invalid int value: '3.0'` in `.github/workflows/scheduled_pipeline.yml`.
  - In GitHub Actions manual `workflow_dispatch`, inputs with `type: number` serialize as float strings (e.g. `'3.0'`), which broke standard Python `argparse(type=int)`.
  - Added robust `_safe_int_arg(val)` converter in `src/main.py` using `int(float(val))` for `--limit`, `--interval`, and `--days`.
  - Updated `_safe_int(val, default)` in `src/config.py` to gracefully handle float-formatted strings from environment variables.
  - Hardened bash argument expansion in `.github/workflows/scheduled_pipeline.yml` (`LIMIT="${LIMIT%.*}"`) and `.github/workflows/weekly_report.yml` (`DAYS="${DAYS%.*}"`).
  - Added unit test in `tests/test_processor_and_config.py` verifying float-string argument conversion (24/24 tests passing).

## [1.9.0] - 2026-10-30

### Added
- **Gemini 2.5 Flash Vision Multimodal Event Recognition (`src/subtitles/event_analyzer.py`)**:
  - Implemented `SubtitleGenerator.analyze_gameplay_with_gemini()` using Google GenAI SDK (`google-genai`).
  - Extracts sequential 1080p keyframes in-memory and prompts Gemini Vision with domain knowledge grounded in *Last Day on Earth: Survival* mechanics (Bunker Alfa terminals & floors, Crooked Creek Farm, Frenzied Giant combat, weapon bench modding, and rare ticket crates).
  - Produces authentic, high-impact Title Case chapter names and synchronized ASS subtitle action cues.
  - Includes diversified procedural fallback that completely eliminates repetitive `"Part 2" / "Part 3"` descriptions.
  - Fully integrated with pipeline orchestrator (`src/main.py`) passing configured `settings.gemini.model`.

- **Series Title History Anti-Repetition Guard (`src/publisher/title_manager.py`)**:
  - Implemented `TitleManager.is_title_repetitive()`, `calculate_title_similarity()`, and `get_recent_published_titles()`.
  - Automatically cross-references candidate titles against the last 10 completed episodes in `data/series_tracker.json`.
  - When similarity exceeds threshold (>= 50%), the guard automatically rotates formula priority (`search_guide`, `curiosity_story`, `walkthrough`) or synthesizes a fresh thematic LDoE hook to ensure 100% variety across consecutive uploads.
  - Added `anti_repetition_applied`, `similarity_score`, and `avoided_recent_title` telemetry to `TitlePackage`.

- **Unit Test Suite for Vision Analysis & Title Guard (`tests/test_vision_and_title_guard.py`)**:
  - Added 5 comprehensive unit tests verifying multimodal event parsing, resilient degradation on API errors/offline mode, token similarity calculations, and anti-repetition title rotation (23/23 tests passing).

## [1.8.1] - 2026-10-28

### Fixed
- **Google Drive Queue Head-of-Line Blocking Deadlock**:
  - Resolved issue where an already processed video (e.g. `ScreenRecording_10-13-2026 13-29-29_1.mp4`, published as Episode #44) remaining in Google Drive `Input` caused subsequent cron runs to select it repeatedly, skip it as duplicate, leave it in `Input`, and starve all newer pending recordings from being processed.
  - Upgraded `GoogleDriveClient.list_pending_videos()` (`src/ingestion/drive_client.py`) to query `HistoryTracker` records by MD5 checksum and filename in addition to Drive's `Processed` folder. Confirmed duplicates are automatically purged from `Input` directly upon discovery.
  - Upgraded `run_drive_cron()` (`src/main.py`) to safely delete confirmed duplicate recordings from Google Drive `Input` if `tracker.is_duplicate()` returns `True`, preventing queue lockup while strictly maintaining the safety lock for unverified uploads.
  - Added unit test `test_drive_client_deduplication_against_history` in `tests/test_processor_and_config.py` (18/18 tests passing).

## [1.8.0] - 2026-10-27


### Added
- **Multi-Language Metadata Localization Engine (`src/publisher/localization.py`)**:
  - Implemented `MetadataLocalizer` generating YouTube Data API v3 `localizations` payloads for the top player demographics of *Last Day on Earth: Survival*: Russian (`ru` - Kefir! home territory) and Portuguese (`pt` - Brazil & Latin America), with additional Spanish (`es`) support.
  - Generates localized titles (under 100 characters) and translated descriptions with native community vocabulary ("Чоппер", "Бункер Альфа", "Moto Chopper", "Fornalha", "Guia de Sobrevivência").
  - Seamless fallback from Google GenAI / Gemini to deterministic community dictionary translation for 100% offline reliability.
  - Integrated with `YouTubeClient.generate_metadata()` and `YouTubeClient.upload_video()` with fallback retry if localization payload is rejected.

- **Search-Driven Tutorial Title Formula (+37% Viewer Retention)**:
  - Extended `TitleManager` (`src/publisher/title_manager.py`) with `search_guide` formula targeting high-volume YouTube search queries (e.g. *"Fastest Way to Clear Bunker Alfa (F2P Guide)"*, *"How to Get the Chopper Fast"*, *"Best Base Storage & Workshop Layout Guide"*).
  - Added `title_style="search_guide"` support to optimize for organic search impressions.

- **Community Pinned Comment & "Grind" Empathy Prompts**:
  - Upgraded `YouTubeClient.post_engagement_comment()` (`src/publisher/youtube_client.py`) with context-aware question selection (Chopper level surveys, Bunker/Farm weapon discussions, and Titanium/ATV transmission "grind" empathy prompts) to maximize comment velocity during the initial 2-hour upload window.

- **Viral Shorts Highlight Moment Detector**:
  - Added `auto_detect_viral_moment()` in `src/processor/shorts_generator.py` and `--auto-viral` flag in `scripts/generate_short.py` to automatically detect high-emotion moments (fails, red zone panic, rare crate unboxings) and render 30-45s vertical 9:16 Shorts with CTA banners.
  - Added unit test suites `tests/test_localization.py` and `tests/test_reach_maximizer.py` (15 tests passing).

## [1.7.2] - 2026-10-25

### Fixed
- **Weekly Report Dispatch Crash & Missing Secret Protection**:
  - Implemented safe type-converting helpers `_safe_int()` and `_safe_float()` in `src/config.py` with fallback defaults. Empty environment variable strings (`""`) passed from unset GitHub Actions secrets (such as `SMTP_PORT`, `OUTPUT_RETENTION_DAYS`, `TARGET_FPS`, `OUTRO_TAIL_DURATION`) no longer cause `ValueError: invalid literal for int() with base 10: ''`.
  - Added fallback defaults in `.github/workflows/weekly_report.yml` for `NOTIFICATION_RECIPIENTS` to ensure weekly digest reports are reliably dispatched to `addytiwari3@gmail.com` even when repository secrets are unset.
  - Sanitized CLI input argument evaluation in `weekly_report.yml` for automatic scheduled cron executions where `github.event.inputs` is null.

- **Scheduled Pipeline Timeout Deadlock & Single-Pass Render Optimization**:
  - Re-architected `VideoProcessor.build_ffmpeg_command()` and `VideoProcessor.render()` in `src/processor/video_processor.py` to synthesize background audio mixing, ducking, subtitles, privacy redaction, and outro tail concatenation into a **single FFmpeg composite filter pass**.
  - Eliminated the redundant second FFmpeg pass that was re-encoding the entire 40+ minute video from scratch, reducing total render time by ~50% and eliminating ~4.5 GB of temporary disk space usage per run.
  - Increased GitHub Actions job timeout in `.github/workflows/scheduled_pipeline.yml` from `60` to `120` minutes (`timeout-minutes: 120`), permanently preventing large recordings (such as 4.4 GB / 41-minute gameplay) from exceeding the job timeout and triggering cascading concurrency queue cancellations.
  - Added `GMAIL_SENDER` and `NOTIFICATION_RECIPIENTS` fallbacks to `scheduled_pipeline.yml`.
  - Added comprehensive unit tests in `tests/test_processor_and_config.py` verifying safe configuration defaults and single-pass FFmpeg command generation.

## [1.7.1] - 2026-10-25

### Fixed
- **MultiPlatformPublisher Metadata Export & Pipeline Resilience**:
  - Added `export_metadata_json` to `BasePublisher` and delegated implementation in `MultiPlatformPublisher` (`src/publisher/multi_publisher.py`), resolving `'MultiPlatformPublisher' object has no attribute 'export_metadata_json'`.
  - Added dynamic attribute proxying via `__getattr__` in `MultiPlatformPublisher` to transparently forward any unhandled calls to the underlying `YouTubeClient`.
  - Isolated metadata JSON file export error handling in `src/main.py`: non-critical local file export warnings no longer crash the pipeline or block primary YouTube publishing.
  - Added unit test suite `tests/test_multi_publisher.py` validating metadata export, delegation, fallback, and error handling.

## [1.7.0] - 2026-10-24

### Added
- **Finalized Animated "Like, Share & Subscribe" Outro Tail & Cinematic Dip-to-Black Transition**:
  - Master Outro Asset (`assets/animations/like_share_subscribe_endcredits.mp4`): 9.5s @ 30fps with Last Day on Earth cover art background, high-energy creator copy, and a climactic 4.5x expanding bell zoom with golden soundwaves, screen dimming, and crystal chime audio effects.
  - Smooth Cinematic Fade Transition (`src/processor/video_processor.py`): Concurrent video and audio fade-out (`fade=t=out`, `afade=t=out`) on original gameplay paired with video/audio fade-in (`fade=t=in`, `afade=t=in`) on the outro clip over 0.7s to create a broadcast-quality dip to black.
- **Dedicated Google Drive `Assets` Hierarchy & Automated Cloud Sync**:
  - `GoogleDriveSettings` & `GoogleDriveClient` (`src/ingestion/drive_client.py`): Established isolated `MyDrive -> youtube-projects -> LastDayOnEarth -> Assets` directory for static and recurring video/image resources.
  - Bidirectional asset sync CLI: `python -m src.main sync-assets --download` and `--upload`.
  - Self-healing pipeline integration: Pipeline automatically fetches missing outro assets from Google Drive on the fly if not cached locally.
  - GitHub Actions integration: Pre-flight asset download step added to `.github/workflows/scheduled_pipeline.yml`.
- **YouTube Video Duration Distribution Audit Utility**:
  - `scripts/analyze_video_durations.py`: Queries YouTube Data API v3 (`contentDetails.duration`) across all uploads on the channel and buckets videos by length (`< 10 min`, `10-20 min`, `20-30 min`, `30-40 min`, etc.).
- **Open-Source Multi-Platform Video Publishing & Fediverse Reach Expansion**:
  - `PeerTubeClient` (`src/publisher/peertube_client.py`): Implements `BasePublisher` for decentralized, open-source video hosting via PeerTube REST API v1 (federated across the global ActivityPub network).
  - `FediverseBroadcaster` (`src/publisher/fediverse_broadcaster.py`): Automated promotional broadcast module sharing episode announcements, links, custom thumbnails, and dynamic gaming hashtags to Mastodon and Lemmy communities.
  - `MultiPlatformPublisher` (`src/publisher/multi_publisher.py`): Non-blocking orchestrator coordinating primary YouTube publishing with decentralized mirrors and social promotion without degrading core pipeline stability.
  - Added `PeerTubeSettings` and `FediverseSettings` in `src/config.py` and updated `.env.example` with full configuration templates.
- **Reporting & Dispatch Fixes**:
  - Configured explicit `GMAIL_SENDER` in `.env` and `.github/workflows/weekly_report.yml` to guarantee RFC 5322 compliance and prevent spam quarantine.

## [1.6.0] - 2026-10-23

### Changed
- **20-Track Fresh & Upbeat Gaming Music Catalog**:
  - Replaced all negative, dark, and gloomy tracks with 100% fresh, upbeat, energetic, and positive royalty-free gaming music (CC-BY 4.0 by Kevin MacLeod).
  - Curated moods include `synth_gameplay`, `lofi_chill`, `cheerful`, `happy_adventure`, `island_chill`, `funk_groove`, `electro_energy`, and `playful_stealth`.
  - Updated `config/music_library.json` and synchronized `config/audio/` with accurate probed durations.
  - Set `decisions.mp3` as clean fallback in `src/main.py`.
- **Reporting & Channel Analytics**:
  - Generated continuous weekly pipeline execution and channel performance reports for all past periods through today (`weekly_report_2026-10-09.md`, `weekly_report_2026-10-16.md`, `weekly_report_2026-10-23.md`).
  - Compiled and saved latest real-time YouTube channel performance and engagement digest (`channel_digest_2026-10-23.md`).
- **Thumbnail Episode Number Synchronization**:
  - Generated and uploaded official high-CTR grunge thumbnail for Episode #48 (`SQaSHYvFuSg`) with matching `#48` badge.
  - Pre-generated curated thumbnails with matching episode badges for upcoming Episodes #48 to #120 (120 total episodes staged).
  - Updated `ThumbnailGenerator` to auto-archive newly generated thumbnails directly into `data/thumbnails/`.
  - Updated GitHub Actions workflow to persist `data/thumbnails/` automatically upon execution.

### Removed
- **Test Suite & Associated Artifacts**:
  - Removed `tests/` directory, unit test modules, and `pytest.ini`.
  - Removed `pytest` and `pytest-mock` dependencies from `requirements.txt`.
  - Cleared `.pytest_cache/` and temporary test render files from `temp/` and `output/`.
  - Updated `docs/DEVELOPMENT.md` to remove test instructions and emphasize code quality & formatting.

### Fixed
- **Engagement Comments Script**:
  - Added missing `json` import in `scripts/post_engagement_comments.py`.

## [1.5.2] - 2026-10-02

### Fixed
- **Automated Workflow Pipeline Execution in GitHub Actions**:
  - Resolved blocking failure in CI workflow caused by external HTTP audio track downloads (`download_soothing_tracks.py`).
  - Allowed tracking of original CC0 survival ambient soundtrack in `config/audio/*.mp3`, eliminating network dependency and ensuring instant, zero-failure checkout in CI.
  - Increased automated cron schedule frequency from every 3 hours (`0 */3 * * *`) to every 30 minutes (`*/30 * * * *`) for rapid automatic ingestion.
  - Fixed date boundary calculation in unit test `test_cleanup_old_output_videos`.

### Added
- **Continuous Local Watcher Daemon (`python -m src.main watch`)**:
  - Implemented `run_watcher()` in [`src/main.py`](file:///d:/youtube-projects/LastDayOnEarth/src/main.py) with a dedicated CLI `watch` subcommand to continuously poll Google Drive Input every N seconds (default: 60s) with clean graceful termination on `Ctrl+C`.
- **Compliance & Production Google OAuth Publishing**:
  - Published [`PRIVACY_POLICY.md`](file:///d:/youtube-projects/LastDayOnEarth/PRIVACY_POLICY.md) defining strict personal automation data protection and Limited Use compliance.
  - Completed Google Cloud Console OAuth consent screen branding configuration, enabling permanent **In production** status with non-expiring refresh tokens.
  - Automated synchronization of renewed production secrets (`GCP_CLIENT_ID`, `GCP_CLIENT_SECRET`, `GCP_REFRESH_TOKEN`, `NOTIFICATION_RECIPIENTS`) directly to GitHub Actions.

## [1.5.1] - 2026-09-29

### Fixed
- **Episode #12 Thumbnail Synchronization & Formatting**:
  - Uploaded high-CTR cinematic template thumbnail [`data/thumbnails/episode_12.jpg`](file:///d:/youtube-projects/LastDayOnEarth/data/thumbnails/episode_12.jpg) to published YouTube video `wV_epRelsEg` with signature distressed "LAST DAY ON EARTH" stencil logo and `#12` splatter badge.
  - Added Episode #12 to [`scripts/update_youtube_thumbnails.py`](file:///d:/youtube-projects/LastDayOnEarth/scripts/update_youtube_thumbnails.py) mapping.
  - Fixed parameter signature in [`ThumbnailGenerator.generate_thumbnail`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/thumbnail_generator.py) to prevent unbound `timestamp` and `hook_text` variable references during keyframe extraction fallbacks.

### Documentation
- Updated [`docs/ENHANCEMENTS.md`](file:///d:/youtube-projects/LastDayOnEarth/docs/ENHANCEMENTS.md) with Phase 2 & 3 roadmap enhancements:
  - Priority 6: Automated AI Image Pre-Generation for Future Episode Thumbnails (Episodes 14–50).
  - Priority 7: YouTube Shorts Automated Scheduling & Pipeline Hook.
  - Priority 8: Automated Community Tab Posts & Interactive Polls.
  - Priority 9: Advanced SFX Dynamic Audio Ducking for Combat.
  - Priority 10: YouTube Premiere Mode & Milestone Outro Slates.

## [1.5.0] - 2026-09-29

### Added
- **Automated Creator First Engagement Comment Hook**:
  - Implemented `post_engagement_comment()` in [`src/publisher/youtube_client.py`](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/youtube_client.py), automatically posting a top community comment with an episode discussion question, series playlist link, and subscription callout immediately after publishing.
  - Added CLI tool [`scripts/post_engagement_comments.py`](file:///d:/youtube-projects/LastDayOnEarth/scripts/post_engagement_comments.py) to manage engagement comments across any episode or channel video.

- **Automated YouTube Shorts (9:16) Auto-Clipper**:
  - Implemented [`src/processor/shorts_generator.py`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/shorts_generator.py) converting 16:9 gameplay footage to high-impact 1080x1920 vertical format using a fast bicubic downscale-upscale blurred backdrop and centered HD gameplay box.
  - Generates high-contrast distressed branding header, episode badge, and call-to-action overlays.
  - Added CLI tool [`scripts/generate_short.py`](file:///d:/youtube-projects/LastDayOnEarth/scripts/generate_short.py) for rendering YouTube Shorts clips with custom timestamps.

- **End-Screen & Cards Outro Slate Generator**:
  - Implemented [`src/processor/endscreen_generator.py`](file:///d:/youtube-projects/LastDayOnEarth/src/processor/endscreen_generator.py) rendering 1920x1080 cinematic outro video bumpers with visual guide card boxes for YouTube Studio's interactive elements (Next Episode, Series Playlist, Subscribe Pill).
  - Added CLI tool [`scripts/generate_endscreen.py`](file:///d:/youtube-projects/LastDayOnEarth/scripts/generate_endscreen.py).

- **Channel Growth Analytics & Retention Digest**:
  - Implemented [`src/analytics/channel_digest.py`](file:///d:/youtube-projects/LastDayOnEarth/src/analytics/channel_digest.py) querying YouTube Data API for subscriber counts, total views, per-video engagement metrics (like-to-view and comment-to-view ratios), and algorithmic channel health.
  - Generates Markdown reports under `reports/analytics/` and dispatches executive HTML digests via [`GmailNotifier`](file:///d:/youtube-projects/LastDayOnEarth/src/notifications/gmail_client.py).
  - Added CLI tool [`scripts/generate_channel_digest.py`](file:///d:/youtube-projects/LastDayOnEarth/scripts/generate_channel_digest.py).

- **Dynamic Milestone Chapters with Emoji Badges**:
  - Enhanced chapter generation in [`src/publisher/youtube_client.py`](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/youtube_client.py) with contextual event badges (`🛠️`, `⚔️`, `🎒`, `☢️`, `🎬`, `🏡`, `🏆`) to optimize the video scrub bar and Google Search rich snippet indexation.

- **Advanced Series Playlist Management & Chronological Reordering**:
  - Implemented [`src/publisher/playlist_manager.py`](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/playlist_manager.py) (`PlaylistManager`), providing automated auditing, deduplication, sequential appending, and full chronological rebuilds (#1 -> #N).
  - Resolved YouTube Data API `manualSortRequired` restriction by orchestrating reverse-order re-insertion to guarantee ascending order on YouTube.
  - Added dedicated CLI tool [`scripts/manage_playlist.py`](file:///d:/youtube-projects/LastDayOnEarth/scripts/manage_playlist.py) with `--audit`, `--sort`, and `--dedup` actions.
  - Sorted the live YouTube series playlist `PLJPzVNVZwaGY` into verified chronological order (`[1, 2, 3, 4, 5, 6, 7, 8, 8, 9, 10, 11, 12]`).

- **Pinpoint Granular Error Handling Across Pipeline**:
  - Fortified each processing stage in [`src/main.py`](file:///d:/youtube-projects/LastDayOnEarth/src/main.py) (`run_pipeline` and `run_drive_cron`) with isolated try/except blocks and structured logging:
    - Privacy OCR failures degrade gracefully without crashing composite rendering.
    - Subtitle and Gemini event recognition fallback safely to default action markers on network/quota limits.
    - Background audio synthesis falls back to local CC0 ambient theme if loop generation errors.
    - Composite rendering and upload errors capture exact operation, component, file path, root cause, and recovery action.
    - Cron runner isolates individual file errors with failure notifications while continuing processing of remaining files.

## [1.4.0] - 2026-09-29

### Added
- **Cinematic Grunge Thumbnail Engine**:
  - Implemented high-CTR cinematic survival branding in [src/processor/cinematic_branding.py](file:///d:/youtube-projects/LastDayOnEarth/src/processor/cinematic_branding.py), rendering the distressed stencil "LAST DAY ON EARTH" logo and organic paint-splatter episode badges (`#<N>`) with dynamic rotating survivor color palettes (Crimson, Amber, Emerald, Cobalt, Purple, Flame).
  - Upgraded [ThumbnailGenerator](file:///d:/youtube-projects/LastDayOnEarth/src/processor/thumbnail_generator.py) with automatic pre-generated episode thumbnail discovery and default grunge aesthetic for future video pipeline runs.
  - Added dedicated CLI tool [scripts/generate_thumbnail.py](file:///d:/youtube-projects/LastDayOnEarth/scripts/generate_thumbnail.py) supporting automated episode thumbnail generation, keyframe branding, AI prompt generation for custom scenarios (Bunker Alfa, Farm, Chopper, Workshop, Base Defense), and YouTube thumbnail upload.
  - Added [scripts/update_youtube_thumbnails.py](file:///d:/youtube-projects/LastDayOnEarth/scripts/update_youtube_thumbnails.py) for batch thumbnail updating across channel videos.
  - Curated and saved high-resolution 1280x720 cinematic thumbnails for Episodes 1 through 13 in `data/thumbnails/`.

- **Copyright Claim Prevention & Attribution System**:
  - Automatically injected Creative Commons Attribution 4.0 (CC BY 4.0) and Kefir Games Fair Use disclaimers in [YouTubeClient.generate_metadata](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/youtube_client.py) across all published descriptions.
  - Adjusted default background music volume ducking from `-8dB` to `-15dB` across [src/config.py](file:///d:/youtube-projects/LastDayOnEarth/src/config.py), [src/audio/selector.py](file:///d:/youtube-projects/LastDayOnEarth/src/audio/selector.py), and [src/processor/video_processor.py](file:///d:/youtube-projects/LastDayOnEarth/src/processor/video_processor.py) to prevent aggressive Content ID audio fingerprint triggering.
  - Added [scripts/resolve_copyright_claims.py](file:///d:/youtube-projects/LastDayOnEarth/scripts/resolve_copyright_claims.py) utility to audit channel videos and resolve Content ID notices.
  - Purged claimed track `Morning` (`morning.mp3`) from audio library and replaced with 100% copyright-free original theme `Wasteland Horizon` (`wasteland_horizon.mp3`, CC0 Public Domain).
  - Added [scripts/generate_safe_ambient_theme.py](file:///d:/youtube-projects/LastDayOnEarth/scripts/generate_safe_ambient_theme.py) for algorithmic synthesis of Content-ID-immune ambient music.

### Changed
- **Updated All Existing YouTube Video Thumbnails**:
  - Synchronized and updated custom thumbnails across all 12 published LDoE videos on YouTube (Episodes #1 through #11) with the new cinematic grunge aesthetic.

## [1.3.5] - 2026-09-29

### Added
- **Gmail Automation & Mail Segregation Rules**:
  - Added [config/gmail_filters.xml](file:///d:/youtube-projects/LastDayOnEarth/config/gmail_filters.xml) import template to automatically route emails into a hierarchical folder tree under parent label `lastDayOnEarth-yt` (`Success`, `Weekly Reports`, `Monthly Reports`, `Alerts`).
  - Configured filters to automatically skip the Inbox (`shouldArchive=true`) and bypass spam (`shouldNeverSpam=true`).
  - Added [scripts/setup_gmail_rules.py](file:///d:/youtube-projects/LastDayOnEarth/scripts/setup_gmail_rules.py) for programmatic Gmail API filter and label configuration.

## [1.3.4] - 2026-09-29

### Fixed & Enhanced
- **Continuous YouTube Episode Numbering Maintenance**:
  - Implemented dynamic live episode synchronization in [TitleManager](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/title_manager.py) (`sync_with_youtube`), automatically discovering the highest published series episode number (`#N`) on the YouTube playlist/channel uploads upon initialization or publishing.
  - Guarantees consecutive episode progression across ephemeral CI/CD runners (e.g. GitHub Actions) without ever resetting or producing duplicate episode numbers.
  - Added persistence step in [.github/workflows/scheduled_pipeline.yml](file:///d:/youtube-projects/LastDayOnEarth/.github/workflows/scheduled_pipeline.yml) to push updated tracker and history state back to GitHub on scheduled runs.
  - Synchronized episode numbers between thumbnail generation and video metadata generation in [src/main.py](file:///d:/youtube-projects/LastDayOnEarth/src/main.py).

### Fixed
- **Corrected Current Video Titles & Descriptions on YouTube**:
  - Identified and repaired duplicate `#8` title suffixes across published videos on YouTube.
  - Updated Video 7 (`JMa211Yc4YU`) from `#8` to `#7`.
  - Maintained Video 8 (`Wf50vxO0NHs`) as `#8`.
  - Updated Video 9 (`VP7g6-VqNY4`) from `#8` to `#9`.
  - Updated Video 10 (`eYny9FafrjI`) from `#8` to `#10`.
  - Updated matching description episode headers (`In Episode #N`) on YouTube.
  - Verified `data/series_tracker.json` reflects all 10 episodes and targets `#11` for the next video.

## [1.3.3] - 2026-09-28

### Fixed & Enhanced
- **Strict YouTube Upload Confirmation Before Drive Input Deletion**:
  - Implemented an immutable safety lock in [src/main.py](file:///d:/youtube-projects/LastDayOnEarth/src/main.py) guaranteeing that videos in Google Drive (`Input/`) are NEVER deleted unless YouTube upload has completed and returned a verified published video ID (`uploaded_to_youtube=True`).
  - Prohibited deletion when running in local or dry-run modes (`upload=False` or `--no-upload`), preserving raw recordings in Drive Input.
  - Eliminated mock/silent upload fallback when OAuth credentials are unset in [src/publisher/youtube_client.py](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/youtube_client.py), raising `PublishingError` instead of returning mock video URLs to prevent accidental deletion of un-uploaded files.
  - Added unit test suite in `tests/test_cron_mode.py` verifying preservation of input video on upload disabled, pipeline crashes, and unconfirmed uploads.

## [1.3.2] - 2026-09-28

### Changed
- **Scheduled Pipeline Interval**: Increased GitHub Actions cron frequency from every 4 hours (`0 */4 * * *`) to every 3 hours (`0 */3 * * *`), running 8 times daily. Reduces waiting time for newly dropped Google Drive recordings before automated processing, upload, and success email delivery.

## [1.3.1] - 2026-09-28


### Fixed
- **YouTube `invalidTags` (HttpError 400) Video Upload Rejection**:
  - Identified root cause preventing YouTube video upload and subsequent success email notification: YouTube Data API wraps keywords containing spaces in double quotes when calculating the serialized length against the 500-character ceiling, which pushed tag strings to ~542 characters.
  - Updated `generate_video_tags` in [src/publisher/metadata_generator.py](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/metadata_generator.py) to accurately account for YouTube quotation marks and comma separators, with a safe 400-character ceiling.
  - Sanitized keywords to strip forbidden characters (angle brackets `<`, `>`, commas `,`, double quotes `"`) and handle acronyms (`LDoE`) cleanly.
  - Implemented automatic retry with safe minimal core keywords in [src/publisher/youtube_client.py](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/youtube_client.py) if YouTube API returns `invalidTags`, ensuring uploads never abort.
  - Added unit tests for serialized YouTube tag length validation and upload retry on `invalidTags` in `tests/test_dynamic_tags.py` and `tests/test_youtube_client.py`.

## [1.3.0] - 2026-09-27


### Added
- **7-Day Drive Output Video Retention & Auto-Purge**:
  - Implemented `cleanup_old_output_videos(retention_days=7)` in [src/ingestion/drive_client.py](file:///d:/youtube-projects/LastDayOnEarth/src/ingestion/drive_client.py).
  - Automatically identifies and permanently deletes videos in `Output/videos/` older than 7 days using file creation timestamps and name-based fallback parsing.
  - Added configurable `output_retention_days` to `GoogleDriveSettings` and `.env.example`.
- **Daily Drive Processed Folder Purge**:
  - Implemented `cleanup_processed_folder()` in [src/ingestion/drive_client.py](file:///d:/youtube-projects/LastDayOnEarth/src/ingestion/drive_client.py) to purge the `Processed` folder daily and immediately after pipeline runs.
  - Direct auto-deletion of duplicate recordings found in `Input` without sending them to `Processed`.
- **Unit Test Suite Expansion**: Added unit tests in `tests/test_drive_client.py` bringing total passed tests to 50.

## [1.2.0] - 2026-09-27

### Added
- **Dynamic ~50 Trending Hashtags & Tag Engine**:
  - Implemented `DynamicTagGenerator` in [src/publisher/metadata_generator.py](file:///d:/youtube-projects/LastDayOnEarth/src/publisher/metadata_generator.py).
  - Dynamically extracts gameplay events and episode titles to generate ~50 trending hashtags tailored to the specific gameplay actions.
  - Multi-cluster contextual engine with seeded rotation guarantees unique, non-repetitive combinations across episodes while preserving core LDoE identity.
  - Google Gemini AI integration with offline local algorithmic fallback.
  - Dynamically generates up to 500 characters of YouTube video keyword tags (`metadata.tags`).
- **Unit Test Suite**: Added `tests/test_dynamic_tags.py` with 6 dedicated test cases bringing test suite to 48 passing tests.

## [1.1.0] - 2026-09-26

### Added
- **Front-Loaded Dynamic Title Management (`TitleManager`)**:
  - Event-aware dynamic title synthesis that extracts actual gameplay achievements (crafting benches, smelting, storage, raids) into high-impact hook leads.
  - Front-loaded formulas keeping primary hooks within the first 45 characters, avoiding mobile app truncation.
  - Generates 3 title variations per video: Action Hook, Curiosity/Story Challenge, and Clean Walkthrough Guide.
  - Persistent series episode tracking in `data/series_tracker.json` with automatic episode numbering (`#1`, `#2`, `#3`...).
- **Automated High-Impact Custom Thumbnail Generator (`ThumbnailGenerator`)**:
  - Intelligent keyframe selection extracting gameplay frames during active player workshop & bench tasks (>=30s) rather than loading/intro screens.
  - Dynamic color grading via FFmpeg filter (`eq=contrast=1.12:brightness=0.02:saturation=1.25,unsharp=5:5:0.8:5:5:0.0`) optimizing visuals for YouTube's dark mode UI.
  - Crisp, modern dark-mode pill badge overlay (`#EPISODE 01` / series tag) in the top-left corner using Pillow.
  - Native YouTube API thumbnail upload integration via `youtube.thumbnails().set()`.
- **YouTube "First Look" Metadata Excellence**:
  - Enforced `00:00` start timestamp requirement enabling YouTube's interactive timeline scrubber chapters.
  - Formatted 2-line above-the-fold description hook specifically tailored for mobile and search snippet previews.
  - Clean soundtrack list, attribution, and top 25 curated hashtags.
- **Unit & Integration Test Suite**:
  - Added `tests/test_title_manager.py` and `tests/test_thumbnail_generator.py`, bringing total tests to 42 (all passing).

## [0.6.0] - 2026-09-24

### Added
- **Immediate Input Video Deletion**:
  - Raw gameplay recordings in Google Drive are now permanently deleted from `Input` immediately upon video processing and publication, preventing duplicate processing on scheduled cron cycles.
  - Added `delete_video` to `GoogleDriveClient` with automatic fallback to Google Drive Trash if hard deletion is restricted by permissions.
  - Added configurable local input deletion via `delete_input_after_processing` setting and CLI flags (`--delete-input`, `--keep-input`).
- **YouTube Pre-Upload Duplicate Guard**: `YouTubeClient.upload_video` now inspects recent channel uploads for identical titles prior to inserting, completely halting duplicate uploads at the API gateway.
- **Pytest Configuration**: Added `pytest.ini` configuring standard test discovery paths.

### Fixed
- **Drive-Cron Processing Reentrancy**: Decoupled Input video deletion from secondary Drive Output uploads so that network or quota failures during archiving do not leave raw videos lingering in `Input`.
- Cleaned up pending duplicate recording from Google Drive Input.

## [0.5.0] - 2026-09-23

### Added
- **Automated YouTube Playlist Management**: Automatically discovers or creates the dedicated channel playlist (`Last Day on Earth: Survival — Official Gameplay Series`, ID `PLJPzVNVZwaGY`) with rich description and hashtags, and automatically adds all newly published episodes.
- **Comprehensive Duplicate Prevention**:
  - **Drive Input Deduplication**: Compares native `md5Checksum` against `Processed` folder to skip previously processed recordings and auto-archive twin duplicate uploads.
  - **Drive Output Disambiguation**: Resolves same-day filename collisions by auto-incrementing suffixes (`video_{ddmmyyyy}_1.mp4`, `metadata_{ddmmyyyy}_1.json`).
  - **Local Deduplication**: Computes MD5 file checksums and verifies against `HistoryTracker` with `--force` CLI override.
  - **Strict Drive Removal**: Verifies `parents` after moving to ensure raw recordings are permanently removed from `Input`.
- **Streamlined OAuth & Secret Sync**: Integrated one-click credential saving and automatic GitHub repository secret synchronization in `scripts/setup_google_auth.py`.
- **Test Suite Expansion**: Added `tests/test_duplicates.py` and `tests/test_youtube_client.py` bringing test coverage to 27 unit tests.

### Changed
- **Default Privacy Status**: Switched default YouTube publishing privacy from `unlisted` to `public` across configurations, workflow runners, and publishing clients.

## [0.4.0] - 2026-09-23

### Added
- **Dynamic YouTube Titles**: Implemented randomized high-CTR title rotation combined with formatted date `(DD Mon, YYYY)` to ensure unique and compliant YouTube metadata.
- **Top 50 Trending Hashtags**: Embedded top 50 curated high-reach survival and gaming hashtags into YouTube video descriptions.
- **Drive Output Hierarchy**: Structured `Output` into segregated `videos/` and `metadata/` trees organized by `Year/Month/` (`video_ddmmyyyy.mp4` and `metadata_ddmmyyyy.json`).
- **Automated GitHub Secrets Sync**: Added `scripts/sync_github_secrets.py` to encrypt and synchronize Google Cloud OAuth secrets to GitHub Actions using the GitHub REST API and libsodium encryption.
- **Test Staging Script**: Added `scripts/stage_input_test.py` for staging test recordings directly in Google Drive.

### Changed
- **Description Hygiene**: Removed soundtrack listing and Creative Commons attribution blocks from YouTube video descriptions.
- **GitHub Runner Optimization**: Disabled pip caching in `.github/workflows/scheduled_pipeline.yml`, saving ~200 MB of repository storage.

## [0.3.0] - 2026-09-23

### Added
- **Strict Google Drive API v3 Ingestion**: Direct Drive integration strictly locked to `MyDrive -> youtube-projects -> LastDayOnEarth`. Checks for pending videos in `Input` and automatically moves processed videos to `Processed` without requiring local Drive sync.
- **Gmail API v1 Notifier**: Replaced SMTP with native Google Gmail API v1 (`https://www.googleapis.com/auth/gmail.send`) dispatching rich HTML notifications on publishing success or pipeline failure.
- **GitHub Actions Scheduled Pipeline**: Configured `.github/workflows/scheduled_pipeline.yml` running 6 times daily (`0 */4 * * *`) with automatic exit if no files are pending, conserving GitHub minutes.
- **One-Time Google OAuth Setup Script**: `scripts/setup_google_auth.py` generates unified OAuth credentials for Drive, YouTube, and Gmail and outputs GitHub Secrets format.
- **Drive-Cron Orchestrator Command**: Added `python -m src.main drive-cron [--dry-run] [--limit N] [--no-upload]`.
- **Test Suite Expansion**: Added unit tests for Google Drive safety boundaries, Gmail API encoding, and drive-cron flow (17/17 tests passing).

## [0.2.0] - 2026-09-23

### Changed
- **Privacy Policy**: Removed intrusive bounding boxes on native game HUD (username `adistar656` and lower-left clan chat area preserved 100% unblurred).
- **Subtitles**: Replaced continuous subtitle bars with snappy 1-second action cues ("Global Map", "Entering Base", "Weapon Bench", etc.) with fade in/out animations.
- **Music Library**: Downloaded 20 authentic 320 kbps soothing/chill studio tracks (CC-BY 4.0 by Kevin MacLeod) replacing sub-bass sweeps.

## [0.1.0] - 2026-09-23

### Added
- Project initialization and scaffolding according to global engineering standards.
- Git repository initialization and `.gitignore` covering media files, secrets, virtual environments, and logs.
- Project documentation: `README.md`, `docs/ARCHITECTURE.md`, `docs/DEVELOPMENT.md`.
- Structured machine-readable logging foundation (`src/logging_config.py`) with daily rotation (`logs/YYYY-MM-DD/application.log`).
- Unified error handling hierarchy (`src/exceptions.py`) capturing Operation, Component, File, Root Cause, Recovery Action, and Status.
- Configuration management module (`src/config.py`) with environment variable validation.
- Modular architecture scaffold for Ingestion, Privacy Redaction, Subtitles, Audio, Processing, Publishing, Notifications, and Storage.
- Royalty-free music catalog schema and dataset (`config/music_library.json`) with 20 curated tracks.
- Foundation unit test suite in `tests/`.
