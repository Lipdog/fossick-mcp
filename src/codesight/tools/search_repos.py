"""Tool: search_repos — discover GitHub repositories by topic, language, popularity, or trending.

Scope: All of GitHub.
When to use: Finding repos by topic, language, popularity, activity, or trending repos.
"""


import asyncio
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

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


def _build_full_query(
    base: str, topic: str, language: str, trending: bool,
) -> str:
    """Assemble a final GitHub repo-search query string.

    Convenience params (`topic`, `language`, `trending`) are appended as
    qualifiers to each sub-query — in multi-query mode, they apply
    uniformly across every phrasing so filters like `language:python`
    behave consistently regardless of which phrasing matched.
    """
    parts: list[str] = []
    if base:
        parts.append(base)
    if topic:
        parts.append(f"topic:{topic}")
    if language:
        parts.append(f"language:{language}")
    if trending:
        seven_days_ago = (
            datetime.now(timezone.utc) - timedelta(days=7)
        ).strftime("%Y-%m-%d")
        parts.append(f"created:>{seven_days_ago}")
    return " ".join(parts) if parts else "stars:>1000"


def _merge_subquery_results(
    query_labels: list[str],
    sub_results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge per-sub-query result dicts into a deduped, ranked list.

    Returns a list of entries, each shaped as
    ``{"item": <github_repo_dict>, "matched_by": [<label>, ...]}``,
    ordered by match-count descending then star-count descending.

    Merge invariants:
      - Repos are deduped by `full_name`.
      - A repo's `matched_by` list preserves the *first-seen order*
        of labels that surfaced it, so the per-result annotation in
        the final output is deterministic.
      - Empty-string labels (the fallback-default-query path) are
        not added to `matched_by` so they don't clutter the
        ``Found via:`` line when the caller passed no real phrasings.
      - Duplicate labels from the same sub-query don't double-count
        (defensive — shouldn't happen in practice).

    Ranking: repos matched by more phrasings float above repos
    matched by fewer, with stars breaking ties. This is the
    robustness signal — an option found by every phrasing in a
    shortlisting run is more confidently in-scope than one found by
    only the narrowest phrasing.
    """
    merged: dict[str, dict[str, Any]] = {}
    for label, sub in zip(query_labels, sub_results):
        for item in sub.get("items", []):
            name = item.get("full_name", "")
            if not name:
                continue
            entry = merged.get(name)
            if entry is None:
                merged[name] = {
                    "item": item,
                    "matched_by": [label] if label else [],
                }
            elif label and label not in entry["matched_by"]:
                entry["matched_by"].append(label)

    return sorted(
        merged.values(),
        key=lambda e: (
            -len(e["matched_by"]),
            -(e["item"].get("stargazers_count", 0)),
        ),
    )


def _format_repo(
    item: dict[str, Any],
    lines: list[str],
    *,
    matched_by: list[str] | None = None,
    total_queries: int = 1,
) -> None:
    """Append the multi-line block for one repo to *lines*.

    In single-query mode (`matched_by is None`) the block is the base
    header + description + metadata. In multi-query mode it adds two
    extra annotations: a `matched K/N` suffix on the header so the
    caller can tell at a glance whether a candidate was found by every
    phrasing (robust) or by just one (phrase-fragile, easy to miss),
    and a `Found via:` line naming the specific phrasings that
    surfaced it — useful for self-correction on future shortlisting
    runs.
    """
    name = item.get("full_name", "")
    desc = (item.get("description") or "").strip()
    stars = item.get("stargazers_count", 0)
    lang = item.get("language") or "—"
    # YYYY-MM-DD slice of the ISO-8601 pushed_at timestamp; the full
    # timestamp is overkill for a listing and date alone is enough
    # signal to tell active from abandoned.
    pushed = (item.get("pushed_at") or "")[:10]
    archived = bool(item.get("archived"))
    topics = item.get("topics") or []
    # GitHub returns license as a nested object; spdx_id is the short
    # form (MIT, Apache-2.0). "NOASSERTION" means GitHub couldn't
    # detect a license — treat as absent rather than cluttering the
    # output.
    license_obj = item.get("license") or {}
    license_id = (
        license_obj.get("spdx_id")
        if isinstance(license_obj, dict)
        else None
    )
    if license_id == "NOASSERTION":
        license_id = None
    homepage = (item.get("homepage") or "").strip()

    header = f"**{name}** · {lang} · {stars:,}★"
    if pushed:
        header += f" · pushed {pushed}"
    if archived:
        header += " · archived"
    if matched_by is not None:
        header += f" · matched {len(matched_by)}/{total_queries}"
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

    if matched_by is not None:
        # Show which exact phrasings found this repo, so the caller can
        # tell which of their phrasings are carrying unique value.
        quoted = ", ".join(f'"{q}"' for q in matched_by)
        lines.append(f"  Found via: {quoted}")

    lines.append("")


@mcp.tool(annotations=ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
))
async def search_repos(
    query: Annotated[str, Field(description="Repository search query. Keep short (1-2 terms) — AND logic means more terms = fewer results. Use topic: for ecosystem discovery. Repo-search qualifiers: in:, repo:, user:, org:, size:, followers:, forks:, stars:, created:, pushed:, language:, topic:, license:, is:, mirror:, archived:, template:. File/content qualifiers (path:, filename:, extension:, content:, symbol:) are NOT supported by repo search — use `search_code` for those.")] = "",
    queries: Annotated[list[str], Field(description="List of query phrasings to run in parallel and merge. STRONGLY PREFERRED over `query` for shortlisting work — pass 2-4 different phrasings of the same concept (e.g. ['in:description \"Postgres operator\"', 'in:description \"PostgreSQL\" in:description \"Kubernetes\"', 'topic:postgres-operator']) and the tool will run them concurrently, dedupe by repo, and rank the union. Each result is annotated with `matched K/N` showing how many of your phrasings found it — a popular option found by only one phrasing would have been missed by a single-query call. If both `query` and `queries` are set, `query` is prepended to the list.")] = [],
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

    SHORTLISTING — always use `queries=[...]` with 2-4 phrasings. Single-phrase `in:description` is sharp but narrow; popular options routinely describe themselves with different wording. For example, a single query `in:description "Postgres operator"` returns Zalando's postgres-operator (5k★) but misses CloudNativePG (8k★), which describes itself as "Kubernetes-native PostgreSQL." Passing both phrasings via `queries=` runs them in parallel, dedupes by repo, and annotates each result with `matched K/N` so you can see at a glance whether a candidate was found by every phrasing (high confidence) or only one (phrase-fragile, easy to miss without the merge). Recipe for concept X in language L: `queries=['in:description "X" language:L', 'in:description "X synonym" language:L', 'topic:X-slug language:L']`.

    Other tips: keep queries short (GitHub uses AND logic — more terms = fewer results). Use the `language` filter instead of putting the language in the query. Use `archived:false` to exclude abandoned repos. Use `pushed:>YYYY-MM-DD` to filter by activity.

    NOT for: searching code inside repos (use `search_code`), fetching a repo you already know by name (use `get_file`/`repo_tree`), or authoritative library popularity (stars measure social reach, not usage — check package registries via `search_packages`).

    IMPORTANT: repo search does NOT support file-level qualifiers like path:, filename:, extension:, content:, symbol: — GitHub silently matches them as literal content, giving misleading results with no error. Use `search_code` for those.
    """
    try:
        # Build the ordered, deduped list of effective sub-queries.
        # `query` (if set) is prepended to `queries` so both params can
        # be combined — callers shortlisting with multi-phrasing should
        # prefer passing everything via `queries` for clarity.
        effective_queries: list[str] = []
        seen: set[str] = set()
        for q in [query, *queries]:
            if not q or q in seen:
                continue
            seen.add(q)
            effective_queries.append(q)

        # Validate every sub-query before any network call. A malformed
        # phrasing in a multi-query shortlisting run should fail loudly
        # and name the specific bad token, not silently drop one lane
        # of the merge.
        for q in effective_queries:
            validate_search_query(
                q,
                tool="search_repos",
                allowed=REPO_SEARCH_QUALIFIERS,
                redirects=REPO_SEARCH_REDIRECTS,
            )

        # Trending mode overrides sort/order globally, not per-query —
        # sorting by stars of repos created in the last 7 days is a
        # global intent, not per-phrasing.
        if trending:
            sort = "stars"
            order = "desc"

        # If no query was supplied at all, fall back to the legacy
        # default so the tool still returns something sensible.
        if not effective_queries:
            full_queries = [
                _build_full_query("", topic, language, trending),
            ]
            # Synthetic label for the merged-output "Found via" line —
            # only used if we somehow end up in multi-query mode with
            # no real queries, which shouldn't happen but we guard.
            query_labels = [""]
        else:
            full_queries = [
                _build_full_query(q, topic, language, trending)
                for q in effective_queries
            ]
            query_labels = effective_queries

        num_queries = len(full_queries)
        client = get_client()

        async def _run_sub_query(fq: str) -> dict[str, Any]:
            """Run one fully-qualified query, with per-sub-query caching.

            Cached at the raw-API-result level (not the formatted
            output) so that shortlisting calls reusing the same
            phrasing in different sessions hit the cache for each
            individual sub-query independently.
            """
            ck = cache_key(
                "search_repos_raw",
                query=fq,
                sort=sort,
                order=order,
                page=page,
                per_page=per_page,
            )
            cached_raw = await cache.get(ck)
            if cached_raw is not None:
                return cached_raw
            sub = await client.search_repos(
                fq, sort=sort, order=order, page=page, per_page=per_page,
            )
            await cache.set(ck, sub, ttl=120)
            return sub

        sub_results: list[dict[str, Any]] = await asyncio.gather(
            *(_run_sub_query(fq) for fq in full_queries)
        )

        ranked = _merge_subquery_results(query_labels, sub_results)
        unique_count = len(ranked)

        # Output header: single-query mode keeps the legacy "Found N
        # repositories" wording (aligns with smoke-test assertions and
        # existing callers); multi-query mode swaps to "Found N unique
        # repositories (union of K queries)" so the merge behavior is
        # obvious in the rendered output.
        if num_queries > 1:
            header_line = (
                f"**Found {unique_count} unique repositories** "
                f"(union of {num_queries} queries, showing page {page})"
            )
        else:
            legacy_total = sub_results[0].get("total_count", 0)
            header_line = (
                f"**Found {legacy_total} repositories** (showing page {page})"
            )

        lines: list[str] = [header_line, ""]
        for entry in ranked:
            _format_repo(
                entry["item"],
                lines,
                matched_by=(
                    entry["matched_by"] if num_queries > 1 else None
                ),
                total_queries=num_queries,
            )

        # Hint params carry num_queries so the multi-query nudge rule
        # in hints.py fires only in single-query mode.
        hint_result: dict[str, Any] = {
            "total_count": (
                unique_count
                if num_queries > 1
                else sub_results[0].get("total_count", 0)
            ),
        }
        hints = generate_hints(
            "search_repos",
            {"num_queries": num_queries},
            hint_result,
        )
        return "\n".join(lines) + format_hints(hints)

    except Exception as e:
        raise http_error_to_tool_error(
            e, tool="search_repos", query=query,
        )
