"""Tool: search_code — full GitHub code search with regex, symbol, and boolean support.

Scope: All of GitHub (200M+ repos), or narrowed to a specific repo/org/path.
When to use: Finding code patterns, implementations, examples across repos or within one repo.
"""


from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from codesight.cache import cache, cache_key
from codesight.github_client import get_client
from codesight.hints import format_hints, generate_hints
from codesight.server import mcp
from codesight.tools._common import (
    CODE_SEARCH_QUALIFIERS,
    CODE_SEARCH_REDIRECTS,
    http_error_to_tool_error,
    validate_search_query,
)


@mcp.tool(annotations=ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
))
async def search_code(
    query: Annotated[str, Field(description="GitHub code search query. Supports regex (/pattern/), symbol:name, boolean (AND/OR/NOT), exact phrases. Code-search qualifiers: repo:, org:, user:, path:, language:, content:, symbol:, is:archived, is:fork, is:vendored, is:generated, size:, in:, filename:, extension:. Repository-level filters (stars:, pushed:, forks:, created:, topic:, license:, archived:) are NOT supported by code search — use `search_repos` for those.")],
    repo: Annotated[str, Field(description="Scope to one repository (owner/repo).")] = "",
    language: Annotated[str, Field(description="Filter by programming language.")] = "",
    path: Annotated[str, Field(description="Filter by file path pattern (e.g. src/).")] = "",
    page: Annotated[int, Field(description="Page number for paginated results.")] = 1,
    per_page: Annotated[int, Field(description="Results per page (max 100).")] = 30,
    context_lines: Annotated[int, Field(description="Max lines of code context per match (default 10).")] = 10,
) -> str:
    """Search for code across all of GitHub (200M+ repos), or narrowed to one repo/org/path. Supports regex (/pattern/), tree-sitter symbol search (symbol:name), boolean operators (AND/OR/NOT), exact phrases, and code-search qualifiers: repo:, org:, user:, path:, language:, content:, symbol:, is:archived, is:fork, is:vendored, is:generated, size:, in:file, in:path, filename:, extension:. Convenience params repo, language, path are appended as qualifiers automatically. Use this for finding code patterns, implementations, and examples. Also useful for discovering who uses a library (search for the import/crate name across GitHub). NOT for finding where a symbol is defined (use find_symbol) or finding usages within one repo (use find_references). IMPORTANT: GitHub's code-search endpoint does NOT support repository-level qualifiers like stars:, pushed:, forks:, created:, topic:, license:, archived: — GitHub silently matches them as literal file content, giving wrong results with no error. For popularity-filtered discovery, use `search_repos` instead."""
    try:
        # Pre-flight: reject qualifiers that GitHub code search would
        # silently match as literal content. Without this, `stars:>100`
        # returns files whose source contains that string rather than
        # filtering by popularity — an opaque, wrong-results failure.
        validate_search_query(
            query,
            tool="search_code",
            allowed=CODE_SEARCH_QUALIFIERS,
            redirects=CODE_SEARCH_REDIRECTS,
        )

        # Build final query by appending convenience qualifiers
        parts = [query]
        if repo:
            parts.append(f"repo:{repo}")
        if language:
            parts.append(f"language:{language}")
        if path:
            parts.append(f"path:{path}")
        full_query = " ".join(parts)

        ck = cache_key("search_code", query=full_query, page=page, per_page=per_page)
        cached = await cache.get(ck)
        if cached is not None:
            return cached

        client = get_client()
        result = await client.search_code(full_query, page=page, per_page=per_page)

        items = result.get("items", [])
        total = result.get("total_count", 0)
        max_lines = max(1, min(context_lines, 30))
        lines = [f"**Found {total} code results** (showing page {page})\n"]
        for item in items:
            repo_name = item.get("repository", {}).get("full_name", "")
            repo_desc = (item.get("repository", {}).get("description") or "")[:100]
            repo_stars = item.get("repository", {}).get("stargazers_count", 0)
            file_path = item.get("path", "")
            html_url = item.get("html_url", "")

            header = f"**{repo_name}** ({repo_stars:,}★) — `{file_path}`"
            if repo_desc:
                header += f"\n  {repo_desc}"
            if html_url:
                header += f"\n  {html_url}"
            lines.append(header)

            for match in item.get("text_matches", []):
                fragment = match.get("fragment", "").strip()
                if fragment:
                    for frag_line in fragment.split("\n")[:max_lines]:
                        lines.append(f"    {frag_line}")
                    lines.append("")

        hints = generate_hints("search_code", {"per_page": per_page}, result)
        output = "\n".join(lines) + format_hints(hints)

        await cache.set(ck, output, ttl=120)
        return output

    except Exception as e:
        raise http_error_to_tool_error(
            e, tool="search_code", repo=repo, query=query,
        )
