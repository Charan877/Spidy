"""
SPIDY Voice — LLM Provider Abstraction & Fallback Chain
Implements clean LLMProvider base class and concrete implementations for:
1. OpenRouter (OpenAI-compatible)
2. Gemini (Google Generative Language REST API)
3. Groq (OpenAI-compatible)
4. Ollama (Local HTTP API @ 127.0.0.1:11434)
5. FallbackChainProvider (Resilient failover: OpenRouter -> Gemini -> Groq -> Ollama)

Securely reuses credentials from environment / parent SPIDY environment without key leakage.
"""

import abc
import asyncio
import json
import os
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Tuple

import httpx
from openai import AsyncOpenAI, OpenAI


@dataclass
class ToolCall:
    name: str
    arguments: Dict[str, Any]
    call_id: str = ""


@dataclass
class LLMResult:
    content: str = ""
    tool_calls: List[ToolCall] = field(default_factory=list)
    raw_response: Any = None
    error: Optional[str] = None
    success: bool = True
    provider_name: str = ""
    fallback_occurred: bool = False
    fallback_reason: Optional[str] = None
    fallback_attempts: List[str] = field(default_factory=list)


def mask_secret(secret: Optional[str]) -> str:
    """Safely mask secret strings for diagnostics and safe logging."""
    if not secret or not str(secret).strip():
        return "NOT CONFIGURED"
    s = str(secret).strip()
    if len(s) <= 8:
        return "***"
    if s.startswith("sk-or-"):
        return f"{s[:4]}...{s[-4:]}"
    return "CONFIGURED"


