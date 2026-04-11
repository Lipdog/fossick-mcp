"""search_prs — search pull requests across GitHub."""


from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from codesight.github_client import get_client
from codesight.hints import format_hints, generate_hints
from codesight.server import mcp
from codesight.tools._common import (
    ISSUE_SEARCH_QUALIFIERS,
    ISSUE_SEARCH_REDIRECTS,
    http_error_to_tool_error,
    validate_search_query,
)


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    ),
    # See search_code.py for why structured_output=False.
    structured_output=False,
)
async def search_prs(
    query: Annotated[str, Field(description="Free-text search terms (matched against PR title/body).")] = "",
    repo: Annotated[str, Field(description="Restrict to a repository (owner/repo).")] = "",
    state: Annotated[str, Field(description="Filter by state: open, closed, merged, or all.")] = "all",
    author: Annotated[str, Field(description="Filter by PR author username.")] = "",
    label: Annotated[str, Field(description="Filter by label name.")] = "",
    created: Annotated[str, Field(description="Date filter, e.g. >2025-01-01 or 2025-01-01..2025-06-01.")] = "",
    sort: Annotated[str, Field(description="Sort by: best-match, created, updated, or comments.")] = "best-match",
    page: Annotated[int, Field(description="Result page.")] = 1,
    per_page: Annotated[int, Field(description="Results per page (max 100).")] = 10,
    include_diff: Annotated[bool, Field(description="Fetch changed files for each PR (slower).")] = False,
    include_comments: Annotated[bool, Field(description="Fetch full PR body and review comments (slower).")] = False,
) -> str:
    """Search pull requests in one repo or across all of GitHub. Filter by state (open/closed/merged), author, label, and date range. Optionally fetch changed files (include_diff) or PR body/comments (include_comments) for each result. Use for code archaeology — finding PRs related to a change, feature, or bug. Chain with compare to see diffs or blame to trace authorship. IMPORTANT: this uses GitHub's issues/PR search endpoint, which does NOT support repository-level qualifiers like stars:, forks:, pushed:, topic: or file-level qualifiers like path:, filename:, content:, symbol: — use `search_repos` to locate target repos first, then scope search_prs via `repo:`."""
    try:
        # Pre-flight: the freeform `query` is forwarded to the
        # issues/PR search endpoint, which has its own qualifier set
        # distinct from code-search and repo-search. Catch forbidden
        # qualifiers before GitHub silently matches them as PR
        # title/body content.
        validate_search_query(
            query,
            tool="search_prs",
            allowed=ISSUE_SEARCH_QUALIFIERS,
            redirects=ISSUE_SEARCH_REDIRECTS,
        )

        client = get_client()

        # Build the search query
        parts: list[str] = ["type:pr"]
        if query:
            parts.append(query)
        if repo:
            parts.append(f"repo:{repo}")
        if state == "merged":
            parts.append("is:merged")
        elif state == "open":
            parts.append("is:open")
        elif state == "closed":
            parts.append("is:closed")
            parts.append("is:unmerged")
        # state == "all" — no extra filter
        if author:
            parts.append(f"author:{author}")
        if label:
            parts.append(f"label:{label}")
        if created:
            parts.append(f"created:{created}")

        search_query = " ".join(parts)
        sort_param = sort if sort != "best-match" else "best match"
        result = await client.search_issues(
            search_query, sort=sort_param, page=page, per_page=per_page,
        )

        total = result.get("total_count", 0)
        items = result.get("items", [])

        if total == 0:
            return "No pull requests matched the query."

        lines: list[str] = [
            f"Found {total} PR(s) (showing page {page}):",
            "",
        ]

        for item in items:
            number = item.get("number", "?")
            title = item.get("title", "untitled")
            user = item.get("user", {}).get("login", "unknown")
            pr_state = item.get("state", "unknown")
            html_url = item.get("html_url", "")
            created_at = item.get("created_at", "")
            labels = [lbl.get("name", "") for lbl in item.get("labels", [])]
            pull_request = item.get("pull_request", {})
            merged_at = pull_request.get("merged_at")

            display_state = "merged" if merged_at else pr_state

            lines.append(f"**#{number}** {title}")
            lines.append(
                f"  Author: {user} | State: {display_state} "
                f"| Created: {created_at}"
            )
            if merged_at:
                lines.append(f"  Merged: {merged_at}")
            if labels:
                lines.append(f"  Labels: {', '.join(labels)}")
            lines.append(f"  URL: {html_url}")

            # Extract owner/repo from the URL for follow-up API calls
            repo_full = _repo_from_url(html_url)

            if include_diff and repo_full:
                await _append_diff(client, lines, repo_full, number)

            if include_comments and repo_full:
                await _append_comments(client, lines, repo_full, number)

            lines.append("")

        params = {
            "query": query, "repo": repo, "state": state,
            "author": author, "label": label,
        }
        hints = generate_hints("search_prs", params, result)
        lines.append(format_hints(hints))

        return "\n".join(lines)

    except Exception as e:
        raise http_error_to_tool_error(
            e, tool="search_prs", repo=repo, query=query,
        )


# -- helpers ----------------------------------------------------------------

def _repo_from_url(html_url: str) -> str | None:
    """Extract ``owner/repo`` from a GitHub PR URL."""
    # https://github.com/owner/repo/pull/123
    parts = html_url.split("/")
    if len(parts) >= 5:
        return f"{parts[3]}/{parts[4]}"
    return None


async def _append_diff(
    client, lines: list[str], repo_full: str, number: int,
) -> None:
    """Append changed-file summary to *lines*."""
    try:
        owner, repo_name = repo_full.split("/")
        files = await client.get_pull_files(owner, repo_name, number)
        if files:
            lines.append(f"  Changed files ({len(files)}):")
            for f in files[:20]:
                fname = f.get("filename", "")
                adds = f.get("additions", 0)
                dels = f.get("deletions", 0)
                status = f.get("status", "")
                lines.append(f"    {status}: {fname} (+{adds} -{dels})")
            if len(files) > 20:
                lines.append(f"    ... and {len(files) - 20} more files")
    except Exception:
        lines.append("  (Could not fetch diff)")


async def _append_comments(
    client, lines: list[str], repo_full: str, number: int,
) -> None:
    """Append PR body preview to *lines*."""
    try:
        owner, repo_name = repo_full.split("/")
        pr_detail = await client.get_pull(owner, repo_name, number)
        body = pr_detail.get("body", "") or ""
        if body:
            preview = body[:500]
            if len(body) > 500:
                preview += "..."
            lines.append(f"  Body: {preview}")
    except Exception:
        lines.append("  (Could not fetch comments)")
