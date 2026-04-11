"""Tool: search_repos — discover GitHub repositories by topic, language, popularity, or trending.

Scope: All of GitHub.
When to use: Finding repos by topic, language, popularity, activity, or trending repos.
"""


import asyncio
import re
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


# Regex for detecting a qualifier by name. Mirrors the validator's
# token-detection shape but restricted to a single qualifier — we
# strip quoted/regex-literal content first so a qualifier-shaped
# token inside a literal is ignored.
_QUOTED_DOUBLE_RE = re.compile(r'"[^"]*"')
_QUOTED_SINGLE_RE = re.compile(r"'[^']*'")
_REGEX_LITERAL_RE = re.compile(r"/[^/\n]+/")


def _has_qualifier(query: str, qualifier: str) -> bool:
    """True if *query* contains a `<qualifier>:` token outside quotes/regex.

    Case-insensitive. Used to detect whether the caller has already
    specified something like `fork:` in their query so we don't
    override their explicit choice with a default.
    """
    if not query:
        return False
    stripped = _QUOTED_DOUBLE_RE.sub(" ", query)
    stripped = _QUOTED_SINGLE_RE.sub(" ", stripped)
    stripped = _REGEX_LITERAL_RE.sub(" ", stripped)
    pattern = re.compile(
        rf"(?:^|\s)-?{re.escape(qualifier)}:", re.IGNORECASE,
    )
    return bool(pattern.search(stripped))


def _build_full_query(
    base: str, topic: str, language: str, trending: bool,
) -> str:
    """Assemble a final GitHub repo-search query string.

    Convenience params (`topic`, `language`, `trending`) are appended as
    qualifiers to each sub-query — in multi-query mode, they apply
    uniformly across every phrasing so filters like `language:python`
    behave consistently regardless of which phrasing matched.

    Fork filter: if the caller hasn't specified a `fork:` preference
    anywhere in their query, `fork:false` is appended automatically.
    GitHub includes forks in repo-search results by default, which
    pollutes discovery shortlists with zero-star clones of the real
    target (the live Postgres shortlisting test surfaced 4+ forks of
    zalando/postgres-operator). Callers who specifically want forks
    can opt in with `fork:true` or `fork:only`, which we detect and
    leave alone.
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

    assembled = " ".join(parts) if parts else "stars:>1000"
    if not _has_qualifier(assembled, "fork"):
        assembled = f"{assembled} fork:false"
    return assembled


def _partition_by_tier(
    ranked: list[dict[str, Any]], num_queries: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Split a flat ranked list into three tiers by match count.

    Tier definitions, for a multi-query run with N queries:

      - **robust**: match_count == N (every phrasing agrees)
      - **majority**: 1 < match_count < N (most but not all phrasings)
      - **fragile**: match_count == 1 (exactly one phrasing surfaced
        this repo — would have been missed by a single-query search)

    Input must already be sorted by (match_count desc, stars desc);
    _merge_subquery_results produces that order. Within each tier
    the existing order is preserved, so the fragile tier ends up
    sorted by stars descending automatically — the high-star
    phrase-fragile finds (the blind-spot catches) land at the top of
    the fragile section.
    """
    robust: list[dict[str, Any]] = []
    majority: list[dict[str, Any]] = []
    fragile: list[dict[str, Any]] = []
    for entry in ranked:
        mc = len(entry["matched_by"])
        if mc >= num_queries:
            robust.append(entry)
        elif mc > 1:
            majority.append(entry)
        else:
            fragile.append(entry)
    return robust, majority, fragile