def load_secret_from_parent_env(var_name: str) -> Optional[str]:
    """Securely read a single variable from the environment or parent SPIDY .env file."""
    # 1. Check process environment first
    if os.environ.get(var_name):
        return os.environ[var_name].strip()

    # 2. Check local and parent .env locations
    search_paths = [
        Path(__file__).resolve().parent / ".env",
        Path(__file__).resolve().parent.parent / ".env",
        Path(__file__).resolve().parent.parent / "SPIDY" / ".env",
        Path("D:/AI_Coding_Agent/.env"),
        Path("D:/AI_Coding_Agent/SPIDY/.env"),
    ]
    for env_path in search_paths:
        if env_path.exists() and env_path.is_file():
            try:
                with open(env_path, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        line_str = line.strip()
                        if line_str.startswith("#") or "=" not in line_str:
                            continue
                        key, val = line_str.split("=", 1)
                        if key.strip() == var_name:
                            val_clean = val.strip().strip('"').strip("'")
                            if val_clean:
                                return val_clean
            except Exception:
                pass

    # 3. Check ~/.dsh/.credentials.yaml
    dsh_cred = Path(os.path.expanduser("~/.dsh/.credentials.yaml"))
    if dsh_cred.exists() and dsh_cred.is_file():
        try:
            with open(dsh_cred, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line_str = line.strip()
                    if line_str.startswith(f"{var_name}:"):
                        parts = line_str.split(":", 1)
                        if len(parts) > 1:
                            val_clean = parts[1].strip().strip('"').strip("'")
                            if val_clean:
                                return val_clean
        except Exception:
            pass

    return None


def normalize_gemini_schema(schema: Any) -> Any:
    """Recursively convert type names to uppercase for Google Generative AI schema compatibility."""
    if not isinstance(schema, dict):
        return schema
    new_schema: Dict[str, Any] = {}
    for k, v in schema.items():
        if k == "type" and isinstance(v, str):
            new_schema[k] = v.upper()
        elif isinstance(v, dict):
            new_schema[k] = normalize_gemini_schema(v)
        elif isinstance(v, list):
            new_schema[k] = [normalize_gemini_schema(item) if isinstance(item, dict) else item for item in v]
        else:
            new_schema[k] = v
    return new_schema


class LLMProvider(abc.ABC):
    """Abstract base class for voice assistant LLM providers."""

    name: str = "BaseProvider"
    ACTION_TAG_REGEX = re.compile(r'\[ACTION:(\w+)\]\s*(.*?)(?=\[ACTION:|$)', re.DOTALL | re.IGNORECASE)
    ANGLE_ACTION_REGEX = re.compile(r'<action:(\w+)>(.*?)</action:\1>', re.DOTALL | re.IGNORECASE)
    ACTION_FN_REGEX = re.compile(r'(?:Action:\s*|Call:\s*|Tool:\s*|Invoke:\s*)([a-zA-Z_]\w*)(?:\s*\((.*?)\))?', re.IGNORECASE)
    JSON_TOOL_REGEX = re.compile(r'```(?:json)?\s*(\{\s*"(?:tool|name|function)"\s*:.*?\})\s*```', re.DOTALL | re.IGNORECASE)
    XML_TOOL_REGEX = re.compile(r'<(?:tool_call|function_call)>\s*(\{.*?\})\s*</(?:tool_call|function_call)>', re.DOTALL | re.IGNORECASE)

    @staticmethod
    def _create_tool_call_from_action(act: str, raw_payload: str) -> Optional[ToolCall]:
        name = act.strip().lower()
        payload = raw_payload.strip()
        args: Dict[str, Any] = {}
        if payload.startswith("{") and payload.endswith("}"):
            try:
                parsed = json.loads(payload)
                if isinstance(parsed, dict):
                    args = parsed
            except Exception:
                pass

        if not args:
            if name in ("search", "search_web"):
                args = {"query": payload}
            elif name in ("chrome", "open_chrome"):
                args = {"url": payload or "https://www.google.com"}
            elif name in ("open", "open_url"):
                args = {"url": payload}
            elif name in ("app", "open_app", "open_application"):
                args = {"app_name": payload}
            elif name in ("read", "read_page", "read_url"):
                args = {"url": payload}
            elif name in ("screen", "capture_screen"):
                args = {}
            elif name in ("news", "get_news"):
                args = {}

        canon_map = {
            "chrome": "open_chrome",
            "search": "search_web",
            "open": "open_url",
            "app": "open_application",
            "open_app": "open_application",
            "read": "read_page",
            "read_url": "read_page",
            "screen": "capture_screen",
            "news": "get_news",
        }
        canonical_name = canon_map.get(name, name)
        return ToolCall(name=canonical_name, arguments=args)

    def _parse_action_tags(self, text: str) -> Tuple[str, List[ToolCall]]:
        if not text:
            return "", []
        calls: List[ToolCall] = []
        clean_text = text

        # 1. Angle bracket action tags: <action:open_chrome>...</action:open_chrome>
        for am in self.ANGLE_ACTION_REGEX.finditer(text):
            tc = self._create_tool_call_from_action(am.group(1), am.group(2))
            if tc:
                calls.append(tc)
                clean_text = clean_text.replace(am.group(0), "").strip()

        # 2. Square bracket action tags: [ACTION:SEARCH] query or [ACTION:CHROME] url
        if not calls:
            matches = list(self.ACTION_TAG_REGEX.finditer(text))
            if matches:
                for m in matches:
                    tc = self._create_tool_call_from_action(m.group(1), m.group(2))
                    if tc:
                        calls.append(tc)
                clean_text = self.ACTION_TAG_REGEX.sub("", text).strip()

        # 3. Action function syntax: Action: search_web(query="...") or Tool: open_chrome
        if not calls:
            for m in self.ACTION_FN_REGEX.finditer(text):
                fn_name = m.group(1).strip()
                raw_args = (m.group(2) or "").strip()
                args_dict = {}
                for kv in re.finditer(r'([a-zA-Z_]\w*)\s*=\s*(?:["\']([^"\']*)["\']|([^,\s\)]+))', raw_args):
                    args_dict[kv.group(1)] = kv.group(2) if kv.group(2) is not None else kv.group(3)
                if not args_dict and raw_args:
                    cleaned_val = raw_args.strip('"\'')
                    tc = self._create_tool_call_from_action(fn_name, cleaned_val)
                    if tc:
                        calls.append(tc)
                else:
                    canon_map = {"chrome": "open_chrome", "search": "search_web", "app": "open_application"}
                    calls.append(ToolCall(name=canon_map.get(fn_name.lower(), fn_name), arguments=args_dict))
                clean_text = clean_text.replace(m.group(0), "").strip()

        # 4. Markdown json blocks: ```json {"name": "search_web", "arguments": {...}} ```
        if not calls:
            for jm in self.JSON_TOOL_REGEX.finditer(text):
                try:
                    data = json.loads(jm.group(1))
                    t_name = data.get("name") or data.get("tool") or data.get("function")
                    t_args = data.get("arguments") or data.get("parameters") or {}
                    if t_name:
                        canon_map = {"chrome": "open_chrome", "search": "search_web", "app": "open_application"}
                        calls.append(ToolCall(name=canon_map.get(t_name.lower(), t_name), arguments=t_args))
                        clean_text = clean_text.replace(jm.group(0), "").strip()
                except Exception:
                    pass

        # 5. XML style: <tool_call>{"name": ...}</tool_call> or <function_call>...
        if not calls:
            for xm in self.XML_TOOL_REGEX.finditer(text):
                try:
                    data = json.loads(xm.group(1))
                    t_name = data.get("name") or data.get("tool") or data.get("function")
                    t_args = data.get("arguments") or data.get("parameters") or {}
                    if t_name:
                        canon_map = {"chrome": "open_chrome", "search": "search_web", "app": "open_application"}
                        calls.append(ToolCall(name=canon_map.get(t_name.lower(), t_name), arguments=t_args))
                        clean_text = clean_text.replace(xm.group(0), "").strip()
                except Exception:
                    pass

        # 6. Raw JSON tool call object: {"name": "...", "arguments": ...}
        if not calls:
            for raw_jm in re.finditer(r'(\{\s*"(?:tool|name|function)"\s*:\s*"([a-zA-Z_]\w*)"[^\}]*\})', text):
                try:
                    data = json.loads(raw_jm.group(1))
                    t_name = data.get("name") or data.get("tool") or data.get("function")
                    t_args = data.get("arguments") or data.get("parameters") or {}
                    if t_name:
                        canon_map = {"chrome": "open_chrome", "search": "search_web", "app": "open_application"}
                        calls.append(ToolCall(name=canon_map.get(t_name.lower(), t_name), arguments=t_args))
                        clean_text = clean_text.replace(raw_jm.group(1), "").strip()
                except Exception:
                    pass

        return clean_text, calls

    @abc.abstractmethod
    def is_configured(self) -> bool:
        """Check if provider has necessary credentials/configuration."""
        pass

    @abc.abstractmethod
    def get_diagnostics(self) -> Dict[str, str]:
        """Return safe diagnostic information without leaking secrets."""
        pass

    @abc.abstractmethod
    async def generate(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_tokens: int = 400,
        temperature: float = 0.3,
    ) -> LLMResult:
        """Generate response and optional tool calls."""
        pass

    async def generate_with_image(
        self,
        prompt: str,
        image_b64: str,
        mime_type: str = "image/jpeg",
        system_prompt: Optional[str] = None,
        max_tokens: int = 300,
        temperature: float = 0.2,
    ) -> LLMResult:
        """Generate a response from both text and a base64-encoded image."""
        return LLMResult(
            content="",
            error=f"{self.name} does not support multimodal image input.",
            success=False,
            provider_name=self.name,
        )

    async def generate_stream(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_tokens: int = 400,
        temperature: float = 0.3,
        on_first_token: Optional[Callable[[float], None]] = None,
    ):
        """Asynchronously stream generation tokens or fall back to non-streaming."""
        res = await self.generate(
            messages=messages,
            system_prompt=system_prompt,
            tools=tools,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        if on_first_token:
            on_first_token(0.0)
        if res.content:
            yield res.content, res
        else:
            yield "", res


class OpenRouterProvider(LLMProvider):
    """OpenRouter provider implementation utilizing OpenAI client library."""

    name: str = "OpenRouter"
    DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
    DEFAULT_MODELS = [
        "meta-llama/llama-3.3-70b-instruct:free",
        "google/gemini-2.0-flash-exp:free",
        "mistralai/mistral-small-24b-instruct-2501:free",
        "openrouter/free",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
    ]
    ACTION_TAG_REGEX = LLMProvider.ACTION_TAG_REGEX

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
    ):
        cfg = config or {}
        self.key_source = "not_found"

        resolved_key = (
            api_key
            or (cfg.get("openrouter_api_key") or "").strip()
            or (os.environ.get("OPENROUTER_API_KEY") or "").strip()
        )
        if resolved_key and not resolved_key.startswith("YOUR_"):
            self._api_key = resolved_key
            self.key_source = "local_config" if (cfg.get("openrouter_api_key") or api_key) else "process_env"
        else:
            parent_key = load_secret_from_parent_env("OPENROUTER_API_KEY")
            if parent_key and not parent_key.startswith("YOUR_"):
                self._api_key = parent_key
                self.key_source = "parent_env"
            else:
                self._api_key = ""
                self.key_source = "not_found"

        self.base_url = (
            base_url
            or cfg.get("openrouter_base_url")
            or os.environ.get("OPENROUTER_BASE_URL")
            or self.DEFAULT_BASE_URL
        )
        self.model = (
            model
            or cfg.get("openrouter_model")
            or os.environ.get("OPENROUTER_MODEL")
            or self.DEFAULT_MODELS[0]
        )
        self._async_client: Optional[Any] = None

    def _get_async_client(self) -> Any:
        if getattr(self, "_client", None) is not None:
            return self._client
        if self._async_client is None:
            self._async_client = AsyncOpenAI(
                api_key=self._api_key,
                base_url=self.base_url,
                timeout=20.0,
                max_retries=1,
            )
        return self._async_client

    def is_configured(self) -> bool:
        return bool(self._api_key and not self._api_key.startswith("YOUR_"))

    def get_diagnostics(self) -> Dict[str, str]:
        return {
            "provider": self.name,
            "base_url": self.base_url,
            "model": self.model,
            "key_source": self.key_source,
            "api_key_status": "CONFIGURED" if self.is_configured() else "NOT CONFIGURED",
            "api_key_preview": mask_secret(self._api_key),
        }

    async def generate(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_tokens: int = 400,
        temperature: float = 0.3,
    ) -> LLMResult:
        if not self.is_configured():
            return LLMResult(
                content="OpenRouter API key is not configured.",
                error="OpenRouter API key is not configured.",
                success=False,
                provider_name=self.name,
            )

        formatted_messages = []
        if system_prompt:
            formatted_messages.append({"role": "system", "content": system_prompt})
        formatted_messages.extend(messages)

        client = self._get_async_client()
        kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": formatted_messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        try:
            res_or_coro = client.chat.completions.create(**kwargs)
            response = await res_or_coro if asyncio.iscoroutine(res_or_coro) else res_or_coro
        except Exception as primary_err:
            err_str = str(primary_err)
            if "free-models-per-day" in err_str:
                return LLMResult(
                    content="",
                    error=f"OpenRouter rate limited / error: {err_str}",
                    success=False,
                    provider_name=self.name,
                )
            if any(k in err_str.lower() for k in ("429", "rate", "not found", "400", "provider returned error")):
                fallback_model = (
                    "openrouter/free"
                    if self.model != "openrouter/free"
                    else "nvidia/nemotron-3-ultra-550b-a55b:free"
                )
                try:
                    kwargs["model"] = fallback_model
                    res_or_coro = client.chat.completions.create(**kwargs)
                    response = await res_or_coro if asyncio.iscoroutine(res_or_coro) else res_or_coro
                except Exception as fallback_err:
                    return LLMResult(
                        content="",
                        error=f"OpenRouter rate limited / error: {fallback_err}",
                        success=False,
                        provider_name=self.name,
                    )
            else:
                return LLMResult(
                    content="",
                    error=f"OpenRouter error: {err_str}",
                    success=False,
                    provider_name=self.name,
                )

        choice = response.choices[0] if response.choices else None
        if not choice:
            return LLMResult(content="", error="No completion choices returned", success=False, provider_name=self.name)

        raw_msg = choice.message
        content = raw_msg.content or ""
        if not content and hasattr(raw_msg, "reasoning") and raw_msg.reasoning:
            content = raw_msg.reasoning.strip()

        parsed_tool_calls: List[ToolCall] = []
        if getattr(raw_msg, "tool_calls", None):
            for tc in raw_msg.tool_calls:
                fn_name = tc.function.name
                fn_args = {}
                try:
                    fn_args = json.loads(tc.function.arguments) if tc.function.arguments else {}
                except Exception:
                    pass
                parsed_tool_calls.append(ToolCall(name=fn_name, arguments=fn_args, call_id=tc.id or ""))

        # If model did not emit structured tool calls, check for embedded tool calls
        if len(parsed_tool_calls) == 0 and content:
            clean_content, embedded_calls = self._parse_action_tags(content)
            if embedded_calls:
                parsed_tool_calls.extend(embedded_calls)
                content = clean_content

        return LLMResult(
            content=content,
            tool_calls=parsed_tool_calls,
            raw_response=response,
            success=True,
            provider_name=self.name,
        )

    async def generate_with_image(
        self,
        prompt: str,
        image_b64: str,
        mime_type: str = "image/jpeg",
        system_prompt: Optional[str] = None,
        max_tokens: int = 300,
        temperature: float = 0.2,
    ) -> LLMResult:
        if not self.is_configured():
            return LLMResult(
                content="OpenRouter API key is not configured.",
                error="OpenRouter API key is not configured.",
                success=False,
                provider_name=self.name,
            )
        if not image_b64:
            return await self.generate(
                messages=[{"role": "user", "content": prompt}],
                system_prompt=system_prompt,
                tools=None,
                max_tokens=max_tokens,
                temperature=temperature,
            )
        formatted_messages: List[Dict[str, Any]] = []
        if system_prompt:
            formatted_messages.append({"role": "system", "content": system_prompt})
        formatted_messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{image_b64}"}},
                ],
            }
        )
        client = self._get_async_client()
        try:
            res_or_coro = client.chat.completions.create(
                model=self.model,
                messages=formatted_messages,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            response = await res_or_coro if asyncio.iscoroutine(res_or_coro) else res_or_coro
        except Exception as exc:
            return LLMResult(
                content="",
                error=f"OpenRouter vision error: {exc}",
                success=False,
                provider_name=self.name,
            )
        choice = response.choices[0] if getattr(response, "choices", None) else None
        if not choice:
            return LLMResult(content="", error="No completion choices returned", success=False, provider_name=self.name)
        text = (choice.message.content or "").strip()
        return LLMResult(content=text, raw_response=response, success=bool(text), provider_name=self.name)


class GeminiProvider(LLMProvider):
    """Google Gemini provider utilizing the official Google Generative Language REST API."""

    name: str = "Gemini"
    DEFAULT_MODELS = [
        "gemini-2.5-flash",
        "gemini-flash-latest",
        "gemini-pro-latest",
    ]

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
    ):
        cfg = config or {}
        self.key_source = "not_found"

        resolved_key = (
            api_key
            or (cfg.get("gemini_api_key") or "").strip()
            or (os.environ.get("GEMINI_API_KEY") or "").strip()
        )
        if resolved_key and not resolved_key.startswith("YOUR_"):
            self._api_key = resolved_key
            self.key_source = "local_config" if (cfg.get("gemini_api_key") or api_key) else "process_env"
        else:
            parent_key = load_secret_from_parent_env("GEMINI_API_KEY")
            if parent_key and not parent_key.startswith("YOUR_"):
                self._api_key = parent_key
                self.key_source = "parent_env"
            else:
                self._api_key = ""
                self.key_source = "not_found"

        self.model = (
            model
            or cfg.get("gemini_model")
            or os.environ.get("GEMINI_MODEL")
            or self.DEFAULT_MODELS[0]
        )

    def is_configured(self) -> bool:
        return bool(self._api_key and not self._api_key.startswith("YOUR_"))

    def get_diagnostics(self) -> Dict[str, str]:
        return {
            "provider": self.name,
            "model": self.model,
            "key_source": self.key_source,
            "api_key_status": "CONFIGURED" if self.is_configured() else "NOT CONFIGURED",
            "api_key_preview": mask_secret(self._api_key),
        }

    async def generate(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_tokens: int = 400,
        temperature: float = 0.3,
    ) -> LLMResult:
        if not self.is_configured():
            return LLMResult(
                content="Gemini API key is not configured.",
                error="Gemini API key is not configured.",
                success=False,
                provider_name=self.name,
            )

        # Build Google Generative Language API payload
        contents: List[Dict[str, Any]] = []
        for m in messages:
            role = "model" if m.get("role") in ("assistant", "model") else "user"
            text_val = m.get("content", "").strip()
            if text_val:
                contents.append({"role": role, "parts": [{"text": text_val}]})

        if not contents:
            contents = [{"role": "user", "parts": [{"text": "Hello"}]}]

        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "maxOutputTokens": max_tokens,
                "temperature": temperature,
            },
        }

        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

        if tools:
            declarations = []
            for t in tools:
                fn = t.get("function", t)
                params = fn.get("parameters", {"type": "object", "properties": {}})
                normalized_params = normalize_gemini_schema(params)
                declarations.append({
                    "name": fn["name"],
                    "description": fn.get("description", ""),
                    "parameters": normalized_params,
                })
            payload["tools"] = [{"function_declarations": declarations}]
            payload["tool_config"] = {"function_calling_config": {"mode": "AUTO"}}

        # Try primary model then fallback models
        models_to_try = [self.model] + [m for m in self.DEFAULT_MODELS if m != self.model]
        last_error = ""

        async with httpx.AsyncClient(timeout=12.0) as client:
            for mod in models_to_try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent?key={self._api_key}"
                try:
                    resp = await client.post(url, json=payload)
                    if resp.status_code == 200:
                        data = resp.json()
                        candidates = data.get("candidates", [])
                        if not candidates:
                            return LLMResult(content="", error="No candidates returned", success=False, provider_name=self.name)

                        first_cand = candidates[0]
                        parts = first_cand.get("content", {}).get("parts", [])
                        content_texts = []
                        tool_calls: List[ToolCall] = []

                        for p in parts:
                            if "text" in p and p["text"]:
                                content_texts.append(p["text"])
                            if "functionCall" in p:
                                fn = p["functionCall"]
                                tool_calls.append(ToolCall(
                                    name=fn.get("name", ""),
                                    arguments=fn.get("args", {}),
                                    call_id=fn.get("id", ""),
                                ))

                        full_text = " ".join(content_texts).strip()

                        # If no structured tool calls, check for embedded tool calls
                        if len(tool_calls) == 0 and full_text:
                            clean_text, embedded_calls = self._parse_action_tags(full_text)
                            if embedded_calls:
                                tool_calls.extend(embedded_calls)
                                full_text = clean_text

                        return LLMResult(
                            content=full_text,
                            tool_calls=tool_calls,
                            raw_response=data,
                            success=True,
                            provider_name=self.name,
                        )
                    else:
                        last_error = f"Gemini HTTP {resp.status_code}: {resp.text[:180]}"
                except Exception as e:
                    last_error = f"Gemini connection error: {e}"

        return LLMResult(content="", error=last_error, success=False, provider_name=self.name)

    async def generate_with_image(
        self,
        prompt: str,
        image_b64: str,
        mime_type: str = "image/jpeg",
        system_prompt: Optional[str] = None,
        max_tokens: int = 300,
        temperature: float = 0.2,
    ) -> LLMResult:
        if not self.is_configured():
            return LLMResult(
                content="Gemini API key is not configured.",
                error="Gemini API key is not configured.",
                success=False,
                provider_name=self.name,
            )
        parts: List[Dict[str, Any]] = [{"text": prompt}]
        if image_b64:
            parts.append({"inline_data": {"mime_type": mime_type, "data": image_b64}})
        payload: Dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

        models_to_try = [self.model] + [m for m in self.DEFAULT_MODELS if m != self.model]
        last_error = ""
        async with httpx.AsyncClient(timeout=12.0) as client:
            for mod in models_to_try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent?key={self._api_key}"
                try:
                    resp = await client.post(url, json=payload)
                    if resp.status_code == 200:
                        data = resp.json()
                        candidates = data.get("candidates", [])
                        if not candidates:
                            last_error = "No candidates returned"
                            continue
                        cand_parts = candidates[0].get("content", {}).get("parts", [])
                        full_text = " ".join(p["text"] for p in cand_parts if p.get("text")).strip()
                        return LLMResult(content=full_text, raw_response=data, success=bool(full_text), provider_name=self.name)
                    last_error = f"Gemini HTTP {resp.status_code}: {resp.text[:180]}"
                except Exception as exc:
                    last_error = f"Gemini vision connection error: {exc}"
        return LLMResult(content="", error=last_error, success=False, provider_name=self.name)


