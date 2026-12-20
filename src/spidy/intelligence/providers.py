"""Multi-provider LLM abstraction and resilient fallback router."""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from openai import AsyncOpenAI

from spidy.core.config import SpidyConfig
from spidy.security.env_loader import is_placeholder, read_env_file
from spidy.security.redaction import redact_secrets


@dataclass(frozen=True)
class ToolCallRequest:
    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class LLMResponse:
    ok: bool
    text: str = ""
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    provider: str = ""
    model: str = ""
    latency_ms: float = 0.0
    error: str = ""
    fallback_attempts: list[str] = field(default_factory=list)


class LLMProvider(Protocol):
    name: str

    def is_configured(self) -> bool: ...

    async def generate(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 512,
        temperature: float = 0.3,
    ) -> LLMResponse: ...


class OpenAICompatibleProvider:
    """Unified async client for OpenAI-compatible endpoints (Groq, OpenRouter, Cloudflare, etc.)."""

    def __init__(
        self,
        name: str,
        api_key: str,
        base_url: str,
        models: list[str],
        timeout: float = 20.0,
        retry_fallback_model: str | None = None,
        requires_api_key: bool = True,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.name = name
        self._api_key = (api_key or "").strip()
        self.base_url = base_url.rstrip("/")
        self.models = list(models)
        self.timeout = timeout
        self.retry_fallback_model = retry_fallback_model
        self.requires_api_key = requires_api_key
        self.extra_headers = dict(extra_headers or {})
        self._client: AsyncOpenAI | None = None

    def is_configured(self) -> bool:
        if not self.requires_api_key:
            return bool(self.base_url and self.models)
        return bool(
            self._api_key and not is_placeholder(self._api_key) and self.base_url and self.models
        )

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self._api_key or "ollama",
                base_url=self.base_url,
                timeout=self.timeout,
                max_retries=0,
                default_headers=self.extra_headers or None,
            )
        return self._client

    async def generate(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 512,
        temperature: float = 0.3,
    ) -> LLMResponse:
        if not self.is_configured():
            return LLMResponse(ok=False, provider=self.name, error="Provider is not configured.")

        client = self._get_client()
        candidates = list(self.models)
        if self.retry_fallback_model and self.retry_fallback_model not in candidates:
            candidates.append(self.retry_fallback_model)

        last_err = ""
        for model in candidates:
            t0 = time.perf_counter()
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
            if tools:
                kwargs["tools"] = tools
                kwargs["tool_choice"] = "auto"
            try:
                resp = await client.chat.completions.create(**kwargs)
                latency_ms = (time.perf_counter() - t0) * 1000.0
                msg = resp.choices[0].message if resp.choices else None
                text = (getattr(msg, "content", None) or "").strip() if msg else ""
                calls: list[ToolCallRequest] = []
                for tc in getattr(msg, "tool_calls", None) or []:
                    fn = getattr(tc, "function", None)
                    raw_args = getattr(fn, "arguments", "{}") or "{}"
                    try:
                        parsed_args = (
                            json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                        )
                    except Exception:
                        parsed_args = {}
                    calls.append(
                        ToolCallRequest(
                            call_id=str(getattr(tc, "id", "") or ""),
                            name=str(getattr(fn, "name", "") or ""),
                            arguments=parsed_args if isinstance(parsed_args, dict) else {},
                        )
                    )
                return LLMResponse(
                    ok=True,
                    text=text,
                    tool_calls=calls,
                    provider=self.name,
                    model=model,
                    latency_ms=round(latency_ms, 1),
                )
            except Exception as exc:
                last_err = redact_secrets(f"{type(exc).__name__}: {exc}")[:200]
                low = last_err.lower()
                # Retry next candidate model on provider/rate/not-found errors
                if any(
                    tok in low
                    for tok in ("400", "404", "429", "provider returned error", "rate", "not found")
                ):
                    continue
                break

        return LLMResponse(
            ok=False, provider=self.name, model=self.models[0], error=last_err or "Request failed."
        )


