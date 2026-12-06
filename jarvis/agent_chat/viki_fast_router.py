"""Conservative deterministic routes for obvious, read-only VIKI actions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class VikiFastRoute:
    capability: str
    arguments: dict[str, Any]


_OPEN_RE = re.compile(r"^open\s+(?:the\s+)?(.+?)(?:\s+please)?[.!?]*$", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s]+", re.IGNORECASE)
_HOST_RE = re.compile(
    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"[a-z]{2,}(?::\d{1,5})?(?:/[^\s]*)?",
    re.IGNORECASE,
)

_APPLICATIONS = {
    "chrome": "chrome",
    "google chrome": "chrome",
    "vs code": "vscode",
    "visual studio code": "vscode",
    "notepad": "notepad",
    "vlc": "vlc",
}


_SITES: dict[str, str] = {
    "whatsapp": "https://web.whatsapp.com",
    "whatsapp web": "https://web.whatsapp.com",
    "web whatsapp": "https://web.whatsapp.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "google maps": "https://maps.google.com",
    "maps": "https://maps.google.com",
    "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com",
    "netflix": "https://www.netflix.com",
    "spotify": "https://open.spotify.com",
    "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
}


_SEARCH_RE = re.compile(
    r"^(?:search\s+(?:google\s+)?for|search\s+google\s+for|google|look\s+up)\s+(.+?)[.!?]*$",
    re.IGNORECASE,
)


_COMPOUND_RE = re.compile(
    r"^open\s+(?:the\s+)?(?:google\s+chrome|chrome|google|browser|the\s+browser)\s+(?:and|then)\s+"
    r"(?:search|google|look\s+up)(?:\s+(?:google\s+)?for)?\s+(.+?)[.!?]*$",
    re.IGNORECASE,
)


_FIND_RE = re.compile(
    r"^(?:(?:find|locate|search\s+for|where\s+is|where\s+are|show\s+me)\s+)?(?:my\s+|the\s+)?(?:file\s+(?:named\s+|called\s+)?)?([\w .\-]{2,80}?)(?:\s+file)?\s+(?:(?:on|in|from)\s+(?:my\s+)?(?:pc|computer|laptop|system))[.!?]*$",
    re.IGNORECASE,
)


_FIND_BARE_RE = re.compile(
    r"^(?:find|locate)\s+(?!out\b)(?:my\s+|the\s+)?(?:file\s+(?:named\s+|called\s+)?)?([\w .\-]{2,60}?)(?:\s+file)?[.!?]*$",
    re.IGNORECASE,
)


_FILLER_RE = re.compile(r"^(?:(?:sure|ok|okay|please|so|and|now|then|can\s+you|could\s+you|would\s+you)[,\s]+)+", re.IGNORECASE)
_TRAIL_RE = re.compile(r"[,\s]+(?:please|thanks|thank\s+you)[.!?]*$", re.IGNORECASE)


def route_obvious_request(text: str) -> VikiFastRoute | None:
    """Map only unambiguous supported requests to typed VIKI capability calls."""
    normalized = " ".join(text.strip().split())
    normalized = _FILLER_RE.sub("", normalized, count=1).strip()
    normalized = re.sub(r"\b(and|then)\s+(?:a|an|the)\s+(search|google)\b", r"\1 \2", normalized, flags=re.IGNORECASE)
    normalized = _TRAIL_RE.sub("", normalized).strip().rstrip(".!?,")
    if not normalized:
        return None

    compound = _COMPOUND_RE.fullmatch(normalized)
    if compound:
        query = compound.group(1).strip()
        if 0 < len(query) <= 512:
            return VikiFastRoute("browser.search", {"query": query})

    found = _FIND_RE.fullmatch(normalized)
    if found:
        return VikiFastRoute("filesystem.search", {"query": found.group(1).strip(), "path": ""})

    bare = _FIND_BARE_RE.fullmatch(normalized)
    if bare:
        return VikiFastRoute("filesystem.search", {"query": bare.group(1).strip(), "path": ""})

    match = _OPEN_RE.fullmatch(normalized)
    if match:
        target_raw = match.group(1).strip().rstrip(".!?")
        target = target_raw.lower()
        if target in _SITES:
            return VikiFastRoute("browser.open_url", {"url": _SITES[target]})
        if target in _APPLICATIONS:
            return VikiFastRoute(
                "application.launch", {"app_id": _APPLICATIONS[target]}
            )
        if target in {"youtube", "youtube.com", "www.youtube.com"}:
            return VikiFastRoute(
                "browser.open_url", {"url": "https://youtube.com"}
            )
        if _URL_RE.fullmatch(target_raw):
            return VikiFastRoute("browser.open_url", {"url": target_raw})
        if _HOST_RE.fullmatch(target):
            return VikiFastRoute("browser.open_url", {"url": f"https://{target}"})
        return None

    search = _SEARCH_RE.fullmatch(normalized)
    if search:
        query = search.group(1).strip()
        if 0 < len(query) <= 512:
            return VikiFastRoute("browser.search", {"query": query})

    if re.fullmatch(r"(?:check|show|get)\s+(?:my\s+)?(?:disk\s+)?storage", normalized, re.I):
        return VikiFastRoute("system.get_storage", {})
    if re.fullmatch(r"(?:show|get|check)\s+(?:the\s+|my\s+)?(?:(?:git|gits|gint|get|gate|kit)[,\s]*)+(?:to\s+)?(?:status)?", normalized, re.I):
        return VikiFastRoute("developer.git_status", {})
    if re.fullmatch(r"(?:show|get|check)\s+(?:the\s+|my\s+)?(?:git\s*hub|gitto|gito|gitt|giddy|get\s+hub)\s+status", normalized, re.I):
        return VikiFastRoute("developer.git_status", {})
    if re.fullmatch(r"(?:what(?:'s|\s+is)?\s+(?:files?\s+)?(?:are\s+)?in|(?:list|show)(?:\s+me)?)\s+(?:my\s+|the\s+)?workspace(?:\s+files)?", normalized, re.I):
        return VikiFastRoute("filesystem.list_workspace", {"path": ""})
    if re.fullmatch(r"(?:check|show|get)\s+(?:the\s+|my\s+)?(?:system\s+)?status", normalized, re.I):
        return VikiFastRoute("system.get_status", {})
    return None


__all__ = ["VikiFastRoute", "route_obvious_request"]
