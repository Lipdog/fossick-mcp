# Codesight MCP

GitHub code intelligence for AI agents. 11 read-only tools for searching, navigating, and understanding code across all of GitHub (200M+ repos).

## Setup

Add to your project's `.mcp.json`:

```json
{
  "mcpServers": {
    "codesight": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/codesight-mcp", "codesight-mcp"]
    }
  }
}
```

Replace `/path/to/codesight-mcp` with the absolute path to your clone of this repo.

### Authentication

A GitHub token is resolved automatically:

1. `GH_TOKEN`, `GITHUB_TOKEN`, or `GITHUB_PERSONAL_ACCESS_TOKEN` env vars
2. `gh auth token` (GitHub CLI) as a fallback

If you have the [GitHub CLI](https://cli.github.com/) installed and authenticated, no configuration is needed.

To pass a token explicitly via `.mcp.json`:

```json
{
  "mcpServers": {
    "codesight": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/codesight-mcp", "codesight-mcp"],
      "env": {
        "GITHUB_TOKEN": "ghp_your_token_here"
      }
    }
  }
}
```

## Tools

| Tool | What it does |
|------|-------------|
| `search_code` | Find code patterns and implementations across GitHub |
| `search_repos` | Discover repositories by topic, stars, language, or trending |
| `get_file` | Read file contents at any branch, tag, or commit |
| `repo_tree` | Explore repository structure with depth and glob filtering |
| `find_symbol` | Goto-definition — find where a symbol is defined |
| `find_references` | Find all usages of a symbol |
| `search_prs` | Search pull requests with optional detail enrichment |
| `blame` | Git blame via GraphQL |
| `compare` | Diff between two refs |
| `list_tags` | View tags and releases |
| `search_packages` | Search PyPI or npm |

All tools are read-only, non-destructive, and idempotent. Every response includes suggested next steps to help chain tools together.

## Usage tips

- Use convenience params (`repo`, `language`, `path`) instead of embedding qualifiers in the query string
- Paginate with `page=2`, `page=3`, etc.
- Chain tools: `search_code` -> `get_file` -> `blame` -> `search_prs` for full context

## Rate limits

- **Search API** (30/min): `search_code`, `search_repos`, `find_symbol`, `find_references`, `search_prs`
- **Core API** (5,000/hr): `get_file`, `repo_tree`, `compare`, `list_tags`
- **GraphQL API** (5,000 points/hr): `blame`
- **External APIs**: `search_packages` (no GitHub rate limit)

Rate limits are tracked automatically with sleep-on-exhaustion and exponential backoff retry.

## Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- GitHub token or GitHub CLI (`gh`)
