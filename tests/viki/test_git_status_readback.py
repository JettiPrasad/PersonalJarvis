from viki.kernel.registry import _git_status_success as fmt


def test_clean_tree():
    assert fmt(None, "## main...origin/main\n") == "On main, working tree clean."


def test_untracked_is_not_modified():
    out = fmt(None, "## main...origin/main [ahead 2]\n M a.py\n?? b.txt\n?? c.txt\n")
    assert out == "On main, ahead 2: 1 modified, 2 untracked."
    assert "##" not in out
