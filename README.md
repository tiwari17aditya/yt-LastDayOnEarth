# Automated Last Day on Earth Video Pipeline

An automated, modular, cloud-friendly workflow for processing and publishing *Last Day on Earth: Survival* gameplay videos to YouTube.

## Overview

The pipeline automates the end-to-end publishing journey:
1. **Google Drive & Local Ingestion**: Monitors incoming gameplay video uploads (`Input/Input 1`), paginating Drive queries and sorting chronologically by mobile device recording timestamp (`ScreenRecording_MM-DD-YYYY HH-MM-SS`) with automatic historical backfill priority to preserve series storyline continuity and sequential episode numbering.
2. **Privacy Protection, Automated Ad Cutting & Motion Idle Trimming**: Scans video frames to detect and cleanly excise in-game mobile commercial advertisements and redacts sensitive popups, while automatically detecting motionless player inactivity and clipping out dead time via adaptive OpenCV frame differencing and FFmpeg `freezedetect` to keep gameplay fast-paced and continuous.
3. **Gameplay Context & Native YouTube Closed Captions (CC)**: Generates synchronized chapter markers and standard `.srt` closed captions uploaded directly to YouTube's native CC player, keeping video frames clean and pristine without burned-in visual clutter covering the gameplay.
4. **Human-Cadence Voice Commentary, Millisecond Caption Sync & Multi-Language Dubbing**: Generates continuous, domain-grounded survival walkthrough commentary dynamically ducked over royalty-free background music via FFmpeg sidechain compression. Features a configurable language switch (`COMMENTARY_LANGUAGE="hi"` or `"en"`) with natural un-warped Hinglish narration (`en-IN-PrabhatNeural`, +0Hz pitch, +2% speed) and expressive English V2 Multilingual neural voices (`en-US-BrianMultilingualNeural`, `en-US-AndrewMultilingualNeural`) mastered with studio-air EQ (`85Hz–13.5kHz`). Captures live `WordBoundary` timestamps with post-intro/premiere offset alignment so closed captions and Shorts captions stay locked to every spoken phrase, alongside multi-language dubs (German, Spanish, Russian, French) and zero-risk cloud voice cloning fallback.
5. **Survivor Profile Branding & Clan Recruitment**: Displays verified Survivor Dossier branding (`adistar656 | #9045 | Stark029`) via Option A (3.5s cinematic bumper) or Option B (tactical HUD overlay) while strictly protecting privacy by keeping the username visual only (never spoken aloud), with automatic clan recruitment invitations in descriptions and comments.
6. **Royalty-Free Audio Engine**: Integrates a curated catalog of 20 royalty-free survival and gaming tracks, seamlessly looping and ducking background music.
7. **FFmpeg Video Composite**: Hardcodes stylized subtitles and renders high-definition, YouTube-optimized video with standardized naming convention (`<Title>_Processed_<DDMMYYYY>.mp4`).
8. **Automated Companion YouTube Shorts (Priority 8 & P4 Instant Hook)**: Automatically extracts viral gameplay moments, rendering 9:16 vertical 1080x1920 mobile Shorts with ambient blurred backdrops, zero-delay Frame-1 action cuts, eye-grabbing top urgency indicator banners, and high-conversion "WATCH FULL EPISODE" call-to-action buttons, scheduled for release (+8 hours after main episode) with auto-pinned comments linking back to the full walkthrough.
9. **AI Metadata & Mobile Title Optimization (P1 & P2)**: Crafts tailored, front-loaded YouTube titles strictly under 55 characters to eliminate mobile ellipsis cutoff, backed by a 30-episode historical lookback and dynamic event extraction that eliminates title repetition across consecutive uploads. Generates structured descriptions with concise chapter timestamps, game tags, and music licensing attributions.
10. **YouTube Publishing & Suggested Video Thumbnail Optimization (P3)**: Uploads directly to YouTube via YouTube Data API v3 with automated custom HD thumbnails featuring 1 dominant focal point, cinematic color grading, and 2–3 words of high-contrast complementary text badge designed for maximum CTR in small sidebar feeds, alongside multi-language closed captions.
11. **Notifications & Periodic Reporting**: Delivers immediate email alerts upon completion/failure, plus automated weekly and monthly aggregation reports.

---

## Directory Structure

