# System Architecture

## 1. Architectural Philosophy

The **Automated Last Day on Earth Video Pipeline** follows strict software engineering principles:
- **Modular & Component-Driven**: Every stage of the pipeline implements an independent module interface with loose coupling.
- **Resilient & Fail-Safe**: Failures in non-critical stages (e.g., subtitle stylization, background music) degrade gracefully rather than aborting the pipeline when avoidable. Critical failures trigger structured email alerts with full root-cause telemetry.
- **Zero-Cost & Serverless First**: Optimized to run inside free GitHub Actions runners (up to 6 hours continuous runtime) or on a local developer workstation, eliminating the need for paid VPS/dedicated servers.
- **Strict Separation of Concerns**: Storage, AI analysis, audio/video transformation, and publication are completely isolated.

---

## 2. High-Level System Architecture

```text
[ Google Drive: MyDrive -> youtube-projects -> LastDayOnEarth -> Input ]
             │
             │ (GitHub Actions crons aligned with IST rhythms:
             │  - Weekdays: 3:00 PM IST & 7:00 PM IST ['30 9,13 * * 1-5']
             │  - Weekends: 11:00 AM, 2:00 PM, 5:00 PM, 8:00 PM IST ['30 5,8,11,14 * * 6,0'])
             ▼
[ Workflow Orchestrator: src/main.py drive-cron ]
             │
 ┌───────────┴─────────────────────────────────────────────────────────────────┐
 │ 1. Ingestion: Google Drive API v3 (Strict safety boundary lock)            │
 │ 2. Privacy Guard: Redacts real phone/OS popups (preserves HUD/username)    │
 │ 3. Gameplay AI: 1-sec sleek action cues ("Global Map", "Crafting", etc.)   │
 │ 4. Audio Engine: CC-BY 4.0 tracks with dynamic sidechain ducking           │
 │ 5. Commentary Engine: Edge-TTS neural commentary walkthrough (Hinglish/English switch) │
 │ 6. Video Processor: FFmpeg composite render (veryfast preset, 60fps)        │
 │ 7. Queue Manager: Calculates next open slot (2/day weekdays, 3/day weekends)│
 │ 8. Publisher: YouTube Data API v3 upload as Private with native publishAt  │
 │ 9. Playlist Manager: Dedicated playlist auto-discovery & video assignment   │
 │ 10. Input Cleanup: Immediately deletes raw video from Drive Input          │
 │ 11. Drive Output: Uploads video & metadata to Output/videos & Output/meta  │
 │ 12. Notifier: Google Gmail API v1 rich HTML notification dispatch          │
 │ 13. Queue & History Tracker: Persists data/publishing_queue.json & history │
 └───────────┬─────────────────────────────────────────────────────────────────┘
             │
             ├──► [ YouTube Channel (Uploaded Private, Scheduled for Public Release) ]
             ├──► [ Publishing Queue Ledger (data/publishing_queue.json) ]
             ├──► [ Google Drive: Output/videos & Output/metadata ]
             ├──► [ Google Drive: Input Video Deleted Immediately ]
             └──► [ Gmail Notification (Direct via Gmail API) ]
```

---

## 3. Module Boundaries & Interfaces

### 3.1 Ingestion (`src/ingestion/`)
- **Responsibility**: Detect, download, and delete/archive candidate gameplay files from Google Drive.
- **Interface**: `BaseIngestionClient`
  - `list_pending_videos() -> List[RemoteFile]` *(Paginates Drive inventory, parses mobile recording timestamps `ScreenRecording_MM-DD-YYYY HH-MM-SS`, sorts chronologically with historical backfill priority, and cross-references `HistoryTracker` to auto-delete duplicates)*
  - `download_video(file_id: str, dest_path: Path) -> Path`
  - `delete_video(file_id: str) -> None` *(Strict Safety Guard: called after verified confirmation of YouTube publishing or upon identifying verified historical duplicates)*
  - `mark_as_processed(file_id: str) -> None`
  - `cleanup_processed_folder() -> int`
  - `cleanup_old_output_videos(retention_days: int = 7) -> int`

