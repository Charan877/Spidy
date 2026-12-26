"""
SPIDY Voice — Persistent Asynchronous Alarm & Reminder Service
=============================================================
Provides reliable, non-blocking, asynchronous desktop alarms and reminders
with persistent JSON storage, recurrence support, native Windows Clock integration,
and catch-up detection for missed notifications across system restarts.

Supports:
1. Natural time parsing:
   - Relative: "in 20 minutes", "in 1 hour", "in 45 seconds"
   - Clock time: "6:30 AM", "6 AM", "18:00", "7.15 pm", "7:15 PM"
   - Natural parts of day: "this evening" (7:00 PM), "tomorrow morning" (8:00 AM)
   - Recurring schedules: "every evening at 7 PM", "every morning at 8 AM", "every day at 5 PM"
2. Natural request extraction:
   - "remind me to study DBMS in 20 minutes" -> label="study DBMS", time="in 20 minutes"
   - "wake me up at 6:30 AM" -> alarm at 6:30 AM
   - "remind me every evening to study Python" -> label="study Python", recurrence="daily"
3. Persistence:
   - Saved locally to 'reminders_store.json'. Survives restarts.
4. Catch-up policy:
   - Detects reminders that elapsed while SPIDY was offline, marks as MISSED,
     and exposes announcement list.
5. Verification & Queries:
   - Active, triggered, cancelled, and missed statuses.
"""

import asyncio
import datetime
import json
import os
import re
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

STORE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reminders_store.json")

WEEKDAYS: Dict[str, int] = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}


@dataclass
class ScheduleEntry:
    alarm_id: str  # Unique identifier (e.g. rem_... or alarm_... or task_...)
    label: str
    target_time_iso: str
    target_timestamp: float
    created_at: float
    status: str = "ACTIVE"  # "ACTIVE", "TRIGGERED", "CANCELLED", "MISSED", "COMPLETED"
    entry_type: str = "alarm"  # "alarm", "reminder", or "task"
    recurrence: str = "none"  # "none", "daily"
    priority: str = "NORMAL"  # "URGENT", "HIGH", "NORMAL", "LOW"
    completed_at: Optional[float] = None
    notes: str = ""
    category: str = "general"
    task: Optional[asyncio.Task] = None

    def remaining_seconds(self) -> int:
        if self.status != "ACTIVE":
            return 0
        rem = self.target_timestamp - time.time()
        return max(0, int(rem))

    def is_overdue(self, now: Optional[float] = None) -> bool:
        """Return True if an active task's deadline has already elapsed."""
        if self.entry_type != "task" or self.status != "ACTIVE":
            return False
        if self.target_timestamp <= 0:
            return False
        curr = now if now is not None else time.time()
        return self.target_timestamp < curr

    def to_dict(self) -> Dict[str, Any]:
        return {
            "alarm_id": self.alarm_id,
            "id": self.alarm_id,
            "label": self.label,
            "target_time_iso": self.target_time_iso,
            "target_timestamp": self.target_timestamp,
            "remaining_seconds": self.remaining_seconds(),
            "status": self.status,
            "created_at": self.created_at,
            "entry_type": self.entry_type,
            "recurrence": self.recurrence,
            "priority": self.priority,
            "completed_at": self.completed_at,
            "notes": self.notes,
            "category": self.category,
            "is_overdue": self.is_overdue(),
        }


# Backward compatibility alias
AlarmEntry = ScheduleEntry


