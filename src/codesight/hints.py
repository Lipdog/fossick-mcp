"""Hint generation engine — suggests logical next steps after each tool call."""

from __future__ import annotations

from typing import Any, Callable

# Each rule: (tool_name, condition, template, priority)
# Lower priority number = higher importance.
_Rule = tuple[str, Callable[[dict[str, Any], dict[str, Any]], bool], str, int]

_RULES: list[_Rule] = [
    # search_code
    ("search_code", lambda p, r: r.get("total_count", 0) > 0,
     "`get_file` — read a matched file", 1),
    ("search_code", lambda p, r: r.get("total_count", 0) > int(p.get("per_page", 30)),
     "`page=N` — more results available", 2),
    ("search_code", lambda p, r: r.get("total_count", 0) > 0,
     "`find_symbol` — find where it's defined", 3),
    # search_repos — in single-query mode the top hint nudges toward
    # multi-phrasing, because description-phrase matching is sharp but
    # narrow: single queries routinely miss popular options that
    # describe themselves with different wording (e.g. searching
    # "Postgres operator" misses CloudNativePG, which says
    # "Kubernetes-native PostgreSQL"). The nudge drops off automatically
    # once `queries=` is used (num_queries >= 2), so the old
    # repo_tree/search_code hints float up in multi-query mode.
    ("search_repos",
     lambda p, r: p.get("num_queries", 1) <= 1 and r.get("total_count", 0) > 0,
     "`queries=[...]` — shortlisting? rerun with 2-4 phrasings; single-phrase `in:description` routinely misses popular options that describe themselves differently",
     1),
    ("search_repos", lambda p, r: r.get("total_count", 0) > 0,
     "`repo_tree` — explore repo structure", 2),
    ("search_repos", lambda p, r: r.get("total_count", 0) > 0,
     "`search_code` — search code in the repo", 3),
    # get_file
    ("get_file", lambda p, r: True,
     "`find_references` — find usages", 1),
    ("get_file", lambda p, r: True,
     "`blame` — see line history", 2),
    # repo_tree
    ("repo_tree", lambda p, r: True,
     "`get_file` — read a file from the tree", 1),
    ("repo_tree", lambda p, r: True,
     "`search_code` — search within repo", 2),
    # find_symbol
    ("find_symbol", lambda p, r: r.get("total_count", 0) > 0,
     "`get_file` — read the definition", 1),
    ("find_symbol", lambda p, r: r.get("total_count", 0) > 0,
     "`find_references` — find all usages", 2),
    # find_references
    ("find_references", lambda p, r: r.get("total_count", 0) > 0,
     "`get_file` — inspect a reference in context", 1),
    # search_prs
    ("search_prs", lambda p, r: r.get("total_count", 0) > 0,
     "`compare` — see the PR diff", 1),
    ("search_prs", lambda p, r: r.get("total_count", 0) > 0,
     "`get_file` — inspect changed files", 2),
    # blame
    ("blame", lambda p, r: True,
     "`search_prs` — find PRs by blame author", 1),
    ("blame", lambda p, r: True,
     "`compare(base=<sha>^, head=<sha>)` — see what a blamed commit changed", 2),
    # compare
    ("compare", lambda p, r: True,
     "`get_file` — read a changed file at head", 1),
    ("compare", lambda p, r: True,
     "`search_prs` — find related PRs", 2),
    # search_packages
    ("search_packages", lambda p, r: True,
     "`search_repos` — find the source repo", 1),
    ("search_packages", lambda p, r: True,
     "`search_code` — find where it's imported", 2),
    # list_tags
    ("list_tags", lambda p, r: True,
     "`compare(base=<tag1>, head=<tag2>)` — diff between releases", 1),
    ("list_tags", lambda p, r: True,
     "`get_file(ref=<tag>)` — read file at a release", 2),
]


def generate_hints(
    tool_name: str, params: dict[str, Any], result: dict[str, Any]
) -> list[str]:
    """Return up to 2 contextual hints sorted by priority."""
    matched: list[tuple[int, str]] = []
    for rule_tool, condition, template, priority in _RULES:
        if rule_tool != tool_name:
            continue
        try:
            if condition(params, result):
                matched.append((priority, template))
        except Exception:  # noqa: BLE001
            continue
    matched.sort(key=lambda t: t[0])
    return [text for _, text in matched[:2]]


def format_hints(hints: list[str]) -> str:
    """Format a list of hint strings as a Markdown section."""
    if not hints:
        return ""
    lines = ["", "---", "**Suggested next steps:**"]
    for hint in hints:
        lines.append(f"- {hint}")
    return "\n".join(lines)
