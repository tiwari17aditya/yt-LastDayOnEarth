#!/usr/bin/env python3
"""CLI utility to generate and inspect Last Day on Earth Weekly Pipeline & Channel Reports.

Usage:
  python scripts/generate_weekly_report.py
  python scripts/generate_weekly_report.py --email
  python scripts/generate_weekly_report.py --days 14 --email
"""

import argparse
import sys
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.logging_config import get_logger
from src.notifications.report_generator import WeeklyReportGenerator

logger = get_logger(component="WeeklyReportCLI")

# Ensure UTF-8 output encoding on Windows consoles
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Generate Last Day on Earth Weekly/Monthly Pipeline & Zone Reports.")
    parser.add_argument("--days", type=lambda x: int(float(x)), default=None, help="Days to aggregate (defaults: 7 weekly, 30 monthly)")
    parser.add_argument("--period", choices=["weekly", "monthly"], default="weekly", help="Report cadence period")
    parser.add_argument("--scope", choices=["main", "zone", "both"], default="main", help="Pipeline scope to report")
    parser.add_argument("--output", type=str, help="Destination markdown path for report (single scope)")
    parser.add_argument("--email", action="store_true", help="Send formatted HTML report(s) via Gmail/SMTP")

    args = parser.parse_args()

    generator = WeeklyReportGenerator()
    scopes = ["main", "zone"] if args.scope == "both" else [args.scope]

    for sc in scopes:
        summary = generator.compile_summary(days=args.days, period=args.period, scope=sc)
        out_file = generator.generate_markdown_report(
            summary=summary,
            output_path=Path(args.output) if (args.output and len(scopes) == 1) else None,
        )

        pipe = summary.get("pipeline_metrics", {})
        yt = summary.get("youtube_metrics", {})
        ch = yt.get("channel", {})
        bm = yt.get("benchmarks", {})

        label = "ZONE SPLITTER PIPELINE" if sc == "zone" else "MAIN PIPELINE"
        print("\n" + "=" * 65)
        print(f"📊 LDoE {args.period.upper()} REPORT [{label}] ({summary.get('start_date')} to {summary.get('end_date')})")
        print("=" * 65)
        print(f"🎬 Items Processed:           {pipe.get('total_processed', 0)}")
        print(f"🚀 Successfully Published:    {pipe.get('successful_published', 0)}")
        print(f"⚡ Companion Shorts:          {pipe.get('companion_shorts_count', 0)}")
        print(f"⚠️ Failed Jobs:               {pipe.get('failed_jobs', 0)}")
        print(f"📈 Success Rate:              {pipe.get('success_rate_percent', 100.0)}%")
        print(f"⏱️ Footage Rendered:          {pipe.get('total_duration_minutes', 0.0)} minutes")

        if ch:
            print("-" * 65)
            print(f"📺 Channel:                   {ch.get('channel_title', 'Pulse Vector')}")
            print(f"👥 Total Subscribers:         {ch.get('subscriber_count', 0):,}")
            print(f"👁️ Total Channel Views:       {ch.get('total_views', 0):,}")
            print(f"⭐ Algorithmic Health:        {bm.get('channel_health', 'N/A')}")
            print(f"👍 Average Like Ratio:        {bm.get('average_like_ratio', 0.0)}%")

        print("-" * 65)
        print(f"📁 Full Markdown Report:      {out_file}")
        print("=" * 65 + "\n")

        if args.email:
            logger.info(f"Dispatching {args.period} [{sc}] report email...")
            sent = generator.send_report(summary)
            if sent:
                print(f"✉️ {args.period.capitalize()} [{sc}] report dispatched via email successfully.")
            else:
                print(f"⚠️ Email dispatch skipped or failed for {sc} (check credentials/recipients).")


if __name__ == "__main__":
    main()
