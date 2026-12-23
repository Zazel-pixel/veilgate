import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import check_docs  # noqa: E402


def test_slug_matches_github_anchors():
    assert check_docs.slug("What the administrator must do") == "what-the-administrator-must-do"
    assert (
        check_docs.slug("Claude Code mod, hooks and clients") == "claude-code-mod-hooks-and-clients"
    )
    assert check_docs.slug("Phase 0: `docs` agree") == "phase-0-docs-agree"


def test_documents_agree_with_code():
    assert check_docs.check_settings() + check_docs.check_links() == []
