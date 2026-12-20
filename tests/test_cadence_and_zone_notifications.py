"""Tests for weekday/weekend slot isolation (vs Shorts/Zones) and Zone publishing/weekly/monthly emails."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

try:
    from zoneinfo import ZoneInfo
    IST = ZoneInfo("Asia/Kolkata")
except Exception:
    IST = timezone(timedelta(hours=5, minutes=30))

import yaml

from src.config import get_settings
from src.notifications.email_client import EmailNotifier
from src.notifications.gmail_client import GmailNotifier
from src.notifications.report_generator import BaseReportGenerator, WeeklyReportGenerator
from src.processor.zone_runner import ZoneCronRunner
from src.publisher.queue_manager import PublishingQueueManager


def test_longform_slots_not_blocked_by_plus18h_shorts_or_zone_cuts(tmp_path):
    """Ensure 2/weekday and 3/weekend main slots stay intact even with +18h Shorts & Zone uploads queued."""
    qfile = tmp_path / "publishing_queue.json"
    mgr = PublishingQueueManager(queue_file=qfile, min_lead_time_minutes=10)

    # Monday 10:00 AM IST (04:30 UTC)
    mon_morning = datetime(2026, 12, 14, 4, 30, tzinfo=timezone.utc)
    ep1_slot = mgr.get_next_slot(reference_time=mon_morning, slot_scope="episode")
    assert ep1_slot.astimezone(IST).hour == 15  # 3:00 PM IST Mon

    mgr.add_scheduled_video("ep1", "Episode 172 | LDoE #172", 172, ep1_slot, content_type="episode")
    # Enqueue +8h and +18h (next morning 09:00 AM!) Companion Shorts — including legacy content_type="episode" tag
    mgr.add_scheduled_video("sh1", "LOOT! - Ep #172 | LDoE Survival #Shorts", 172, ep1_slot + timedelta(hours=8), content_type="episode")
    mgr.add_scheduled_video("sh2", "CLUTCH! - Ep #172 | LDoE Survival #Shorts", 172, ep1_slot + timedelta(hours=18), content_type="short")
    # Also enqueue a Zone video on Monday off-peak slot
    z1_slot = mgr.get_next_slot(reference_time=mon_morning, slot_scope="zone")
    assert z1_slot.astimezone(IST).hour == 13  # 1:00 PM IST Mon
    mgr.add_scheduled_video("z1", "Bunker Alfa Clear | LDoE", 172, z1_slot, content_type="zone")

    # Next Main Episode MUST still get Monday 07:00 PM (19:00) IST, NOT skip to Tuesday!
    ep2_slot = mgr.get_next_slot(reference_time=mon_morning, slot_scope="episode")
    ep2_ist = ep2_slot.astimezone(IST)
    assert ep2_ist.day == 14
    assert ep2_ist.hour == 19

    # Weekend check (Saturday 19 Dec 2026): must allocate all 3 slots (11:00, 16:00, 20:00)
    sat_morning = datetime(2026, 12, 19, 2, 30, tzinfo=timezone.utc)
    s1 = mgr.get_next_slot(reference_time=sat_morning, slot_scope="episode")
    assert (s1.astimezone(IST).day, s1.astimezone(IST).hour) == (19, 11)
    mgr.add_scheduled_video("sat1", "Ep 180", 180, s1, content_type="episode")
    mgr.add_scheduled_video("sat1_sh2", "Sat Short #Shorts", 180, s1 + timedelta(hours=18), content_type="short")

    s2 = mgr.get_next_slot(reference_time=sat_morning, slot_scope="episode")
    assert (s2.astimezone(IST).day, s2.astimezone(IST).hour) == (19, 16)
    mgr.add_scheduled_video("sat2", "Ep 181", 181, s2, content_type="episode")

    s3 = mgr.get_next_slot(reference_time=sat_morning, slot_scope="episode")
    assert (s3.astimezone(IST).day, s3.astimezone(IST).hour) == (19, 20)


def test_zone_published_notifications_gmail_and_smtp_and_runner():
    """Verify GmailNotifier, EmailNotifier, and ZoneCronRunner send dedicated [ZONE] emails."""
    gmail = GmailNotifier(recipients=["user@example.com"], sender="bot@example.com")
    dispatched = []
    with (
        patch.object(gmail, "connect"),
        patch.object(gmail, "_dispatch", side_effect=lambda s, b: dispatched.append((s, b))),
    ):
        gmail.service = MagicMock()
        gmail.send_zone_published_notification(
            zone_name="Bunker Alfa",
            video_title="Bunker Alfa Clear | LDoE #176",
            youtube_url="https://youtu.be/ZONE_VID",
            processing_date="20/12/2026",
            details={
                "duration_seconds": 142.0,
                "playlist_title": "Last Day on Earth: Survival — Bunker Alfa",
                "scheduled_release": "20 Dec 2026, 01:00 PM IST",
                "short_youtube_url": "https://youtu.be/ZONE_SH",
            },
        )
    assert len(dispatched) == 1
    assert "[ZONE]" in dispatched[0][0]
    assert "Bunker Alfa" in dispatched[0][0]
    assert "https://youtu.be/ZONE_SH" in dispatched[0][1]

    smtp = EmailNotifier(host="smtp.test", port=587, user="u", password="p", recipients=["user@example.com"])
    with patch.object(smtp, "_send_email") as mock_smtp_send:
        smtp.send_zone_published_notification("Abandoned Factory", "Factory Run", "https://youtu.be/F1", "20/12/2026")
        assert "[ZONE]" in mock_smtp_send.call_args.args[0]

    runner = ZoneCronRunner(settings=get_settings())
    mock_notifier = MagicMock()
    with patch.object(runner, "_get_notifier", return_value=mock_notifier):
        runner._notify_zone_published(
            file_name="rec.mp4",
            results=[
                {
                    "zone_name": "Bunker Alfa",
                    "title": "Bunker Alfa Clear",
                    "youtube_url": "https://youtu.be/Z1",
                    "duration": 180.0,
                    "playlist_title": "Last Day on Earth: Survival — Bunker Alfa",
                    "shorts": [{"youtube_url": "https://youtu.be/ZS1"}],
                }
            ],
        )
    mock_notifier.send_zone_published_notification.assert_called_once()


def test_weekly_and_monthly_reports_separate_for_main_and_zone(tmp_path):
    """Verify WeeklyReportGenerator generates and emails separate Main vs Zone Weekly & Monthly reports."""
    now_iso = datetime.now(timezone.utc).isoformat()
    main_hist = tmp_path / "history.json"
    zone_hist = tmp_path / "zone_history.json"
    queue_file = tmp_path / "queue.json"

    main_hist.write_text(json.dumps([{"job_id": "m1", "timestamp": now_iso, "input_filename": "ep1.mp4", "output_filename": "ep1_out.mp4", "status": "SUCCESS", "youtube_url": "https://youtu.be/M1", "details": {"duration_seconds": 600}}]), encoding="utf-8")
    zone_hist.write_text(
        json.dumps([
            {
                "job_id": "z1",
                "timestamp": now_iso,
                "input_filename": "rec.mp4",
                "output_filename": "1_zone_cuts",
                "status": "SUCCESS",
                "youtube_url": "https://youtu.be/Z1",
                "details": {
                    "zones": [
                        {
                            "zone_name": "Bunker Alfa",
                            "title": "Bunker Alfa Clear",
                            "duration": 240.0,
                            "youtube_url": "https://youtu.be/Z1",
                            "video_id": "Z1",
                            "playlist_title": "Last Day on Earth: Survival — Bunker Alfa",
                            "shorts": [{"video_id": "ZS1", "youtube_url": "https://youtu.be/ZS1"}],
                        }
                    ]
                },
            }
        ]),
        encoding="utf-8",
    )
    queue_file.write_text(json.dumps({"queue": []}), encoding="utf-8")

    gen = WeeklyReportGenerator(
        history_file=main_hist,
        reports_dir=tmp_path / "weekly",
        zone_history_file=zone_hist,
        queue_file=queue_file,
    )
    assert isinstance(gen, BaseReportGenerator)

    with patch("src.notifications.report_generator.ChannelGrowthMonitor") as mock_mon:
        mock_mon.return_value.compile_digest.return_value = {"error": "offline"}
        z_weekly = gen.compile_summary(period="weekly", scope="zone")
        z_monthly = gen.compile_summary(period="monthly", scope="zone")
        m_monthly = gen.compile_summary(period="monthly", scope="main")

    assert z_weekly["scope"] == "zone" and z_weekly["days_analyzed"] == 7
    assert z_monthly["period"] == "monthly" and z_monthly["days_analyzed"] == 30
    assert z_weekly["pipeline_metrics"]["successful_published"] == 1
    assert z_weekly["pipeline_metrics"]["companion_shorts_count"] == 1
    assert m_monthly["scope"] == "main" and m_monthly["period"] == "monthly"

    md_zw = gen.generate_markdown_report(z_weekly, output_path=tmp_path / "z_weekly.md")
    assert "Zone Splitter Pipeline" in md_zw.read_text(encoding="utf-8")

    sent_subjects = []
    fake_settings = get_settings()
    fake_settings.gmail.recipients = ["test@example.com"]
    with (
        patch("src.notifications.report_generator.get_settings", return_value=fake_settings),
        patch("src.notifications.report_generator.GmailNotifier.send_digest_email", side_effect=lambda subject, **kw: sent_subjects.append(subject) or True),
    ):
        assert gen.send_report(z_weekly) is True
        assert gen.send_report(z_monthly) is True
        assert gen.send_report(m_monthly) is True

    assert "[WEEKLY REPORT] [ZONE]" in sent_subjects[0]
    assert "[MONTHLY REPORT] [ZONE]" in sent_subjects[1]
    assert "[MONTHLY REPORT]" in sent_subjects[2] and "[ZONE]" not in sent_subjects[2]


def test_weekly_report_workflow_includes_monthly_and_both_scopes():
    """Verify .github/workflows/weekly_report.yml runs weekly + monthly and emails both Main & Zone."""
    wf = yaml.safe_load(Path(".github/workflows/weekly_report.yml").read_text(encoding="utf-8"))
    on_block = wf.get("on") or wf.get(True)
    crons = {c["cron"] for c in on_block["schedule"]}
    assert "0 9 * * 0" in crons
    assert "0 10 1 * *" in crons
    run_cmd = wf["jobs"]["weekly-report"]["steps"][3]["run"]
    assert "--scope" in run_cmd
    assert "--period" in run_cmd


def test_resilient_notifier_and_drive_cron_smtp_fallback_on_oauth_expiry(tmp_path):
    """When Gmail OAuth expires (service=None), ResilientNotifier & drive-cron dispatch alert via SMTP."""
    from src.exceptions import IngestionError
    from src.main import ResilientNotifier, run_drive_cron

    primary = MagicMock(spec=GmailNotifier)
    primary.service = None
    fallback = MagicMock(spec=EmailNotifier)
    notifier = ResilientNotifier(primary=primary, fallback=fallback)

    notifier.send_failure_notification("Drive OAuth", {"root_cause": "invalid_grant"})
    fallback.send_failure_notification.assert_called_once()

    # Also verify drive-cron invokes failure notification on IngestionError instead of failing silently
    fake_settings = get_settings()
    fake_settings.processing.temp_dir = tmp_path / "temp"
    with (
        patch("src.main.get_settings", return_value=fake_settings),
        patch("src.main.ProcessingLock") as mock_lock,
        patch("src.main.GoogleDriveClient") as mock_drive_cls,
        patch("src.main.get_notifier", return_value=notifier),
    ):
        mock_lock.return_value.acquire.return_value = True
        mock_drive_cls.return_value.connect.side_effect = IngestionError(
            operation="connect",
            root_cause="invalid_grant: Token expired",
            recovery_action="Run scripts/setup_google_auth.py",
        )
        rc = run_drive_cron(dry_run=True)

    assert rc == 1
    assert fallback.send_failure_notification.call_count == 2

    # Confirm workflows propagate SMTP secrets cleanly for OAuth-down emergency alerts
    for wf_path in (".github/workflows/scheduled_pipeline.yml", ".github/workflows/zone_splitter_pipeline.yml"):
        wf_text = Path(wf_path).read_text(encoding="utf-8")
        assert "SMTP_HOST" in wf_text and "SMTP_PASSWORD" in wf_text
