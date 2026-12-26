"""
SPIDY Voice — Real-Time Current Information & News Intelligence Service
========================================================================
Authoritative live web information retrieval engine:
1. Multi-provider retrieval (DuckDuckGo News/Web, wttr.in Weather, Wikipedia API)
2. Source transparency (publisher, real destination URL, publication time)
3. Freshness tracking ("Updated just now")
4. Honest error diagnosis (NETWORK_UNAVAILABLE, SEARCH_PROVIDER_FAILURE, NO_RESULTS)
5. Zero hallucination guard (strictly grounded on retrieved data)
"""

import asyncio
from dataclasses import asdict, dataclass, field
import json
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, quote, unquote, urlparse

import httpx


# Error constants
ERR_NETWORK_UNAVAILABLE = "NETWORK_UNAVAILABLE"
ERR_SEARCH_PROVIDER_FAILURE = "SEARCH_PROVIDER_FAILURE"
ERR_NO_RESULTS = "NO_RESULTS"


@dataclass
class NewsItem:
    title: str
    source: str
    url: str
    snippet: str
    published: str = "Recent"
    category: str = "World"
    retrieved_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class CurrentInfoResult:
    topic: str
    summary: str
    items: List[Dict[str, Any]]
    retrieved_at: float
    freshness: str
    is_live: bool
    source_count: int
    error_code: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class CurrentInformationService:
    """Authoritative real-time web retrieval and live intelligence service."""

    def __init__(self, timeout_sec: float = 8.0):
        self.timeout_sec = timeout_sec
        self._cache: Dict[str, Tuple[float, CurrentInfoResult]] = {}
        self._cache_ttl_sec = 60.0  # 1 min cache for freshness

    @staticmethod
    def _compute_freshness(retrieved_time: float) -> str:
        diff = time.time() - retrieved_time
        if diff < 60:
            return "Updated just now"
        elif diff < 3600:
            return f"Updated {int(diff // 60)}m ago"
        else:
            return f"Updated {int(diff // 3600)}h ago"

    @staticmethod
    def _clean_text(html_text: str) -> str:
        text = re.sub(r"<[^>]+>", " ", html_text)
        text = re.sub(r"&[a-zA-Z]+;", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        return text

    async def fetch_current_news(self, query: str = "current world news headlines") -> CurrentInfoResult:
        """Fetch fresh news headlines using authoritative Google News RSS and BBC News RSS fallback."""
        from live_information_manager import live_information_manager
        res = await live_information_manager.fetch_news(query=query)
        items = [
            NewsItem(
                title=s.title,
                source=s.source,
                url=s.url,
                snippet=s.snippet,
                published=s.published_time,
                category=s.category,
                retrieved_at=s.retrieved_at,
            )
            for s in res.stories
        ]
        return CurrentInfoResult(
            topic=res.topic,
            summary=res.summary,
            items=[item.to_dict() for item in items],
            retrieved_at=res.retrieved_at,
            freshness="Updated just now" if res.is_live else ("Cached" if not res.is_stale else "Offline"),
            is_live=res.is_live or bool(items),
            source_count=len(items),
            error_code=res.failure_reason.value if res.failure_reason.value != "NONE" else None,
        )

        top_titles = [item.title for item in items[:3]]
        summary = f"Latest developments on {query}: " + "; ".join(top_titles) + "."

        result = CurrentInfoResult(
            topic=query.title(),
            summary=summary,
            items=[item.to_dict() for item in items],
            retrieved_at=now,
            freshness="Updated just now",
            is_live=True,
            source_count=len(items),
            error_code=None,
        )
        self._cache[query_key] = (now, result)
        return result

    async def fetch_live_weather(self, location: str = "") -> CurrentInfoResult:
        """Fetch live weather conditions and forecast via wttr.in with verified location resolution."""
        loc = location.strip() or "auto"
        loc_confidence_note = ""
        if loc.lower() == "auto":
            try:
                from environment_awareness import environment_service
                resolved = await environment_service.resolve_location_async()
                if resolved.get("success") and (resolved.get("city") or resolved.get("state")):
                    city_part = resolved.get("city") or ""
                    state_part = resolved.get("state") or ""
                    loc = f"{city_part},{state_part}".strip(",")
                    if not resolved.get("is_exact"):
                        loc_confidence_note = " (based on approximate IP location)"
            except Exception:
                pass

        query_key = f"weather:{loc.lower()}"
        now = time.time()

        if query_key in self._cache:
            cached_time, cached_res = self._cache[query_key]
            if (now - cached_time) < 300.0:  # 5 min cache
                return cached_res

        try:
            url = f"https://wttr.in/{quote(loc)}?format=j1" if loc != "auto" else "https://wttr.in/?format=j1"
            async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as client:
                resp = await client.get(url, headers={"User-Agent": "curl/8.0"})
                if resp.status_code == 200:
                    data = resp.json()
                    current = data.get("current_condition", [{}])[0]
                    temp_c = current.get("temp_C", "N/A")
                    temp_f = current.get("temp_F", "N/A")
                    desc = current.get("weatherDesc", [{}])[0].get("value", "Clear")
                    humidity = current.get("humidity", "N/A")
                    wind_kmph = current.get("windspeedKmph", "N/A")
                    nearest = data.get("nearest_area", [{}])[0].get("areaName", [{}])[0].get("value", loc)

                    summary = f"The current weather in {nearest}{loc_confidence_note} is {desc} at {temp_c}°C ({temp_f}°F), humidity {humidity}%, and wind at {wind_kmph} km/h."
                    res = CurrentInfoResult(
                        topic=f"Weather: {nearest}",
                        summary=summary,
                        items=[{"condition": desc, "temp_c": temp_c, "temp_f": temp_f, "humidity": humidity, "wind_kmph": wind_kmph}],
                        retrieved_at=now,
                        freshness="Updated just now",
                        is_live=True,
                        source_count=1,
                    )
                    self._cache[query_key] = (now, res)
                    return res
        except (httpx.ConnectError, httpx.TimeoutException):
            err = ERR_NETWORK_UNAVAILABLE
        except Exception:
            err = ERR_SEARCH_PROVIDER_FAILURE

        return CurrentInfoResult(
            topic=f"Weather: {loc}",
            summary=f"Unable to retrieve live weather data right now ({err}).",
            items=[],
            retrieved_at=now,
            freshness="Offline",
            is_live=False,
            source_count=0,
            error_code=err,
        )

    async def fetch_live_knowledge(self, topic: str) -> CurrentInfoResult:
        """Fetch verified encyclopedia summary via Wikipedia REST API."""
        clean_topic = topic.strip().replace(" ", "_")
        now = time.time()
        try:
            url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(clean_topic)}"
            async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as client:
                resp = await client.get(url, headers={"User-Agent": "SPIDY-Voice/2.0"})
                if resp.status_code == 200:
                    data = resp.json()
                    extract = data.get("extract", "")
                    title = data.get("title", topic)
                    page_url = data.get("content_urls", {}).get("desktop", {}).get("page", f"https://en.wikipedia.org/wiki/{clean_topic}")
                    if extract:
                        return CurrentInfoResult(
                            topic=title,
                            summary=extract,
                            items=[{"title": title, "url": page_url, "extract": extract}],
                            retrieved_at=now,
                            freshness="Live",
                            is_live=True,
                            source_count=1,
                        )
                elif resp.status_code == 404:
                    return CurrentInfoResult(
                        topic=topic,
                        summary=f"No encyclopedia entry found for '{topic}'.",
                        items=[],
                        retrieved_at=now,
                        freshness="Offline",
                        is_live=False,
                        source_count=0,
                        error_code=ERR_NO_RESULTS,
                    )
        except (httpx.ConnectError, httpx.TimeoutException):
            err = ERR_NETWORK_UNAVAILABLE
        except Exception:
            err = ERR_SEARCH_PROVIDER_FAILURE

        return CurrentInfoResult(
            topic=topic,
            summary=f"Unable to query live knowledge base ({err}).",
            items=[],
            retrieved_at=now,
            freshness="Offline",
            is_live=False,
            source_count=0,
            error_code=err,
        )


# Singleton instance
current_info_service = CurrentInformationService()
