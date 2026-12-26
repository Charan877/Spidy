"""
SPIDY Voice — Lightweight Persistent & Working Memory Architecture
===================================================================
Provides durable long-term and short-term working memory without bloat:
- WorkingMemory:
  - Tracks immediate interaction state, active task, current foreground app,
    recent tool observations, and recent requests.
- PersistentMemory:
  - Persists durable facts across application restarts.
  - Controlled write rules: Only stores explicit user facts, confirmed preferences,
    stable project context, and frequently accessed apps.
  - Semantic operations: remember, recall, update, forget.
  - Relevancy scoring: Retrieves only the top relevant facts for a prompt instead
    of dumping full memory history, saving tokens and keeping latency low.
"""

import datetime
import json
import os
import re
import shutil
import tempfile
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Any, Deque, Dict, List, Optional, Tuple

from spidy_state_store import SpidyStateStore

_SENSITIVE_PATTERNS = (
    re.compile(r"\b(?:sk-[a-zA-Z0-9_\-]{12,}|AIza[0-9A-Za-z_\-]{16,}|ghp_[0-9A-Za-z]{16,})\b"),
    re.compile(r"\b(?:api[_ -]?key|secret|password|passwd|bearer\s+|access[_ -]?token|refresh[_ -]?token|otp|cvv)\b", re.IGNORECASE),
    re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
)


def is_sensitive_content(text: str) -> bool:
    """Detect credentials, API keys, passwords, OTPs, or payment-like strings."""
    s = str(text or "")
    if not s.strip():
        return False
    return any(p.search(s) for p in _SENSITIVE_PATTERNS)


def resolve_temporal_range(
    query: str,
    now_dt: Optional[datetime.datetime] = None,
) -> Optional[Tuple[str, str, str]]:
    """Resolve natural time references ('today', 'yesterday', 'last week', 'earlier') to (from_iso, to_iso, label)."""
    q = (query or "").lower()
    base = (now_dt or datetime.datetime.now()).date()
    if re.search(r"\byesterday\b", q):
        d = (base - datetime.timedelta(days=1)).isoformat()
        return (d, d, "yesterday")
    if re.search(r"\btoday\b|\bthis morning\b|\bearlier today\b", q):
        d = base.isoformat()
        return (d, d, "today")
    if re.search(r"\blast week\b|\bpast week\b|\bthis week\b|\brecent days\b", q):
        start = (base - datetime.timedelta(days=7)).isoformat()
        return (start, base.isoformat(), "last week")
    if re.search(r"\bearlier\b|\bprevious\b|\bbefore\b|\blast time\b", q):
        start = (base - datetime.timedelta(days=30)).isoformat()
        return (start, base.isoformat(), "earlier discussions")
    return None


DEFAULT_MEMORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "memory_store.json")


@dataclass
class MemoryEntry:
    key: str
    value: Any
    category: str = "user_facts"  # user_facts, user_preferences, project_context, frequent_apps
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    access_count: int = 0
    confidence: float = 1.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MemoryEntry":
        return cls(
            key=data.get("key", ""),
            value=data.get("value"),
            category=data.get("category", "user_facts"),
            created_at=data.get("created_at", time.time()),
            updated_at=data.get("updated_at", time.time()),
            access_count=data.get("access_count", 0),
            confidence=data.get("confidence", 1.0),
        )


