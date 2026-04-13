<div align="center">
  <img src="assets/logo.png" alt="Fossick" width="220" />

  <h3>Prospect across all of GitHub from your AI agent.</h3>

  <p><strong>Find libraries, discover gems, search code patterns, and read real production code — across 200M+ repos, PyPI, and npm.</strong></p>

  <p>
    <a href="https://pypi.org/project/fossick-mcp/"><img alt="PyPI" src="https://img.shields.io/pypi/v/fossick-mcp?color=blue&label=pypi"></a>
    <a href="https://pypi.org/project/fossick-mcp/"><img alt="Downloads" src="https://img.shields.io/pypi/dm/fossick-mcp?color=blue"></a>
    <a href="https://github.com/Lipdog/fossick-mcp/actions/workflows/test.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/Lipdog/fossick-mcp/test.yml?branch=main&label=tests"></a>
    <a href="https://github.com/Lipdog/fossick-mcp/commits/main"><img alt="Last commit" src="https://img.shields.io/github/last-commit/Lipdog/fossick-mcp?color=blue"></a>
    <a href="./LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/license-MIT-green"></a>
    <a href="https://www.python.org/"><img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11+-blue"></a>
    <a href="https://modelcontextprotocol.io/"><img alt="MCP Protocol" src="https://img.shields.io/badge/MCP-1.0-orange"></a>
  </p>

  <p>
    <a href="https://cursor.com/en/install-mcp?name=fossick&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyJmb3NzaWNrLW1jcCJdfQ%3D%3D"><img alt="Install in Cursor" src="https://cursor.com/deeplink/mcp-install-dark.svg"></a>
    <a href="https://insiders.vscode.dev/redirect/mcp/install?name=fossick&config=%7B%22command%22%3A%22uvx%22%2C%22args%22%3A%5B%22fossick-mcp%22%5D%7D"><img alt="Install in VS Code" src="https://img.shields.io/badge/VS_Code-Install_Server-0098FF?style=flat-square&logo=visualstudiocode&logoColor=white"></a>
  </p>
</div>

---

## Contents

