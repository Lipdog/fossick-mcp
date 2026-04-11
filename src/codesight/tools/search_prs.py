"""search_prs — rich pull request search with per-PR enrichment."""


import asyncio
import math
from typing import Annotated, Any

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


# Short codes for GitHub's file-change status values, matching the
# convention used by `compare` so the two tools' output is visually
# consistent: a reader who recognizes `M src/foo.py (+12 -3)` in
# compare output parses it the same way here.
_STATUS_SHORT: dict[str, str] = {
    "added": "A",
    "removed": "D",
    "modified": "M",
    "renamed": "R",
    "copied": "C",
    "changed": "~",
    "unchanged": "=",
}

# Display caps. Defaults are tuned so a typical per_page=10 result
# set fits in 3-5k tokens while still showing enough signal per PR
# to drive a decisive next call (compare, get_file, blame).
_BODY_PREVIEW_CHARS = 300          # truncation window for PR bodies
_TOP_FILES_DEFAULT = 5             # files in the default view
_FILES_WITH_PATCHES = 20           # files when include_diff=True
_PATCH_LINES_PER_FILE = 30         # patch lines per file with patches
_MAX_ENRICH = 30                   # parallel detail+files burst cap


# -- helpers ----------------------------------------------------------------


def _parse_pr_url(html_url: str) -> tuple[str, str, int] | None:
    """Extract `(owner, repo, pr_number)` from a GitHub PR URL.

    Handles the canonical shape `https://github.com/owner/repo/pull/123`.
    Returns None for anything that doesn't look like a PR URL so the
    caller can skip enrichment gracefully.
    """
    parts = html_url.split("/")
    if len(parts) < 7:
        return None
    try:
        return parts[3], parts[4], int(parts[6])
    except (ValueError, IndexError):
        return None


def _short_date(iso: str) -> str:
    """Extract the YYYY-MM-DD prefix from a GitHub ISO-8601 timestamp."""
    if not iso:
        return ""
    return iso.split("T")[0]


def _format_state(item: dict[str, Any], detail: dict[str, Any]) -> str:
    """Return a human-readable state label for the PR header line.

    Differentiates merged / open / draft / closed-unmerged. GitHub's
    search API returns only `state: "open" | "closed"` and exposes
    merge status via `pull_request.merged_at`; we combine the two
    plus `detail.draft` to land on the specific state a reader
    cares about.
    """
    merged_at = item.get("pull_request", {}).get("merged_at")
    state = item.get("state", "unknown")
    draft = bool(detail.get("draft", False))

    if merged_at:
        return f"merged {_short_date(merged_at)}"
    if state == "open":
        return "draft" if draft else "open"
    closed_at = item.get("closed_at", "")
    return f"closed (unmerged) {_short_date(closed_at)}"


def _format_body_preview(
    body: str, include_comments: bool,
) -> list[str]:
    """Render the PR body as indented lines, capped at
    `_BODY_PREVIEW_CHARS` by default with an actionable truncation
    signal. `include_comments=True` returns the full body unchanged.

    Truncation cuts at the last word boundary within a small
    tolerance so previews don't slice words in half. The trailing
    `(N more chars — use include_comments=true for full body)`
    tells the reader exactly how much was dropped and how to get
    it back.
    """
    if not body:
        return []
    body = body.strip()
    if include_comments or len(body) <= _BODY_PREVIEW_CHARS:
        return [f"  {ln}" for ln in body.split("\n")]
    preview = body[:_BODY_PREVIEW_CHARS]
    cut = preview.rfind(" ")
    if cut > _BODY_PREVIEW_CHARS - 50:
        preview = preview[:cut]
    more = len(body) - len(preview)
    preview_lines = [f"  {ln}" for ln in preview.split("\n")]
    preview_lines[-1] = preview_lines[-1] + "..."
    preview_lines.append(
        f"  ({more} more chars — use include_comments=true for full body)"
    )
    return preview_lines