def _phrase_fragile_alerts(
    robust: list[dict[str, Any]],
    fragile: list[dict[str, Any]],
    *,
    fallback_threshold: int = 1000,
) -> list[dict[str, Any]]:
    """Return phrase-fragile entries whose stars warrant a call-out.

    The "would have been missed" alert fires for phrase-fragile repos
    with star counts at or above the lowest-starred repo in the
    robust tier — i.e., repos that would have been in the top tier
    by popularity alone if any of the other phrasings had surfaced
    them. If the robust tier is empty (nothing matched every
    phrasing), fall back to an absolute threshold of
    ``fallback_threshold`` stars.

    This is the salience fix: even a caller who reads only the
    header alert line sees the specific repos the multi-query merge
    saved from invisibility.
    """
    if not fragile:
        return []
    if robust:
        threshold = min(
            (e["item"].get("stargazers_count", 0) for e in robust),
            default=fallback_threshold,
        )
    else:
        threshold = fallback_threshold
    return [
        e for e in fragile
        if e["item"].get("stargazers_count", 0) >= threshold
    ]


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

        lines: list[str] = []

        if num_queries > 1:
            # Multi-query mode: cluster into three match-count tiers
            # so the reader can distinguish "every phrasing agrees"
            # (high confidence) from "only one phrasing caught this"
            # (phrase-fragile — the blind-spot catches). A flat
            # sorted list buries the best signals; tiered rendering
            # makes them unmissable.
            header_line = (
                f"**Found {unique_count} unique repositories** "
                f"(union of {num_queries} queries, showing page {page})"
            )
            lines.append(header_line)

            robust, majority, fragile = _partition_by_tier(
                ranked, num_queries,
            )

            # Alert line: phrase-fragile repos whose stars meet or
            # exceed the robust tier's floor. The CloudNativePG case
            # (8.4k stars, matched 1/3, would have been buried at
            # position 5 in a flat list) is exactly what this alert
            # surfaces above the fold so no reader can miss it.
            alerts = _phrase_fragile_alerts(robust, fragile)
            if alerts:
                lines.append("")
                alert_names = ", ".join(
                    f"{e['item'].get('full_name', '?')} "
                    f"({e['item'].get('stargazers_count', 0):,}★)"
                    for e in alerts
                )
                lines.append(
                    "**Phrase-fragile high-star finds** "
                    "(matched by only one phrasing — would have been "
                    "missed by a single-query search): "
                    + alert_names
                )

            # Tier 1 — robust (all phrasings agree)
            if robust:
                lines.append("")
                lines.append(
                    f"## Matched by all {num_queries} queries "
                    f"(high confidence: {len(robust)} result"
                    f"{'s' if len(robust) != 1 else ''})"
                )
                lines.append("")
                for entry in robust:
                    _format_repo(
                        entry["item"],
                        lines,
                        matched_by=entry["matched_by"],
                        total_queries=num_queries,
                    )

            # Tier 2 — majority (most but not all phrasings)
            if majority:
                lines.append(
                    f"## Matched by most queries "
                    f"(K/{num_queries}: {len(majority)} result"
                    f"{'s' if len(majority) != 1 else ''})"
                )
                lines.append("")
                for entry in majority:
                    _format_repo(
                        entry["item"],
                        lines,
                        matched_by=entry["matched_by"],
                        total_queries=num_queries,
                    )

            # Tier 3 — fragile (exactly one phrasing matched)
            if fragile:
                lines.append(
                    f"## Phrase-fragile finds "
                    f"(matched by only 1/{num_queries} — "
                    f"{len(fragile)} result"
                    f"{'s' if len(fragile) != 1 else ''}; "
                    "scan for high-star entries that would have been "
                    "missed by a single-query search)"
                )
                lines.append("")
                for entry in fragile:
                    _format_repo(
                        entry["item"],
                        lines,
                        matched_by=entry["matched_by"],
                        total_queries=num_queries,
                    )
        else:
            # Single-query mode: unchanged legacy output. Flat list,
            # "Found N repositories" wording, no tier clustering.
            legacy_total = sub_results[0].get("total_count", 0)
            header_line = (
                f"**Found {legacy_total} repositories** "
                f"(showing page {page})"
            )
            lines.append(header_line)
            lines.append("")
            for entry in ranked:
                _format_repo(
                    entry["item"],
                    lines,
                    matched_by=None,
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
