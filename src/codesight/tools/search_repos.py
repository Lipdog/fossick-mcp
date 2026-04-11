"""Tool: search_repos — discover GitHub repositories by topic, language, popularity, or trending.

Scope: All of GitHub.
When to use: Finding repos by topic, language, popularity, activity, or trending repos.
"""


from datetime import datetime, timedelta, timezone
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from codesight.cache import cache, cache_key
from codesight.github_client import get_client
from codesight.hints import format_hints, generate_hints
from codesight.server import mcp
from codesight.tools._common import (
    REPO_SEARCH_QUALIFIERS,
    REPO_SEARCH_REDIRECTS,
    http_error_to_tool_error,
    validate_search_query,
)


@mcp.tool(annotations=ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
))
async def search_repos(
    query: Annotated[str, Field(description="Repository search query. Keep short (1-2 terms) — AND logic means more terms = fewer results. Use topic: for ecosystem discovery. Repo-search qualifiers: in:, repo:, user:, org:, size:, followers:, forks:, stars:, created:, pushed:, language:, topic:, license:, is:, mirror:, archived:, template:. File/content qualifiers (path:, filename:, extension:, content:, symbol:) are NOT supported by repo search — use `search_code` for those.")] = "",
    topic: Annotated[str, Field(description="Filter by topic.")] = "",
    language: Annotated[str, Field(description="Filter by programming language.")] = "",
    trending: Annotated[bool, Field(description="If true, find repos created in the last 7 days sorted by stars.")] = False,
    sort: Annotated[str, Field(description="Sort by: stars, forks, updated, or best match.")] = "best match",
    order: Annotated[str, Field(description="Sort order: asc or desc.")] = "desc",
    page: Annotated[int, Field(description="Page number.")] = 1,
    per_page: Annotated[int, Field(description="Results per page (max 100).")] = 30,
) -> str:
    """Search for GitHub repositories across all of GitHub. Supports repo-search qualifiers: in:, repo:, user:, org:, size:, followers:, forks:, stars:, created:, pushed:, language:, topic:, license:, is:archived, is:public, is:private, mirror:, archived:, template:. Trending mode finds repos created in the last 7 days sorted by stars. Query tips: keep queries short (1-2 terms) — GitHub uses AND logic so every added term narrows results toward zero. Use topic: for ecosystem discovery (e.g. topic:ratatui). Use language filter instead of putting the language in the query. To find who uses a library, use search_code instead. NOT for searching code inside repos (use search_code). IMPORTANT: repo search does NOT support file-level qualifiers like path:, filename:, extension:, content:, symbol: — GitHub silently matches them as literal content, giving misleading results with no error. For code/file queries, use `search_code`."""
    try:
        # Pre-flight: reject qualifiers the repo-search endpoint doesn't
        # honor. Without this, e.g. `path:src` in a repo-search query
        # silently matches repo metadata containing the literal text
        # rather than filtering by file path.
        validate_search_query(
            query,
            tool="search_repos",
            allowed=REPO_SEARCH_QUALIFIERS,
            redirects=REPO_SEARCH_REDIRECTS,
        )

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
        raise http_error_to_tool_error(
            e, tool="search_repos", query=query,
        )
