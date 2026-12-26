"""
SPIDY Voice — Speech Normalization Layer
Converts visual/formatted assistant responses into clean, articulate, and natural spoken language.

Separates VISUAL representation (Markdown, code snippets, lists, emphasis)
from SPOKEN representation (natural conversational cadence suitable for neural TTS and Web Speech).

Normalization pipeline (in order):
  1.  Internal reasoning / thought tags
  2.  Machine-oriented system tags and tool markers
  3.  Meta-reasoning line filtering
  4.  Markdown images and hyperlinks
  5.  Fenced code blocks
  6.  Inline code backticks
  7.  Decorative horizontal rules
  8.  Markdown headings
  9.  Markdown blockquotes
  10. Markdown tables
  11. Markdown numbered lists  (NEW — spec requirement)
  12. Markdown bullet lists
  13. Strikethrough
  14. Bold, italic, bold-italic markers
  15. Multiplication asterisks → "times"
  16. Stray asterisks / underscores
  17. HTML tags
  18. Emoji and Unicode symbols
  19. Windows / POSIX file paths    (NEW — spec requirement)
  20. Bare URLs                      (NEW — spec requirement)
  21. Citation brackets
  22. Raw JSON tool artifacts
  23. Whitespace and punctuation cleanup
"""

from enum import Enum
import re
from typing import Optional


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _code_block_replacer(match: re.Match) -> str:
    """Convert a fenced code block to a brief spoken notice.
    Short single-line snippets are spoken as-is; multi-line blocks get a summary."""
    code_body = match.group(1).strip()
    if "\n" not in code_body and len(code_body) < 60:
        return f" {code_body} "
    return " the following code block "


def _heading_replacer(match: re.Match) -> str:
    """Convert a Markdown heading to plain text with trailing punctuation."""
    h_text = match.group(1).strip()
    if h_text and not h_text.endswith((".", "!", "?", ":")):
        return f"{h_text}."
    return h_text