class GroqProvider(LLMProvider):
    """Groq Cloud provider utilizing the OpenAI-compatible REST API."""

    name: str = "Groq"
    DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
    DEFAULT_MODELS = [
        "qwen/qwen3.8-27b",
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
    ]

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
    ):
        cfg = config or {}
        self.key_source = "not_found"
        self._model_cooldowns: Dict[str, float] = {}

        resolved_key = (
            api_key
            or (cfg.get("groq_api_key") or "").strip()
            or (os.environ.get("GROQ_API_KEY") or "").strip()
        )
        if resolved_key and not resolved_key.startswith("YOUR_"):
            self._api_key = resolved_key
            self.key_source = "local_config" if (cfg.get("groq_api_key") or api_key) else "process_env"
        else:
            parent_key = load_secret_from_parent_env("GROQ_API_KEY")
            if parent_key and not parent_key.startswith("YOUR_"):
                self._api_key = parent_key
                self.key_source = "parent_env"
            else:
                self._api_key = ""
                self.key_source = "not_found"

        self.base_url = (
            base_url
            or cfg.get("groq_base_url")
            or os.environ.get("GROQ_BASE_URL")
            or self.DEFAULT_BASE_URL
        )
        self.model = (
            model
            or cfg.get("groq_model")
            or os.environ.get("GROQ_MODEL")
            or self.DEFAULT_MODELS[0]
        )
        self._async_client: Optional[Any] = None

    def _get_async_client(self) -> Any:
        if self._async_client is None:
            self._async_client = AsyncOpenAI(
                api_key=self._api_key,
                base_url=self.base_url,
                timeout=18.0,
                max_retries=1,
            )
        return self._async_client

    def is_configured(self) -> bool:
        return bool(self._api_key and not self._api_key.startswith("YOUR_"))

    def get_diagnostics(self) -> Dict[str, str]:
        return {
            "provider": self.name,
            "base_url": self.base_url,
            "model": self.model,
            "key_source": self.key_source,
            "api_key_status": "CONFIGURED" if self.is_configured() else "NOT CONFIGURED",
            "api_key_preview": mask_secret(self._api_key),
        }

    async def generate_stream(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_tokens: int = 400,
        temperature: float = 0.3,
        on_first_token: Optional[Callable[[float], None]] = None,
    ):
        """Stream response tokens asynchronously with TTFT measurement for lowest conversational latency."""
        if not self.is_configured():
            yield "", LLMResult(content="Groq API key is not configured.", error="Groq API key is not configured.", success=False, provider_name=self.name)
            return

        # If tools are requested, use standard non-streaming generation to reliably accumulate arguments
        if tools:
            res = await self.generate(messages=messages, system_prompt=system_prompt, tools=tools, max_tokens=max_tokens, temperature=temperature)
            if on_first_token:
                on_first_token(0.0)
            yield res.content, res
            return

        formatted_messages = []
        if system_prompt:
            formatted_messages.append({"role": "system", "content": system_prompt})
        formatted_messages.extend(messages)

        client = self._get_async_client()
        models_to_try = [self.model] + [m for m in self.DEFAULT_MODELS if m != self.model]

        for mod in models_to_try:
            now = time.time()
            if now < self._model_cooldowns.get(mod, 0.0):
                continue
            t0 = time.perf_counter()
            first_token_seen = False
            token_chunks = []
            try:
                res = client.chat.completions.create(
                    model=mod,
                    messages=formatted_messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    stream=True,
                )
                stream = await res if asyncio.iscoroutine(res) else res
                async for chunk in stream:
                    delta = chunk.choices[0].delta if chunk.choices else None
                    token = getattr(delta, "content", None) or ""
                    if token:
                        if not first_token_seen:
                            first_token_seen = True
                            ttft_ms = (time.perf_counter() - t0) * 1000.0
                            if on_first_token:
                                on_first_token(ttft_ms)
                        token_chunks.append(token)
                        yield token, None

                full_text = "".join(token_chunks)
                yield "", LLMResult(content=full_text, tool_calls=[], success=True, provider_name=self.name)
                return
            except Exception as stream_err:
                err_str = str(stream_err)
                print(f"  [spidy:groq] Streaming model '{mod}' notice ({err_str[:80]}), trying next model...", flush=True)
                if "429" in err_str or "rate limit" in err_str.lower():
                    self._model_cooldowns[mod] = time.time() + 60.0
                continue

        # Fallback to non-streaming generate if streaming fails
        res = await self.generate(messages=messages, system_prompt=system_prompt, tools=tools, max_tokens=max_tokens, temperature=temperature)
        yield res.content, res

    async def generate(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_tokens: int = 400,
        temperature: float = 0.3,
    ) -> LLMResult:
        if not self.is_configured():
            return LLMResult(
                content="Groq API key is not configured.",
                error="Groq API key is not configured.",
                success=False,
                provider_name=self.name,
            )

        formatted_messages = []
        if system_prompt:
            formatted_messages.append({"role": "system", "content": system_prompt})
        formatted_messages.extend(messages)

        client = self._get_async_client()
        models_to_try = [self.model] + [m for m in self.DEFAULT_MODELS if m != self.model]
        last_error = ""

        for mod in models_to_try:
            now = time.time()
            if now < self._model_cooldowns.get(mod, 0.0):
                rem_s = int(self._model_cooldowns[mod] - now)
                print(f"  [spidy:groq] Skipping model '{mod}' ({rem_s}s cooldown remaining).", flush=True)
                continue

            print(f"  [spidy:groq] Attempting model: {mod}", flush=True)
            kwargs: Dict[str, Any] = {
                "model": mod,
                "messages": formatted_messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
            if tools:
                kwargs["tools"] = tools
                kwargs["tool_choice"] = "auto"

            try:
                response = await client.chat.completions.create(**kwargs)
                choice = response.choices[0] if response.choices else None
                if not choice:
                    continue

                raw_msg = choice.message
                content = raw_msg.content or ""
                parsed_tool_calls: List[ToolCall] = []

                if getattr(raw_msg, "tool_calls", None):
                    for tc in raw_msg.tool_calls:
                        fn_name = tc.function.name
                        fn_args = {}
                        try:
                            fn_args = json.loads(tc.function.arguments) if tc.function.arguments else {}
                        except Exception:
                            pass
                        parsed_tool_calls.append(ToolCall(name=fn_name, arguments=fn_args, call_id=tc.id or ""))

                # If no structured tool calls emitted, parse any embedded tool calls from content
                if len(parsed_tool_calls) == 0 and content:
                    clean_content, embedded_calls = self._parse_action_tags(content)
                    if embedded_calls:
                        parsed_tool_calls.extend(embedded_calls)
                        content = clean_content

                return LLMResult(
                    content=content,
                    tool_calls=parsed_tool_calls,
                    raw_response=response,
                    success=True,
                    provider_name=self.name,
                )
            except Exception as e:
                err_str = str(e)
                print(f"  [spidy:groq] Model '{mod}' encountered exception: {err_str[:120]}", flush=True)
                is_rate_limit = "429" in err_str or "rate limit" in err_str.lower()
                is_payload_too_large = "413" in err_str or "payload too large" in err_str.lower() or "request exceeds tpm" in err_str.lower() or "too large" in err_str.lower()
                if is_payload_too_large:
                    last_error = f"Groq HTTP 413 (Payload too large / exceeds TPM): {err_str[:160]}"
                    print(f"  [spidy:groq] Payload exceeds limit ({err_str[:120]}). Aborting model retry loop.", flush=True)
                    break

                m = re.search(r"try again in (\d+(?:\.\d+)?)\s*(ms|s|m|min)?", err_str, re.IGNORECASE)
                wait_sec = None
                if m:
                    val = float(m.group(1))
                    unit = (m.group(2) or "s").lower()
                    if unit == "ms":
                        wait_sec = val / 1000.0
                    elif unit in ("m", "min"):
                        wait_sec = val * 60.0
                    else:
                        wait_sec = val

                if is_rate_limit:
                    cd_dur = max(wait_sec or 60.0, 60.0)
                    self._model_cooldowns[mod] = time.time() + cd_dur
                    print(f"  [spidy:groq] Model '{mod}' rate-limited. Setting {int(cd_dur)}s cooldown.", flush=True)

                # Only back off if wait is negligible (<= 1.5s) to prevent conversational latency stalls
                if wait_sec is not None and wait_sec <= 1.5:
                    sleep_dur = max(wait_sec + 0.1, 0.2)
                    print(f"  [spidy:groq] Micro-backoff of {sleep_dur:.2f}s before single retry...", flush=True)
                    await asyncio.sleep(sleep_dur)
                    try:
                        response = await client.chat.completions.create(**kwargs)
                        choice = response.choices[0] if response.choices else None
                        if choice:
                            raw_msg = choice.message
                            content = raw_msg.content or ""
                            parsed_tool_calls = []
                            if getattr(raw_msg, "tool_calls", None):
                                for tc in raw_msg.tool_calls:
                                    fn_args = {}
                                    try:
                                        fn_args = json.loads(tc.function.arguments) if tc.function.arguments else {}
                                    except Exception:
                                        pass
                                    parsed_tool_calls.append(ToolCall(name=tc.function.name, arguments=fn_args, call_id=tc.id or ""))
                            if len(parsed_tool_calls) == 0 and content:
                                clean_content, embedded_calls = self._parse_action_tags(content)
                                if embedded_calls:
                                    parsed_tool_calls.extend(embedded_calls)
                                    content = clean_content
                            return LLMResult(
                                content=content,
                                tool_calls=parsed_tool_calls,
                                raw_response=response,
                                success=True,
                                provider_name=self.name,
                            )
                    except Exception as retry_err:
                        last_error = f"Groq ({mod}) retry error: {retry_err}"
                        continue
                else:
                    last_error = f"Groq ({mod}) error: {e}"
                    # Move to next model immediately without stalling!
                    continue

        return LLMResult(content="", error=last_error, success=False, provider_name=self.name)

    async def generate_with_image(
        self,
        prompt: str,
        image_b64: str,
        mime_type: str = "image/jpeg",
        system_prompt: Optional[str] = None,
        max_tokens: int = 300,
        temperature: float = 0.2,
    ) -> LLMResult:
        if not self.is_configured():
            return LLMResult(
                content="Gemini API key is not configured.",
                error="Gemini API key is not configured.",
                success=False,
                provider_name=self.name,
            )
        parts: List[Dict[str, Any]] = [{"text": prompt}]
        if image_b64:
            parts.append({"inline_data": {"mime_type": mime_type, "data": image_b64}})
        payload: Dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

        models_to_try = [self.model] + [m for m in self.DEFAULT_MODELS if m != self.model]
        last_error = ""
        async with httpx.AsyncClient(timeout=12.0) as client:
            for mod in models_to_try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent?key={self._api_key}"
                try:
                    resp = await client.post(url, json=payload)
                    if resp.status_code == 200:
                        data = resp.json()
                        candidates = data.get("candidates", [])
                        if not candidates:
                            last_error = "No candidates returned"
                            continue
                        cand_parts = candidates[0].get("content", {}).get("parts", [])
                        full_text = " ".join(p["text"] for p in cand_parts if p.get("text")).strip()
                        return LLMResult(content=full_text, raw_response=data, success=bool(full_text), provider_name=self.name)
                    last_error = f"Gemini HTTP {resp.status_code}: {resp.text[:180]}"
                except Exception as exc:
                    last_error = f"Gemini vision connection error: {exc}"
        return LLMResult(content="", error=last_error, success=False, provider_name=self.name)


class OllamaProvider(LLMProvider):
    """Local Ollama provider communicating with the local Ollama daemon (no API key required)."""

    name: str = "Ollama"
    DEFAULT_BASE_URL = "http://127.0.0.1:11434"
    DEFAULT_MODEL = "qwen2.5:7b"

    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
    ):
        cfg = config or {}
        self.base_url = (
            base_url
            or cfg.get("ollama_base_url")
            or os.environ.get("OLLAMA_BASE_URL")
            or load_secret_from_parent_env("OLLAMA_BASE_URL")
            or self.DEFAULT_BASE_URL
        ).rstrip("/")

        configured_model = (
            model
            or cfg.get("ollama_model")
            or os.environ.get("OLLAMA_MODEL")
            or load_secret_from_parent_env("OLLAMA_MODEL")
        )
        self.model = configured_model or self.DEFAULT_MODEL
        self._detected_models: List[str] = []

    def is_configured(self) -> bool:
        # Ollama is local, requires no API key, only an accessible base_url
        return bool(self.base_url)

    def is_available(self) -> bool:
        """Synchronously probe whether the local Ollama daemon is reachable and has models."""
        try:
            r = httpx.get(f"{self.base_url}/api/tags", timeout=2.0)
            if r.status_code == 200:
                self._detected_models = [m.get("name", "") for m in r.json().get("models", [])]
                if self.model not in self._detected_models and self._detected_models:
                    # Prefer qwen2.5:7b if present, otherwise first available
                    if "qwen2.5:7b" in self._detected_models:
                        self.model = "qwen2.5:7b"
                    else:
                        self.model = self._detected_models[0]
                return True
        except Exception:
            pass
        return False

    def get_diagnostics(self) -> Dict[str, str]:
        available = self.is_available()
        return {
            "provider": self.name,
            "base_url": self.base_url,
            "model": self.model,
            "status": "AVAILABLE" if available else "UNAVAILABLE (daemon not running)",
            "installed_models": ", ".join(self._detected_models[:4]) if self._detected_models else "none",
        }

    async def generate(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_tokens: int = 400,
        temperature: float = 0.3,
    ) -> LLMResult:
        # Build messages payload for Ollama
        formatted_messages = []
        if system_prompt:
            formatted_messages.append({"role": "system", "content": system_prompt})
        formatted_messages.extend(messages)

        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": formatted_messages,
            "stream": False,
            "options": {
                "num_predict": max_tokens,
                "temperature": temperature,
            },
        }

        if tools:
            payload["tools"] = tools

        url = f"{self.base_url}/api/chat"
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    msg = data.get("message", {})
                    content = msg.get("content", "")
                    parsed_tool_calls: List[ToolCall] = []

                    raw_tools = msg.get("tool_calls", [])
                    for t in raw_tools:
                        fn = t.get("function", {})
                        fn_name = fn.get("name", "")
                        fn_args = fn.get("arguments", {})
                        if isinstance(fn_args, str):
                            try:
                                fn_args = json.loads(fn_args)
                            except Exception:
                                fn_args = {}
                        parsed_tool_calls.append(ToolCall(name=fn_name, arguments=fn_args, call_id=t.get("id", "")))

                    clean_content = content.strip()
                    if len(parsed_tool_calls) == 0 and clean_content:
                        clean_c, embedded_calls = self._parse_action_tags(clean_content)
                        if embedded_calls:
                            parsed_tool_calls.extend(embedded_calls)
                            clean_content = clean_c

                    return LLMResult(
                        content=clean_content,
                        tool_calls=parsed_tool_calls,
                        raw_response=data,
                        success=True,
                        provider_name=self.name,
                    )
                else:
                    return LLMResult(
                        content="",
                        error=f"Ollama HTTP {resp.status_code}: {resp.text[:180]}",
                        success=False,
                        provider_name=self.name,
                    )
        except Exception as e:
            return LLMResult(
                content="",
                error=f"Ollama connection error @ {self.base_url}: {e}",
                success=False,
                provider_name=self.name,
            )


