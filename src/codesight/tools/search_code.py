"""Tool: search_code — full GitHub code search with regex, symbol, and boolean support.

Scope: All of GitHub (200M+ repos), or narrowed to a specific repo/org/path.
When to use: Finding code patterns, implementations, examples across repos or within one repo.
"""


from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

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
    query: str,
    repo: str = "",
    language: str = "",
    path: str = "",
    page: int = 1,
    per_page: int = 30,
) -> str:
    """Search for code across all of GitHub using the full code search syntax.

    Supports the complete GitHub code search API — no keyword limits, full
    regex, tree-sitter symbol search, boolean operators, and rich qualifiers.

    **Query syntax examples:**
    - Regex:        ``/def process_\\w+/``
    - Symbol:       ``symbol:useState`` (tree-sitter, 20+ languages)
    - Boolean:      ``auth NOT test NOT mock``, ``foo OR bar``
    - Content:      ``content:TODO``
    - Exact phrase: ``"hello world"``
    - Qualifiers you can embed directly in *query*:
      ``repo:owner/name``, ``org:name``, ``language:python``,
      ``path:src/``, ``is:archived``, ``stars:>1000``

    The convenience params *repo*, *language*, and *path* are appended as
    qualifiers automatically so you don't have to embed them in the query
    string.

    Args:
        query: GitHub code search query (see syntax above).
        repo: Scope to a single repository (``owner/repo``).
        language: Filter by programming language (e.g. ``python``).
        path: Filter by file path pattern (e.g. ``src/``).
        page: Page number for paginated results.
        per_page: Number of results per page (max 100).
    """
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
                fragment = match.get("fragment", "").strip().replace("\n", " ")
                if fragment:
                    lines.append(f"  > {fragment[:200]}")

        hints = generate_hints("search_code", {"per_page": per_page}, result)
        output = "\n".join(lines) + format_hints(hints)

        await cache.set(ck, output, ttl=120)
        return output

    except Exception as e:
        raise ToolError(f"Error searching code: {e}")
