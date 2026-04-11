"""find_symbol — goto-definition for GitHub-hosted code.

Searches for a symbol name as content, then filters results to likely
definitions using language-specific patterns (e.g. 'def X', 'class X',
'func X'). This approximates LSP goto-definition without cloning or
running a language server.
"""


import re
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from codesight.github_client import get_client
from codesight.hints import format_hints, generate_hints
from codesight.server import mcp
from codesight.tools._common import (
    CODE_SEARCH_QUALIFIERS,
    CODE_SEARCH_REDIRECTS,
    http_error_to_tool_error,
    validate_search_query,
)

# Language-specific patterns that indicate a definition (not just a
# usage). Each entry is a (label, regex_template) pair: the label is
# surfaced on each result so Claude can see *which* pattern matched
# (e.g. `class`, `assign`, `export default function`) and weight the
# confidence of the match accordingly.
_DEFINITION_PATTERNS: dict[str, list[tuple[str, str]]] = {
    "python": [
        ("class", r"class\s+{name}\b"),
        ("def", r"(?:async\s+)?def\s+{name}\b"),
        ("assign", r"(?:^|\n)\s*{name}\s*(?::|=)"),
    ],
    "javascript": [
        ("class", r"class\s+{name}\b"),
        ("function", r"function\s+{name}\b"),
        ("const/let/var", r"(?:const|let|var)\s+{name}\b"),
        ("export", r"export\s+(?:default\s+)?(?:function|class)\s+{name}\b"),
    ],
    "typescript": [
        ("class", r"class\s+{name}\b"),
        ("interface", r"interface\s+{name}\b"),
        ("type", r"type\s+{name}\b"),
        ("enum", r"enum\s+{name}\b"),
        ("function", r"function\s+{name}\b"),
        ("const/let/var", r"(?:const|let|var)\s+{name}\b"),
        ("export", r"export\s+(?:default\s+)?(?:function|class|interface|type|enum)\s+{name}\b"),
    ],
    "go": [
        ("func", r"func\s+{name}\b"),
        ("method", r"func\s+\([^)]+\)\s+{name}\b"),
        ("type", r"type\s+{name}\s+(?:struct|interface)\b"),
    ],
    "rust": [
        ("fn/struct/enum/trait", r"(?:pub\s+)?(?:fn|struct|enum|trait|type|const|static)\s+{name}\b"),
    ],
    "java": [
        ("class/interface/enum", r"(?:class|interface|enum)\s+{name}\b"),
        ("method", r"(?:public|private|protected)\s+.*\s+{name}\s*\("),
    ],
    "ruby": [
        ("def/class/module", r"(?:def|class|module)\s+{name}\b"),
    ],
    "c": [
        ("type", r"(?:struct|enum|typedef)\s+{name}\b"),
        ("function", r"\w+\s+{name}\s*\("),
    ],
    "cpp": [
        ("class/struct/enum/namespace", r"(?:class|struct|enum|namespace)\s+{name}\b"),
        ("function", r"\w+\s+{name}\s*\("),
    ],
}

# Generic cross-language fallback used when `language` is not set.
# Less precise but broadly applicable — Claude sees the fallback label
# so it can judge whether to trust the match.
_GENERIC_DEFINITION_PATTERNS: list[tuple[str, str]] = [
    ("keyword", r"(?:def|func|function|class|interface|type|struct|enum|trait)\s+{name}\b"),
    ("binding", r"(?:const|let|var|val)\s+{name}\b"),
    ("export", r"export\s+(?:default\s+)?(?:function|class)\s+{name}\b"),
]