def parse_schedule_time(time_str: str) -> Tuple[Optional[datetime.datetime], str]:
    """Parse natural time strings like '7.15 pm', '6:30 AM', 'in 20 minutes',
    'tomorrow at 8:00 AM', 'every evening at 7 PM', 'every morning'
    into (target_datetime, recurrence).
    """
    if not time_str:
        return None, "none"
    s = time_str.strip().lower()

    # Strip vocative prefixes
    s = re.sub(r"^(?:hey\s+|hi\s+)?(?:friday|spidy|computer)\s*[,:]?\s*", "", s, flags=re.IGNORECASE)

    # Detect recurrence
    recurrence = "none"
    if re.search(r"\b(?:every\s+day|daily|every\s+evening|every\s+morning|every\s+night)\b", s):
        recurrence = "daily"

    now = datetime.datetime.now()

    # 1. Relative offset: "in 20 minutes", "in 1 hour", "in 45 seconds"
    rel_m = re.search(r"\bin\s+(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)\b", s)
    if rel_m:
        val = int(rel_m.group(1))
        unit = rel_m.group(2)
        if unit.startswith("s"):
            return now + datetime.timedelta(seconds=val), recurrence
        elif unit.startswith("m"):
            return now + datetime.timedelta(minutes=val), recurrence
        elif unit.startswith("h"):
            return now + datetime.timedelta(hours=val), recurrence

    # 2. Check for explicit target weekday
    target_weekday = None
    for day_name, day_idx in WEEKDAYS.items():
        if re.search(r"\b(?:on|for)\s+" + day_name + r"\b", s, re.IGNORECASE):
            target_weekday = day_idx
            break

    is_tomorrow = "tomorrow" in s

    # 3. Handle natural day parts if no explicit clock hour is present
    has_clock_digits = bool(re.search(r"\d{1,2}(?::\d{2})?\s*(?:am|pm)?", s))
    if not has_clock_digits:
        if "evening" in s:
            target = now.replace(hour=19, minute=0, second=0, microsecond=0)
            if target <= now and not is_tomorrow:
                target += datetime.timedelta(days=1)
            return target, recurrence
        if "morning" in s:
            target = now.replace(hour=8, minute=0, second=0, microsecond=0)
            if target <= now and not is_tomorrow:
                target += datetime.timedelta(days=1)
            return target, recurrence
        if "afternoon" in s:
            target = now.replace(hour=14, minute=0, second=0, microsecond=0)
            if target <= now and not is_tomorrow:
                target += datetime.timedelta(days=1)
            return target, recurrence
        if "night" in s or "tonight" in s:
            target = now.replace(hour=21, minute=0, second=0, microsecond=0)
            if target <= now and not is_tomorrow:
                target += datetime.timedelta(days=1)
            return target, recurrence

    # 4. Spoken word normalization
    word_to_num = {
        "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
        "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
        "eleven": "11", "twelve": "12", "fifteen": "15", "twenty": "20",
        "thirty": "30", "forty-five": "45", "forty five": "45", "forty": "40", "fifty": "50",
    }
    for w, n in word_to_num.items():
        s = re.sub(r"\b" + w + r"\b", n, s)

    # 5. Normalize dot or space time notation: "7.15" -> "7:15", "7 15" -> "7:15"
    s = re.sub(r"(\d{1,2})[.](\d{2})", r"\1:\2", s)
    s = re.sub(r"(\d{1,2})\s+(\d{2})\s*(am|pm)\b", r"\1:\2 \3", s, flags=re.IGNORECASE)

    # Clean filler words
    s_clean = re.sub(r"\b(set|an?|alarm|at|for|tomorrow|wake|me|up|clock|please|remind|to|every|day|daily|evening|morning|night|friday|saturday|sunday|monday|tuesday|wednesday|thursday)\b", " ", s)
    s_clean = re.sub(r"\s+", " ", s_clean).strip()

    # Pattern: "7:15 am", "7:15pm", "6 am", "18:00", "06:00"
    match = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", s_clean)
    if not match:
        return None, recurrence

    hour = int(match.group(1))
    minute = int(match.group(2)) if match.group(2) else 0
    meridiem = match.group(3)

    if meridiem:
        meridiem = meridiem.lower()
        if meridiem == "pm" and hour < 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0
    elif "evening" in s or "night" in s:
        if hour < 12:
            hour += 12
    elif hour <= 12 and not is_tomorrow and target_weekday is None:
        if now.hour >= 12 and hour < 12:
            if hour + 12 > now.hour or (hour + 12 == now.hour and minute > now.minute):
                hour += 12
        elif hour < now.hour:
            if hour + 12 > now.hour or (hour + 12 == now.hour and minute > now.minute):
                hour += 12

    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        return None, recurrence

    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)

    if target_weekday is not None:
        days_ahead = (target_weekday - now.weekday()) % 7
        if days_ahead == 0 and target <= now:
            days_ahead = 7
        target += datetime.timedelta(days=days_ahead)
    elif is_tomorrow:
        target += datetime.timedelta(days=1)
    elif target <= now:
        target += datetime.timedelta(days=1)

    return target, recurrence


def parse_alarm_target_time(time_str: str) -> Optional[datetime.datetime]:
    """Backward compatible helper returning datetime."""
    dt, _ = parse_schedule_time(time_str)
    return dt


