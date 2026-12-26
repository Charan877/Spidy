"""
SPIDY Voice — Conversational Grounding, Coreference Resolution & Rolling Context Engine
========================================================================================
Maintains bounded conversational session memory and context across turns:
- Multi-turn conversational entity tracking (people, places, organizations, concepts, apps)
- Coreference & anaphora resolution for pronouns: he, she, it, they, that, this, the former, the latter, previous
- Preserves desktop runtime bindings: active application, focused window, browser URL, recent tasks
- Ambiguity detection & safety guards against executing consequential actions on uncertain references
- Rolling conversation summarization: compresses older turns into structured summaries while retaining recent turns
- Prevents context amnesia without token explosion or duplicate summaries
"""

from dataclasses import dataclass, field
from enum import Enum
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple


class EntityCategory(str, Enum):
    PERSON = "person"
    LOCATION = "location"
    ORGANIZATION = "organization"
    APPLICATION = "application"
    TOPIC = "topic"
    CONCEPT = "concept"
    TASK = "task"
    URL = "url"


@dataclass
class ConversationalEntity:
    name: str
    category: EntityCategory
    gender: Optional[str] = "neutral"  # "male", "female", "neutral"
    is_plural: bool = False
    turn_index: int = 0
    timestamp: float = field(default_factory=time.time)
    source_role: str = "user"
    context_snippet: str = ""


@dataclass
class ConversationTurn:
    role: str
    content: str
    timestamp: float = field(default_factory=time.time)
    tool_executed: Optional[str] = None
    tool_success: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)
    entities: List[ConversationalEntity] = field(default_factory=list)


@dataclass
class DesktopContextState:
    active_app: Optional[str] = None
    active_window_title: Optional[str] = None
    active_window_hwnd: Optional[int] = None
    active_browser_url: Optional[str] = None
    last_query: Optional[str] = None
    last_search_results: Optional[List[Dict[str, Any]]] = None
    last_tool_executed: Optional[str] = None
    last_tool_result: Optional[Dict[str, Any]] = None
    active_task_id: Optional[str] = None
    recent_tasks: List[str] = field(default_factory=list)
    previous_app: Optional[str] = None
    last_topic: Optional[str] = None
    # Verified Multi-Application Tracking
    active_apps: List[str] = field(default_factory=list)
    recent_apps: List[str] = field(default_factory=list)
    app_status_map: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    # Agenda and Briefing Context (Milestone 1)
    last_briefing_items: List[Dict[str, Any]] = field(default_factory=list)
    active_agenda_item_id: Optional[str] = None
    active_agenda_item_title: Optional[str] = None


@dataclass
class RollingSummary:
    session_id: str
    summary_text: str = ""
    key_entities: Dict[str, str] = field(default_factory=dict)  # name -> category
    user_preferences: List[str] = field(default_factory=list)
    decisions: List[str] = field(default_factory=list)
    user_instructions: List[str] = field(default_factory=list)
    active_tasks: List[str] = field(default_factory=list)
    unresolved_questions: List[str] = field(default_factory=list)
    tool_observations: List[str] = field(default_factory=list)
    summarized_turn_count: int = 0
    last_summarized_timestamp: float = field(default_factory=time.time)

    def to_prompt_block(self) -> str:
        lines = []
        if self.key_entities:
            ent_strs = [f"{k} ({v})" for k, v in list(self.key_entities.items())[:8]]
            lines.append(f"- Discussed Entities: {', '.join(ent_strs)}")
        if self.user_instructions:
            lines.append(f"- Key User Instructions: {'; '.join(self.user_instructions[-3:])}")
        if self.decisions:
            lines.append(f"- Decisions Made: {'; '.join(self.decisions[-3:])}")
        if self.tool_observations:
            lines.append(f"- Completed Actions & Observations: {'; '.join(self.tool_observations[-3:])}")
        if self.user_preferences:
            lines.append(f"- User Preferences Stated: {'; '.join(self.user_preferences[-3:])}")
        if self.unresolved_questions:
            lines.append(f"- Pending Topics: {'; '.join(self.unresolved_questions[-2:])}")
        return "\n".join(lines)


# Stop words that start sentences with capitals but are not named entities
STOP_CAPITALS = {
    "The", "A", "An", "What", "When", "Where", "Why", "Who", "How", "Which",
    "Is", "Are", "Was", "Were", "Do", "Does", "Did", "Can", "Could", "Should",
    "Would", "May", "Might", "Must", "Will", "Shall", "Please", "Yes", "No",
    "Sure", "Yeah", "Yep", "Nope", "Hey", "Hi", "Hello", "Thanks", "Thank",
    "Okay", "Ok", "Well", "Just", "Also", "Now", "Then", "So", "If", "Because",
    "Although", "Since", "And", "Or", "But", "For", "Nor", "Yet", "In", "On",
    "At", "To", "From", "By", "With", "About", "Against", "Between", "Into",
    "Through", "During", "Before", "After", "Above", "Below", "I", "You", "He",
    "She", "It", "We", "They", "My", "Your", "His", "Her", "Their", "Our", "Its",
    "Done", "Systems", "Ready", "Checked", "Found", "Running", "Failed", "Notice",
    # Temporal & Calendar words
    "January", "February", "March", "April", "May", "June", "July", "August",
    "September", "October", "November", "December", "Monday", "Tuesday", "Wednesday",
    "Thursday", "Friday", "Saturday", "Sunday", "Today", "Yesterday", "Tomorrow"
}