class DeepSeekProvider(LLMProvider):
    """
    Official DeepSeek API provider implementation (api.deepseek.com).
    Supports deepseek-chat (V3) and deepseek-reasoner (R1) models.
    Seamlessly reports 402 Insufficient Balance to FallbackChainProvider.
    """

    name: str = "DeepSeek"
    DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
    DEFAULT_MODELS = [
        "deepseek-chat",
        "deepseek-reasoner",
        "deepseek-flash",
    ]
    ACTION_TAG_REGEX = LLMProvider.ACTION_TAG_REGEX

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
    ):
        cfg = config or {}
        self.key_source = "not_found"

        resolved_key = (
            api_key
            or (cfg.get("deepseek_api_key") or "").strip()
            or (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
        )
        if resolved_key and not resolved_key.startswith("YOUR_"):
            self._api_key = resolved_key
            self.key_source = "local_config" if (cfg.get("deepseek_api_key") or api_key) else "process_env"
        else:
            parent_key = load_secret_from_parent_env("DEEPSEEK_API_KEY")
            if parent_key and not parent_key.startswith("YOUR_"):
                self._api_key = parent_key
                self.key_source = "parent_env"
            else:
                self._api_key = ""
                self.key_source = "not_found"

        self.base_url = (
            base_url
            or cfg.get("deepseek_base_url")
            or os.environ.get("DEEPSEEK_BASE_URL")
            or self.DEFAULT_BASE_URL
        )
        self.model = (
            model
            or cfg.get("deepseek_model")
            or os.environ.get("DEEPSEEK_MODEL")
            or self.DEFAULT_MODELS[0]
        )
        self._async_client: Optional[Any] = None

    def _get_async_client(self) -> Any:
        if self._async_client is None:
            self._async_client = AsyncOpenAI(
                api_key=self._api_key,
                base_url=self.base_url,
                timeout=25.0,
                max_retries=1,
            )
        return self._async_client

    def is_configured(self) -> bool:
        return bool(self._api_key and not self._api_key.startswith("YOUR_"))

    def get_diagnostics(self) -> Dict[str, str]:
        return {
            "provider": self.name,
            "base_url": self.base_url,
            "model": self.model,
            "key_source": self.key_source,
            "api_key_status": "CONFIGURED" if self.is_configured() else "NOT CONFIGURED",
            "api_key_preview": mask_secret(self._api_key),
        }

    async def generate_stream(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_tokens: int = 2048,
        temperature: float = 0.3,
        on_first_token: Optional[Callable[[float], None]] = None,
    ):
        """Stream response tokens asynchronously with TTFT measurement."""
        if not self.is_configured():
            yield "", LLMResult(content="DeepSeek API key is not configured.", error="DeepSeek API key is not configured.", success=False, provider_name=self.name)
            return

        if tools:
            res = await self.generate(messages, system_prompt=system_prompt, tools=tools, max_tokens=max_tokens, temperature=temperature)
            yield res.content, res
            return

        client = self._get_async_client()
        full_messages = []
        if system_prompt:
            full_messages.append({"role": "system", "content": system_prompt})
        full_messages.extend(messages)

        start_time = time.time()
        first_token_recorded = False
        accumulated_text = ""

        try:
            stream = await client.chat.completions.create(
                model=self.model,
                messages=full_messages,
                max_tokens=max_tokens,
                temperature=temperature,
                stream=True,
            )
            async for chunk in stream:
                delta = chunk.choices[0].delta if chunk.choices else None
                text_piece = (delta.content or "") if delta else ""
                if text_piece:
                    if not first_token_recorded:
                        first_token_recorded = True
                        if on_first_token:
                            on_first_token(time.time() - start_time)
                    accumulated_text += text_piece
                    yield text_piece, None

            tool_calls = self._extract_action_tags(accumulated_text)
            clean_content = self._strip_action_tags(accumulated_text)
            yield "", LLMResult(
                content=clean_content,
                tool_calls=tool_calls,
                success=True,
                provider_name=self.name,
            )
        except Exception as e:
            err_str = str(e)
            yield "", LLMResult(
                content="",
                error=f"DeepSeek streaming error: {err_str}",
                success=False,
                provider_name=self.name,
            )

    async def generate(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_tokens: int = 2048,
        temperature: float = 0.3,
    ) -> LLMResult:
        """Execute a non-streaming chat completion with tool execution support."""
        if not self.is_configured():
            return LLMResult(content="DeepSeek API key is not configured.", error="DeepSeek API key is not configured.", success=False, provider_name=self.name)

        client = self._get_async_client()
        full_messages = []
        if system_prompt:
            full_messages.append({"role": "system", "content": system_prompt})
        full_messages.extend(messages)

        kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": full_messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if tools:
            formatted_tools = []
            for t in tools:
                if "function" in t:
                    formatted_tools.append(t)
                else:
                    formatted_tools.append({
                        "type": "function",
                        "function": {
                            "name": t.get("name", ""),
                            "description": t.get("description", ""),
                            "parameters": t.get("parameters", {}),
                        }
                    })
            if formatted_tools:
                kwargs["tools"] = formatted_tools

        try:
            response = await client.chat.completions.create(**kwargs)
            choice = response.choices[0]
            content = choice.message.content or ""

            native_tools = []
            if getattr(choice.message, "tool_calls", None):
                for tc in choice.message.tool_calls:
                    fn = tc.function
                    try:
                        args = json.loads(fn.arguments) if isinstance(fn.arguments, str) else fn.arguments
                    except Exception:
                        args = {"raw": fn.arguments}
                    native_tools.append(ToolCall(name=fn.name, arguments=args, call_id=tc.id or ""))

            tag_tools = self._extract_action_tags(content)
            clean_content = self._strip_action_tags(content)

            return LLMResult(
                content=clean_content,
                tool_calls=native_tools + tag_tools,
                raw_response=response,
                success=True,
                provider_name=self.name,
            )
        except Exception as e:
            err_str = str(e)
            return LLMResult(
                content="",
                error=f"DeepSeek completion error: {err_str}",
                success=False,
                provider_name=self.name,
            )


class ProviderHealthState(str, Enum):
    AVAILABLE = "AVAILABLE"
    COOLDOWN = "COOLDOWN"
    QUOTA_EXHAUSTED = "QUOTA_EXHAUSTED"
    RATE_LIMITED = "RATE_LIMITED"
    DISABLED = "DISABLED"


class FallbackChainProvider(LLMProvider):
    """
    Resilient provider fallback chain:
    OpenRouter -> Gemini -> Groq -> Ollama

    Automatically fails over to the next provider on quota exhaustion (429),
    auth/tier failure (401/403), model missing (404), or network timeout.
    """

    name: str = "FallbackChain"

    def __init__(self, providers: List[LLMProvider], per_provider_timeout: float = 14.0):
        self.providers = providers
        self.per_provider_timeout = max(0.05, float(per_provider_timeout))
        # Circuit-breaker cooldown trackers: provider_name -> unix timestamp when cooldown expires
        self.cooldowns: Dict[str, float] = {}
        self.cooldown_reasons: Dict[str, str] = {}
        self.health_states: Dict[str, ProviderHealthState] = {}
        for p in self.providers:
            self.health_states[p.name] = ProviderHealthState.AVAILABLE if p.is_configured() else ProviderHealthState.DISABLED

    def get_provider_health(self) -> Dict[str, Dict[str, Any]]:
        """Return authoritative health and cooldown status for all configured providers."""
        now = time.time()
        res = {}
        for p in self.providers:
            name = p.name
            if not p.is_configured():
                res[name] = {"state": ProviderHealthState.DISABLED.value, "detail": "Not configured"}
                continue
            in_cd, rem, reason = self.is_provider_in_cooldown(name)
            if in_cd:
                st = self.health_states.get(name, ProviderHealthState.COOLDOWN).value
                res[name] = {"state": st, "detail": f"Cooldown {int(rem)}s: {reason}", "remaining_sec": int(rem)}
            else:
                res[name] = {"state": ProviderHealthState.AVAILABLE.value, "detail": "Ready"}
        return res

    def is_provider_in_cooldown(self, provider_name: str) -> Tuple[bool, float, str]:
        """Check if a provider is currently under temporary circuit-breaker cooldown."""
        now = time.time()
        expiry = self.cooldowns.get(provider_name, 0.0)
        if now < expiry:
            remaining = expiry - now
            reason = self.cooldown_reasons.get(provider_name, "cooldown active")
            return True, remaining, reason
        # Expired: clean up
        self.cooldowns.pop(provider_name, None)
        self.cooldown_reasons.pop(provider_name, None)
        if self.health_states.get(provider_name) != ProviderHealthState.DISABLED:
            self.health_states[provider_name] = ProviderHealthState.AVAILABLE
        return False, 0.0, ""

    def set_cooldown(self, provider_name: str, duration_seconds: float, reason: str, health_state: Optional[ProviderHealthState] = None):
        """Set a temporary cooldown for a provider."""
        self.cooldowns[provider_name] = time.time() + duration_seconds
        self.cooldown_reasons[provider_name] = reason
        self.health_states[provider_name] = health_state or ProviderHealthState.COOLDOWN
        print(f"  [spidy:circuit_breaker] Provider '{provider_name}' entered {self.health_states[provider_name].value} for {int(duration_seconds)}s: {reason}", flush=True)

    def clear_cooldown(self, provider_name: str):
        """Clear active cooldown for a provider upon successful response."""
        self.cooldowns.pop(provider_name, None)
        self.cooldown_reasons.pop(provider_name, None)
        if self.health_states.get(provider_name) != ProviderHealthState.DISABLED:
            self.health_states[provider_name] = ProviderHealthState.AVAILABLE

    def _calculate_cooldown(self, provider_name: str, error_msg: str) -> Optional[Tuple[float, str]]:
        err_lower = (error_msg or "").lower()

        # 1. Rate Limit / Quota Exhaustion (429)
        if "429" in err_lower or "rate limit" in err_lower or "quota" in err_lower or "exceeded your current quota" in err_lower:
            # Check for Groq retry hint (e.g. 'try again in 18.8s' or 'try again in 197.14ms')
            retry_match = re.search(r"try again in (\d+(?:\.\d+)?)\s*(ms|s|m|min)?", error_msg, re.IGNORECASE)
            if retry_match:
                val = float(retry_match.group(1))
                unit = (retry_match.group(2) or "s").lower()
                sec = val / 1000.0 if unit == "ms" else (val * 60.0 if unit in ("m", "min") else val)
                return min(sec + 2.0, 60.0), f"Rate limit (retry in {int(sec)}s)"

            # Check for reset timestamp (e.g. from OpenRouter 'X-RateLimit-Reset': '1790553600000')
            reset_match = re.search(r"['\"]X-RateLimit-Reset['\"]\s*:\s*['\"]?(\d+)['\"]?", error_msg)
            if reset_match:
                try:
                    val = float(reset_match.group(1))
                    if val > 1e11:
                        val = val / 1000.0
                    now = time.time()
                    diff = val - now
                    if 10 < diff < 86400:
                        # Cap cooldown at 14400s (4h) for daily limits
                        return min(diff, 14400.0), f"Rate limit (reset in {int(diff)}s)"
                except Exception:
                    pass

            # Gemini quota exhaustion
            if "gemini" in provider_name.lower() or "quota" in err_lower or "exceeded your current quota" in err_lower:
                return 1800.0, "Quota exhausted (Gemini 429)"

            # Default cooldown for rate limits / quota exhaustion: 300s (5 minutes)
            return 300.0, "Rate limited / quota exhausted (429)"

        # 2. Service Unavailable / Bad Gateway (503/502)
        if "503" in err_lower or "502" in err_lower or "service unavailable" in err_lower or "temporarily unavailable" in err_lower:
            return 60.0, "Service temporarily unavailable"

        # 3. Connection timeouts
        if "timeout" in err_lower or "connection error" in err_lower or "connecterror" in err_lower:
            return 30.0, "Connection timeout / refused"

        # 4. Insufficient Credits / Balance (402)
        if "402" in err_lower or "insufficient balance" in err_lower or "insufficient credits" in err_lower or "fewer max_tokens" in err_lower:
            return 3600.0, "Insufficient credits / balance (402)"

        return None

    def is_configured(self) -> bool:
        return any(p.is_configured() for p in self.providers)

    def get_diagnostics(self) -> Dict[str, str]:
        chain_order = " -> ".join(p.name for p in self.providers)
        diag = {
            "provider": self.name,
            "chain_order": chain_order,
        }
        for p in self.providers:
            p_diag = p.get_diagnostics()
            for k, v in p_diag.items():
                diag[f"{p.name.lower()}_{k}"] = v
            in_cd, rem, reason = self.is_provider_in_cooldown(p.name)
            diag[f"{p.name.lower()}_cooldown"] = f"ACTIVE ({int(rem)}s remaining: {reason})" if in_cd else "INACTIVE"
        return diag

    async def generate_stream(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_tokens: int = 400,
        temperature: float = 0.3,
        on_first_token: Optional[Callable[[float], None]] = None,
    ):
        """Stream generation tokens through the active available provider in the chain."""
        attempted_errors: List[str] = []

        for p in self.providers:
            if not p.is_configured():
                continue
            in_cd, rem, reason = self.is_provider_in_cooldown(p.name)
            if in_cd:
                continue

            if p.name == "Ollama" and hasattr(p, "is_available") and not p.is_available():
                self.set_cooldown(p.name, 60.0, "Ollama daemon not reachable")
                continue

            # Attempt stream with this provider
            final_res = None
            had_token = False
            try:
                async for token, res in p.generate_stream(
                    messages=messages,
                    system_prompt=system_prompt,
                    tools=tools,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    on_first_token=on_first_token,
                ):
                    if token:
                        had_token = True
                        yield token, None
                    if res is not None:
                        final_res = res

                if final_res and final_res.success:
                    self.clear_cooldown(p.name)
                    final_res.provider_name = p.name
                    yield "", final_res
                    return
                elif had_token and final_res:
                    yield "", final_res
                    return
            except Exception as stream_err:
                err_summary = str(stream_err)
                attempted_errors.append(f"{p.name}: {err_summary}")
                cd = self._calculate_cooldown(p.name, err_summary)
                if cd:
                    self.set_cooldown(p.name, cd[0], cd[1])
                continue

        # If streaming chain was exhausted, fall back to generate
        gen_res = await self.generate(
            messages=messages,
            system_prompt=system_prompt,
            tools=tools,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        if on_first_token:
            on_first_token(0.0)
        yield gen_res.content, gen_res

    async def generate(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_tokens: int = 400,
        temperature: float = 0.3,
    ) -> LLMResult:
        attempted_errors: List[str] = []

        for p in self.providers:
            if not p.is_configured():
                print(f"  [spidy:llm] Skipping {p.name} (not configured).", flush=True)
                continue

            in_cd, rem, reason = self.is_provider_in_cooldown(p.name)
            if in_cd:
                print(f"  [spidy:llm] Skipping {p.name} ({reason}, {int(rem)}s cooldown remaining).", flush=True)
                continue

            # Fast check for local Ollama daemon if not reachable
            if p.name == "Ollama" and hasattr(p, "is_available"):
                if not p.is_available():
                    self.set_cooldown(p.name, 60.0, "Ollama daemon not reachable")
                    print(f"  [spidy:llm] Skipping {p.name} (local daemon not running).", flush=True)
                    continue

            print(f"  [spidy:llm] Attempting provider: {p.name}...", flush=True)
            try:
                res = await asyncio.wait_for(
                    p.generate(
                        messages=messages,
                        system_prompt=system_prompt,
                        tools=tools,
                        max_tokens=max_tokens,
                        temperature=temperature,
                    ),
                    timeout=self.per_provider_timeout,
                )
            except asyncio.TimeoutError:
                err_msg = f"Provider '{p.name}' timed out after {self.per_provider_timeout:.1f}s"
                print(f"  [spidy:llm] {err_msg}. Cascading to fallback...", flush=True)
                self.set_cooldown(p.name, 15.0, err_msg)
                res = LLMResult(
                    content="",
                    tool_calls=[],
                    raw_response=None,
                    error=err_msg,
                    success=False,
                    provider_name=p.name,
                )
            except Exception as exc:
                err_msg = f"Unexpected provider exception: {type(exc).__name__} - {exc}"
                print(f"  [spidy:llm] Provider '{p.name}' raised uncaught exception: {err_msg}. Cascading to fallback...", flush=True)
                res = LLMResult(
                    content="",
                    tool_calls=[],
                    raw_response=None,
                    error=err_msg,
                    success=False,
                    provider_name=p.name,
                )

            if res.success:
                print(f"  [spidy:llm] Provider '{p.name}' SUCCEEDED.", flush=True)
                self.clear_cooldown(p.name)
                res.provider_name = p.name
                res.fallback_occurred = bool(attempted_errors)
                res.fallback_reason = "; ".join(attempted_errors) if attempted_errors else None
                res.fallback_attempts = list(attempted_errors)
                return res
            else:
                err_summary = res.error or "Unknown failure"
                attempted_errors.append(f"{p.name}: {err_summary}")
                print(f"  [spidy:llm] Provider '{p.name}' FAILED: {err_summary}. Proceeding to fallback...", flush=True)

                # Context Budgeting: on 413 / payload too large / context length exceeded, reduce context
                err_low = err_summary.lower()
                if "413" in err_low or "too large" in err_low or "context length" in err_low or "maximum context" in err_low:
                    print(f"  [spidy:llm] 413 Context length exceeded on '{p.name}'. Trimming message context for fallbacks...", flush=True)
                    if len(messages) > 2:
                        sys_msg = [m for m in messages if m.get("role") == "system"][:1]
                        last_msgs = messages[-2:]
                        messages = sys_msg + last_msgs
                    else:
                        messages = [{"role": m["role"], "content": m.get("content", "")[:1500]} for m in messages]

                # Categorize cooldown state
                health_state = ProviderHealthState.COOLDOWN
                if "quota" in err_low or "exceeded your current quota" in err_low:
                    health_state = ProviderHealthState.QUOTA_EXHAUSTED
                elif "429" in err_low or "rate limit" in err_low:
                    health_state = ProviderHealthState.RATE_LIMITED

                cd = self._calculate_cooldown(p.name, err_summary)
                if cd:
                    duration, reason = cd
                    self.set_cooldown(p.name, duration, reason, health_state=health_state)

        all_errs = "; ".join(attempted_errors) if attempted_errors else "no configured providers available"
        concise_reasons = []
        for e in attempted_errors[:5]:
            short_e = e.split("\n", 1)[0][:110]
            concise_reasons.append(short_e)
        detail = "; ".join(concise_reasons) if concise_reasons else "no healthy configured provider"
        return LLMResult(
            content=f"All AI providers in the fallback chain are currently unavailable ({detail}).",
            error=f"Fallback chain exhausted: {all_errs}",
            success=False,
            provider_name="None",
            fallback_occurred=True,
            fallback_reason=all_errs,
            fallback_attempts=list(attempted_errors),
        )

    async def generate_with_image(
        self,
        prompt: str,
        image_b64: str,
        mime_type: str = "image/jpeg",
        system_prompt: Optional[str] = None,
        max_tokens: int = 300,
        temperature: float = 0.2,
    ) -> LLMResult:
        attempted_errors: List[str] = []
        for p in self.providers:
            if not p.is_configured():
                continue
            if type(p).generate_with_image is LLMProvider.generate_with_image:
                continue
            in_cd, _, _ = self.is_provider_in_cooldown(p.name)
            if in_cd:
                continue
            try:
                res = await p.generate_with_image(
                    prompt=prompt,
                    image_b64=image_b64,
                    mime_type=mime_type,
                    system_prompt=system_prompt,
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
            except Exception as exc:
                res = LLMResult(content="", error=str(exc), success=False, provider_name=p.name)
            if res.success:
                self.clear_cooldown(p.name)
                res.provider_name = p.name
                res.fallback_occurred = bool(attempted_errors)
                res.fallback_reason = "; ".join(attempted_errors) if attempted_errors else None
                res.fallback_attempts = list(attempted_errors)
                return res
            attempted_errors.append(f"{p.name}: {res.error or 'vision failed'}")
        all_errs = "; ".join(attempted_errors) if attempted_errors else "No vision-capable provider available."
        return LLMResult(
            content="",
            error=f"Vision fallback exhausted: {all_errs}",
            success=False,
            provider_name="None",
            fallback_occurred=bool(attempted_errors),
            fallback_reason=all_errs,
            fallback_attempts=list(attempted_errors),
        )


def create_fallback_chain(config: Optional[Dict[str, Any]] = None) -> FallbackChainProvider:
    """Factory helper creating the authoritative resilient LLM provider chain."""
    cfg = config or {}
    preferred = (cfg.get("llm_provider") or os.environ.get("LLM_PROVIDER") or "").strip().lower()

    providers_map = {
        "deepseek": DeepSeekProvider(config=config),
        "openrouter": OpenRouterProvider(config=config),
        "gemini": GeminiProvider(config=config),
        "groq": GroqProvider(config=config),
        "ollama": OllamaProvider(config=config),
    }

    if preferred and preferred in providers_map:
        ordered = [providers_map[preferred]]
        for k, p in providers_map.items():
            if k != preferred:
                ordered.append(p)
    else:
        ordered = [
            providers_map["openrouter"],
            providers_map["gemini"],
            providers_map["deepseek"],
            providers_map["groq"],
            providers_map["ollama"],
        ]

    return FallbackChainProvider(providers=ordered)


def get_default_provider(config: Optional[Dict[str, Any]] = None) -> FallbackChainProvider:
    """Factory helper returning the default resilient fallback LLM provider chain."""
    return create_fallback_chain(config=config)

