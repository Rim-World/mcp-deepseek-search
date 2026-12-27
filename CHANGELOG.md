# Changelog

本文件记录 `mcp-deepseek-search` 各版本的用户可见变化，遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 的结构，版本号遵循 Semantic Versioning。本文件不复述内部施工过程。

## [Unreleased]

## [0.8.0] - 2026-12-28

### Changed

- **项目与发行包更名**：项目、GitHub 仓库、Python 发行包与命令行入口改为 `mcp-deepseek-search`，Python 导入包改为 `mcp_deepseek_search`；源码仓库保留上游与既有提交历史，作为独立仓库发布。
- **MCP 身份与工具更名（破坏性）**：MCP 服务端协议名称改为 `mcp-deepseek-search`。服务端登记的 `deepseek_search`、`deepseek_fetch`、`deepseek_image_search` 改为 `search`、`fetch`、`image_search`；现有宿主配置如直接调用旧工具名需要同步迁移。本地 DSH 接入配置的服务别名改为 `deepseek`。
- **模型可见名称**：DSH 与 Claude Code 仍由宿主添加命名空间。服务别名配置为 `deepseek` 时，模型看到 `mcp__deepseek__search`、`mcp__deepseek__fetch`、`mcp__deepseek__image_search`。
- **运行行为不变**：三个工具的输入、输出、`compact`／`raw` 契约、参数校验、错误映射、限流、超时、重试、计费与安全边界保持 0.7.0 的实现。本版只更改项目标识、MCP 身份、工具名、文档与配置。
- 版本升为 `0.8.0`。

## [0.7.0] - 2026-12-27

### Changed

- **抓取预算只约束正文**：`deepseek_fetch` 的 `compact` 恢复 `max_length` 为 1 至 1,000,000（默认仍为 `200000`）。提示、抓取地址、限长标题与分页尾注始终保留，不占用正文预算；每段最多返回 `max_length` 个 Unicode 字符。`start_index` 与续读偏移同样按 Unicode 字符计数，移除 UTF-16 码元与代理对分支。
- **分页成本说明**：`start_index` 续读仍会重新请求并计费；README 与工具描述已写明无缓存和每次调用重新抓取，不改变无状态设计，也不降低默认 200,000 预算。
- **搜索与图搜的 `compact` 输出加固**：标题、摘要、回退摘要、发布日期与图片替代文本统一压平控制字符和换行并按 Unicode 字符限长（标题与图片替代文本 300、摘要与回退摘要 800、日期 64）；标题标签中的反斜杠、方括号、尖括号和反引号会转义，链接目标中的危险字符会百分号编码或在含括号时使用尖括号目标；链接长度设界，过长的可选图片链接在 `compact` 中省略。`raw` 保持完整上游 JSON。
- **`localization` 校验**：`deepseek_search` 与 `deepseek_image_search` 接受空字符串或合法 IPv4/IPv6 地址（最多 64 字符），拒绝空白、控制字符、域名与无效 IP；参数描述提示未知时省略。
- **依赖与lint**：运行时依赖收紧为 `httpx2>=2.13.1,<3`；Ruff 规则集合加入 `B` 与 `UP`，并修复对应告警。
- 版本升为 `0.7.0`。本次运行行为有变，缓存 Python 3.12 锁定环境和较新 Python 3.14 环境均须运行全部测试。

## [0.6.1] - 2026-12-27

### Changed

- **质量检查回到本地**：删除 `.github/workflows/ci.yml`，源码仓库不再配置 GitHub Actions 等云端 CI/CD。单元测试、MCP stdio 端到端测试与静态检查只在本机执行；测试使用回环假上游，不调用真实 DeepSeek API。
- **配置本地 lint**：开发依赖新增 `ruff`，并在 `pyproject.toml` 配置 `ruff check src tests`。运行时的 Python 最低版本、直接依赖、三工具接口与计费行为不变。
- 版本升为 `0.6.1`；sdist 不再包含云端工作流文件。

## [0.6.0] - 2026-12-27

### Fixed