FEMALE_NAMES = {
    "marie", "curie", "ava", "ada", "sarah", "emma", "olivia", "sophia",
    "isabella", "mia", "amelia", "harper", "evelyn", "grace", "chloe",
    "victoria", "elizabeth", "mary", "anna", "alice", "diana", "katherine"
}

MALE_NAMES = {
    "christopher", "nolan", "albert", "einstein", "alan", "turing", "elon",
    "musk", "sam", "altman", "bill", "gates", "steve", "jobs", "john",
    "david", "michael", "james", "robert", "william", "richard", "charles",
    "niels", "bohr", "stephen", "hawking", "isaac", "newton"
}

KNOWN_APPS = {
    "notepad", "calculator", "chrome", "google chrome", "edge", "microsoft edge",
    "terminal", "windows terminal", "cmd", "command prompt", "spotify", "clock",
    "windows clock", "vs code", "visual studio code", "file explorer", "task manager"
}


def extract_entities_from_text(text: str, role: str = "user", turn_index: int = 0) -> List[ConversationalEntity]:
    """Linguistically extracts entities from turn content."""
    entities: List[ConversationalEntity] = []
    if not text or not text.strip():
        return entities

    clean_text = text.strip()

    # 1. Quoted titles or expressions: "Interstellar", 'Abbey Road'
    for q_match in re.finditer(r'["\']([^"\']{2,60})["\']', clean_text):
        q_name = q_match.group(1).strip()
        if q_name and not any(e.name.lower() == q_name.lower() for e in entities):
            entities.append(ConversationalEntity(
                name=q_name,
                category=EntityCategory.TOPIC,
                gender="neutral",
                turn_index=turn_index,
                source_role=role,
                context_snippet=clean_text[:100],
            ))

    # 2. Capitalized phrases (Proper Nouns: e.g. "Christopher Nolan", "Eiffel Tower", "Marie Curie")
    for prop_match in re.finditer(r'\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\b', clean_text):
        phrase = prop_match.group(1).strip()
        words = phrase.split()
        if len(words) == 1 and words[0] in STOP_CAPITALS:
            continue
        if words[0] in STOP_CAPITALS and len(words) > 1 and words[0] != "The":
            phrase = " ".join(words[1:])
            words = phrase.split()
        if not phrase or len(phrase) <= 1:
            continue

        lower_phrase = phrase.lower()
        if any(e.name.lower() == lower_phrase for e in entities):
            continue

        cat = EntityCategory.CONCEPT
        gender = "neutral"
        is_plural = False

        # Work/Media heuristic
        is_work_or_title = bool(re.search(
            r'\b(?:known\s+for|directed|movie|film|album|song|single|called|titled|starred\s+in|drama|biopic|series|documentary|novel|book)\s+.*?' + re.escape(phrase),
            clean_text, re.IGNORECASE
        ) or re.search(
            re.escape(phrase) + r'.*?\b(?:was\s+released|came\s+out|premiered|grossed|box\s+office)\b',
            clean_text, re.IGNORECASE
        ))

        first_word = words[0].lower()
        last_word = words[-1].lower()
        if not is_work_or_title and any(w in FEMALE_NAMES for w in [first_word, last_word]):
            cat = EntityCategory.PERSON
            gender = "female"
        elif not is_work_or_title and any(w in MALE_NAMES for w in [first_word, last_word]):
            cat = EntityCategory.PERSON
            gender = "male"
        elif any(k in lower_phrase for k in ("tower", "bridge", "street", "city", "country", "paris", "london", "bangalore", "tokyo", "new york", "india")):
            cat = EntityCategory.LOCATION
            gender = "neutral"
        elif any(k in lower_phrase for k in ("company", "inc", "corp", "foundation", "institute", "organization", "google", "microsoft", "apple", "openai", "beatles")):
            cat = EntityCategory.ORGANIZATION
            is_plural = ("beatles" in lower_phrase)
        elif lower_phrase in KNOWN_APPS:
            cat = EntityCategory.APPLICATION
        else:
            if re.search(r'\b(?:dr\.|mr\.|prof\.|director|actor|author|physicist|engineer|scientist|president)\s+' + re.escape(phrase), clean_text, re.IGNORECASE):
                cat = EntityCategory.PERSON
                gender = "male"
            elif re.search(r'\b(?:mrs\.|ms\.|actress)\s+' + re.escape(phrase), clean_text, re.IGNORECASE):
                cat = EntityCategory.PERSON
                gender = "female"
            else:
                cat = EntityCategory.TOPIC

        entities.append(ConversationalEntity(
            name=phrase,
            category=cat,
            gender=gender,
            is_plural=is_plural,
            turn_index=turn_index,
            source_role=role,
            context_snippet=clean_text[:100],
        ))

    # 3. Known Applications
    lower_text = clean_text.lower()
    for app in KNOWN_APPS:
        if re.search(r'\b' + re.escape(app) + r'\b', lower_text):
            if not any(e.name.lower() == app for e in entities):
                entities.append(ConversationalEntity(
                    name=app.title(),
                    category=EntityCategory.APPLICATION,
                    gender="neutral",
                    turn_index=turn_index,
                    source_role=role,
                    context_snippet=clean_text[:100],
                ))

    return entities


