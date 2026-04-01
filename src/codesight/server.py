"""FastMCP server definition for codesight."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server.fastmcp import FastMCP


@asynccontextmanager
async def _lifespan(server: FastMCP) -> AsyncIterator[dict]:
    """Manage the httpx client lifecycle."""
    from codesight.github_client import get_client
    client = get_client()
    try:
        yield {"github_client": client}
    finally:
        await client.close()

_INSTRUCTIONS = (
    "Codesight provides code intelligence across all of GitHub (200M+ repos). "
    "Use it to discover libraries, find real-world implementation patterns, "
    "search code, understand codebases, and trace code history. "
    "Tool selection: "
    "1. Use 'search_code' for finding code patterns, implementations, and examples — "
    "supports full GitHub search syntax with repo:, language:, path: qualifiers and boolean AND/OR/NOT. "
    "2. Use 'search_repos' for discovering repositories by topic, stars, language, or trending. "
    "3. Use 'find_symbol' for goto-definition (where is X defined?) and 'find_references' for finding usages. "
    "4. Use 'repo_tree' then 'get_file' to explore and read code. "
    "5. Use 'blame', 'compare', and 'search_prs' for code archaeology — understanding who changed what, when, and why. "
    "6. Use 'list_tags' to see versions and releases. "
    "7. Use 'search_packages' for PyPI/npm lookups. "
    "Usage guidance: "
    "Use the convenience params (repo, language, path) instead of embedding qualifiers in the query string. "
    "Use pagination — results default to page 1, request more with page=2. "
    "Chain tools: search_code → get_file → blame → search_prs for full context."
)

mcp = FastMCP("codesight", instructions=_INSTRUCTIONS, lifespan=_lifespan)

# Import tool modules to trigger @mcp.tool() registration
from codesight.tools import (  # noqa: F401, E402
    blame,
    compare,
    find_references,
    find_symbol,
    get_file,
    list_tags,
    repo_tree,
    search_code,
    search_packages,
    search_prs,
    search_repos,
)