- **抓取边界与分页**：`deepseek_fetch` 的 `compact` 最小 `max_length` 提升为 `20,000`，保证最长合法 URL、限长标题、外部内容提示、至少一个正文单元与分页尾注均能容纳；不再因小预算丢掉正文、提示或 `start_index`。
- **抓取长度单位**：`max_length` 与 `start_index` 统一按 UTF-16 码元计长；`start_index` 指向代理对中间时前进到下一个完整字符，续读偏移不拆分 emoji。
- **大正文续读**：`start_index` 上限提升为 16,777,216（16 MiB 响应内 UTF-16 码元数上界），确保尾注给出的下一偏移始终能作为下一次合法参数，不会在正文尚未读完时超过 Schema 上限。
- **提示顺序**：`compact` 输出先放外部内容提示，再放抓取地址与标题。
- **限流语义**：单进程端点额度改为按每次实际 HTTP 尝试扣减；重试同样消耗额度。参数校验失败、缺少 Key 与未知工具不占额度。错误消息明确写出端点与 HTTP 尝试数。

### Changed

- 单通道 `compact` 继续作为本项目的输出契约，不再用「所有商业 MCP 都如此」「MCP 规范强制」或「所有宿主展示一致」作为依据；需要完整结构化字段时使用 `response_format="raw"`。
- `max_length` 现在必须为 `20,000` 至 `1,000,000` 的严格整数；依赖更小分页预算的调用方需调高预算。ASCII 字符仍各计 1 个 UTF-16 码元，但尾注措辞变化会令同一正文的续读偏移数值变化；增补平面字符按 UTF-16 码元计数。
- 版本升为 `0.6.0`；Python 最低版本与直接依赖不变。

## [0.5.0] - 2026-12-27

> 注（2026-12-27）：本节中有关四家商业搜索 MCP 与跨宿主展示的论证已在主治理仓库的 ADR-019 中更正，该治理文档不随源码仓或发行包分发；0.5.0 的行为记录保留。

### Changed

- **许可改回 MIT**：`pyproject.toml` 恢复为 `license = "MIT"` 与 `license-files = ["LICENSE"]`，完整保留上游 `weigu77/deepseek-scout-mcp` 的原始 `LICENSE` 文件，fork 新增内容同步按 MIT 提供。
- **默认输出统一为单文本通道**：`deepseek_search` 与 `deepseek_image_search` 的 `compact` 模式不再附带与 Markdown 信息量不同的 `structuredContent`，与 `deepseek_fetch` 及主流商业搜索 MCP 一致，消除 DSH 与 Claude Code 等不同宿主对默认结果的视图分裂；需要机器可读 JSON 时统一使用 `response_format="raw"`。
- **限流放宽并与官方端点一致**：移除硬编码的全局「每分钟 100 次」限流，改为单进程按端点 1 秒滑动窗口独立限速——Search（`deepseek_search` 与 `deepseek_image_search` 共用）`100 QPS`、Fetch（`deepseek_fetch`）`25 QPS`，继续保留最多 8 个在途 HTTP 请求保护。
- **明确以图搜图调用边界**：更新 `deepseek_image_search` 与 `ImageInput` 的 Schema 描述，明确聊天场景优先使用公开 `image.url`、`image.base64` 面向程序化或宿主编码调用方（切勿在聊天中手工编码），本地路径错误提示同时说明不支持本机文件路径。
- **精简 README**：大幅精简 `README.md` 中的防御性长段落，保留安装、配置、三工具契约、搜索语法、错误码、限速计费、安全边界与 MIT 署名。
- 版本升为 `0.5.0`；Python 最低版本与直接依赖不变。

### Removed

- 移除 `LICENSE-MITNC-1.0` 文件与 `MITNC-1.0` 许可声明。
- 移除 `deepseek_search` 与 `deepseek_image_search` 上形同虚设的 `anyOf` `outputSchema`，将完整 `tools/list` 体积进一步压降至 5,000 字节以内。

## [0.4.0] - 2026-12-27

### Added