### 3.2 Privacy, PII Redaction, Ad Excision & Inactivity Trimming (src/privacy/ and src/processor/)
- **Responsibility**: Detect personal identifiers in video frames, automatically excise mobile commercial advertisements, and detect and trim player idle / frozen gameplay periods where the player stepped away from controls.
- **Components**:
  - PrivacyDetector (src/privacy/detector.py): Scans video for sensitive notification popups while strictly preserving the player username, health bar, and in-game chat.
  - `UnifiedOCRProvider` (`src/privacy/ocr_provider.py`, interface `BaseOCRProvider`): Cross-platform batch OCR provider supporting Windows Native OCR (`Windows.Media.Ocr`), parallel Tesseract CLI / `pytesseract` for Ubuntu CI runners, and EasyOCR fallback with structured telemetry.
  - AdDetector (`src/privacy/ad_detector.py`): Scans gameplay keyframes to detect commercial breaks via Gemini 2.5 Flash Vision multimodal analysis, `UnifiedOCRProvider`, and OpenCV HUD absence/pillarbox signature heuristics.
  - AdRemover (`src/processor/ad_remover.py`): Computes keep intervals and performs FFmpeg sample-accurate sequential segment trimming followed by zero-reencode stream-copy Concat Demuxer, eliminating multi-branch memory bloat and preventing runner OOM.
  - MotionDetector (`src/processor/motion_detector.py`): High-performance idle trimmer. Uses keyframe-accelerated FFmpeg `freezedetect` with center-viewport HUD cropping (`crop=iw*0.55:ih*0.55:iw*0.22:ih*0.22,scale=320:180`, `-skip_frame nokey`) as primary detector (with OpenCV fallback) so clock/minimap flicker does not mask inactivity. Excises dead pauses via keyframe-aligned `-c copy` stream slicing (`MOTION_FAST_STREAM_COPY=true`, automatic `libx264` fallback) and stream-copy Concat Demuxer in O(1) RAM.
- **Interface**:
  - AdDetector.detect_ads(video_path: Path) -> List[AdSegment]
  - AdRemover.remove_ads(input_video: Path, ad_segments: List[AdSegment], output_video: Optional[Path]) -> Path
  - MotionDetector.detect_idle_segments(video_path: Path, min_idle_duration: float, motion_threshold: float) -> List[IdleSegment]
  - MotionDetector.remove_idle_segments(input_video: Path, idle_segments: List[IdleSegment], output_video: Optional[Path]) -> Path
  - MotionDetector.adjust_event_timestamps(events: List[GameplayEvent], idle_segments: List[IdleSegment]) -> List[GameplayEvent]
- **Safeguard**: Preserves fixed game HUD elements and only clips when lack of motion exceeds MIN_IDLE_DURATION (default 15.0s).

### 3.3 Subtitles & Context Engine (`src/subtitles/`)
- **Responsibility**: Identify game locations (Motel, Bunker Alfa, Farm, Home Base) and actions (looting, sneak attack, zombie engagement), formatting synchronized Closed Captions for native YouTube CC upload without burned-in visual clutter.
- **Components**:
  - `SubtitleGenerator`: Integrates Gemini 2.5 Flash Vision (`google-genai` multimodal keyframe analysis) with fallback OpenCV color/HUD signature heuristics and diversified non-repeating procedural event rotation.
  - Generates both styled `.ass` and standard `.srt` closed caption files via `generate_srt(events, output_path)`.
  - Default configuration (`BURN_IN_SUBTITLES=false`) passes subtitles directly to YouTube's Closed Caption (CC) track instead of burning text into video frames, keeping gameplay pristine and unobstructed.
- **Interface**: `BaseSubtitleGenerator`
  - `analyze_events(video_path: Path) -> List[GameplayEvent]`
  - `generate_subtitles(events: List[GameplayEvent], output_path: Path) -> Path`
  - `generate_srt(events: List[GameplayEvent], output_path: Path) -> Path`

