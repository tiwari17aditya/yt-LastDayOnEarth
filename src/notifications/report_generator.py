"""Weekly and periodic pipeline & channel performance report generator."""

import json
from abc import ABC, abstractmethod
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, Any, List, Optional

from src.logging_config import get_logger
from src.config import get_settings
from src.storage.history_tracker import HistoryTracker
from src.analytics.channel_digest import ChannelGrowthMonitor
from src.notifications.gmail_client import GmailNotifier
from src.notifications.email_client import EmailNotifier

logger = get_logger(component="ReportGenerator")


class BaseReportGenerator(ABC):
    """Abstract interface for Main and Zone pipeline periodic (weekly/monthly) reports."""

    @abstractmethod
    def compile_summary(
        self,
        days: Optional[int] = None,
        period: str = "weekly",
        scope: str = "main",
    ) -> Dict[str, Any]:
        """Compile pipeline and YouTube metrics for the requested period and scope."""

    @abstractmethod
    def generate_markdown_report(
        self,
        summary: Dict[str, Any],
        output_path: Optional[Path] = None,
    ) -> Path:
        """Render and persist Markdown report."""

    @abstractmethod
    def generate_html_report(self, summary: Dict[str, Any]) -> str:
        """Render HTML report suitable for Gmail / SMTP dispatch."""

    @abstractmethod
    def send_report(
        self,
        summary: Dict[str, Any],
        recipients: Optional[List[str]] = None,
    ) -> bool:
        """Send compiled periodic report via Gmail API or SMTP fallback."""