def _definition_kind(fragment: str, name: str, language: str) -> str | None:
    """Return the label of the first definition pattern that matches
    `fragment`, or None if no pattern matches.

    The label is surfaced on each result as provenance: Claude can
    see whether a match came from a strict `class` pattern or a
    looser `assign` pattern and weight confidence accordingly. For
    unknown languages with a non-empty `language`, falls back to a
    bare name-presence check and returns "match".
    """
    escaped = re.escape(name)
    if not language:
        for label, template in _GENERIC_DEFINITION_PATTERNS:
            if re.search(template.format(name=escaped), fragment):
                return label
        return None

    patterns = _DEFINITION_PATTERNS.get(language.lower())
    if not patterns:
        # Unknown language — fall back to name presence. Better than
        # nothing but tagged distinctly so the reader knows the
        # precision is lower.
        return "match" if name in fragment else None

    for label, template in patterns:
        if re.search(template.format(name=escaped), fragment):
            return label
    return None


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
async def find_symbol(
    name: Annotated[str, Field(description="Symbol name (function, class, type, variable).")],
    repo: Annotated[str, Field(description="Scope to one repo (owner/repo). Omit for cross-repo search.")] = "",
    language: Annotated[str, Field(description="Filter by programming language.")] = "",
    kind: Annotated[str, Field(description="Reserved for future kind filtering.")] = "",
    path: Annotated[str, Field(description="File path filter (e.g. src/).")] = "",
    page: Annotated[int, Field(description="Result page.")] = 1,
    per_page: Annotated[int, Field(description="Results per page (max 100).")] = 20,
) -> str:
    """Goto-definition: find where a symbol is defined in one repo or across all of GitHub. Searches for the symbol name and filters results to likely definitions (function/class/type declarations) using language-specific patterns for Python, JS, TS, Go, Rust, Java, Ruby, C, C++. NOT for finding usages or call-sites (use find_references)."""
    try:
        # The `name` is forwarded directly into a code-search query, so
        # the same qualifier allowlist applies — catch an LLM dropping a
        # `stars:>N`-style filter into the symbol name before GitHub
        # silently matches it as literal content.
        validate_search_query(
            name,
            tool="find_symbol",
            allowed=CODE_SEARCH_QUALIFIERS,
            redirects=CODE_SEARCH_REDIRECTS,
        )

        client = get_client()

        # Build the search query. Callable so we can rebuild it for
        # the auto-widen retry path without duplicating logic.
        def _build_query(include_filters: bool) -> str:
            parts = [name]
            if repo:
                parts.append(f"repo:{repo}")
            if include_filters:
                if language:
                    parts.append(f"language:{language}")
                if path:
                    parts.append(f"path:{path}")
            return " ".join(parts)

        query = _build_query(include_filters=True)
        result = await client.search_code(query, page=page, per_page=per_page)
        total = result.get("total_count", 0)
        items = result.get("items", [])

        # Auto-widen retry: if `language` or `path` filters excluded
        # everything, drop them once and re-query. GitHub code search
        # indexes the default branch at HEAD only, so a renamed or
        # filter-excluded symbol falls through silently on the first
        # attempt. The retry surfaces whatever exists at HEAD so the
        # caller sees the markdown/doc mention even when the Python
        # definition is gone.
        widen_note = ""
        filters_were_applied = bool(language or path)
        if total == 0 and filters_were_applied:
            dropped: list[str] = []
            if language:
                dropped.append(f"language={language}")
            if path:
                dropped.append(f"path={path}")
            fallback_query = _build_query(include_filters=False)
            fallback_result = await client.search_code(
                fallback_query, page=page, per_page=per_page,
            )
            fallback_total = fallback_result.get("total_count", 0)
            if fallback_total > 0:
                widen_note = (
                    f"⚠️  Original query with {', '.join(dropped)} "
                    f"matched 0 results. Retried without filter(s) — "
                    f"showing {fallback_total} results below. "
                    f"(GitHub code search only indexes the default "
                    f"branch at HEAD; a symbol may have been renamed, "
                    f"or may live in docs/configs excluded by the filter.)"
                )
                result = fallback_result
                total = fallback_total
                items = result.get("items", [])

        if total == 0:
            filter_desc = []
            if language:
                filter_desc.append(f"language={language}")
            if path:
                filter_desc.append(f"path={path}")
            filter_note = (
                f" (with filters {', '.join(filter_desc)})"
                if filter_desc else ""
            )
            # Build the chain-target suggestion lines outside the
            # f-string since Python 3.11 doesn't allow backslashes
            # in f-string expression parts.
            repo_arg = f', repo="{repo}"' if repo else ""
            search_suggestion = (
                f'- `search_code(query="{name}"{repo_arg})` — '
                "full-text search across all content, including "
                "docs and configs"
            )
            tree_repo = repo or "..."
            tree_suggestion = (
                f'- `repo_tree(repo="{tree_repo}", ref="<tag>")` — '
                "browse the tree at a specific historical ref to "
                "find the file directly"
            )
            return (
                f"No results found for symbol `{name}`"
                f"{filter_note}.\n\n"
                "GitHub code search only indexes the default branch "
                "at HEAD — a symbol that was renamed, moved, or "
                "deleted since the last index won't appear here.\n\n"
                "Next steps:\n"
                f"{search_suggestion}\n"
                f"{tree_suggestion}\n"
                "- If the symbol was renamed, try the new name "
                "(check docs/migration.md or CHANGELOG.md)"
            )

        lines: list[str] = []
        if widen_note:
            lines.append(widen_note)
            lines.append("")

        # Extract definitions with their pattern labels so each result
        # shows *which* pattern matched — the provenance signal tells
        # the reader whether a match came from a strict `class` vs a
        # looser `assign` pattern.
        definitions: list[dict] = []
        for item in items:
            repo_name = item.get("repository", {}).get("full_name", "unknown")
            file_path = item.get("path", "unknown")
            html_url = item.get("html_url", "")
            text_matches = item.get("text_matches", [])

            for match in text_matches:
                fragment = match.get("fragment", "")
                kind_label = _definition_kind(fragment, name, language)
                if kind_label is not None:
                    definitions.append({
                        "repo": repo_name,
                        "path": file_path,
                        "url": html_url,
                        "fragment": fragment,
                        "pattern": kind_label,
                    })
                    break  # one match per file is enough

        if not definitions:
            # Fallback: show raw content matches when no definition
            # pattern matched. Label it clearly so the reader knows
            # these are text-level hits, not verified definitions.
            lang_desc = language or "(auto-detect)"
            lines.append(
                f"Found {total} result(s) for `{name}` but none matched "
                f"definition patterns for language={lang_desc}. "
                f"Showing raw matches — these are text-level hits, not "
                f"verified definitions."
            )
            lines.append(
                f"Consider `search_code` for broader control or "
                f"`find_references` for usage sites if this looks wrong."
            )
            lines.append("")
            for item in items[:10]:
                repo_name = item.get("repository", {}).get("full_name", "")
                file_path = item.get("path", "")
                lines.append(f"- `{repo_name}` — `{file_path}`")
                for m in item.get("text_matches", [])[:1]:
                    frag = m.get("fragment", "").strip()
                    if frag:
                        for fl in frag.split("\n")[:4]:
                            lines.append(f"    {fl}")
        else:
            # Success: report filter ratio so the reader sees how
            # aggressive the pattern filtering was (small ratio with
            # a loose symbol name = probably lots of false-positive
            # substring hits filtered out; 1-to-1 ratio = tight match).
            header = (
                f"Found {len(definitions)} definition(s) for `{name}` "
                f"(filtered from {total} content match"
                f"{'es' if total != 1 else ''}):"
            )
            lines.append(header)
            lines.append("")
            for d in definitions[:10]:
                lines.append(
                    f"**{d['repo']}** — `{d['path']}` · "
                    f"matched pattern: `{d['pattern']}`"
                )
                lines.append(f"  {d['url']}")
                lines.append("  Context:")
                for fl in d["fragment"].strip().split("\n")[:8]:
                    lines.append(f"    {fl}")
                lines.append("")

        params = {"name": name, "repo": repo, "language": language}
        hints = generate_hints("find_symbol", params, result)
        lines.append(format_hints(hints))

        return "\n".join(lines)

    except Exception as e:
        raise http_error_to_tool_error(
            e, tool="find_symbol", repo=repo, query=name,
        )
