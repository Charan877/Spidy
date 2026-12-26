"""
SPIDY 4.0.1 — Authoritative Live Information Architecture & Free News Manager
=============================================================================
Responsibilities:
1. Complete decoupling of LLM availability from Live Retrieval availability.
2. Free multi-provider RSS retrieval with zero paid API key requirement:
   - Primary: Google News RSS (Top Stories, Technology, India, Business, Custom Search)
   - Secondary / Fallback: BBC News RSS (World, Technology, Business, India)
3. Freshness classification: LIVE, RECENT, CACHED, STALE, UNAVAILABLE.
4. SSRF protection and safe URL validation.
5. In-memory caching with 5-minute TTL and stale-data fallback on network failure.
6. Deduplication and publisher normalization.
7. Zero hallucination guarantee: spoken summaries strictly derived from retrieved headlines.
"""

import asyncio
from dataclasses import asdict, dataclass, field
from enum import Enum
import html
import ipaddress
import re
import socket
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlparse
import xml.etree.ElementTree as ET

import httpx

from voice_event_bus import VoiceEventType, voice_event_bus


class FreshnessLevel(str, Enum):
    LIVE = "LIVE"
    RECENT = "RECENT"
    CACHED = "CACHED"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"


class InformationFailureReason(str, Enum):
    NONE = "NONE"
    INTERNET_OFFLINE = "INTERNET_OFFLINE"
    DNS_FAILURE = "DNS_FAILURE"
    SOURCE_TIMEOUT = "SOURCE_TIMEOUT"
    HTTP_ERROR = "HTTP_ERROR"
    RATE_LIMITED = "RATE_LIMITED"
    SEARCH_PROVIDER_FAILED = "SEARCH_PROVIDER_FAILED"
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
    PARSING_FAILED = "PARSING_FAILED"
    NO_RESULTS = "NO_RESULTS"


def is_safe_url(url: str) -> bool:
    """Validate that a URL is safe to fetch or present to user, preventing SSRF attacks."""
    if not url or not isinstance(url, str):
        return False
    try:
        p = urlparse(url.strip())
        if p.scheme not in ("http", "https"):
            return False
        host = p.hostname or ""
        if not host:
            return False
        # Block localhost and common local test names
        if host.lower() in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
            return False
        # Block private, loopback, and link-local IP addresses
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False
        except ValueError:
            # Not an IP address, domain name is allowed
            pass
        return True
    except Exception:
        return False


@dataclass
class LiveStory:
    title: str
    source: str
    url: str
    snippet: str
    published_time: str = "Today"
    retrieved_at: float = field(default_factory=time.time)
    category: str = "News"

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["published"] = self.published_time
        return d


@dataclass
class LiveInformationResult:
    topic: str
    summary: str
    stories: List[LiveStory]
    freshness: FreshnessLevel
    provider_used: str
    is_live: bool
    is_stale: bool = False
    retrieved_at: float = field(default_factory=time.time)
    failure_reason: InformationFailureReason = InformationFailureReason.NONE
    error_message: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["freshness"] = self.freshness.value
        d["failure_reason"] = self.failure_reason.value
        story_dicts = [s.to_dict() for s in self.stories]
        d["stories"] = story_dicts
        d["items"] = story_dicts
        d["articles"] = story_dicts
        d["success"] = (self.is_live or bool(self.stories))
        d["verified"] = (self.is_live or bool(self.stories))
        d["provider"] = self.provider_used
        d["is_stale"] = self.is_stale
        return d

    def __getitem__(self, key: str) -> Any:
        d = self.to_dict()
        if key in d:
            return d[key]
        return getattr(self, key, None)

    def __contains__(self, key: str) -> bool:
        return key in self.to_dict()