class CloudflareWorkersAIProvider:
    """Cloudflare Workers AI OpenAI-compatible provider with lazy account_id discovery."""

    def __init__(
        self,
        api_token: str,
        account_id: str = "",
        models: list[str] | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.name = "Cloudflare"
        self._api_token = (api_token or "").strip()
        self._account_id = (account_id or "").strip()
        self.models = list(
            models or ["@cf/meta/llama-3.3-70b-instruct-fp8-fast", "@cf/zai-org/glm-4.7-flash"]
        )
        self.timeout = timeout
        self._inner: OpenAICompatibleProvider | None = None

    def is_configured(self) -> bool:
        return bool(self._api_token and not is_placeholder(self._api_token))

    async def _ensure_account_id(self) -> str:
        if self._account_id:
            return self._account_id
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                "https://api.cloudflare.com/client/v4/accounts",
                headers={"Authorization": f"Bearer {self._api_token}"},
            )
        if resp.status_code != 200:
            raise RuntimeError(f"Cloudflare account lookup failed (HTTP {resp.status_code}).")
        accounts = resp.json().get("result") or []
        if not accounts:
            raise RuntimeError("No Cloudflare account visible to token.")
        self._account_id = str(accounts[0].get("id") or "")
        return self._account_id

    async def generate(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 512,
        temperature: float = 0.3,
    ) -> LLMResponse:
        if not self.is_configured():
            return LLMResponse(
                ok=False, provider=self.name, error="Cloudflare token not configured."
            )
        try:
            acc_id = await self._ensure_account_id()
        except Exception as exc:
            return LLMResponse(ok=False, provider=self.name, error=redact_secrets(str(exc))[:180])
        if self._inner is None:
            self._inner = OpenAICompatibleProvider(
                name=self.name,
                api_key=self._api_token,
                base_url=f"https://api.cloudflare.com/client/v4/accounts/{acc_id}/ai/v1",
                models=self.models,
                timeout=self.timeout,
            )
        return await self._inner.generate(
            messages=messages, tools=tools, max_tokens=max_tokens, temperature=temperature
        )


class GeminiProvider:
    """Google Gemini REST provider prioritizing gemini-2.5-flash with fast timeout."""

    def __init__(
        self, api_key: str, models: list[str] | None = None, timeout: float = 12.0
    ) -> None:
        self.name = "Gemini"
        self._api_key = (api_key or "").strip()
        self.models = list(models or ["gemini-2.5-flash", "gemini-flash-latest"])
        self.timeout = timeout

    def is_configured(self) -> bool:
        return bool(self._api_key and not is_placeholder(self._api_key))

    async def generate(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 512,
        temperature: float = 0.3,
    ) -> LLMResponse:
        if not self.is_configured():
            return LLMResponse(ok=False, provider=self.name, error="Gemini API key not configured.")

        contents = []
        system_parts = []
        for m in messages:
            role = m.get("role", "user")
            content = str(m.get("content") or "")
            if role == "system":
                system_parts.append({"text": content})
            else:
                g_role = "model" if role == "assistant" else "user"
                contents.append({"role": g_role, "parts": [{"text": content}]})

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": system_parts}

        last_err = ""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for model in self.models:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                t0 = time.perf_counter()
                try:
                    resp = await client.post(url, params={"key": self._api_key}, json=payload)
                    latency_ms = (time.perf_counter() - t0) * 1000.0
                    if resp.status_code == 200:
                        data = resp.json()
                        parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get(
                            "parts"
                        ) or []
                        text = " ".join(p.get("text", "") for p in parts if p.get("text")).strip()
                        return LLMResponse(
                            ok=True,
                            text=text,
                            provider=self.name,
                            model=model,
                            latency_ms=round(latency_ms, 1),
                        )
                    last_err = redact_secrets(f"HTTP {resp.status_code}: {resp.text[:160]}")
                    if resp.status_code == 429:
                        break
                except Exception as exc:
                    last_err = redact_secrets(f"{type(exc).__name__}: {exc}")[:160]
        return LLMResponse(
            ok=False, provider=self.name, model=self.models[0], error=last_err or "Gemini failed."
        )


