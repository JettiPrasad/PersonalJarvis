"""Voice-side deterministic VIKI route: same typed capability path as Agent Chat, no model call."""
from __future__ import annotations

import logging
import re
import time
import uuid
from pathlib import Path

from jarvis.agent_chat.viki_fast_router import VikiFastRoute, route_obvious_request
from jarvis.core.protocols import ExecutionContext

log = logging.getLogger(__name__)

_WAKE = re.compile(
    r"^\s*(?:(?:hey|hi|ok|okay)[\s,]+)?(?:viki|vicky|vikki|vickie|vicki|wiki|wicky|wikki|veeki|vickey|biki|bicky)\b[\s,.:!-]*",
    re.IGNORECASE,
)


def _runtime(pipeline):
    seen: set[int] = set()
    stack = [getattr(pipeline, "_base_brain", None), getattr(pipeline, "_brain", None)]
    for _b in list(stack):
        _rb = getattr(_b, "real_brain", None)
        if _rb is not None:
            stack.append(_rb)
    steps = 0
    while stack and steps < 40:
        steps += 1
        obj = stack.pop()
        if obj is None or id(obj) in seen:
            continue
        seen.add(id(obj))
        rt = getattr(obj, "_viki_runtime", None)
        if rt is not None:
            return rt
        for attr in ("_brain", "brain", "_inner", "inner", "_base_brain"):
            child = getattr(obj, attr, None)
            if child is not None:
                stack.append(child)
    return None


def _spoken(capability: str, message: str) -> str:
    """Short spoken form; the full text stays in the chat and the log."""
    if capability == "system.get_status":
        py = re.search(r"python=(\S+)", message); plat = re.search(r"platform=(\S+)", message)
        return f"System is fine. Python {py.group(1)} on {plat.group(1)}." if py and plat else message
    if capability != "filesystem.search":
        return message
    lines = [ln.strip() for ln in message.splitlines() if ln.strip()]
    truncated = any(ln == "[truncated]" for ln in lines)
    lines = [ln for ln in lines if ln != "[truncated]"]
    if len(lines) <= 1:
        return message if lines else "I found nothing matching that."
    names = [ln.replace("\\", "/").rsplit("/", 1)[-1] for ln in lines[:3]]
    more = "more than " if truncated else ""
    return f"I found {more}{len(lines)} matches. The first ones are: " + ", ".join(names) + "."


_FIND_OPEN_RE = re.compile(
    r"^(?:find|locate)\s+(?:my\s+|the\s+)?(?:file\s+(?:named\s+|called\s+)?)?([\w .\-]{2,60}?)(?:\s+file)?(?:\s+(?:on|in|from)\s+(?:my\s+)?(?:pc|computer|laptop|system))?\s+(?:and|then)\s+open\s+(?:it|that|the\s+first(?:\s+one)?|first(?:\s+one)?)[.!?]*$",
    re.IGNORECASE,
)
_FIND_STATE: dict = {"paths": [], "at": 0.0}
_ORD = {"first": 1, "one": 1, "second": 2, "two": 2, "third": 3, "three": 3, "fourth": 4, "four": 4, "fifth": 5, "five": 5}
_ORD_RE = re.compile(
    r"^open\s+(?:the\s+)?(?:(?:number|result|file|match)\s+)?(first|second|third|fourth|fifth|one|two|three|four|five|[1-5])(?:\s+(?:one|file|result|match))?[.!?]*$",
    re.IGNORECASE,
)


def _remember_find(output: str) -> None:
    paths = [ln.strip() for ln in output.splitlines() if ln.strip() and ln.strip() != "[truncated]"]
    _FIND_STATE["paths"] = paths[:20]
    _FIND_STATE["at"] = time.monotonic()


def _ordinal_route(cleaned: str):
    m = _ORD_RE.fullmatch(cleaned.strip())
    if not m or not _FIND_STATE["paths"] or time.monotonic() - _FIND_STATE["at"] > 180:
        return None
    key = m.group(1).lower()
    n = int(key) if key.isdigit() else _ORD.get(key, 0)
    paths = _FIND_STATE["paths"]
    if 1 <= n <= len(paths):
        return VikiFastRoute("filesystem.open_file", {"path": paths[n - 1]})
    return None


async def try_viki_fast_route(pipeline, text: str, lang: str) -> bool:
    """Return True when the utterance was fully handled by a deterministic VIKI route."""
    try:
        runtime = _runtime(pipeline)
        if runtime is None:
            log.info('VIKI voice route: no runtime found; brain types=%s', [type(getattr(pipeline,'_base_brain',None)).__name__, type(getattr(pipeline,'_brain',None)).__name__])
            return False
        cleaned = _WAKE.sub("", text or "", count=1).strip()
        compound = _FIND_OPEN_RE.fullmatch(cleaned)
        if compound:
            _FIND_STATE["paths"] = []
            handled = await try_viki_fast_route(pipeline, f"find {compound.group(1).strip()} on my pc", lang)
            if handled and _FIND_STATE["paths"]:
                await try_viki_fast_route(pipeline, "open the first one", lang)
            return True
        route = _ordinal_route(cleaned) or route_obvious_request(cleaned)
        log.info('VIKI voice route: cleaned=%r matched=%s', cleaned, route is not None)
        if route is None:
            return False
        context = runtime.task_context()
        allowed, reason = runtime.brain_gate.authorize_call(
            context, route.capability, route.arguments
        )
        tool = runtime.tools().get(route.capability)
        if not allowed or tool is None:
            log.warning('VIKI voice route denied %s: %s args=%r tool=%s', route.capability, reason, route.arguments, tool is not None)
            return False
    except Exception:  # noqa: BLE001 - never break the voice turn before acting
        log.exception("VIKI voice route precheck failed; falling back to the brain")
        return False

    started = time.monotonic()
    success = False
    message = "I couldn't complete that action."
    try:
        result = await tool.execute(
            route.arguments,
            ExecutionContext(
                trace_id=uuid.uuid4().hex,
                user_utterance=text,
                config={
                    "delivery": "written",
                    "approval_surface": "interactive",
                    "tool_origin": "agent_chat",
                    "cwd": str(Path.home()),
                },
                memory_read=None,
                approved_by=None,
            ),
        )
        success = bool(result.success)
        if success:
            from viki.kernel.models import CapabilityName

            raw = result.output
            output = raw if isinstance(raw, str) else str(raw)
            if route.capability == "filesystem.search":
                _remember_find(output)
            descriptor = runtime.registry.get(CapabilityName(route.capability))
            if descriptor.success_response is not None:
                typed = descriptor.args_model.model_validate(route.arguments)
                message = descriptor.success_response(typed, output)
            else:
                message = output.strip() or "Done."
    except Exception:  # noqa: BLE001
        log.exception("VIKI voice route failed: capability=%s", route.capability)
    elapsed_ms = int((time.monotonic() - started) * 1000)
    log.info(
        "VIKI voice route: capability=%s success=%s elapsed_ms=%d model=none",
        route.capability, success, elapsed_ms,
    )
    try:
        await pipeline._speak(_spoken(route.capability, message), lang, kind="reply")
    except Exception:  # noqa: BLE001 - the action already ran; speech is best effort
        log.debug("VIKI voice route: speaking failed", exc_info=True)
    return True