class LiveInformationManager:
    """Authoritative real-time web retrieval coordinator featuring free Google, BBC, and NPR/Ars RSS."""

    # Google News RSS Feeds (India / Global edition)
    GOOGLE_FEEDS = {
        "top": "https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en",
        "world": "https://news.google.com/rss/headlines/section/topic/WORLD?hl=en-IN&gl=IN&ceid=IN:en",
        "technology": "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=en-IN&gl=IN&ceid=IN:en",
        "tech": "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=en-IN&gl=IN&ceid=IN:en",
        "india": "https://news.google.com/rss/headlines/section/topic/NATION?hl=en-IN&gl=IN&ceid=IN:en",
        "nation": "https://news.google.com/rss/headlines/section/topic/NATION?hl=en-IN&gl=IN&ceid=IN:en",
        "business": "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-IN&gl=IN&ceid=IN:en",
        "economy": "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-IN&gl=IN&ceid=IN:en",
    }

    # BBC News RSS Feeds (High-reliability global fallback)
    BBC_FEEDS = {
        "top": "https://feeds.bbci.co.uk/news/world/rss.xml",
        "world": "https://feeds.bbci.co.uk/news/world/rss.xml",
        "technology": "https://feeds.bbci.co.uk/news/technology/rss.xml",
        "tech": "https://feeds.bbci.co.uk/news/technology/rss.xml",
        "business": "https://feeds.bbci.co.uk/news/business/rss.xml",
        "economy": "https://feeds.bbci.co.uk/news/business/rss.xml",
        "india": "https://feeds.bbci.co.uk/news/world/asia/india/rss.xml",
        "nation": "https://feeds.bbci.co.uk/news/world/asia/india/rss.xml",
    }

    # Tertiary Backup Feeds (NPR / Ars Technica)
    BACKUP_FEEDS = {
        "top": ("NPR News", "https://feeds.npr.org/1001/rss.xml"),
        "world": ("NPR World", "https://feeds.npr.org/1004/rss.xml"),
        "technology": ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index"),
        "tech": ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index"),
        "business": ("NPR Business", "https://feeds.npr.org/1006/rss.xml"),
        "india": ("BBC India", "https://feeds.bbci.co.uk/news/world/asia/india/rss.xml"),
    }

    _CONVERSATIONAL_NOISE_WORDS = {
        "what", "whats", "what's", "is", "are", "happening", "in", "the", "news",
        "right", "now", "today", "todays", "today's", "latest", "current", "breaking",
        "headlines", "headline", "top", "stories", "story", "tell", "me", "show",
        "give", "about", "update", "updates", "on", "world", "global", "international",
        "technology", "tech", "india", "national", "business", "please", "spidy", "can", "you",
    }

    def __init__(self, timeout_sec: float = 8.0, cache_ttl_sec: float = 300.0):
        self.timeout_sec = timeout_sec
        self.cache_ttl_sec = cache_ttl_sec  # 5 minutes default
        self._cache: Dict[str, Tuple[float, LiveInformationResult]] = {}
        self._client: Optional[httpx.AsyncClient] = None
        self._lock = asyncio.Lock()
        self._last_error_reason: InformationFailureReason = InformationFailureReason.NONE

    async def get_http_client(self) -> httpx.AsyncClient:
        """Reuse persistent HTTP client with keep-alive for low-latency requests."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout_sec, connect=4.0),
                follow_redirects=True,
                limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
                    "Accept": "application/rss+xml, application/xml, text/xml, */*",
                },
            )
        return self._client

    async def close(self):
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    @staticmethod
    def check_physical_internet() -> bool:
        """Multi-vector connectivity probe across HTTPS (443) and DNS (53) so networks blocking port 53 never cause false offline results."""
        probes = [
            ("1.1.1.1", 443),
            ("8.8.8.8", 443),
            ("1.1.1.1", 53),
            ("8.8.8.8", 53),
            ("www.google.com", 443),
            ("www.bbc.com", 443),
        ]
        for host, port in probes:
            try:
                with socket.create_connection((host, port), timeout=1.5):
                    return True
            except OSError:
                pass
        return False

    check_internet_connectivity = check_physical_internet

    @classmethod
    def _clean_search_topic(cls, query: Optional[str], cat: str) -> Tuple[Optional[str], str]:
        """Extract clean search topic (if any) and human-readable display title."""
        cat_titles = {
            "top": "Top Stories",
            "world": "World News",
            "technology": "Technology",
            "india": "India News",
            "business": "Business & Markets",
        }
        default_title = cat_titles.get(cat, cat.title())
        if not query or not query.strip():
            return None, default_title

        tokens = [
            re.sub(r"[^\w'-]", "", w)
            for w in query.strip().split()
        ]
        meaningful = [
            w for w in tokens
            if w and w.lower() not in cls._CONVERSATIONAL_NOISE_WORDS and len(w) >= 2
        ]
        if not meaningful:
            return None, default_title

        clean_q = " ".join(meaningful)
        return clean_q, clean_q.title()

    async def fetch_weather(self, location: str = "") -> Dict[str, Any]:
        from current_info import current_info_service
        res = await current_info_service.fetch_live_weather(location)
        return res.to_dict()

    async def fetch_search(self, query: str) -> Dict[str, Any]:
        from browser_tools import search_and_read
        return await search_and_read(query)

    async def fetch_news(
        self,
        query: Optional[str] = None,
        category: Optional[str] = None,
        topic: Optional[str] = None,
        max_items: int = 10,
    ) -> LiveInformationResult:
        """Retrieve live verified news headlines using free Google News RSS, BBC RSS, and NPR/Ars fallback."""
        raw_key = f"{category or ''} {query or ''} {topic or ''}".strip().lower() or "top"
        cat = "top"
        if any(w in raw_key for w in ("tech", "technology", "ai", "software", "gadget")):
            cat = "technology"
        elif any(w in raw_key for w in ("india", "nation", "delhi", "mumbai")):
            cat = "india"
        elif any(w in raw_key for w in ("business", "market", "economy", "finance", "stock")):
            cat = "business"
        elif any(w in raw_key for w in ("world", "global", "international")):
            cat = "world"

        clean_search_q, display_topic = self._clean_search_topic(query or topic, cat)
        is_search = bool(clean_search_q and cat == "top")
        cache_key = f"news:{'search:' + quote(clean_search_q.lower()) if is_search else cat}"
        now = time.time()

        # 1. Check in-memory cache
        if cache_key in self._cache:
            c_time, c_res = self._cache[cache_key]
            if (now - c_time) < self.cache_ttl_sec:
                c_res.freshness = FreshnessLevel.CACHED
                c_res.is_live = False
                c_res.is_stale = False
                return c_res

        self._last_error_reason = InformationFailureReason.NONE

        # 2. Primary Provider: Google News RSS (attempted directly over HTTPS without false port-53 pre-failure)
        res = await self._fetch_google_news_rss(cat=cat, query=clean_search_q if is_search else None, max_items=max_items)
        if res and len(res.stories) >= 3:
            res.topic = display_topic
            self._cache[cache_key] = (now, res)
            return res

        # 3. Secondary Provider / Fallback: BBC News RSS
        bbc_res = await self._fetch_bbc_news_rss(cat=cat, max_items=max_items)
        if bbc_res and bbc_res.stories:
            if res and res.stories:
                merged_stories = self._merge_and_deduplicate(res.stories, bbc_res.stories, max_items=max_items)
                spoken = self._synthesize_spoken_summary(display_topic, merged_stories)
                final_res = LiveInformationResult(
                    topic=display_topic,
                    summary=spoken,
                    stories=merged_stories,
                    freshness=FreshnessLevel.LIVE,
                    provider_used="GoogleNews+BBC",
                    is_live=True,
                    is_stale=False,
                    retrieved_at=now,
                )
                self._cache[cache_key] = (now, final_res)
                return final_res
            else:
                bbc_res.topic = display_topic
                self._cache[cache_key] = (now, bbc_res)
                return bbc_res

        # 4. Tertiary Backup Provider: NPR / Ars Technica RSS
        backup_res = await self._fetch_backup_rss(cat=cat, max_items=max_items)
        if backup_res and backup_res.stories:
            backup_res.topic = display_topic
            self._cache[cache_key] = (now, backup_res)
            return backup_res

        # If Google News had at least 1 story, return it
        if res and res.stories:
            res.topic = display_topic
            self._cache[cache_key] = (now, res)
            return res

        # 5. All HTTP providers failed -> Now verify physical internet connectivity to diagnose the exact failure reason
        is_online = self.check_physical_internet()
        if not is_online:
            if cache_key in self._cache:
                _, stale_res = self._cache[cache_key]
                stale_res.freshness = FreshnessLevel.STALE
                stale_res.is_stale = True
                stale_res.is_live = False
                stale_res.failure_reason = InformationFailureReason.INTERNET_OFFLINE
                stale_res.summary = f"Your internet connection appears offline right now, so here are the most recent cached headlines: {stale_res.summary}"
                return stale_res

            return LiveInformationResult(
                topic=display_topic,
                summary="I checked your network connection and your computer appears to be offline right now.",
                stories=[],
                freshness=FreshnessLevel.UNAVAILABLE,
                provider_used="none",
                is_live=False,
                is_stale=False,
                failure_reason=InformationFailureReason.INTERNET_OFFLINE,
                error_message="Confirmed offline: HTTPS and DNS connectivity probes failed.",
            )

        # 6. Internet is online, so this is a news source / provider failure (not offline!)
        if cache_key in self._cache:
            _, stale_res = self._cache[cache_key]
            stale_res.freshness = FreshnessLevel.STALE
            stale_res.is_stale = True
            stale_res.is_live = False
            stale_res.failure_reason = self._last_error_reason or InformationFailureReason.SOURCE_UNAVAILABLE
            return stale_res

        reason = self._last_error_reason if self._last_error_reason != InformationFailureReason.NONE else InformationFailureReason.SOURCE_UNAVAILABLE
        return LiveInformationResult(
            topic=display_topic,
            summary=f"Your internet connection is online, but the live news feeds for {display_topic} are temporarily unavailable ({reason.value.lower().replace('_', ' ')}).",
            stories=[],
            freshness=FreshnessLevel.UNAVAILABLE,
            provider_used="rss_exhausted",
            is_live=False,
            is_stale=False,
            failure_reason=reason,
            error_message=f"News feeds failed while internet is online (reason={reason.value}).",
        )

    def _record_exception_reason(self, exc: Exception) -> None:
        """Classify an HTTP/XML exception into a specific InformationFailureReason."""
        name = type(exc).__name__.lower()
        msg = str(exc).lower()
        if "timeout" in name or "timed out" in msg:
            self._last_error_reason = InformationFailureReason.SOURCE_TIMEOUT
        elif "gaierror" in name or "name or service not known" in msg or "getaddrinfo" in msg or "connecterror" in name:
            self._last_error_reason = InformationFailureReason.DNS_FAILURE
        elif "parseerror" in name or "xml" in name:
            self._last_error_reason = InformationFailureReason.PARSING_FAILED
        else:
            self._last_error_reason = InformationFailureReason.SOURCE_UNAVAILABLE

    async def _fetch_google_news_rss(
        self,
        cat: str = "top",
        query: Optional[str] = None,
        max_items: int = 10,
    ) -> Optional[LiveInformationResult]:
        """Fetch and parse Google News RSS with SSRF protection and bounded payload size."""
        try:
            if query and query.strip():
                url = f"https://news.google.com/rss/search?q={quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
            else:
                url = self.GOOGLE_FEEDS.get(cat, self.GOOGLE_FEEDS["top"])

            if not is_safe_url(url):
                return None

            client = await self.get_http_client()
            resp = await client.get(url)
            if resp.status_code == 429:
                self._last_error_reason = InformationFailureReason.RATE_LIMITED
                return None
            if resp.status_code != 200:
                self._last_error_reason = InformationFailureReason.HTTP_ERROR
                return None

            # Bounded payload check (max 1.5MB to prevent memory exhaustion)
            if len(resp.content) > 1_500_000:
                return None

            # Safe ElementTree XML parsing
            root = ET.fromstring(resp.text)
            channel = root.find("channel")
            if channel is None:
                self._last_error_reason = InformationFailureReason.PARSING_FAILED
                return None

            stories: List[LiveStory] = []
            seen_titles = set()

            for item in channel.findall("item"):
                raw_title = item.findtext("title", "")
                link = item.findtext("link", "").strip()
                pub_date = item.findtext("pubDate", "Today")
                source_elem = item.find("source")
                source_name = source_elem.text.strip() if (source_elem is not None and source_elem.text) else ""

                if not raw_title or not link or not is_safe_url(link):
                    continue

                clean_title = html.unescape(raw_title).strip()
                # Strip publisher suffix if present (e.g., "Headline - The Hindu")
                if " - " in clean_title:
                    parts = clean_title.rsplit(" - ", 1)
                    clean_title = parts[0].strip()
                    if not source_name and len(parts) > 1:
                        source_name = parts[1].strip()

                if not source_name:
                    source_name = "Google News"

                norm = re.sub(r"[^\w\s]", "", clean_title.lower())
                if not clean_title or norm in seen_titles:
                    continue
                seen_titles.add(norm)

                desc = item.findtext("description", "")
                snippet = re.sub(r"<[^>]+>", "", html.unescape(desc)).strip() if desc else clean_title

                stories.append(LiveStory(
                    title=clean_title,
                    source=source_name,
                    url=link,
                    snippet=snippet[:200] if len(snippet) > 200 else snippet,
                    published_time=pub_date[:16] if pub_date else "Today",
                    category=cat.title(),
                ))
                if len(stories) >= max_items:
                    break

            if stories:
                spoken = self._synthesize_spoken_summary((query or cat).title(), stories)
                return LiveInformationResult(
                    topic=(query or cat).title(),
                    summary=spoken,
                    stories=stories,
                    freshness=FreshnessLevel.LIVE,
                    provider_used="GoogleNewsRSS",
                    is_live=True,
                    is_stale=False,
                )
        except Exception as e:
            self._record_exception_reason(e)
            print(f"  [live_info] Google News RSS notice ({cat}): {type(e).__name__}", flush=True)
        return None

    async def _fetch_bbc_news_rss(
        self,
        cat: str = "top",
        max_items: int = 10,
    ) -> Optional[LiveInformationResult]:
        """Fetch and parse BBC News RSS with SSRF protection and bounded payload size."""
        try:
            url = self.BBC_FEEDS.get(cat, self.BBC_FEEDS["top"])
            if not is_safe_url(url):
                return None

            client = await self.get_http_client()
            resp = await client.get(url)
            if resp.status_code == 429:
                self._last_error_reason = InformationFailureReason.RATE_LIMITED
                return None
            if resp.status_code != 200:
                self._last_error_reason = InformationFailureReason.HTTP_ERROR
                return None

            if len(resp.content) > 1_500_000:
                return None

            root = ET.fromstring(resp.text)
            channel = root.find("channel")
            if channel is None:
                self._last_error_reason = InformationFailureReason.PARSING_FAILED
                return None

            stories: List[LiveStory] = []
            seen_titles = set()

            for item in channel.findall("item"):
                raw_title = item.findtext("title", "")
                link = item.findtext("link", "").strip()
                desc = item.findtext("description", "")
                pub_date = item.findtext("pubDate", "Today")

                if not raw_title or not link or not is_safe_url(link):
                    continue

                clean_title = html.unescape(raw_title).strip()
                norm = re.sub(r"[^\w\s]", "", clean_title.lower())
                if not clean_title or norm in seen_titles:
                    continue
                seen_titles.add(norm)

                snippet = re.sub(r"<[^>]+>", "", html.unescape(desc)).strip() if desc else clean_title

                stories.append(LiveStory(
                    title=clean_title,
                    source="BBC News",
                    url=link,
                    snippet=snippet[:200] if len(snippet) > 200 else snippet,
                    published_time=pub_date[:16] if pub_date else "Today",
                    category=cat.title(),
                ))
                if len(stories) >= max_items:
                    break

            if stories:
                spoken = self._synthesize_spoken_summary(cat.title(), stories)
                return LiveInformationResult(
                    topic=cat.title(),
                    summary=spoken,
                    stories=stories,
                    freshness=FreshnessLevel.LIVE,
                    provider_used="BBC_RSS",
                    is_live=True,
                    is_stale=False,
                )
        except Exception as e:
            self._record_exception_reason(e)
            print(f"  [live_info] BBC News RSS notice ({cat}): {type(e).__name__}", flush=True)
        return None

    async def _fetch_backup_rss(
        self,
        cat: str = "top",
        max_items: int = 10,
    ) -> Optional[LiveInformationResult]:
        """Fetch and parse tertiary backup RSS feeds (NPR / Ars Technica)."""
        try:
            url = self.BACKUP_FEEDS.get(cat, self.BACKUP_FEEDS["top"])
            if not is_safe_url(url):
                return None

            client = await self.get_http_client()
            resp = await client.get(url)
            if resp.status_code == 429:
                self._last_error_reason = InformationFailureReason.RATE_LIMITED
                return None
            if resp.status_code != 200:
                self._last_error_reason = InformationFailureReason.HTTP_ERROR
                return None

            if len(resp.content) > 1_500_000:
                return None

            root = ET.fromstring(resp.text)
            channel = root.find("channel")
            if channel is None:
                self._last_error_reason = InformationFailureReason.PARSING_FAILED
                return None

            source_label = "Ars Technica" if "arstechnica" in url else "NPR News"
            stories: List[LiveStory] = []
            seen_titles = set()

            for item in channel.findall("item"):
                raw_title = item.findtext("title", "")
                link = item.findtext("link", "").strip()
                desc = item.findtext("description", "")
                pub_date = item.findtext("pubDate", "Today")

                if not raw_title or not link or not is_safe_url(link):
                    continue

                clean_title = html.unescape(raw_title).strip()
                norm = re.sub(r"[^\w\s]", "", clean_title.lower())
                if not clean_title or norm in seen_titles:
                    continue
                seen_titles.add(norm)

                snippet = re.sub(r"<[^>]+>", "", html.unescape(desc)).strip() if desc else clean_title

                stories.append(LiveStory(
                    title=clean_title,
                    source=source_label,
                    url=link,
                    snippet=snippet[:200] if len(snippet) > 200 else snippet,
                    published_time=pub_date[:16] if pub_date else "Today",
                    category=cat.title(),
                ))
                if len(stories) >= max_items:
                    break

            if stories:
                spoken = self._synthesize_spoken_summary(cat.title(), stories)
                return LiveInformationResult(
                    topic=cat.title(),
                    summary=spoken,
                    stories=stories,
                    freshness=FreshnessLevel.LIVE,
                    provider_used=source_label,
                    is_live=True,
                    is_stale=False,
                )
        except Exception as e:
            self._record_exception_reason(e)
            print(f"  [live_info] Backup RSS notice ({cat}): {type(e).__name__}", flush=True)
        return None

    @staticmethod
    def _merge_and_deduplicate(
        list_a: List[LiveStory],
        list_b: List[LiveStory],
        max_items: int = 10,
    ) -> List[LiveStory]:
        """Merge stories from multiple providers with deduplication and publisher attribution preservation."""
        merged: List[LiveStory] = []
        seen_titles = set()

        for story in list_a + list_b:
            norm = re.sub(r"[^\w\s]", "", story.title.lower())
            if norm not in seen_titles:
                seen_titles.add(norm)
                merged.append(story)
            if len(merged) >= max_items:
                break
        return merged

    @staticmethod
    def _synthesize_spoken_summary(topic: str, stories: List[LiveStory]) -> str:
        """Create a clean, natural, concise 2-3 story spoken news summary for TTS."""
        if not stories:
            return f"No news stories were found for {topic}."

        label = "headlines" if topic.lower() in {"top", "top stories", "general", "news"} else f"{topic} stories"
        if len(stories) == 1:
            return f"Here is the top headline: {stories[0].title}, reported by {stories[0].source}."

        s1 = stories[0]
        s2 = stories[1]
        if len(stories) >= 3:
            s3 = stories[2]
            return (
                f"Here are the latest {label}: First, {s1.title}, reported by {s1.source}. "
                f"Second, {s2.title}, from {s2.source}. "
                f"And finally, {s3.title}, via {s3.source}."
            )
        return (
            f"Here are the latest {label}: First, {s1.title}, reported by {s1.source}. "
            f"Also, {s2.title}, from {s2.source}."
        )


# Global authoritative singleton instance
live_information_manager = LiveInformationManager()
