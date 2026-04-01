"""find_references — find all usages of a symbol in a repository."""


from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

from codesight.github_client import get_client
from codesight.hints import format_hints, generate_hints
from codesight.server import mcp


@mcp.tool(annotations=ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
))
async def find_references(
    symbol: str,
    repo: str,
    language: str = "",
    path: str = "",
    exclude_definitions: bool = True,
    exclude_imports: bool = False,
    page: int = 1,
    per_page: int = 30,
) -> str:
    """Find all references (usages) of a symbol within a repository.

    Searches for every occurrence of *symbol* in the given repo and
    optionally filters out definition sites and import statements so you
    see only true call-sites / usages.

    Args:
        symbol: The symbol name to search for.
        repo: Repository in ``owner/repo`` format (required — cross-repo
              would be too noisy).
        language: Filter by programming language.
        path: Filter by file path pattern.
        exclude_definitions: If True, subtract files that contain a
            *definition* of the symbol (found via ``symbol:`` search).
        exclude_imports: If True, filter out matches whose context
            contains ``import``, ``from``, or ``require``.
        page: Result page (1-based).
        per_page: Results per page (max 100).

    Returns:
        Reference locations grouped by file with surrounding context.
    """
    try:
        client = get_client()

        # Search for the symbol as content (all occurrences)
        parts = [symbol, f"repo:{repo}"]
        if language:
            parts.append(f"language:{language}")
        if path:
            parts.append(f"path:{path}")

        query = " ".join(parts)
        result = await client.search_code(query, page=page, per_page=per_page)

        total = result.get("total_count", 0)
        items = result.get("items", [])

        if total == 0:
            return f"No references to `{symbol}` found in `{repo}`."

        # Optionally find definition sites to exclude
        def_paths: set[str] = set()
        if exclude_definitions:
            def_parts = [f"symbol:{symbol}", f"repo:{repo}"]
            if language:
                def_parts.append(f"language:{language}")
            def_query = " ".join(def_parts)
            def_result = await client.search_code(
                def_query, page=1, per_page=100,
            )
            for def_item in def_result.get("items", []):
                def_paths.add(def_item.get("path", ""))

        # Group results by file
        _IMPORT_KEYWORDS = {"import", "from", "require"}
        by_file: dict[str, list[dict]] = {}

        for item in items:
            file_path = item.get("path", "unknown")

            # Skip definition files if requested
            if exclude_definitions and file_path in def_paths:
                continue

            text_matches = item.get("text_matches", [])

            # Optionally filter out import lines
            if exclude_imports and text_matches:
                filtered = []
                for match in text_matches:
                    fragment = match.get("fragment", "").lower()
                    if not any(kw in fragment for kw in _IMPORT_KEYWORDS):
                        filtered.append(match)
                if not filtered:
                    continue
                text_matches = filtered

            if file_path not in by_file:
                by_file[file_path] = []
            by_file[file_path].append({
                "item": item,
                "matches": text_matches,
            })

        if not by_file:
            qualifiers: list[str] = []
            if exclude_definitions:
                qualifiers.append("excluding definitions")
            if exclude_imports:
                qualifiers.append("excluding imports")
            suffix = f" ({', '.join(qualifiers)})" if qualifiers else ""
            return f"No references to `{symbol}` found in `{repo}`{suffix}."

        # Format output
        lines: list[str] = [
            f"References to `{symbol}` in `{repo}` — {len(by_file)} file(s):",
        ]
        if exclude_definitions and def_paths:
            lines.append(
                f"  (Excluded {len(def_paths)} definition file(s))"
            )
        lines.append("")

        for file_path, entries in by_file.items():
            html_url = entries[0]["item"].get("html_url", "")
            lines.append(f"**{file_path}**")
            lines.append(f"  {html_url}")

            for entry in entries:
                for match in entry["matches"]:
                    fragment = match.get("fragment", "").strip()
                    if fragment:
                        for frag_line in fragment.split("\n")[:6]:
                            lines.append(f"    {frag_line}")
                        lines.append("")

        params = {
            "symbol": symbol, "repo": repo, "language": language,
            "path": path, "exclude_definitions": exclude_definitions,
        }
        hints = generate_hints("find_references", params, result)
        lines.append(format_hints(hints))

        return "\n".join(lines)

    except Exception as e:
        raise ToolError(f"Error finding references for `{symbol}` in `{repo}`: {e}")
