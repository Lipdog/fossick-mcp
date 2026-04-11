"""Layer C: live integration smoke tests — one per tool.

Hits real GitHub via mcp.call_tool (exercises the full schema/registration
path). Pinned against an immutable tag so content assertions are stable.

Skipped automatically when no GitHub token is resolvable.
"""

import pytest

from codesight.server import mcp

from .helpers import (
    PINNED_REF,
    PINNED_REF_HEAD,
    PINNED_REPO_FULL,
    text_of,
)

pytestmark = pytest.mark.live


async def _call(name: str, args: dict) -> str:
    result = await mcp.call_tool(name, args)
    text = text_of(result)
    assert text, f"{name} returned empty text"
    return text


# -- search_code -------------------------------------------------------------


async def test_search_code_smoke():
    text = await _call("search_code", {
        "query": "FastMCP",
        "repo": PINNED_REPO_FULL,
        "per_page": 5,
    })
    # Should mention finding results and include the repo name.
    assert "Found" in text or "result" in text.lower()


# -- search_repos ------------------------------------------------------------


async def test_search_repos_smoke():
    text = await _call("search_repos", {
        "query": "modelcontextprotocol python-sdk",
        "per_page": 5,
    })
    assert "python-sdk" in text


# -- get_file ----------------------------------------------------------------


async def test_get_file_smoke():
    text = await _call("get_file", {
        "repo": PINNED_REPO_FULL,
        "path": "README.md",
        "ref": PINNED_REF,
    })
    # Verified content in v1.14.0 README
    assert "Model Context Protocol" in text


# -- repo_tree ---------------------------------------------------------------


async def test_repo_tree_smoke():
    text = await _call("repo_tree", {
        "repo": PINNED_REPO_FULL,
        "ref": PINNED_REF,
    })
    assert "README.md" in text


# -- find_symbol -------------------------------------------------------------


async def test_find_symbol_smoke():
    text = await _call("find_symbol", {
        "name": "FastMCP",
        "repo": PINNED_REPO_FULL,
    })
    # Loose — just proves the tool runs and returns formatted output
    assert len(text) > 20


# -- find_references ---------------------------------------------------------


async def test_find_references_smoke():
    text = await _call("find_references", {
        "symbol": "FastMCP",
        "repo": PINNED_REPO_FULL,
    })
    assert len(text) > 20


# -- search_prs --------------------------------------------------------------


async def test_search_prs_smoke():
    # User suspects this tool is broken — the test is the diagnostic.
    text = await _call("search_prs", {
        "repo": PINNED_REPO_FULL,
        "state": "closed",
        "per_page": 3,
    })
    assert len(text) > 20


async def test_search_prs_merged_state_smoke():
    text = await _call("search_prs", {
        "repo": PINNED_REPO_FULL,
        "state": "merged",
        "per_page": 3,
    })
    assert len(text) > 20


# -- blame -------------------------------------------------------------------


async def test_blame_smoke():
    text = await _call("blame", {
        "repo": PINNED_REPO_FULL,
        "path": "README.md",
        "ref": PINNED_REF,
    })
    # SHA-grouped format: summary line with commit/range/line totals,
    # per-commit "Lines:" prefix, and at least one known commit from
    # the pinned v1.14.0 README (Justin Spahr-Summers authored the
    # "Update README title" commit that owns line 1).
    assert "commits touched" in text
    assert "ranges across" in text
    assert "blamed lines" in text
    assert "Lines:" in text
    assert "Justin Spahr-Summers" in text


# -- compare -----------------------------------------------------------------


async def test_compare_smoke():
    text = await _call("compare", {
        "repo": PINNED_REPO_FULL,
        "base": PINNED_REF,
        "head": PINNED_REF_HEAD,
    })
    # Default summary mode: consolidated Status line, Commits section,
    # Files changed section with churn-sorted hint, and NO raw patch
    # content (the "@@" hunk marker of a unified diff).
    assert "Status:" in text
    assert "**Commits**" in text
    assert "**Files changed**" in text
    assert "sorted by churn" in text
    assert "@@" not in text, (
        "Default compare mode should not include raw patch content; "
        "patches must be opt-in via include_patches=True"
    )


async def test_compare_with_patches_smoke():
    text = await _call("compare", {
        "repo": PINNED_REPO_FULL,
        "base": PINNED_REF,
        "head": PINNED_REF_HEAD,
        "include_patches": True,
    })
    # include_patches=True should surface raw hunk content, evidenced
    # by at least one "@@" hunk header somewhere in the output.
    assert "**Files changed**" in text
    assert "@@" in text, "include_patches=True should surface raw hunk content"


# -- list_tags ---------------------------------------------------------------


async def test_list_tags_smoke():
    text = await _call("list_tags", {
        "repo": PINNED_REPO_FULL,
        "per_page": 20,
    })
    # Confirmed tag must show up in the list
    assert PINNED_REF in text


# -- search_packages ---------------------------------------------------------


async def test_search_packages_pypi_smoke():
    text = await _call("search_packages", {
        "name": "mcp",
        "ecosystem": "pypi",
    })
    assert "mcp" in text.lower()
