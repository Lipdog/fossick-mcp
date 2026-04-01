"""blame — Git blame via GitHub's GraphQL API."""


from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

from codesight.github_client import get_client
from codesight.hints import format_hints, generate_hints
from codesight.server import mcp

_BLAME_QUERY = """\
query($owner: String!, $name: String!, $expression: String!) {
  repository(owner: $owner, name: $name) {
    object(expression: $expression) {
      ... on Blob {
        blame {
          ranges {
            startingLine
            endingLine
            commit {
              oid
              messageHeadline
              author {
                name
                date
              }
            }
          }
        }
      }
    }
  }
}
"""


@mcp.tool(annotations=ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
))
async def blame(
    owner: str,
    repo: str,
    path: str,
    ref: str = "",
    start_line: int = 0,
    end_line: int = 0,
) -> str:
    """Show git-blame information for a file via the GitHub GraphQL API.

    Returns line ranges annotated with the commit SHA, message, author,
    and date of the last change.  Useful for understanding who changed
    what and when.

    Args:
        owner: Repository owner (e.g. ``microsoft``).
        repo: Repository name (e.g. ``vscode``).
        path: File path within the repository.
        ref: Git ref (branch, tag, or SHA).  Defaults to ``HEAD``.
        start_line: Only show blame starting from this line (1-based).
        end_line: Only show blame up to this line (inclusive).

    Returns:
        Formatted blame ranges with commit metadata.
    """
    try:
        client = get_client()

        expression = f"{ref or 'HEAD'}:{path}"
        variables = {
            "owner": owner,
            "name": repo,
            "expression": expression,
        }

        data = await client.graphql(_BLAME_QUERY, variables)

        # Check for GraphQL errors
        errors = data.get("errors")
        if errors:
            messages = "; ".join(
                e.get("message", "unknown error") for e in errors
            )
            return f"GraphQL error: {messages}"

        repo_obj = data.get("data", {}).get("repository")
        if not repo_obj:
            return f"Repository `{owner}/{repo}` not found."

        blob = repo_obj.get("object")
        if not blob:
            return f"File `{path}` not found at ref `{ref or 'HEAD'}`."

        blame_data = blob.get("blame")
        if not blame_data:
            return f"No blame data available for `{path}`."

        ranges = blame_data.get("ranges", [])
        if not ranges:
            return f"No blame ranges returned for `{path}`."

        # Client-side line filtering
        if start_line or end_line:
            lo = start_line or 1
            hi = end_line or float("inf")
            ranges = [
                r for r in ranges
                if r["endingLine"] >= lo and r["startingLine"] <= hi
            ]

        if not ranges:
            return (
                f"No blame ranges in lines {start_line}-{end_line} "
                f"for `{path}`."
            )

        header = f"Blame for `{owner}/{repo}:{path}` (ref: {ref or 'HEAD'})"
        if start_line or end_line:
            header += f" [lines {start_line or 1}-{end_line or 'end'}]"

        lines: list[str] = [header, ""]

        for r in ranges:
            sl = r["startingLine"]
            el = r["endingLine"]
            commit = r.get("commit", {})
            sha = commit.get("oid", "?")[:10]
            msg = commit.get("messageHeadline", "")
            author_info = commit.get("author", {})
            author_name = author_info.get("name", "unknown")
            date = author_info.get("date", "")
            if date and "T" in date:
                date = date.split("T")[0]

            line_range = f"L{sl}" if sl == el else f"L{sl}-L{el}"
            lines.append(f"  {line_range:12s}  {sha}  {date}  {author_name}")
            lines.append(f"  {'':12s}  {msg}")
            lines.append("")

        params = {"owner": owner, "repo": repo, "path": path, "ref": ref}
        hints = generate_hints("blame", params, {})
        lines.append(format_hints(hints))

        return "\n".join(lines)

    except Exception as e:
        raise ToolError(f"Error running blame for `{owner}/{repo}:{path}`: {e}")