def _simplify_url(url: str) -> str:
    """Return a human-readable spoken form for a URL.

    Examples:
        https://www.google.com/search?q=python  →  google.com
        file:///C:/Users/Boss/report.pdf        →  (handled by path normalizer first)
    """
    # Strip scheme
    s = re.sub(r"^https?://", "", url, flags=re.IGNORECASE)
    s = re.sub(r"^www\.", "", s, flags=re.IGNORECASE)
    # Keep only host (drop path, query, fragment)
    host = s.split("/")[0].split("?")[0].split("#")[0]
    return host if host else url


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def normalize_speech_text(text: Optional[str]) -> str:
    """
    Deterministically transform a response string into natural spoken English.

    Removes Markdown syntax, code fences, URLs, file paths, asterisks, heading
    hashes, numbered and bullet lists, HTML tags, emoji, internal reasoning
    blocks, and machine artifacts — while preserving meaningful content such as
    math, terminology, numbers, and correct punctuation.

    This function is the single point of truth for the
      LLM RESPONSE → DISPLAY TEXT → SPEECH TEXT NORMALIZER → CLEAN SPEECH TEXT → TTS
    pipeline.  The display text (raw LLM output) is kept for the UI; only the
    output of this function is sent to TTS.
    """
    if not text:
        return ""

    s = text.strip()

    # ------------------------------------------------------------------
    # 1. Remove internal reasoning / thought tags
    # ------------------------------------------------------------------
    s = re.sub(r"<think>.*?</think>", "", s, flags=re.DOTALL | re.IGNORECASE)
    s = re.sub(r"Thought:\s*.*?(?=(?:Action:|Answer:|Response:|$))", "", s, flags=re.DOTALL | re.IGNORECASE)

    # ------------------------------------------------------------------
    # 2. Remove machine-oriented tags & tool markers
    # ------------------------------------------------------------------
    s = re.sub(r"\[System Observation[^\]]*\]:?[^\n]*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\[System Directive[^\]]*\]:?[^\n]*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\[ACTION:\w+\][^\n]*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"<action:\w+>.*?</action:\w+>", "", s, flags=re.DOTALL | re.IGNORECASE)
    s = re.sub(r"<tool_call>.*?</tool_call>", "", s, flags=re.DOTALL | re.IGNORECASE)

    # ------------------------------------------------------------------
    # 3. Filter meta-reasoning lines
    # ------------------------------------------------------------------
    cleaned_lines = []
    for line in s.splitlines():
        l_strip = line.strip()
        l_lower = l_strip.lower()
        if (
            l_lower.startswith("the user wants")
            or l_lower.startswith("the user is asking")
            or l_lower.startswith("i need to use the")
            or l_lower.startswith("i should use the")
            or l_lower.startswith("i must summarize")
            or l_lower.startswith("the search results provided")
            or l_lower.startswith("action: ")
            or l_lower.startswith("call: ")
        ):
            continue
        cleaned_lines.append(line)
    s = "\n".join(cleaned_lines)

    # ------------------------------------------------------------------
    # 4. Markdown images and hyperlinks — keep link text, drop URL
    # ------------------------------------------------------------------
    s = re.sub(r"!\[([^\]]*)\]\([^)]+\)", "", s)          # ![alt](url) → ""
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)        # [text](url) → text
    s = re.sub(r"<(https?://[^>]+)>", lambda m: _simplify_url(m.group(1)), s)  # <url> → host

    # ------------------------------------------------------------------
    # 5. Fenced code blocks
    # ------------------------------------------------------------------
    s = re.sub(r"```(?:[a-zA-Z0-9_\-]+)?\n?(.*?)\n?```", _code_block_replacer, s, flags=re.DOTALL)

    # ------------------------------------------------------------------
    # 6. Inline code backticks: `code` → code
    # ------------------------------------------------------------------
    s = re.sub(r"`([^`]+)`", r"\1", s)

    # ------------------------------------------------------------------
    # 7. Decorative horizontal rules: ---, ===, ***
    # ------------------------------------------------------------------
    s = re.sub(r"^\s*[-=_*]{3,}\s*$", "", s, flags=re.MULTILINE)

    # ------------------------------------------------------------------
    # 8. Markdown headings: # Heading → Heading.
    # ------------------------------------------------------------------
    s = re.sub(r"^\s*#{1,6}\s*(.+)$", _heading_replacer, s, flags=re.MULTILINE)

    # ------------------------------------------------------------------
    # 9. Markdown blockquotes: > text → text
    # ------------------------------------------------------------------
    s = re.sub(r"^\s*>\s*", "", s, flags=re.MULTILINE)

    # ------------------------------------------------------------------
    # 10. Markdown tables — strip pipe delimiters and separator rows
    # ------------------------------------------------------------------
    # Separator rows like |---|---|
    s = re.sub(r"^\s*\|[\s\-:]+\|[\s\-:|]+\s*$", "", s, flags=re.MULTILINE)
    # Remaining pipe-delimited table rows: | col1 | col2 | → col1, col2
    def _table_row_replacer(m: re.Match) -> str:
        cells = [c.strip() for c in m.group(0).strip().strip("|").split("|")]
        cells = [c for c in cells if c]
        return ", ".join(cells) if cells else ""
    s = re.sub(r"^\s*\|.+\|\s*$", _table_row_replacer, s, flags=re.MULTILINE)

    # ------------------------------------------------------------------
    # 11. Markdown numbered lists: "1. item" → "item" (natural enumeration)
    #     The TTS engine already provides natural enumeration cadence.
    # ------------------------------------------------------------------
    s = re.sub(r"^\s*\d+[.)]\s+", "", s, flags=re.MULTILINE)

    # ------------------------------------------------------------------
    # 12. Markdown bullet points: - item, * item, + item → item
    # ------------------------------------------------------------------
    s = re.sub(r"^\s*[-*+]\s+", "", s, flags=re.MULTILINE)

    # ------------------------------------------------------------------
    # 13. Strikethrough: ~~text~~ → text
    # ------------------------------------------------------------------
    s = re.sub(r"~~([^~]+)~~", r"\1", s)

    # ------------------------------------------------------------------
    # 14. Bold & Italics markers
    # ------------------------------------------------------------------
    # ***bold italic*** → bold italic
    s = re.sub(r"\*{3}([^*]+)\*{3}", r"\1", s)
    s = re.sub(r"_{3}([^_]+)_{3}", r"\1", s)
    # **bold** → bold
    s = re.sub(r"\*{2}([^*]+)\*{2}", r"\1", s)
    s = re.sub(r"_{2}([^_]+)_{2}", r"\1", s)
    # *italic* → italic (avoid matching math like 2 * 3)
    s = re.sub(r"(?<!\w)\*([^*\s][^*]*[^*\s]|[^*\s])\*(?!\w)", r"\1", s)
    s = re.sub(r"(?<!\w)_([^_]+)_(?!\w)", r"\1", s)

    # ------------------------------------------------------------------
    # 15. Math multiplication: 2 * 3 → 2 times 3
    # ------------------------------------------------------------------
    s = re.sub(r"(\d+)\s*\*\s*(\d+)", r"\1 times \2", s)

    # ------------------------------------------------------------------
    # 16. Stray asterisks / underscores
    # ------------------------------------------------------------------
    s = re.sub(r"(?<=\s)\*(?=\s)", "", s)
    s = re.sub(r"^\s*\*|\*\s*$", "", s, flags=re.MULTILINE)
    s = s.replace("*", "")

    # ------------------------------------------------------------------
    # 17. HTML tags: <br>, <span>, <div>, etc. → space
    # ------------------------------------------------------------------
    s = re.sub(r"<[a-zA-Z/][^>]*>", " ", s)

    # ------------------------------------------------------------------
    # 18. Emoji and non-ASCII Unicode symbol characters
    #     Keep standard Latin + punctuation; strip pictograms and dingbats.
    # ------------------------------------------------------------------
    # Remove emoji ranges (Unicode 1F000–1FFFF block + supplementary symbols)
    s = re.sub(
        r"[\U0001F000-\U0001FFFF"
        r"\U00002600-\U000027BF"   # Miscellaneous symbols, Dingbats
        r"\U00002300-\U000023FF"   # Miscellaneous Technical
        r"\U0000FE00-\U0000FE0F"   # Variation Selectors
        r"\U0001FA00-\U0001FA9F"   # Chess, Extended Symbols
        r"]+",
        "",
        s,
    )

    # ------------------------------------------------------------------
    # 19. Bare URLs → simplified host name
    #     Must run BEFORE path stripping so https://host/path isn't
    #     mis-identified as a POSIX path by the step below.
    # ------------------------------------------------------------------
    s = re.sub(
        r"https?://[^\s\"'<>\n]+",
        lambda m: _simplify_url(m.group(0)),
        s,
        flags=re.IGNORECASE,
    )

    # ------------------------------------------------------------------
    # 20. Windows/POSIX file paths → short spoken form (basename only)
    #     e.g. "C:\Users\Boss\report.pdf" → "report.pdf"
    #     e.g. "/home/user/docs/note.txt" → "note.txt"
    # ------------------------------------------------------------------
    def _path_to_basename(m: re.Match) -> str:
        raw = m.group(0)
        basename = re.split(r"[/\\]", raw.rstrip("/\\"))[-1]
        return basename if basename else raw

    # Windows absolute paths: C:\... or \\server\share
    s = re.sub(r"[A-Za-z]:\\(?:[^\s,;\"'<>\n]+)", _path_to_basename, s)
    s = re.sub(r"\\\\[^\s,;\"'<>\n]+", _path_to_basename, s)
    # POSIX absolute paths: /home/user/... (but not short "/" alone)
    s = re.sub(r"(?<!\w)/(?:[A-Za-z0-9_.\-]+/)+[A-Za-z0-9_.\-]+", _path_to_basename, s)

    # ------------------------------------------------------------------
    # 21. Citation brackets like [1], [2], [citation needed]
    # ------------------------------------------------------------------
    s = re.sub(r"\[\d+\]", "", s)

    # ------------------------------------------------------------------
    # 22. Raw JSON tool artifacts like {"name": ...}
    # ------------------------------------------------------------------
    s = re.sub(r"\{\s*\"(?:name|tool|app_name|query)\"\s*:[^}]*\}", "", s)

    # ------------------------------------------------------------------
    # 22b. Process IDs, PIDs, exit codes, and technical execution output
    #      (e.g. "(PIDs: [1234])", "PID 5678", "exit code 0", "return code 1")
    # ------------------------------------------------------------------
    s = re.sub(r"\(?\b(?:PIDs?|Process IDs?)\s*[:=]?\s*(?:\[\s*\d+(?:\s*,\s*\d+)*\s*\]|\d+)\)?", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\bPID\s*[:=]?\s*\d+\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:exit|return)\s+code\s*[:=]?\s*-?\d+\b", "", s, flags=re.IGNORECASE)

    # ------------------------------------------------------------------
    # 22c. Natural time formatting for spoken speech (e.g. "7.15 pm" -> "7:15 PM")
    # ------------------------------------------------------------------
    s = re.sub(r"\b(\d{1,2})\.(\d{2})\s*(am|pm|AM|PM)\b", lambda m: f"{m.group(1)}:{m.group(2)} {m.group(3).upper()}", s)
    s = re.sub(r"\b(\d{1,2}):00\s*(am|pm|AM|PM)\b", lambda m: f"{m.group(1)} {m.group(2).upper()}", s)

    # ------------------------------------------------------------------
    # 23. Whitespace and punctuation cleanup
    # ------------------------------------------------------------------
    # Collapse multiple spaces / tabs
    s = re.sub(r"[ \t]+", " ", s)
    # Multiple blank lines → sentence break
    s = re.sub(r"\n\s*\n+", ". ", s)
    s = re.sub(r"\n", " ", s)
    # Normalize repeated punctuation
    s = re.sub(r"\.{4,}", "...", s)
    s = re.sub(r"\?{2,}", "?", s)
    s = re.sub(r"!{2,}", "!", s)
    # Fix punctuation spacing: "word , word" → "word, word"
    s = re.sub(r"\s+([,.:;!?])", r"\1", s)
    # Fix double periods: "word.. " or "'word'.. " → "word. "
    s = re.sub(r"\.{2,3}", ".", s)
    # Remove ", ." artifacts from table/list joining
    s = re.sub(r",\s*\.\s*", ". ", s)

    # Strip remaining stray wrapping quotes or backticks
    s = s.strip(" `*\"'")

    # Final whitespace cleanup
    s = re.sub(r"\s{2,}", " ", s).strip()

    return s