### 3.4 Audio & AI Commentary Engine (`src/audio/`)
- **Responsibility**: Select appropriate music track from the 20 royalty-free catalog, loop seamlessly, duck audio under gameplay sound effects, synthesize continuous AI companion voice walkthroughs, generate synchronized dialogue subtitles, manage pre-baked studio intros, support cloud voice cloning microservices, and produce multi-lingual companion dub packages.
- **Components**:
  - `AudioMixer`: Manages royalty-free music library selection, duration probing, and multi-track concatenation loops (`create_random_loop_sequence`).
  - `CommentaryEngine` (`src/audio/commentary_engine.py`):
    - Synthesizes dynamic, domain-grounded commentary dialogue across video durations using `edge-tts`.
    - Personas: Casual (`en-US-BrianMultilingualNeural`), Soft Walkthrough Companion (`CommentaryPersona.SOFT` / `en-US-AndrewMultilingualNeural`), Energetic (`en-US-AndrewMultilingualNeural`), and Tactical (`en-US-AndrewMultilingualNeural`).
    - Regional & Hinglish Voice Profiles: Natural un-warped regional Hinglish profile (`"hi"` -> `en-IN-PrabhatNeural` at `+2%` rate, `+0Hz` pitch) alongside German (`de`), Spanish (`es`), Russian (`ru`), French (`fr`), and English (`en` -> `en-US-BrianMultilingualNeural`).
    - Studio-Air Human Vocal EQ: Crisp vocal warmth and breath clarity (`highpass=85,lowpass=13500,equalizer=190Hz +1.5dB,equalizer=4500Hz +1.2dB`), `-16 LUFS` loudness target, gentle `-22dB` BGM bed, and `3.5` sidechain ducking ratio.
    - WordBoundary-Synced Subtitles & Timeline Alignment: Captures live `edge-tts` `WordBoundary` millisecond offsets during synthesis, de-overlaps measured cue durations (`align_cues_to_audio_durations`), emits phrase-locked `.ass`/`.srt` captions, and automatically shifts cues/events/SRTs (`shift_cues_and_events`) for Bumper Intro (`+3.0s`) and Premiere Slate (`+15.0s`) offsets.
    - Multi-Language Regional Dubs: Translates cues into German (`de`), Spanish (`es`), Russian (`ru`), and French (`fr`) using Gemini AI with gaming vocabulary fallback, synthesizing companion `.m4a` dubs and `.srt` caption files indexed via `multilingual_manifest.json`.
    - Fills timeline silence gaps during gameplay downtime/roaming with 36+ survival strategy and advancement topics (~25s interval).
    - Dynamic FFmpeg Sidechain Compression: Routes voice through `asplit=2` to trigger `sidechaincompress(threshold=0.02, ratio=3.5)` against ambient background music (`-22dB`), ducking it smoothly while keeping spoken voice at `-16 LUFS` broadcast level via `amix(normalize=0)`.
    - Fail-Safe Fallback: Degradation path catches synthesis errors and automatically falls back to standard background music loop without halting video rendering or publishing.
  - `VoiceCloningClient` (`src/audio/clone_client.py`):
    - Zero-risk cloud microservice client interfacing with cloud GPUs (e.g., Hugging Face Spaces ZeroGPU) with a strict 10-second timeout.
    - Automatic safe fallback: seamlessly routes back to local engine if cloud service is unavailable, ensuring zero pipeline halts.
  - `Pre-Baked Studio Intros` (`assets/audio/intros/`):
    - Calibrated studio audio assets normalized to -17.0 LUFS with zero spoken username for 0% compute overhead and 0.01s load times in GitHub Actions runners.
- **Interface**:
  - `BaseAudioMixer`: `select_track(mood: str, target_duration: float) -> MusicTrack`, `build_audio_filter(...) -> str`
  - `CommentaryEngine`: `generate_script(...) -> List[CommentaryCue]`, `synthesize_all_cues(...)`, `generate_subtitles(...)`, `translate_cues(...)`, `synthesize_regional_audio_track(...)`, `generate_multilingual_package(...)`, `mix_commentary_with_bgm(...)`, `generate_commentary_track(...)`
  - `VoiceCloningClient`: `synthesize(...) -> Optional[Path]`, `is_service_available() -> bool`

