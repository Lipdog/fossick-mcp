<p align="center">
  <img src="assets/logo.png" alt="Fossick" width="200" />
</p>

<h1 align="center">Fossick</h1>

<p align="center">
  <strong>Search all of GitHub from your AI agent.</strong><br>
  Find libraries, read code, evaluate dependencies — across 200M+ repos, PyPI, and npm.
</p>

<p align="center">
  <a href="https://pypi.org/project/fossick-mcp/"><img src="https://img.shields.io/pypi/v/fossick-mcp?color=blue" alt="PyPI"></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="MIT License"></a>
  <a href="https://python.org"><img src="https://img.shields.io/badge/python-3.11+-blue" alt="Python 3.11+"></a>
</p>

---

## Quick start

Add to your MCP client config (Claude Code, Claude Desktop, Cursor, etc.):

```json
{
  "mcpServers": {
    "fossick": {
      "command": "uvx",
      "args": ["fossick-mcp"]
    }
  }
}
```

That's it. No git clone, no paths. [uv](https://docs.astral.sh/uv/) downloads and runs it on demand.

> **Auth:** If you have the [GitHub CLI](https://cli.github.com/) installed and logged in, Fossick picks up your token automatically. Otherwise, set `GITHUB_TOKEN` in your env or pass it via the MCP config (see [Authentication](#authentication) below).

---

## What it does

Fossick gives your AI agent seven read-only tools for the **"I'm starting a project — what should I install?"** workflow:

```
You: "I need a Rust TUI library — something newer than ratatui."

Agent: → search_repos(queries=["rust tui terminal", "rust terminal ui framework"],
                     language="Rust", stars="100..5000", pushed=">2026-02-01")
       → list_tags(repo=<top candidate>)        # still maintained?
       → repo_tree(repo=<top candidate>)        # what does the project look like?
       → get_file(repo=<top candidate>, path="README.md")
       → search_code(query="<library>::App", language="Rust")  # real usage in the wild

       Here are 3 actively-maintained options with star counts, last release,
       and example usage from real repos…
```

It also answers **"how do real projects actually use this API?"** — search code patterns across every public repo on GitHub, then read the full files for context:

```
You: "Show me how people set up structlog with asyncio in production."

Agent: → search_code(query="structlog configure_once asyncio", language="Python")
       → get_file(repo=<best match>, path=<file>)

       Here's a complete setup from a production FastAPI app…
```

The agent handles the full evaluation loop in one turn — no browser tab switching needed.

---

## Tools

Seven tools, organized around the discovery workflow.

### Find candidates

| Tool | What it does |
|---|---|
| **`search_repos`** | Discover repositories by topic, stars, language, recency, or trending. Pass multiple query phrasings in one call for better recall. |
| **`search_packages`** | Direct lookup on PyPI or npm by package name. Returns version, description, links, and GitHub repo URL. |

### Evaluate a candidate

| Tool | What it does |
|---|---|
| **`repo_tree`** | Browse a repo's file layout with depth and glob filtering. |
| **`get_file`** | Read any file at any branch, tag, or commit. |
| **`find_symbol`** | Goto-definition via tree-sitter AST queries — find where a class, function, or type is actually declared. |
| **`list_tags`** | View tags and recent releases. The fastest "is this still maintained?" check. |

### Search code across GitHub

| Tool | What it does |
|---|---|
| **`search_code`** | Full-text search across every public file on GitHub. Supports `repo:`, `language:`, `path:`, boolean operators, and regex. Find real-world usage patterns, config examples, or anything else in the world's largest code corpus. |

All tools are **read-only, idempotent, and safe to auto-approve**. Every response ends with suggested next steps so the agent knows what to do next.

---

## Why Fossick

- **Discovery-shaped, not search-shaped.** Tools follow the workflow: find candidate, check if it's alive, read the API, see how others use it.
- **Multi-query search.** `search_repos` accepts a list of phrasings in one call and reranks the merged results — catches options a single query would miss.
- **Hint chaining.** Every response suggests the next tool to call with real values from the result, so the agent moves forward without guessing.
- **Tree-sitter symbol search.** `find_symbol` runs real AST queries instead of substring matching.
- **Rate-limit aware.** Tracks GitHub's Search and Core API buckets separately, sleeps on exhaustion, retries with exponential backoff.
- **Zero config for `gh` users.** Already have the GitHub CLI authenticated? Nothing to configure.

---

## Install

### Recommended (no clone needed)

```json
{
  "mcpServers": {
    "fossick": {
      "command": "uvx",
      "args": ["fossick-mcp"]
    }
  }
}
```

Requires [uv](https://docs.astral.sh/uv/) (installs in one command: `curl -LsSf https://astral.sh/uv/install.sh | sh`).

<details>
<summary><b>Where does this config go?</b></summary>

| Client | Config file |
|---|---|
| **Claude Code** | `.mcp.json` in your project root, or `~/.claude.json` for global |
| **Claude Desktop** | `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) or `%APPDATA%\Claude\claude_desktop_config.json` (Windows) |
| **Cursor** | `.cursor/mcp.json` in your project, or `~/.cursor/mcp.json` for global |

</details>

<details>
<summary><b>Install from source (for development)</b></summary>

```bash
git clone https://github.com/Lipdog/fossick-mcp.git
cd fossick-mcp
uv sync
```

Then point your MCP config at the local clone:

```json
{
  "mcpServers": {
    "fossick": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/fossick-mcp", "fossick-mcp"]
    }
  }
}
```

</details>

### Authentication

Fossick resolves a GitHub token automatically:

1. `GH_TOKEN`, `GITHUB_TOKEN`, or `GITHUB_PERSONAL_ACCESS_TOKEN` env vars
2. `gh auth token` from the [GitHub CLI](https://cli.github.com/) — **no config needed if you're already logged in**

To pass a token explicitly in your MCP config:

```json
{
  "mcpServers": {
    "fossick": {
      "command": "uvx",
      "args": ["fossick-mcp"],
      "env": { "GITHUB_TOKEN": "ghp_your_token_here" }
    }
  }
}
```

A token only needs public repo read access (no scopes selected is fine).

---

## Rate limits

Fossick tracks both GitHub API buckets and pauses automatically when either is exhausted.

| Bucket | Limit | Tools |
|---|---|---|
| **Search API** | 30 req/min | `search_repos`, `search_code`, `find_symbol` |
| **Core API** | 5,000 req/hr | `get_file`, `repo_tree`, `list_tags` |
| **External** | No GitHub limit | `search_packages` (hits PyPI/npm directly) |

Retries use exponential backoff on `403`, `429`, `502`, `503`. Results are cached (search: 120s, branch content: 300s, SHA-pinned content: 1h).

---

## Development

```bash
git clone https://github.com/Lipdog/fossick-mcp.git
cd fossick-mcp
uv sync
uv run pytest                   # unit + registration (no network)
uv run pytest -m live           # integration tests against real GitHub
uv run fossick-mcp              # launch the server on stdio
```

See [`CLAUDE.md`](./CLAUDE.md) for the full architecture tour, key patterns, and recipe for adding new tools.

---

## License

[MIT](./LICENSE)
