"""compare — compare two Git refs in a repository."""


from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from codesight.github_client import get_client
from codesight.hints import format_hints, generate_hints
from codesight.server import mcp
from codesight.tools._common import http_error_to_tool_error, split_repo


@mcp.tool(annotations=ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
))
async def compare(
    repo: Annotated[str, Field(description="Repository in 'owner/name' format (e.g. 'modelcontextprotocol/python-sdk').")],
    base: Annotated[str, Field(description="Base ref (branch, tag, or SHA).")],
    head: Annotated[str, Field(description="Head ref (branch, tag, or SHA).")],
    path: Annotated[str, Field(description="Only show files whose path contains this substring.")] = "",
) -> str:
    """Compare two commits, branches, or tags in one GitHub repository. Shows ahead/behind counts, lists commits between the refs, and summarizes file-level changes with truncated diffs (max 50 lines per file). Optional path filter to focus on specific files. Use list_tags first to find tag names for release comparisons."""
    owner, name = split_repo(repo)
    try:
        client = get_client()

        data = await client.get_compare(owner, name, base, head)

        status = data.get("status", "unknown")
        ahead_by = data.get("ahead_by", 0)
        behind_by = data.get("behind_by", 0)
        total_commits = data.get("total_commits", 0)
        commits = data.get("commits", [])
        files = data.get("files", [])

        lines: list[str] = [
            f"Comparison: `{base}` -> `{head}` in `{repo}`",
            f"  Status: {status} | Ahead by {ahead_by} | Behind by {behind_by}",
            f"  Total commits: {total_commits}",
            "",
        ]

        # Commits
        if commits:
            lines.append(f"**Commits** ({len(commits)}):")
            for c in commits[:30]:
                sha = c.get("sha", "?")[:10]
                msg = c.get("commit", {}).get("message", "").split("\n")[0]
                author = (
                    c.get("commit", {}).get("author", {}).get("name", "unknown")
                )
                lines.append(f"  {sha}  {author}: {msg}")
            if len(commits) > 30:
                lines.append(f"  ... and {len(commits) - 30} more commits")
            lines.append("")

        # Files
        if path:
            files = [f for f in files if path in f.get("filename", "")]

        if files:
            lines.append(f"**Files changed** ({len(files)}):")
            for f in files:
                fname = f.get("filename", "")
                fstatus = f.get("status", "")
                additions = f.get("additions", 0)
                deletions = f.get("deletions", 0)
                lines.append(
                    f"  {fstatus}: {fname} (+{additions} -{deletions})"
                )

                # Truncated patch
                patch = f.get("patch", "")
                if patch:
                    patch_lines = patch.split("\n")
                    for pl in patch_lines[:50]:
                        lines.append(f"    {pl}")
                    if len(patch_lines) > 50:
                        lines.append(
                            f"    ... ({len(patch_lines) - 50} more lines)"
                        )
                lines.append("")
        elif path:
            lines.append(f"No files matching `{path}` in the comparison.")
        else:
            lines.append("No files changed.")

        params = {"repo": repo, "base": base, "head": head}
        hints = generate_hints("compare", params, data)
        lines.append(format_hints(hints))

        return "\n".join(lines)

    except Exception as e:
        raise http_error_to_tool_error(
            e, tool="compare", repo=repo, base=base, head=head,
        )