### 3.5 Video Processor & Outro Animation Engine (`src/processor/`)
- **Responsibility**: Assemble video streams, blur filters, burned-in styled subtitles, mixed audio, dynamic intro bumpers/HUD overlays, and animated brand outro tails using FFmpeg into a broadcast-standard YouTube-ready MP4.
- **Components**:
  - `VideoProcessor`: Single-pass composite FFmpeg rendering pipeline synthesizing bounded seek (`start_time`/`duration`), resolution normalization, blur filters, subtitle burning, background music ducking, and outro tail concatenation in a single filter graph, plus keyframe-aligned head-only splice (`_apply_bumper_splice_fast`) in `apply_intro()` to eliminate full-video re-encodes on long footage.
  - `IntroGenerator` (`src/processor/intro_generator.py`):
    - Option A (Cinematic Bumper): Generates 3.5s bumper with dark vignette, series headers, verified Survivor Dossier card (`adistar656 | #9045 | Stark029`), and smooth 0.5s crossfade spliced cleanly onto long footage (`fast_splice=True`). Intro audio is disabled by default (`INTRO_AUDIO_ENABLED=false`) to ensure the unified `CommentaryEngine` voice speaks without voice collisions or double intros.
    - Option B (HUD Overlay): Dynamic tactical HUD header banner fading into gameplay with 0.8s alpha decay.
    - Cross-platform dynamic font loader automatically resolving fonts across Windows (`impact.ttf`, `arialbd.ttf`) and Linux (`liberation`, `dejavu`).
  - `ShortsGenerator` (`src/processor/shorts_generator.py`):
    - Dual-clip extraction (`max_shorts_per_episode=2` for episodes $\ge 5$ min, scheduled at `+8h` & `+18h`) rendering true unstretched `1080x1920` (`SAR=1:1`, `DAR=9:16`, `yuv420p`) vertical videos with zero-delay Frame-1 cuts (`-avoid_negative_ts make_zero`).
    - All branding, burned-in ASS captions, crisp vector badges/CTAs, and `fit` (`1080x608`) / `zoom` (`1080x640`) gameplay windows sit strictly inside the Mobile & Tablet Safe Viewport (`y = 210..1340 px`, right-edge clamped $\le 890$ px), keeping YouTube's bottom Channel Name, Subscribe, Title/Description, and engagement buttons unobstructed, with anti-repetition headline rotation against `data/shorts_tracker.json`.
  - `LikePromptGenerator` (`src/processor/like_prompt.py`): Generates a non-intrusive `1920x1080` lower-left frosted glass Like & Subscribe reminder toast with vector icons composited in single-pass FFmpeg at 25% and 70% video runtime.
  - `ZoneSplitter` & `ZonePackager` (`src/processor/zone_splitter.py`, `src/processor/zone_packager.py`, interfaces `BaseZoneSegmenter` / `BaseZonePackager`): Segments fixed LDoE locations (`Crooked Creek Farm`, `Blackport Police Station`, `Bunker Alfa/Bravo`, `Motel`, `Gas Station`, `Port & Sewers`, `Abandoned Factory`) and event runs via Gemini Vision or offline cross-platform OCR (`UnifiedOCRProvider`) with bracket corroboration, excludes `Home Base` and transit gaps, renders each zone episode in a single bounded FFmpeg pass via `VideoProcessor.render(..., start_time, duration)`, generates distinct zone thumbnails (`episode_number=None`), enforces YouTube `QuotaExceededError` & cloud runtime budget guards, and isolates companion Short failures.
  - `ZoneCronRunner` (`src/processor/zone_runner.py`, interface `BaseZoneCronRunner` + `.github/workflows/zone_splitter_pipeline.yml`): Runs on an independent schedule (`0 2,18 * * *` UTC) and `workflow_dispatch` under separate concurrency (`ldoe-zone-splitter-pipeline`), dedicated Drive folder (`ZoneInput`/`ZoneProcessed`), separate ledger (`data/zone_history.json`), and isolated lock (`data/.zone_processing_lock.json`), coordinating scheduled `publishAt` slots via shared `data/publishing_queue.json` (`content_type="zone" | "zone_short"`), distinct Stitch zone badges, and isolated `<Zone>` / `<Zone> Shorts` playlists.
  - `PremiereSlateGenerator` (`src/processor/premiere_generator.py`): Renders a ticking `1920x1080` 60fps Premiere milestone countdown slate triggered via `--premiere` or automatic milestone detection (`episode % 25 == 0`).
  - `ThumbnailGenerator` (`src/processor/thumbnail_generator.py`):
    - Optimized for Suggested Video sidebar click-through rates (168px scale) featuring 1 dominant focal point (+20% contrast, +30% saturation, unsharp filtering).
    - Synthesizes strictly 2 to 3 words of bold complementary text (`MAX STORAGE!`, `SOLO CLEAR!`, `INSANE LOOT!`, `DON'T DIE!`, `BOSS FIGHT!`) rendered in high-contrast neon yellow / white with dark glass backing and gold borders in the lower-left quadrant.
  - `Silent Mode Defense (`mute_raw_audio`)`: Eliminates microphone ambient noise and rogue audio leakage by routing isolated royalty-free background music directly when gaming in silent mode (`MUTE_RAW_AUDIO=true`).
  - `OutroTailGenerator` (`src/processor/outro_generator.py`): Generates 5–8 second high-energy 1080p animated outro videos featuring interactive dynamic buttons (Like, Share, Subscribe, Bell) with visual cursor interaction, neon pulse effects, and energetic audio stings.
  - `EndScreenGenerator` (`src/processor/endscreen_generator.py`): Visual template slate generator matching YouTube interactive card layout dimensions.