- `FastMCP` 服务端新增简洁英文 `instructions`，说明三个工具的协作分工。
- 三个工具统一声明标准 MCP `ToolAnnotations`（`readOnlyHint=true`、`destructiveHint=false`、`idempotentHint=true`、`openWorldHint=true`）及规范 `title`（`DeepSeek Web Search`、`DeepSeek Web Fetch`、`DeepSeek Image Search`）。
- `deepseek_fetch` 新增 `max_length`（1～1,000,000，默认 `200000`，参考开源 DSH `web_fetch` 上限）、`start_index`（默认 `0` 分段续读）与 `response_format`（默认 `compact`、可选 `raw`）。
- 新增经 FastMCP `lifespan` 管理的事件循环感知共享 `httpx2.AsyncClient` 连接池，跨请求复用 TCP/TLS 长连接并在退出时关闭。

### Changed

- **默认抓取返回变更：** `deepseek_fetch` 默认返回单文本 `compact` Markdown（带抓取 URL、可选标题、`External web content follows.` 提示头与含下一偏移量的截断尾注，不向 `structuredContent` 重复复制正文）；依赖原始 JSON 的调用方请显式传 `response_format="raw"`。
- 重写三个工具与参数的描述为简洁、宿主中立的英文，清除工具清单中残留的 `DSH`、「阶段 A」、环境变量配置与计费说明，降低模型每轮上下文开销。
- 参数校验中间件改用 Pydantic `errors(include_input=False)` 提取已声明参数的路径与规则说明，隐藏用户输入值与未知额外键名，在保持零泄露的前提下改善模型自我纠错。
- README 移除继承自上游、与本 fork 本地 stdio 形态无关的魔搭托管网关排查段落，并同步 0.4.0 行为。
- 版本升为 `0.4.0`；Python 最低版本与直接依赖不变。

## [0.3.0] - 2026-12-27

### Added

- `deepseek_image_search` 新增严格布尔参数 `include_all_image_links`，默认 `false`。设为 `true` 时，`compact` 的模型可见 Markdown 按 `image.url`、`image.thumbnail_url`、`image.originurl` 顺序显示每个来源的全部非空图片链接，恢复 0.2.0 的图片行显示形态；参数不进入上游请求。

### Changed

- **默认图片文本变更：** `deepseek_image_search` 的 `compact` 默认每个来源只显示一个主图片直链，按 `image.url`、`image.thumbnail_url`、`image.originurl` 顺序取第一个非空值。来源页、摘要、日期、提示头尾与尾注不变；只减少模型可见的重复图片地址，不下载、缩放、生成或存储图片。需要文字中显示全部图片链接时显式传 `include_all_image_links=true`；`structuredContent` 与 `raw` 保留全部链接，`deepseek_search` 与 `deepseek_fetch` 行为不变。
- 版本升为 `0.3.0`；依赖与 Python 最低版本不变。

- README 改正图片 Base64 的调用说明：宿主生成的工具参数不会自动把聊天附件转换为 `image.base64`；能读取附件或本地图片的宿主、客户端或程序化调用方可以先编码。
- README 的紧凑输出描述改为本项目自定义的模型可读布局，不再以 DSH 的展示格式作为通用规范；宿主如何显示文本块与 `structuredContent` 记为互操作观察。
- README 补充 2026-12-26 两次实网调用事实：以文搜图和以图搜图各调用 1 次，均返回 10 条，MCP 侧延迟约 1～1.5 秒；删去把上游相关性、内容安全与去重写成包装器承诺或缺陷的措辞。

## [0.2.0] - 2026-12-26

### Added

- 新增独立工具 `deepseek_image_search`，复用 `POST /v1/tools/search` 与现有传输、错误映射、限流和调用安全策略。支持 `type=text_to_image` 以文搜图，以及 `type=image_to_image` 以图搜图并可附带辅助 `query`。
- `image_to_image` 通过 `image` 对象接收查询图片：`image.url` 与 `image.base64` 必须且只能提供一个，`image.region` 可选，使用 `x_min`、`y_min`、`x_max`、`y_max` 的相对坐标。本地拒绝本机路径、非 HTTP(S) 图片 URL、不纯或解码超过 32 MiB 的 Base64、非法区域与超过 48 MiB 的序列化请求体，且不回显输入内容。
- 默认 `response_format="compact"`：模型可见文本为带外部内容提示、来源页、图片临时链接与摘要的自定义 Markdown；`structuredContent` 为 `{sources, truncated}`，每个来源只保留规范化的来源页、文本字段与 `image` 中的非空 `url`、`thumbnail_url`、`originurl`、`image_alt`。compact 的 `count` 为 1～10，`need_content` 只能为 false。
- 显式 `response_format="raw"` 原样透传上游对象，支持 `count` 1～50 与 `need_content=true`，保留图文混排的 `content`、完整摘要、评分与附加字段。
- 阶段 A 只返回文本与链接：不下载结果图片或来源图像，不接收本机图片路径，不返回 MCP 图片块。临时图片链接有效期为 7 天，过期由 DeepSeek 图片服务返回 410。
- 三个工具共享每进程任意滚动 60 秒最多 100 次调用与最多 8 次在途 HTTP 尝试；图片搜索沿用 120 秒总时限、16 MiB 响应上限、保守重试与取消规则。

