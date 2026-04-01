"""list_tags — list tags or releases for a GitHub repository."""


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
async def list_tags(
    owner: str,
    repo: str,
    releases: bool = False,
    page: int = 1,
    per_page: int = 20,
) -> str:
    """List tags or releases for a repository.

    When *releases* is False (default), returns lightweight tag names
    with their commit SHAs.  When True, returns full release objects
    including the tag name, release title, changelog body, publish date,
    and attached assets.

    Args:
        owner: Repository owner.
        repo: Repository name.
        releases: If True, fetch releases (with changelogs and assets)
                  instead of bare tags.
        page: Result page (1-based).
        per_page: Results per page (max 100).

    Returns:
        Formatted list of tags or releases with metadata.
    """
    try:
        client = get_client()

        if releases:
            return await _format_releases(client, owner, repo, page, per_page)
        else:
            return await _format_tags(client, owner, repo, page, per_page)

    except Exception as e:
        raise ToolError(f"Error listing {'releases' if releases else 'tags'} for `{owner}/{repo}`: {e}")


async def _format_tags(client, owner: str, repo: str, page: int, per_page: int) -> str:
    """Format bare tags."""
    tags = await client.get_tags(owner, repo, page=page, per_page=per_page)

    if not tags:
        return f"No tags found for `{owner}/{repo}` (page {page})."

    lines: list[str] = [f"Tags for `{owner}/{repo}` (page {page}):"]
    lines.append("")

    for tag in tags:
        name = tag.get("name", "?")
        sha = tag.get("commit", {}).get("sha", "?")[:10]
        lines.append(f"  {name:30s}  {sha}")

    params = {"owner": owner, "repo": repo, "releases": False}
    hints = generate_hints("list_tags", params, {})
    lines.append(format_hints(hints))

    return "\n".join(lines)


async def _format_releases(client, owner: str, repo: str, page: int, per_page: int) -> str:
    """Format releases with changelogs and assets."""
    rels = await client.get_releases(owner, repo, page=page, per_page=per_page)

    if not rels:
        return f"No releases found for `{owner}/{repo}` (page {page})."

    lines: list[str] = [f"Releases for `{owner}/{repo}` (page {page}):"]
    lines.append("")

    for rel in rels:
        tag_name = rel.get("tag_name", "?")
        title = rel.get("name", "") or tag_name
        published = rel.get("published_at", "")
        if published and "T" in published:
            published = published.split("T")[0]
        prerelease = rel.get("prerelease", False)
        draft = rel.get("draft", False)
        body = rel.get("body", "") or ""
        assets = rel.get("assets", [])
        html_url = rel.get("html_url", "")

        status_parts: list[str] = []
        if draft:
            status_parts.append("draft")
        if prerelease:
            status_parts.append("pre-release")
        status = f" ({', '.join(status_parts)})" if status_parts else ""

        lines.append(f"**{tag_name}** — {title}{status}")
        lines.append(f"  Published: {published}")
        if html_url:
            lines.append(f"  URL: {html_url}")

        # Truncate changelog
        if body:
            body_lines = body.strip().split("\n")
            preview = "\n".join(body_lines[:15])
            if len(body_lines) > 15:
                preview += f"\n  ... ({len(body_lines) - 15} more lines)"
            for bl in preview.split("\n"):
                lines.append(f"  {bl}")

        # Assets
        if assets:
            lines.append(f"  Assets ({len(assets)}):")
            for asset in assets[:10]:
                aname = asset.get("name", "?")
                size = asset.get("size", 0)
                size_mb = size / (1024 * 1024)
                lines.append(f"    - {aname} ({size_mb:.1f} MB)")
            if len(assets) > 10:
                lines.append(f"    ... and {len(assets) - 10} more")

        lines.append("")

    params = {"owner": owner, "repo": repo, "releases": True}
    hints = generate_hints("list_tags", params, {})
    lines.append(format_hints(hints))

    return "\n".join(lines)