class ProviderRouter:
    """Resilient fallback chain with circuit-breaker cooldowns and honest error reporting."""

    def __init__(self, providers: list[LLMProvider], per_provider_timeout: float = 22.0) -> None:
        self.providers = list(providers)
        self.per_provider_timeout = per_provider_timeout
        self._cooldowns: dict[str, tuple[float, str]] = {}

    def _cooldown_seconds(self, error: str) -> float:
        low = (error or "").lower()
        if "402" in low or "insufficient balance" in low or "billing" in low:
            return 3600.0
        if "429" in low or "quota" in low or "rate" in low:
            return 60.0
        if "timeout" in low:
            return 20.0
        return 15.0

    def in_cooldown(self, name: str) -> bool:
        entry = self._cooldowns.get(name)
        return bool(entry and time.time() < entry[0])

    def health_summary(self) -> list[dict[str, Any]]:
        now = time.time()
        out = []
        for p in self.providers:
            cd = self._cooldowns.get(p.name)
            rem = max(0.0, cd[0] - now) if cd else 0.0
            out.append(
                {
                    "provider": p.name,
                    "configured": p.is_configured(),
                    "cooldown_remaining_s": round(rem, 1),
                    "last_error": cd[1] if (cd and rem > 0) else "",
                }
            )
        return out

    async def generate(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 512,
        temperature: float = 0.3,
    ) -> LLMResponse:
        attempts: list[str] = []
        for provider in self.providers:
            if not provider.is_configured():
                continue
            if self.in_cooldown(provider.name):
                _, reason = self._cooldowns[provider.name]
                attempts.append(f"{provider.name}: cooldown ({reason[:60]})")
                continue
            try:
                res = await asyncio.wait_for(
                    provider.generate(
                        messages=messages,
                        tools=tools,
                        max_tokens=max_tokens,
                        temperature=temperature,
                    ),
                    timeout=self.per_provider_timeout,
                )
            except TimeoutError:
                res = LLMResponse(
                    ok=False,
                    provider=provider.name,
                    error=f"Timed out after {self.per_provider_timeout:.1f}s",
                )
            except Exception as exc:
                res = LLMResponse(
                    ok=False,
                    provider=provider.name,
                    error=redact_secrets(f"{type(exc).__name__}: {exc}")[:160],
                )

            if res.ok:
                self._cooldowns.pop(provider.name, None)
                return LLMResponse(
                    ok=True,
                    text=res.text,
                    tool_calls=res.tool_calls,
                    provider=res.provider,
                    model=res.model,
                    latency_ms=res.latency_ms,
                    fallback_attempts=attempts,
                )

            err_short = (res.error or "unknown error").split("\n", 1)[0][:110]
            attempts.append(f"{provider.name}: {err_short}")
            self._cooldowns[provider.name] = (
                time.time() + self._cooldown_seconds(res.error),
                err_short,
            )

        detail = "; ".join(attempts) if attempts else "no configured providers available"
        return LLMResponse(
            ok=False,
            provider="None",
            error=f"All configured providers failed ({detail}).",
            fallback_attempts=attempts,
        )


def build_default_router(config: SpidyConfig) -> ProviderRouter:
    """Construct the ordered provider chain from config, process env, and project .env."""
    env_file = read_env_file(config.project_root / ".env")

    def _secret(*names: str) -> str:
        for n in names:
            v = (os.environ.get(n) or env_file.get(n) or "").strip()
            if v:
                return v
        return ""

    providers_by_key: dict[str, LLMProvider] = {
        "groq": OpenAICompatibleProvider(
            name="Groq",
            api_key=_secret("GROQ_API_KEY"),
            base_url="https://api.groq.com/openai/v1",
            models=["qwen/qwen3.8-27b", "llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
        ),
        "openrouter": OpenAICompatibleProvider(
            name="OpenRouter",
            api_key=_secret("OPENROUTER_API_KEY"),
            base_url="https://openrouter.ai/api/v1",
            models=["nvidia/nemotron-3-ultra-550b-a55b:free"],
            retry_fallback_model="openrouter/free",
        ),
        "cloudflare": CloudflareWorkersAIProvider(
            api_token=_secret("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_API"),
            account_id=_secret("CLOUDFLARE_ACCOUNT_ID"),
        ),
        "gemini": GeminiProvider(api_key=_secret("GEMINI_API_KEY")),
        "deepseek": OpenAICompatibleProvider(
            name="DeepSeek",
            api_key=_secret("DEEPSEEK_API_KEY"),
            base_url="https://api.deepseek.com/v1",
            models=["deepseek-chat"],
        ),
        "ollama": OpenAICompatibleProvider(
            name="Ollama",
            api_key="",
            base_url=_secret("OLLAMA_BASE_URL") or "http://127.0.0.1:11434/v1",
            models=["qwen2.5:7b"],
            timeout=8.0,
            requires_api_key=False,
        ),
    }

    preferred = (config.llm_provider or "groq").strip().lower()
    default_order = ["groq", "openrouter", "cloudflare", "gemini", "deepseek", "ollama"]
    ordered_keys = ([preferred] if preferred in providers_by_key else []) + [
        k for k in default_order if k != preferred
    ]
    return ProviderRouter([providers_by_key[k] for k in ordered_keys])
