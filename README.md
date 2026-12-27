# mcp-deepseek-search

![Python](https://img.shields.io/badge/python-3.12%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![MCP](https://img.shields.io/badge/MCP-stdio-2f6feb)

把 [DeepSeek 网页搜索、图片搜索与网页抓取接口](https://api-docs.deepseek.com/zh-cn/guides/search) 封装为标准本地 stdio MCP 服务，让任何支持 MCP 的客户端（Claude Desktop、Claude Code、Cursor、DeepSeek Harness 等）直接使用**联网搜索**、**图片搜索**与**网页抓取**。

本项目基于 [`weigu77/deepseek-scout-mcp`](https://github.com/weigu77/deepseek-scout-mcp) 的 MIT 代码继续维护，当前版本 **0.8.0**。自 0.8.0 起项目更名为 `mcp-deepseek-search`，源码仓库为保留完整上游历史的独立仓库。三个工具均声明标准 MCP `ToolAnnotations` 与全局 `instructions`，默认 `compact` 模式统一返回单文本有界 Markdown（减少重复上下文占用），`raw` 模式原样返回完整上游 JSON。单文本是本项目选择的输出契约；各宿主如何展示或校验仍由客户端决定。

## 服务配置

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

将 `<ABSOLUTE_PATH_TO_REPO>` 替换为本仓库绝对路径，并在 [platform.deepseek.com/api_keys](https://platform.deepseek.com/api_keys) 获取 API Key。

## 安装与本地运行

需要 Python 3.12 或更高版本：

```bash
git clone https://github.com/Rim-World/mcp-deepseek-search
cd mcp-deepseek-search
uv sync
uv run mcp-deepseek-search
```

也可直接安装到当前环境：

```bash
pip install -e .
DEEPSEEK_API_KEY=sk-xxxx mcp-deepseek-search
```

## 本地质量检查

源码仓库不配置 GitHub Actions 等云端 CI/CD。静态检查与测试只在本地运行，测试使用本机回环假上游，不调用真实 DeepSeek API。当前发布验证在本机 Windows 与 CPython 3.12（锁文件环境）及 3.14 上完成，未在独立 Linux 或 macOS 环境运行完整测试。

```bash
uv sync --locked --group dev
uv run --no-sync ruff check src tests
uv run --no-sync pytest -q
```

## 工具说明

三个工具采用统一的 `response_format` 契约：

- `compact`（默认）：单文本有界 Markdown（不含 `structuredContent`），作为本项目的精简输出契约；宿主可以按自身规则展示文本。
- `raw`：原样返回完整上游 JSON 对象（同时填充 `content` 与 `structuredContent`），适合程序化解析、查看完整正文或排错。

在 DSH 与 Claude Code 中，服务名配置为 `deepseek` 时，宿主分别把三项工具展示为 `mcp__deepseek__search`、`mcp__deepseek__fetch`、`mcp__deepseek__image_search`。这些前缀由宿主添加；本服务端登记的原名是 `search`、`fetch` 与 `image_search`。

### 1. `search`

按关键词搜索网页。`compact` 模式返回来源链接、限长摘要（最多 800 个 Unicode 字符）与发布日期；标题和发布日期分别单行限长至 300 与 64 字符，无 `summary` 时回退 `snippet`（同样最多 800 字符）。不可信文本会压平控制字符与换行，标题中的 Markdown 链接标签符号会转义，URL 会避开链接注入所需的危险字符。`raw` 模式支持 `need_content=true` 与最多 50 条结果。

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- | --- |
| `query` | string | 是 | — | 搜索词（1 至 10000 字符，不得全为空白），支持下方搜索语法 |
| `count` | integer | 否 | `10` | 返回条数；`compact` 为 1 至 10，`raw` 为 1 至 50 |
| `ori_question` | string \| null | 否 | `null` | 用户原始问题（最多 10000 字符），辅助理解搜索意图 |
| `localization` | string | 否 | `""` | 可选 IPv4/IPv6 地址（最多 64 字符）；不知道目标 IP 时省略，由上游用于本地化搜索 |
| `need_content` | boolean | 否 | `false` | 是否返回网页正文（仅 `raw` 模式支持） |
| `response_format` | string | 否 | `"compact"` | `"compact"` 或 `"raw"` |

`query` 支持以下 DeepSeek 搜索语法，可在同一查询中组合：

| 操作符 | 示例 | 说明 |
| --- | --- | --- |
| `site:` / `-site:` | `DeepSeek site:github.com -site:example.com` | 限定或排除站点（多个站点可用 `OR` 连接） |
| `-` / `-"..."` | `DeepSeek -广告 -"release notes"` | 排除关键词或短语 |
| `"..."` | `DeepSeek "精确短语"` | 精确匹配短语 |
| `lang:` | `DeepSeek lang:zh,en` | 限定语言 |
| `after:` / `before:` | `DeepSeek after:2025-01-01 before:2026-06-01` | 限定发布日期范围 |

### 2. `fetch`

抓取单个网页并转为 Markdown 正文。`compact` 先给出外部内容防注入提示，再给出抓取地址与可选单行标题（最多 300 字符），然后把正文从 `start_index` 开始切出至多 `max_length` 个 Unicode 字符；提示、地址、标题和截断尾注不计入 `max_length`。默认 `max_length=200000`，合法范围 1 至 1,000,000；支持从 1 开始的小预算，不再要求 20,000。超长时尾部给出下一次调用所需的 `start_index=<N>`（正文的 Unicode 字符偏移）。`start_index` 超过正文末尾时返回说明。每次调用（包括分页续读）都会重新向 DeepSeek 抓取整页，没有缓存；一次续读就是一次新的 API 请求。

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- | --- |
| `url` | string | 是 | — | 网页地址（1 至 8192 字符，须为含主机的 HTTP/HTTPS URL，不含用户名密码、空白或控制字符） |
| `max_length` | integer | 否 | `200000` | `compact` 模式正文切片上限，单位为 Unicode 字符（1 至 1,000,000；不含页头与尾注） |
| `start_index` | integer | 否 | `0` | `compact` 模式正文起始偏移量，单位为 Unicode 字符（0 至 16,777,216），用于分段续读 |
| `response_format` | string | 否 | `"compact"` | `"compact"` 或 `"raw"` |

### 3. `image_search`

调用 `/v1/tools/search` 进行以文搜图（`text_to_image`）与以图搜图（`image_to_image`）。本工具只返回文字与链接，不下载图片、不读取本机文件，也不返回 MCP 图片块；临时图片链接 7 天后过期。

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- | --- |
| `type` | string | 是 | — | `"text_to_image"` 或 `"image_to_image"` |
| `query` | string \| null | 条件必填 | `null` | 搜索词（1 至 10000 字符）；`text_to_image` 必填，`image_to_image` 可选 |
| `image` | object \| null | 条件必填 | `null` | `image_to_image` 必填，`text_to_image` 不得提供；含 `url`、`base64`、`region` |
| `count` | integer | 否 | `10` | 返回条数；`compact` 为 1 至 10，`raw` 为 1 至 50 |
| `ori_question` | string \| null | 否 | `null` | 用户原始问题（最多 10000 字符） |
| `localization` | string | 否 | `""` | 可选 IPv4/IPv6 地址（最多 64 字符）；不知道目标 IP 时省略，由上游用于本地化搜索 |
| `need_content` | boolean | 否 | `false` | 是否返回图文正文数组（仅 `raw` 模式支持） |
| `response_format` | string | 否 | `"compact"` | `"compact"` 或 `"raw"` |
| `include_all_image_links` | boolean | 否 | `false` | `compact` 默认每源仅显示 1 个主图片直链（按 `url`、`thumbnail_url`、`originurl` 回退）；设为 `true` 时显示全部可用链接 |

`image` 对象字段说明：

- `url`：公开可访问的 HTTP/HTTPS 图片地址（聊天对话中优先使用）；不得传入本机路径。
- `base64`：纯标准 Base64 图片字符串（解码不超过 32 MiB，不含 `data:` 前缀或空白）；仅供自动化脚本或由宿主程序代为编码的调用方使用，聊天模型不要手工编码。`url` 与 `base64` 必须且只能二选一。
- `region`：可选相对裁剪区域 `{x_min, y_min, x_max, y_max}`（范围 0 至 1，满足 `x_max > x_min` 且 `y_max > y_min`）。整个 JSON 请求体上限 48 MiB。

## 错误处理、限速与计费

所有失败统一返回 MCP 工具错误（`isError=true`），包含 HTTP 状态码与上游摘要。Schema 或参数校验失败仅返回已声明参数路径与规则说明，不回显用户输入值、本机路径或未知键名。

| 状态码 | 含义 |
| --- | --- |
| `400` | 请求体或参数无效；图片搜索中也可能表示查询图片不可访问、格式不受支持或未通过内容审核 |
| `401` | `DEEPSEEK_API_KEY` 缺失或无效 |
| `402` | 账号余额不足 |
| `403` | Fetch 请求被安全策略拒绝 |
| `404` | Fetch 未获取到可用正文（如目标站点拦截或不支持的内容类型） |
| `408` / `429` / `5xx` | 请求超时、触发限速或服务端错误；最多尝试 3 次并按合法 `Retry-After` 或指数退避重试；需要等待超过 30 秒时不再重试 |

运行约束与官方费率（详见[官方文档](https://api-docs.deepseek.com/zh-cn/guides/search)）：

- **超时与体积**：连接超时 10 秒、读取超时 60 秒、单次工具调用总时限 120 秒；响应体原始流与解码后均限 16 MiB。发送前的连接超时可按规则重试；读超时、写超时等结果未确认的失败不自动重发，支持 MCP 取消通知与 stdin 断连中止。
- **限速**：单进程内按 DeepSeek 官方端点配额执行 1 秒滑动窗口：Search（文本与图片共用）**100 QPS**、Fetch **25 QPS**；最多 8 个在途 HTTP 尝试。每个实际 HTTP 尝试（含重试）发送前扣一项额度，超额立即返回错误且不排队。参数校验失败、缺少 Key 或未知工具不占额度；被限流拒绝的尝试不占额度。
- **计费**：Search（文本与图片同价）与 Fetch 均为 **5 元 / 1000 次**，仅对 HTTP `200` 且返回有效内容的请求计费，与 `count` 无关。`fetch` 无状态；每次用 `start_index` 续读都会重新请求并可能再次计费，所以默认 `200000` 通常一次读完长文，频繁分页会增加调用次数。若中途页面变化，偏移量对应当次重新抓取的内容。

## 安全边界

- **仅本地 stdio**：不监听任何本地端口，无状态、无缓存、不写本地数据库，进程内复用共享 `httpx2.AsyncClient` 连接池并在退出时经 `lifespan` 关闭。
- **仅访问单一出站域名**：只请求 `https://api.deepseek.com` 的 `/v1/tools/search` 与 `/v1/tools/fetch`，不跟随 `3xx` 重定向；`url` 与图片均由 DeepSeek 侧抓取，本包不下载图片、不读取本机文件。
- **零凭据暴露**：`DEEPSEEK_API_KEY` 仅从环境变量读取，不在工具参数或错误消息中暴露。请求参数会发送给 DeepSeek 服务端，请勿提交敏感数据。

## 相关链接

- [DeepSeek 搜索与抓取指南](https://api-docs.deepseek.com/zh-cn/guides/search) · [Search API](https://api-docs.deepseek.com/zh-cn/api/search) · [Fetch API](https://api-docs.deepseek.com/zh-cn/api/fetch)
- [本仓库](https://github.com/Rim-World/mcp-deepseek-search) · [问题反馈](https://github.com/Rim-World/mcp-deepseek-search/issues) · [上游仓库](https://github.com/weigu77/deepseek-scout-mcp)
- [MCP 协议](https://modelcontextprotocol.io) · [FastMCP](https://github.com/jlowin/fastmcp)

## 许可与署名

本项目采用 **MIT License**。

- 上游 [`weigu77/deepseek-scout-mcp`](https://github.com/weigu77/deepseek-scout-mcp) 的原始代码、测试与文档版权归 `weigu77` 所有，其原始 MIT 许可文件完整保留在 [`LICENSE`](LICENSE)。
- 本项目（现仓库 `Rim-World/mcp-deepseek-search`，前身 `Rim-World/deepseek-scout-mcp`）的新增代码、测试与文档版权归 `Rim-World` 所有，同样按 MIT License 提供。