- **Naming Rule**: `<Original_Title>_Processed_<DDMMYYYY>.mp4`

### 3.6 Publisher, Release Queue & Dynamic Metadata (`src/publisher/`)
- **Responsibility**: Formulate engaging, SEO-optimized front-loaded titles, descriptions with chapter markers & ~50 dynamic trending hashtags, dynamic video tags, automated custom HD thumbnail generation, staged private YouTube uploads with native scheduled public release (`publishAt`), queue management across weekdays/weekends, dedicated playlist management, and automated decentralized cross-posting across open-source networks.
- **Components**:
  - `BasePublisher`: Abstract base interface defining metadata generation and video uploading contracts.
  - `PublishingQueueManager` (`src/publisher/queue_manager.py`, interface `BasePublishingQueue`):
    - Persistent release ledger (`data/publishing_queue.json`) managing episode sequences and time-slot allocations with `slot_scope` separation (`"episode"` vs `"zone"` vs Shorts).
    - Cadence Matrix: Main Series (`2/weekday` at `3:00 PM` & `7:00 PM IST`, `3/weekend` at `11:00 AM`, `4:00 PM` & `8:00 PM IST`) and dedicated off-peak Zone slots (`1:00 PM` & `9:30 PM IST` weekdays; `1:30 PM`, `6:00 PM` & `10:00 PM IST` weekends), ensuring Companion Shorts (`+8h`/`+18h`) and Zone cuts never skip Main Series slots.
    - Multi-video sequencing: When multiple videos are ingested in batch, calculates consecutive open slots across upcoming days without slot collisions or series skips.
    - Synchronization: Automatically transitions matured releases from `SCHEDULED` to `PUBLISHED` when the scheduled time passes, and runs `backfill_pending_comments()` during `drive-cron` to automatically post deferred creator engagement comments once scheduled `private` (`publishAt`) videos become `public` (preventing duplicate comments via `has_creator_comment`).
  - `YouTubeClient`: Handles OAuth upload, thumbnail upload, playlist management, and video assignment on YouTube. Sets initial privacy to `private` and applies `status.publishAt` so YouTube automatically releases videos publicly at the designated timetable. Includes automatic API error recovery with fallback to private upload.
  - `PeerTubeClient`: Open-source decentralized video hosting client implementing `BasePublisher` via PeerTube REST API v1 (federated across the global ActivityPub Fediverse).
  - `FediverseBroadcaster`: Cross-posts rich release announcements with custom thumbnails, video links, and dynamic hashtags to Mastodon and Lemmy communities (automatically deferred for scheduled private videos until public).
  - `MultiPlatformPublisher`: Orchestrates primary publishing (YouTube) and non-blocking open-source mirrors and social broadcasts (PeerTube + Fediverse), preserving fail-safe pipeline semantics.
  - `TitleManager` (`src/publisher/title_manager.py`):
    - Mobile-Optimized Titles ($\le 55$ Chars): Enforces strict 55-character budget via `MAX_TITLE_LENGTH`, compact suffix (`| LDoE #ep`), stripped filler conjunctions, and front-loaded excitement across 4 distinct formulas.
    - Anti-Repetition Engine: 30-episode historical lookback window (`ANTI_REPETITION_LOOKBACK`), dynamic granular event extraction (floors, bosses, loot, weapons), dynamic fallback synthesis, and 2-word key bigram overlap penalties preventing repeated consecutive titles.
    - Series synchronization and persistent episode tracking (`data/series_tracker.json`).
  - `MetadataLocalizer` (`src/publisher/localization.py`): Multi-language translation engine producing YouTube Data API v3 `localizations` payloads and synchronized `.srt` Closed Caption tracks for key player regions: German (`de`), Spanish (`es`), Russian (`ru`), French (`fr`), and Portuguese (`pt`).
  - `DynamicTagGenerator` (`src/publisher/metadata_generator.py`): Dynamically analyzes gameplay events and titles to synthesize ~50 trending hashtags via Gemini AI or multi-cluster contextual algorithmic selection with seeded rotation.
  - `PlaylistManager` & `LDoEPlaylistBrandingService` (`src/publisher/playlist_manager.py`, `src/publisher/playlist_branding.py`):
    - Dedicated YouTube series playlist management, deduplication, and strict chronological reordering (`#1 -> #N`).
    - Strictly isolated LDoE playlist branding (`is_ldoe_playlist()` whitelist filter, `build_ldoe_playlist_description()`, `BasePlaylistCoverBuilder` / `CinematicPlaylistCoverBuilder` generating `1080x1080` square Stitch + distressed grunge covers uploaded as `youtube#playlistImage` `hero` artwork via `playlistImages().insert`/`delete`, and `scripts/update_ldoe_playlists.py`).
    - Dedicated YouTube Shorts playlist routing and discovery (`"Last Day on Earth: Survival — Shorts"` / `"LDoE Shorts"`).
    - Channel-wide automated Short discovery via YouTube API (`find_channel_shorts`) and local ledgers (`get_local_known_short_ids`).
    - Bidirectional playlist synchronization (`sync_shorts_to_playlist`): adds missing Shorts to dedicated Shorts playlist and prunes accidental Shorts from the main long-form playlist.
    - Standalone synchronization CLI utility (`scripts/sync_shorts_playlist.py`) and pipeline command (`python -m src.main sync-shorts`).
  - `scripts/resolve_copyright_claims.py`: Channel-wide copyright and territorial restriction auditing, batch-fixing, and YouTube Studio dispute resolution copy generator.
  - `CommunityEngagementManager` (`src/publisher/community_manager.py`): Synthesizes non-repetitive YouTube Community Tab interactive polls and episode teasers (`python -m src.main community-post`) tracked in `data/community_posts.json`.
