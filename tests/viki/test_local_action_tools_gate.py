from types import SimpleNamespace as N
from unittest.mock import MagicMock

from jarvis.brain.factory import _load_local_action_tools as load


def _tools():
    return load(bus=MagicMock(), harness_manager=MagicMock(), config=N(harness=N(max_output_chars=100)))


def test_harness_dispatch_absent_when_viki_enabled(monkeypatch):
    monkeypatch.setenv("JARVIS_VIKI_ENABLED", "1")
    assert "dispatch_to_harness" not in _tools()


def test_harness_dispatch_present_when_viki_disabled(monkeypatch):
    monkeypatch.delenv("JARVIS_VIKI_ENABLED", raising=False)
    assert "dispatch_to_harness" in _tools()
