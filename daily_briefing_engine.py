"""
SPIDY 5.0 — Personal Intelligence System: Daily Executive Briefing Engine
=========================================================================
Architectural Foundation:
1. Decoupled Data-Source Architecture:
   - Clean abstract BriefingDataSource provider interface.
   - Milestone 1 active sources: Agenda/Reminders, System Health, Temporal Context.
   - Future pluggable sources: Email (M4), Calendar (M4), Messaging/Slack (M6).
2. Priority-Ranked Attention Filtering:
   - Overdue tasks and urgent deadlines ALWAYS take precedence over secondary metrics.
   - Battery telemetry included only as a brief footnote unless critically low (<25%).
3. Truthful Grounding & Zero Hallucination:
   - Uses only verified local state. Never fabricates meetings, emails, or statistics.
   - Explicitly reports unconfigured integrations as unavailable.
4. Dual Output Model:
   - Concise spoken executive summary (2-3 sentences for voice synthesis).
   - Detailed desktop presentation payload for Dynamic Island / companion window.
"""

from __future__ import annotations

import abc
import datetime
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from alarm_service import ScheduleEntry, alarm_service
try:
    from system_telemetry import system_telemetry_service
except Exception:
    system_telemetry_service = None
from temporal_reasoning import TemporalContext


class BriefingCategory(str, Enum):
    COMMITMENTS = "commitments"       # Overdue tasks, deadlines today, scheduled reminders
    COMMUNICATIONS = "communications" # Priority unread emails, urgent messages (Milestone 4/6)
    PROJECTS = "projects"             # Active milestones, next actions (Milestone 2)
    SYSTEM_HEALTH = "system_health"   # Battery %, charging state, hardware telemetry
    INSIGHTS = "insights"             # Environmental context, date/time anchor


@dataclass
class BriefingItem:
    """Canonical single item within a synthesized briefing."""
    id: str
    category: BriefingCategory
    priority: int  # 1 (Overdue/Critical), 2 (Urgent/Due Today), 3 (Normal Commitments), 4 (Secondary/Info)
    headline: str
    detail: str
    source: str
    due_time_str: Optional[str] = None
    target_timestamp: Optional[float] = None
    status: str = "PENDING"
    actionable: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.headline,
            "headline": self.headline,
            "label": self.headline,
            "category": self.category.value,
            "priority": self.priority,
            "detail": self.detail,
            "source": self.source,
            "due_time_str": self.due_time_str,
            "target_timestamp": self.target_timestamp,
            "status": self.status,
            "actionable": self.actionable,
            "metadata": self.metadata,
        }


@dataclass
class BriefingSourceStatus:
    source_name: str
    available: bool
    status_message: str
    item_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class BriefingDataSource(abc.ABC):
    """Abstract interface for all briefing information providers."""

    @property
    @abc.abstractmethod
    def source_name(self) -> str:
        pass

    @property
    @abc.abstractmethod
    def category(self) -> BriefingCategory:
        pass

    @abc.abstractmethod
    async def get_items(self, context: Any = None) -> List[BriefingItem]:
        """Fetch items for the current briefing."""
        pass

    @abc.abstractmethod
    def get_status(self) -> BriefingSourceStatus:
        """Report genuine availability and configuration state."""
        pass


# =============================================================================
# CONCRETE DATA SOURCES (MILESTONE 1)
# =============================================================================

