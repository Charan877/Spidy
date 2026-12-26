"""
SPIDY Live Market Data Service
==============================
Provides real-time, non-mocked financial market quotes, indices tracking,
watchlist management, and market state awareness for the SPIDY Intelligence Interface.

Features:
- Real-time data from authoritative Yahoo Finance Chart API.
- Native tracking for Indian indices (NIFTY 50, SENSEX) and US / Global equities.
- Exchange operational state detection (NSE/BSE IST, NYSE/NASDAQ US Eastern).
- In-memory caching with 60s TTL and stale-data fallback on offline/network errors.
- Watchlist persistence in market_watchlist.json.
- Humanized spoken summaries for voice responses.
"""

import asyncio
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone, timedelta
from enum import Enum
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import httpx

logger = logging.getLogger("spidy.market")

WATCHLIST_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "market_watchlist.json")

DEFAULT_WATCHLIST = [
    "^NSEI",       # NIFTY 50
    "^BSESN",      # SENSEX
    "RELIANCE.NS", # Reliance Industries
    "TCS.NS",      # Tata Consultancy Services
    "AAPL",        # Apple Inc.
    "NVDA",        # NVIDIA Corporation
]

DISPLAY_NAMES = {
    "^NSEI": "NIFTY 50",
    "^BSESN": "SENSEX",
    "RELIANCE.NS": "Reliance",
    "TCS.NS": "TCS",
    "INFY.NS": "Infosys",
    "HDFCBANK.NS": "HDFC Bank",
    "AAPL": "Apple",
    "MSFT": "Microsoft",
    "GOOGL": "Alphabet",
    "NVDA": "NVIDIA",
    "TSLA": "Tesla",
}


