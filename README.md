# mcp-deepseek-search

![Python](https://img.shields.io/badge/python-3.12%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![MCP](https://img.shields.io/badge/MCP-stdio-2f6feb)

简体中文 | [English](README.en.md)

把 [DeepSeek 官方网页搜索、网页抓取与图片搜索 API](https://api-docs.deepseek.com/zh-cn/guides/search) 封装为本地 `stdio` MCP 服务，让 Claude Code、Antigravity、Cursor、DeepSeek Harness 等 MCP 客户端直接联网查资料、读网页和找图。

纯本地运行，只需要一个 `DEEPSEEK_API_KEY`，无需搭建中间托管服务或开放本地端口。当前版本 **0.8.0**，MIT 开源。

## 为什么用这个项目

- **省上下文**：默认 `compact` 模式只给模型返回精简 Markdown（搜索默认 10 条且单条摘要限 800 字符；搜图每条默认只留 1 个主图片链接；抓取默认上限 200,000 字符且支持分页续读），需要原始完整数据时传 `response_format="raw"` 即可。
- **极简调用**：服务端暴露三个简短工具名 `search`、`fetch`、`image_search` 并附带简明说明。客户端通常会自动加上配置的服务名前缀（例如服务名设为 `deepseek` 时，在 Claude Code 与 DSH 中会显示为 `mcp__deepseek__search` 等）。
- **防误操作**：进程内按官方配额限速（Search 100 QPS、Fetch 25 QPS，最多 8 个并发），并带有总超时、响应体积上限与有限重试，避免异常循环消耗余额。
- **数据安全**：仅请求 `https://api.deepseek.com` 的 `/v1/tools/search` 与 `/v1/tools/fetch`，无缓存、无数据库，不下载图片、不读取本机文件。
- **测试完备**：本项目在DSH、ClaudeCode、Antigravity中都经过全面测试，修复了上游的大量低级错误和设计问题，search和fetch的设计与结果经测试与DSH官方实现对齐。
- **功能全面**：支持deepseek官方于2026年12月25日推出的最新Search API图片检索功能，包括以图搜图和以文搜图。

## 快速开始

需要 Python 3.12 及以上版本，以及在 [DeepSeek 开放平台](https://platform.deepseek.com/api_keys) 申请的 `DEEPSEEK_API_KEY`。

### 1. 下载并安装

**方式 A：从 GitHub Releases 下载安装包（无需安装 Git）**

在 [Releases 页面](https://github.com/Rim-World/mcp-deepseek-search/releases/latest) 下载 `mcp_deepseek_search-0.8.0-py3-none-any.whl`，然后安装到本机 Python 环境（二选一）：

```bash
# 使用 pip 安装（可装入任意虚拟环境）
pip install mcp_deepseek_search-0.8.0-py3-none-any.whl

# 或使用 uv 安装为独立全局命令
uv tool install mcp_deepseek_search-0.8.0-py3-none-any.whl
```

> 说明：`.whl` 是 Python 安装包，不能双击直接运行；安装完成后按下方第 2 步配置到 MCP 客户端即可。

**方式 B：从源码安装（适合开发者或自行修改）**

```bash
git clone https://github.com/Rim-World/mcp-deepseek-search
cd mcp-deepseek-search
uv sync
```

如果不使用 `uv`，也可以用 `pip install -e .` 安装到现有 Python 环境。

### 2. 配置到 MCP 客户端

第 1 步装好的是本地命令行程序，各 Agent 不会自动发现，需分别写入所使用客户端的配置文件：

| 客户端 | 全局配置文件 | 格式与说明 |
| --- | --- | --- |
| Claude Code | `~/.claude.json` | 下方 JSON（也可用 `claude mcp` 命令）；新目录首次使用需先信任工作区 |
| Antigravity | `~/.gemini/config/mcp_config.json` | 下方 JSON（也可用 `agy mcp` 命令） |
| Cursor | `~/.cursor/mcp.json` | 下方 JSON（也支持项目级 `.cursor/mcp.json`） |
| Codex | `~/.codex/config.toml` | 下方 TOML（也可用 `codex mcp add` 命令） |

**JSON 配置（Claude Code / Antigravity / Cursor 等）**

通过 Release 安装全局命令后：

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

从源码目录使用 `uv` 启动（也可把 `command` 改为虚拟环境 Python 路径、`args` 改为 `["-m", "mcp_deepseek_search"]`）：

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

**TOML 配置（Codex `~/.codex/config.toml`）**

```toml
[mcp_servers.deepseek]
command = "mcp-deepseek-search"

[mcp_servers.deepseek.env]
DEEPSEEK_API_KEY = "<YOUR_DEEPSEEK_API_KEY>"
```

## 工具说明

三个工具都支持 `response_format` 参数：默认 `"compact"` 返回精简 Markdown，`"raw"` 返回完整的上游 JSON。

### 1. `search` — 网页搜索

按关键词搜索网页，默认返回来源链接、限长摘要（最多 800 字符）与发布日期；`raw` 模式可开启 `need_content=true` 获取网页正文并拉取最多 50 条结果。

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- | --- |
| `query` | string | 是 | — | 搜索词（1 至 10,000 字符，支持下方搜索语法） |
| `count` | integer | 否 | `10` | 返回条数；`compact` 为 1 至 10，`raw` 为 1 至 50 |
| `ori_question` | string \| null | 否 | `null` | 用户原始问题，帮助上游理解搜索意图 |
| `localization` | string | 否 | `""` | 可选 IPv4/IPv6 地址，用于本地化搜索；不清楚时留空 |
| `need_content` | boolean | 否 | `false` | 是否返回网页正文（仅 `raw` 模式有效） |
| `response_format` | string | 否 | `"compact"` | `"compact"` 或 `"raw"` |

`query` 支持组合使用以下搜索语法：

| 语法 | 示例 | 作用 |
| --- | --- | --- |
| `site:` / `-site:` | `DeepSeek site:github.com -site:example.com` | 限定或排除站点（多个站点可用 `OR`） |
| `-` / `-"..."` | `DeepSeek -广告 -"release notes"` | 排除关键词或短语 |
| `"..."` | `DeepSeek "精确短语"` | 精确匹配短语 |
| `lang:` | `DeepSeek lang:zh,en` | 限定语言 |
| `after:` / `before:` | `DeepSeek after:2025-01-01 before:2026-06-01` | 限定发布日期范围 |

### 2. `fetch` — 网页抓取

把单个公开 HTTP/HTTPS 网页转为 Markdown 正文。`max_length` 只计算正文字符数，页头、标题与分页提示不占预算。

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- | --- |
| `url` | string | 是 | — | 公开 HTTP/HTTPS 网页地址（最多 8,192 字符） |
| `max_length` | integer | 否 | `200000` | `compact` 正文字符上限（1 至 1,000,000） |
| `start_index` | integer | 否 | `0` | `compact` 正文起始字符偏移（0 至 16,777,216），超长时按提示续读 |
| `response_format` | string | 否 | `"compact"` | `"compact"` 或 `"raw"` |

注意：服务本身不缓存网页，每次用 `start_index` 分页续读都会重新向 DeepSeek 请求一次。默认 `200000` 足以一次读完绝大多数长文，不必刻意调小预算。

### 3. `image_search` — 图片搜索

支持以文搜图（`text_to_image`）和以图搜图（`image_to_image`）。返回的是图片来源页与临时图片链接（7 天后过期），不下载本地图片，也不返回图片像素块。

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- | --- |
| `type` | string | 是 | — | `"text_to_image"` 或 `"image_to_image"` |
| `query` | string \| null | 条件必填 | `null` | 搜索词；以文搜图必填，以图搜图可选 |
| `image` | object \| null | 条件必填 | `null` | 以图搜图必填，含 `url`、`base64`、`region` |
| `count` | integer | 否 | `10` | 返回条数；`compact` 为 1 至 10，`raw` 为 1 至 50 |
| `ori_question` | string \| null | 否 | `null` | 用户原始问题 |
| `localization` | string | 否 | `""` | 可选 IPv4/IPv6 地址，不清楚时留空 |
| `need_content` | boolean | 否 | `false` | 是否返回图文正文数组（仅 `raw` 模式有效） |
| `response_format` | string | 否 | `"compact"` | `"compact"` 或 `"raw"` |
| `include_all_image_links` | boolean | 否 | `false` | 默认每源只显示 1 个主图片链接；设为 `true` 时列出全部可用链接 |

`image` 参数说明（`url` 与 `base64` 二选一）：

- `url`：公开可访问的 HTTP/HTTPS 图片链接（聊天对话中优先使用；不支持传本机文件路径）。
- `base64`：纯标准 Base64 图片字符串（解码不超过 32 MiB，不含 `data:` 前缀；适合程序或宿主代为编码，不适合让聊天模型手工拼写）。
- `region`：可选相对裁剪框 `{x_min, y_min, x_max, y_max}`（范围 0 至 1）。

## 费用、限速与报错排查

- **官方计费**：Search（文本与图片同价）与 Fetch 均为 **5 元 / 1,000 次**，仅对 HTTP `200` 且返回有效内容的请求计费，与 `count` 无关（以[官方文档](https://api-docs.deepseek.com/zh-cn/guides/search)为准）。
- **限速与超时**：单进程内 Search 限 **100 QPS**、Fetch 限 **25 QPS**、最多 8 个在途请求；连接超时 10 秒、读取超时 60 秒、单次调用总时限 120 秒、响应体上限 16 MiB。
- **常见错误码**：参数校验失败、缺 Key 或上游异常都会直接返回工具错误（`isError=true`），不暴露 API Key 或用户输入值。

| 状态码 | 常见原因 |
| --- | --- |
| `400` | 参数无效，或以图搜图时目标图片无法访问、格式不支持 |
| `401` | `DEEPSEEK_API_KEY` 未配置或无效 |
| `402` | DeepSeek 账号余额不足 |
| `403` | Fetch 请求被上游安全策略拒绝 |
| `404` | Fetch 未获取到有效正文（例如目标站拦截或非网页内容） |
| `408` / `429` / `5xx` | 超时、触发限速或服务端波动；自动按规则最多尝试 3 次 |

## 本地开发与测试

测试使用本机回环模拟上游，不调用真实 DeepSeek API，不产生费用：

```bash
uv sync --locked --group dev
uv run --no-sync ruff check src tests
uv run --no-sync pytest -q
```

## 相关链接与许可

- 文档：[DeepSeek 搜索与抓取指南](https://api-docs.deepseek.com/zh-cn/guides/search) · [Search API](https://api-docs.deepseek.com/zh-cn/api/search) · [Fetch API](https://api-docs.deepseek.com/zh-cn/api/fetch) · [MCP 协议](https://modelcontextprotocol.io)
- 仓库：[Rim-World/mcp-deepseek-search](https://github.com/Rim-World/mcp-deepseek-search) · [Releases](https://github.com/Rim-World/mcp-deepseek-search/releases) · [问题反馈](https://github.com/Rim-World/mcp-deepseek-search/issues) · 上游 [weigu77/deepseek-scout-mcp](https://github.com/weigu77/deepseek-scout-mcp)
- 许可：本项目采用 **MIT License**。基于 `weigu77/deepseek-scout-mcp` 继续维护，上游原始许可完整保留在 [`LICENSE`](LICENSE)，本仓库新增代码与文档同样按 MIT 协议提供。
