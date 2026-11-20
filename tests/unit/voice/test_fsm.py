from __future__ import annotations

import asyncio

import pytest

from jarvis.voice.fsm import VoiceState, VoiceStateController


def test_voice_fsm_accepts_expected_path_and_rejects_invalid_edges() -> None:
    controller = VoiceStateController()
    token = controller.begin()
    assert controller.state is VoiceState.WAKING
    assert controller.transition(token, VoiceState.LISTENING)
    assert controller.transition(token, VoiceState.TRANSCRIBING)
    assert controller.transition(token, VoiceState.ROUTING)
    assert controller.transition(token, VoiceState.THINKING)
    assert controller.transition(token, VoiceState.ACTING)
    assert controller.transition(token, VoiceState.SPEAKING)
    assert controller.transition(token, VoiceState.IDLE)
    assert not controller.transition(token, VoiceState.ACTING)

    fresh = controller.begin()
    assert not controller.transition(fresh, VoiceState.ACTING)
    assert controller.state is VoiceState.WAKING


def test_finish_runs_cleanup_and_invalidates_old_session() -> None:
    controller = VoiceStateController()
    token = controller.begin()
    assert controller.transition(token, VoiceState.LISTENING)
    assert controller.transition(token, VoiceState.TRANSCRIBING)
    assert controller.transition(token, VoiceState.ROUTING)
    assert controller.transition(token, VoiceState.SPEAKING)
    cleaned: list[str] = []
    assert controller.register_cleanup(token, lambda: cleaned.append("audio"))

    assert asyncio.run(controller.finish(token))
    assert cleaned == ["audio"]
    assert controller.state is VoiceState.IDLE
    assert not controller.transition(token, VoiceState.IDLE)
    assert not controller.is_current(token)


def test_error_cleanup_rotates_generation_before_cleanup() -> None:
    controller = VoiceStateController()
    token = controller.begin()
    assert controller.transition(token, VoiceState.ERROR)
    observed: list[bool] = []
    controller.register_cleanup(token, lambda: observed.append(controller.is_current(token)))

    assert asyncio.run(controller.finish(token, outcome="error"))
    assert observed == [False]
    assert controller.state is VoiceState.IDLE
    assert controller.token != token


def test_wake_phrase_is_configurable_and_nonempty() -> None:
    assert VoiceStateController(wake_phrase="Hello Viki").wake_phrase == "Hello Viki"
    with pytest.raises(ValueError):
        VoiceStateController(wake_phrase="  ")