def parse_reminder_request(text: str) -> Tuple[str, str, str]:
    """Extract (label, time_spec, recurrence) from natural language reminder requests.
    Examples:
    - 'remind me to study DBMS in 20 minutes' -> ('study DBMS', 'in 20 minutes', 'none')
    - 'remind me every evening to study Python' -> ('study Python', 'every evening', 'daily')
    - 'remind me to call John tomorrow at 5 PM' -> ('call John', 'tomorrow at 5 PM', 'none')
    - 'wake me up at 6:30 AM' -> ('Wake up', '6:30 AM', 'none')
    """
    if not text:
        return "Reminder", "in 10 minutes", "none"

    clean = re.sub(r"^(?:hey\s+|hi\s+)?(?:friday|spidy|computer)\s*[,:]?\s*", "", text.strip(), flags=re.IGNORECASE)
    s = clean.strip()

    # Pattern A: "remind me every evening to study Python"
    m_rec = re.match(r"^(?:please\s+)?remind\s+me\s+(every\s+(?:evening|morning|night|day))\s+to\s+(.+)$", s, re.IGNORECASE)
    if m_rec:
        time_part = m_rec.group(1).strip()
        label_part = m_rec.group(2).strip()
        return label_part, time_part, "daily"

    # Pattern B: "remind me to <action> (in <time> | at <time> | every <time> | tomorrow at <time>)"
    m_action = re.match(r"^(?:please\s+)?remind\s+me\s+to\s+(.+?)\s+(in\s+\d+\s*(?:s|sec|second|seconds|m|min|minute|minutes|h|hr|hour|hours)|at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?|tomorrow\s+at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?|every\s+.+|this\s+evening|tonight)$", s, re.IGNORECASE)
    if m_action:
        label_part = m_action.group(1).strip()
        time_part = m_action.group(2).strip()
        rec = "daily" if "every" in time_part.lower() else "none"
        return label_part, time_part, rec

    # Pattern C: "wake me up at 6:30 AM"
    m_wake = re.match(r"^(?:please\s+)?wake\s+me\s+up\s+(?:at\s+|for\s+)?(.+)$", s, re.IGNORECASE)
    if m_wake:
        return "Wake up", m_wake.group(1).strip(), "none"

    # Pattern D: "remind me <action>"
    m_gen = re.match(r"^(?:please\s+)?remind\s+me\s+(?:to\s+)?(.+)$", s, re.IGNORECASE)
    if m_gen:
        content = m_gen.group(1).strip()
        # Look for trailing time indicator: "in 20 minutes"
        time_m = re.search(r"\b(in\s+\d+\s*(?:mins?|minutes?|hours?|secs?)|at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\b", content, re.IGNORECASE)
        if time_m:
            time_part = time_m.group(0).strip()
            label_part = content.replace(time_part, "").strip()
            return label_part or "Reminder", time_part, "none"
        return content, "in 10 minutes", "none"

    return "Reminder", s, "none"