class AgendaBriefingSource(BriefingDataSource):
    """Authoritative local agenda, deadlines, and reminders provider."""

    def __init__(self, svc: Optional[AlarmService] = None):
        self._svc = svc

    @property
    def svc(self) -> AlarmService:
        return self._svc if self._svc is not None else alarm_service

    @property
    def source_name(self) -> str:
        return "agenda_and_reminders"

    @property
    def category(self) -> BriefingCategory:
        return BriefingCategory.COMMITMENTS

    async def get_items(self, context: Any = None) -> List[BriefingItem]:
        items: List[BriefingItem] = []
        now_ts = time.time()
        todays_entries = self.svc.get_todays_agenda()

        for e in todays_entries:
            is_overdue = e.is_overdue(now_ts)
            # Priority allocation:
            # 1: Overdue active tasks
            # 2: Urgent / High priority tasks due today
            # 3: Normal / Low priority tasks or scheduled reminders
            if is_overdue:
                prio = 1
                disp_due = e.target_time_iso or "Overdue"
            elif e.priority in ("URGENT", "HIGH"):
                prio = 2
                disp_due = e.target_time_iso or "Today"
            else:
                prio = 3
                disp_due = e.target_time_iso or "Today"

            kind_str = "Task" if e.entry_type == "task" else "Reminder"
            item = BriefingItem(
                id=e.alarm_id,
                category=BriefingCategory.COMMITMENTS,
                priority=prio,
                headline=e.label,
                detail=f"{kind_str} ({e.priority}) due {disp_due}" if e.entry_type == "task" else f"Reminder set for {disp_due}",
                source="reminders_store",
                due_time_str=disp_due,
                target_timestamp=e.target_timestamp,
                status="OVERDUE" if is_overdue else "PENDING",
                actionable=True,
                metadata={
                    "entry_type": e.entry_type,
                    "priority": e.priority,
                    "category": e.category,
                    "notes": e.notes,
                },
            )
            items.append(item)

        return items

    def get_status(self) -> BriefingSourceStatus:
        entries = self.svc.get_todays_agenda()
        return BriefingSourceStatus(
            source_name="agenda_and_reminders",
            available=True,
            status_message=f"{len(entries)} commitment(s) active today",
            item_count=len(entries),
        )


class SystemHealthBriefingSource(BriefingDataSource):
    """Local Windows hardware, power, and telemetry health provider."""

    @property
    def source_name(self) -> str:
        return "system_telemetry"

    @property
    def category(self) -> BriefingCategory:
        return BriefingCategory.SYSTEM_HEALTH

    async def get_items(self, context: Any = None) -> List[BriefingItem]:
        snap = system_telemetry_service.get_snapshot() if system_telemetry_service else None
        bat = snap.battery_percent if snap else None
        is_charging = bool(getattr(snap, "battery_plugged", getattr(snap, "is_charging", False))) if snap else False

        # If battery is critically low (<25%) and not charging, prioritize as warning (P3)
        if bat is not None and bat < 25 and not is_charging:
            prio = 3
            detail = f"Battery is at {bat}% and running on battery power. Consider plugging in."
        else:
            prio = 4
            detail = f"Battery at {bat}%, {'charging' if is_charging else 'on battery'}."

        return [
            BriefingItem(
                id="sys_telemetry",
                category=BriefingCategory.SYSTEM_HEALTH,
                priority=prio,
                headline="System Hardware State",
                detail=detail,
                source="system_telemetry",
                actionable=False,
                metadata={
                    "battery_percent": bat,
                    "is_charging": is_charging,
                    "cpu_percent": snap.cpu_percent if snap else 0.0,
                    "memory_percent": snap.memory_percent if snap else 0.0,
                },
            )
        ]

    def get_status(self) -> BriefingSourceStatus:
        snap = system_telemetry_service.get_snapshot()
        return BriefingSourceStatus(
            source_name="system_telemetry",
            available=True,
            status_message=f"Battery {snap.battery_percent}%, CPU {snap.cpu_percent}%",
            item_count=1,
        )


class TemporalContextBriefingSource(BriefingDataSource):
    """Authoritative date, day-of-week, and calendar time provider."""

    @property
    def source_name(self) -> str:
        return "temporal_context"

    @property
    def category(self) -> BriefingCategory:
        return BriefingCategory.INSIGHTS

    async def get_items(self, context: Any = None) -> List[BriefingItem]:
        t_ctx = TemporalContext.current()
        return [
            BriefingItem(
                id="temporal_anchor",
                category=BriefingCategory.INSIGHTS,
                priority=4,
                headline=f"{t_ctx.day_name}, {t_ctx.month_name} {t_ctx.day}, {t_ctx.year}",
                detail=f"Current time is {t_ctx.time_str}.",
                source="temporal_context",
                actionable=False,
                metadata={
                    "day_name": t_ctx.day_name,
                    "date_str": t_ctx.date_str,
                    "time_str": t_ctx.time_str,
                    "year": t_ctx.year,
                },
            )
        ]

    def get_status(self) -> BriefingSourceStatus:
        t_ctx = TemporalContext.current()
        return BriefingSourceStatus(
            source_name="temporal_context",
            available=True,
            status_message=f"{t_ctx.day_name}, {t_ctx.time_str}",
            item_count=1,
        )