def is_conversational_evasion(text: Optional[str]) -> bool:
    """
    Detect whether an agent response exhibits conversational evasion, promises of action,
    or manual user instructions rather than executing a registered capability.
    """
    if not text:
        return False
    t = text.lower().strip()

    # 1. Phrases promising to perform actions in text without tool execution
    promise_patterns = [
        r"\bi\s+(?:will|shall|can|am\s+going\s+to|am\s+about\s+to)\s+(?:open|launch|start|run|search|browse|look\s+up|fetch|check|inspect|read)\b",
        r"\bi\s*(?:'ll|'m\s+opening|'m\s+launching|'m\s+searching|'m\s+checking)\b",
        r"\blet\s+me\s+(?:open|launch|start|search|look\s+up|check|read|browse|fetch)\b",
        r"\b(?:opening|launching|starting|searching\s+for|fetching)\s+(?:google\s+)?(?:chrome|edge|notepad|calculator|calc|vscode|the\s+browser|the\s+web)\b",
        r"\bsure,?\s+(?:i\s+can|i'll|i\s+will)\s+(?:open|launch|start|search)\b",
        r"\bcertainly,?\s+(?:i\s+can|i'll|i\s+will)\s+(?:open|launch|start|search)\b",
    ]
    for pat in promise_patterns:
        if re.search(pat, t):
            return True

    # 2. Explaining how the user can manually open or perform the action
    manual_instruction_patterns = [
        r"\bto\s+open\s+(?:chrome|edge|notepad|calculator|calc|vscode|the\s+browser)\b",
        r"\byou\s+can\s+(?:open|launch|start|find)\s+(?:chrome|edge|notepad|calculator|calc|vscode|the\s+browser)\b",
        r"\bclick\s+(?:on\s+)?(?:the\s+)?(?:start\s+menu|desktop\s+icon|taskbar)\b",
        r"\bpress\s+(?:the\s+)?(?:windows\s+key|win\s*\+\s*r)\b",
        r"\bas\s+an\s+ai\b.*\b(?:cannot|unable\s+to)\s+(?:open|launch|access\s+your\s+desktop|play)\b",
        r"\bi\s+(?:do\s+not|don't)\s+have\s+(?:the\s+ability|access|permission)\s+to\s+(?:open|launch|play)\b",
        r"\bi\s*(?:'m\s+sorry|cannot|can't)\b.*\b(?:play|copyright|stream|violate)\b",
    ]
    for pat in manual_instruction_patterns:
        if re.search(pat, t):
            return True

    return False


