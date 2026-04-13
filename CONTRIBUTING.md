# Contributing to Fossick

Thanks for your interest. Fossick is a small, focused MCP server — contributions that keep it that way are very welcome.

## Quick start

```bash
git clone https://github.com/Lipdog/fossick-mcp.git
cd fossick-mcp
uv sync
uv run pytest        # 200+ tests, no network
```

You'll need:
- Python 3.11+
- [uv](https://docs.astral.sh/uv/)

## Running tests

| Command | Scope |
|---|---|
| `uv run pytest` | Unit + registration. No network. The default. |
| `uv run pytest -m live` | Live integration tests against real GitHub. Needs a `GH_TOKEN` or `gh` CLI auth. Auto-skipped without one. |

Live tests are pinned against `modelcontextprotocol/python-sdk@v1.14.0` so they don't break when upstream changes. CI runs unit + registration on every PR; live integration runs on `main`, the nightly schedule, and manual `workflow_dispatch`.

## Architecture

Read [`CLAUDE.md`](./CLAUDE.md) first — it has the file layout, key patterns, and the recipe for adding a new tool. The codebase is small (~2k lines of source) and easy to navigate.

The short version:
- `src/fossick/server.py` — FastMCP instance
- `src/fossick/tools/` — one file per tool, plus `_common.py` for shared helpers
- `src/fossick/github_client.py` — async httpx wrapper with rate limiting and retry
- `src/fossick/hints.py` — rule-based next-step suggestion engine
- `src/fossick/cache.py` — in-memory TTL cache

## Adding a new tool

The full recipe lives in [`CLAUDE.md` § Adding a new tool](./CLAUDE.md#adding-a-new-tool). At a high level:

1. Create `src/fossick/tools/my_tool.py`
2. Decorate with `@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True))`
3. Wrap the body in `try/except Exception as e: raise http_error_to_tool_error(e, tool="my_tool", ...)`
4. Add hint rules in `hints.py`
5. Import the module in `server.py`
6. Add a smoke test in `tests/integration/test_tools_smoke.py`

## Code conventions

- **No emojis** in code, docstrings, or documentation.
- **No `from __future__ import annotations`** in tool files — FastMCP needs runtime type introspection for JSON Schema generation.
- **Optional string params use `str = ""`** (not `str | None`). Optional int params use `int = 0`. This produces cleaner JSON Schema.
- **All tools return `str`** — formatted text with hints appended via `format_hints()`.
- **Never raise a bare `ToolError(f"Error: {e}")`** — always go through `http_error_to_tool_error()` so the HTTP status drives the right next-step hint.

## Discovery scope

Fossick is intentionally narrow: it's for **finding and evaluating new code, libraries, and packages**. It is _not_ for code archaeology (git history, blame, PR tracking, version diffs). If a feature would push Fossick toward those use cases, it probably belongs in `git` / `gh` CLI tooling instead.

When in doubt, default to **cutting features rather than adding them**. Three similar lines of code beats a premature abstraction. A new tool needs a clear, distinct role in the discovery workflow that the existing seven don't already cover.

## Submitting a change

1. Open an issue first if it's a non-trivial change — better to align on direction before writing code.
2. Branch off `main`.
3. Add tests for new behavior, especially error-classifier branches.
4. Run `uv run pytest` locally and make sure it's green.
5. Open a PR with a description of the _why_, not just the _what_.

## Reporting bugs

Open a [GitHub issue](https://github.com/Lipdog/fossick-mcp/issues) with:
- What you ran (`uvx fossick-mcp ...` or the MCP client + tool call)
- Expected vs actual behavior
- Any error message or stack trace
- Your `uv --version`, `python --version`, and OS

## License

By contributing, you agree your contributions will be licensed under the MIT License (see [`LICENSE`](./LICENSE)).
