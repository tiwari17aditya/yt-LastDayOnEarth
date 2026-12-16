"""Unit tests for the /workspace-cleanup skill helper script."""

import importlib.util
from pathlib import Path

MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / ".agents"
    / "skills"
    / "workspace-cleanup"
    / "scripts"
    / "workspace_cleanup.py"
)
SPEC = importlib.util.spec_from_file_location("workspace_cleanup", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
workspace_cleanup = importlib.util.module_from_spec(SPEC)
import sys

sys.modules["workspace_cleanup"] = workspace_cleanup
SPEC.loader.exec_module(workspace_cleanup)


def _write(path: Path, content: bytes = b"payload") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_preserves_sample_data_and_core_assets(tmp_path: Path) -> None:
    # Protected sample data & core files
    sample_a = _write(tmp_path / "data/samples/hinglish_voice_pure_60s.mp3", b"sample-audio-bytes")
    sample_out = _write(tmp_path / "output/sample_intro_option_a_bumper.mp4", b"sample-video-bytes")
    review_out = _write(tmp_path / "output/Last_Day_On_Earth_Review.mp4", b"review-video-bytes")
    growth_rpt = _write(tmp_path / "output/growth_audit_report.md", b"# growth")
    ledger = _write(tmp_path / "data/series_tracker.json", b"{}")
    cooldown = _write(tmp_path / "temp/quota_cooldown.json", b"{}")
    asset = _write(tmp_path / "assets/audio/intros/intro.mp3", b"intro-bytes")
    core_src = _write(tmp_path / "src/main.py", b"print('ok')")

    # Removable clutter
    one_time = _write(tmp_path / "temp/check_keys.py", b"print('test')")
    stray_root = _write(tmp_path / "WhatsApp Ptt.ogg", b"voice-note")
    non_sample_out = _write(tmp_path / "output/Episode_Processed_16122026.mp4", b"processed-vid")
    zone_split = _write(tmp_path / "data/zone_splits/ep1_rendered.mp4", b"zone-vid")
    demo_frame = _write(tmp_path / "data/shorts/demo_frame_05s.jpg", b"jpg-bytes")
    real_short = _write(tmp_path / "data/shorts/short_ep175.mp4", b"short-vid")

    report = workspace_cleanup.scan_workspace(repo_root=tmp_path)
    candidate_paths = {c.rel_path for c in report.candidates}

    assert candidate_paths == {
        "temp/check_keys.py",
        "WhatsApp Ptt.ogg",
        "output/Episode_Processed_16122026.mp4",
        "data/zone_splits/ep1_rendered.mp4",
        "data/shorts/demo_frame_05s.jpg",
    }

    # Verify dry-run does not delete anything
    dry_res = workspace_cleanup.execute_cleanup(report, apply=False)
    assert dry_res.deleted_paths == []
    assert one_time.exists()

    # Apply cleanup and verify only candidates are deleted while samples & core remain
    applied = workspace_cleanup.execute_cleanup(report, apply=True)
    assert set(applied.deleted_paths) == candidate_paths
    assert applied.errors == []

    for preserved in (sample_a, sample_out, review_out, growth_rpt, ledger, cooldown, asset, core_src, real_short):
        assert preserved.exists(), f"Expected preserved path to exist: {preserved}"

    for removed in (one_time, stray_root, non_sample_out, zone_split, demo_frame):
        assert not removed.exists(), f"Expected clutter path to be deleted: {removed}"


def test_duplicate_detection_prefers_protected_sample_and_respects_excludes(tmp_path: Path) -> None:
    identical_bytes = b"identical-media-content-12345"
    sample_file = _write(tmp_path / "data/samples/demo.mp3", identical_bytes)
    dup_in_temp = _write(tmp_path / "temp/demo_copy.mp3", identical_bytes)
    dup_in_shorts = _write(tmp_path / "data/shorts/copied_demo.mp3", identical_bytes)
    excluded_file = _write(tmp_path / "temp/keep_me_manual.py", b"keep")

    report = workspace_cleanup.scan_workspace(
        repo_root=tmp_path,
        extra_excludes=["*keep_me_manual*"],
    )
    by_path = {c.rel_path: c for c in report.candidates}

    assert "data/samples/demo.mp3" not in by_path
    assert "temp/keep_me_manual.py" not in by_path
    assert by_path["temp/demo_copy.mp3"].duplicate_of == "data/samples/demo.mp3"
    assert by_path["data/shorts/copied_demo.mp3"].duplicate_of == "data/samples/demo.mp3"
    assert sample_file.exists()
    assert dup_in_temp.exists()
    assert dup_in_shorts.exists()
    assert excluded_file.exists()
