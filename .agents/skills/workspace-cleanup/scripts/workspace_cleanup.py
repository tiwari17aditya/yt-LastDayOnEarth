"""Workspace cleanup utility for LastDayOnEarth.

Safely discovers and removes unnecessary/unwanted local files (one-time tests,
temporary uploads, intermediate renders, scratch logs, and exact content
duplicates) while strictly preserving generated sample data, tracked Git files,
core assets, configuration, and pipeline ledgers.

Default mode is dry-run; pass ``--apply`` to perform deletions.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Optional

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:
    from src.logging_config import get_logger

    logger = get_logger(component="WorkspaceCleanup")
except Exception:  # pragma: no cover - fallback when invoked outside repo env
    import logging

    logger = logging.getLogger("WorkspaceCleanup")


# Exact relative directory prefixes (POSIX style) that must NEVER be deleted.
PROTECTED_DIR_PREFIXES: tuple[str, ...] = (
    ".git/",
    ".github/",
    ".agents/",
    ".venv/",
    "venv/",
    "assets/",
    "config/",
    "data/samples/",
    "data/thumbnails/",
    "data/endscreens/",
    "docs/",
    "reports/",
    "scripts/",
    "src/",
    "tests/",
)

# Exact relative file paths (POSIX style) that must NEVER be deleted.
PROTECTED_EXACT_FILES: frozenset[str] = frozenset(
    {
        "temp/quota_cooldown.json",
        "output/growth_audit_report.md",
    }
)

# Relative glob patterns in output/ (and general sample protection) that are preserved.
PRESERVED_SAMPLE_PATTERNS: tuple[str, ...] = (
    "data/samples/*",
    "data/samples/**",
    "*sample*",
    "*review*",
)

# Extensions treated as stray temporary uploads/media if sitting directly in repo root.
STRAY_ROOT_EXTENSIONS: frozenset[str] = frozenset(
    {".mp4", ".mkv", ".mov", ".avi", ".webm", ".mp3", ".wav", ".ogg", ".m4a", ".tmp", ".log", ".bin"}
)

ONE_TIME_SCRIPT_EXTENSIONS: frozenset[str] = frozenset({".py", ".ps1", ".sh", ".bat"})
TEMP_MEDIA_EXTENSIONS: frozenset[str] = frozenset(
    {".mp4", ".mkv", ".mov", ".avi", ".webm", ".mp3", ".wav", ".ogg", ".m4a", ".ass", ".srt", ".bin", ".jpg", ".jpeg", ".png"}
)


@dataclass(frozen=True)
class CleanupCandidate:
    """Represents a single file flagged for potential cleanup."""

    rel_path: str
    category: str
    reason: str
    size_bytes: int
    duplicate_of: Optional[str] = None


@dataclass
class ScanReport:
    """Aggregated dry-run or execution report for workspace cleanup."""

    repo_root: str
    dry_run: bool
    candidates: list[CleanupCandidate]
    preserved_samples: list[str]
    deleted_paths: list[str]
    errors: list[dict[str, str]]

    @property
    def total_bytes(self) -> int:
        return sum(c.size_bytes for c in self.candidates)


def _to_posix_rel(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _load_git_tracked_files(root: Path) -> set[str]:
    """Returns POSIX relative paths of Git-tracked files, or empty set if unavailable."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-files"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        if proc.returncode != 0:
            return set()
        return {line.strip().replace("\\", "/") for line in proc.stdout.splitlines() if line.strip()}
    except Exception:
        return set()


def _matches_any_glob(rel_path: str, patterns: Iterable[str]) -> bool:
    low = rel_path.lower()
    name_low = Path(rel_path).name.lower()
    for pat in patterns:
        p = pat.lower().replace("\\", "/")
        if fnmatch.fnmatch(low, p) or fnmatch.fnmatch(name_low, p):
            return True
    return False


def is_protected_path(
    rel_path: str,
    tracked_files: set[str],
    extra_excludes: Iterable[str] = (),
) -> tuple[bool, Optional[str]]:
    """Determines whether a relative path must be strictly preserved."""
    norm = rel_path.replace("\\", "/").lstrip("./")

    if norm in tracked_files:
        return True, "git_tracked"
    if norm in PROTECTED_EXACT_FILES:
        return True, "protected_state_file"
    if norm.startswith(".env"):
        return True, "env_file"
    for prefix in PROTECTED_DIR_PREFIXES:
        if norm.startswith(prefix):
            return True, f"protected_dir:{prefix.rstrip('/')}"
    if norm.startswith("data/") and "/" not in norm[len("data/") :] and norm.endswith(".json"):
        return True, "pipeline_ledger"
    if _matches_any_glob(norm, PRESERVED_SAMPLE_PATTERNS):
        return True, "generated_sample_data"
    if extra_excludes and _matches_any_glob(norm, extra_excludes):
        return True, "user_excluded"
    return False, None


