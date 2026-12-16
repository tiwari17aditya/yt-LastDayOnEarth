---
name: workspace-cleanup
description: >-
  Manual workspace cleanup workflow for LastDayOnEarth. Scans for and removes
  unnecessary/unwanted files (one-time test scripts, temporary uploads,
  intermediate renders, scratch logs, and content duplicates) while strictly
  preserving generated sample data, core source code, assets, and ledgers.
  Use when the user asks to run /workspace-cleanup or clean up temporary,
  redundant, or duplicate files in the local repository.
---

# Workspace Cleanup (`/workspace-cleanup`)

Safely reclaims disk space and clears local clutter in `LastDayOnEarth` without touching generated sample data, project source code, or channel ledgers.

> [!CAUTION]
> **Dry-Run First & Explicit Confirmation Required (`User Rule 9`)**:
> Never execute deletion (`--apply`) before running a dry-run scan, presenting the grouped list of candidate files and total reclaimable size to the user, and receiving explicit confirmation.

---

## Preservation Guarantees (Never Deleted)

The cleanup scanner enforces a strict allowlist and refuses to delete:
1. **Generated Sample Data**: `data/samples/**` and sample/review artifacts in `output/` (`*sample*`, `*review*`, `growth_audit_report.md`).
2. **Core Assets & Config**: `assets/**`, `config/**` (music library, fonts, OAuth files).
3. **Channel & Pipeline Ledgers / Reports**: `data/*.json`, `data/thumbnails/**`, `data/endscreens/**`, `reports/**`.
4. **Tracked Project Files & Code**: Anything tracked by Git (`git ls-files`), `src/**`, `tests/**`, `scripts/**`, `docs/**`, `.github/**`, `.agents/**`, `.env*`.
5. **Active Runtime Cooldown State**: `temp/quota_cooldown.json`.

---

## 3-Phase Cleanup Procedure

### Phase 1 — Dry-Run Inventory & Duplicate Scan
Run the helper script in default dry-run mode:
```bash
python .agents/skills/workspace-cleanup/scripts/workspace_cleanup.py
```

Optional flags:
- `--include-caches` — also include `__pycache__/`, `.pytest_cache/`, and old rotated `logs/` entries.
- `--log-retention-days 14` — age threshold (in days) when `--include-caches` is enabled (default: `14`).
- `--json` — print machine-readable JSON inventory.

What this scans and classifies:
1. **One-Time Tests & Scratch Scripts** (`temp/*.py`, `temp/*.ps1`, `temp/mock_video*`, `temp/test.*`, `temp/extracted_frame_*`, `temp/preview_*`, `temp/user_vid_*`).
2. **Temporary Media & Intermediate Renders** (`temp/*.mp4`, `temp/*.m4a`, `temp/*.wav`, `temp/*.mp3`, `temp/*.ass`, `temp/*.srt`, `temp/*.bin`, non-sample processed renders in `output/`, `data/output/`, `data/zone_splits/`, and `data/shorts/demo_frame_*`).
3. **Temporary Uploads & Stray Root Media** (untracked `*.ogg`, `*.mp4`, `*.wav`, `*.mp3`, `*.tmp`, `*.log` at the repository root).
4. **Logs, Backups & Redundant Data** (`temp/*.log`, `temp/*_backup.json`, empty 0-byte scratch files).
5. **Exact Content Duplicates (SHA-256)** — groups files by byte size, hashes collisions, keeps protected/canonical copies, and flags redundant copies in cleanable folders.

---

### Phase 2 — Review & User Confirmation
Present a clear summary grouped by category with:
- Total candidate file count and total reclaimable disk space (MB / GB).
- Exact breakdown of **preserved sample data** (`data/samples/`, `*sample*` / `*Review*` in `output/`).
- Top largest files and any detected duplicate pairs.

Ask the user for explicit confirmation (or whether to exclude specific files/categories with `--exclude <pattern>`).

---

### Phase 3 — Execute Approved Cleanup & Verify
Once the user confirms, run with `--apply`:
```bash
python .agents/skills/workspace-cleanup/scripts/workspace_cleanup.py --apply
```
Verify afterward:
1. Re-run `python .agents/skills/workspace-cleanup/scripts/workspace_cleanup.py` to confirm `0` removable candidates remain (or only excluded items).
2. Confirm `data/samples/` and `output/*sample*` / `*Review*` files are intact.
3. Run `pytest` if any scripts or tests were touched.
