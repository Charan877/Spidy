"""
SPIDY 5.0 — Real-Time Temporal Awareness & Reasoning Engine
===========================================================
Responsibilities:
1. Injects authoritative environmental time (Year, Month, Day, Day of Week, Time, Timezone).
2. Parses temporal language ("latest", "current", "today", "yesterday", "this weekend", "recently", "upcoming", "most recent").
3. Anchors external queries to the real calendar year, preventing LLM pre-training drift.
4. Validates retrieved search results and news against the current date to filter stale data.
"""

from dataclasses import dataclass, field
import datetime
import re
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class TemporalContext:
    now: datetime.datetime
    year: int
    month: int
    day: int
    day_name: str
    month_name: str
    time_str: str
    date_str: str
    iso_str: str
    anchor_prompt: str

    @classmethod
    def current(cls, dt: Optional[datetime.datetime] = None) -> "TemporalContext":
        now = dt or datetime.datetime.now()
        day_name = now.strftime("%A")
        month_name = now.strftime("%B")
        time_str = now.strftime("%I:%M %p").lstrip("0")
        date_str = now.strftime("%A, %B %d, %Y")
        iso_str = now.isoformat()
        
        anchor_prompt = (
            f"CURRENT TEMPORAL TRUTH:\n"
            f"- Current Date: {date_str}\n"
            f"- Current Year: {now.year}\n"
            f"- Current Time: {time_str}\n"
            f"- Day of the Week: {day_name}\n"
            f"- CRITICAL DIRECTIVE: The present year is strictly {now.year}. "
            f"Never assume or state that the {now.year} calendar or sports season has not started if today is past its start date. "
            f"When resolving 'latest', 'current', or 'recent' events, always ground searches in the active year {now.year}."
        )

        return cls(
            now=now,
            year=now.year,
            month=now.month,
            day=now.day,
            day_name=day_name,
            month_name=month_name,
            time_str=time_str,
            date_str=date_str,
            iso_str=iso_str,
            anchor_prompt=anchor_prompt,
        )