class WorkingMemory:
    """Ephemeral, high-speed memory for the active desktop session."""

    def __init__(self, max_history: int = 8):
        self.max_history = max_history
        self.recent_requests: Deque[str] = deque(maxlen=max_history)
        self.recent_tool_results: Deque[Dict[str, Any]] = deque(maxlen=6)
        self.current_task: Optional[str] = None
        self.active_application: Optional[str] = None
        self.last_interaction_time: float = time.time()
        self._data: Dict[str, Any] = {}

    def set(self, key: str, value: Any):
        self._data[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def clear(self):
        self._data.clear()
        self.recent_requests.clear()
        self.recent_tool_results.clear()
        self.current_task = None
        self.active_application = None

    def snapshot(self) -> Dict[str, Any]:
        return dict(self._data)

    def record_request(self, query: str):
        self.recent_requests.append(query)
        self.last_interaction_time = time.time()

    def record_tool_result(self, tool_name: str, success: bool, summary: str):
        self.recent_tool_results.append({
            "tool": tool_name,
            "success": success,
            "summary": summary[:140],
            "time": time.time(),
        })

    def set_task(self, task: Optional[str]):
        self.current_task = task

    def set_active_app(self, app_name: Optional[str]):
        self.active_application = app_name

    def to_context_summary(self) -> str:
        lines = []
        if self.current_task:
            lines.append(f"Current Active Task: {self.current_task}")
        if self.active_application:
            lines.append(f"Foreground Application: {self.active_application}")
        if self.recent_requests:
            lines.append(f"Recent Requests: {'; '.join(list(self.recent_requests)[-3:])}")
        return "\n".join(lines)


class PersistentMemoryStore:
    """Durable SQLite + JSON-backed store with atomic writes, thread safety, and crash resilience."""

    def __init__(self, storage_path: str = DEFAULT_MEMORY_FILE, db_path: Optional[str] = None):
        self.storage_path = storage_path
        if db_path is not None:
            self.db_path = db_path
        else:
            stem, _ = os.path.splitext(os.path.abspath(storage_path))
            self.db_path = f"{stem}.db"
        self.state_store = SpidyStateStore(db_path=self.db_path)
        self._entries: Dict[str, MemoryEntry] = {}
        self._lock = threading.RLock()
        self.load()

    def load(self):
        with self._lock:
            try:
                db_rows = self.state_store.load_all_memories()
                if db_rows:
                    self._entries = {k: MemoryEntry.from_dict(v) for k, v in db_rows.items()}
                    return
            except Exception as e:
                print(f"  [spidy:memory] SQLite load notice: {e}")

            if not os.path.exists(self.storage_path):
                self._entries = {}
                return
            try:
                with open(self.storage_path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                self._entries = {k: MemoryEntry.from_dict(v) for k, v in raw.items()}
                # One-time migration from legacy JSON into SQLite
                for entry in self._entries.values():
                    self.state_store.upsert_memory(
                        key=entry.key,
                        value=entry.value,
                        category=entry.category,
                        created_at=entry.created_at,
                        updated_at=entry.updated_at,
                        access_count=entry.access_count,
                        confidence=entry.confidence,
                    )
            except (json.JSONDecodeError, ValueError) as err:
                # Corrupted JSON handling: archive corrupted file to prevent permanent loss
                backup_path = f"{self.storage_path}.corrupt_{int(time.time())}"
                try:
                    shutil.copy2(self.storage_path, backup_path)
                    print(f"  [spidy:memory] Archived corrupt memory file to '{backup_path}': {err}")
                except Exception:
                    pass
                self._entries = {}
            except Exception as e:
                print(f"  [spidy:memory] Error loading memory store: {e}")
                self._entries = {}

    def save(self):
        """Atomically persist memories to SQLite and JSON backup."""
        with self._lock:
            try:
                for entry in self._entries.values():
                    self.state_store.upsert_memory(
                        key=entry.key,
                        value=entry.value,
                        category=entry.category,
                        created_at=entry.created_at,
                        updated_at=entry.updated_at,
                        access_count=entry.access_count,
                        confidence=entry.confidence,
                    )
            except Exception as e:
                print(f"  [spidy:memory] Failed to persist SQLite memory store: {e}", flush=True)
            try:
                store_dir = os.path.dirname(self.storage_path)
                if store_dir and not os.path.exists(store_dir):
                    os.makedirs(store_dir, exist_ok=True)
                serializable = {k: v.to_dict() for k, v in self._entries.items()}
                with tempfile.NamedTemporaryFile("w", dir=store_dir, delete=False, encoding="utf-8") as tf:
                    json.dump(serializable, tf, indent=2)
                    temp_name = tf.name
                os.replace(temp_name, self.storage_path)
            except Exception as e:
                print(f"  [spidy:memory] Failed to persist memory store: {e}", flush=True)

    def remember(self, key: str, value: Any, category: str = "user_facts", confidence: float = 1.0) -> bool:
        """Store or update a durable fact."""
        clean_key = key.strip().lower()
        now = time.time()
        with self._lock:
            if clean_key in self._entries:
                entry = self._entries[clean_key]
                entry.value = value
                entry.category = category
                entry.confidence = confidence
                entry.updated_at = now
                entry.access_count += 1
            else:
                self._entries[clean_key] = MemoryEntry(
                    key=clean_key,
                    value=value,
                    category=category,
                    confidence=confidence,
                    created_at=now,
                    updated_at=now,
                    access_count=1,
                )
            self.save()
            return True

    def get(self, key: str, default: Any = None) -> Any:
        clean = key.strip().lower()
        with self._lock:
            if clean in self._entries:
                return self._entries[clean].value
            return default

    def search(self, query: str, category: Optional[str] = None, max_results: int = 4) -> List[MemoryEntry]:
        """Retrieve relevant durable memories scored by keyword matching without write-on-read disk flushing."""
        q_words = set(re.findall(r"[a-zA-Z0-9]+", query.lower()))
        scored: List[Tuple[float, MemoryEntry]] = []

        with self._lock:
            for entry in self._entries.values():
                if category and entry.category != category:
                    continue
                combined_text = f"{entry.key.replace('_', ' ')} {str(entry.value).replace('_', ' ')}".lower()
                entry_words = set(re.findall(r"[a-zA-Z0-9]+", combined_text))
                overlap = len(q_words.intersection(entry_words))
                key_in_q = any(w in query.lower() for w in entry_words if len(w) > 2)
                if overlap > 0 or key_in_q or query.lower() in combined_text:
                    score = overlap * 2.0 + (1.0 if key_in_q else 0.0)
                    entry.access_count += 1
                    scored.append((score, entry))

            scored.sort(key=lambda x: x[0], reverse=True)
            # Retain in-memory access_count update without forcing costly disk write on every read
            return [entry for _, entry in scored[:max_results]]

    def recall(self, query: str, category: Optional[str] = None, max_results: int = 4) -> List[Dict[str, Any]]:
        return [entry.to_dict() for entry in self.search(query, category=category, max_results=max_results)]

    def update(self, key: str, value: Any, category: Optional[str] = None) -> bool:
        clean_key = key.strip().lower()
        with self._lock:
            if clean_key in self._entries:
                self._entries[clean_key].value = value
                if category:
                    self._entries[clean_key].category = category
                self._entries[clean_key].updated_at = time.time()
                self.save()
                return True
            return self.remember(key, value, category or "user_facts")

    def forget(self, key: str, category: Optional[str] = None) -> bool:
        clean_key = key.strip().lower()
        with self._lock:
            if clean_key in self._entries:
                if category and self._entries[clean_key].category != category:
                    return False
                del self._entries[clean_key]
                try:
                    self.state_store.delete_memory(clean_key, category=category)
                except Exception:
                    pass
                self.save()
                return True
            return False

    def list_all(self, category: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            if category:
                return [v.to_dict() for v in self._entries.values() if v.category == category]
            return [v.to_dict() for v in self._entries.values()]

    def clear(self):
        with self._lock:
            self._entries.clear()
            try:
                self.state_store.clear_memories()
            except Exception:
                pass
            self.save()


class MemoryManager:
    """Unified Memory Director managing working and persistent memory."""

    def __init__(self, storage_path: str = DEFAULT_MEMORY_FILE):
        self.working = WorkingMemory()
        self.persistent = PersistentMemoryStore(storage_path=storage_path)

    def record_interaction(self, query: str, session_id: str = ""):
        q_clean = (query or "").strip()
        if not q_clean:
            return
        q_lower = q_clean.lower()
        today_iso = datetime.date.today().isoformat()
        sens = "secret" if is_sensitive_content(q_clean) else "normal"
        # Never store raw secrets/API keys/passwords in WorkingMemory exposed to external LLMs
        if sens != "secret":
            self.working.record_request(q_clean)

        # Explicit memory commands -> durable fact + episodic record
        rem_m = re.match(r"^(?:remember(?:\s+that)?|note(?:\s+that)?)\s+(.+)$", q_clean, re.IGNORECASE)
        if rem_m:
            fact = rem_m.group(1).strip()
            fact_key = self._normalize_memory_key(fact)
            if sens != "secret":
                self.persistent.remember(key=fact_key, value=fact, category="user_facts")
            self.record_episode(
                kind="fact",
                key=fact_key,
                content=fact,
                event_date=today_iso,
                source_session=session_id,
                sensitivity=sens,
            )
            return

        # Decisions explicitly stated in conversation
        dec_m = re.match(r"^(?:we\s+decided(?:\s+to)?|i\s+decided(?:\s+to)?|let's\s+go\s+with|decision:)\s+(.+)$", q_clean, re.IGNORECASE)
        if dec_m:
            dec_text = dec_m.group(1).strip()
            self.record_episode(
                kind="decision",
                key=self._normalize_memory_key(dec_text),
                content=dec_text,
                event_date=today_iso,
                source_session=session_id,
                sensitivity=sens,
            )
            return

        # Record substantive non-secret discussion notes (skip tiny greetings/commands)
        if sens == "normal" and len(q_clean.split()) >= 5 and not q_lower.startswith(("what ", "when ", "where ", "who ", "how ", "why ")):
            self.record_episode(
                kind="discussion",
                key="",
                content=q_clean[:320],
                event_date=today_iso,
                source_session=session_id,
                sensitivity="normal",
            )

    @staticmethod
    def _normalize_memory_key(text: str) -> str:
        words = re.findall(r"[a-zA-Z0-9]+", (text or "").lower())
        return "_".join(words[:5])[:48] or "note"

    def record_episode(
        self,
        kind: str,
        content: str,
        key: str = "",
        event_date: Optional[str] = None,
        source_session: str = "",
        sensitivity: Optional[str] = None,
        supersedes_key: Optional[str] = None,
    ) -> int:
        """Persist a deduplicated episodic memory event, superseding conflicting active facts/decisions."""
        clean_kind = (kind or "discussion").strip().lower()
        clean_content = (content or "").strip()
        if not clean_content:
            return 0
        eff_date = event_date or datetime.date.today().isoformat()
        eff_key = (key or "").strip().lower()
        eff_sens = sensitivity or ("secret" if is_sensitive_content(clean_content) else "normal")
        store = self.persistent.state_store

        # Deduplicate exact active entry
        existing = store.list_memory_events(
            kind=clean_kind,
            key=eff_key or None,
            day_date=eff_date if not eff_key else None,
            include_superseded=False,
            include_private=True,
            limit=25,
        )
        for ex in existing:
            if ex["content"].strip().lower() == clean_content.lower():
                store.update_memory_event(ex["id"], status="active", sensitivity=eff_sens)
                return int(ex["id"])

        # Supersede prior active fact/preference/decision sharing the same key
        supersedes_id: Optional[int] = None
        match_key = (supersedes_key or eff_key).strip().lower()
        if match_key and clean_kind in ("fact", "preference", "decision"):
            prior = store.list_memory_events(
                kind=clean_kind,
                key=match_key,
                include_superseded=False,
                include_private=True,
                limit=10,
            )
            for p in prior:
                supersedes_id = int(p["id"])
                store.update_memory_event(p["id"], status="superseded")
            if clean_kind in ("fact", "preference") and eff_sens == "normal":
                self.persistent.remember(key=match_key, value=clean_content, category="user_facts")

        return store.add_memory_event(
            kind=clean_kind,
            key=eff_key or match_key,
            content=clean_content,
            event_date=eff_date,
            source_session=source_session,
            sensitivity=eff_sens,
            status="active",
            supersedes_id=supersedes_id,
        )

    def generate_daily_summary(self, day_date: Optional[str] = None) -> Dict[str, Any]:
        """Generate and persist a real, non-fabricated daily summary from stored turns, events, and tasks."""
        target_date = day_date or datetime.date.today().isoformat()
        store = self.persistent.state_store
        turns = store.load_turns_for_date(target_date, limit=120)
        events = store.list_memory_events(day_date=target_date, include_superseded=False, include_private=False, limit=60)
        tasks = store.list_tasks_for_date(target_date, limit=40)

        decisions = [e["content"] for e in events if e["kind"] == "decision"][:8]
        discussions = [e["content"] for e in events if e["kind"] in ("discussion", "fact", "preference")][:8]
        if not discussions and turns:
            discussions = [
                t["content"][:180]
                for t in turns
                if t.get("role") == "user" and not is_sensitive_content(t.get("content", ""))
            ][:6]

        completed: List[str] = []
        unresolved: List[str] = []
        for t in tasks:
            label = (t.get("normalized_goal") or t.get("original_request") or t.get("task_id") or "Task")[:120]
            st = str(t.get("status") or "").upper()
            if st in ("SUCCEEDED", "SUCCESS"):
                completed.append(label)
            elif st not in ("CANCELLED",):
                unresolved.append(f"{label} ({st})")
        for e in events:
            if e["kind"] == "unfinished_task" and e["status"] == "active":
                unresolved.append(e["content"][:120])

        parts: List[str] = []
        if discussions:
            parts.append(f"Discussions: {'; '.join(d[:90] for d in discussions[:3])}.")
        if decisions:
            parts.append(f"Decisions: {'; '.join(d[:90] for d in decisions[:3])}.")
        if completed:
            parts.append(f"Completed: {'; '.join(completed[:3])}.")
        if unresolved:
            parts.append(f"Unfinished: {'; '.join(unresolved[:3])}.")
        summary_text = " ".join(parts) if parts else f"No recorded non-sensitive activity on {target_date}."

        store.upsert_daily_summary(
            day_date=target_date,
            summary_text=summary_text,
            decisions=decisions,
            completed=completed,
            unresolved=unresolved,
            discussions=discussions,
        )
        return store.load_daily_summary(target_date) or {
            "day_date": target_date,
            "summary_text": summary_text,
            "decisions": decisions,
            "completed": completed,
            "unresolved": unresolved,
            "discussions": discussions,
        }

    def list_daily_summaries(self, limit: int = 14) -> List[Dict[str, Any]]:
        return self.persistent.state_store.list_daily_summaries(limit=limit)

    def remember(self, key: str, value: Any, category: str = "user_facts", confidence: float = 1.0) -> bool:
        return self.persistent.remember(key, value, category, confidence=confidence)

    def recall(self, query: str, category: Optional[str] = None, max_results: int = 4) -> Any:
        clean = query.strip().lower()
        if clean in self.persistent._entries:
            return self.persistent._entries[clean].value
        results = self.persistent.search(query, category=category, max_results=max_results)
        if results:
            return results[0].value
        return None

    def search(self, query: str, category: Optional[str] = None, max_results: int = 4) -> List[MemoryEntry]:
        return self.persistent.search(query, category=category, max_results=max_results)

    def update(self, key: str, value: Any, category: Optional[str] = None) -> bool:
        return self.persistent.update(key, value, category)

    def forget(self, key: str, category: Optional[str] = None) -> bool:
        return self.persistent.forget(key, category)

    def update_working_context(self, key: str, value: Any):
        self.working.set(key, value)

    def get_relevant_context(self, user_request: str, include_private: bool = False) -> str:
        """
        Produce a compact, token-efficient context snippet combining active working memory,
        non-sensitive durable facts, temporal daily summaries/episodes, and unfinished tasks.
        """
        lines = []
        store = self.persistent.state_store

        # 1. Active working memory summary
        working_sum = self.working.to_context_summary()
        if working_sum:
            lines.append(working_sum)

        # 2. Top-relevant persistent facts (never expose sensitive/secret values to external LLMs)
        relevant = self.persistent.search(user_request, max_results=4)
        safe_facts = []
        for r in relevant:
            if not include_private and (is_sensitive_content(r.key) or is_sensitive_content(str(r.value))):
                continue
            safe_facts.append(f"- {r.key}: {r.value}")
        if safe_facts:
            lines.append("Relevant Durable Memories:\n" + "\n".join(safe_facts[:3]))

        # 3. Temporal / episodic recall (today, yesterday, last week, earlier)
        t_range = resolve_temporal_range(user_request)
        if t_range is not None:
            d_from, d_to, t_label = t_range
            if d_from == d_to:
                ds = store.load_daily_summary(d_from)
                if ds and ds.get("summary_text"):
                    lines.append(f"Summary for {t_label} ({d_from}):\n{ds['summary_text']}")
            ep_events = store.list_memory_events(
                date_from=d_from,
                date_to=d_to,
                include_superseded=False,
                include_private=include_private,
                limit=6,
            )
            if ep_events:
                ep_lines = [f"- [{e['kind']} | {e['event_date']}] {e['content'][:160]}" for e in ep_events]
                lines.append(f"Memories from {t_label}:\n" + "\n".join(ep_lines))
        else:
            # Keyword episodic recall for general references
            ep_hits = store.list_memory_events(
                query=user_request,
                include_superseded=False,
                include_private=include_private,
                limit=3,
            )
            if ep_hits:
                ep_lines = [f"- [{e['kind']} | {e['event_date']}] {e['content'][:140]}" for e in ep_hits]
                lines.append("Related Past Context:\n" + "\n".join(ep_lines))

        # 4. Unfinished persisted tasks across restarts
        try:
            unfinished = store.list_task_checkpoints(limit=3, active_only=True)
            if unfinished:
                u_lines = [
                    f"- [{t.get('status')}] {(t.get('normalized_goal') or t.get('original_request') or t.get('task_id'))[:120]}"
                    for t in unfinished
                ]
                lines.append("Unfinished Tasks:\n" + "\n".join(u_lines))
        except Exception:
            pass

        return "\n".join(lines)


# Global singleton instance
memory_manager = MemoryManager()
