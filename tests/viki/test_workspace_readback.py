from jarvis.agent_chat.viki_fast_router import route_obvious_request as route
from viki.kernel.registry import _workspace_success as fmt


def test_workspace_phrasings_route():
    for t in ("what files are in my workspace", "what is in my workspace", "show me my workspace files"):
        r = route(t)
        assert r is not None and r.capability == "filesystem.list_workspace"
    assert route("what files are in my kitchen") is None


def test_workspace_readback():
    assert fmt(None, ".config\nnotes.txt\n") == "2 entries: notes.txt."
    assert fmt(None, "a\nb\n[truncated]") == "2+ entries: a, b."
    assert fmt(None, "") == "The workspace is empty."