async def _enrich_pr(
    client: Any, item: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, Any]] | None]:
    """Fire parallel `get_pull` + `get_pull_files` for one search hit.

    Returns `(item, detail, files)`. Either enrichment result may be
    None on fetch failure — the renderer falls back to the shallow
    search-item view for that PR, which still shows title, author,
    state, labels, and URL. One bad PR never breaks the whole
    response.
    """
    parsed = _parse_pr_url(item.get("html_url", ""))
    if not parsed:
        return item, None, None
    owner, repo_name, number = parsed
    results = await asyncio.gather(
        client.get_pull(owner, repo_name, number),
        client.get_pull_files(owner, repo_name, number),
        return_exceptions=True,
    )
    detail = results[0] if not isinstance(results[0], BaseException) else None
    files = results[1] if not isinstance(results[1], BaseException) else None
    # get_pull_files returns a list; guard against unexpected shapes.
    if files is not None and not isinstance(files, list):
        files = None
    if detail is not None and not isinstance(detail, dict):
        detail = None
    return item, detail, files


def _format_pr(
    item: dict[str, Any],
    detail: dict[str, Any] | None,
    files: list[dict[str, Any]] | None,
    include_diff: bool,
    include_comments: bool,
) -> list[str]:
    """Render one PR as a dense multi-line block. See the module
    docstring on find_symbol.py for the "dense markdown, semantic
    fields, truncation signals, actionable chain targets" format
    principles this follows."""
    lines: list[str] = []

    number = item.get("number", "?")
    title = item.get("title", "untitled")
    author = item.get("user", {}).get("login", "unknown")
    html_url = item.get("html_url", "")

    # Title line — bold number + title. Single line always.
    lines.append(f"**#{number}** {title}")

    # Meta line — the "what / who / when / how big" summary.
    if detail:
        state_str = _format_state(item, detail)
        additions = detail.get("additions", 0)
        deletions = detail.get("deletions", 0)
        changed_files = detail.get("changed_files", 0)
        # Combine issue-conversation comments with inline review
        # comments for a single "how much discussion did this get"
        # metric. GitHub counts them in separate fields.
        comments_count = (
            item.get("comments", 0)
            + detail.get("review_comments", 0)
        )

        file_word = "file" if changed_files == 1 else "files"
        meta_parts = [
            state_str,
            f"by @{author}",
            f"+{additions} −{deletions} across {changed_files} {file_word}",
        ]
        if comments_count:
            c_word = "comment" if comments_count == 1 else "comments"
            meta_parts.append(f"{comments_count} {c_word}")
        # Show "opened" date only when the PR isn't merged, so the
        # merged/opened dates don't both show on merged PRs (merge
        # date is more decision-relevant).
        if not detail.get("merged_at"):
            created_at = item.get("created_at", "")
            if created_at:
                meta_parts.append(f"opened {_short_date(created_at)}")

        lines.append("  " + " · ".join(meta_parts))

        # Branch row — source → target. Skipped when either ref is
        # missing (fork-deleted PRs have this case).
        head_ref = detail.get("head", {}).get("ref", "") or ""
        base_ref = detail.get("base", {}).get("ref", "") or ""
        if head_ref and base_ref:
            lines.append(f"  branch: {head_ref} → {base_ref}")
    else:
        # Enrichment failed — fall back to search-result-only data.
        # Still useful: state, author, date, labels, URL.
        pr_meta = item.get("pull_request") or {}
        merged_at = pr_meta.get("merged_at")
        state = item.get("state", "unknown")
        if merged_at:
            state_str = f"merged {_short_date(merged_at)}"
        else:
            state_str = state
        opened = _short_date(item.get("created_at", ""))
        lines.append(
            f"  {state_str} · by @{author}"
            + (f" · opened {opened}" if opened else "")
        )
        lines.append("  (detail fetch failed — showing search-index data only)")

    # Labels — single comma-separated line, skipped when empty.
    labels = [
        lbl.get("name", "")
        for lbl in item.get("labels", [])
        if lbl.get("name")
    ]
    if labels:
        lines.append(f"  labels: {', '.join(labels)}")

    # URL — always last of the metadata block so the reader can jump
    # directly to GitHub with one click.
    if html_url:
        lines.append(f"  {html_url}")

    # Body preview — blank line above so the prose reads as its own
    # visual unit distinct from the metadata block.
    body = ""
    if detail:
        body = detail.get("body") or ""
    if not body:
        body = item.get("body") or ""
    if body:
        body_lines = _format_body_preview(body, include_comments)
        if body_lines:
            lines.append("")
            lines.extend(body_lines)

    # File changes — top N by churn.
    if files:
        files_sorted = sorted(
            files,
            key=lambda f: -(
                f.get("additions", 0) + f.get("deletions", 0)
            ),
        )
        total_files = len(files_sorted)
        file_cap = (
            _FILES_WITH_PATCHES if include_diff else _TOP_FILES_DEFAULT
        )
        shown = min(total_files, file_cap)

        lines.append("")
        if include_diff:
            lines.append(
                f"  Files changed ({shown} of {total_files} — sorted by churn):"
            )
        else:
            lines.append(
                f"  Top files by churn ({shown} of {total_files}):"
            )

        for f in files_sorted[:file_cap]:
            fname = f.get("filename", "")
            fstatus = _STATUS_SHORT.get(f.get("status", ""), "?")
            adds = f.get("additions", 0)
            dels = f.get("deletions", 0)
            lines.append(f"    {fstatus}  {fname}  (+{adds} −{dels})")

            if include_diff:
                patch = f.get("patch", "")
                if not patch:
                    lines.append(
                        "        (no patch — binary or oversize file)"
                    )
                    continue
                patch_lines = patch.split("\n")
                for pl in patch_lines[:_PATCH_LINES_PER_FILE]:
                    lines.append(f"        {pl}")
                if len(patch_lines) > _PATCH_LINES_PER_FILE:
                    more = len(patch_lines) - _PATCH_LINES_PER_FILE
                    lines.append(
                        f"        ... ({more} more patch lines)"
                    )

        if total_files > file_cap:
            remaining = total_files - file_cap
            file_word = "file" if remaining == 1 else "files"
            if include_diff:
                lines.append(f"    ... and {remaining} more {file_word}")
            else:
                lines.append(
                    f"    ... and {remaining} more {file_word} "
                    f"(use include_diff=true for patches or "
                    f"`compare` for the full diff)"
                )
    elif detail is not None:
        # detail succeeded, files failed — note it so the reader
        # knows why the changed-files block is missing.
        lines.append("")
        lines.append("  (changed-files fetch failed)")

    return lines


