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
    """Discover GitHub repositories — the entry point when you need a ranked list of candidate repos you don't already know by name. Returns per-result: name, full description, topics, primary language, star count, last-push date, license (if set), homepage (if set), and archived status.

    Three real jobs this tool is good at:
      1. Find popular projects in an ecosystem (library, framework, server, integration — any kind of repo) ranked by stars/activity
      2. Surface trending repos (set trending=True for repos created in the last 7 days)
      3. Disambiguate a name the user mentioned by fetching its metadata in one hop

    Query sharpness — most→least noisy:
      • `topic:X` — self-assigned tags. Noisy for umbrella terms (e.g. `topic:mcp` returns opportunistic taggers like n8n). Sharp for tight niches (`topic:ratatui`).
      • `in:readme "phrase"` — matches any mention in the README. Medium.
      • `in:description "phrase"` — matches only repos whose short description contains the phrase. SHARPEST signal: the owner wrote those words deliberately. Prefer this for questions like "popular MCP servers" → `in:description "MCP server" language:python stars:>N`.

    Other tips: keep queries short (GitHub uses AND logic — more terms = fewer results). Use the `language` filter instead of putting the language in the query. Use `archived:false` to exclude abandoned repos. Use `pushed:>YYYY-MM-DD` to filter by activity.

    NOT for: searching code inside repos (use `search_code`), fetching a repo you already know by name (use `get_file`/`repo_tree`), or authoritative library popularity (stars measure social reach, not usage — check package registries via `search_packages`).

    IMPORTANT: repo search does NOT support file-level qualifiers like path:, filename:, extension:, content:, symbol: — GitHub silently matches them as literal content, giving misleading results with no error. Use `search_code` for those.
    """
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
        lines = [f"**Found {total} repositories** (showing page {page})", ""]
        for item in items:
            name = item.get("full_name", "")
            desc = (item.get("description") or "").strip()
            stars = item.get("stargazers_count", 0)
            lang = item.get("language") or "—"
            # YYYY-MM-DD slice of the ISO-8601 pushed_at timestamp; the
            # full timestamp is overkill for a listing and date alone
            # is enough signal to tell active from abandoned.
            pushed = (item.get("pushed_at") or "")[:10]
            archived = bool(item.get("archived"))
            topics = item.get("topics") or []
            # GitHub returns license as a nested object; spdx_id is the
            # short form (MIT, Apache-2.0). "NOASSERTION" means GitHub
            # couldn't detect a license — treat as absent rather than
            # cluttering the output.
            license_obj = item.get("license") or {}
            license_id = (
                license_obj.get("spdx_id") if isinstance(license_obj, dict) else None
            )
            if license_id == "NOASSERTION":
                license_id = None
            homepage = (item.get("homepage") or "").strip()

            header = f"**{name}** · {lang} · {stars:,}★"
            if pushed:
                header += f" · pushed {pushed}"
            if archived:
                header += " · archived"
            lines.append(header)

            if desc:
                lines.append(f"  {desc}")

            meta_parts: list[str] = []
            if topics:
                meta_parts.append(f"Topics: {', '.join(topics)}")
            if license_id:
                meta_parts.append(f"License: {license_id}")
            if homepage:
                meta_parts.append(f"Homepage: {homepage}")
            if meta_parts:
                lines.append(f"  {' · '.join(meta_parts)}")

            lines.append("")

        hints = generate_hints("search_repos", {}, result)
        output = "\n".join(lines) + format_hints(hints)

        await cache.set(ck, output, ttl=120)
        return output

    except Exception as e:
        raise http_error_to_tool_error(
            e, tool="search_repos", query=query,
        )
