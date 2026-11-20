import asyncio
import inspect
import time

from jarvis.brain.factory import build_default_brain


async def main():
    b = build_default_brain(tier="router")
    vr = getattr(b, "_viki_runtime", None)

    print("=== VIKI DISPATCHER PROBE ===")
    print("CWD=", __import__("os").getcwd())
    print("MANAGER_TYPE=", type(b).__name__)
    print("ACTIVE_PROVIDER=", getattr(b, "_active_name", None))
    print("VIKI_RUNTIME=", type(vr).__name__ if vr else None)

    print("MANAGER_REGISTRY_TOOLS=", len(getattr(b, "_tools", {})))

    viki_tools = vr.tools() if vr is not None else {}
    print("VIKI_TOOLS=", len(viki_tools))
    print("VIKI_TOOL_NAMES=", list(viki_tools))

    d = b.dispatcher

    print("DISPATCHER_TOOLS=", len(getattr(d, "_tools", {})))
    print("DISPATCHER_TOOL_NAMES=", list(getattr(d, "_tools", {})))
    print("BRAIN_TYPE=", type(d.brain).__name__)
    print("BRAIN_MODEL=", getattr(d.brain, "_model", None))
    print("MAX_TOKENS=", getattr(d, "_max_tokens", None))
    print("REASONING_EFFORT=", getattr(d, "_reasoning_effort", None))
    print("SYSTEM_PROMPT_CHARS=", len(getattr(d, "_system_prompt", "") or ""))
    print("DISPATCH_SIGNATURE=", inspect.signature(d.dispatch))

    started = time.perf_counter()

    result = await d.dispatch(
        "Reply with exactly: VIKI_DISPATCHER_OK"
    )

    elapsed = time.perf_counter() - started

    print("ELAPSED=", f"{elapsed:.3f}s")
    print("RESULT_TYPE=", type(result).__name__)
    print("RESULT_TEXT=", getattr(result, "text", None))
    print("RESULT=", result)


asyncio.run(main())
