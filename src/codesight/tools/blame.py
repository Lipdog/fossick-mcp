"""blame — Git blame via GitHub's GraphQL API."""


from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from codesight.github_client import get_client
from codesight.hints import format_hints, generate_hints
from codesight.server import mcp
from codesight.tools._common import http_error_to_tool_error, split_repo

_BLAME_QUERY = """\
query($owner: String!, $name: String!, $ref: String!, $path: String!) {
  repository(owner: $owner, name: $name) {
    object(expression: $ref) {
      ... on Commit {
        blame(path: $path) {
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
    repo: Annotated[str, Field(description="Repository in 'owner/name' format (e.g. 'modelcontextprotocol/python-sdk').")],
    path: Annotated[str, Field(description="File path within the repository.")],
    ref: Annotated[str, Field(description="Branch, tag, or commit SHA. Defaults to HEAD.")] = "",
    start_line: Annotated[int, Field(description="Only show blame from this line (1-based).")] = 0,
    end_line: Annotated[int, Field(description="Only show blame up to this line (inclusive).")] = 0,
) -> str:
    """Show git-blame for one file in a repo via GitHub's GraphQL API. Returns line ranges annotated with commit SHA, message headline, author name, and date. Supports line range filtering (start_line/end_line) to focus on specific sections. Use to understand who changed what and when — chain with search_prs to find the PR behind a blame range."""
    owner, name = split_repo(repo)
    try:
        client = get_client()

        variables = {
            "owner": owner,
            "name": name,
            "ref": ref or "HEAD",
            "path": path,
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
            return f"Repository `{repo}` not found."

        commit_obj = repo_obj.get("object")
        if not commit_obj:
            return f"File `{path}` not found at ref `{ref or 'HEAD'}`."

        blame_data = commit_obj.get("blame")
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

        header = f"Blame for `{repo}:{path}` (ref: {ref or 'HEAD'})"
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

        params = {"repo": repo, "path": path, "ref": ref}
        hints = generate_hints("blame", params, {})
        lines.append(format_hints(hints))

        return "\n".join(lines)

    except Exception as e:
        raise http_error_to_tool_error(
            e, tool="blame", repo=repo, path=path, ref=ref,
        )
