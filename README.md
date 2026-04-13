<div align="center">
  <img src="assets/logo.png" alt="Fossick" width="220" />

  <h3>Search all of GitHub from your AI agent.</h3>

  <p><strong>Find libraries, read code, and evaluate dependencies — across 200M+ repos, PyPI, and npm.</strong></p>

  <p>
    <a href="https://pypi.org/project/fossick-mcp/"><img alt="PyPI" src="https://img.shields.io/pypi/v/fossick-mcp?color=blue&label=pypi"></a>
    <a href="https://pypi.org/project/fossick-mcp/"><img alt="Downloads" src="https://img.shields.io/pypi/dm/fossick-mcp?color=blue"></a>
    <a href="./LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/license-MIT-green"></a>
    <a href="https://www.python.org/"><img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11+-blue"></a>
    <a href="https://modelcontextprotocol.io/"><img alt="MCP Protocol" src="https://img.shields.io/badge/MCP-1.0-orange"></a>
  </p>

  <p>
    <a href="https://cursor.com/install-mcp?name=fossick&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyJmb3NzaWNrLW1jcCJdfQ=="><img alt="Install in Cursor" src="https://cursor.com/deeplink/mcp-install-dark.svg"></a>
    <a href="https://insiders.vscode.dev/redirect?url=vscode%3Amcp%2Finstall%3F%257B%2522name%2522%253A%2522fossick%2522%252C%2522command%2522%253A%2522uvx%2522%252C%2522args%2522%253A%255B%2522fossick-mcp%2522%255D%257D"><img alt="Install in VS Code" src="https://img.shields.io/badge/VS_Code-Install_Server-0098FF?style=flat-square&logo=visualstudiocode&logoColor=white"></a>
  </p>
</div>

---

## Overview

Fossick gives your AI agent seven read-only tools for the **"I'm starting a project — what should I install, and how do real projects use it?"** workflow.

It answers two questions agents constantly run into:

1. **"What library should I use for this?"** — search 200M+ GitHub repos, evaluate candidates by stars / freshness / API shape.
2. **"How do real projects actually use this API?"** — full-text search across every public file on GitHub, then read the matched files in context.

It does **not** do code archaeology — git blame, PR history, version diffs. Use `git` and `gh` for that.

---

## Examples

<details open>
<summary><b>Find a library to use</b></summary>

```
You: "I need a Rust TUI library — something newer than ratatui."

Agent: → search_repos(queries=["rust tui terminal", "rust terminal ui framework"],
                     language="Rust", stars="100..5000", pushed=">2026-02-01")
       → list_tags(repo=<top candidate>)        # still maintained?
       → repo_tree(repo=<top candidate>)        # what does the project look like?
       → get_file(repo=<top candidate>, path="README.md")
       → search_code(query="<library>::App", language="Rust")  # real usage in the wild

       Here are 3 actively-maintained options with star counts, last release,
       and example usage from real repos.
```

</details>

<details>
<summary><b>Find a usage pattern in real code</b></summary>

```
You: "How do people set up structlog with asyncio in production?"

Agent: → search_code(query="structlog configure_once asyncio", language="Python")
       → get_file(repo=<best match>, path=<file>)

       Here's a complete setup from a production FastAPI app...
```

</details>

<details>
<summary><b>Look up a specific symbol</b></summary>

```
You: "Where is the Result class defined in tokio?"

Agent: → find_symbol(repo="tokio-rs/tokio", name="Result")

       Defined in tokio/src/io/result.rs:34, type alias for std::io::Result.
```

</details>

<details>
<summary><b>Check if a package is alive</b></summary>

```
You: "Is the requests library still maintained?"

Agent: → search_packages(name="requests", ecosystem="pypi")
       → list_tags(repo="psf/requests")

       v2.32.3 released 4 months ago. Active.
```

</details>

---

## Installation