class UnconfiguredIntegrationSource(BriefingDataSource):
    """Declares unconfigured integrations honestly with zero fabricated metrics."""

    def __init__(self, name: str, category: BriefingCategory, target_milestone: str):
        self._name = name
        self._category = category
        self._milestone = target_milestone

    @property
    def source_name(self) -> str:
        return self._name

    @property
    def category(self) -> BriefingCategory:
        return self._category

    async def get_items(self, context: Any = None) -> List[BriefingItem]:
        return []

    def get_status(self) -> BriefingSourceStatus:
        return BriefingSourceStatus(
            source_name=self._name,
            available=False,
            status_message=f"Not configured (Scheduled for {self._milestone})",
            item_count=0,
        )


# =============================================================================
# BRIEFING REPORT & FORMATTER
# =============================================================================

@dataclass
class BriefingReport:
    """Unified dual-output briefing representation."""
    spoken_text: str
    display_data: Dict[str, Any]
    items: List[BriefingItem]
    overdue_count: int = 0
    today_commitments_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "spoken_text": self.spoken_text,
            "display_data": self.display_data,
            "items": [it.to_dict() for it in self.items],
            "overdue_count": self.overdue_count,
            "today_commitments_count": self.today_commitments_count,
        }


class DailyBriefingEngine:
    """Orchestrates multi-source gathering, priority ranking, and dual-output formatting."""

    def __init__(self, sources: Optional[List[BriefingDataSource]] = None, alarm_service: Optional[AlarmService] = None):
        self._sources: List[BriefingDataSource] = []
        if sources is not None:
            self._sources = list(sources)
        else:
            self._register_default_sources(alarm_service=alarm_service)

    def _register_default_sources(self, alarm_service: Optional[AlarmService] = None):
        self.register_source(TemporalContextBriefingSource())
        self.register_source(AgendaBriefingSource(svc=alarm_service))
        self.register_source(SystemHealthBriefingSource())
        # Unconfigured integration stubs (Truthful reporting, zero hallucination)
        self.register_source(UnconfiguredIntegrationSource("email", BriefingCategory.COMMUNICATIONS, "Milestone 4"))
        self.register_source(UnconfiguredIntegrationSource("calendar", BriefingCategory.COMMITMENTS, "Milestone 4"))
        self.register_source(UnconfiguredIntegrationSource("messaging", BriefingCategory.COMMUNICATIONS, "Milestone 6"))

    def register_source(self, source: BriefingDataSource):
        """Register or replace a briefing data source."""
        self._sources = [s for s in self._sources if s.source_name != source.source_name]
        self._sources.append(source)

    async def generate_briefing(self, session_id: Optional[str] = None) -> BriefingReport:
        """Gather items from all registered sources and compile dual output."""
        all_items: List[BriefingItem] = []
        source_statuses: Dict[str, Dict[str, Any]] = {}

        for src in self._sources:
            try:
                st = src.get_status()
                source_statuses[src.source_name] = st.to_dict()
                if st.available:
                    fetched = await src.get_items()
                    all_items.extend(fetched)
            except Exception as e:
                print(f"  [spidy:briefing] Error querying source {src.source_name}: {e}", flush=True)

        # Priority Sorting: 1 (Overdue) -> 2 (Urgent Today) -> 3 (Normal Commitments) -> 4 (Secondary/Info)
        def _sort_key(item: BriefingItem):
            ts = item.target_timestamp if (item.target_timestamp and item.target_timestamp > 0) else float("inf")
            return (item.priority, ts)

        all_items.sort(key=_sort_key)

        # Categorize
        commitment_items = [it for it in all_items if it.category == BriefingCategory.COMMITMENTS]
        overdue_items = [it for it in commitment_items if it.priority == 1]
        urgent_today = [it for it in commitment_items if it.priority == 2]
        normal_today = [it for it in commitment_items if it.priority == 3]

        # Fetch telemetry and time details
        t_item = next((it for it in all_items if it.source == "temporal_context"), None)
        t_meta = t_item.metadata if t_item else {}
        day_name = t_meta.get("day_name", datetime.datetime.now().strftime("%A"))
        date_str = t_meta.get("date_str", datetime.datetime.now().strftime("%B %d"))
        time_str = t_meta.get("time_str", datetime.datetime.now().strftime("%I:%M %p").lstrip("0"))

        sys_item = next((it for it in all_items if it.source == "system_telemetry"), None)
        bat_percent = sys_item.metadata.get("battery_percent", 100) if sys_item else 100
        is_charging = sys_item.metadata.get("is_charging", False) if sys_item else False

        # Build Concise Spoken Text (2-3 sentences max)
        spoken_parts: List[str] = []
        now_dt = datetime.datetime.now()
        hr = now_dt.hour
        if 5 <= hr < 12:
            time_greet = "Good morning"
        elif 12 <= hr < 17:
            time_greet = "Good afternoon"
        elif 17 <= hr < 22:
            time_greet = "Good evening"
        else:
            time_greet = "Hello"

        if date_str.lower().startswith(day_name.lower()):
            time_intro = f"{time_greet}! It's {time_str} on {date_str}."
        else:
            time_intro = f"{time_greet}! It's {time_str} on {day_name}, {date_str}."
        spoken_parts.append(time_intro)

        if overdue_items:
            ov_labels = [f"'{o.headline}'" for o in overdue_items[:2]]
            spoken_parts.append(
                f"You have {len(overdue_items)} overdue task{'s' if len(overdue_items) > 1 else ''} needing attention: {', '.join(ov_labels)}."
            )

        if urgent_today:
            urg_labels = [f"'{u.headline}'" for u in urgent_today[:2]]
            spoken_parts.append(
                f"For today, you have {len(urgent_today)} priority commitment{'s' if len(urgent_today) > 1 else ''}: {', '.join(urg_labels)}."
            )
        elif normal_today and not overdue_items:
            spoken_parts.append(
                f"You have {len(normal_today)} scheduled commitment{'s' if len(normal_today) > 1 else ''} for today."
            )
        elif not overdue_items and not urgent_today:
            spoken_parts.append("You currently have no pending tasks or alarms scheduled for today.")

        # Battery footnote only when low (<25%) and running on battery
        if bat_percent is not None and bat_percent < 25 and not is_charging:
            spoken_parts.append(f"Note that your battery is low at {bat_percent} percent.")

        spoken_text = " ".join(spoken_parts)

        # Build Desktop Presentation Surface Data
        title_date = date_str if date_str.lower().startswith(day_name.lower()) else f"{day_name}, {date_str}"
        display_data = {
            "surface_id": f"surf_briefing_{int(time.time()*1000)}",
            "surface_type": "briefing",
            "title": f"Executive Briefing — {title_date}",
            "header": {
                "day_name": day_name,
                "date_str": date_str,
                "time_str": time_str,
                "greeting": time_greet,
            },
            "summary_counts": {
                "overdue": len(overdue_items),
                "due_today": len(urgent_today) + len(normal_today),
                "total_commitments": len(commitment_items),
            },
            "commitments": [it.to_dict() for it in commitment_items],
            "telemetry": {
                "battery_percent": bat_percent,
                "is_charging": is_charging,
                "status": "warning" if (bat_percent and bat_percent < 25 and not is_charging) else "normal",
            },
            "integration_status": {
                "email": source_statuses.get("email", {}).get("status_message", "Unavailable"),
                "calendar": source_statuses.get("calendar", {}).get("status_message", "Unavailable"),
                "messaging": source_statuses.get("messaging", {}).get("status_message", "Unavailable"),
            },
        }

        report = BriefingReport(
            spoken_text=spoken_text,
            display_data=display_data,
            items=commitment_items,
            overdue_count=len(overdue_items),
            today_commitments_count=len(urgent_today) + len(normal_today),
        )
        return report


# Global singleton instance
daily_briefing_engine = DailyBriefingEngine()