- [What is Fossick](#what-is-fossick)
- [Examples](#examples)
- [Installation](#installation)
- [Tools](#tools)
- [Why Fossick](#why-fossick)
- [Fossick vs alternatives](#fossick-vs-alternatives)
- [FAQ](#faq)
- [Configuration](#configuration)
- [Development](#development)
- [License](#license)

---

## What is Fossick

> **fossick** /ˈfɒsɪk/ _verb_ (Australian/NZ) — to prospect or rummage for gems, especially the small-scale kind of mining where you sift creek beds and old tailings looking for what bigger operators missed.

That's exactly what this tool does — but for code.

Fossick gives your AI agent seven read-only tools to **prospect across all of GitHub, PyPI, and npm**, covering the full discovery loop end-to-end:

1. **Search and discover.** Sift 200M+ repos with multi-query relevance ranking, find the small-but-good libraries that bigger tools bury, look up packages on PyPI and npm.
2. **Drill into any repo without cloning.** Browse a remote repo's tree with depth and glob filters, read any file at any branch/tag/commit, and goto-definition for any class, function, or type via tree-sitter AST queries — all on remote GitHub, no local checkout needed.
3. **Search code patterns across all of GitHub.** Full-text, regex, qualifier-aware search across every public file — find how an API is _actually_ used in production, not just in the docs.

Useful any time you'd benefit from your agent reaching into the world's largest code corpus:

- **Pick the right library.** Find a small, focused, actively-maintained option for any task — not just the most popular one.
- **Discover hidden gems.** Surface the 500-star library that ranks higher on _relevance_ than the 50,000-star incumbent.
- **Drill into a repo you found.** Walk its layout, read its README, find where its core API is defined — without `git clone`.
- **Find usage patterns in real code.** Search how an API is called in production, then read the matched files in context.
- **Get inspired.** See how others structured similar projects, what patterns they used, what tradeoffs they made.
- **Stay current.** Discover what's trending, just-released, or new in an ecosystem — past your model's training cutoff.

It does **not** do code archaeology — git blame, PR history, version diffs. Reach for `git` and `gh` for that.

---

## Examples

### Pick the right library for a new project

> _"I need a Rust TUI library — something newer than ratatui."_

The agent runs the full evaluation loop in one turn:

1. **`search_repos`** with multiple query phrasings (`"rust tui terminal"`, `"rust terminal ui framework"`) filtered by stars, language, and recency
2. **`list_tags`** on the top candidates — is it actively maintained?
3. **`repo_tree`** + **`get_file`** to read the README and core API
4. **`search_code`** for real import statements in other repos — is anyone actually using it?

You get back 3 ranked options with stars, last release dates, and adoption signal. No browser tabs needed.

### Find how real projects use an API

> _"How do people set up structlog with asyncio in production?"_

The agent calls **`search_code`** for `structlog configure_once asyncio` filtered to Python, then **`get_file`** on the best match to read the full setup in context — not just a snippet.

### Look up a specific symbol

> _"Where is the `Result` class defined in tokio?"_

**`find_symbol`** with `repo="tokio-rs/tokio"`, `name="Result"` returns the actual AST-matched definition with file path and line number — no substring guessing.

### Check if a package is still alive

> _"Is the requests library still maintained?"_

**`search_packages`** for the PyPI metadata, then **`list_tags`** for the latest release date. Done in two calls.

---

## Installation

> **Prerequisite:** [uv](https://docs.astral.sh/uv/) — install with `curl -LsSf https://astral.sh/uv/install.sh | sh`.
> Then `uvx` will download and run Fossick on demand. No clone needed.

### Claude Code

Three install scopes. Pick the one that matches how you want Fossick to be available — globally, shared with your team, or just for you in one project. The scope flag controls where the config gets written ([Claude Code MCP scopes](https://code.claude.com/docs/en/mcp)).

#### Global (recommended for personal use)

Available in **every project** on your machine. Stored in `~/.claude.json`, private to your user account.

```bash
claude mcp add fossick --scope user uvx fossick-mcp
```

#### Team-shared (committed to git)

Stored in `.mcp.json` at the project root, **checked into version control**. Anyone who clones the repo gets the same MCP server. Use this when the whole team should have Fossick.

```bash
claude mcp add fossick --scope project uvx fossick-mcp
```

#### This project only (default)

**Local scope** is the default. Only enabled in the current project, only for you. Stored in `~/.claude.json` under this project's path — not committed, not shared with collaborators.

```bash
claude mcp add fossick uvx fossick-mcp
```

#### Manual install

If you'd rather skip the CLI, write the config yourself. The JSON shape is the same regardless of scope — only the file changes:

- `~/.claude.json` for user / local scope
- `.mcp.json` (project root) for project scope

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

[![Install in Cursor](https://cursor.com/deeplink/mcp-install-dark.svg)](https://cursor.com/en/install-mcp?name=fossick&config=eyJjb21tYW5kIjoidXZ4IiwiYXJncyI6WyJmb3NzaWNrLW1jcCJdfQ%3D%3D)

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

[![Install in VS Code](https://img.shields.io/badge/VS_Code-Install_Server-0098FF?style=flat-square&logo=visualstudiocode&logoColor=white)](https://insiders.vscode.dev/redirect/mcp/install?name=fossick&config=%7B%22command%22%3A%22uvx%22%2C%22args%22%3A%5B%22fossick-mcp%22%5D%7D)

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
codex mcp add fossick -- uvx fossick-mcp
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

## Fossick vs alternatives

Other MCP servers in this space solve different problems. Here's how Fossick is actually different.

### Fossick covers a complete three-phase workflow

Most "GitHub MCP" servers stop at search. Fossick does all three phases of an actual discovery session in one server:

1. **Discover** — multi-query search, smart relevance ranking, freshness/language/star filters, PyPI + npm lookup. Surfaces the small-but-good options, not just the popular ones.
2. **Drill down** into any public repo (no clone needed) — browse the file tree with depth + glob filters, read any file at any branch/tag/commit, and run **tree-sitter AST queries** to goto-definition for any class, function, or type. This drill-down phase is where most agents lose track; Fossick's hint chain keeps them on rails.
3. **Search code patterns** across all of GitHub — full-text, regex, qualifier-aware search across every public file. Find how an API is _actually_ used in production.

The drill-down phase is the underrated part. Once you've identified a candidate, Fossick lets your agent walk its layout, read its README, find where `class Foo` is defined, and pull the exact file that defines its main API — all without cloning, all on remote GitHub.

### Capability matrix

| Capability | Fossick | [octocode-mcp](https://github.com/bgauryy/octocode-mcp) | [github-mcp-server](https://github.com/github/github-mcp-server) | WebFetch |
|---|:---:|:---:|:---:|:---:|
| **Search public GitHub repos** (multi-query, smart rank) | ✅ | ✅ | ✅ | — |
| **Browse a remote repo's tree** (depth + glob) | ✅ | ✅ | ✅ | — |
| **Read remote files at any ref** | ✅ | ✅ | ✅ | — |
| **AST-aware symbol search across any public repo** (no clone) | **✅** | local only | — | — |
| **Full-text code search across all of GitHub** | ✅ | ✅ | ✅ | — |
| **PyPI + npm package lookup** | ✅ | npm only | — | — |
| **Hint-chained workflow** (next-step suggestions) | **✅** | — | — | — |
| **Local filesystem search + LSP** | — | **✅** | — | — |
| **GitLab support** | — | **✅** | — | — |
| **Manage your own GitHub** (issues, PRs, Actions, security) | — | — | **✅** | — |
| **Skills marketplace** (planning, RFC, PR review, doc writer) | — | **✅** | — | — |
| **Fetch arbitrary URLs** | — | — | — | **✅** |
| **Read-only / safe to auto-approve** | ✅ | partial | partial (writes by default) | ✅ |
| **Always-on tool count** | **7** | many (GitHub + local + LSP + skills) | many (multiple toolsets) | 1 |

### When to pick which

- **Pick Fossick** when you want a focused, lightweight server for searching, drilling into, and reading public GitHub code — and you care about agent token budget.
- **Pick octocode-mcp** when you spend most of your time in **local** codebases (it has full LSP), or when you want its broader "skills" surface (planning, RFC writing, doc generation).
- **Pick github-mcp-server** when you need an agent that can **act on** your own repos — file issues, open PRs, run workflows, audit security alerts.
- **Use WebFetch** for one-off URL grabs that aren't repo-shaped.

These are complementary. A typical setup: **Fossick + github-mcp-server + WebFetch**. Add octocode if you also want LSP on local files.

### A note on token consumption

Every MCP server you connect to loads its **tool schemas into your agent's context on every turn**. The schemas never leave context until the session ends, so a 30-tool server costs you that overhead on every message — even on turns that don't use any of its tools.

Fossick is built lean for a reason:

- **7 tools, not 30+.** Smaller always-on schema footprint than tools-everything servers.
- **Outputs are formatted markdown, not JSON dumps.** A `search_repos` call returns a clean ranked list; you don't wade through wrapper objects and unused fields.
- **TTL caching** prevents repeated identical calls from re-paying token costs.
- **Hint chaining** means each tool response includes the next sensible action, so the agent doesn't burn turns on "what should I do next?" reasoning.
- **Multi-query search** runs N phrasings in **one call** with merged + ranked results — saves N - 1 round trips.
- **`find_symbol`** uses tree-sitter to return the exact AST-matched definition snippet, not the whole file.

Token efficiency matters most in multi-server setups — every byte you save on Fossick's overhead is a byte the rest of the session can spend on real work.

---

## FAQ

<details>
<summary><b>Do I need a GitHub token?</b></summary>

Yes — without one you'll hit GitHub's 60-requests-per-hour unauthenticated limit almost immediately. The easiest path is to install the [GitHub CLI](https://cli.github.com/) and run `gh auth login` once. Fossick picks up your token automatically. No need to pass anything in the MCP config.

</details>

<details>
<summary><b>Why <code>uvx</code> instead of <code>pip install</code>?</b></summary>

`uvx` runs Fossick in a transient, isolated environment without polluting your global Python. It downloads on first use, caches for subsequent runs, and updates effortlessly. You also don't need to manage a virtualenv or worry about Python version conflicts. If you'd rather use pip, `pip install fossick-mcp` works — just point your MCP client at the installed `fossick-mcp` binary.

</details>

<details>
<summary><b>Does Fossick use my GitHub API quota?</b></summary>

Yes. Every search, file fetch, and tag list counts against your token's rate limits. Fossick splits requests across two buckets — Search API (30/min) and Core API (5,000/hr) — and pauses automatically when either is exhausted. For most discovery sessions you'll never hit the limits.

</details>

<details>
<summary><b>Will it work with MCP client X?</b></summary>

If your client supports the standard MCP `stdio` transport, yes. The standard `uvx fossick-mcp` config works in Claude Code, Claude Desktop, Cursor, Windsurf, VS Code, Cline, Codex, and most others. See the [Installation](#installation) section for client-specific snippets.

</details>

<details>
<summary><b>Does Fossick search private repos?</b></summary>

Only those your GitHub token can access. The token's permissions are the only constraint — Fossick doesn't have its own ACL layer. If your token can read a private repo, Fossick can search it; if not, it can't.

</details>

<details>
<summary><b>Why doesn't it do <code>git blame</code> / PR history / version diffs?</b></summary>

Deliberate scope decision. Code archaeology (who changed what, why, when) is a different shape of problem and is well-served by `git` and the `gh` CLI. Fossick stays focused on the discovery workflow — finding and evaluating, not investigating.

</details>

<details>
<summary><b>How fresh is the data?</b></summary>

Live from GitHub on every request. Fossick caches search results for 120s, branch-pinned content for 300s, and SHA-pinned content for 1h to avoid hammering the API on repeated calls — but anything past the cache TTL is a fresh fetch.

</details>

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

### Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)

### Setup

```bash
git clone https://github.com/Lipdog/fossick-mcp.git
cd fossick-mcp
uv sync
```

### Run

Launch the MCP server on stdio (for manual testing or local MCP-client config):

```bash
uv run fossick-mcp
```

### Test

Unit and registration tests — no network, runs in seconds:

```bash
uv run pytest
```

Live integration tests — hits real GitHub against pinned `modelcontextprotocol/python-sdk@v1.14.0`:

```bash
uv run pytest -m live
```

### Build

```bash
uv build
```

Produces `dist/fossick_mcp-<version>.tar.gz` and the corresponding wheel.

### Architecture

See [`CLAUDE.md`](./CLAUDE.md) for the full architecture tour, key patterns, and the recipe for adding new tools.

---

## Star history

<a href="https://star-history.com/#Lipdog/fossick-mcp&Date">
  <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=Lipdog/fossick-mcp&type=Date" width="600" />
</a>

---

## License

[MIT](./LICENSE) — fossick away.
