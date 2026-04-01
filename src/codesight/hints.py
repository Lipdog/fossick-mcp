"""Hint generation engine — suggests logical next steps after each tool call."""

from __future__ import annotations

from typing import Any, Callable

# Each rule: (tool_name, condition, template, priority)
# Lower priority number = higher importance.
_Rule = tuple[str, Callable[[dict[str, Any], dict[str, Any]], bool], str, int]

_RULES: list[_Rule] = [
    # search_code
    (
        "search_code",
        lambda p, r: r.get("total_count", 0) > 0,
        "Use `get_file` to read the full source of a matching file.",
        1,
    ),
    (
        "search_code",
        lambda p, r: r.get("total_count", 0) > int(p.get("per_page", 30)),
        "There are more results — increase `page` to continue browsing.",
        2,
    ),
    (
        "search_code",
        lambda p, r: r.get("total_count", 0) > 0,
        "Use `find_symbol` to locate the definition of a matched identifier.",
        3,
    ),
    # search_repos
    (
        "search_repos",
        lambda p, r: r.get("total_count", 0) > 0,
        "Use `repo_tree` to explore the structure of a discovered repository.",
        1,
    ),
    (
        "search_repos",
        lambda p, r: r.get("total_count", 0) > 0,
        "Use `search_code` to find specific code inside a repository.",
        2,
    ),
    # get_file
    (
        "get_file",
        lambda p, r: True,
        "Use `find_references` to see where symbols from this file are used.",
        1,
    ),
    (
        "get_file",
        lambda p, r: True,
        "Use `blame` to see who last modified each line.",
        2,
    ),
    # repo_tree
    (
        "repo_tree",
        lambda p, r: True,
        "Use `get_file` to read any file shown in the tree.",
        1,
    ),
    (
        "repo_tree",
        lambda p, r: True,
        "Use `search_code` to find specific patterns within this repo.",
        2,
    ),
    # find_symbol
    (
        "find_symbol",
        lambda p, r: r.get("total_count", 0) > 0,
        "Use `get_file` to read the file containing the symbol definition.",
        1,
    ),
    (
        "find_symbol",
        lambda p, r: r.get("total_count", 0) > 0,
        "Use `find_references` to see all usages of this symbol.",
        2,
    ),
    # find_references
    (
        "find_references",
        lambda p, r: r.get("total_count", 0) > 0,
        "Use `get_file` to inspect a specific reference in context.",
        1,
    ),
    # search_prs
    (
        "search_prs",
        lambda p, r: r.get("total_count", 0) > 0,
        "Use `compare` to see the diff for a pull request's base and head.",
        1,
    ),
    (
        "search_prs",
        lambda p, r: r.get("total_count", 0) > 0,
        "Use `get_file` to inspect files changed in a PR.",
        2,
    ),
    # blame
    (
        "blame",
        lambda p, r: True,
        "Use `search_prs` to find PRs by the author of a blame range.",
        1,
    ),
    # compare
    (
        "compare",
        lambda p, r: True,
        "Use `get_file` to read the full content of a changed file at the head ref.",
        1,
    ),
    (
        "compare",
        lambda p, r: True,
        "Use `search_prs` to find related pull requests in the same timeframe.",
        2,
    ),
    # search_packages
    (
        "search_packages",
        lambda p, r: True,
        "Use `search_repos` to find the source repository for a package.",
        1,
    ),
    (
        "search_packages",
        lambda p, r: True,
        "Use `search_code` to find where a package is imported or used.",
        2,
    ),
    # list_tags
    (
        "list_tags",
        lambda p, r: True,
        "Use `compare(base=<tag1>, head=<tag2>)` to see what changed between releases.",
        1,
    ),
    (
        "list_tags",
        lambda p, r: True,
        "Use `get_file(ref=<tag>)` to view a file at a specific release.",
        2,
    ),
]


def generate_hints(
    tool_name: str, params: dict[str, Any], result: dict[str, Any]
) -> list[str]:
    """Return up to 3 contextual hints sorted by priority."""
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
    return [text for _, text in matched[:3]]


def format_hints(hints: list[str]) -> str:
    """Format a list of hint strings as a Markdown section."""
    if not hints:
        return ""
    lines = ["", "---", "**Suggested next steps:**"]
    for hint in hints:
        lines.append(f"- {hint}")
    return "\n".join(lines)
