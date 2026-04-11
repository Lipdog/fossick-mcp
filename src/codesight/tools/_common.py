"""Shared helpers for codesight tool implementations."""

import httpx

from mcp.server.fastmcp.exceptions import ToolError


def split_repo(repo: str) -> tuple[str, str]:
    """Parse a ``"owner/name"`` string into ``(owner, name)``.

    Every codesight tool that targets a single repository takes its repo as
    a combined ``"owner/name"`` string. This helper validates the format and
    splits it, raising a clear :class:`ToolError` on malformed input so the
    caller (typically an LLM) gets an actionable message instead of a raw
    Pydantic validation error or an HTTP 404.
    """
    if not isinstance(repo, str) or not repo.strip():
        raise ToolError(
            "The `repo` parameter is required and must be a non-empty string "
            "in 'owner/name' format (e.g. 'modelcontextprotocol/python-sdk')."
        )
    parts = repo.strip().split("/")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise ToolError(
            f"Invalid `repo` value: {repo!r}. "
            "Expected 'owner/name' format (e.g. 'modelcontextprotocol/python-sdk')."
        )
    return parts[0], parts[1]


def http_error_to_tool_error(
    exc: Exception,
    *,
    tool: str,
    repo: str = "",
    path: str = "",
    ref: str = "",
    base: str = "",
    head: str = "",
    query: str = "",
) -> ToolError:
    """Convert a raw httpx/network exception into an LLM-actionable ToolError.

    Codesight tools call GitHub through ``httpx``. When something goes wrong,
    FastMCP catches the raised :class:`ToolError` and forwards its string to
    the model. The default ``f"Error ...: {e}"`` wrap loses the HTTP status,
    looks identical for unrelated failures (auth vs not-found vs rate limit),
    and gives the model nothing to act on — so it retries the same call in a
    tight loop. Session log analysis showed this accounted for ~40 of the
    remaining errored codesight calls (27x401, 9x404, 3x422, 1x500).

    This helper inspects the exception, picks the most likely root cause from
    the HTTP status, and returns a ToolError whose message:

      1. names what failed (tool, repo, path) in plain English,
      2. explains *why* (auth, rate limit, missing path, bad query),
      3. tells the model exactly what to do next — which other codesight tool
         to chain to, or that the error is not retryable until the input is
         fixed.

    A pre-existing :class:`ToolError` (e.g. raised by ``split_repo`` inside a
    try block in some future refactor) is passed through unchanged so we
    don't double-wrap an already-actionable message.
    """
    if isinstance(exc, ToolError):
        return exc

    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        repo_label = f"`{repo}`" if repo else "the requested resource"

        if status == 401:
            return ToolError(
                f"Authentication failed for {repo_label} during `{tool}`. "
                "Either the repo is private and your token can't see it, or "
                "your GitHub token is missing the `repo` scope. Run "
                "`gh auth status` to check. Not retryable until the token "
                "is fixed."
            )

        if status == 403:
            remaining = exc.response.headers.get("X-RateLimit-Remaining", "?")
            body_lower = (exc.response.text or "").lower()
            if "rate limit" in body_lower or remaining == "0":
                # Prefer Retry-After (seconds) over X-RateLimit-Reset (epoch)
                # — secondary rate limit responses set Retry-After and it's
                # the directly actionable number for a model to wait on.
                retry_after = exc.response.headers.get("Retry-After", "").strip()
                if retry_after:
                    wait_phrase = f"wait {retry_after} seconds before retrying"
                else:
                    reset = exc.response.headers.get(
                        "X-RateLimit-Reset", "unknown",
                    )
                    wait_phrase = f"resets at epoch {reset}"
                return ToolError(
                    f"GitHub rate limit exhausted during `{tool}` "
                    f"({wait_phrase}). Do not retry immediately — "
                    "wait for the reset window."
                )
            return ToolError(
                f"Permission denied for {repo_label} during `{tool}`. "
                "Likely missing token scope or the repo is private and "
                "inaccessible to this token. Not retryable until access is "
                "granted."
            )

        if status == 404:
            if tool == "get_file" and path:
                return ToolError(
                    f"`{path}` not found in {repo_label}"
                    + (f" @ `{ref}`" if ref else "")
                    + ". Verify the path with `repo_tree` or the ref with "
                    "`list_tags`. Not retryable until the path is corrected."
                )
            if tool == "compare" and base and head:
                return ToolError(
                    f"Ref `{base}` or `{head}` does not exist in {repo_label}. "
                    "Check available tags/branches with `list_tags`. Not "
                    "retryable until the refs are corrected."
                )
            if tool == "repo_tree":
                return ToolError(
                    f"{repo_label} not found"
                    + (f" or ref `{ref}` does not exist" if ref else "")
                    + ". Verify the repo exists and the ref is valid via "
                    "`list_tags`. Not retryable until corrected."
                )
            if tool == "blame" and path:
                return ToolError(
                    f"`{path}` not found in {repo_label}"
                    + (f" @ `{ref}`" if ref else "")
                    + ". Verify the path with `repo_tree`. Not retryable "
                    "until the path is corrected."
                )
            if tool == "list_tags":
                return ToolError(
                    f"{repo_label} not found. Verify the repo exists. Not "
                    "retryable until corrected."
                )
            return ToolError(
                f"Resource not found during `{tool}` for {repo_label}. "
                "Verify the repo/path/ref. Not retryable until corrected."
            )

        if status == 422:
            if tool == "search_code":
                return ToolError(
                    f"GitHub rejected the query for `search_code`"
                    + (f": `{query}`" if query else "")
                    + ". The most common cause is that `search_code` "
                    "requires at least one content term — a query made "
                    "up entirely of qualifiers (e.g. just `repo:foo/bar` "
                    "with no search terms) will 422. Other causes: "
                    "unquoted special characters, queries longer than 256 "
                    "characters, or an empty `repo:`/`language:` qualifier. "
                    "Adjust the query before retrying."
                )
            return ToolError(
                f"GitHub rejected the query for `{tool}`"
                + (f": `{query}`" if query else "")
                + ". Common causes: unquoted special characters, an empty "
                "or malformed `repo:`/`language:` qualifier, or using a "
                "feature not supported by GitHub search. Adjust the query "
                "before retrying."
            )

        if 500 <= status < 600:
            return ToolError(
                f"GitHub upstream error (HTTP {status}) during `{tool}`. "
                "Transient — may retry once after a delay, but not in a "
                "tight loop."
            )

        snippet = (exc.response.text or "")[:200]
        return ToolError(
            f"HTTP {status} from GitHub during `{tool}`: {snippet}"
        )

    if isinstance(exc, httpx.RequestError):
        return ToolError(
            f"Network error during `{tool}`: {exc!r}. Transient — may "
            "retry once after a delay."
        )

    return ToolError(
        f"Unexpected error in `{tool}`"
        + (f" for `{repo}`" if repo else "")
        + f": {exc!r}. Likely not retryable unless this is a transient "
        "network issue."
    )