### Changed

- 采用分层许可：继承自 `weigu77/deepseek-scout-mcp` 的原始内容继续按 MIT 提供；本 fork 的原创新增内容采用 MITNC-1.0，完整范围与历史版本说明见 README 与 `LICENSE-MITNC-1.0`。`v0.1.11` 及更早的已发布版本仍为 MIT。
- README 更新 fork 能力描述，写明与 DSH 官方相同的去除无用内容、截断固定长度摘要并允许查看原文的设计及实测范围。
- README 补充 Claude Code 2.1.357 实测说明：默认 `compact` 的模型可见结果是规范化 JSON，含每条来源的 `snippet` 与 `summary`；DSH 显示 Markdown 来源列表。
- 版本升为 `0.2.0`；源码文档说明 `deepseek_image_search` 的输入输出与阶段 A 边界。现有 `deepseek_search` 与 `deepseek_fetch` 的输入、默认返回与 raw 行为不变。

## [0.1.11] - 2026-12-24

### Added

- `deepseek_search` 新增默认 `response_format="compact"`：模型文本采用 DSH 0.3.0-rc.5 官方 `web_search` 的 Markdown 来源布局，`structuredContent` 保留规范化来源与截断标记，并显式声明双模式输出的 JSON Schema。
- `compact` 的 `count` 为 1～10、默认 10，对齐 DSH 官方默认来源上限；`raw` 继续支持 1～50。`compact` 对上游多给的来源按 `count` 截断并给出官方截断说明。
- 新增 `compact` 投影测试：ECMAScript 空白集合、摘要 800 个 UTF-16 码元边界与代理对、空标题和空摘要回退、空结果、截断、错误载荷以及真实 MCP stdio 线协议。

### Changed

- **默认返回变更：** `deepseek_search` 未传 `response_format` 时由原始 JSON 改为 `compact`。依赖旧返回格式的调用方应显式传 `response_format="raw"`；`raw` 的请求、完整上游字段、正文与原始结果透传不变。
- `compact` 的模型文本只显示压平并限长的 `summary`（为空时才回退 `snippet`），不显示评分、图标、站点名、空正文或顶层类型；这些字段仍可通过 `raw` 获取。`structuredContent.summary` 是限长后的摘要，不是原始全文。
- `compact` 中 `need_content=true` 在本地返回工具错误并提示改用 `raw`，不发送请求，也不静默丢弃正文。

## [0.1.10] - 2026-12-24

### Added

- 进程内全局限流：`deepseek_search` 与 `deepseek_fetch` 共享任意滚动 60 秒内最多 100 次工具调用的额度；超限立即返回 `isError=true`，不排队。
- 在途 HTTP 尝试上限 8；满额立即返回并发上限错误。限流和在途额度只覆盖单个服务器进程。
- 一次工具调用的硬总时限 120 秒，覆盖全部尝试、响应读取和退避等待。
- 上游响应正文上限 16 MiB；原始流在进入解码器前逐块计数并在超限时立即关闭底层流，解码后的累计字节也按 64 KiB 块检查；无 `Content-Length` 或解码输出为空时仍执行原始字节上限。
- 新增真实 MCP stdio 的调用安全端到端用例：取消通知与 stdin 断连停止重试、慢滴流总时限、响应上限、gzip 解压上限、全局限流、并发拒绝和严格输入类型。

### Changed