class RequestIntentCategory(str, Enum):
    CHAT = "CHAT"
    INFORMATION = "INFORMATION"
    LIVE_INFORMATION = "LIVE_INFORMATION"
    COMPUTER_ACTION = "COMPUTER_ACTION"
    BROWSER_ACTION = "BROWSER_ACTION"
    MEDIA_ACTION = "MEDIA_ACTION"
    SYSTEM_ACTION = "SYSTEM_ACTION"
    TASK_CONTROL = "TASK_CONTROL"
    MIXED = "MIXED"


def classify_user_request(text: Optional[str]) -> RequestIntentCategory:
    """Classify user request into one of 9 authoritative categories.
    Guarantees that requests conversational in tone but operational in capability
    never have tools omitted.
    """
    if not text:
        return RequestIntentCategory.CHAT
    t = text.lower().strip()

    # 1. Media Action (YouTube, music, songs, playback controls, ad skipping)
    media_patterns = [
        r"\b(?:play|listen to|put on|stream|turn on)\s+(?:a\s+)?(?:song|music|video|track|audio|tune|lofi|jazz|rock)\b",
        r"\b(?:youtube|spotify|soundcloud)\b",
        r"\b(?:play\s+something|play\s+no\s+lai|play\s+[a-zA-Z0-9_\- ]+\s+on\s+youtube)\b",
        r"\b(?:pause\s+(?:music|video|playback)|unpause|next track|previous track|stop playing|stop music|stop video)\b",
        r"\b(?:pause|resume|stop|skip)\s+(?:the\s+)?(?:music|song|video|track|audio|playback)\b",
        r"\b(?:skip|skip\s+it|skip\s+this|skip\s+the\s+ad|skip\s+the\s+ads|skip\s+the\s+advertisement|skip\s+ad|skip\s+ads|skip\s+advertisement)\b",
        r"\b(?:next\s+video|previous\s+video|next\s+track|previous\s+track|next\s+song|previous\s+song)\b",
        r"\b(?:fullscreen|full\s+screen|exit\s+fullscreen|toggle\s+fullscreen|close\s+the\s+video|close\s+video)\b",
    ]
    if any(re.search(p, t) for p in media_patterns):
        return RequestIntentCategory.MEDIA_ACTION

    # 2. Task Control (interruption, cancellation, status)
    if re.search(r"^(?:stop|cancel|abort|halt|pause|resume|quiet|silence|be quiet|shut up)\b", t) or \
       re.search(r"\b(?:what are you doing|task status|status of task|how far are you|cancel.*(?:operation|task|running)|stop.*(?:operation|task|running))\b", t):
        return RequestIntentCategory.TASK_CONTROL

    # 3. Live Information (News, Weather, Current real-time events)
    live_patterns = [
        r"\b(?:news|headlines|world news|breaking news|today's news|latest news|current news|what happened today)\b",
        r"\b(?:weather|forecast|temperature|how cold|how hot|is it raining)\b",
        r"\b(?:stock|market|crypto|bitcoin|sp500|nasdaq|gold price)\b",
    ]
    if any(re.search(p, t) for p in live_patterns):
        return RequestIntentCategory.LIVE_INFORMATION

    # 4. Computer & Desktop Action (launch, window control, files, volume, brightness, cursor, terminal, alarms, timers)
    computer_patterns = [
        r"\b(?:set|start|create|cancel|stop|check|list)\s+(?:an?\s+)?(?:alarm|timer|countdown|reminder)\b",
        r"\b(?:alarm|timer|stopwatch|countdown)\b",
        r"\b(?:wake\s+me\s+up|remind\s+me)\b",
        r"\b(?:configured|scheduled)\b.*?\b(?:alarm|timer)\b",
        r"\b(?:alarm|timer)\b.*?\b(?:configured|scheduled|set|active)\b",
        r"\b(?:open|launch|start|run|bring up|focus|switch to|close|terminate|kill|quit|exit)\s+([a-zA-Z0-9_\-]+)\b",
        r"\b(?:minimize|maximize|restore)\s*(?:the\s+|all\s+|current\s+)?(?:window|windows|app)?\b",
        r"\b(?:volume|mute|unmute|sound|audio|clipboard|copy|paste)\b",
        r"\b(?:brightness|screen brightness|display brightness|dim the screen|make the screen brighter)\b",
        r"\b(?:cursor|mouse|move cursor|move my cursor|move the mouse|move the cursor|click)\b",
        r"\b(?:find\s+file|locate\s+file|search\s+for\s+file|create\s+folder|delete\s+file)\b",
        r"\b(?:find|locate|search\s+for)\s+.*?\b(?:file|folder|document|\.pdf|\.txt|\.docx?|\.xlsx?|\.py)\b",
        r"\b(?:terminal|cmd|powershell|bash|shell|run\s+command)\b",
        r"\b(?:lock\s+(?:screen|pc)|shut\s*down|restart\s+pc)\b",
    ]
    if any(re.search(p, t) for p in computer_patterns):
        return RequestIntentCategory.COMPUTER_ACTION

    # 5. Browser & Web Action (navigate, web search, click, scroll, fill)
    browser_patterns = [
        r"\b(?:search\s+(?:for|google|the\s+web|online|bing)|google|look\s+up|browse)\b",
        r"\b(?:open\s+url|go\s+to\s+https?|go\s+to\s+[a-zA-Z0-9\-]+\.(?:com|org|net|io|edu|gov))\b",
        r"\b(?:click\s+(?:on\s+)?|press\s+button|fill\s+out|scroll\s+(?:up|down)|type\s+into)\b",
        r"\b(?:what(?:'s|\s+is)\s+on\s+my\s+screen|inspect\s+screen|read\s+page)\b",
    ]
    if any(re.search(p, t) for p in browser_patterns):
        return RequestIntentCategory.BROWSER_ACTION

    # 6. System Action (specs, battery, cpu, ram, memory, storage)
    system_patterns = [
        r"\b(?:cpu|ram|memory|battery|disk|storage|system specs|system status|hostname)\b",
        r"\b(?:how\s+much\s+(?:ram|memory|battery|storage)|check\s+(?:specs|metrics|health))\b",
    ]
    if any(re.search(p, t) for p in system_patterns):
        return RequestIntentCategory.SYSTEM_ACTION

    # 7. Information queries (General facts, calculations, definitions)
    info_patterns = [
        r"^(?:what\s+is|what\s+are|who\s+is|who\s+was|how\s+does|why\s+is|explain|define|tell\s+me\s+about)\b",
        r"\b(?:\d+\s*[\+\-\*\/]\s*\d+)\b",
    ]
    if any(re.search(p, t) for p in info_patterns):
        return RequestIntentCategory.INFORMATION

    # 8. Check for polite operational compound ("could you open...", "can you please check...")
    if re.search(r"\b(?:could\s+you|can\s+you|please|would\s+you\s+mind|i\s+want\s+you\s+to|i\s+need\s+you\s+to)\b", t):
        if any(w in t for w in ("open", "launch", "play", "find", "check", "search", "show", "get", "look", "close", "set", "stop", "cancel", "tell")):
            return RequestIntentCategory.MIXED

    # 9. Pure conversational greetings & chat
    return RequestIntentCategory.CHAT


