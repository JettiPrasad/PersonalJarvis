"""The VIKI provider lock also governs per-chat provider overrides."""

from __future__ import annotations

from jarvis.brain.manager import BrainManager
from jarvis.brain.turn_override import TurnOverride
from jarvis.core.bus import EventBus
from jarvis.core.config import BrainProviderConfig, JarvisConfig
from jarvis.core.events import BrainTurnStarted
from tests.fixtures.brain.fake_brain import FakeBrain


async def test_viki_local_brain_wins_over_a_chat_gemini_override() -> None:
    cfg = JarvisConfig()
    cfg.brain.primary = "ollama"
    cfg.brain.providers["ollama"] = BrainProviderConfig(
        model="qwen3:8b", deep_model="qwen3:8b"
    )
    mgr = BrainManager(config=cfg, bus=EventBus(), tools={})
    mgr._registry._loaded = True
    class VikiRuntime:
        def tools(self):
            return {}

        def task_context(self):
            return None

        brain_gate = None

    mgr._viki_runtime = VikiRuntime()
    ollama = FakeBrain(text_response="LOCAL_OLLAMA_ANSWER")
    gemini = FakeBrain(text_response="UNEXPECTED_GEMINI_ANSWER")
    mgr._brain_cache[("ollama@agent", "qwen3:8b")] = ollama
    mgr._brain_cache[("gemini@agent", "gemini-3-flash-preview")] = gemini
    started: list[BrainTurnStarted] = []

    async def record_started(event: BrainTurnStarted) -> None:
        started.append(event)

    mgr._bus.subscribe(BrainTurnStarted, record_started)

    reply = await mgr.generate(
        "hello from a normal chat",
        use_history=False,
        turn_override=TurnOverride(
            provider="gemini", model="gemini-3-flash-preview"
        ),
    )

    assert reply == "LOCAL_OLLAMA_ANSWER"
    assert ollama.calls and not gemini.calls
    assert [(event.provider, event.model) for event in started] == [
        ("ollama", "qwen3:8b")
    ]