class WeeklyReportGenerator(BaseReportGenerator):
    """Aggregates pipeline execution history and channel growth analytics into weekly/monthly reports."""

    def __init__(
        self,
        history_file: Path = Path("data/history.json"),
        reports_dir: Path = Path("reports/weekly"),
        zone_history_file: Optional[Path] = None,
        queue_file: Optional[Path] = None,
    ) -> None:
        self.history_file = history_file
        self.reports_dir = reports_dir
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        self.tracker = HistoryTracker(history_file=self.history_file)
        settings = get_settings()
        self.zone_history_file = zone_history_file or settings.zone_splitting.zone_history_file
        self.queue_file = queue_file or settings.youtube.publishing_queue_file

    def compile_weekly_summary(self, days: int = 7) -> Dict[str, Any]:
        """Backward-compatible wrapper compiling main weekly summary."""
        return self.compile_summary(days=days, period="weekly", scope="main")

    def _collect_zone_entries(self, cutoff_iso: str) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]], float, int, int, int]:
        """Gather standalone zone runs and zone Shorts cleanly from zone_history & queue ledgers."""
        zone_tracker = HistoryTracker(history_file=self.zone_history_file)
        records = [r for r in zone_tracker.load_records() if r.get("timestamp", "") >= cutoff_iso]
        if not records:
            all_z = zone_tracker.load_records()
            records = all_z[-10:] if all_z else []

        zone_items: List[Dict[str, Any]] = []
        errors: List[Dict[str, Any]] = []
        seen_ids: set[str] = set()
        total_dur_sec = 0.0
        total_shorts = 0
        success_jobs = 0
        failed_jobs = 0

        for r in records:
            details = r.get("details", {}) or {}
            status = r.get("status", "UNKNOWN")
            if status == "SUCCESS":
                success_jobs += 1
            else:
                failed_jobs += 1
                errors.append({
                    "job_id": r.get("job_id", ""),
                    "filename": r.get("input_filename", ""),
                    "error": details.get("root_cause") or details.get("error") or "Unknown error",
                    "component": details.get("component", "ZoneCronRunner"),
                    "date": r.get("timestamp", "")[:10],
                })

            zones_list = details.get("zones") or []
            for z in zones_list:
                dur = float(z.get("duration", 0) or 0)
                total_dur_sec += dur
                shorts_list = z.get("shorts") or []
                total_shorts += len(shorts_list)
                vid = str(z.get("video_id", "") or "")
                if vid:
                    seen_ids.add(vid)
                zone_items.append({
                    "job_id": r.get("job_id", ""),
                    "title": z.get("title") or f"{z.get('zone_name', 'Zone')} Cut",
                    "zone_name": z.get("zone_name", "Zone"),
                    "playlist_title": z.get("playlist_title", ""),
                    "input_filename": r.get("input_filename", ""),
                    "status": status,
                    "youtube_url": z.get("youtube_url", "N/A"),
                    "video_id": vid,
                    "date": r.get("timestamp", "")[:10],
                    "scheduled_ist": z.get("scheduled_publish_time_ist", "N/A"),
                    "duration_minutes": round(dur / 60, 1),
                    "shorts_count": len(shorts_list),
                })

        # Also include recent scheduled/published zone items recorded in publishing_queue.json
        if self.queue_file.exists():
            try:
                q_items = json.loads(self.queue_file.read_text(encoding="utf-8")).get("queue", [])
                for q in q_items:
                    ctype = str(q.get("content_type", "") or "").lower()
                    enq = str(q.get("enqueued_at_utc", "") or "")
                    if ctype not in ("zone", "zone_short") or (enq and enq < cutoff_iso):
                        continue
                    vid = str(q.get("video_id", "") or "")
                    if ctype == "zone_short":
                        if vid not in seen_ids:
                            total_shorts += 1
                        continue
                    if vid and vid in seen_ids:
                        continue
                    if vid:
                        seen_ids.add(vid)
                    success_jobs += 1
                    zone_items.append({
                        "job_id": vid,
                        "title": q.get("title", "Zone Video"),
                        "zone_name": q.get("playlist_title", "").split("—")[-1].strip() or "Zone",
                        "playlist_title": q.get("playlist_title", ""),
                        "input_filename": "",
                        "status": "SUCCESS",
                        "youtube_url": q.get("youtube_url", "N/A"),
                        "video_id": vid,
                        "date": enq[:10] or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                        "scheduled_ist": q.get("scheduled_publish_time_ist", "Scheduled"),
                        "duration_minutes": 0.0,
                        "shorts_count": 0,
                    })
            except Exception as q_err:
                logger.warning(f"Could not read zone queue metrics cleanly: {q_err}")

        return zone_items, errors, total_dur_sec, total_shorts, success_jobs, failed_jobs

    def compile_summary(
        self,
        days: Optional[int] = None,
        period: str = "weekly",
        scope: str = "main",
    ) -> Dict[str, Any]:
        """Compile pipeline and YouTube metrics for `weekly`/`monthly` and `main`/`zone` scopes."""
        norm_period = "monthly" if str(period).lower() == "monthly" else "weekly"
        norm_scope = "zone" if str(scope).lower() == "zone" else "main"
        resolved_days = int(days) if days is not None else (30 if norm_period == "monthly" else 7)

        now = datetime.now(timezone.utc)
        cutoff_date = now - timedelta(days=resolved_days)
        cutoff_iso = cutoff_date.isoformat()

        if norm_scope == "zone":
            episodes, errors, total_duration_sec, total_shorts, success_jobs, failed_jobs = self._collect_zone_entries(cutoff_iso)
            total_processed = len(episodes) + failed_jobs
            success_count = len(episodes)
            failed_count = failed_jobs
            success_rate = round((success_count / total_processed * 100), 1) if total_processed > 0 else 100.0
            subtitles_count = success_count
            privacy_count = success_count
        else:
            all_records = self.tracker.load_records()
            period_records = [
                r for r in all_records
                if r.get("timestamp", "") >= cutoff_iso
            ]

            if not period_records and all_records:
                fallback_slice = 30 if norm_period == "monthly" else 7
                period_records = all_records[-fallback_slice:]

            total_processed = len(period_records)
            successful = [r for r in period_records if r.get("status") == "SUCCESS"]
            failed = [r for r in period_records if r.get("status") != "SUCCESS"]
            success_count = len(successful)
            failed_count = len(failed)
            success_rate = round((success_count / total_processed * 100), 1) if total_processed > 0 else 100.0

            episodes = []
            total_duration_sec = 0.0
            subtitles_count = 0
            privacy_count = 0
            total_shorts = 0

            for r in period_records:
                details = r.get("details", {})
                dur = details.get("duration_seconds", 0)
                total_duration_sec += dur
                if details.get("companion_short"):
                    total_shorts += 1
                if details.get("subtitles_burned"):
                    subtitles_count += 1
                if details.get("privacy_redacted"):
                    privacy_count += 1

                title_cands = details.get("title_candidates", {})
                title = (
                    title_cands.get("action_hook")
                    or title_cands.get("primary")
                    or r.get("output_filename")
                    or r.get("input_filename", "LDoE Episode")
                )

                episodes.append({
                    "job_id": r.get("job_id", ""),
                    "title": title,
                    "input_filename": r.get("input_filename", ""),
                    "status": r.get("status", "UNKNOWN"),
                    "youtube_url": r.get("youtube_url", "N/A"),
                    "video_id": r.get("video_id") or details.get("video_id", ""),
                    "date": r.get("timestamp", "")[:10],
                    "duration_minutes": round(dur / 60, 1),
                })

            errors = []
            for r in failed:
                details = r.get("details", {})
                errors.append({
                    "job_id": r.get("job_id", ""),
                    "filename": r.get("input_filename", ""),
                    "error": details.get("root_cause") or details.get("error") or "Unknown error",
                    "component": details.get("component", "Pipeline"),
                    "date": r.get("timestamp", "")[:10],
                })

        # Fetch live YouTube Channel overview & analytics
        yt_metrics = {}
        try:
            monitor = ChannelGrowthMonitor()
            digest = monitor.compile_digest()
            if "error" not in digest:
                yt_metrics = digest
            else:
                logger.warning(f"Could not load YouTube channel metrics: {digest.get('error')}")
        except Exception as ye:
            logger.warning(f"YouTube Analytics fetch skipped during {norm_period} summary: {ye}")

        start_str = cutoff_date.strftime("%Y-%m-%d")
        end_str = now.strftime("%Y-%m-%d")

        return {
            "generated_at": now.isoformat(),
            "period": norm_period,
            "scope": norm_scope,
            "start_date": start_str,
            "end_date": end_str,
            "days_analyzed": resolved_days,
            "pipeline_metrics": {
                "total_processed": total_processed,
                "successful_published": success_count,
                "failed_jobs": failed_count,
                "success_rate_percent": success_rate,
                "total_duration_minutes": round(total_duration_sec / 60, 1),
                "subtitles_burned_count": subtitles_count,
                "privacy_redacted_count": privacy_count,
                "companion_shorts_count": total_shorts,
            },
            "episodes": episodes,
            "errors": errors,
            "youtube_metrics": yt_metrics,
        }

    def generate_markdown_report(self, summary: Dict[str, Any], output_path: Optional[Path] = None) -> Path:
        """Renders formatted Markdown summary and saves to scope/period-specific directory."""
        start_date = summary.get("start_date", "")
        end_date = summary.get("end_date", "")
        period = str(summary.get("period", "weekly")).lower()
        scope = str(summary.get("scope", "main")).lower()
        pipe = summary.get("pipeline_metrics", {})
        episodes = summary.get("episodes", [])
        errors = summary.get("errors", [])
        yt = summary.get("youtube_metrics", {})
        ch = yt.get("channel", {})
        bm = yt.get("benchmarks", {})

        if not output_path:
            if scope == "zone":
                sub_dir = Path("reports/zone_monthly") if period == "monthly" else Path("reports/zone_weekly")
                fname = f"zone_{period}_report_{end_date}.md"
            elif period == "monthly":
                sub_dir = Path("reports/monthly")
                fname = f"monthly_report_{end_date}.md"
            else:
                sub_dir = self.reports_dir
                fname = f"weekly_report_{end_date}.md"
            output_path = sub_dir / fname

        scope_label = "Zone Splitter Pipeline" if scope == "zone" else "Main Series Pipeline"
        period_title = period.capitalize()
        lines = [
            f"# {'🗺️' if scope == 'zone' else '📊'} {period_title} {scope_label} & Channel Report",
            f"**Period**: `{start_date}` to `{end_date}` | **Generated**: `{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`",
            "",
            "## ⚙️ Automated Pipeline Execution Statistics",
            f"- **{'Zone Cuts' if scope == 'zone' else 'Videos'} Processed**: `{pipe.get('total_processed', 0)}`",
            f"- **Successfully Published/Scheduled**: `{pipe.get('successful_published', 0)}`",
            f"- **Companion Shorts**: `{pipe.get('companion_shorts_count', 0)}`",
            f"- **Failed Jobs**: `{pipe.get('failed_jobs', 0)}`",
            f"- **Pipeline Success Rate**: `{pipe.get('success_rate_percent', 100.0)}%`",
            f"- **Total Footage Rendered**: `{pipe.get('total_duration_minutes', 0.0)} mins`",
            "",
        ]

        if ch:
            lines.extend([
                "## 📈 YouTube Channel Health & Growth",
                f"- **Channel Title**: `{ch.get('channel_title', 'LDoE Series')}`",
                f"- **Subscribers**: `{ch.get('subscriber_count', 0):,}`",
                f"- **Total Views**: `{ch.get('total_views', 0):,}`",
                f"- **Total Published Videos**: `{ch.get('total_videos', 0)}`",
                f"- **Algorithmic Health Rating**: `{bm.get('channel_health', 'N/A')}`",
                f"- **Average Like Ratio**: `{bm.get('average_like_ratio', 0.0)}%`",
                f"- **Average Comment Ratio**: `{bm.get('average_comment_ratio', 0.0)}%`",
                "",
            ])

        item_heading = "Zone Videos Processed" if scope == "zone" else f"Processed Episodes This {period_title}"
        lines.extend([
            f"## 🎬 {item_heading}",
            "",
            "| Date | Title | Duration | Status | YouTube URL |",
            "|:---|:---|:---:|:---:|:---|",
        ])

        if episodes:
            for ep in episodes:
                url_display = f"[Watch]({ep['youtube_url']})" if "http" in ep["youtube_url"] else ep["youtube_url"]
                lines.append(
                    f"| {ep['date']} | {ep['title'][:45]} | {ep['duration_minutes']}m | `{ep['status']}` | {url_display} |"
                )
        else:
            lines.append("| — | No videos processed in this period | — | — | — |")

        if errors:
            lines.extend([
                "",
                "## ⚠️ Processing & Publishing Errors",
                "",
                "| Date | File | Component | Error Details |",
                "|:---|:---|:---|:---|",
            ])
            for err in errors:
                lines.append(f"| {err['date']} | `{err['filename']}` | `{err['component']}` | {err['error']} |")

        lines.extend([
            "",
            "---",
            "*Generated automatically by Last Day on Earth Autonomous Reporting System*",
        ])

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text("\n".join(lines), encoding="utf-8")
        logger.info(f"{scope_label} {period} report markdown saved to {output_path}")
        return output_path

    def generate_html_report(self, summary: Dict[str, Any]) -> str:
        """Renders rich responsive HTML executive summary for email dispatch."""
        start_date = summary.get("start_date", "")
        end_date = summary.get("end_date", "")
        period = str(summary.get("period", "weekly")).lower()
        scope = str(summary.get("scope", "main")).lower()
        pipe = summary.get("pipeline_metrics", {})
        episodes = summary.get("episodes", [])
        errors = summary.get("errors", [])
        yt = summary.get("youtube_metrics", {})
        ch = yt.get("channel", {})
        bm = yt.get("benchmarks", {})

        is_zone = scope == "zone"
        accent_color = "#14b8a6" if is_zone else "#ef4444"
        period_tag = "[MONTHLY REPORT]" if period == "monthly" else "[WEEKLY REPORT]"
        zone_tag = " [ZONE]" if is_zone else ""
        header_icon = "🗺️" if is_zone else "📊"
        pipeline_label = "Last Day on Earth Zone Pipeline" if is_zone else "Last Day on Earth Pipeline"
        filter_label = "Monthly Reports" if period == "monthly" else "Weekly Reports"
        item_noun = "Zone Videos" if is_zone else "Episodes"

        episodes_html = ""
        for ep in episodes:
            status_color = "#10b981" if ep["status"] == "SUCCESS" else "#ef4444"
            url_link = f'<a href="{ep["youtube_url"]}" style="color: #38bdf8; text-decoration: none;">Watch</a>' if "http" in ep["youtube_url"] else "Local"
            episodes_html += f"""
            <tr style="border-bottom: 1px solid #334155;">
                <td style="padding: 10px 12px; color: #94a3b8; font-size: 13px;">{ep['date']}</td>
                <td style="padding: 10px 12px; color: #f8fafc; font-weight: 500;">{ep['title'][:48]}</td>
                <td style="padding: 10px 12px; color: #cbd5e1; font-size: 13px;">{ep['duration_minutes']}m</td>
                <td style="padding: 10px 12px;"><span style="background: {status_color}22; color: {status_color}; padding: 3px 8px; border-radius: 4px; font-size: 12px; font-weight: bold;">{ep['status']}</span></td>
                <td style="padding: 10px 12px;">{url_link}</td>
            </tr>
            """

        errors_html = ""
        if errors:
            errors_html += """
            <h3 style="color: #ef4444; margin-top: 24px;">⚠️ Failures & Warnings</h3>
            <table style="width: 100%; border-collapse: collapse; margin-top: 8px; background: #1e1b4b; border-radius: 6px;">
            """
            for err in errors:
                errors_html += f"""
                <tr style="border-bottom: 1px solid #312e81;">
                    <td style="padding: 8px 12px; color: #fca5a5; font-size: 13px;">{err['date']}</td>
                    <td style="padding: 8px 12px; color: #f8fafc; font-weight: bold;">{err['filename']}</td>
                    <td style="padding: 8px 12px; color: #fecaca; font-size: 13px;">{err['error']}</td>
                </tr>
                """
            errors_html += "</table>"

        return f"""
        <!DOCTYPE html>
        <html>
        <head>
          <style>
            body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #0b0f19; margin: 0; padding: 24px; color: #f8fafc; }}
            .container {{ max-width: 680px; margin: 0 auto; background: #111827; border-radius: 12px; border: 1px solid #1f2937; overflow: hidden; }}
            .header {{ background: linear-gradient(135deg, #1e293b, #0f172a); padding: 28px 24px; border-bottom: 2px solid {accent_color}; }}
            .title {{ margin: 0; font-size: 22px; color: #ffffff; }}
            .subtitle {{ margin: 6px 0 0 0; color: #94a3b8; font-size: 14px; }}
            .content {{ padding: 24px; }}
            table {{ width: 100%; border-collapse: collapse; margin-top: 12px; }}
            th {{ text-align: left; padding: 10px 12px; background: #1e293b; color: #94a3b8; font-size: 12px; text-transform: uppercase; }}
            .footer {{ text-align: center; padding: 20px; font-size: 12px; color: #64748b; border-top: 1px solid #1f2937; }}
          </style>
        </head>
        <body>
          <div class="container">
            <div class="header">
              <h1 class="title">{header_icon} {period_tag}{zone_tag} {pipeline_label}</h1>
              <p class="subtitle">Summary for {start_date} &mdash; {end_date}</p>
            </div>
            <div class="content">
              <table style="width: 100%; border: none; margin-bottom: 20px;">
                <tr>
                  <td style="background: #1e293b; padding: 12px 16px; border-radius: 8px; border-left: 4px solid #38bdf8;">
                    <span style="font-size: 11px; color: #94a3b8; text-transform: uppercase;">{item_noun} Processed</span><br>
                    <strong style="font-size: 22px; color: #f8fafc;">{pipe.get('total_processed', 0)}</strong>
                  </td>
                  <td style="width: 12px;"></td>
                  <td style="background: #1e293b; padding: 12px 16px; border-radius: 8px; border-left: 4px solid #10b981;">
                    <span style="font-size: 11px; color: #94a3b8; text-transform: uppercase;">Published Success</span><br>
                    <strong style="font-size: 22px; color: #10b981;">{pipe.get('successful_published', 0)}</strong>
                  </td>
                  <td style="width: 12px;"></td>
                  <td style="background: #1e293b; padding: 12px 16px; border-radius: 8px; border-left: 4px solid #f59e0b;">
                    <span style="font-size: 11px; color: #94a3b8; text-transform: uppercase;">Companion Shorts</span><br>
                    <strong style="font-size: 22px; color: #f8fafc;">{pipe.get('companion_shorts_count', 0)}</strong>
                  </td>
                </tr>
              </table>

              {f'''
              <div style="background: #1e293b; padding: 14px 18px; border-radius: 8px; margin-bottom: 24px; border: 1px solid #334155;">
                <p style="margin: 0; color: #38bdf8; font-weight: bold;">📺 YouTube Channel: {ch.get('channel_title', 'Pulse Vector')}</p>
                <p style="margin: 6px 0 0 0; color: #cbd5e1; font-size: 14px;">
                  👥 <strong>{ch.get('subscriber_count', 0):,}</strong> Subs &nbsp;|&nbsp;
                  👁️ <strong>{ch.get('total_views', 0):,}</strong> Views &nbsp;|&nbsp;
                  ⭐ Health: <strong>{bm.get('channel_health', 'N/A')}</strong> &nbsp;|&nbsp;
                  👍 Like Ratio: <strong>{bm.get('average_like_ratio', 0.0)}%</strong>
                </p>
              </div>
              ''' if ch else ''}

              <h3 style="color: #f8fafc; margin: 18px 0 8px 0; font-size: 16px;">🎬 Processed {item_noun}</h3>
              <table style="width: 100%; border-collapse: collapse; background: #162032; border-radius: 8px; overflow: hidden;">
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Title</th>
                    <th>Duration</th>
                    <th>Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {episodes_html or f'<tr><td colspan="5" style="padding: 16px; text-align: center; color: #94a3b8;">No {item_noun.lower()} processed in this period.</td></tr>'}
                </tbody>
              </table>

              {errors_html}
            </div>
            <div class="footer">
              Automated Periodic Report &bull; {pipeline_label} &bull; Filter Label: <code>{filter_label}</code>
            </div>
          </div>
        </body>
        </html>
        """

    def send_weekly_report(
        self,
        summary: Dict[str, Any],
        recipients: Optional[List[str]] = None,
    ) -> bool:
        """Backward-compatible wrapper around unified periodic report dispatch."""
        return self.send_report(summary=summary, recipients=recipients)

    def send_report(
        self,
        summary: Dict[str, Any],
        recipients: Optional[List[str]] = None,
    ) -> bool:
        """Dispatches weekly or monthly report for Main or Zone pipeline via Gmail/SMTP."""
        start_date = summary.get("start_date", "")
        end_date = summary.get("end_date", "")
        period = str(summary.get("period", "weekly")).lower()
        scope = str(summary.get("scope", "main")).lower()
        pipe = summary.get("pipeline_metrics", {})
        published = pipe.get("successful_published", 0)

        period_tag = "[MONTHLY REPORT]" if period == "monthly" else "[WEEKLY REPORT]"
        if scope == "zone":
            subject = (
                f"🗺️ {period_tag} [ZONE] Last Day on Earth Zone Pipeline Summary — "
                f"{start_date} to {end_date} ({published} Zone Cuts)"
            )
        else:
            icon = "📅" if period == "monthly" else "📊"
            subject = (
                f"{icon} {period_tag} Last Day on Earth Pipeline Summary — "
                f"{start_date} to {end_date} ({published} Published)"
            )
        html_body = self.generate_html_report(summary)

        settings = get_settings()
        target_recipients = recipients or settings.gmail.recipients or settings.smtp.recipients

        if not target_recipients:
            logger.warning("No notification recipients configured; skipping report email dispatch.")
            return False

        # 1. Try GmailNotifier
        try:
            gmail = GmailNotifier(recipients=target_recipients, sender=settings.gmail.sender)
            if gmail.send_digest_email(subject=subject, html_body=html_body, recipients=target_recipients):
                logger.info(f"{scope}/{period} report dispatched successfully via Gmail API")
                return True
        except Exception as ge:
            logger.warning(f"Gmail API {scope}/{period} report dispatch failed: {ge}. Attempting SMTP fallback...")

        # 2. Fallback to EmailNotifier (SMTP)
        try:
            smtp_client = EmailNotifier(
                host=settings.smtp.host,
                port=settings.smtp.port,
                user=settings.smtp.user,
                password=settings.smtp.password,
                recipients=target_recipients,
            )
            sent = smtp_client.send_digest_email(subject=subject, html_body=html_body, recipients=target_recipients)
            if sent:
                logger.info(f"{scope}/{period} report dispatched successfully via SMTP fallback")
                return True
        except Exception as se:
            logger.error(f"SMTP fallback {scope}/{period} report dispatch also failed: {se}")

        return False
