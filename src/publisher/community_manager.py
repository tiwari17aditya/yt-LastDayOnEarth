"""Community Engagement Hub & Interactive Poll Generator for Last Day on Earth.

Synthesizes non-repetitive YouTube Community Tab polls, milestone teasers, and
squad recruitment posts, persists post history in data/community_posts.json,
and dispatches notifications/Fediverse broadcasts cleanly.
"""

import json
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Dict, Any

from src.logging_config import get_logger

logger = get_logger(component="CommunityEngagementManager")


@dataclass
class CommunityPostDraft:
    post_type: str  # "poll" | "teaser" | "milestone"
    prompt_text: str
    poll_options: List[str]
    episode_number: Optional[int] = None
    youtube_url: str = ""
    thumbnail_path: str = ""
    created_utc: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def format_studio_copy(self) -> str:
        """Formats clean ready-to-paste copy for YouTube Studio -> Posts tab."""
        lines = [self.prompt_text]
        if self.poll_options:
            lines.append("")
            lines.append("Poll Options:")
            for idx, opt in enumerate(self.poll_options, start=1):
                lines.append(f"  {idx}. {opt}")
        if self.youtube_url:
            lines.append("")
            lines.append(f"Watch Episode #{self.episode_number or ''}: {self.youtube_url}".strip())
        return "\n".join(lines)


class CommunityEngagementManager:
    """Generates interactive survival community polls and teasers while avoiding repetition."""

    POLL_TEMPLATES: List[Dict[str, Any]] = [
        {
            "key": "next_raid_zone",
            "post_type": "poll",
            "prompt": "Survivors! Where should we push our next dangerous raid in Episode #{next_ep}?",
            "options": [
                "Bunker Alfa Floor 3 (Wall Trick Run)",
                "Crooked Creek Farm (Ravager + Barn)",
                "Blackport PD Waves (Blue/Purple Cards)",
                "Red Pine / Limestone Resource Grind",
            ],
        },
        {
            "key": "base_priority",
            "post_type": "poll",
            "prompt": "Base upgrade time! What should we prioritize crafting next in Episode #{next_ep}?",
            "options": [
                "Level 3 Oak Walls & Steel Room Prep",
                "Recycler & Electronics Salvage",
                "Chopper Motorcycle Parts Hunt",
                "Weapon Bench Mod Upgrades",
            ],
        },
        {
            "key": "boss_challenge",
            "post_type": "poll",
            "prompt": "Would you watch a melee-only / minimal-guns challenge against The Blind One in Episode #{next_ep}?",
            "options": [
                "YES — Wall Trick + Shotgun Only!",
                "Keep Glock & M16 Safe Loadout",
                "Try Crooked Creek Farm Stealth Clear",
            ],
        },
        {
            "key": "crate_luck",
            "post_type": "poll",
            "prompt": "Be honest survivors: what's the rarest item you've pulled from a Red Coupon Crate this week?",
            "options": [
                "Chopper Gas Tank / Fork",
                "C4 + Military Backpack",
                "Modified AK-47 / SCAR / VSS",
                "Still grinding Red Tickets...",
            ],
        },
    ]

    def __init__(
        self,
        ledger_path: Path = Path("data/community_posts.json"),
        series_tracker_path: Path = Path("data/series_tracker.json"),
    ) -> None:
        self.ledger_path = ledger_path
        self.series_tracker_path = series_tracker_path
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)

    def _load_history(self) -> List[Dict[str, Any]]:
        if not self.ledger_path.exists():
            return []
        try:
            data = json.loads(self.ledger_path.read_text(encoding="utf-8"))
            return list(data.get("posts", []))
        except Exception:
            return []

    def _save_post(self, draft: CommunityPostDraft, template_key: str) -> None:
        posts = self._load_history()
        entry = draft.to_dict()
        entry["template_key"] = template_key
        posts.append(entry)
        self.ledger_path.write_text(
            json.dumps({"last_updated_utc": draft.created_utc, "posts": posts[-50:]}, indent=2),
            encoding="utf-8",
        )

    def _get_latest_episode_context(self) -> Dict[str, Any]:
        if not self.series_tracker_path.exists():
            return {"episode": 1, "youtube_url": "", "title": ""}
        try:
            data = json.loads(self.series_tracker_path.read_text(encoding="utf-8"))
            completed = data.get("completed_episodes", [])
            if completed:
                last = completed[-1]
                return {
                    "episode": int(last.get("episode", data.get("current_episode", 1))),
                    "youtube_url": str(last.get("youtube_url", "")),
                    "title": str(last.get("title", "")),
                }
            return {"episode": int(data.get("current_episode", 1)), "youtube_url": "", "title": ""}
        except Exception:
            return {"episode": 1, "youtube_url": "", "title": ""}

    def generate_poll_draft(
        self,
        episode_number: Optional[int] = None,
        youtube_url: Optional[str] = None,
        thumbnail_path: Optional[Path] = None,
        record: bool = True,
    ) -> CommunityPostDraft:
        """Selects a fresh non-repeating interactive poll draft tailored to the current episode."""
        ctx = self._get_latest_episode_context()
        ep = episode_number if episode_number is not None else ctx["episode"]
        url = youtube_url if youtube_url is not None else ctx["youtube_url"]
        next_ep = ep + 1

        history = self._load_history()
        recent_keys = [p.get("template_key", "") for p in history[-len(self.POLL_TEMPLATES) + 1 :]]

        selected = None
        for tpl in self.POLL_TEMPLATES:
            if tpl["key"] not in recent_keys:
                selected = tpl
                break
        if selected is None:
            selected = self.POLL_TEMPLATES[len(history) % len(self.POLL_TEMPLATES)]

        draft = CommunityPostDraft(
            post_type=selected["post_type"],
            prompt_text=selected["prompt"].format(next_ep=next_ep, ep=ep),
            poll_options=list(selected["options"]),
            episode_number=ep,
            youtube_url=url,
            thumbnail_path=str(thumbnail_path) if thumbnail_path else "",
            created_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        if record:
            self._save_post(draft, template_key=selected["key"])
        logger.info(f"Generated community post draft '{selected['key']}' for Ep #{ep}")
        return draft
