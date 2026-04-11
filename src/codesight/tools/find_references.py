"""find_references — find all usages of a symbol in a repository."""


import asyncio
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from codesight.github_client import get_client
from codesight.hints import format_hints, generate_hints
from codesight.server import mcp
from codesight.tools._common import (
    CODE_SEARCH_QUALIFIERS,
    CODE_SEARCH_REDIRECTS,
    extract_commit_sha,
    fetch_file_content,
    find_fragment_line,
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
async def find_references(
    symbol: Annotated[str, Field(description="Symbol name to search for.")],
    repo: Annotated[str, Field(description="Repository (owner/repo). Required.")],
    language: Annotated[str, Field(description="Filter by programming language.")] = "",
    path: Annotated[str, Field(description="Filter by file path pattern.")] = "",
    exclude_definitions: Annotated[bool, Field(description="Subtract files containing a definition of the symbol.")] = True,
    exclude_imports: Annotated[bool, Field(description="Filter out matches in import/require statements.")] = False,
    page: Annotated[int, Field(description="Result page.")] = 1,
    per_page: Annotated[int, Field(description="Results per page (max 100).")] = 30,
) -> str:
    """Find all usages of a symbol within one repository (cross-repo would be too noisy). Searches for every occurrence, optionally subtracting definition sites and import statements to show only true call-sites. Results grouped by file with surrounding code context. NOT for finding where a symbol is defined (use find_symbol)."""
    try:
        # The `symbol` value is forwarded into a code-search query, so
        # validate it against the code-search qualifier allowlist —
        # catches an LLM embedding forbidden qualifiers (e.g.
        # `stars:>100`) in the symbol field.
        validate_search_query(
            symbol,
            tool="find_references",
            allowed=CODE_SEARCH_QUALIFIERS,
            redirects=CODE_SEARCH_REDIRECTS,
        )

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

        # -- File content prefetch for line-number attribution --------
        # Same pattern as search_code: parallel fetch of every unique
        # (owner, repo, commit_sha, path) that we'll actually render,
        # using the commit SHA from each item's html_url as ref so the
        # fetched content matches the state GitHub indexed. Errors
        # downgrade individual files to no-line-numbers rendering; one
        # bad file never breaks the whole response.
        #
        # Important: only prefetch files that made it through the
        # def/import filters into `by_file`. The def-exclusion search
        # (separate API call above) returns paths, not content, and
        # those files are never displayed, so we don't fetch them.
        repo_owner, repo_name = repo.split("/", 1) if "/" in repo else ("", "")
        file_fetch_keys: list[tuple[str, str, str, str]] = []
        for file_path_iter, entries in by_file.items():
            html_url_iter = entries[0]["item"].get("html_url", "")
            commit_sha_iter = extract_commit_sha(html_url_iter)
            if commit_sha_iter and repo_owner and repo_name:
                file_fetch_keys.append(
                    (repo_owner, repo_name, commit_sha_iter, file_path_iter)
                )

        async def _job(key: tuple[str, str, str, str]) -> tuple[tuple[str, str, str, str], str]:
            owner_, name_, sha_, path_ = key
            content_ = await fetch_file_content(client, owner_, name_, path_, sha_)
            return key, content_

        file_contents: dict[tuple[str, str, str, str], str] = {}
        if file_fetch_keys:
            fetched = await asyncio.gather(
                *(_job(k) for k in file_fetch_keys),
                return_exceptions=False,
            )
            for key, content_ in fetched:
                file_contents[key] = content_

        # -- Build output -----------------------------------------------
        # Filter transparency FIRST (audit fix: the original format
        # put "Excluded K definition files" *below* the match count,
        # so the reader saw the number before learning what was
        # filtered out). Reordering puts the filtering context in
        # front where it sets expectations.
        lines: list[str] = []
        filter_notes: list[str] = []
        if exclude_definitions and def_paths:
            filter_notes.append(
                f"excluded {len(def_paths)} definition file"
                f"{'s' if len(def_paths) != 1 else ''}"
            )
        if exclude_imports:
            filter_notes.append("excluded import-only lines")
        if filter_notes:
            lines.append(f"Filters: {', '.join(filter_notes)}")

        total_api = result.get("total_count", 0)
        header_note = (
            f" (after filtering; {total_api} raw matches from API)"
            if filter_notes and total_api > 0 else ""
        )
        lines.append(
            f"References to `{symbol}` in `{repo}` — "
            f"{len(by_file)} file(s){header_note}:"
        )
        lines.append("")

        # Per-file display cap. More generous than search_code (3)
        # because enumeration is the whole purpose of find_references
        # — asking it to find all usages in a file and then hiding
        # most of them would defeat the point. Still capped so a file
        # with 40 hits doesn't crowd out other files.
        max_matches_per_file = 5

        for file_path_iter, entries in by_file.items():
            html_url_iter = entries[0]["item"].get("html_url", "")
            commit_sha_iter = extract_commit_sha(html_url_iter)

            # Flatten all matches in this file into a single list so
            # the per-file cap is applied across text_matches
            # correctly (entries = list of items for the same file;
            # each item has its own text_matches list).
            all_matches: list[dict] = []
            for entry in entries:
                all_matches.extend(entry["matches"])
            match_count = len(all_matches)

            # Look up prefetched content for this file.
            content = ""
            if commit_sha_iter and repo_owner and repo_name:
                content = file_contents.get(
                    (repo_owner, repo_name, commit_sha_iter, file_path_iter),
                    "",
                )

            count_suffix = (
                f" · {match_count} references" if match_count > 1 else ""
            )
            lines.append(f"**{file_path_iter}**{count_suffix}")
            if html_url_iter:
                lines.append(f"  {html_url_iter}")

            shown_matches = all_matches[:max_matches_per_file]
            for mi, match in enumerate(shown_matches):
                fragment = match.get("fragment", "").strip()
                if not fragment:
                    continue
                if mi > 0:
                    lines.append("    --")
                match_texts = [
                    m.get("text", "") for m in match.get("matches", [])
                    if m.get("text")
                ]
                fragment_lines = fragment.split("\n")[:6]
                abs_first = find_fragment_line(content, fragment)
                for li, frag_line in enumerate(fragment_lines):
                    is_match = any(
                        mt and mt in frag_line for mt in match_texts
                    )
                    if abs_first is not None:
                        abs_line = abs_first + li
                        sep = ":" if is_match else "-"
                        lines.append(
                            f"    {abs_line:>4}{sep} {frag_line}"
                        )
                    else:
                        lines.append(f"    {frag_line}")

            if match_count > max_matches_per_file:
                more = match_count - max_matches_per_file
                lines.append(
                    f"    ... {more} more reference"
                    f"{'s' if more != 1 else ''} in this file "
                    f"(use `get_file(path={file_path_iter}, "
                    f"match={symbol})` to see all in context)"
                )
            lines.append("")

        params = {
            "symbol": symbol, "repo": repo, "language": language,
            "path": path, "exclude_definitions": exclude_definitions,
        }
        hints = generate_hints("find_references", params, result)
        lines.append(format_hints(hints))

        return "\n".join(lines)

    except Exception as e:
        raise http_error_to_tool_error(
            e, tool="find_references", repo=repo, query=symbol,
        )
