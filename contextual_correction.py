"""
SPIDY Voice — Contextual Speech Correction Engine
=================================================
High-confidence phonetic and linguistic correction for common Speech-To-Text errors.
Corrects:
- Agent wake-name variations ("spidey", "speedy", "spider" -> "Spidy")
- Application names ("goggle chrome" -> "Google Chrome", "vs code", "taskmgr", etc.)
- Windows utilities & commands ("file explorer", "task manager", "command prompt", etc.)
- System & hardware terminology ("c p u", "r a m", "wi fi", "g p u")
- Common tool names and desktop computer terms

Guards:
- Does NOT blindly alter arbitrary conversational words
- Only applies high-confidence contextual replacements
"""

import re
from typing import Dict, List, Optional, Tuple


class ContextualCorrector:
    """High-confidence deterministic and phonetic correction for desktop voice commands."""

    def __init__(self):
        # 1. Exact phrase replacements (whole phrase matching)
        self.exact_phrase_map: Dict[str, str] = {
            "spidey": "Spidy",
            "speedy": "Spidy",
            "spider": "Spidy",
            "hey spidey": "Hey Spidy",
            "hey speedy": "Hey Spidy",
            "hey spider": "Hey Spidy",
            "goggle chrome": "Google Chrome",
            "google chrom": "Google Chrome",
            "taskmgr": "Task Manager",
            "task mgr": "Task Manager",
            "ms edge": "Microsoft Edge",
            "msedge": "Microsoft Edge",
            "power shell": "PowerShell",
            "vs code": "VS Code",
            "v s code": "VS Code",
            "visual studio code": "VS Code",
            "notepad plus plus": "Notepad++",
            "file manager": "File Explorer",
            "windows explorer": "File Explorer",
            "terminal window": "Windows Terminal",
            "c p u": "CPU",
            "g p u": "GPU",
            "r a m": "RAM",
            "wi fi": "Wi-Fi",
            "why fi": "Wi-Fi",
            "blue tooth": "Bluetooth",
            "grabcator": "Calculator",
            "grab cator": "Calculator",
            "calcualtor": "Calculator",
            "calculater": "Calculator",
            "grab cator": "Calculator",
        }

        # 2. Regex pattern rules with boundary checks
        self.pattern_rules: List[Tuple[re.Pattern, str]] = [
            # Wake name correction at word boundary
            (re.compile(r"\b(?:spidey|speedy|spider)\b", re.IGNORECASE), "Spidy"),

            # Application names
            (re.compile(r"\b(?:open|launch|start)\s+(?:the\s+)?(?:grabcator|grab\s+cator)\b", re.IGNORECASE), "open Calculator"),
            (re.compile(r"\b(?:grabcator|grab\s+cator)\b", re.IGNORECASE), "Calculator"),
            (re.compile(r"\b(?:calcualtor|calculater)\b", re.IGNORECASE), "Calculator"),
            (re.compile(r"\b(?:close|quit|exit|kill)\s*,\s*(?:grom|chrom|chrone|crome)\b", re.IGNORECASE), "close Chrome"),
            (re.compile(r"\b(?:open|launch|start)\s+(?:grom|chrom|chrone|crome)\b", re.IGNORECASE), "open Chrome"),
            (re.compile(r"\b(?:close|quit|exit|kill)\s+(?:grom|chrom|chrone|crome)\b", re.IGNORECASE), "close Chrome"),
            (re.compile(r"\bgoggle\s+chrome\b", re.IGNORECASE), "Google Chrome"),
            (re.compile(r"\bgoogle\s+chrom\b", re.IGNORECASE), "Google Chrome"),
            (re.compile(r"\bmaterial\s*iq\b", re.IGNORECASE), "material IQ"),
            (re.compile(r"\bms\s*edge\b", re.IGNORECASE), "Microsoft Edge"),
            (re.compile(r"\bpower\s*shell\b", re.IGNORECASE), "PowerShell"),
            (re.compile(r"\bv\s*s\s*code\b", re.IGNORECASE), "VS Code"),
            (re.compile(r"\bvisual\s+studio\s+code\b", re.IGNORECASE), "VS Code"),
            (re.compile(r"\btask\s*mgr\b", re.IGNORECASE), "Task Manager"),
            (re.compile(r"\bcmd(?:\.exe)?\b", re.IGNORECASE), "Command Prompt"),

            # Hardware & Telemetry abbreviations
            (re.compile(r"\bc\s*p\s*u\b", re.IGNORECASE), "CPU"),
            (re.compile(r"\bg\s*p\s*u\b", re.IGNORECASE), "GPU"),
            (re.compile(r"\br\s*a\s*m\b", re.IGNORECASE), "RAM"),
            (re.compile(r"\bwi\s*fi\b", re.IGNORECASE), "Wi-Fi"),
            (re.compile(r"\bblue\s*tooth\b", re.IGNORECASE), "Bluetooth"),
            (re.compile(r"\bhow\s+much\s+lamb\b", re.IGNORECASE), "how much RAM"),
            (re.compile(r"\bcheck\s+lamb\b", re.IGNORECASE), "check RAM"),
            (re.compile(r"\bsee\s+p\s+u\b", re.IGNORECASE), "CPU"),

            # Web addresses e.g. "youtube dot com" -> "youtube.com"
            (re.compile(r"\b([a-zA-Z0-9_\-]+)\s+dot\s+(com|org|net|edu|gov|io|ai|co|dev)\b", re.IGNORECASE), r"\1.\2"),
        ]

    def correct(self, transcript: str) -> Tuple[str, bool]:
        """
        Applies high-confidence contextual corrections.
        Returns (corrected_text, was_modified).
        """
        if not transcript:
            return "", False

        text = transcript.strip()
        lower = text.lower()

        # Check exact phrase table first
        if lower in self.exact_phrase_map:
            return self.exact_phrase_map[lower], True

        modified = False
        res = text

        for pattern, replacement in self.pattern_rules:
            new_res, count = pattern.subn(replacement, res)
            if count > 0:
                res = new_res
                modified = True

        return res, modified


# Singleton instance
contextual_corrector = ContextualCorrector()