class TemporalReasoningEngine:
    """Understands temporal keywords and anchors queries to real calendar truth."""

    TEMPORAL_KEYWORDS_PATTERN = re.compile(
        r"\b(latest|leatest|current|curnt|today|yesterday|tomorrow|this\s+weekend|next\s+weekend|last\s+weekend|"
        r"recently|recent|recnt|upcoming|upcomng|most\s+recent|last\s+completed|right\s+now|this\s+week|last\s+week|"
        r"this\s+month|this\s+year|nowadays|new\s+release|newly\s+released|released|out\s+yet|"
        r"latest\s+version|new\s+movie|new\s+film|who\s+won|current\s+champion|champion|standings|"
        r"breaking|headline|headlines|score|scores|update|updates|happening)\b",
        re.IGNORECASE,
    )

    SPORTS_EVENT_PATTERN = re.compile(
        r"\b(formula\s*1|f1|fp1|fp2|fp3|free\s+practice|qualifying|grand\s+prix|gp|sprint|race|"
        r"premier\s+league|champions\s+league|nba|nfl|ipl|cricket|motogp|verstappen|hamilton|norris|leclerc)\b",
        re.IGNORECASE,
    )

    _SPECULATIVE_PATTERN = re.compile(
        r"\b(rumou?r|rumored|rumoured|leak|leaked|alleged|allegedly|expected\s+to|likely\s+to|"
        r"predicted|prediction|forecast|might|could|may\s+be|reportedly|unconfirmed|speculation|could\s+be)\b",
        re.IGNORECASE,
    )

    _DEVELOPING_PATTERN = re.compile(
        r"\b(breaking|live\s+updates?|developing|ongoing|in\s+progress|currently\s+happening|just\s+in|updating)\b",
        re.IGNORECASE,
    )

    _PERSONAL_MEMORY_EXCLUSION = re.compile(
        r"\b(we\s+discuss(?:ed)?|we\s+talk(?:ed)?|i\s+told\s+you|you\s+remember|my\s+memory|"
        r"unfinished\s+task|our\s+last\s+conversation|earlier\s+conversation|remember\s+that)\b",
        re.IGNORECASE,
    )

    def __init__(self):
        pass

    def get_context(self, dt: Optional[datetime.datetime] = None) -> TemporalContext:
        return TemporalContext.current(dt)

    def is_personal_memory_query(self, text: str) -> bool:
        """True when a time-referenced query refers to SPIDY's own stored conversation memory, not web news."""
        return bool(text and self._PERSONAL_MEMORY_EXCLUSION.search(text))

    def is_time_sensitive(self, text: str) -> bool:
        """Determines if a query requires fresh external live information."""
        if not text:
            return False
        if self.is_personal_memory_query(text):
            return False
        return bool(self.TEMPORAL_KEYWORDS_PATTERN.search(text) or self.SPORTS_EVENT_PATTERN.search(text))

    def classify_domain(self, text: str) -> str:
        """Classify a live-information query into the best existing SPIDY domain service."""
        t = (text or "").lower()
        if self.SPORTS_EVENT_PATTERN.search(t):
            return "sports_f1"
        if re.search(r"\b(stock|share\s+price|nifty|sensex|nasdaq|crypto|bitcoin|eth|market|ticker)\b", t):
            return "market"
        if re.search(r"\b(weather|temperature|forecast|rain|humidity|climate)\b", t):
            return "weather"
        if re.search(r"\b(movie|film|box\s+office|netflix|trailer|album|song\s+release|game\s+release|cinema)\b", t):
            return "entertainment"
        if re.search(r"\b(python|node|windows|ios|android|openai|gemini|claude|software|version|patch|release\s+notes|gpu|iphone)\b", t):
            return "tech_release"
        if self.is_time_sensitive(t):
            return "news"
        return "none"

    def classify_certainty(self, text: str) -> str:
        """Classify whether a retrieved claim sounds CONFIRMED, DEVELOPING, or SPECULATIVE."""
        if not text:
            return "CONFIRMED"
        if self._SPECULATIVE_PATTERN.search(text):
            return "SPECULATIVE"
        if self._DEVELOPING_PATTERN.search(text):
            return "DEVELOPING"
        return "CONFIRMED"

    def assess_event_vs_publication(
        self,
        title_or_snippet: str,
        published_time: str = "",
        current_year: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Distinguish article publication date from the event year referenced inside the text."""
        cur_year = current_year if current_year is not None else self.get_context().year
        event_years = [int(y) for y in re.findall(r"\b(20[12]\d)\b", title_or_snippet or "")]
        pub_years = [int(y) for y in re.findall(r"\b(20[12]\d)\b", published_time or "")]
        pub_is_recent = bool(
            (published_time and any(k in published_time.lower() for k in ("today", "hour", "minute", "ago", "just now")))
            or (pub_years and max(pub_years) >= cur_year)
        )
        max_event_year = max(event_years) if event_years else None
        is_old_event_updated = bool(pub_is_recent and max_event_year is not None and max_event_year < cur_year)
        is_stale = bool(max_event_year is not None and max_event_year < cur_year)
        reason = ""
        if is_old_event_updated:
            reason = f"Article appears recently published/updated ({published_time}), but references older event year {max_event_year}."
        elif is_stale:
            reason = f"References older year {max_event_year} rather than {cur_year}."
        return {
            "published_time": published_time or "unknown",
            "event_years": event_years,
            "is_old_event_updated": is_old_event_updated,
            "is_stale": is_stale,
            "certainty": self.classify_certainty(title_or_snippet),
            "reason": reason,
        }

    def format_grounded_evidence_block(
        self,
        query: str,
        stories: List[Dict[str, Any]],
        provider_used: str = "",
        current_year: Optional[int] = None,
    ) -> str:
        """Format dated, source-attributed evidence with certainty & event-vs-publication notes."""
        cur_year = current_year if current_year is not None else self.get_context().year
        if not stories:
            return (
                "[Live Information Status]\n"
                f"No reliable live results could be retrieved for '{query}' as of {self.get_context().date_str}.\n"
                "State honestly that current information could not be verified. Do NOT present training data as current fact."
            )
        lines = [
            f"[Live Grounded Evidence — retrieved via {provider_used or 'live sources'} on {self.get_context().date_str}]",
            "Answer strictly from these dated sources. Distinguish confirmed facts from developing/speculative reports, "
            "and never treat an older event inside a recently updated article as newly occurring.",
        ]
        for s in stories[:5]:
            title = str(s.get("title") or "").strip()
            snippet = str(s.get("snippet") or "").strip()
            source = str(s.get("source") or "Unknown source").strip()
            pub = str(s.get("published_time") or s.get("published") or "unknown date").strip()
            meta = self.assess_event_vs_publication(f"{title} {snippet}", pub, current_year=cur_year)
            flags = [meta["certainty"]]
            if meta["is_old_event_updated"]:
                flags.append(f"OLD_EVENT_UPDATED:{max(meta['event_years'])}")
            elif meta["is_stale"]:
                flags.append("OLDER_YEAR")
            lines.append(f"- [{source} | pub: {pub} | {', '.join(flags)}] {title}" + (f" — {snippet[:140]}" if snippet else ""))
        return "\n".join(lines)

    def enrich_query_with_temporal_anchor(self, query: str, dt: Optional[datetime.datetime] = None) -> Tuple[str, Dict[str, Any]]:
        """
        Enriches a search query with explicit temporal qualifiers (e.g. adding current year).
        Returns (enriched_query, metadata).
        """
        ctx = self.get_context(dt)
        clean = (query or "").strip()
        meta: Dict[str, Any] = {
            "original_query": clean,
            "current_year": ctx.year,
            "temporal_keywords_found": [],
            "year_added": False,
            "is_sports": bool(self.SPORTS_EVENT_PATTERN.search(clean)),
        }

        matches = self.TEMPORAL_KEYWORDS_PATTERN.findall(clean)
        meta["temporal_keywords_found"] = [m.lower() for m in matches]

        # Check if query already specifies a 4-digit year (e.g. 2024, 2025, 2026)
        year_match = re.search(r"\b(202\d)\b", clean)
        if year_match:
            meta["specified_year"] = int(year_match.group(1))
            return clean, meta

        # If query asks for "latest", "current", or sports without a year, append active year
        if meta["temporal_keywords_found"] or meta["is_sports"]:
            enriched = f"{clean} {ctx.year}"
            meta["year_added"] = True
            return enriched, meta

        return clean, meta

    def validate_result_freshness(
        self,
        item_text: str,
        current_year: int,
        require_current_year: bool = False,
    ) -> Dict[str, Any]:
        """
        Validates whether retrieved text snippet or title belongs to a stale year.
        Detects if an older year appears prominently while the user wanted latest.
        """
        years_found = [int(y) for y in re.findall(r"\b(20[12]\d)\b", item_text)]
        is_stale = False
        reasons = []

        if years_found:
            max_year_in_item = max(years_found)
            if max_year_in_item < current_year:
                is_stale = True
                reasons.append(f"Result references past year {max_year_in_item} rather than current year {current_year}")

        if require_current_year and current_year not in years_found and years_found:
            is_stale = True
            reasons.append(f"Result lacks current year {current_year} and contains other years {years_found}")

        return {
            "is_stale": is_stale,
            "years_found": years_found,
            "reasons": reasons,
            "freshness_rating": "STALE" if is_stale else "VALID",
        }


# Singleton instance
temporal_engine = TemporalReasoningEngine()