> **Prerequisite:** [uv](https://docs.astral.sh/uv/) — install with `curl -LsSf https://astral.sh/uv/install.sh | sh`.
> Then `uvx` will download and run Fossick on demand. No clone needed.

### Claude Code

The fastest path — one command:

```bash
# Project-scoped (lives in .mcp.json in this project)
claude mcp add fossick -- uvx fossick-mcp

# Or globally (lives in ~/.claude.json, available everywhere)
claude mcp add --scope user fossick -- uvx fossick-mcp
```

Or add manually to `.mcp.json` / `~/.claude.json`:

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

### Other clients

<details>
<summary><b>Cursor</b></summary>

[![Install in Cursor](https://cursor.com/deeplink/mcp-install-dark.svg)](https://cursor.com/install-mcp?name=fossick&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyJmb3NzaWNrLW1jcCJdfQ==)

Or add manually to `~/.cursor/mcp.json` or `.cursor/mcp.json`:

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

</details>

<details>
<summary><b>VS Code</b></summary>

[![Install in VS Code](https://img.shields.io/badge/VS_Code-Install_Server-0098FF?style=flat-square&logo=visualstudiocode&logoColor=white)](https://insiders.vscode.dev/redirect?url=vscode%3Amcp%2Finstall%3F%257B%2522name%2522%253A%2522fossick%2522%252C%2522command%2522%253A%2522uvx%2522%252C%2522args%2522%253A%255B%2522fossick-mcp%2522%255D%257D)

Or via CLI:

```bash
code --add-mcp '{"name":"fossick","command":"uvx","args":["fossick-mcp"]}'
```

</details>

<details>
<summary><b>Claude Desktop</b></summary>

Edit `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) or `%APPDATA%\Claude\claude_desktop_config.json` (Windows):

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

Restart Claude Desktop after saving.

</details>

<details>
<summary><b>Windsurf</b></summary>

Edit `~/.codeium/windsurf/mcp_config.json`:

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

</details>

<details>
<summary><b>Cline</b></summary>

Edit `cline_mcp_settings.json` via the Cline extension's MCP settings panel:

```json
{
  "mcpServers": {
    "fossick": {
      "type": "stdio",
      "command": "uvx",
      "args": ["fossick-mcp"]
    }
  }
}
```

</details>

<details>
<summary><b>Codex</b></summary>

```bash
codex mcp add fossick uvx fossick-mcp
```

Or edit `~/.codex/config.toml`:

```toml
[mcp_servers.fossick]
command = "uvx"
args = ["fossick-mcp"]
```

</details>

<details>
<summary><b>From source (development)</b></summary>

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

---

## Tools

Seven read-only tools, organized by their role in the discovery workflow.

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

All tools are **read-only, idempotent, and safe to auto-approve**. Every response ends with hint-chained next steps so the agent knows what to do next.

---

## Why Fossick

- **Discovery-shaped, not search-shaped.** Tools follow the workflow: find candidate → check if it's alive → read the API → see how others use it.
- **Multi-query search.** `search_repos` accepts a list of phrasings in one call and reranks the merged results — catches options a single query would miss.
- **Hint chaining.** Every response suggests the next tool to call with real values from the result, so the agent moves forward without guessing.
- **Tree-sitter symbol search.** `find_symbol` runs real AST queries instead of substring matching.
- **Rate-limit aware.** Tracks GitHub's Search and Core API buckets separately, sleeps on exhaustion, retries with exponential backoff.
- **Zero config for `gh` users.** Already have the GitHub CLI authenticated? Nothing to configure.

---

## Configuration

### Authentication

Fossick resolves a GitHub token automatically:

1. `GH_TOKEN`, `GITHUB_TOKEN`, or `GITHUB_PERSONAL_ACCESS_TOKEN` env vars
2. `gh auth token` from the [GitHub CLI](https://cli.github.com/) — **no config needed if you're already logged in**

To pass a token explicitly:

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

### Rate limits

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

See [`CLAUDE.md`](./CLAUDE.md) for the architecture tour, key patterns, and the recipe for adding new tools.

---

## Star history

<a href="https://star-history.com/#Lipdog/fossick-mcp&Date">
  <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=Lipdog/fossick-mcp&type=Date" width="600" />
</a>

---

## License

[MIT](./LICENSE) — fossick away.