```
LastDayOnEarth/
├── .github/workflows/          # GitHub Actions CI/CD & Cron jobs
├── config/
│   ├── music_library.json     # 20 curated royalty-free tracks catalog
│   └── settings.example.yaml  # YAML configuration template
├── data/                      # Persistent history and tracking records
├── docs/
│   ├── ARCHITECTURE.md        # Comprehensive technical architecture
│   └── DEVELOPMENT.md         # Local setup, testing & developer workflows
├── logs/                      # Machine-readable structured logs (daily rotated)
├── scripts/                   # CLI utilities, OAuth helpers & Google Apps Script
├── src/
│   ├── ingestion/             # Google Drive API downloader & archiver
│   ├── privacy/               # Sensitive data OCR detector & frame blurrer
│   ├── subtitles/             # Event analysis & ASS/SRT caption generator
│   ├── audio/                 # Music library selector & audio mixer
│   ├── processor/             # FFmpeg wrapper & composite engine
│   ├── publisher/             # YouTube uploader & metadata generator
│   ├── notifications/         # SMTP email dispatcher & report aggregator
│   ├── storage/               # Execution history tracker
│   ├── config.py              # Central environment configuration
│   ├── exceptions.py          # Unified structured error handling
│   ├── logging_config.py      # Structured machine-readable logger
│   └── main.py                # Pipeline CLI & workflow orchestrator
├── tests/                     # Unit and integration test suite
├── .env.example               # Environment variables template
├── .gitignore                 # Git ignore rules
├── CHANGELOG.md               # Version history
└── requirements.txt           # Python dependencies
```

---

## Quickstart

### Prerequisites
- Python 3.11+
- FFmpeg 6.0+ (compiled with `libass` and `libx264`)
- Google Cloud Project with Drive API, YouTube Data API v3, and Gmail API enabled

### Google Cloud Setup (One-Time)
1. Enable **Google Drive API**, **YouTube Data API v3**, and **Gmail API** in Google Cloud Console.
2. Create an OAuth 2.0 Desktop Application Client ID.
3. Run the interactive setup helper:
   ```bash
   python scripts/setup_google_auth.py
   ```
4. This helper guides one-time browser approval, creates `config/token.json`, and prints the GitHub Secrets to configure:
   - `GCP_CLIENT_ID`
   - `GCP_CLIENT_SECRET`
   - `GCP_REFRESH_TOKEN`
   - `NOTIFICATION_RECIPIENTS`

### Google Drive Folder Architecture
The pipeline enforces a strict folder containment rule locked to `MyDrive -> youtube-projects -> LastDayOnEarth`:
- **Input Recordings**: Place new raw gameplay recordings in `Input/`.
- **Automatic Deletion on Processing**: Once a recording is rendered and published, it is permanently deleted from `Input/` immediately to prevent duplicate runs on subsequent scheduled cron cycles.
- **Output Storage**: Published videos and companion metadata JSON are uploaded to:
  - `Output/videos/YYYY/MM/video_ddmmyyyy.mp4`
  - `Output/metadata/YYYY/MM/metadata_ddmmyyyy.json`
- **Duplicate Prevention**: Multi-layered duplicate protection:
  - YouTube channel pre-flight duplicate check prevents re-uploading identical episode titles.
  - Native MD5 checksum scanning automatically filters duplicate uploads.
  - Automatic suffix disambiguation resolves same-day output collisions (`video_ddmmyyyy_1.mp4`).

### Dedicated YouTube Playlists
All published content is strictly segregated into dedicated, algorithmically optimized playlists:
- **Main Series Walkthroughs**: `Last Day on Earth: Survival — Official Gameplay Series` (strictly long-form episodes in ascending order)
- **YouTube Shorts**: `Last Day on Earth: Survival — Shorts` / `LDoE Shorts` (viral 9:16 vertical clips, rare crate unboxings, fail panic moments)
- **Dedicated Zone / Location Playlists** *(Optional `ENABLE_ZONE_SPLITTING=true` / `--split-zones`)*: Standalone location cuts extracted from multi-zone recordings (excluding Home Base chores) routed to dedicated playlists (`Last Day on Earth: Survival — Crooked Creek Farm`, `... — Blackport Police Station`, `... — Bunker Alfa`, `... — Wasteland Events`) alongside `<Zone> Shorts` playlists.

To preview or run standalone zone splits:
```bash
python scripts/split_zone_videos.py --video "input/recording.mp4" --dry-run
python scripts/split_zone_videos.py --video "input/recording.mp4"   # includes fast HUD-cropped idle trim + single-pass zone renders
python -m src.main process --input "recording.mp4" --split-zones
python -m src.main zone-cron --dry-run                              # inspect dedicated Drive ZoneInput folder
```

To backfill deferred creator engagement comments on matured scheduled releases:
```bash
python scripts/post_engagement_comments.py --backfill-queue
```

To sync all historical and current Shorts into the dedicated Shorts playlist:
```bash
python scripts/sync_shorts_playlist.py
# or via main CLI:
python -m src.main sync-shorts
```

