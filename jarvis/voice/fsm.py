"""Session-safe state controller for the VIKI voice interface.

This controller owns voice interaction state only. It deliberately has no
capability execution or policy API; those remain in the existing VIKI turn
pipeline.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import uuid4

log = logging.getLogger(__name__)


class VoiceState(StrEnum):
    IDLE = "IDLE"
    WAKING = "WAKING"
    LISTENING = "LISTENING"
    TRANSCRIBING = "TRANSCRIBING"
    ROUTING = "ROUTING"
    THINKING = "THINKING"
    ACTING = "ACTING"
    SPEAKING = "SPEAKING"
    CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"
    ERROR = "ERROR"


ALLOWED_TRANSITIONS: dict[VoiceState, frozenset[VoiceState]] = {
    VoiceState.IDLE: frozenset({VoiceState.WAKING}),
    VoiceState.WAKING: frozenset({VoiceState.LISTENING, VoiceState.IDLE, VoiceState.ERROR}),
    VoiceState.LISTENING: frozenset({VoiceState.TRANSCRIBING, VoiceState.IDLE, VoiceState.ERROR}),
    VoiceState.TRANSCRIBING: frozenset({VoiceState.ROUTING, VoiceState.SPEAKING, VoiceState.ERROR}),
    VoiceState.ROUTING: frozenset({
        VoiceState.THINKING, VoiceState.ACTING, VoiceState.CONFIRMATION_REQUIRED,
        VoiceState.SPEAKING, VoiceState.ERROR,
    }),
    VoiceState.THINKING: frozenset({
        VoiceState.ACTING, VoiceState.CONFIRMATION_REQUIRED, VoiceState.SPEAKING,
        VoiceState.ERROR,
    }),
    VoiceState.ACTING: frozenset({VoiceState.SPEAKING, VoiceState.ERROR}),
    VoiceState.CONFIRMATION_REQUIRED: frozenset({
        VoiceState.ACTING, VoiceState.SPEAKING, VoiceState.IDLE, VoiceState.ERROR,
    }),
    VoiceState.SPEAKING: frozenset({VoiceState.IDLE, VoiceState.ERROR}),
    VoiceState.ERROR: frozenset({VoiceState.IDLE}),
}


@dataclass(frozen=True, slots=True)
class VoiceSessionToken:
    session_id: str
    generation: int


@dataclass(slots=True)
class VoiceTurnMetrics:
    session_id: str = ""
    generation: int = 0
    started_at: float = field(default_factory=time.perf_counter)
    spans_ms: dict[str, float] = field(default_factory=dict)
    outcome: str = "in_progress"
    error_type: str = ""


class VoiceStateController:
    """Thread-safe, fail-closed voice FSM with per-session callback ownership."""

    def __init__(self, *, wake_phrase: str = "VIKI") -> None:
        phrase = wake_phrase.strip()
        if not phrase:
            raise ValueError("wake_phrase cannot be empty")
        self.wake_phrase = phrase
        self._lock = threading.RLock()
        self._generation = 0
        self._token = VoiceSessionToken(uuid4().hex, self._generation)
        self._state = VoiceState.IDLE
        self._cleanups: list[Callable[[], object]] = []
        self._metrics = VoiceTurnMetrics(self._token.session_id, self._token.generation)

    @property
    def state(self) -> VoiceState:
        with self._lock:
            return self._state

    @property
    def session_id(self) -> str:
        with self._lock:
            return self._token.session_id

    @property
    def token(self) -> VoiceSessionToken:
        with self._lock:
            return self._token

    def begin(self) -> VoiceSessionToken:
        with self._lock:
            if self._state is not VoiceState.IDLE:
                raise RuntimeError(f"Cannot begin a voice session from {self._state.value}")
            self._generation += 1
            self._token = VoiceSessionToken(uuid4().hex, self._generation)
            self._metrics = VoiceTurnMetrics(self._token.session_id, self._token.generation)
            self._transition_locked(VoiceState.WAKING)
            return self._token

    def is_current(self, token: VoiceSessionToken) -> bool:
        with self._lock:
            return token == self._token and self._state is not VoiceState.IDLE

    def transition(self, token: VoiceSessionToken, target: VoiceState) -> bool:
        with self._lock:
            if token != self._token:
                log.info("Ignoring stale VIKI voice callback for generation %s", token.generation)
                return False
            if target not in ALLOWED_TRANSITIONS[self._state]:
                log.warning("Rejected VIKI voice transition %s -> %s", self._state, target)
                return False
            self._transition_locked(target)
            return True

    def register_cleanup(
        self, token: VoiceSessionToken, cleanup: Callable[[], object]
    ) -> bool:
        with self._lock:
            if token != self._token or self._state is VoiceState.IDLE:
                log.info("Ignoring cleanup registration for stale VIKI voice generation %s", token.generation)
                return False
            self._cleanups.append(cleanup)
            return True

    def mark_span(self, token: VoiceSessionToken, name: str, elapsed_ms: float) -> bool:
        if not name or elapsed_ms < 0:
            return False
        with self._lock:
            if token != self._token:
                log.info("Ignoring stale VIKI voice metric for generation %s", token.generation)
                return False
            self._metrics.spans_ms[name] = float(elapsed_ms)
            return True

    async def finish(self, token: VoiceSessionToken, *, outcome: str = "complete") -> bool:
        """Clean owned resources, invalidate callbacks, then enter fresh IDLE."""
        with self._lock:
            if token != self._token:
                log.info("Ignoring finish for stale VIKI voice generation %s", token.generation)
                return False
            if VoiceState.IDLE not in ALLOWED_TRANSITIONS[self._state]:
                log.warning("Rejected VIKI voice finish from %s", self._state)
                return False
            previous = self._state
            cleanups, self._cleanups = self._cleanups, []
            self._metrics.outcome = outcome
            # Tombstone this session before awaiting cleanup. No callback from
            # it can mutate the active session. Keep the FSM non-IDLE until all
            # old-session hardware owners have finished cleanup.
            self._generation += 1
            self._token = VoiceSessionToken(uuid4().hex, self._generation)

        errors: list[BaseException] = []
        cancelled: asyncio.CancelledError | None = None
        for cleanup in reversed(cleanups):
            try:
                result = cleanup()
                if inspect.isawaitable(result):
                    await result
            except asyncio.CancelledError as exc:
                cancelled = exc
            except Exception as exc:  # cleanup must continue after one failure
                errors.append(exc)
                log.warning("VIKI voice cleanup failed (%s)", type(exc).__name__)
        with self._lock:
            self._state = VoiceState.IDLE
            log.info("VIKI voice state: %s -> %s (cleanup complete)", previous.value, VoiceState.IDLE.value)
            if errors or cancelled:
                self._metrics.error_type = type(errors[0]).__name__ if errors else ""
                if cancelled and not errors:
                    self._metrics.error_type = type(cancelled).__name__
        if cancelled is not None:
            raise cancelled
        return True

    def telemetry(self) -> dict[str, object]:
        """Return content-free structured metrics for the current voice turn."""
        with self._lock:
            return {
                "session_id": self._metrics.session_id,
                "generation": self._metrics.generation,
                "final_state": self._state.value,
                "spans_ms": dict(self._metrics.spans_ms),
                "total_ms": max(0.0, (time.perf_counter() - self._metrics.started_at) * 1000),
                "outcome": self._metrics.outcome,
                "error_type": self._metrics.error_type,
            }

    def _transition_locked(self, target: VoiceState) -> None:
        previous = self._state
        self._state = target
        log.info("VIKI voice state: %s -> %s", previous.value, target.value)


__all__ = [
    "ALLOWED_TRANSITIONS",
    "VoiceSessionToken",
    "VoiceState",
    "VoiceStateController",
    "VoiceTurnMetrics",
]
