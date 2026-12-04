from jarvis.agent_chat.viki_fast_router import route_obvious_request as r


def test_git_status_mishearings_route():
    for text in ("Check my Github status.", "Check my GITTO status", "check my git hub status"):
        assert getattr(r(text), "capability", None) == "developer.git_status"


def test_bare_github_does_not_route_to_git_status():
    assert getattr(r("check my github"), "capability", None) != "developer.git_status"