- HTTP 传输改用异步 `httpx2`。工具函数改为异步，读等待、响应分块和退避等待可以被 MCP 取消；取消调用不开始后续重试。
- 请求超时拆分为连接 10 秒、相邻读取等待 60 秒、写入 10 秒、连接池等待 10 秒，并受 120 秒调用总时限约束。
- 重试只用于 HTTP 408、429、5xx 和确定未发出请求的连接建立失败；读/写超时、读写连接中断与协议中断改为立即返回“结果未确认”的工具错误，避免重复提交可能已计费的请求。
- FastMCP 启用 `strict_input_validation=True`：`count` 不再接受布尔值或字符串，`need_content` 不再接受 0/1，类型错误在发送 HTTP 前拒绝。
- fork 的仓库根改为可安装源码根，保留原上游历史；不再把源码放在 fork 的 `9.SRC/` 子目录。
- 直接运行时依赖由 `requests` 改为 `httpx2>=2.13.1`；FastMCP 与 Pydantic 的直接依赖不变。

### Fixed

- 修复 MCP 取消通知或客户端 stdin 断连后，同步工具线程仍继续重试并可能重复调用上游的问题。
- 修复慢速滴流响应可无限占用工作线程、缺少整次调用时间上限的问题。
- 修复成功或错误响应体可无限缓冲，以及 gzip 等压缩响应解压后无上限的问题。

### Security

- 限流覆盖全部 `tools/call`，两个工具共享同一额度；`initialize`、`tools/list` 与 `ping` 不受限。
- 响应体超限错误不回显正文；传输错误只返回异常类型与有界摘要，不返回凭据。

## [0.1.9] - 2026-12-24

### Added

- `deepseek_search` 的 `query` 在 Schema 与运行时均约束为 1～10000 个 Unicode 字符且不能全为空白；`ori_question` 增加 10000 字符上限。
- `deepseek_fetch` 的 `url` 增加 1～8192 字符、HTTP/HTTPS scheme、host、用户信息、空白和控制字符的本地校验。
- 两个工具统一经过一个 HTTP 入口：每次尝试设置连接超时 10 秒、读取超时 60 秒；对 408、429、5xx 和传输异常最多尝试 3 次，支持指数退避与 `Retry-After`，上限 30 秒。
- 单元测试、真实 MCP stdio 端到端测试、本地假上游、仓库门禁与 GitHub Actions 测试矩阵。
- 公开的 `__version__ = "0.1.9"`，同步传入 FastMCP 的 serverInfo。

### Changed

- 所有最终 HTTP、结构和传输失败统一转换为 FastMCP `ToolError`，由 MCP 表示 `isError=true`；错误文本含状态码、有界上游摘要、请求 ID 与尝试次数。
- `DEEPSEEK_API_KEY` 读取后去除首尾空白，缺失或全为空白时在发送任何 HTTP 前返回配置错误。
- 只读请求仍原样透传成功 JSON 对象、额外顶层字段和 `date`。
- HTML 非 JSON 错误响应只报告固定说明，不回显正文或原始解码异常。
- README 按 2026-12-23 的官方接口与审计实测重写：安装只指向 fork 的 `9.SRC`，参数范围、依赖、错误、限速与计费、日期差异与当前实现一致；不再包含未经验证的市场宣传数字。
- 项目元数据把仓库、主页和 issue 链接指向 `Rim-World/deepseek-scout-mcp`，保留 `Upstream` 链接。

### Fixed

- 关闭 FastMCP 的启动装饰横幅，修复中文 Windows `cp936` 代码页下 stderr 非合法 UTF-8、MCP 客户端可能无法发现工具的问题。
- 修复缺少 Key 时仍发送 `Authorization: Bearer None` 的问题。
- 修复 HTTP 失败仍以 `isError=false` 成功结果返回、无超时、无限等待或直接抛出 JSON 解码异常的问题。
- 修复源码文档把 `query` 写成 1～128、把 QPS 写成各 5、把日期固定写成 `+00:00` 等过时描述；更正 pydantic 为第三个直接依赖。

### Security

- 完整 API Key 明文不进入工具参数、请求体、服务自写错误文本、stdout 或 stderr 日志；官方 401 自带的掩码/末 4 位消息只以有界上游摘要转述。
- URL 校验错误不回显含 username/password 的原始 URL；上游错误详情截断，不输出完整响应体。
