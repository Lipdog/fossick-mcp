"""Shared helpers for codesight tool implementations."""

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