class MarketState(str, Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    PRE_MARKET = "PRE_MARKET"
    POST_MARKET = "POST_MARKET"


@dataclass
class MarketQuote:
    symbol: str
    name: str
    price: float
    change: float
    change_percent: float
    currency: str
    timestamp: float
    market_state: MarketState
    exchange: str
    day_high: Optional[float] = None
    day_low: Optional[float] = None
    volume: Optional[int] = None
    freshness: str = "LIVE"
    error_message: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["market_state"] = self.market_state.value
        return d


class MarketDataService:
    def __init__(self, cache_ttl_seconds: float = 60.0):
        self.cache_ttl = cache_ttl_seconds
        self._cache: Dict[str, MarketQuote] = {}
        self._cache_time: Dict[str, float] = {}
        self._chart_cache: Dict[str, Dict[str, Any]] = {}
        self._chart_cache_time: Dict[str, float] = {}
        self._client: Optional[httpx.AsyncClient] = None
        self._watchlist: List[str] = self._load_watchlist()

    def _load_watchlist(self) -> List[str]:
        if os.path.exists(WATCHLIST_FILE):
            try:
                with open(WATCHLIST_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list) and len(data) > 0:
                        return data
            except Exception as e:
                logger.warning(f"Error loading watchlist from {WATCHLIST_FILE}: {e}")
        return list(DEFAULT_WATCHLIST)

    def _save_watchlist(self):
        try:
            with open(WATCHLIST_FILE, "w", encoding="utf-8") as f:
                json.dump(self._watchlist, f, indent=2)
        except Exception as e:
            logger.error(f"Error saving watchlist to {WATCHLIST_FILE}: {e}")

    def get_watchlist(self) -> List[str]:
        return list(self._watchlist)

    def add_to_watchlist(self, symbol: str) -> bool:
        sym = symbol.strip().upper()
        if sym and sym not in self._watchlist:
            self._watchlist.append(sym)
            self._save_watchlist()
            return True
        return False

    def remove_from_watchlist(self, symbol: str) -> bool:
        sym = symbol.strip().upper()
        if sym in self._watchlist:
            self._watchlist.remove(sym)
            self._save_watchlist()
            return True
        return False

    @staticmethod
    def get_market_state(exchange: str = "NSE") -> MarketState:
        """Determines if the relevant exchange is open, pre-market, post-market, or closed."""
        now_utc = datetime.now(timezone.utc)
        ex_upper = exchange.upper()

        if ex_upper in ("NSE", "BSE", "NSI", "BOM"):
            # India IST: UTC + 5:30
            ist_offset = timedelta(hours=5, minutes=30)
            ist_now = now_utc + ist_offset
            weekday = ist_now.weekday()  # 0=Monday, 6=Sunday
            if weekday >= 5:
                return MarketState.CLOSED

            curr_min = ist_now.hour * 60 + ist_now.minute
            open_min = 9 * 60 + 15    # 09:15
            close_min = 15 * 60 + 30  # 15:30
            pre_min = 9 * 60          # 09:00
            post_min = 16 * 60        # 16:00

            if open_min <= curr_min <= close_min:
                return MarketState.OPEN
            elif pre_min <= curr_min < open_min:
                return MarketState.PRE_MARKET
            elif close_min < curr_min <= post_min:
                return MarketState.POST_MARKET
            else:
                return MarketState.CLOSED

        else:
            # US Markets: Approximate US Eastern (UTC - 5 / -4). Use UTC-4 / -5 window.
            # Weekday check
            us_offset = timedelta(hours=-4)  # EDT approx
            us_now = now_utc + us_offset
            if us_now.weekday() >= 5:
                return MarketState.CLOSED

            curr_min = us_now.hour * 60 + us_now.minute
            open_min = 9 * 60 + 30    # 09:30
            close_min = 16 * 60       # 16:00
            pre_min = 4 * 60          # 04:00
            post_min = 20 * 60        # 20:00

            if open_min <= curr_min <= close_min:
                return MarketState.OPEN
            elif pre_min <= curr_min < open_min:
                return MarketState.PRE_MARKET
            elif close_min < curr_min <= post_min:
                return MarketState.POST_MARKET
            else:
                return MarketState.CLOSED

    async def _get_client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        if (
            self._client is None
            or self._client.is_closed
            or getattr(self, "_client_loop", None) != loop
        ):
            if self._client and not self._client.is_closed:
                try:
                    await self._client.aclose()
                except Exception:
                    pass
            self._client = httpx.AsyncClient(
                timeout=8.0,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0.0.0 Safari/537.36"
                    ),
                    "Accept": "application/json",
                },
            )
            self._client_loop = loop
        return self._client

    async def fetch_quote(self, symbol: str, force_refresh: bool = False) -> MarketQuote:
        """Fetch quote for a specific ticker symbol with caching and truthful fallback."""
        sym = symbol.strip().upper()
        now = time.time()

        if not force_refresh and sym in self._cache:
            age = now - self._cache_time.get(sym, 0)
            if age < self.cache_ttl:
                return self._cache[sym]

        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(sym)}?interval=1d&range=1d"
        try:
            client = await self._get_client()
            resp = await client.get(url)
            if resp.status_code == 200:
                data = resp.json()
                chart = data.get("chart", {})
                result = chart.get("result")
                if result and len(result) > 0:
                    meta = result[0].get("meta", {})
                    current_price = meta.get("regularMarketPrice")
                    prev_close = meta.get("chartPreviousClose") or meta.get("previousClose")
                    currency = meta.get("currency", "USD")
                    exchange = meta.get("exchangeName", "")
                    
                    if current_price is None:
                        raise ValueError(f"No price available in quote meta for {sym}")

                    prev_close_val = prev_close if prev_close else current_price
                    change = round(current_price - prev_close_val, 2)
                    change_pct = round((change / prev_close_val) * 100, 2) if prev_close_val else 0.0

                    display_name = DISPLAY_NAMES.get(
                        sym,
                        meta.get("shortName") or meta.get("instrumentType") or sym
                    )

                    is_indian = sym.endswith(".NS") or sym.endswith(".BO") or sym in ("^NSEI", "^BSESN")
                    market_state = self.get_market_state("NSE" if is_indian else "US")

                    quote_obj = MarketQuote(
                        symbol=sym,
                        name=display_name,
                        price=round(current_price, 2),
                        change=change,
                        change_percent=change_pct,
                        currency=currency,
                        timestamp=now,
                        market_state=market_state,
                        exchange=exchange,
                        day_high=meta.get("regularMarketDayHigh"),
                        day_low=meta.get("regularMarketDayLow"),
                        volume=meta.get("regularMarketVolume"),
                        freshness="LIVE",
                        error_message=None,
                    )
                    self._cache[sym] = quote_obj
                    self._cache_time[sym] = now
                    return quote_obj

            # If HTTP error or empty result:
            err_msg = f"HTTP {resp.status_code}" if resp.status_code != 200 else "Empty response"
            logger.warning(f"Failed to fetch market quote for {sym}: {err_msg}")
        except Exception as e:
            err_msg = str(e)
            logger.warning(f"Exception fetching market quote for {sym}: {err_msg}")

        # Fallback to stale cached data if available
        if sym in self._cache:
            cached = self._cache[sym]
            cached.freshness = "STALE"
            return cached

        # Uncached failure
        is_indian = sym.endswith(".NS") or sym.endswith(".BO") or sym in ("^NSEI", "^BSESN")
        return MarketQuote(
            symbol=sym,
            name=DISPLAY_NAMES.get(sym, sym),
            price=0.0,
            change=0.0,
            change_percent=0.0,
            currency="INR" if is_indian else "USD",
            timestamp=now,
            market_state=self.get_market_state("NSE" if is_indian else "US"),
            exchange="",
            freshness="UNAVAILABLE",
            error_message=err_msg,
        )

    async def fetch_quotes(
        self, symbols: Optional[List[str]] = None, force_refresh: bool = False
    ) -> List[MarketQuote]:
        """Fetch quotes concurrently for all requested symbols or full watchlist."""
        syms = symbols if symbols is not None else self._watchlist
        tasks = [self.fetch_quote(s, force_refresh=force_refresh) for s in syms]
        return await asyncio.gather(*tasks)

    async def fetch_chart_series(
        self,
        symbol: str,
        range_key: str = "1M",
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        """Fetch real historical price series from Yahoo Finance Chart API. Never fabricates points."""
        sym = symbol.strip().upper()
        range_map = {
            "1D": ("1d", "5m"),
            "5D": ("5d", "30m"),
            "1M": ("1mo", "1d"),
            "6M": ("6mo", "1d"),
            "1Y": ("1y", "1wk"),
        }
        rk = range_key.strip().upper()
        yf_range, yf_interval = range_map.get(rk, ("1mo", "1d"))
        if rk not in range_map:
            rk = "1M"

        cache_key = f"{sym}:{rk}"
        now = time.time()
        if not force_refresh and cache_key in self._chart_cache:
            if now - self._chart_cache_time.get(cache_key, 0.0) < self.cache_ttl:
                return dict(self._chart_cache[cache_key])

        url = (
            f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(sym)}"
            f"?interval={yf_interval}&range={yf_range}"
        )
        err_msg = None
        try:
            client = await self._get_client()
            resp = await client.get(url)
            if resp.status_code == 200:
                data = resp.json()
                result = data.get("chart", {}).get("result")
                if result and len(result) > 0:
                    entry = result[0]
                    meta = entry.get("meta", {})
                    timestamps = entry.get("timestamp") or []
                    quote_list = entry.get("indicators", {}).get("quote") or []
                    closes = (quote_list[0].get("close") if quote_list else None) or []
                    points: List[Dict[str, Any]] = []
                    for ts, close in zip(timestamps, closes):
                        if ts is not None and close is not None:
                            points.append({"ts": int(ts), "close": round(float(close), 2)})
                    if points:
                        prev_close = meta.get("chartPreviousClose") or meta.get("previousClose") or points[0]["close"]
                        latest = meta.get("regularMarketPrice") or points[-1]["close"]
                        change = round(float(latest) - float(prev_close), 2)
                        change_pct = round((change / float(prev_close)) * 100, 2) if prev_close else 0.0
                        payload = {
                            "symbol": sym,
                            "name": DISPLAY_NAMES.get(sym, meta.get("shortName") or sym),
                            "range": rk,
                            "interval": yf_interval,
                            "currency": meta.get("currency", "USD"),
                            "exchange": meta.get("exchangeName", ""),
                            "price": round(float(latest), 2),
                            "change": change,
                            "change_percent": change_pct,
                            "points": points,
                            "freshness": "LIVE",
                            "timestamp": now,
                            "error_message": None,
                        }
                        self._chart_cache[cache_key] = payload
                        self._chart_cache_time[cache_key] = now
                        return dict(payload)
                err_msg = "Empty chart series returned by provider"
            else:
                err_msg = f"HTTP {resp.status_code}"
        except Exception as e:
            err_msg = str(e)
            logger.warning(f"Exception fetching chart series for {sym} ({rk}): {err_msg}")

        if cache_key in self._chart_cache:
            stale = dict(self._chart_cache[cache_key])
            stale["freshness"] = "STALE"
            stale["error_message"] = err_msg
            return stale

        is_indian = sym.endswith(".NS") or sym.endswith(".BO") or sym in ("^NSEI", "^BSESN")
        return {
            "symbol": sym,
            "name": DISPLAY_NAMES.get(sym, sym),
            "range": rk,
            "interval": yf_interval,
            "currency": "INR" if is_indian else "USD",
            "exchange": "",
            "price": 0.0,
            "change": 0.0,
            "change_percent": 0.0,
            "points": [],
            "freshness": "UNAVAILABLE",
            "timestamp": now,
            "error_message": err_msg or "Market data unavailable",
        }

    async def format_market_strip(self) -> List[Dict[str, Any]]:
        """Return formatted list of quotes suitable for companion UI market ticker."""
        quotes = await self.fetch_quotes()
        return [q.to_dict() for q in quotes]

    async def format_spoken_market_summary(self, symbols: Optional[List[str]] = None) -> str:
        """Produce a crisp, natural humanized market briefing for voice response."""
        target_syms = symbols if symbols is not None else ["^NSEI", "^BSESN", "AAPL"]
        quotes = await self.fetch_quotes(target_syms)

        valid_quotes = [q for q in quotes if q.freshness in ("LIVE", "CACHED", "STALE") and q.price > 0]
        if not valid_quotes:
            return "I was unable to retrieve live market data right now due to a network connection issue."

        parts = []
        for q in valid_quotes:
            direction = "up" if q.change >= 0 else "down"
            curr_name = "rupees" if q.currency == "INR" else "dollars"
            pct_abs = abs(q.change_percent)
            parts.append(
                f"{q.name} is trading at {q.price:,.2f} {curr_name}, {direction} {pct_abs}% today"
            )

        return "Here is the current market update: " + "; ".join(parts) + "."

    async def close(self):
        if self._client and not self._client.is_closed:
            await self._client.aclose()


# Singleton instance
market_data_service = MarketDataService()