- **Interface**: `BasePublisher`
  - `generate_metadata(video_title: str, events: List[GameplayEvent], ...) -> VideoPublishMetadata`
  - `export_metadata_json(metadata: VideoPublishMetadata, output_json_path: Path) -> Path`
  - `upload_video(video_path: Path, metadata: VideoPublishMetadata) -> str`
  - `upload_captions(youtube: Any, video_id: str, events: Optional[List[Any]] = None, languages: Optional[List[str]] = None, caption_tracks: Optional[Dict[str, Tuple[Path, str]]] = None) -> Dict[str, str]`
  - `publish_all(video_path: Path, metadata: VideoPublishMetadata) -> MultiPlatformPublishResult` (in `MultiPlatformPublisher`)

### 3.7 Notifications & Reporting (`src/notifications/`)
- **Responsibility**: Format and send HTML status emails for each job, and aggregate statistics for weekly and monthly reports.

---

## 4. Error Handling Standard

All exceptions inherit from `PipelineError` in `src/exceptions.py`. Every error report strictly identifies:
- **Operation**: Name of the active process.
- **Component**: Source module (e.g. `PrivacyDetector`, `YouTubePublisher`).
- **File**: Affected input/output file.
- **Root Cause**: Underlying technical cause / traceback.
- **Recovery / Action**: Recommended mitigation or fallback path.
- **Execution Status**: Whether the workflow recovered or aborted.

---

## 5. Structured Logging Architecture

Logs follow machine-readable JSON/structured format stored under:
```
logs/YYYY-MM-DD/application.log
```
Every log entry contains:
- `timestamp`: ISO-8601 UTC timestamp.
- `level`: DEBUG | INFO | WARNING | ERROR | CRITICAL.
- `component`: Originating module name.
- `operation`: Current execution phase.
- `message`: Contextual description.
- `payload`: Structured dictionary of metadata and execution metrics.
