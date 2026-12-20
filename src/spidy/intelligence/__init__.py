"""SPIDY intelligence subsystem: providers, intent classification, conversation engine."""

from .conversation import ConversationEngine, ConversationTurnResult
from .intent import IntentKind, IntentResult, classify_intent
from .providers import (
    CloudflareWorkersAIProvider,
    GeminiProvider,
    LLMProvider,
    LLMResponse,
    OpenAICompatibleProvider,
    ProviderRouter,
    ToolCallRequest,
    build_default_router,
)

__all__ = [
    "CloudflareWorkersAIProvider",
    "ConversationEngine",
    "ConversationTurnResult",
    "GeminiProvider",
    "IntentKind",
    "IntentResult",
    "LLMProvider",
    "LLMResponse",
    "OpenAICompatibleProvider",
    "ProviderRouter",
    "ToolCallRequest",
    "build_default_router",
    "classify_intent",
]