class ConversationManager:
    """Manages bounded conversation sessions, rolling summarization, and multi-turn reference grounding."""

    def __init__(
        self,
        max_turns: int = 16,
        summary_threshold: Optional[int] = None,
        retain_recent_turns: Optional[int] = None,
        state_store: Optional[Any] = None,
    ):
        self.max_turns = max_turns
        self.summary_threshold = summary_threshold if summary_threshold is not None else max_turns
        self.retain_recent_turns = retain_recent_turns if retain_recent_turns is not None else self.max_turns
        self._turns: Dict[str, List[ConversationTurn]] = {}
        self._states: Dict[str, DesktopContextState] = {}
        self._summaries: Dict[str, RollingSummary] = {}
        self._state_store = state_store

    def attach_state_store(self, state_store: Any):
        """Attach a durable SpidyStateStore for cross-restart turn & summary persistence."""
        self._state_store = state_store

    def load_session_from_store(self, session_id: str) -> bool:
        """Restore persisted rolling summary and recent turns for a session if available."""
        if not self._state_store:
            return False
        restored = False
        try:
            summ_data = self._state_store.load_conversation_summary(session_id)
            if summ_data and session_id not in self._summaries:
                self._summaries[session_id] = RollingSummary(**{
                    k: v for k, v in summ_data.items() if k in RollingSummary.__dataclass_fields__
                })
                restored = True
            if session_id not in self._turns or not self._turns[session_id]:
                raw_turns = self._state_store.load_recent_turns(session_id, limit=self.retain_recent_turns)
                if raw_turns:
                    self._turns[session_id] = [
                        ConversationTurn(
                            role=t["role"],
                            content=t["content"],
                            timestamp=t.get("timestamp", time.time()),
                            tool_executed=t.get("tool_executed"),
                            tool_success=bool(t.get("tool_success", False)),
                            metadata=t.get("metadata") or {},
                            entities=extract_entities_from_text(t["content"], role=t["role"], turn_index=idx),
                        )
                        for idx, t in enumerate(raw_turns)
                    ]
                    restored = True
        except Exception:
            pass
        return restored

    def get_state(self, session_id: str) -> DesktopContextState:
        if session_id not in self._states:
            self._states[session_id] = DesktopContextState()
        return self._states[session_id]

    def set_briefing_items(self, session_id: str, items: List[Dict[str, Any]]):
        """Stores briefing items to ground subsequent conversational follow-ups."""
        st = self.get_state(session_id)
        st.last_briefing_items = list(items)
        if items:
            st.active_agenda_item_id = items[0].get("id")
            st.active_agenda_item_title = items[0].get("title")

    def set_active_agenda_item(self, session_id: str, item_id: str, item_title: str):
        """Sets the explicitly focused agenda item in conversational context."""
        st = self.get_state(session_id)
        st.active_agenda_item_id = item_id
        st.active_agenda_item_title = item_title

    def get_summary(self, session_id: str) -> Optional[RollingSummary]:
        return self._summaries.get(session_id)

    def get_summary_prompt_block(self, session_id: str) -> str:
        summ = self._summaries.get(session_id)
        return summ.to_prompt_block() if summ else ""

    def clear_session(self, session_id: str):
        """Clears all turns, summaries, and desktop states for session."""
        self._turns.pop(session_id, None)
        self._states.pop(session_id, None)
        self._summaries.pop(session_id, None)
        if self._state_store:
            try:
                self._state_store.clear_conversation_session(session_id)
            except Exception:
                pass

    def add_turn(
        self,
        session_id: str,
        role: str,
        content: str,
        tool_executed: Optional[str] = None,
        tool_success: bool = False,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        if session_id not in self._turns:
            self._turns[session_id] = []

        turn_idx = len(self._turns[session_id])
        ents = extract_entities_from_text(content, role=role, turn_index=turn_idx)

        turn = ConversationTurn(
            role=role,
            content=content,
            tool_executed=tool_executed,
            tool_success=tool_success,
            metadata=metadata or {},
            entities=ents,
        )
        self._turns[session_id].append(turn)
        if self._state_store:
            try:
                self._state_store.append_conversation_turn(
                    session_id=session_id,
                    role=role,
                    content=content,
                    tool_executed=tool_executed,
                    tool_success=tool_success,
                    metadata=metadata,
                    timestamp=turn.timestamp,
                )
            except Exception:
                pass

        # Update context state with active entities
        st = self.get_state(session_id)
        for e in ents:
            if e.category == EntityCategory.APPLICATION and tool_executed:
                st.active_app = e.name.lower()
            elif e.category in (EntityCategory.TOPIC, EntityCategory.CONCEPT):
                st.last_topic = e.name

        # Rolling summarization when threshold is exceeded
        if len(self._turns[session_id]) > self.summary_threshold:
            self._compress_context(session_id)

    def _compress_context(self, session_id: str):
        """Compresses older turns into RollingSummary while retaining the recent turns."""
        turns = self._turns.get(session_id, [])
        if len(turns) <= self.retain_recent_turns:
            return

        split_idx = len(turns) - self.retain_recent_turns
        turns_to_summarize = turns[:split_idx]
        self._turns[session_id] = turns[split_idx:]

        if session_id not in self._summaries:
            self._summaries[session_id] = RollingSummary(session_id=session_id)

        summ = self._summaries[session_id]

        for t in turns_to_summarize:
            # 1. Collect entities
            for ent in t.entities:
                if ent.name not in summ.key_entities:
                    summ.key_entities[ent.name] = ent.category.value

            # 2. Collect user instructions and goals
            if t.role == "user":
                u_text = t.content.strip()
                if any(w in u_text.lower() for w in ("prefer", "like", "always", "remember", "don't", "never")):
                    if u_text not in summ.user_preferences:
                        summ.user_preferences.append(u_text[:120])
                elif any(u_text.lower().startswith(w) for w in ("open", "launch", "find", "search", "create", "write", "set", "book", "calculate")):
                    if u_text not in summ.user_instructions:
                        summ.user_instructions.append(u_text[:120])
                elif "?" in u_text:
                    if u_text not in summ.unresolved_questions:
                        summ.unresolved_questions.append(u_text[:120])

            # 3. Collect assistant decisions and tool results
            if t.role == "assistant":
                if t.tool_executed:
                    obs_entry = f"Used {t.tool_executed} ({'success' if t.tool_success else 'failed'})"
                    if obs_entry not in summ.tool_observations:
                        summ.tool_observations.append(obs_entry)
                if summ.unresolved_questions and len(t.content) > 10:
                    summ.unresolved_questions.pop(0)

            summ.summarized_turn_count += 1

        summ.last_summarized_timestamp = time.time()
        if self._state_store:
            try:
                from dataclasses import asdict
                self._state_store.save_conversation_summary(session_id, asdict(summ))
            except Exception:
                pass

    def get_history(self, session_id: str) -> List[Dict[str, str]]:
        turns = self._turns.get(session_id, [])
        return [{"role": t.role, "content": t.content} for t in turns]

    def get_context_messages(self, session_id: str) -> List[Dict[str, str]]:
        """Returns message list formatted for LLM, injecting prior rolling summary if present."""
        messages: List[Dict[str, str]] = []
        summ = self._summaries.get(session_id)
        if summ and summ.summarized_turn_count > 0:
            block = summ.to_prompt_block()
            if block:
                messages.append({
                    "role": "system",
                    "content": f"[Prior Conversation Context Summary ({summ.summarized_turn_count} turns compressed)]:\n{block}"
                })
        for t in self._turns.get(session_id, []):
            messages.append({"role": t.role, "content": t.content})
        return messages

    def update_desktop_state(
        self,
        session_id: str,
        app: Optional[str] = None,
        apps_opened: Optional[List[str]] = None,
        apps_closed: Optional[List[str]] = None,
        window_title: Optional[str] = None,
        hwnd: Optional[int] = None,
        url: Optional[str] = None,
        task_id: Optional[str] = None,
        tool_name: Optional[str] = None,
        tool_result: Optional[Dict[str, Any]] = None,
        status: Optional[str] = None,
    ):
        st = self.get_state(session_id)
        if app:
            app_clean = app.strip()
            app_lower = app_clean.lower()
            if app_clean != st.active_app:
                st.previous_app = st.active_app
                st.active_app = app_clean
            if app_lower not in [a.lower() for a in st.active_apps]:
                st.active_apps.append(app_clean)
            if app_clean not in st.recent_apps:
                st.recent_apps.append(app_clean)
            st.app_status_map[app_lower] = {
                "name": app_clean,
                "status": status or "running",
                "verified": True,
                "last_seen": time.time(),
            }

        if apps_opened:
            for a in apps_opened:
                if not a:
                    continue
                a_clean = a.strip()
                a_lower = a_clean.lower()
                st.previous_app = st.active_app
                st.active_app = a_clean
                if a_lower not in [x.lower() for x in st.active_apps]:
                    st.active_apps.append(a_clean)
                if a_clean not in st.recent_apps:
                    st.recent_apps.append(a_clean)
                st.app_status_map[a_lower] = {
                    "name": a_clean,
                    "status": "running",
                    "verified": True,
                    "last_seen": time.time(),
                }

        if apps_closed:
            for c in apps_closed:
                if not c:
                    continue
                c_clean = c.strip()
                c_lower = c_clean.lower()
                st.active_apps = [a for a in st.active_apps if a.lower() != c_lower]
                st.app_status_map[c_lower] = {
                    "name": c_clean,
                    "status": "closed",
                    "verified": True,
                    "closed_at": time.time(),
                }
                if st.active_app and st.active_app.lower() == c_lower:
                    st.active_app = st.active_apps[-1] if st.active_apps else None

        if window_title is not None:
            st.active_window_title = window_title
        if hwnd is not None:
            st.active_window_hwnd = hwnd
        if url is not None:
            st.active_browser_url = url
        if task_id is not None:
            st.active_task_id = task_id
            if task_id not in st.recent_tasks:
                st.recent_tasks.append(task_id)
        if tool_name is not None:
            st.last_tool_executed = tool_name
            if tool_name == "open_application" and tool_result and isinstance(tool_result, dict):
                opened_name = tool_result.get("app") or tool_result.get("app_name")
                if opened_name and tool_result.get("success", False):
                    self.update_desktop_state(session_id, app=str(opened_name))
            elif tool_name == "close_application" and tool_result and isinstance(tool_result, dict):
                closed_name = tool_result.get("app_name") or tool_result.get("app")
                if closed_name and tool_result.get("success", False):
                    self.update_desktop_state(session_id, apps_closed=[str(closed_name)])
        if tool_result is not None:
            st.last_tool_result = tool_result

    def resolve_references(self, session_id: str, user_request: str) -> Tuple[str, Dict[str, Any]]:
        """
        Unified reference resolution:
        1. Checks deterministic OS fast paths ("close it", "stop it", "minimize it", "the previous one", "read it").
        2. Resolves multi-turn conversational pronouns (he/she/it/they/that/this/the former/the latter)
           using conversational entity grounding across prior turns.
        3. Identifies ambiguity and guards against executing consequential actions on uncertain references.
        """
        st = self.get_state(session_id)
        text = user_request.strip()
        lower = text.lower()
        bindings: Dict[str, Any] = {}

        # -------------------------------------------------------------
        # Part 1: Deterministic OS Actions (Preserve existing behavior)
        # -------------------------------------------------------------
        # 0. Follow-up disambiguation answer (e.g. user answered "Notepad" or "Calculator" or "both"
        # following an ambiguous clarification prompt):
        if st.active_apps and len(st.active_apps) >= 2:
            lower_clean = lower.strip(".!? ")
            if lower_clean in ("both", "both of them", "close both", "close both of them", "all", "all of them", "close all", "close both applications", "both applications"):
                joined = " and ".join(st.active_apps)
                bindings["resolved_entities"] = list(st.active_apps)
                bindings["intent"] = "close_multiple"
                bindings["confidence"] = 1.0
                bindings["safe_to_execute"] = True
                return f"close {joined}", bindings

            # Direct match on one of the active app names
            for act_app in st.active_apps:
                act_l = act_app.lower()
                if lower_clean in (act_l, f"the {act_l}", f"close {act_l}"):
                    bindings["resolved_entity"] = act_app
                    bindings["intent"] = "close_application"
                    bindings["confidence"] = 1.0
                    bindings["safe_to_execute"] = True
                    bindings["disambiguated_from"] = [x for x in st.active_apps if x.lower() != act_l]
                    return f"close {act_app}", bindings

        # 0b. Agenda & Task References (Ordinal & Focused Follow-ups)
        # -------------------------------------------------------------
        ord_map = {
            "first": 0, "1st": 0, "1": 0, "one": 0,
            "second": 1, "2nd": 1, "2": 1, "two": 1,
            "third": 2, "3rd": 2, "3": 2, "three": 2,
            "fourth": 3, "4th": 3, "4": 3, "four": 3,
            "fifth": 4, "5th": 4, "5": 4, "five": 4,
            "last": -1,
        }
        ord_task_m = re.search(
            r"\b(?:the\s+)?(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last)\s+task\b|\btask\s+(1|2|3|4|5|one|two|three|four|five)\b",
            lower,
        )
        if ord_task_m and st.last_briefing_items:
            token = (ord_task_m.group(1) or ord_task_m.group(2) or "").lower()
            idx = ord_map.get(token)
            if idx is not None and (abs(idx) < len(st.last_briefing_items) or (idx == -1 and len(st.last_briefing_items) > 0)):
                target_item = st.last_briefing_items[idx]
                target_title = target_item.get("title") or target_item.get("headline") or target_item.get("label") or ""
                target_id = target_item.get("id") or target_item.get("alarm_id") or ""
                st.active_agenda_item_id = target_id
                st.active_agenda_item_title = target_title

                if re.search(r"\b(?:complete|finish|mark\s+done|mark\s+complete|done)\b", lower):
                    bindings["intent"] = "complete_task"
                    bindings["resolved_task_id"] = target_id
                    bindings["resolved_task_title"] = target_title
                    bindings["confidence"] = 1.0
                    bindings["safe_to_execute"] = True
                    bindings["is_ambiguous"] = False
                    return f"complete task {target_title}", bindings

                resched_to_m = re.search(r"\b(?:reschedule|move|postpone)\b.*?\b(?:to|for)\s+(.+)$", lower)
                if resched_to_m:
                    new_time = resched_to_m.group(1).strip()
                    bindings["intent"] = "reschedule_task"
                    bindings["resolved_task_id"] = target_id
                    bindings["resolved_task_title"] = target_title
                    bindings["new_time"] = new_time
                    bindings["confidence"] = 1.0
                    bindings["safe_to_execute"] = True
                    bindings["is_ambiguous"] = False
                    return f"reschedule task {target_title} to {new_time}", bindings

                bindings["resolved_task_id"] = target_id
                bindings["resolved_task_title"] = target_title
                bindings["confidence"] = 1.0
                augmented = re.sub(
                    r"\b(?:the\s+)?(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last)\s+task\b|\btask\s+(1|2|3|4|5|one|two|three|four|five)\b",
                    f"task {target_title}",
                    lower,
                )
                return augmented, bindings

        if re.search(r"\b(?:complete|finish|mark\s+done|mark\s+complete)\s+(?:it|that|this)\b", lower):
            if st.active_agenda_item_id and st.active_agenda_item_title:
                bindings["intent"] = "complete_task"
                bindings["resolved_task_id"] = st.active_agenda_item_id
                bindings["resolved_task_title"] = st.active_agenda_item_title
                bindings["confidence"] = 1.0
                bindings["safe_to_execute"] = True
                bindings["is_ambiguous"] = False
                return f"complete task {st.active_agenda_item_title}", bindings
            elif len(st.last_briefing_items) == 1:
                item = st.last_briefing_items[0]
                item_title = item.get("title") or item.get("headline") or item.get("label") or ""
                item_id = item.get("id") or item.get("alarm_id") or ""
                st.active_agenda_item_id = item_id
                st.active_agenda_item_title = item_title
                bindings["intent"] = "complete_task"
                bindings["resolved_task_id"] = item_id
                bindings["resolved_task_title"] = item_title
                bindings["confidence"] = 1.0
                bindings["safe_to_execute"] = True
                bindings["is_ambiguous"] = False
                return f"complete task {item_title}", bindings
            elif len(st.last_briefing_items) > 1:
                candidates = [it.get("title") or it.get("headline") or it.get("label") or "" for it in st.last_briefing_items if (it.get("title") or it.get("headline") or it.get("label"))]
                bindings["is_ambiguous"] = True
                bindings["safe_to_execute"] = False
                bindings["requires_clarification"] = True
                bindings["candidates"] = candidates
                bindings["clarification_prompt"] = f"Which task would you like me to complete: {' or '.join(candidates[:3])}?"
                return text, bindings

        resched_it_m = re.search(r"\b(?:reschedule|move|postpone)\s+(?:it|that|this)\s+(?:to|for)\s+(.+)$", lower)
        if resched_it_m:
            new_time = resched_it_m.group(1).strip()
            if st.active_agenda_item_id and st.active_agenda_item_title:
                bindings["intent"] = "reschedule_task"
                bindings["resolved_task_id"] = st.active_agenda_item_id
                bindings["resolved_task_title"] = st.active_agenda_item_title
                bindings["new_time"] = new_time
                bindings["confidence"] = 1.0
                bindings["safe_to_execute"] = True
                bindings["is_ambiguous"] = False
                return f"reschedule task {st.active_agenda_item_title} to {new_time}", bindings
            elif len(st.last_briefing_items) == 1:
                item = st.last_briefing_items[0]
                item_title = item.get("title") or item.get("headline") or item.get("label") or ""
                item_id = item.get("id") or item.get("alarm_id") or ""
                st.active_agenda_item_id = item_id
                st.active_agenda_item_title = item_title
                bindings["intent"] = "reschedule_task"
                bindings["resolved_task_id"] = item_id
                bindings["resolved_task_title"] = item_title
                bindings["new_time"] = new_time
                bindings["confidence"] = 1.0
                bindings["safe_to_execute"] = True
                bindings["is_ambiguous"] = False
                return f"reschedule task {item_title} to {new_time}", bindings
            elif len(st.last_briefing_items) > 1:
                candidates = [it.get("title") or it.get("headline") or it.get("label") or "" for it in st.last_briefing_items if (it.get("title") or it.get("headline") or it.get("label"))]
                bindings["is_ambiguous"] = True
                bindings["safe_to_execute"] = False
                bindings["requires_clarification"] = True
                bindings["candidates"] = candidates
                bindings["clarification_prompt"] = f"Which task would you like me to reschedule: {' or '.join(candidates[:3])}?"
                return text, bindings

        # 1. Close references: "close both", "close both applications", "close all"
        if re.search(r"\b(?:close|quit|exit|kill)\s+(?:both(?:\s+(?:apps|applications))?|all(?:\s+(?:apps|applications|of\s+them))?)\b", lower):
            if len(st.active_apps) >= 2:
                joined = " and ".join(st.active_apps)
                bindings["resolved_entities"] = list(st.active_apps)
                bindings["intent"] = "close_multiple"
                bindings["confidence"] = 1.0
                bindings["safe_to_execute"] = True
                return f"close {joined}", bindings
            elif len(st.active_apps) == 1:
                bindings["resolved_entity"] = st.active_apps[0]
                bindings["intent"] = "close_application"
                bindings["confidence"] = 1.0
                bindings["safe_to_execute"] = True
                return f"close {st.active_apps[0]}", bindings

        # 2. Close references: "close it", "close that", "kill it", "close the app", "close the application"
        if re.search(r"\b(?:close|quit|exit|kill)\s+(?:it|that|this|the\s+app|the\s+application|the\s+window)\b", lower):
            if len(st.active_apps) >= 2:
                # Ambiguous: multiple active applications are open
                candidates = [a.title() for a in st.active_apps]
                clarification_msg = f"Which application would you like me to close: {' or '.join(candidates)}?"
                bindings["is_ambiguous"] = True
                bindings["safe_to_execute"] = False
                bindings["requires_clarification"] = True
                bindings["candidates"] = candidates
                bindings["clarification_prompt"] = clarification_msg
                return text, bindings
            elif len(st.active_apps) == 1:
                app_target = st.active_apps[0]
                bindings["resolved_entity"] = app_target
                bindings["intent"] = "close_application"
                bindings["confidence"] = 1.0
                bindings["safe_to_execute"] = True
                bindings["is_ambiguous"] = False
                return f"close {app_target}", bindings
            elif st.active_app:
                bindings["resolved_entity"] = st.active_app
                bindings["intent"] = "close_application"
                bindings["confidence"] = 1.0
                bindings["safe_to_execute"] = True
                bindings["is_ambiguous"] = False
                return f"close {st.active_app}", bindings
            elif st.active_window_title:
                bindings["resolved_entity"] = st.active_window_title
                bindings["intent"] = "close_window"
                bindings["confidence"] = 1.0
                bindings["safe_to_execute"] = True
                return f"close window {st.active_window_title}", bindings
            else:
                bindings["is_ambiguous"] = True
                bindings["safe_to_execute"] = False
                bindings["requires_clarification"] = True
                bindings["clarification_prompt"] = "No open application is currently tracked. Which application would you like me to close?"
                return text, bindings

        # 2. Cancellation / Stop references: "stop it", "cancel it", "abort it"
        if re.search(r"\b(?:stop|cancel|abort)\s+(?:it|that|the\s+task)\b", lower):
            if st.active_task_id:
                bindings["resolved_task_id"] = st.active_task_id
                bindings["intent"] = "cancel_task"
                bindings["confidence"] = 1.0
                bindings["safe_to_execute"] = True
                return f"cancel task {st.active_task_id}", bindings

        # 3. Minimize / Maximize references: "minimize it", "maximize that"
        win_m = re.search(r"\b(minimize|maximize|restore)\s+(?:it|that|this)\b", lower)
        if win_m and st.active_app:
            action = win_m.group(1)
            bindings["resolved_entity"] = st.active_app
            bindings["intent"] = f"{action}_window"
            bindings["confidence"] = 1.0
            bindings["safe_to_execute"] = True
            return f"{action} {st.active_app}", bindings

        # 4. Previous references: "the previous one", "the earlier one"
        if re.search(r"\b(?:the\s+)?(?:previous|earlier|last)\s+(?:one|app|application|window)\b", lower):
            if st.previous_app:
                bindings["resolved_entity"] = st.previous_app
                bindings["confidence"] = 1.0
                augmented = re.sub(
                    r"\b(?:the\s+)?(?:previous|earlier|last)\s+(?:one|app|application|window)\b",
                    st.previous_app,
                    lower,
                )
                return augmented, bindings

        # 5. URL / Web references: "read it", "summarize it", "what's on that page"
        if re.search(r"\b(?:read|summarize|inspect|check)\s+(?:it|that|the\s+page)\b", lower) and st.active_browser_url:
            bindings["resolved_url"] = st.active_browser_url
            bindings["confidence"] = 1.0
            return f"read page {st.active_browser_url}", bindings

        # -------------------------------------------------------------
        # Part 2: Multi-Turn Conversational Coreference Resolution
        # -------------------------------------------------------------
        turns = self._turns.get(session_id, [])
        if not turns:
            return text, bindings

        # Check for pronoun patterns in the user request
        has_male_pronoun = bool(re.search(r"\b(he|him|his)\b", lower))
        has_female_pronoun = bool(re.search(r"\b(she|her|hers)\b", lower))
        has_plural_pronoun = bool(re.search(r"\b(they|them|their|theirs)\b", lower))
        has_former = bool(re.search(r"\b(?:the\s+)?former\b", lower))
        has_latter = bool(re.search(r"\b(?:the\s+)?latter\b", lower))
        has_neutral_pronoun = bool(re.search(r"\b(it|that|this)\b", lower))

        # Check for elliptical query: "What about in Paris?", "What about tomorrow?"
        elliptical_match = re.match(r"^(?:what|how)\s+about\s+(?:in\s+|for\s+|at\s+)?(.+?)\??$", lower)
        if elliptical_match:
            qualifier = elliptical_match.group(1).strip()
            for t in reversed(turns):
                if t.role == "user" and t.content.strip().lower() != lower:
                    prev_text = t.content
                    if "weather" in prev_text.lower():
                        augmented = f"what is the weather in {qualifier}"
                        bindings["intent"] = "weather_followup"
                        bindings["resolved_qualifier"] = qualifier
                        bindings["confidence"] = 0.95
                        return augmented, bindings
                    break

        # A. Former / Latter resolution
        if (has_former or has_latter) and turns:
            last_turn = turns[-1]
            if len(last_turn.entities) >= 2:
                target_ent = last_turn.entities[0] if has_former else last_turn.entities[-1]
                pronoun_pat = r"\b(?:the\s+)?former\b" if has_former else r"\b(?:the\s+)?latter\b"
                augmented = re.sub(pronoun_pat, target_ent.name, text, flags=re.IGNORECASE)
                bindings["resolved_entity"] = target_ent.name
                bindings["entity_category"] = target_ent.category.value
                bindings["pronoun"] = "former" if has_former else "latter"
                bindings["confidence"] = 0.95
                return augmented, bindings

        # B. Gendered Personal Pronoun resolution (he/him/his or she/her/hers)
        if has_male_pronoun or has_female_pronoun:
            target_gender = "male" if has_male_pronoun else "female"
            pronoun_word = "he" if has_male_pronoun else "she"

            candidates: List[ConversationalEntity] = []
            for turn in reversed(turns):
                matching_in_turn = [
                    e for e in turn.entities
                    if e.category == EntityCategory.PERSON and (e.gender == target_gender or e.gender == "neutral")
                ]
                if matching_in_turn:
                    candidates.extend(matching_in_turn)
                    break

            if len(candidates) == 1:
                chosen = candidates[0]
                bindings["resolved_entity"] = chosen.name
                bindings["entity_category"] = chosen.category.value
                bindings["pronoun"] = pronoun_word
                bindings["confidence"] = 0.95
                bindings["is_ambiguous"] = False
                augmented = re.sub(r"\b" + pronoun_word + r"\b", chosen.name, text, flags=re.IGNORECASE)
                if has_male_pronoun:
                    augmented = re.sub(r"\bhis\b", f"{chosen.name}'s", augmented, flags=re.IGNORECASE)
                    augmented = re.sub(r"\bhim\b", chosen.name, augmented, flags=re.IGNORECASE)
                else:
                    augmented = re.sub(r"\bher\b", f"{chosen.name}", augmented, flags=re.IGNORECASE)
                return augmented, bindings

            elif len(candidates) > 1:
                bindings["is_ambiguous"] = True
                bindings["candidates"] = [c.name for c in candidates]
                bindings["confidence"] = 0.5
                bindings["pronoun"] = pronoun_word
                return text, bindings

        # C. Plural Pronoun resolution (they/them/their)
        if has_plural_pronoun:
            for turn in reversed(turns):
                plural_ents = [e for e in turn.entities if e.is_plural or e.category == EntityCategory.ORGANIZATION]
                if plural_ents:
                    chosen = plural_ents[0]
                    bindings["resolved_entity"] = chosen.name
                    bindings["entity_category"] = chosen.category.value
                    bindings["pronoun"] = "they"
                    bindings["confidence"] = 0.9
                    augmented = re.sub(r"\bthey\b", chosen.name, text, flags=re.IGNORECASE)
                    augmented = re.sub(r"\bthem\b", chosen.name, augmented, flags=re.IGNORECASE)
                    augmented = re.sub(r"\btheir\b", f"{chosen.name}'s", augmented, flags=re.IGNORECASE)
                    return augmented, bindings

        # D. Neutral / Concept / Object Pronoun resolution (it/that/this) in informational queries
        if has_neutral_pronoun and not any(k in lower for k in ("close", "stop", "cancel", "kill", "minimize", "maximize")):
            for turn in reversed(turns):
                concept_ents = [
                    e for e in turn.entities
                    if e.category in (EntityCategory.LOCATION, EntityCategory.TOPIC, EntityCategory.CONCEPT, EntityCategory.ORGANIZATION)
                ]
                if concept_ents:
                    chosen = concept_ents[0]
                    bindings["resolved_entity"] = chosen.name
                    bindings["entity_category"] = chosen.category.value
                    bindings["pronoun"] = "it"
                    bindings["confidence"] = 0.9
                    augmented = re.sub(r"\b(it|that|this)\b", chosen.name, text, count=1, flags=re.IGNORECASE)
                    return augmented, bindings

        return text, bindings


# Global singleton instance
conversation_manager = ConversationManager()
