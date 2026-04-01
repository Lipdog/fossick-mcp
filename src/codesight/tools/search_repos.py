"""Tool: search_repos — discover GitHub repositories by topic, language, popularity, or trending.

Scope: All of GitHub.
When to use: Finding repos by topic, language, popularity, activity, or trending repos.
"""


from datetime import datetime, timedelta, timezone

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
async def search_repos(
    query: str = "",
    topic: str = "",
    language: str = "",
    trending: bool = False,
    sort: str = "best match",
    order: str = "desc",
    page: int = 1,
    per_page: int = 30,
) -> str:
    """Search for GitHub repositories.

    Supports the full GitHub repository search qualifier syntax:
    ``topic:``, ``stars:>1000``, ``language:``, ``pushed:>2025-01-01``, etc.

    **Trending mode:** Set ``trending=True`` to find repos created in the
    last 7 days, sorted by stars descending.  Combine with ``language``
    to find trending repos in a specific language.

    Args:
        query: GitHub repository search query.  Can be empty when using
            convenience params (topic, language, trending).
        topic: Filter by topic (appended as ``topic:`` qualifier).
        language: Filter by programming language (appended as
            ``language:`` qualifier).
        trending: If True, auto-builds a query for repos created in the
            last 7 days and sorts by stars.
        sort: Sort field -- 'stars', 'forks', 'updated', or 'best match'.
        order: Sort order -- 'asc' or 'desc'.
        page: Page number for paginated results.
        per_page: Number of results per page (max 100).
    """
    try:
        # Build the final query from convenience params
        parts: list[str] = []
        if query:
            parts.append(query)
        if topic:
            parts.append(f"topic:{topic}")
        if language:
            parts.append(f"language:{language}")
        if trending:
            seven_days_ago = (datetime.now(timezone.utc) - timedelta(days=7)).strftime(
                "%Y-%m-%d"
            )
            parts.append(f"created:>{seven_days_ago}")
            sort = "stars"
            order = "desc"

        full_query = " ".join(parts) if parts else "stars:>1000"

        ck = cache_key(
            "search_repos",
            query=full_query,
            sort=sort,
            order=order,
            page=page,
            per_page=per_page,
        )
        cached = await cache.get(ck)
        if cached is not None:
            return cached

        client = get_client()
        result = await client.search_repos(
            full_query, sort=sort, order=order, page=page, per_page=per_page
        )

        items = result.get("items", [])
        total = result.get("total_count", 0)
        lines = [f"**Found {total} repositories** (showing page {page})\n"]
        for item in items:
            name = item.get("full_name", "")
            desc = (item.get("description") or "")[:120]
            stars = item.get("stargazers_count", 0)
            lang = item.get("language") or "—"
            lines.append(f"- **{name}** ({lang}, {stars:,}★) — {desc}")

        hints = generate_hints("search_repos", {}, result)
        output = "\n".join(lines) + format_hints(hints)

        await cache.set(ck, output, ttl=120)
        return output

    except Exception as e:
        raise ToolError(f"Error searching repositories: {e}")
