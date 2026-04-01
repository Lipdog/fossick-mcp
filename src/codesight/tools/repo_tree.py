"""Tool: repo_tree — view repository file structure with filtering."""


import fnmatch

from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

from codesight.cache import cache, cache_key
from codesight.github_client import get_client
from codesight.hints import format_hints, generate_hints
from codesight.server import mcp

# Directories to auto-filter from tree output
_NOISE_DIRS = frozenset({
    ".git", "node_modules", "dist", "build", "__pycache__", ".venv",
    "venv", "vendor", ".tox", ".mypy_cache", ".pytest_cache",
    ".next", ".nuxt", "coverage",
})


def _depth_of(path: str) -> int:
    """Count nesting depth (0 = root-level file)."""
    return path.count("/")


def _format_size(size: int) -> str:
    if size < 1024:
        return f"{size}B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f}KB"
    return f"{size / (1024 * 1024):.1f}MB"


@mcp.tool(annotations=ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
))
async def repo_tree(
    owner: str,
    repo: str,
    path: str = "",
    ref: str = "",
    depth: int = 2,
    pattern: str = "",
    show_sizes: bool = False,
) -> str:
    """View repository file tree with optional filtering.

    Explore the structure of a GitHub repository. Supports depth control,
    glob pattern filtering, and automatic noise directory filtering.

    Scope: One repo, or a subdirectory within it.
    When to use: Understanding project layout, finding entry points,
    discovering key files before reading them.

    Args:
        owner: Repository owner (e.g. "pallets").
        repo: Repository name (e.g. "flask").
        path: Subdirectory to start from (e.g. "src/flask"). Empty = root.
        ref: Branch, tag, or commit SHA. Defaults to the repo's default branch.
        depth: How many levels deep to show (1-3). Default 2.
        pattern: Glob filter for filenames (e.g. "*.py", "*.ts"). Only
                 matching files are shown; directories are always shown.
        show_sizes: Include file sizes in the output.
    """
    depth = max(1, min(3, depth))

    try:
        client = get_client()

        # Resolve ref to a tree SHA
        if ref:
            # Get the commit for this ref to find its tree SHA
            commits = await client.get_commits(owner, repo, sha=ref, per_page=1)
            if not commits:
                return f"Error: ref `{ref}` not found in `{owner}/{repo}`."
            tree_sha = commits[0]["commit"]["tree"]["sha"]
        else:
            # Use default branch
            repo_info = await client.get_repo(owner, repo)
            default_branch = repo_info.get("default_branch", "main")
            commits = await client.get_commits(owner, repo, sha=default_branch, per_page=1)
            if not commits:
                return f"Error: no commits found in `{owner}/{repo}`."
            tree_sha = commits[0]["commit"]["tree"]["sha"]
            ref = default_branch

        ck = cache_key("repo_tree", owner=owner, repo=repo, sha=tree_sha, path=path, depth=depth, pattern=pattern or "")
        cached = await cache.get(ck)
        if cached is not None:
            return cached

        # Fetch full recursive tree
        result = await client.get_tree(owner, repo, tree_sha, recursive=True)
        all_entries = result.get("tree", [])

        # Filter entries
        filtered = []
        file_count = 0
        dir_count = 0

        for entry in all_entries:
            entry_path = entry.get("path", "")
            entry_type = entry.get("type", "")

            # Filter by path prefix
            if path:
                if not entry_path.startswith(path + "/") and entry_path != path:
                    continue
                # Adjust depth relative to the path prefix
                relative = entry_path[len(path):].lstrip("/")
                entry_depth = relative.count("/")
            else:
                relative = entry_path
                entry_depth = _depth_of(entry_path)

            # Filter by depth
            if entry_depth >= depth:
                continue

            # Filter noise directories
            parts = entry_path.split("/")
            if any(p in _NOISE_DIRS for p in parts):
                continue

            # Filter by glob pattern (files only)
            if pattern and entry_type == "blob":
                filename = parts[-1] if parts else entry_path
                if not fnmatch.fnmatch(filename, pattern):
                    continue

            filtered.append(entry)
            if entry_type == "tree":
                dir_count += 1
            else:
                file_count += 1

        # Format output
        header = f"**{owner}/{repo}**"
        if path:
            header += f" / `{path}`"
        header += f" @ `{ref}`"
        lines = [header, f"{file_count} files, {dir_count} directories", ""]

        # Sort: directories first, then files, alphabetically
        filtered.sort(key=lambda e: (0 if e.get("type") == "tree" else 1, e.get("path", "")))

        for entry in filtered[:300]:  # cap to prevent massive output
            entry_path = entry.get("path", "")
            entry_type = entry.get("type", "")

            # Show relative path if scoped to a subdirectory
            display_path = entry_path
            if path:
                display_path = entry_path[len(path):].lstrip("/")

            indent_level = display_path.count("/")
            indent = "  " * indent_level

            if entry_type == "tree":
                lines.append(f"{indent}📁 {display_path.rstrip('/').rsplit('/', 1)[-1]}/")
            else:
                name = display_path.rsplit("/", 1)[-1]
                size_str = ""
                if show_sizes:
                    size = entry.get("size", 0)
                    size_str = f" ({_format_size(size)})"
                lines.append(f"{indent}📄 {name}{size_str}")

        if len(filtered) > 300:
            lines.append(f"\n_(showing 300 of {len(filtered)} entries)_")

        params = {"owner": owner, "repo": repo, "path": path}
        hints = generate_hints("repo_tree", params, {"file_count": file_count, "dir_count": dir_count})
        output = "\n".join(lines) + format_hints(hints)

        await cache.set(ck, output, ttl=600)
        return output

    except Exception as e:
        raise ToolError(f"Error fetching tree for `{owner}/{repo}`: {e}")
