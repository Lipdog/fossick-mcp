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


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    ),
    # See search_code.py for the rationale on structured_output=False
    # — summary: prevents FastMCP from wrapping our markdown in a
    # `{"result": str}` structuredContent dict that some MCP clients
    # pass to the model as JSON-escaped text, defeating the markdown.
    structured_output=False,
)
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

        # Group ranges by commit SHA so each commit's metadata (author,
        # date, message) appears once with its line ranges listed under
        # it, instead of being duplicated per range. GraphQL blame
        # returns a distinct range every time authorship flips between
        # consecutive lines, so non-contiguous commits used to repeat
        # their SHA/date/author/message ~10× in the old flat format.
        # Compression on real READMEs is ~8-10×. Ordering is by first
        # line touched so output reads top-to-bottom of the file (the
        # natural `git blame` convention). Python 3.7+ dicts preserve
        # insertion order — no need for OrderedDict.
        grouped: dict[str, dict] = {}
        for r in ranges:
            sl = r["startingLine"]
            el = r["endingLine"]
            commit = r.get("commit", {})
            sha = commit.get("oid", "?")[:10]
            if sha not in grouped:
                author_info = commit.get("author", {})
                date = author_info.get("date", "")
                if date and "T" in date:
                    date = date.split("T")[0]
                grouped[sha] = {
                    "author": author_info.get("name", "unknown"),
                    "date": date,
                    "message": commit.get("messageHeadline", ""),
                    "ranges": [],
                    "first_line": sl,
                    "line_count": 0,
                }
            grouped[sha]["ranges"].append((sl, el))
            grouped[sha]["line_count"] += (el - sl + 1)

        # Sort by first line ascending — natural reading order.
        sorted_commits = sorted(
            grouped.items(), key=lambda kv: kv[1]["first_line"],
        )

        total_commits = len(grouped)
        total_ranges = sum(len(g["ranges"]) for g in grouped.values())
        total_lines = sum(g["line_count"] for g in grouped.values())

        header = f"Blame for `{repo}:{path}` (ref: {ref or 'HEAD'})"
        if start_line or end_line:
            header += f" [lines {start_line or 1}-{end_line or 'end'}]"

        range_word = "range" if total_ranges == 1 else "ranges"
        line_word = "line" if total_lines == 1 else "lines"
        commit_word = "commit" if total_commits == 1 else "commits"
        lines: list[str] = [
            header,
            f"{total_commits} {commit_word} touched {total_ranges} "
            f"{range_word} across {total_lines} blamed {line_word}.",
            "",
        ]

        for sha, info in sorted_commits:
            range_strs = [
                f"L{sl}" if sl == el else f"L{sl}-L{el}"
                for sl, el in info["ranges"]
            ]
            owned = info["line_count"]
            own_word = "line" if owned == 1 else "lines"
            lines.append(
                f"**{sha}** {info['author']} · {info['date']} · "
                f"{owned} {own_word}"
            )
            if info["message"]:
                lines.append(f"  {info['message']}")
            lines.append(f"  Lines: {', '.join(range_strs)}")
            lines.append("")

        params = {"repo": repo, "path": path, "ref": ref}
        hints = generate_hints("blame", params, {})
        lines.append(format_hints(hints))

        return "\n".join(lines)

    except Exception as e:
        raise http_error_to_tool_error(
            e, tool="blame", repo=repo, path=path, ref=ref,
        )