class AlarmService:
    """Singleton service managing persistent desktop alarms, reminders,
    native Windows Clock integration, and catch-up recovery on restarts.
    """

    def __init__(self, store_file: str = STORE_PATH):
        self._store_file = store_file
        self._entries: Dict[str, ScheduleEntry] = {}
        self._missed_on_startup: List[ScheduleEntry] = []
        self._on_alarm_triggered: Optional[Callable[[ScheduleEntry], Any]] = None
        self._load_from_disk()

    def set_trigger_callback(self, cb: Callable[[ScheduleEntry], Any]):
        """Set callback invoked when any alarm or reminder triggers."""
        self._on_alarm_triggered = cb

    # =========================================================================
    # PERSISTENCE
    # =========================================================================

    def _save_to_disk(self):
        """Atomically persist all alarms, reminders, and tasks to disk with backup protection."""
        data = {
            "version": "5.0",
            "updated_at": time.time(),
            "entries": [e.to_dict() for e in self._entries.values()],
        }
        try:
            store_dir = os.path.dirname(self._store_file)
            if store_dir and not os.path.exists(store_dir):
                os.makedirs(store_dir, exist_ok=True)

            # Safeguard 4: Maintain non-destructive backup before updating
            if os.path.exists(self._store_file):
                try:
                    import shutil
                    for b_ext in (".v4.bak", ".bak"):
                        b_path = f"{self._store_file}{b_ext}"
                        if not os.path.exists(b_path):
                            shutil.copy2(self._store_file, b_path)
                except Exception:
                    pass

            with tempfile.NamedTemporaryFile("w", dir=store_dir, delete=False, encoding="utf-8") as tf:
                json.dump(data, tf, indent=2)
                temp_name = tf.name
            os.replace(temp_name, self._store_file)
        except Exception as e:
            print(f"  [spidy:alarm] Failed to persist reminders store: {e}", flush=True)

    def _load_from_disk(self):
        """Load entries from disk, detect missed reminders, and re-arm active ones.
        Includes corrupted file recovery and strict runtime separation for tasks.
        """
        if not os.path.exists(self._store_file):
            return

        data = None
        try:
            with open(self._store_file, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"  [spidy:alarm] Corrupted reminders store detected ({e}). Attempting recovery...", flush=True)
            bak_path = f"{self._store_file}.v4.bak"
            if os.path.exists(bak_path):
                try:
                    with open(bak_path, "r", encoding="utf-8") as bf:
                        data = json.load(bf)
                    print(f"  [spidy:alarm] Successfully recovered from backup: {bak_path}", flush=True)
                except Exception as be:
                    print(f"  [spidy:alarm] Failed to load backup store ({be}).", flush=True)

        if not data:
            return

        try:
            entries_data = data.get("entries", [])
            if not entries_data and any(k in data for k in ("alarms", "reminders", "tasks")):
                entries_data = data.get("alarms", []) + data.get("reminders", []) + data.get("tasks", [])
            now_ts = time.time()
            for ed in entries_data:
                entry = ScheduleEntry(
                    alarm_id=ed["alarm_id"],
                    label=ed.get("label", "Alarm"),
                    target_time_iso=ed.get("target_time_iso", ""),
                    target_timestamp=ed.get("target_timestamp", 0.0),
                    created_at=ed.get("created_at", now_ts),
                    status=ed.get("status", "ACTIVE"),
                    entry_type=ed.get("entry_type", "alarm"),
                    recurrence=ed.get("recurrence", "none"),
                    priority=ed.get("priority", "NORMAL"),
                    completed_at=ed.get("completed_at"),
                    notes=ed.get("notes", ""),
                    category=ed.get("category", "general"),
                )

                # Safeguard 1: Strict Runtime Separation
                # Tasks are personal commitments! They NEVER arm background asyncio sleep waiters
                # and MUST NOT trigger voice alarms or be marked MISSED during downtime.
                if entry.entry_type == "task":
                    pass
                elif entry.status == "ACTIVE":
                    if entry.target_timestamp <= now_ts:
                        # Missed during downtime (for alarms and reminders only)
                        entry.status = "MISSED"
                        self._missed_on_startup.append(entry)
                    else:
                        # Arm active waiter for alarms and reminders only
                        self._arm_waiter(entry)

                self._entries[entry.alarm_id] = entry

            if self._missed_on_startup:
                print(f"  [spidy:alarm] Loaded {len(self._entries)} schedules. Discovered {len(self._missed_on_startup)} missed while offline.", flush=True)
                self._save_to_disk()
        except Exception as e:
            print(f"  [spidy:alarm] Error parsing reminders store entries: {e}", flush=True)

    def get_missed_announcements(self) -> List[str]:
        """Return human-readable summaries of reminders that elapsed while offline."""
        announcements = []
        for m in self._missed_on_startup:
            disp = m.target_time_iso or "earlier"
            announcements.append(f"Missed {m.entry_type} for '{m.label}' scheduled for {disp}.")
        self._missed_on_startup.clear()
        return announcements

    # =========================================================================
    # WAITER DISPATCH & RECURRENCE
    # =========================================================================

    def _arm_waiter(self, entry: ScheduleEntry):
        """Schedule the asyncio sleep task for a target entry."""
        duration_seconds = max(1, int(entry.target_timestamp - time.time()))

        async def _waiter():
            try:
                await asyncio.sleep(duration_seconds)
                print(f"  [spidy:{entry.entry_type}] '{entry.label}' triggered!", flush=True)

                if entry.recurrence == "daily":
                    # Reschedule for tomorrow
                    entry.target_timestamp += 86400.0
                    next_dt = datetime.datetime.fromtimestamp(entry.target_timestamp)
                    entry.target_time_iso = next_dt.strftime("%Y-%m-%d %I:%M %p")
                    entry.status = "ACTIVE"
                    self._arm_waiter(entry)
                else:
                    entry.status = "TRIGGERED"

                self._save_to_disk()

                if self._on_alarm_triggered:
                    try:
                        res = self._on_alarm_triggered(entry)
                        if asyncio.iscoroutine(res):
                            await res
                    except Exception as cb_err:
                        print(f"  [spidy:{entry.entry_type}] Trigger callback error: {cb_err}", flush=True)

            except asyncio.CancelledError:
                entry.status = "CANCELLED"
                self._save_to_disk()
                print(f"  [spidy:{entry.entry_type}] '{entry.label}' was cancelled.", flush=True)

        try:
            loop = asyncio.get_running_loop()
            entry.task = loop.create_task(_waiter())
        except RuntimeError:
            pass

    # =========================================================================
    # PUBLIC CREATION METHODS
    # =========================================================================

    def create_alarm(
        self,
        time_str: str,
        label: str = "Alarm",
        open_clock_app: bool = True,
        recurrence: str = "none",
    ) -> Dict[str, Any]:
        """Create and start a new asynchronous alarm with optional Windows Clock launch."""
        target_dt, detected_rec = parse_schedule_time(time_str)
        if not target_dt:
            return {
                "success": False,
                "verified": False,
                "error": f"Could not understand alarm time from '{time_str}'. Please specify like '6 AM', '7:30 PM', or 'in 15 minutes'.",
            }

        rec = recurrence if recurrence != "none" else detected_rec
        now = datetime.datetime.now()
        duration_seconds = max(1, int((target_dt - now).total_seconds()))

        alarm_id = f"alarm_{int(time.time())}_{uuid.uuid4().hex[:4]}"
        target_iso = target_dt.strftime("%Y-%m-%d %I:%M %p")
        display_time = target_dt.strftime("%I:%M %p").lstrip("0")

        entry = ScheduleEntry(
            alarm_id=alarm_id,
            label=label or "Alarm",
            target_time_iso=target_iso,
            target_timestamp=target_dt.timestamp(),
            created_at=time.time(),
            status="ACTIVE",
            entry_type="alarm",
            recurrence=rec,
        )

        self._entries[alarm_id] = entry
        self._arm_waiter(entry)
        self._save_to_disk()

        clock_opened = False
        if open_clock_app:
            try:
                os.startfile("ms-clock:alarm")
                clock_opened = True
            except Exception as e:
                print(f"  [spidy:alarm] Could not open ms-clock:alarm: {e}", flush=True)

        hours = duration_seconds // 3600
        mins = (duration_seconds % 3600) // 60
        if hours > 0 and mins > 0:
            rel_desc = f"in {hours} hour{'s' if hours > 1 else ''} and {mins} minute{'s' if mins > 1 else ''}"
        elif hours > 0:
            rel_desc = f"in {hours} hour{'s' if hours > 1 else ''}"
        elif mins > 0:
            rel_desc = f"in {mins} minute{'s' if mins > 1 else ''}"
        else:
            rel_desc = f"in {duration_seconds} seconds"

        msg = f"Alarm set for {display_time} ({rel_desc})."

        return {
            "success": True,
            "verified": True,
            "alarm_id": alarm_id,
            "id": alarm_id,
            "display_time": display_time,
            "target_time_iso": target_iso,
            "remaining_seconds": duration_seconds,
            "relative_description": rel_desc,
            "clock_app_opened": clock_opened,
            "recurrence": rec,
            "message": msg,
        }

    def create_reminder(
        self,
        reminder_text: str,
        time_str: str,
        recurrence: str = "none",
    ) -> Dict[str, Any]:
        """Create and start a new persistent reminder."""
        target_dt, detected_rec = parse_schedule_time(time_str)
        if not target_dt:
            return {
                "success": False,
                "verified": False,
                "error": f"Could not parse reminder time from '{time_str}'.",
            }

        rec = recurrence if recurrence != "none" else detected_rec
        now = datetime.datetime.now()
        duration_seconds = max(1, int((target_dt - now).total_seconds()))

        rem_id = f"rem_{int(time.time())}_{uuid.uuid4().hex[:4]}"
        target_iso = target_dt.strftime("%Y-%m-%d %I:%M %p")
        display_time = target_dt.strftime("%I:%M %p").lstrip("0")

        entry = ScheduleEntry(
            alarm_id=rem_id,
            label=reminder_text or "Reminder",
            target_time_iso=target_iso,
            target_timestamp=target_dt.timestamp(),
            created_at=time.time(),
            status="ACTIVE",
            entry_type="reminder",
            recurrence=rec,
        )

        self._entries[rem_id] = entry
        self._arm_waiter(entry)
        self._save_to_disk()

        hours = duration_seconds // 3600
        mins = (duration_seconds % 3600) // 60
        if hours > 0 and mins > 0:
            rel_desc = f"in {hours} hour{'s' if hours > 1 else ''} and {mins} minute{'s' if mins > 1 else ''}"
        elif hours > 0:
            rel_desc = f"in {hours} hour{'s' if hours > 1 else ''}"
        elif mins > 0:
            rel_desc = f"in {mins} minute{'s' if mins > 1 else ''}"
        else:
            rel_desc = f"in {duration_seconds} seconds"

        rec_desc = " every day" if rec == "daily" else ""
        msg = f"Reminder set: '{entry.label}' for {display_time}{rec_desc} ({rel_desc})."

        return {
            "success": True,
            "verified": True,
            "reminder_id": rem_id,
            "id": rem_id,
            "label": entry.label,
            "display_time": display_time,
            "target_time_iso": target_iso,
            "remaining_seconds": duration_seconds,
            "relative_description": rel_desc,
            "recurrence": rec,
            "message": msg,
        }

    # =========================================================================
    # CANCELLATION & QUERIES
    # =========================================================================

    def cancel_alarm(self, identifier: Optional[str] = None) -> Dict[str, Any]:
        """Cancel an active alarm by id, label, or cancel the next upcoming alarm."""
        active = [a for a in self._entries.values() if a.status == "ACTIVE" and a.entry_type == "alarm"]
        if not active:
            # Fallback to any active schedule entry
            active = [a for a in self._entries.values() if a.status == "ACTIVE"]

        if not active:
            return {
                "success": False,
                "verified": False,
                "error": "No active alarms or reminders are currently configured.",
                "message": "No active alarms found.",
            }

        target_entry = None
        if identifier:
            ident_clean = identifier.strip().lower()
            for a in active:
                if ident_clean in a.alarm_id.lower() or ident_clean in a.label.lower() or ident_clean in a.target_time_iso.lower():
                    target_entry = a
                    break

        if not target_entry:
            active.sort(key=lambda x: x.target_timestamp)
            target_entry = active[0]

        if target_entry.task and not target_entry.task.done():
            target_entry.task.cancel()
        target_entry.status = "CANCELLED"
        self._save_to_disk()

        display_t = datetime.datetime.fromtimestamp(target_entry.target_timestamp).strftime("%I:%M %p").lstrip("0")
        return {
            "success": True,
            "verified": True,
            "alarm_id": target_entry.alarm_id,
            "id": target_entry.alarm_id,
            "label": target_entry.label,
            "message": f"{target_entry.entry_type.title()} for {display_t} has been cancelled.",
        }

    def cancel_reminder(self, identifier: Optional[str] = None) -> Dict[str, Any]:
        """Cancel an active reminder by id, label, or the next upcoming reminder."""
        active = [a for a in self._entries.values() if a.status == "ACTIVE" and a.entry_type == "reminder"]
        if not active:
            active = [a for a in self._entries.values() if a.status == "ACTIVE"]

        if not active:
            return {
                "success": False,
                "verified": False,
                "error": "No active reminders are currently configured.",
                "message": "No active reminders found.",
            }

        target_entry = None
        if identifier:
            ident_clean = identifier.strip().lower()
            for a in active:
                if ident_clean in a.alarm_id.lower() or ident_clean in a.label.lower() or ident_clean in a.target_time_iso.lower():
                    target_entry = a
                    break

        if not target_entry:
            active.sort(key=lambda x: x.target_timestamp)
            target_entry = active[0]

        if target_entry.task and not target_entry.task.done():
            target_entry.task.cancel()
        target_entry.status = "CANCELLED"
        self._save_to_disk()

        display_t = datetime.datetime.fromtimestamp(target_entry.target_timestamp).strftime("%I:%M %p").lstrip("0")
        return {
            "success": True,
            "verified": True,
            "reminder_id": target_entry.alarm_id,
            "id": target_entry.alarm_id,
            "label": target_entry.label,
            "message": f"Reminder '{target_entry.label}' for {display_t} has been cancelled.",
        }

    def list_alarms(self) -> List[Dict[str, Any]]:
        """Return all alarms."""
        return [a.to_dict() for a in self._entries.values() if a.entry_type == "alarm"]

    def list_reminders(self) -> List[Dict[str, Any]]:
        """Return all reminders."""
        return [a.to_dict() for a in self._entries.values() if a.entry_type == "reminder"]

    def get_active_alarms(self) -> List[Dict[str, Any]]:
        """Return active alarms sorted by soonest target time."""
        active = [a for a in self._entries.values() if a.status == "ACTIVE" and a.entry_type == "alarm"]
        active.sort(key=lambda x: x.target_timestamp)
        return [a.to_dict() for a in active]

    def get_active_reminders(self) -> List[Dict[str, Any]]:
        """Return active reminders sorted by soonest target time."""
        active = [a for a in self._entries.values() if a.status == "ACTIVE" and a.entry_type == "reminder"]
        active.sort(key=lambda x: x.target_timestamp)
        return [a.to_dict() for a in active]

    def is_alarm_configured(self) -> Tuple[bool, str]:
        """Check whether any alarm is configured and return natural summary."""
        active = self.get_active_alarms()
        if not active:
            return False, "No alarms are currently set."
        soonest = active[0]
        dt = datetime.datetime.fromtimestamp(soonest["target_timestamp"])
        disp = dt.strftime("%I:%M %p").lstrip("0")
        rem_sec = soonest["remaining_seconds"]
        hrs = rem_sec // 3600
        mins = (rem_sec % 3600) // 60
        if hrs > 0 and mins > 0:
            rel = f"in about {hrs} hour{'s' if hrs > 1 else ''} and {mins} minutes"
        elif hrs > 0:
            rel = f"in about {hrs} hour{'s' if hrs > 1 else ''}"
        elif mins > 0:
            rel = f"in {mins} minute{'s' if mins > 1 else ''}"
        else:
            rel = "shortly"

        summary = f"Yes, an alarm is configured for {disp} ({rel})."
        return True, summary

    def is_reminder_configured(self) -> Tuple[bool, str]:
        """Check whether any reminder is configured and return natural summary."""
        active = self.get_active_reminders()
        if not active:
            return False, "No reminders are currently set."
        soonest = active[0]
        dt = datetime.datetime.fromtimestamp(soonest["target_timestamp"])
        disp = dt.strftime("%I:%M %p").lstrip("0")
        rem_sec = soonest["remaining_seconds"]
        mins = (rem_sec % 3600) // 60
        summary = f"Yes, you have a reminder '{soonest['label']}' set for {disp} (in {mins} minutes)."
        return True, summary

    # =========================================================================
    # PERSONAL AGENDA & TASK LIFECYCLE (MILESTONE 1)
    # =========================================================================

    def create_task(
        self,
        title: str,
        due_time_str: Optional[str] = None,
        priority: str = "NORMAL",
        notes: str = "",
        category: str = "general",
    ) -> ScheduleEntry:
        """Create a persistent personal agenda task with 15-second idempotency window."""
        clean_title = (title or "Untitled Task").strip()
        norm_priority = priority.upper().strip()
        if norm_priority not in ("URGENT", "HIGH", "NORMAL", "LOW"):
            norm_priority = "NORMAL"

        target_dt, _ = parse_schedule_time(due_time_str) if due_time_str else (None, "none")
        target_ts = target_dt.timestamp() if target_dt else 0.0
        iso_str = target_dt.strftime("%Y-%m-%d %I:%M %p") if target_dt else ""

        now_ts = time.time()
        # Safeguard 2: Idempotency Window (15 seconds)
        # Prevents accidental duplicate task creation from rapid voice retries or repeated utterances
        # while permitting intentional duplicate commitments created later.
        for existing in self._entries.values():
            if (
                existing.entry_type == "task"
                and existing.status == "ACTIVE"
                and existing.label.lower().strip() == clean_title.lower().strip()
                and abs(existing.target_timestamp - target_ts) < 60
                and (now_ts - existing.created_at) < 15.0
            ):
                print(f"  [spidy:agenda] Idempotent duplicate suppressed within 15s window: '{clean_title}'", flush=True)
                return existing

        task_id = f"task_{int(now_ts)}_{uuid.uuid4().hex[:4]}"
        entry = ScheduleEntry(
            alarm_id=task_id,
            label=clean_title,
            target_time_iso=iso_str,
            target_timestamp=target_ts,
            created_at=now_ts,
            status="ACTIVE",
            entry_type="task",
            recurrence="none",
            priority=norm_priority,
            notes=notes,
            category=category,
        )
        self._entries[task_id] = entry
        self._save_to_disk()
        print(f"  [spidy:agenda] Created task '{clean_title}' (id={task_id}, due={iso_str or 'none'}, priority={norm_priority})", flush=True)
        return entry

    def complete_task(self, task_id_or_keyword: str) -> Tuple[Optional[ScheduleEntry], List[ScheduleEntry]]:
        """Mark an agenda task as COMPLETED.
        Safeguard 3: If multiple active tasks match the keyword, returns (None, candidates)
        to trigger explicit user clarification rather than guessing.
        """
        q = (task_id_or_keyword or "").strip().lower()
        active_tasks = [e for e in self._entries.values() if e.entry_type == "task" and e.status == "ACTIVE"]

        if not q or not active_tasks:
            return None, []

        # 1. Exact ID match
        for t in active_tasks:
            if t.alarm_id.lower() == q or t.alarm_id.lower().endswith(q):
                t.status = "COMPLETED"
                t.completed_at = time.time()
                self._save_to_disk()
                return t, []

        # 2. Keyword match against label
        candidates = [t for t in active_tasks if q in t.label.lower()]
        if len(candidates) > 1:
            # Ambiguous: multiple matching tasks
            return None, candidates
        elif len(candidates) == 1:
            matched = candidates[0]
            matched.status = "COMPLETED"
            matched.completed_at = time.time()
            self._save_to_disk()
            return matched, []

        return None, []

    def reschedule_task(self, task_id_or_keyword: str, new_time_str: str) -> Tuple[Optional[ScheduleEntry], List[ScheduleEntry]]:
        """Reschedule a task deadline.
        Safeguard 3: If multiple active tasks match the keyword, returns (None, candidates).
        """
        q = (task_id_or_keyword or "").strip().lower()
        active_tasks = [e for e in self._entries.values() if e.entry_type == "task" and e.status == "ACTIVE"]

        if not q or not active_tasks:
            return None, []

        target_dt, _ = parse_schedule_time(new_time_str)
        if not target_dt:
            return None, []

        matched_entry: Optional[ScheduleEntry] = None
        # Exact ID match
        for t in active_tasks:
            if t.alarm_id.lower() == q or t.alarm_id.lower().endswith(q):
                matched_entry = t
                break

        if not matched_entry:
            candidates = [t for t in active_tasks if q in t.label.lower()]
            if len(candidates) > 1:
                return None, candidates
            elif len(candidates) == 1:
                matched_entry = candidates[0]

        if matched_entry:
            matched_entry.target_timestamp = target_dt.timestamp()
            matched_entry.target_time_iso = target_dt.strftime("%Y-%m-%d %I:%M %p")
            self._save_to_disk()
            return matched_entry, []

        return None, []

    def list_agenda_items(
        self,
        status: Optional[str] = "ACTIVE",
        priority: Optional[str] = None,
        category: Optional[str] = None,
    ) -> List[ScheduleEntry]:
        """Return agenda tasks filtered by status, priority, or category."""
        items = [e for e in self._entries.values() if e.entry_type == "task"]
        if status:
            s_norm = status.upper().strip()
            items = [e for e in items if e.status == s_norm]
        if priority:
            p_norm = priority.upper().strip()
            items = [e for e in items if e.priority == p_norm]
        if category:
            c_norm = category.lower().strip()
            items = [e for e in items if e.category.lower() == c_norm]
        items.sort(key=lambda x: (x.target_timestamp if x.target_timestamp > 0 else float("inf"), x.created_at))
        return items

    def get_todays_agenda(self) -> List[ScheduleEntry]:
        """Return tasks and reminders due today or overdue."""
        now = datetime.datetime.now()
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        end_of_day = now.replace(hour=23, minute=59, second=59, microsecond=999999).timestamp()

        results = []
        for e in self._entries.values():
            if e.status != "ACTIVE":
                continue
            if e.entry_type in ("task", "reminder"):
                # Due today, overdue, or untimed tasks created today
                if (start_of_day <= e.target_timestamp <= end_of_day) or e.is_overdue() or (e.target_timestamp == 0.0 and e.created_at >= start_of_day):
                    results.append(e)

        # Sort: Overdue first, then by priority, then by earliest timestamp
        def _sort_key(item: ScheduleEntry):
            overdue_weight = 0 if item.is_overdue() else 1
            priority_weight = {"URGENT": 0, "HIGH": 1, "NORMAL": 2, "LOW": 3}.get(item.priority, 2)
            ts = item.target_timestamp if item.target_timestamp > 0 else float("inf")
            return (overdue_weight, priority_weight, ts)

        results.sort(key=_sort_key)
        return results

    def get_overdue_tasks(self) -> List[ScheduleEntry]:
        """Return active tasks whose deadline has already elapsed."""
        now_ts = time.time()
        return [e for e in self._entries.values() if e.is_overdue(now_ts)]

    def get_entry(self, entry_id: str) -> Optional[ScheduleEntry]:
        """Lookup schedule entry by unique ID."""
        return self._entries.get(entry_id)


# Global singleton instance
alarm_service = AlarmService()