def compute_sha256(file_path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Computes SHA-256 digest of a file using buffered reads."""
    digest = hashlib.sha256()
    with open(file_path, "rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _classify_temp_file(rel_path: str, file_path: Path) -> tuple[str, str]:
    name_low = file_path.name.lower()
    suffix = file_path.suffix.lower()
    if suffix in ONE_TIME_SCRIPT_EXTENSIONS:
        return "one_time_test_script", "Ad-hoc test or diagnostic script in temp/"
    if suffix == ".log" or name_low.endswith("_backup.json"):
        return "temp_logs_and_backups", "Scratch log or backup artifact in temp/"
    if suffix in TEMP_MEDIA_EXTENSIONS or file_path.stat().st_size == 0:
        return "temp_media_and_renders", "Intermediate render, frame dump, or scratch media in temp/"
    return "temp_scratch", "Temporary scratch file in temp/"


def _collect_protected_sample_files(root: Path) -> list[str]:
    samples: list[str] = []
    for base_name in ("data/samples", "output"):
        base_dir = root / base_name
        if not base_dir.exists():
            continue
        for item in sorted(base_dir.rglob("*")):
            if not item.is_file():
                continue
            rel = _to_posix_rel(item, root)
            if base_name == "data/samples" or _matches_any_glob(rel, PRESERVED_SAMPLE_PATTERNS):
                samples.append(rel)
    return samples


def scan_workspace(
    repo_root: Path = REPO_ROOT,
    include_caches: bool = False,
    log_retention_days: int = 14,
    extra_excludes: Iterable[str] = (),
) -> ScanReport:
    """Scans the repository for cleanable clutter and exact duplicates."""
    root = repo_root.resolve()
    tracked_files = _load_git_tracked_files(root)
    excludes = tuple(extra_excludes)
    candidates_by_path: dict[str, CleanupCandidate] = {}

    def _add_candidate(path: Path, category: str, reason: str, duplicate_of: Optional[str] = None) -> None:
        rel = _to_posix_rel(path, root)
        protected, _ = is_protected_path(rel, tracked_files, excludes)
        if protected or rel in candidates_by_path:
            return
        try:
            size = path.stat().st_size
        except OSError:
            return
        candidates_by_path[rel] = CleanupCandidate(
            rel_path=rel,
            category=category,
            reason=reason,
            size_bytes=size,
            duplicate_of=duplicate_of,
        )

    # 1. Repository root stray temporary uploads/media (non-recursive)
    for item in sorted(root.iterdir()):
        if item.is_file() and item.suffix.lower() in STRAY_ROOT_EXTENSIONS:
            _add_candidate(
                item,
                category="stray_root_upload",
                reason="Untracked temporary media/log file in repository root",
            )

    # 2. temp/ directory (one-time scripts, intermediate renders, scratch logs)
    temp_dir = root / "temp"
    if temp_dir.exists():
        for item in sorted(temp_dir.rglob("*")):
            if item.is_file():
                rel = _to_posix_rel(item, root)
                protected, _ = is_protected_path(rel, tracked_files, excludes)
                if not protected:
                    cat, reason = _classify_temp_file(rel, item)
                    _add_candidate(item, category=cat, reason=reason)

    # 3. Redundant/intermediate outputs in output/, data/output/, data/zone_splits/, data/shorts/
    for target_rel in ("output", "data/output", "data/zone_splits"):
        target_dir = root / target_rel
        if target_dir.exists():
            for item in sorted(target_dir.rglob("*")):
                if item.is_file():
                    _add_candidate(
                        item,
                        category="redundant_output_artifact",
                        reason=f"Non-sample intermediate or processed artifact in {target_rel}/",
                    )

    shorts_dir = root / "data/shorts"
    if shorts_dir.exists():
        for item in sorted(shorts_dir.rglob("*")):
            if item.is_file() and item.name.lower().startswith("demo_frame_"):
                _add_candidate(
                    item,
                    category="one_time_test_frame",
                    reason="One-time preview frame in data/shorts/",
                )

    # 4. Optional Python caches & aged logs
    if include_caches:
        for cache_dir_name in (".pytest_cache",):
            cache_dir = root / cache_dir_name
            if cache_dir.exists():
                for item in sorted(cache_dir.rglob("*")):
                    if item.is_file():
                        _add_candidate(item, category="cache", reason=f"Cache file in {cache_dir_name}/")

        for pycache in sorted(root.rglob("__pycache__")):
            if ".venv" in pycache.parts or "venv" in pycache.parts:
                continue
            for item in sorted(pycache.rglob("*")):
                if item.is_file():
                    _add_candidate(item, category="cache", reason="Python bytecode cache (__pycache__)")

        logs_dir = root / "logs"
        if logs_dir.exists() and log_retention_days >= 0:
            cutoff = time.time() - (log_retention_days * 86400)
            for item in sorted(logs_dir.rglob("*")):
                if item.is_file():
                    try:
                        if item.stat().st_mtime < cutoff:
                            _add_candidate(
                                item,
                                category="aged_log",
                                reason=f"Log file older than {log_retention_days} day(s)",
                            )
                    except OSError:
                        pass

    # 5. Exact SHA-256 duplicate detection across cleanable workspaces + protected reference pools
    # Group candidate/non-protected files and protected reference files by exact byte size first.
    scan_roots_for_dups = (
        root / "temp",
        root / "output",
        root / "data/output",
        root / "data/shorts",
        root / "data/zone_splits",
        root / "data/samples",
        root / "assets",
        root / "config/audio",
    )
    files_by_size: dict[int, list[Path]] = {}
    seen_paths: set[Path] = set()
    for d in scan_roots_for_dups:
        if not d.exists():
            continue
        for item in d.rglob("*"):
            if not item.is_file():
                continue
            resolved = item.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            try:
                sz = resolved.stat().st_size
            except OSError:
                continue
            if sz == 0:
                continue
            files_by_size.setdefault(sz, []).append(resolved)

    for sz, group in files_by_size.items():
        if len(group) < 2:
            continue
        by_hash: dict[str, list[Path]] = {}
        for fpath in group:
            try:
                h = compute_sha256(fpath)
                by_hash.setdefault(h, []).append(fpath)
            except OSError:
                continue

        for h, dup_paths in by_hash.items():
            if len(dup_paths) < 2:
                continue
            # Prefer keeping protected files first, otherwise shallowest/newest path.
            def _keep_priority(p: Path) -> tuple[int, int, float, str]:
                rel = _to_posix_rel(p, root)
                prot, _ = is_protected_path(rel, tracked_files, excludes)
                mtime = p.stat().st_mtime
                return (0 if prot else 1, len(p.parts), -mtime, rel)

            ordered = sorted(dup_paths, key=_keep_priority)
            canonical = ordered[0]
            canonical_rel = _to_posix_rel(canonical, root)

            for redundant in ordered[1:]:
                red_rel = _to_posix_rel(redundant, root)
                prot, _ = is_protected_path(red_rel, tracked_files, excludes)
                if prot:
                    continue
                if red_rel in candidates_by_path:
                    existing = candidates_by_path[red_rel]
                    candidates_by_path[red_rel] = CleanupCandidate(
                        rel_path=existing.rel_path,
                        category=existing.category,
                        reason=f"{existing.reason}; exact duplicate of {canonical_rel}",
                        size_bytes=existing.size_bytes,
                        duplicate_of=canonical_rel,
                    )
                else:
                    _add_candidate(
                        redundant,
                        category="duplicate_file",
                        reason=f"Exact SHA-256 duplicate of {canonical_rel}",
                        duplicate_of=canonical_rel,
                    )

    candidates = sorted(candidates_by_path.values(), key=lambda c: (-c.size_bytes, c.rel_path))
    preserved_samples = _collect_protected_sample_files(root)
    return ScanReport(
        repo_root=str(root),
        dry_run=True,
        candidates=candidates,
        preserved_samples=preserved_samples,
        deleted_paths=[],
        errors=[],
    )


def execute_cleanup(report: ScanReport, apply: bool = False) -> ScanReport:
    """Deletes flagged candidates only when ``apply=True``; otherwise returns dry-run report."""
    if not apply:
        return report

    root = Path(report.repo_root).resolve()
    tracked_files = _load_git_tracked_files(root)
    deleted: list[str] = []
    errors: list[dict[str, str]] = []

    for candidate in report.candidates:
        target = (root / candidate.rel_path).resolve()
        try:
            # Path containment & protection defense-in-depth before unlink
            target.relative_to(root)
            protected, prot_reason = is_protected_path(candidate.rel_path, tracked_files)
            if protected:
                raise PermissionError(f"Refusing to delete protected path ({prot_reason}): {candidate.rel_path}")
            if target.exists() and target.is_file():
                target.unlink()
                deleted.append(candidate.rel_path)
        except Exception as exc:
            err = {
                "operation": "delete_cleanup_candidate",
                "component": "WorkspaceCleanup",
                "file": candidate.rel_path,
                "root_cause": str(exc),
                "recovery_action": "Verify file permissions and exclusion rules before retrying.",
                "status": "FAILED",
            }
            errors.append(err)
            logger.error(f"Failed deleting {candidate.rel_path}: {exc}", extra_data=err)

    # Prune empty directories under temp/ and data/zone_splits/ only
    for prune_rel in ("temp", "data/zone_splits"):
        prune_dir = root / prune_rel
        if not prune_dir.exists():
            continue
        for sub in sorted(prune_dir.rglob("*"), key=lambda p: len(p.parts), reverse=True):
            if sub.is_dir():
                try:
                    if not any(sub.iterdir()):
                        sub.rmdir()
                except OSError:
                    pass

    logger.info(
        "Workspace cleanup completed",
        extra_data={"deleted_count": len(deleted), "error_count": len(errors)},
    )
    return ScanReport(
        repo_root=report.repo_root,
        dry_run=False,
        candidates=report.candidates,
        preserved_samples=report.preserved_samples,
        deleted_paths=deleted,
        errors=errors,
    )


def _format_bytes(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.2f} {unit}" if unit != "B" else f"{size} B"
        size /= 1024.0
    return f"{size:.2f} GB"


def _print_human_report(report: ScanReport) -> None:
    mode = "DRY-RUN PREVIEW" if report.dry_run else "CLEANUP EXECUTED"
    print("=" * 72)
    print(f"LastDayOnEarth Workspace Cleanup ({mode})")
    print("=" * 72)
    print(f"Repository Root    : {report.repo_root}")
    print(f"Candidate Files    : {len(report.candidates)}")
    print(f"Reclaimable Space  : {_format_bytes(report.total_bytes)}")
    print(f"Preserved Samples  : {len(report.preserved_samples)} file(s)")

    by_cat: dict[str, list[CleanupCandidate]] = {}
    for c in report.candidates:
        by_cat.setdefault(c.category, []).append(c)

    if by_cat:
        print("\nBreakdown by Category:")
        for cat, items in sorted(by_cat.items()):
            cat_bytes = sum(i.size_bytes for i in items)
            print(f"  - {cat:<26} {len(items):>4} file(s)  ({_format_bytes(cat_bytes)})")

        print("\nTop Largest Candidates:")
        for c in report.candidates[:20]:
            dup_tag = f" [DUP of {c.duplicate_of}]" if c.duplicate_of else ""
            print(f"  [{_format_bytes(c.size_bytes):>10}] {c.rel_path} ({c.category}){dup_tag}")
        if len(report.candidates) > 20:
            print(f"  ... and {len(report.candidates) - 20} more file(s)")

    if report.preserved_samples:
        print("\nSample Data Preserved:")
        for s in report.preserved_samples:
            print(f"  [KEEP] {s}")

    if not report.dry_run:
        print(f"\nDeleted Files      : {len(report.deleted_paths)}")
        print(f"Errors             : {len(report.errors)}")
    else:
        print("\nNo files were deleted. Re-run with --apply after confirming the list above.")
    print("=" * 72)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Safe workspace cleanup utility for LastDayOnEarth")
    parser.add_argument("--apply", action="store_true", help="Actually delete flagged files (default is dry-run)")
    parser.add_argument("--include-caches", action="store_true", help="Include __pycache__, .pytest_cache, and aged logs")
    parser.add_argument("--log-retention-days", type=int, default=14, help="Age threshold for logs when --include-caches is set")
    parser.add_argument("--exclude", action="append", default=[], help="Additional glob pattern(s) to preserve")
    parser.add_argument("--json", action="store_true", help="Output report as JSON")
    args = parser.parse_args(argv)

    scan = scan_workspace(
        repo_root=REPO_ROOT,
        include_caches=args.include_caches,
        log_retention_days=args.log_retention_days,
        extra_excludes=args.exclude,
    )
    final_report = execute_cleanup(scan, apply=args.apply)

    if args.json:
        payload = {
            "repo_root": final_report.repo_root,
            "dry_run": final_report.dry_run,
            "candidate_count": len(final_report.candidates),
            "total_bytes": final_report.total_bytes,
            "preserved_samples": final_report.preserved_samples,
            "candidates": [asdict(c) for c in final_report.candidates],
            "deleted_paths": final_report.deleted_paths,
            "errors": final_report.errors,
        }
        print(json.dumps(payload, indent=2))
    else:
        _print_human_report(final_report)

    return 1 if final_report.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
