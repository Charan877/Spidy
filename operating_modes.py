"""
SPIDY Operating Modes Architecture
==================================
Defines and manages the 7 distinct operating modes of SPIDY:
1. Assistant — Default balanced desktop companion (voice, application control, general assistance).
2. Intelligence — Proactive news, live market insights, environmental intelligence, research synthesis.
3. Market — Dedicated financial & index tracker, instant ticker quotes, market state awareness.
4. Focus — Minimal interruptions, brief answers, silence non-urgent alerts, zero unsolicited talk.
5. Workspace — Desktop workflow automation, active window tracking, file routing, screen context.
6. Cinematic Companion — Expressive character animation, dynamic emotion reactions, richer conversational depth.
7. Quiet — Silent visual companion; TTS suppressed, subtitles / surface transcript only.
"""

from dataclasses import asdict, dataclass
from enum import Enum
import logging
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("spidy.modes")


class OperatingMode(str, Enum):
    ASSISTANT = "ASSISTANT"
    INTELLIGENCE = "INTELLIGENCE"
    MARKET = "MARKET"
    FOCUS = "FOCUS"
    WORKSPACE = "WORKSPACE"
    CINEMATIC = "CINEMATIC"
    QUIET = "QUIET"


@dataclass
class ModeConfig:
    id: str
    display_name: str
    icon: str
    tagline: str
    description: str
    tts_enabled: bool
    tts_verbosity: str  # "normal", "brief", "detailed", "silent"
    avatar_expressiveness: str  # "subtle", "normal", "high"
    proactive_intelligence: bool
    prompt_addon: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


MODE_CONFIGS: Dict[OperatingMode, ModeConfig] = {
    OperatingMode.ASSISTANT: ModeConfig(
        id=OperatingMode.ASSISTANT.value,
        display_name="Assistant",
        icon="⚡",
        tagline="Balanced Desktop Companion",
        description="General assistance, system control, natural voice conversations, and application automation.",
        tts_enabled=True,
        tts_verbosity="normal",
        avatar_expressiveness="normal",
        proactive_intelligence=False,
        prompt_addon="Respond naturally, concisely, and helpfully as SPIDY, an intelligent desktop companion.",
    ),
    OperatingMode.INTELLIGENCE: ModeConfig(
        id=OperatingMode.INTELLIGENCE.value,
        display_name="Intelligence",
        icon="🌐",
        tagline="Continuous Intelligence Hub",
        description="Real-time global news, contextual intelligence insights, current affairs synthesis, and environmental data.",
        tts_enabled=True,
        tts_verbosity="detailed",
        avatar_expressiveness="normal",
        proactive_intelligence=True,
        prompt_addon="Provide authoritative, synthesized intelligence with facts, headlines, and strategic context.",
    ),
    OperatingMode.MARKET: ModeConfig(
        id=OperatingMode.MARKET.value,
        display_name="Market",
        icon="📈",
        tagline="Live Financial & Indices Monitor",
        description="Real-time monitoring of NIFTY, SENSEX, global indices, equities, and market movements.",
        tts_enabled=True,
        tts_verbosity="brief",
        avatar_expressiveness="subtle",
        proactive_intelligence=True,
        prompt_addon="Focus on financial market precision, ticker movements, index trends, and economic context.",
    ),
    OperatingMode.FOCUS: ModeConfig(
        id=OperatingMode.FOCUS.value,
        display_name="Focus",
        icon="🎯",
        tagline="Distraction-Free Deep Work",
        description="Minimalist interaction, strictly brief responses, zero unsolicited interruptions.",
        tts_enabled=True,
        tts_verbosity="brief",
        avatar_expressiveness="subtle",
        proactive_intelligence=False,
        prompt_addon="Keep answers extremely brief, concise, and focused. Do not offer unsolicited elaboration.",
    ),
    OperatingMode.WORKSPACE: ModeConfig(
        id=OperatingMode.WORKSPACE.value,
        display_name="Workspace",
        icon="💻",
        tagline="Desktop Automation & Productivity",
        description="Active application automation, file routing, window management, and screen context analysis.",
        tts_enabled=True,
        tts_verbosity="normal",
        avatar_expressiveness="normal",
        proactive_intelligence=False,
        prompt_addon="Prioritize desktop productivity, application coordination, file operations, and workspace automation.",
    ),
    OperatingMode.CINEMATIC: ModeConfig(
        id=OperatingMode.CINEMATIC.value,
        display_name="Cinematic Companion",
        icon="✨",
        tagline="Expressive Living AI",
        description="Rich emotional expressiveness, lively gaze tracking, deep conversational personality, and storytelling.",
        tts_enabled=True,
        tts_verbosity="normal",
        avatar_expressiveness="high",
        proactive_intelligence=False,
        prompt_addon="Be warm, highly expressive, conversational, and character-driven with subtle humor and empathy.",
    ),
    OperatingMode.QUIET: ModeConfig(
        id=OperatingMode.QUIET.value,
        display_name="Quiet",
        icon="🤫",
        tagline="Silent Subtitle Companion",
        description="TTS audio output completely muted; all answers surfaced via visual cards and subtitles.",
        tts_enabled=False,
        tts_verbosity="silent",
        avatar_expressiveness="subtle",
        proactive_intelligence=False,
        prompt_addon="Format all output for silent visual reading. Keep text crisp and scannable.",
    ),
}


class OperatingModeManager:
    """Manages active mode and coordinates state changes across backend and UI."""

    def __init__(self, initial_mode: OperatingMode = OperatingMode.ASSISTANT):
        self._current_mode: OperatingMode = initial_mode
        self._listeners: List[Callable[[OperatingMode, ModeConfig], None]] = []

    @property
    def current_mode(self) -> OperatingMode:
        return self._current_mode

    def get_config(self, mode: Optional[OperatingMode] = None) -> ModeConfig:
        target = mode or self._current_mode
        return MODE_CONFIGS.get(target, MODE_CONFIGS[OperatingMode.ASSISTANT])

    def set_mode(self, mode: OperatingMode | str) -> bool:
        """Switch operating mode and notify subscribers."""
        if isinstance(mode, str):
            try:
                mode = OperatingMode(mode.upper())
            except ValueError:
                for k in OperatingMode:
                    if k.value.lower() == mode.lower() or k.name.lower() == mode.lower():
                        mode = k
                        break
                else:
                    logger.warning(f"Unknown operating mode: {mode}")
                    return False

        if mode == self._current_mode:
            return True

        old_mode = self._current_mode
        self._current_mode = mode
        config = self.get_config(mode)
        logger.info(f"SPIDY Operating Mode changed from {old_mode.value} to {mode.value}")

        for listener in self._listeners:
            try:
                listener(self._current_mode, config)
            except Exception as e:
                logger.error(f"Error in mode change listener: {e}")

        return True

    def register_listener(self, callback: Callable[[OperatingMode, ModeConfig], None]):
        if callback not in self._listeners:
            self._listeners.append(callback)

    def unregister_listener(self, callback: Callable[[OperatingMode, ModeConfig], None]):
        if callback in self._listeners:
            self._listeners.remove(callback)

    def get_all_modes(self) -> List[Dict[str, Any]]:
        return [cfg.to_dict() for cfg in MODE_CONFIGS.values()]


# Singleton instance
mode_manager = OperatingModeManager()
