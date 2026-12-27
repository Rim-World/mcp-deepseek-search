# mcp-deepseek-search

![Python](https://img.shields.io/badge/python-3.12%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![MCP](https://img.shields.io/badge/MCP-stdio-2f6feb)

[简体中文](README.md) | English

This project wraps the official [DeepSeek Web Search, Fetch, and Image Search APIs](https://api-docs.deepseek.com/zh-cn/guides/search) into a local `stdio` MCP server. MCP clients such as Claude Code, Antigravity, Cursor, and DeepSeek Harness can search the web, read webpages, and search images directly.

The server runs locally with only a `DEEPSEEK_API_KEY`. You do not need a hosted proxy or an open local port. Current version **0.8.0**, licensed under MIT.

## Why Use This Project

- **Low context usage**: Default `compact` mode returns concise Markdown. Web search defaults to 10 results with 800-character summaries, image search shows 1 primary image link per source, and fetch caps page text at 200,000 characters with pagination. Pass `response_format="raw"` when you need the full upstream JSON.
- **Simple tool names**: The server exposes three short tools (`search`, `fetch`, and `image_search`) with concise descriptions. MCP hosts usually add the configured server name as a prefix (for example, `mcp__deepseek__search` in Claude Code and DSH when the server name is `deepseek`).
- **Quota protection**: In-process rate limits match official endpoint quotas (Search 100 QPS, Fetch 25 QPS, max 8 concurrent requests). Timeouts, a 16 MiB response cap, and bounded retries prevent runaway loops from draining your balance.
- **Direct official API calls**: The server calls only `/v1/tools/search` and `/v1/tools/fetch` on `https://api.deepseek.com`. It keeps no cache or database, does not download images, and never reads local files.
- **Thoroughly tested**: Tested across DSH, Claude Code, and Antigravity. It fixes upstream bugs and design defects, and aligns `search` and `fetch` behavior and output with the official DSH implementation.
- **Full image search support**: Supports DeepSeek's Search API image retrieval launched on 2026-12-25, including both `text_to_image` and `image_to_image`.

## Quick Start

Requires Python 3.12 or newer and a `DEEPSEEK_API_KEY` from the [DeepSeek Platform](https://platform.deepseek.com/api_keys).

### 1. Download and Install

**Option A: Install from GitHub Releases (no Git required)**

Download `mcp_deepseek_search-0.8.0-py3-none-any.whl` from the [Releases page](https://github.com/Rim-World/mcp-deepseek-search/releases/latest), then install it into Python (pick one):

```bash
# Install with pip (works inside any virtual environment)
pip install mcp_deepseek_search-0.8.0-py3-none-any.whl

# Or install as an isolated global command with uv
uv tool install mcp_deepseek_search-0.8.0-py3-none-any.whl
```

> Note: A `.whl` file is a Python package, not a double-clickable installer. After installing it, add the server to your MCP client in Step 2 below.

**Option B: Install from Source**

```bash
git clone https://github.com/Rim-World/mcp-deepseek-search
cd mcp-deepseek-search
uv sync
```

If you do not use `uv`, run `pip install -e .` inside your Python environment instead.

### 2. Configure Your MCP Client

Step 1 installs a local CLI binary. Agents do not auto-discover it; add it to each client's config file:

| Client | Global Config File | Format & Notes |
| --- | --- | --- |
| Claude Code | `~/.claude.json` | JSON below (or `claude mcp`); trust a new folder first before stdio MCP starts |
| Antigravity | `~/.gemini/config/mcp_config.json` | JSON below (or `agy mcp`) |
| Cursor | `~/.cursor/mcp.json` | JSON below (also supports project-level `.cursor/mcp.json`) |
| Codex | `~/.codex/config.toml` | TOML below (or `codex mcp add`) |

**JSON Config (Claude Code / Antigravity / Cursor)**

If you installed `mcp-deepseek-search` from a Release:

```json
{
  "mcpServers": {
    "deepseek": {
      "command": "mcp-deepseek-search",
      "env": {
        "DEEPSEEK_API_KEY": "<YOUR_DEEPSEEK_API_KEY>"
      }
    }
  }
}
```

If you run from a cloned repository with `uv` (or set `command` to your venv Python executable and `args` to `["-m", "mcp_deepseek_search"]`):

```json
{
  "mcpServers": {
    "deepseek": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "<ABSOLUTE_PATH_TO_REPO>",
        "mcp-deepseek-search"
      ],
      "env": {
        "DEEPSEEK_API_KEY": "<YOUR_DEEPSEEK_API_KEY>"
      }
    }
  }
}
```

**TOML Config (Codex `~/.codex/config.toml`)**

```toml
[mcp_servers.deepseek]
command = "mcp-deepseek-search"

[mcp_servers.deepseek.env]
DEEPSEEK_API_KEY = "<YOUR_DEEPSEEK_API_KEY>"
```

## Tools

All three tools accept `response_format`: `"compact"` (default) returns bounded Markdown, and `"raw"` returns the complete upstream JSON.

### 1. `search` — Web Search

Searches the web by query. Default output includes source links, summaries up to 800 characters, and publication dates. In `raw` mode, set `need_content=true` to include page content and request up to 50 results.

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `query` | string | Yes | — | Search query (1 to 10,000 characters; supports operators below) |
| `count` | integer | No | `10` | Result count (1 to 10 in `compact`, 1 to 50 in `raw`) |
| `ori_question` | string \| null | No | `null` | Original user question to help upstream understand intent |
| `localization` | string | No | `""` | Optional IPv4/IPv6 address for localized search; omit if unknown |
| `need_content` | boolean | No | `false` | Return full page content (`raw` mode only) |
| `response_format` | string | No | `"compact"` | `"compact"` or `"raw"` |

`query` supports these search operators, which can be combined:

| Operator | Example | Effect |
| --- | --- | --- |
| `site:` / `-site:` | `DeepSeek site:github.com -site:example.com` | Include or exclude domains (join multiple sites with `OR`) |
| `-` / `-"..."` | `DeepSeek -ads -"release notes"` | Exclude a keyword or exact phrase |
| `"..."` | `DeepSeek "exact phrase"` | Match an exact phrase |
| `lang:` | `DeepSeek lang:en,zh` | Filter by language |
| `after:` / `before:` | `DeepSeek after:2025-01-01 before:2026-06-01` | Filter by publication date range |

### 2. `fetch` — Webpage Fetch

Fetches a single public HTTP/HTTPS webpage as Markdown. `max_length` counts page body characters only; headers, title, and pagination notices do not count against the budget.

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `url` | string | Yes | — | Public HTTP/HTTPS URL (up to 8,192 characters) |
| `max_length` | integer | No | `200000` | Max body characters in `compact` mode (1 to 1,000,000) |
| `start_index` | integer | No | `0` | Starting character offset in `compact` mode (0 to 16,777,216) |
| `response_format` | string | No | `"compact"` | `"compact"` or `"raw"` |

Note: This server does not cache pages. Each paginated `start_index` call triggers a new DeepSeek Fetch request. The default `200000` budget reads most long pages in one call, so avoid lowering it unnecessarily.

### 3. `image_search` — Image Search

Supports `text_to_image` and `image_to_image` search. It returns source page URLs and temporary image links (valid for 7 days). It does not download images locally or return image content blocks.

| Parameter | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| `type` | string | Yes | — | `"text_to_image"` or `"image_to_image"` |
| `query` | string \| null | Conditional | `null` | Query text (required for `text_to_image`, optional for `image_to_image`) |
| `image` | object \| null | Conditional | `null` | Required for `image_to_image`; contains `url`, `base64`, and `region` |
| `count` | integer | No | `10` | Result count (1 to 10 in `compact`, 1 to 50 in `raw`) |
| `ori_question` | string \| null | No | `null` | Original user question |
| `localization` | string | No | `""` | Optional IPv4/IPv6 address; omit if unknown |
| `need_content` | boolean | No | `false` | Return text/image content array (`raw` mode only) |
| `response_format` | string | No | `"compact"` | `"compact"` or `"raw"` |
| `include_all_image_links` | boolean | No | `false` | Default shows 1 primary image link per source; set `true` to list all links |

`image` object fields (provide either `url` or `base64`, not both):

- `url`: Public HTTP/HTTPS image URL (preferred in chat; local file paths are not supported).
- `base64`: Pure standard Base64 image string (decoded size <= 32 MiB, no `data:` prefix; intended for scripts or host encoders, not manual chat encoding).
- `region`: Optional normalized crop box `{x_min, y_min, x_max, y_max}` in `[0, 1]`.

## Pricing, Rate Limits, and Troubleshooting

- **Official pricing**: Search (text and image) and Fetch cost **5 CNY per 1,000 requests**. Only HTTP `200` responses with valid content are billed, regardless of `count` (see [official docs](https://api-docs.deepseek.com/zh-cn/guides/search)).
- **Rate limits and timeouts**: Single-process limits are **100 QPS** for Search, **25 QPS** for Fetch, and max 8 in-flight requests. Connect timeout is 10 s, read timeout is 60 s, total call deadline is 120 s, and max response size is 16 MiB.
- **Error handling**: Validation errors, missing keys, and upstream failures return MCP tool errors (`isError=true`) without exposing API keys or user input values.

| Status Code | Common Cause |
| --- | --- |
| `400` | Invalid arguments, or unreachable/unsupported query image in `image_to_image` |
| `401` | `DEEPSEEK_API_KEY` is missing or invalid |
| `402` | Insufficient DeepSeek account balance |
| `403` | Fetch request rejected by upstream safety policy |
| `404` | Fetch found no usable page content (for example, blocked site or non-webpage) |
| `408` / `429` / `5xx` | Timeout, rate limit, or upstream error; retries automatically up to 3 attempts |

## Local Development and Testing

Tests use a local loopback mock upstream. They never call the real DeepSeek API and incur no cost:

```bash
uv sync --locked --group dev
uv run --no-sync ruff check src tests
uv run --no-sync pytest -q
```

## Links and License

- Docs: [DeepSeek Search & Fetch Guide](https://api-docs.deepseek.com/zh-cn/guides/search) · [Search API](https://api-docs.deepseek.com/zh-cn/api/search) · [Fetch API](https://api-docs.deepseek.com/zh-cn/api/fetch) · [MCP Protocol](https://modelcontextprotocol.io)
- Repositories: [Rim-World/mcp-deepseek-search](https://github.com/Rim-World/mcp-deepseek-search) · [Releases](https://github.com/Rim-World/mcp-deepseek-search/releases) · [Issues](https://github.com/Rim-World/mcp-deepseek-search/issues) · Upstream [weigu77/deepseek-scout-mcp](https://github.com/weigu77/deepseek-scout-mcp)
- License: **MIT License**. Maintained as a fork of `weigu77/deepseek-scout-mcp`. The original upstream MIT license is preserved in [`LICENSE`](LICENSE), and additions in this repository are also licensed under MIT.