# -- entry point ------------------------------------------------------------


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
    state: Annotated[str, Field(description="Filter by state: open, closed, merged, draft, or all.")] = "all",
    author: Annotated[str, Field(description="Filter by PR author username.")] = "",
    label: Annotated[str, Field(description="Filter by label name.")] = "",
    created: Annotated[str, Field(description="Date filter, e.g. >2025-01-01 or 2025-01-01..2025-06-01.")] = "",
    sort: Annotated[str, Field(description="Sort by: best-match (default), created, updated, comments, reactions, or interactions.")] = "best-match",
    page: Annotated[int, Field(description="Result page.")] = 1,
    per_page: Annotated[int, Field(description="Results per page (max 100). Each result costs 2 parallel detail fetches; keep small for responsive discovery.")] = 10,
    include_diff: Annotated[bool, Field(description="Include truncated patch content under each changed file (top 20 files, 30 patch lines each). Default off keeps the summary compact; enable only when you need line-level change detail.")] = False,
    include_comments: Annotated[bool, Field(description="Show the full PR body instead of a 300-char preview. Default off keeps the PR list readable; enable for deep dives on a single PR by combining with per_page=1 or tight filters.")] = False,
) -> str:
    """Search pull requests in one repo or across all of GitHub, with
    per-PR enrichment showing state, branch, stats, labels, body
    preview, and top changed files by churn in the default view.

    Default output per PR:
      * Title and number
      * Merged/open/draft/closed state with date
      * Author, +additions/-deletions, changed file count, comment count
      * Source → target branch
      * Labels
      * URL for direct drill-through
      * Body preview (capped at 300 chars with truncation signal)
      * Top 5 files by churn (additions + deletions desc) with A/M/D/R/C
        status codes and per-file +/- counts

    This fits a typical per_page=10 result in ~3-5k tokens while
    giving the caller enough signal per PR to decide whether to drill
    in with `compare` (full diff), `get_file` (changed file at head),
    or `blame` (authorship for a specific line).

    Opt-in deep-dive parameters:
      * `include_diff=True` — expand the file list to 20 files with
        up to 30 patch lines each. Use when you need line-level
        change detail that the summary doesn't give you.
      * `include_comments=True` — show the full PR body instead of a
        truncated preview. Combine with per_page=1 for a deep read
        on a single PR.

    Filters: `state` (open/closed/merged/draft/all), `author`,
    `label`, `created` (date range), plus free-text `query` matched
    against title/body. Sort by `best-match`, `created`, `updated`,
    `comments`, `reactions`, or `interactions`.

    Chain targets for each result:
      * `compare(repo, base=<target_branch>, head=<source_branch>)` —
        full diff, same structure as the PR
      * `get_file(repo, path=<top_file>, ref=<source_branch>)` —
        read a specific changed file at head
      * `blame(repo, path=<top_file>, ref=<source_branch>)` —
        authorship for a line in a changed file

    IMPORTANT: this uses GitHub's issues/PR search endpoint, which
    does NOT support repository-level qualifiers like stars:, forks:,
    pushed:, topic: or file-level qualifiers like path:, filename:,
    content:, symbol: — use `search_repos` to locate target repos
    first, then scope search_prs via `repo:`.
    """
    try:
        validate_search_query(
            query,
            tool="search_prs",
            allowed=ISSUE_SEARCH_QUALIFIERS,
            redirects=ISSUE_SEARCH_REDIRECTS,
        )

        client = get_client()

        # -- Build the search query -------------------------------------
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
        elif state == "draft":
            parts.append("is:open")
            parts.append("draft:true")
        # state == "all" — no extra state filter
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
            repo_desc = f" in `{repo}`" if repo else ""
            return (
                f"No pull requests matched{repo_desc}.\n\n"
                f"Query was: `{search_query}`\n\n"
                "Next steps:\n"
                "- Drop filters and retry (state, label, author, created)\n"
                "- Widen the query text — fewer terms means more matches\n"
                "- `search_repos` to find other candidate repos if the "
                "scope is wrong\n"
                "- `search_code` for finding related code changes when "
                "no matching PR exists"
            )

        # -- Parallel per-PR enrichment --------------------------------
        # Cap the enrichment burst at _MAX_ENRICH to keep the parallel
        # call count predictable. If per_page exceeds the cap, the
        # remaining PRs get the shallow search-item view; the reader
        # sees which PRs were enriched via the per-row detail.
        enrich_targets = items[:_MAX_ENRICH]
        enriched: list[
            tuple[
                dict[str, Any],
                dict[str, Any] | None,
                list[dict[str, Any]] | None,
            ]
        ] = list(
            await asyncio.gather(
                *(_enrich_pr(client, item) for item in enrich_targets),
            )
        )
        # Shallow-only rows for anything past the cap — rare but
        # handled for completeness.
        for item in items[_MAX_ENRICH:]:
            enriched.append((item, None, None))

        # -- Pagination frame ------------------------------------------
        total_pages = max(1, math.ceil(total / per_page)) if per_page else 1
        query_desc = f"`{query}`" if query else "your filters"
        repo_desc = f" in `{repo}`" if repo else ""
        header_line = (
            f"**Found {total} PRs matching {query_desc}{repo_desc}** — "
            f"sort={sort}, showing {len(items)} on page {page} of {total_pages}"
        )
        if total > per_page:
            header_line += " (use page=N for more)"

        lines: list[str] = [header_line, ""]

        # Render each PR with a blank line separator so the dense rows
        # remain scannable.
        for item, detail, files in enriched:
            pr_lines = _format_pr(
                item, detail, files, include_diff, include_comments,
            )
            lines.extend(pr_lines)
            lines.append("")

        # -- Hints -----------------------------------------------------
        hint_params = {
            "query": query, "repo": repo, "state": state,
            "author": author, "label": label,
        }
        hints = generate_hints("search_prs", hint_params, result)
        lines.append(format_hints(hints))

        return "\n".join(lines)

    except Exception as e:
        raise http_error_to_tool_error(
            e, tool="search_prs", repo=repo, query=query,
        )