### Monthly Channel & Video Hygiene
Audit channel uploads for broken renders, truncations, duplicate titles, and playlist isolation on a 30-day recurring cadence:
```bash
# Check monthly hygiene cadence status
python -m src.main hygiene

# Run full hygiene audit and cleanup via skill
/channel-hygiene
```

### Running the Pipeline
```bash
# Continuous local watcher daemon (checks Google Drive Input every 60s)
python -m src.main watch --interval 60

# Inspect Drive Input without processing (dry run)
python -m src.main drive-cron --dry-run

# Run scheduled Drive ingestion and processing once
python -m src.main drive-cron --limit 1

# Process a specific local video directly (with optional --delete-input, --keep-input, or --premiere)
python -m src.main process --input "sample_gameplay.mp4" --local [--delete-input | --keep-input] [--force] [--premiere]

# Generate non-repetitive YouTube Community Tab poll & teaser draft
python -m src.main community-post
python scripts/generate_community_post.py --episode 164

# Automatically sync Google Cloud credentials to GitHub Actions repository secrets
python scripts/sync_github_secrets.py
```

### Production CLI Tools & Operations

```bash
# Playlist Management (Audit, Chronological Sorting #1 -> #N, and Deduplication)
python scripts/manage_playlist.py --audit
python scripts/manage_playlist.py --sort
python scripts/manage_playlist.py --dedup

# Update LDoE-only Playlist Descriptions & 1080x1080 Hero Cover Artwork (--dry-run default)
python scripts/update_ldoe_playlists.py --dry-run
python scripts/update_ldoe_playlists.py --apply

# Vertical YouTube Shorts 2.0 (9:16 Safe-Zone, Burned Captions, Fit/Zoom) Auto-Clipper
python scripts/generate_short.py --video data/output/gameplay.mp4 --start 45.0 --duration 35.0 --episode 12 --crop-mode fit

# Inspect Scheduled YouTube Release Queue
python -m src.main queue-status
python -m src.main queue-status --sync

# Cinematic Animated Outro Tail with Smooth Fade-Out/In Transition
python scripts/generate_animated_outro.py

# Google Stitch AI Design Assets (Templates applied automatically to episodes >= #167)
python scripts/generate_stitch_assets.py --asset all --episode 167 --dry-run
python scripts/generate_stitch_assets.py --asset playlist_cover

# Sync Static Video & Audio Assets with Google Drive
python -m src.main sync-assets --download   # Pull missing assets from Drive
python -m src.main sync-assets --upload     # Mirror local assets to Drive

# Channel Video Duration Distribution Analysis
python scripts/analyze_video_durations.py

# Channel Growth & Retention Performance Digest
python scripts/generate_channel_digest.py
python scripts/generate_channel_digest.py --email

# Creator Engagement First Comments Manager
python scripts/post_engagement_comments.py --video-id <ID> --episode <NUM>
python scripts/post_engagement_comments.py --all-episodes

# Multi-Language Closed Captions (.srt) Uploader (EN, RU, PT, ES)
python scripts/upload_video_captions.py --video-id <ID>

# Publish Reach-Maximized Sample Demonstration Video
python scripts/publish_sample_reach_video.py --privacy unlisted

# High-CTR Cinematic Grunge Thumbnail Engine
python scripts/generate_thumbnail.py --episode 13 --upload --video-id <ID>
```

### GitHub Actions Automation
A scheduled workflow (`.github/workflows/scheduled_pipeline.yml`) runs aligned with creator release rhythms:
- **Weekdays (Mon–Fri)**: 2 times daily at **3:00 PM IST** (`09:30 UTC`) and **7:00 PM IST** (`13:30 UTC`) (`30 9,13 * * 1-5`).
- **Weekends (Sat–Sun)**: 4 times daily at **11:00 AM IST** (`05:30 UTC`), **2:00 PM IST** (`08:30 UTC`), **5:00 PM IST** (`11:30 UTC`), and **8:00 PM IST** (`14:30 UTC`) (`30 5,8,11,14 * * 6,0`).
- Connects to Google Drive API directly (no local file sync needed) and checks `MyDrive/youtube-projects/LastDayOnEarth/Input`.
- If no videos are pending, exits cleanly in ~15 seconds.
- When videos are pending: downloads, renders with AI commentary & soothing music, uploads to YouTube as **`private`**, applies native YouTube scheduled release (`publishAt`) into the next sequential slot (**2 videos/day on weekdays, 3 videos/day on weekends**), records the video in `data/publishing_queue.json`, cleans Drive Input, and dispatches a notification!

---

## Documentation Links

- [System Architecture](docs/ARCHITECTURE.md)
- [Developer Guide & Testing](docs/DEVELOPMENT.md)
- [Changelog](CHANGELOG.md)

---

## License

This project is licensed under the MIT Open Source License.
