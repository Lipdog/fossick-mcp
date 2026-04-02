"""Tool: search_code — full GitHub code search with regex, symbol, and boolean support.

Scope: All of GitHub (200M+ repos), or narrowed to a specific repo/org/path.
When to use: Finding code patterns, implementations, examples across repos or within one repo.
"""


from typing import Annotated

from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from codesight.cache import cache, cache_key
from codesight.github_client import get_client
from codesight.hints import format_hints, generate_hints
from codesight.server import mcp


@mcp.tool(annotations=ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
))
async def search_code(
    query: Annotated[str, Field(description="GitHub code search query. Supports regex (/pattern/), symbol:name, boolean (AND/OR/NOT), content:, exact phrases, and qualifiers like repo:, org:, language:, path:, stars:>N.")],
    repo: Annotated[str, Field(description="Scope to one repository (owner/repo).")] = "",
    language: Annotated[str, Field(description="Filter by programming language.")] = "",
    path: Annotated[str, Field(description="Filter by file path pattern (e.g. src/).")] = "",
    page: Annotated[int, Field(description="Page number for paginated results.")] = 1,
    per_page: Annotated[int, Field(description="Results per page (max 100).")] = 30,
) -> str:
    """Search for code across all of GitHub (200M+ repos), or narrowed to one repo/org/path. Supports the full GitHub code search API: regex (/pattern/), tree-sitter symbol search (symbol:name), boolean operators (AND/OR/NOT), exact phrases, and rich qualifiers. Convenience params repo, language, path are appended as qualifiers automatically. Use this for finding code patterns, implementations, and examples — NOT for finding where a symbol is defined (use find_symbol) or finding usages (use find_references)."""
    try:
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
        lines = [f"**Found {total} code results** (showing page {page})\n"]
        for item in items:
            repo_name = item.get("repository", {}).get("full_name", "")
            file_path = item.get("path", "")
            lines.append(f"- `{repo_name}` — `{file_path}`")
            for match in item.get("text_matches", []):
                fragment = match.get("fragment", "").strip()
                if fragment:
                    for frag_line in fragment.split("\n")[:6]:
                        lines.append(f"    {frag_line}")
                    lines.append("")

        hints = generate_hints("search_code", {"per_page": per_page}, result)
        output = "\n".join(lines) + format_hints(hints)

        await cache.set(ck, output, ttl=120)
        return output

    except Exception as e:
        raise ToolError(f"Error searching code: {e}")
