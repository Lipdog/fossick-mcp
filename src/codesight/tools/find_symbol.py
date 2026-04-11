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

# Language-specific patterns that indicate a definition (not just a usage).
# Each pattern should match the symbol name at a definition site.
_DEFINITION_PATTERNS: dict[str, list[str]] = {
    "python": [
        r"(?:def|class|async\s+def)\s+{name}\b",
        r"{name}\s*=",
    ],
    "javascript": [
        r"(?:function|class)\s+{name}\b",
        r"(?:const|let|var)\s+{name}\b",
        r"(?:export\s+(?:default\s+)?(?:function|class))\s+{name}\b",
    ],
    "typescript": [
        r"(?:function|class|interface|type|enum)\s+{name}\b",
        r"(?:const|let|var)\s+{name}\b",
        r"(?:export\s+(?:default\s+)?(?:function|class|interface|type|enum))\s+{name}\b",
    ],
    "go": [
        r"func\s+{name}\b",
        r"func\s+\([^)]+\)\s+{name}\b",
        r"type\s+{name}\s+(?:struct|interface)\b",
    ],
    "rust": [
        r"(?:fn|struct|enum|trait|type|const|static)\s+{name}\b",
        r"(?:pub\s+)?(?:fn|struct|enum|trait|type)\s+{name}\b",
    ],
    "java": [
        r"(?:class|interface|enum)\s+{name}\b",
        r"(?:public|private|protected)\s+.*\s+{name}\s*\(",
    ],
    "ruby": [
        r"(?:def|class|module)\s+{name}\b",
    ],
    "c": [
        r"(?:struct|enum|typedef)\s+{name}\b",
        r"\w+\s+{name}\s*\(",
    ],
    "cpp": [
        r"(?:class|struct|enum|namespace)\s+{name}\b",
        r"\w+\s+{name}\s*\(",
    ],
}


def _is_definition(fragment: str, name: str, language: str | None) -> bool:
    """Check if a code fragment looks like a definition of the symbol."""
    if not language:
        # Without language info, check common patterns across languages
        common = [
            rf"(?:def|func|function|class|interface|type|struct|enum|trait)\s+{re.escape(name)}\b",
            rf"(?:const|let|var|val)\s+{re.escape(name)}\b",
            rf"(?:export\s+(?:default\s+)?(?:function|class))\s+{re.escape(name)}\b",
        ]
        return any(re.search(p, fragment) for p in common)

    patterns = _DEFINITION_PATTERNS.get(language.lower(), [])
    if not patterns:
        # Unknown language — just check if the name appears (fallback)
        return True

    escaped = re.escape(name)
    return any(re.search(p.format(name=escaped), fragment) for p in patterns)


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

        # Search for the symbol as content
        parts = [name]
        if repo:
            parts.append(f"repo:{repo}")
        if language:
            parts.append(f"language:{language}")
        if path:
            parts.append(f"path:{path}")

        query = " ".join(parts)
        result = await client.search_code(query, page=page, per_page=per_page)

        total = result.get("total_count", 0)
        items = result.get("items", [])

        if total == 0:
            return (
                f"No results found for symbol `{name}`.\n\n"
                "Suggestions:\n"
                "- Check spelling\n"
                "- Try without language filter\n"
                "- Try a broader search with `search_code`"
            )

        lines: list[str] = []
        definitions: list[dict] = []

        for item in items:
            repo_name = item.get("repository", {}).get("full_name", "unknown")
            file_path = item.get("path", "unknown")
            html_url = item.get("html_url", "")
            text_matches = item.get("text_matches", [])

            for match in text_matches:
                fragment = match.get("fragment", "")
                if _is_definition(fragment, name, language):
                    definitions.append({
                        "repo": repo_name,
                        "path": file_path,
                        "url": html_url,
                        "fragment": fragment,
                    })
                    break  # one match per file is enough

        if not definitions:
            # Fallback: show all results if no definition patterns matched
            lines.append(
                f"Found {total} results for `{name}` but none matched "
                f"definition patterns. Showing raw matches:\n"
            )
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
            lines.append(
                f"Found {len(definitions)} definition(s) for `{name}` "
                f"(out of {total} total results):\n"
            )
            for d in definitions[:10]:
                lines.append(f"**{d['repo']}** — `{d['path']}`")
                lines.append(f"  URL: {d['url']}")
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
