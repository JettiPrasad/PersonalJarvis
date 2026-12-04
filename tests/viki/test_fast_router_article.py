from jarvis.agent_chat.viki_fast_router import route_obvious_request as r


def test_article_before_search_still_routes():
    for text in ("open chrome and a search for dogs", "open chrome then the search for dogs"):
        assert getattr(r(text), "capability", None) == "browser.search"
