"""compare — compare two Git refs in a repository."""


from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from codesight.github_client import get_client
from codesight.hints import format_hints, generate_hints
from codesight.server import mcp
from codesight.tools._common import http_error_to_tool_error, split_repo

# Short codes for GitHub compare API statuses. The raw status strings
# collide on first letter (renamed/removed both start with R), so we
# hand-map for the per-file column. `~` for "changed" and `=` for
# "unchanged" fall back to visually distinct glyphs.
_STATUS_SHORT: dict[str, str] = {
    "added": "A",
    "removed": "D",
    "modified": "M",
    "renamed": "R",
    "copied": "C",
    "changed": "~",
    "unchanged": "=",
}

# Display caps. Summary mode can show more files because each row is
# one line; patches mode shows fewer because each file adds ~30 lines
# of raw diff. These are tuned against the v1.14 → v1.16 pinned-repo
# test case, where the old "dump everything" behavior hit 17k tokens
# and the new summary mode fits in ~2-3k.
_FILE_CAP_SUMMARY = 50
_FILE_CAP_WITH_PATCHES = 20
_PATCH_LINES_PER_FILE = 30
_COMMIT_CAP = 30


def _format_status(status: str, ahead_by: int, behind_by: int) -> str:
    """One-line human-readable status. GitHub's raw status strings
    ('ahead', 'behind', 'diverged', 'identical') are direction-only —
    this helper folds the direction and the counts into one line."""
    if status == "identical":
        return "Status: identical (refs point to the same commit)"
    if status == "ahead":
        return f"Status: ahead · head is {ahead_by} commits ahead of base"
    if status == "behind":
        return f"Status: behind · head is {behind_by} commits behind base"
    if status == "diverged":
        return (
            f"Status: diverged · {ahead_by} ahead, {behind_by} behind"
        )
    return (
        f"Status: {status} · {ahead_by} ahead, {behind_by} behind"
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
async def compare(
    repo: Annotated[str, Field(description="Repository in 'owner/name' format (e.g. 'modelcontextprotocol/python-sdk').")],
    base: Annotated[str, Field(description="Base ref (branch, tag, or SHA).")],
    head: Annotated[str, Field(description="Head ref (branch, tag, or SHA).")],
    path: Annotated[str, Field(description="Only show files whose path contains this substring.")] = "",
    include_patches: Annotated[bool, Field(description="Include truncated raw patch content under each changed file. Defaults off for a compact per-file summary; enable only when you need line-level detail. Full patches are 5-10x the token cost of the summary view.")] = False,
) -> str:
    """Compare two commits, branches, or tags in one GitHub repository.

    Default output is a compact summary: ahead/behind status, up to 30
    commits, and a per-file changed list sorted by churn (additions +
    deletions descending) so the highest-impact files appear first. Each
    file row shows status (A/M/D/R/C), path, and +additions/-deletions
    counts. The summary fits typical release diffs in 2-3k tokens.

    Pass include_patches=True to also show truncated raw patch content
    under each file (top 20 files, 30 patch lines each). Only use this
    when you specifically need to see line-level changes — full patches
    are 5-10× the summary-view token cost.

    Use list_tags first to find tag names for release comparisons, or
    get_file(ref=<head>, path=<file>) to read a changed file in full.
    """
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
            f"Comparison: `{base}` → `{head}` in `{repo}`",
            _format_status(status, ahead_by, behind_by),
            "",
        ]

        # Commits
        if commits:
            shown_commits = min(len(commits), _COMMIT_CAP)
            commit_header = (
                f"**Commits** ({shown_commits} of {total_commits})"
                if total_commits > shown_commits
                else f"**Commits** ({shown_commits})"
            )
            lines.append(commit_header + ":")
            for c in commits[:_COMMIT_CAP]:
                sha = c.get("sha", "?")[:10]
                msg = c.get("commit", {}).get("message", "").split("\n")[0]
                author = (
                    c.get("commit", {}).get("author", {}).get("name", "unknown")
                )
                lines.append(f"  {sha}  {author}: {msg}")
            if total_commits > _COMMIT_CAP:
                lines.append(
                    f"  ... and {total_commits - _COMMIT_CAP} more commits"
                )
            lines.append("")

        # Files — optional path filter, sort by churn descending so
        # highest-impact files read first. Sorting is the main
        # comprehension win: the reader gets the biggest-effect files
        # at the top without having to scan the whole list.
        if path:
            files = [f for f in files if path in f.get("filename", "")]

        files_sorted = sorted(
            files,
            key=lambda f: -(f.get("additions", 0) + f.get("deletions", 0)),
        )
        total_files = len(files_sorted)

        if total_files == 0:
            if path:
                lines.append(f"No files matching `{path}` in the comparison.")
            else:
                lines.append("No files changed.")
        else:
            file_cap = (
                _FILE_CAP_WITH_PATCHES if include_patches else _FILE_CAP_SUMMARY
            )
            shown_files = min(total_files, file_cap)

            header_note = " — sorted by churn"
            if not include_patches:
                header_note += (
                    "; set include_patches=true for line-level detail"
                )

            if total_files > shown_files:
                file_header = (
                    f"**Files changed** ({shown_files} of {total_files}"
                    f"{header_note}):"
                )
            else:
                file_header = (
                    f"**Files changed** ({total_files}{header_note}):"
                )
            lines.append(file_header)

            for f in files_sorted[:file_cap]:
                fname = f.get("filename", "")
                fstatus_short = _STATUS_SHORT.get(
                    f.get("status", ""), "?",
                )
                adds = f.get("additions", 0)
                dels = f.get("deletions", 0)
                lines.append(
                    f"  {fstatus_short}  {fname}  (+{adds} -{dels})"
                )

                if include_patches:
                    patch = f.get("patch", "")
                    if not patch:
                        # Binary files / oversize patches come back
                        # with no patch content. Note that explicitly
                        # so the reader knows why nothing follows.
                        lines.append(
                            "      (no patch — binary or oversize file)"
                        )
                        continue
                    patch_lines = patch.split("\n")
                    for pl in patch_lines[:_PATCH_LINES_PER_FILE]:
                        lines.append(f"      {pl}")
                    if len(patch_lines) > _PATCH_LINES_PER_FILE:
                        more = len(patch_lines) - _PATCH_LINES_PER_FILE
                        lines.append(
                            f"      ... ({more} more patch lines — "
                            f"use get_file(ref={head}, path={fname}))"
                        )

            if total_files > file_cap:
                lines.append(
                    f"  ... and {total_files - file_cap} more files "
                    f"(use path=<substring> to filter)"
                )

        params = {"repo": repo, "base": base, "head": head}
        hints = generate_hints("compare", params, data)
        lines.append(format_hints(hints))

        return "\n".join(lines)

    except Exception as e:
        raise http_error_to_tool_error(
            e, tool="compare", repo=repo, base=base, head=head,
        )