def user_request_wants_action(text: Optional[str]) -> bool:
    """Detect whether user utterance needs tool capabilities.
    Never removes tools for operational, media, live-information, or mixed queries.
    """
    if not text:
        return False
    cat = classify_user_request(text)
    return cat in (
        RequestIntentCategory.LIVE_INFORMATION,
        RequestIntentCategory.COMPUTER_ACTION,
        RequestIntentCategory.BROWSER_ACTION,
        RequestIntentCategory.MEDIA_ACTION,
        RequestIntentCategory.SYSTEM_ACTION,
        RequestIntentCategory.TASK_CONTROL,
        RequestIntentCategory.MIXED,
    )


def shorten_to_natural_speech(text: Optional[str]) -> str:
    """
    Transforms formal or robotic internal narrations into natural, casual,
    friendly companion speech ('Yep.', 'Got it.', 'On it.', 'Yeah, that's open.', 'Found it.', 'All done.').
    """
    if not text:
        return ""
    s = text.strip()

    formal_replacements = [
        (r"(?i)^i have completed the task successfully\.?$", "All done."),
        (r"(?i)^the application has been launched successfully\.?$", "Got it, opened."),
        (r"(?i)^i am currently working on this request\.?$", "On it."),
        (r"(?i)^please wait a moment while i check\.?$", "One sec."),
        (r"(?i)^everything is verified and functioning normally\.?$", "Yep, all good."),
        (r"(?i)^yes,?\s+i understand\.?$", "Yep."),
        (r"(?i)^i could not find the specified window\.?$", "Didn't see that window."),
        (r"(?i)\byour requested operation has been successfully completed\b\.?", "Yep, all good."),
        (r"(?i)\bthe operation completed successfully\b\.?", "All done."),
        (r"(?i)\bhas been successfully launched\b\.?", "is open."),
        (r"(?i)\bhas been launched successfully\b\.?", "is open."),
        (r"(?i)\bexecuted ([a-zA-Z0-9_\- ]+) successfully\b\.?", r"Yep, \1 is all set."),
        (r"(?i)\bi have successfully opened\s+(?:the\s+)?", "Yeah, "),
        (r"(?i)\bi have opened\s+(?:the\s+)?", "Yeah, "),
        (r"(?i)\bi have closed\s+(?:the\s+)?", "Closed "),
        (r"(?i)\bi am unable to\s+", "I can't "),
        (r"(?i)\bi was unable to\s+", "Couldn't "),
        (r"(?i)\bcertainly,\s+", "Sure, "),
    ]
    for pattern, repl in formal_replacements:
        s = re.sub(pattern, repl, s)

    return s.strip()


