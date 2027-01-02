# 项目结构与扩展入口

[维护指南](maintenance.md)提供按问题定位模块和验证改动的步骤。

v0.6.2 沿用「打开已有档案」和「把来源保存为档案」两条路径。已有档案进入双人分析检查或群聊离线统计。新来源可从客户端、导出目录或单个文件选择，先保存再分析。各入口共用报告发布和本机历史，原始档案与报告分别保存。

| 文件／目录 | 职责 |
| --- | --- |
| `start.cmd`、`start.command`、`app.py` | Windows／Mac 启动、环境检查、日志、打包后的辅助进程分派 |
| `platform_support.py` | 平台能力、可写数据目录、系统文件夹打开 |
| `ChatArchiveTool.spec`、`scripts/`、`.github/workflows/release.yml` | 原生打包、实包冒烟验证、三平台 Release 发布 |
| `web_http.py`、`web_assets.py` | 本机请求校验、会话、响应和按入口页生成的静态资源清单 |
| `web_actions.py`、`web_app.py`、`filepicker.py` | 动作分发、控制器与任务状态、文件选择、浏览器入口 |
| `scripts/runtime_assets.py` · `scripts/verify_release.py` · `scripts/sample_report.py` | 应用资源清单、ZIP 复核与合成示例更新 |
| `export_plan.py` | 归档选项、日期、来源和目标目录计算 |
| `archive_delivery.py` · `voice_progress.py` | 同卷暂存、复核后发布、完整的纯文本档案比对和按音频恢复转写 |
| `web/connection.js`、`web/support.js` | 本机请求、按可见性和任务状态调节查询间隔、固定字段的排查摘要 |
| `native/mac_launcher.swift` · `native/mac_window.swift` | AppKit 协调进程生命周期，WebKit 负责窗口、菜单、文件选择与受限跳转 |
| `native/wechat_share/ShareViewController.swift` · `native_share.py` | 可选的 Mac 微信分享扩展、用户选择保存 ZIP、交给主窗口打开 |
| `file_intake.py` · `web/intake.js` | 接收本机路径或浏览器拖入的单个文件，判断来源、暂存和分派 |
| `session_workspace.py` · `web/sessions.js` · `web/session-list.js` · `web/session-review.js` | 客户端选择、列表搜索、选段核对视图和重复报告核验 |
| `native/mac_sessions.swift` · `native/mac_sessions_core.swift` | 检查辅助功能权限、列出可读会话、核对选中窗口和可见消息 |
| `mac_sessions.py` · `mac_selection.py` · `mac_overlap.py` | 会话凭据与有效期、选段校验与保存、两屏重叠核对 |
| `local_sessions.py` · `qq_sessions.py` · `web/qq-sessions.js` | 有界扫描导出目录，合并本机 QCE 的好友、群聊与最近会话，筛选与搜索 |
| `pending_report.py` · `web/pending.js` | 仅在选择本人步骤保存一条本机待办，恢复时复核已保存档案 |
| `web/workspace.js` · `web/app.js` | 路由、主题、弹窗及导出工作流 |
| `web/onboarding.js` · `web/onboarding.css` | 首次启动判断、三步交互练习、离线动画与减少动态效果适配 |
| `web/export.js` · `web/import.js` | 按平台选择导出入口，隔离来源路径，核对微信私聊昵称或群聊来源 |
| `qq_messages.py` · `archive_text.py` | 由结构化消息生成无媒体的 QQ 档案，从统一档案流式写出可读 TXT / CSV |
| `report_flow.py` · `web/flow.js` | 归档后自动分析、暂停和恢复本人选择、任务面板 |
| `relationship_roles.py` · `web/roles.js` | 12 种双人视角、适用的本人角色、观察重点与推断边界，向各入口提供同一份配置 |
| `web/analysis.js` · `web/screenshots.js` | 身份确认、AI 预览与同意状态、示例分析及独立的 OCR 草稿 |
| `core.py` | QQ API、媒体关联、统一档案及本地语音转写 |
| `wechat_adapter.py`、`wechat_worker.py`、`setup_wechat.py` | 微信结构化导出适配、Windows 独立读取进程、可选组件安装 |
| `wechat_native.py` · `screenshot_import.py` | 微信合并转发选段、Mac 本地 OCR 截图草稿与人工核对 |
| `desktop_exporters.py`、`mac_wechat.py` | QCE 组件管理与启动；Mac 微信官方导出能力状态（旧读取实现仅保留为历史源码） |
| `analysis_input.py` | 统一档案与 QCE 消息读取、分块校验、群聊信号、本人标记冲突与明确回复目标 |
| `relationship.py` | 身份、日期、脱敏、任务编排、分批及兼容接口传输 |
| `local_analysis.py` · `sentiment.py` · `message_context.py` | 会话、联合时间矩阵、离线回顾、分句语境规则与分人分月计数 |
| `analysis_prompts.py` · `analysis_response.py` | 各轮提示、长度契约、结构、引用继承与回显检查 |
| `psychology_frameworks.py` | 按视角装配主辅理论、八维定义、固定推断要求 |
| `psychology_references.py` | 已核验的理论来源白名单 |
| `report_public.py` | HTML 和 JSON 共用的嵌套字段白名单与文献注册表 |
| `group_report.py` · `web/group-report.css` | 群聊判定、匿名成员统计、明确回复网络及独立的报告输出白名单 |
| `evidence.py` · `web/evidence.js` | 当前双人报告的脱敏会话片段与临时回看窗口。复核标记只在页面内存保存观察序号与选择值 |
| `report_history.py` · `web/history.js` | 本机历史索引、报告校验与回看、单份或两份报告的月度对比 |
| `relationship_report.py` · `report_figures.py` · `report_monthly.py` · `report_excerpt.py` | 中文论文排版、聚合图表、日历、跨月分组和同日选段 |
| `web/report.css` · `web/report.js` | 写入报告的屏幕和打印样式、键盘读图与打印控件 |
| `report_method.py` · `web/report_method.js` · `web/report_png.js` | 按分析路径生成 SVG 和 PaperBanana 说明，在浏览器本地校验、导入插图和另存报告，不调用外部服务 |
| `viewer.html` | 归档聊天的离线浏览模板 |
| `tests/`、`run_tests.py`、`scripts/check.py` | 合成数据回归、前端交互与独立临时环境 |
| `examples/` | 合成双人会话与本地示例报告 |
| `vendor/` | 带许可证和固定来源的第三方代码 |

## 接收、归档与分析

```mermaid
flowchart TD
    A[本机文件或目录] --> B[识别来源]
    B -->|已有统一档案| C[核对档案和会话类型]
    C -->|明确标记群聊| J[匿名群聊统计]
    B -->|微信或 QQ 导出| D[核对来源与导入选项]
    E[本机 QCE 或 Windows 微信组件] --> F[保存统一档案]
    W[Mac 客户端窗口] --> V[核对可见选段及身份或群聊来源]
    V --> F
    D --> F
    G[已核对的截图] --> F
    F -->|只归档| H[浏览或另存]
    F -->|自动离线报告| I{核对会话类型}
    I -->|允许且已识别群聊| J[匿名群聊统计]
    I -->|符合双人条件| K[核对本人身份和关系视角]
    I -->|不符合条件| H
    K --> L[本机双人统计与情感线索]
    C -->|身份和日期核对通过| L
    C -->|双人手动选择 AI| M[预览脱敏批次并确认发送]
    M --> N[分批分析与分层综合校验]
    N -->|失败| L
    J --> P[发布 HTML 和汇总 JSON]
    L --> P
    N -->|成功| P
    P -->|内置示例除外| Q[登记本机历史]
```

### 文件入口

- Mac 窗口把打开或拖入的本机路径作为结构化参数交给 `window.receiveChatFile`。文件选择器也使用原始路径。`POST /api/intake/inspect` 检查本机路径、文件头、清单或目录结构，返回 `path`、`name`、`platform`、`kind`。识别结果只决定下一屏，实际导入器仍要校验完整内容。
- 普通浏览器拖入文件时，`POST /api/intake/upload` 通过环回地址接收单个非空 JSON、JSONL、TXT 或 ZIP，最大 256 MiB。文件名经 `X-File-Name` 传递，正文为二进制。此方式只复制所选文件。涉及相邻附件、分块或大文件时使用本机选择器选择原文件或目录。
- `archive` 进入手动分析页，切到离线模式并重新检查档案。`qq`、`wechat-json` 和 `wechat-native` 进入导入表单。来源不明确时由用户核对平台。打开文件本身不会发送给 AI，也不会直接创建报告。
- `POST /api/sessions/folder` 在用户指定的具体导出目录下搜索，跳过隐藏项、链接及常见数据库、媒体和报告子目录。扫描最多下探 6 层、访问 5,000 项、核对 512 个候选来源，最多列出 200 个会话。分块清单优先于独立 JSONL。`sessions/resolve` 按本次列表 ID 复核文件状态，选择后复用文件入口。来源变化时需要重新扫描。
- 目录选择返回的 `sourceReview` 仅供当前进程核验原始路径、文件身份及已登记的依赖项。在清除候选后仍可供当前表单使用，有效期 10 分钟，最多 8 份。表单手动选新文件或改路径时解除绑定。重选按钮只在当前页面记住原目录，点击后重新扫描，不复用列表 ID。
- 对已受理的导入和分析，`LocalSessions.bind_review` 绑定当次快照。即使任务运行超过 10 分钟，仍按原快照复核。直接指定的路径仍按各适配器的校验规则处理。文件状态核对用于发现常见变动，无法替代只读副本。

### Mac 微信和 QQ 可见选段

1. `POST /api/sessions/status` 检查目标客户端与辅助功能授权。用户点击授权时才调用 `sessions/request`。列表和正文读取要求客户端已登录、主窗口可见并提供可识别的辅助功能信息。源码构建入口为 `scripts/build_mac_sessions.py`。
2. `sessions/list` 返回候选和临时 ID。若窗口、标题、选中状态与唯一候选相符，`currentId` 指向该候选的临时 ID，不暴露原生标识。列表阶段不遍历消息。普通 `sessions/read` 可以切换对话。点击“已打开”时带上 `currentOnly: true`，服务仅对匹配项调用原生 `extend` 读取第一屏，不尝试切换。一次有效的读取请求就会消耗此标记，失败也不例外。通过核对的文字暂留服务进程，页面只拿到选择凭据、会话名、数量和核对身份所需的昵称等信息。
3. `sessions/extend` 只接受当前 `ticket`。原生 `extend` 不会切换对话或自行翻页。用户手动上翻后，辅助进程再次核对原会话和可见消息。没有可用的窗口标识时，追加要求客户端只提供一个与主窗口一致的窗口。程序比较新屏末尾与已选开头的完整消息，要求至少两条不同的连续记录，且重叠位置唯一。时间精度、发言者、本人标记和正文必须相符。重复出现的普通消息保持原顺序。
4. `sessions/undo` 同样只接受当前 `ticket`。每次追加仅额外记录新增条数、重叠条数和跳过次数，撤销时移除该次新增的前缀，不访问客户端。每次成功读取、追加和撤销会换发凭据，重置 10 分钟有效期。失败不会延长原有期限。并发返回时，只允许尚未被替换的预览发布更新。上限为 20 屏、8,000 条，选段紧凑 JSON 的 UTF-8 编码最多 8 MiB。
5. `sessions/export` 以本次凭据取回选段。私聊提交本人序号，群聊单独确认。页面不能传入消息正文或 AI 配置。保存时标明 `historyCompleteness=visible_messages_only`。多屏额外记录 `visibleScreenCount` 和 `overlapRows`。此时 `skippedRows` 是累计无法核对的次数，同一条目可以在多屏出现，不并入消息量。所有记录都有秒精度时保留秒，否则按分钟处理。原始附件不在采集范围内。
6. 双人报告要求私聊标记、分析资格及 `identitySource=user_confirmed_display_name`。只纳入时间有效的消息。双人离线报告、AI 预览与报告均注明样本范围和时间精度。群聊选段须有明确的群聊标记，不能把未确认的选段当作群聊。

原生辅助进程优先使用明确的会话名，排除名称冲突、重名与截断项。即便被过滤的行仍可作为选中状态冲突的依据。切换前只保留必要的控件身份，切换后复核标题、选中项与两次可见消息快照，跳过引用和转发子树。客户端复用旧行导致无法核实时，先在客户端手动打开目标，再刷新列表。

尚未标为群聊且首屏只有一位发言者时，若具备可用于核对的不同消息，预览会返回 `awaitingPeer=true`。此时只可追加或放弃，服务端拒绝提交私聊或临时改为群聊导出。出现第二位发言者后必须核对本人。若撤销回单人画面，前端清除已选身份。已有明确群聊标记的选段沿用独立的群聊确认。

服务端为每次列表签发独立的 `listingId`。页面关闭、延迟返回或切换来源时只清理对应列表。返回时，`sessions/discard` 只清除凭据匹配的预览，保留原列表及其到期时间。前端清空身份、角色和群聊确认，继续使用当前搜索词与保存位置。服务端定时器和页面到期检查分别清理未保存内容，后台唤醒时会再次检测。若服务先返回过期，页面可刷新候选列表，必须重新选择才能读正文。保存位置不可用时允许直接修改，不会延长选择的有效期。

`SessionWorkspace` 将新预览与当前成功结果的选段指纹比较。指纹仅在进程内使用。命中后仍须由历史索引核对原报告，通过才提供打开已有报告的入口。此操作不恢复上次的身份选择、授权或聊天原文。另存会重新走确认和归档流程。

### 来源适配

| 来源 | 归档与校验 |
| --- | --- |
| QQ 独立服务导出 | `core.QCE` 只连接本机 HTTP 服务，禁用代理和重定向。`qq_sessions.py` 合并分页好友、群聊和最近会话，按最近活动排序。页面提交会话序号和本次连接的 `sessionKey`，服务端核对后使用原会话标识。默认请求 JSON 与媒体 ZIP，`messagesOnly: true` 只创建 JSON 任务。 |
| 已有 QQ 导出 | 没有媒体包时，`qq_messages.bundle_messages` 复用 `analysis_input.iter_analysis_input` 读取 QCE JSON、JSONL、分块目录或受支持的消息 ZIP，标明 `mediaProvided=false`。另有媒体 ZIP 时，由 `core.bundle` 校验媒体并关联消息，按选项进行本机语音转写。 |
| 微信结构化导出 | `wechat_adapter.bundle_wechat` 解析支持的 JSON 或含 `chat_full_parsed.json` 的目录。Windows 可选组件使用独立进程。Mac 的窗口可见选段、已有导出、合并转发和截图各有独立入口。 |
| 微信合并转发 | `wechat_native.py` 接受符合微信原生格式的 TXT、ZIP 或解压目录。Mac 分享扩展可先将 ZIP 保存到用户选定的位置，再交给主窗口核对。选段按分钟记录时间，标注 `selected_messages_only`。 |
| 截图 | 支持 OCR 组件的 Mac 在本机识别。用户可另行触发 `POST /api/screenshots/capture`。后端仅接受当前草稿标记，`mac_capture.py` 调用系统交互框选，取消不改变本批，成功后复用原有 OCR 上传与校验流程。用户核对文字、发送者、时间与重复消息后再保存，标注 `screenshots_only`。发送者或时间未补全时只归档，截图不进入自动群聊分支。 |

`core.save_archive` 生成 `manifest.json`、`messages.jsonl`、`media-manifest.json`、`analysis.txt`、浏览分块和 `index.html`。档案包含聊天内容，可能还保留来源文件、截图和媒体。`POST /api/archive/save-text` 只对当前成功保存的档案另存 TXT 或 CSV，校验格式和写入期间的来源一致性。

### 保存与中断恢复

常规文件导入、QQ 服务和 Windows 微信来源使用 `publish_archive`。先在目标目录旁写入私有临时目录，核对停止信号和来源状态，再重命名发布。直接 QQ 导出的临时目录仍位于导出根目录下一层。已有同名目录时另起随机后缀。仅当上一结果就是原目标、文件集合符合纯文字档案清单且每个文件逐字节相同时才可复用，报告另行保存。测试应覆盖记录缩短、旧分块、符号链接和取消。窗口和截图各自使用独立的保存路径。

启用本机转写时，`VoiceProgress` 查看同一任务的进度和已知成品缓存。适配器仅在当前记录有音频、消息编号与音频摘要和模型都匹配时复用已完成的结果。转写停止时可单独保存检查点。继续使用原来源和保存位置后，已消费的检查点通过归属核对才允许清理。完整缓存不整份复制到新档案。

### 微信选段确认

`POST /api/wechat/participants` 检查各批文本并按顺序计算指纹，绑定本次选择。`POST /api/start` 中的两种确认互斥。

- 恰有两个可区分的昵称、有可分析文字且消息头没有歧义时，返回昵称、发言数和 `fingerprint`。用户确认是双人私聊并选定本人后提交 `confirmedSelf`，包含 `name`、`privateChat: true` 和 `fingerprint`。身份依据是用户核对的显示名，无法验证微信账号。
- 两个昵称也可能来自群聊。用户可在上述核对页改选「同一群聊」，沿用本次 `fingerprint`。至少三个可区分昵称且消息头没有歧义时，接口只提供群聊核对所需的 `groupFingerprint`，不返回成员名单。确认选段来自同一群聊后提交 `confirmedGroup`，包含 `groupChat: true` 和对应的 `fingerprint`。显示名重名或改名会影响人数。
- 两种确认都限制在 50 万条以内。归档前重新校验选择与指纹，读取时复核批次。未确认的原生选段可以浏览和另存。私聊确认、群聊确认与未确认的选择使用不同的档案目录标识。

## 报告任务与身份边界

`POST /api/start` 和 `POST /api/screenshots/export` 省略 `reportFlow` 时只归档。导出界面启用自动分析时可发送以下配置。

```json
{
  "reportFlow": {
    "mode": "local",
    "relationship": "colleague",
    "selfRole": "manager",
    "includeGroups": true
  }
}
```

`mode` 必须为 `local`，`relationship` 必须是有效的双人视角，`selfRole` 和 `includeGroups` 可省略。旧调用默认不启用群聊。自动流程拒绝额外字段和云端配置。`GET /api/config` 的 `relationshipRoles` 提供视角与可选本人角色。`selfId` 用于确定哪位发言者是本人，`selfRole` 表达本人在该关系中的角色，后者不能替代身份校验。

1. `archiving → inspecting`。先保存档案。每次成功保存都产生新的 `archiveRevision`，即使目录相同也重置旧报告入口、证据和预览。`report_flow.ExportReport` 记录消息与清单文件的设备、文件标识、大小和修改时间，恢复任务和发布前复核。
2. **群聊分支**。启用 `includeGroups` 时先检查群聊，再判断双人分析资格。明确的群聊信号优先，即使所选时段只有两人发言。普通来源会结合会话元数据、消息标记与可区分发言者数量，旧档案缺少标记时再检查消息。微信原生选段依赖明确的群聊确认。群聊不调用双人心理框架或在线 AI。
3. **双人分支**。`relationship.prepare_analysis` 要求恰有两位可识别参与者、无群聊信号和未解析发送者，所选日期内有双方的有效消息及可分析文字。本人标记冲突时撤销自动认定。自动任务无法唯一确定本人时进入 `identity`。界面用任务 ID 和候选序号调用 `POST /api/report-flow/resume`，服务端校验任务、当前档案与文件状态。刷新页面可继续。跨进程恢复需要先显式保存待办。手动页面通过 `/api/analysis/inspect` 读取候选人，再携带 `selfId` 预览。
4. `analyzing → writing → complete`。双人和群聊共用 `Controller.generate_report` 发布流程。HTML 与 JSON 在目标磁盘暂存，检查取消和自动任务的档案状态后，整目录重命名至 `relationship-reports/YYYYMMDD-HHMMSS-xxxxxx/`。默认在档案目录或来源文件所在目录发布。直接分析浏览器暂存档案时，改用数据目录下的 `exports/imported-reports`。内置教程示例写入 `exports/synthetic-chat`，不登记到历史。
5. **分支结束**。不满足双人条件可进入 `archive_only`。自动分析被取消时进入 `stopped`，生成异常进入 `failed`。这些状态均保留已经保存的档案。历史登记失败只提示用户通过报告文件夹查看，已发布文件仍然有效。

### 待办恢复

`GET /api/pending` 返回待办摘要。只有已保存双人档案且等待确认本人的导出任务能通过 `POST /api/pending/save` 保存。新记录覆盖旧待办。每次保存附带独立的随机版本号，即使时间相同也会使旧操作失效。旧版待办仍可恢复。恢复验证和语音复用通过 `archive_delivery.archive_family` 识别同一来源的原名与新副本。`pending/restore` 复核档案路径、固定文件、内容指纹和消息数，重新运行本地分析准备以重建候选人。恢复会清除上一任务的 AI 预览，停在选人步骤。本人选择提交后清除对应待办，`pending/clear` 可手动移除。两者均不删除原档案。

### 双人统计与 AI

- `analysis_input.message_time` 复用时间解析与精度判断。零时间戳和只有日期的标题不能当作午夜消息。只精确到分钟的同一分钟记录保留原顺序。`limited_history` 标记窗口、截图、微信原生选段及不完整导出，避免把换人、段首直接解读为回复或主动性。
- `local_analysis.py` 按北京时间生成周一至周日、0 至 23 时的联合计数矩阵。旧报告只有单维统计时，按已有数据呈现。`sentiment.py` 按有效文字消息统计正向、负向、混合、未标记，规则特征可在同一消息中多次命中。未标记不能视作中性。
- `message_context.py` 提供引文、转述、提问、条件和疑似反讽的分句信息。同事视角区分第一人称接手与分派、请求等句式，不能据此认定任务已完成。参见[语境对照检查](context-validation.md)。
- `POST /api/analysis/prepare` 在显式离线模式下跳过 AI 分批，只向页面返回预览句柄和覆盖信息。离线句柄不能用于 AI 发送。
- 手动 AI 预览绑定规范化后的接口地址和模型。界面修改选择或参数会清除预览与同意状态。`POST /api/analysis/start` 需要匹配的预览和明确同意，密钥在实际调用时提交。预览有效期为 15 分钟，状态轮询回收过期预览，成功提交后不能重用。
- 受限来源和分钟精度来源在请求中用段首、换人计数代替发起次数和秒级延迟分布。原文批次和后续综合都提示样本边界。模型声称双方有明确问答时需检查两边的引用，对常见的全量历史、主动性和伪精确计时表述进行校验。规则无法确定改写后的所有语义，引用存在也不能证明推断正确。
- 各批次与中间、最终综合使用同一关系框架，校验结构、理论标识和引用继承。调用失败时注明完成情况并回退本地统计。`report_public.py` 投影双人报告字段，`report.html` 与 `report-data.json` 不写入消息数组和证据索引。模型解释和用户补充要求仍可能涉及隐私，分享前应检查。

### 群聊统计

在「关系分析」中重新打开含 `isGroup: true` 的统一档案时，`saved_group` 核对清单与消息文件，只返回总数，不返回成员名单。`analysis/prepare` 仅允许 `archive`、`mode: local` 与 `relationship: group`，通过目录选择时另附 `sourceReview`。启动和发布前重新核对档案。

`group_report.py` 读取统一档案，排除系统消息，统计匿名发言者分布、活跃日、月度消息量与时段。无有效时间的消息单独计数，不能用于补全月份。成员以发言数排序编号，编号只在本份报告内有效。

回复网络仅使用明确的引用消息或目标成员。无法定位、多个标识指向不同成员，或目标消息明确晚于引用消息时标为无法核实。时间精度重叠时不按行序推断。自引用单独计数，不按相邻发言顺序推断边。群聊采用独立的聚合字段白名单，不输出成员昵称、原始账号、引文或双人情感构成。

## 本机数据生命周期

| 对象 | 保存位置与失效条件 |
| --- | --- |
| 浏览器拖入的文件 | `FileIntake` 在临时目录中隔离每次接收，最多保留最近两次成功接收的文件。接收失败清理该次副本，服务正常关闭清理暂存。通过路径选择的原文件不受影响。 |
| 当前双人报告的证据 | `EvidenceIndex` 仅在开启脱敏且有有效引用时，从已按日期筛选的消息构建。每个观察或人物描述最多展示 4 处引用，每处向前、向后各取至多 2 条，不跨越 30 分钟以上的间隔，每条最多 360 字符。仅保留在当前进程内存。 |
| 证据窗口 | `POST /api/analysis/evidence` 要求服务空闲且 `id` 与当前 `evidenceId` 匹配。关闭弹窗、页面隐藏或切换结果时清理页面片段。成功选择新档案、开始新的手动分析或退出进程后，旧证据失效。历史回看不会恢复证据。 |
| 未完成的转写 | 保存位置下的 `.chat-*.voice.local.json`，含已完成的语音文字、模型标识和匹配信息。属于私有资料。 |
| 本机待办 | `pending-report.local.json` 保存一条档案路径、关系视角、可选角色、条数、时间和校验信息。候选人列表、聊天正文和 AI 授权不写入待办。 |
| 本机历史 | `report-history.local.json` 保存随机 ID、白名单摘要、可选本机别名、报告位置和两个文件的大小与 SHA-256 摘要。`report-history.local.key` 是随机生成的本机索引校验密钥，用于 HMAC 校验。两者默认持久化。索引包含本机路径，应作为私有数据保管。 |
| 档案与报告 | 保存在本机，独立于临时文件、内存证据与历史索引。移除一条历史记录或清空历史均不删除档案、报告或另存的副本。清空历史同时删除索引和其校验密钥。 |

### 历史回看与月度对比

历史列表在页面内使用别名、日期、来源和视角等摘要字段匹配关键词。筛选期间不允许清空索引。旧记录缺少来源信息时不补推平台。选择、打开和对比均以报告 ID 为准。

- `GET /api/history` 按生成时间倒序返回摘要与文件可用状态，不公开路径。`GET /history/{id}/report.html` 需要本次会话 Cookie，只返回已登记报告的 HTML。读取前校验索引、目录命名、符号链接和两个文件的内容摘要。文件移走或被修改后拒绝回看和对比。
- `POST /api/history/alias` 接收 `id` 和 `alias`。本机别名最多 40 个单行可见字符，空字符串清除别名。只更新历史索引，保留原报告中的称呼与关系标记。
- `POST /api/history/compare` 接收 `id` 和可选的 `otherId`。从各自的 `report-data.json` 读取实际月度统计，按月份升序返回 `series` 与 `limitations`。只列出有消息的月份，缺月不补零。文字情感缺失时 `textCount` 与 `counts` 为 `null`，分母为零时不计算比例。不同报告不合并计数，也不匹配成员身份。
- 月度 `activeDays` 在双人报告中从 `dailyCounts` 归集并核对总量，群聊报告由 `monthlyCounts` 提供。旧报告缺少可靠数据时返回空值。对比同时给出来源平台和覆盖范围，两份报告的 `overlap` 只比较样本首尾日期，不核验消息是否重复。
- `POST /api/history/forget` 按 ID 移除记录，`POST /api/history/clear` 清空索引。历史界面只操作登记记录，无需向服务端提交本机路径。

## 运行环境与扩展

本机服务监听 `127.0.0.1`，工作区 API 使用本次启动的 `X-Archive-Token`。原生视图使用临时网站存储。Mac 交给系统浏览器打开报告或档案时，先从本地根页面取得 `HttpOnly` 会话 Cookie，再由固定片段或受限的历史 ID 导航。片段不包含密钥、本机路径或任意跳转地址。

桌面包中的 `ROOT` 定位只读资源，`data_root(ROOT)` 定位日志、默认导出、历史索引和可选组件。`CHATARCHIVE_DATA_DIR` 可为测试或便携部署指定数据目录。冻结程序通过 `--helper filepicker` 或 `--helper wechat_worker` 启动已知辅助入口。Mac 文件选择使用系统能力，Windows 使用独立进程的 Tkinter。

教程在首轮配置和任务状态加载后判断是否显示，跳过带片段的导航、已有结果和正在进行的任务。跳过或完成后，仅将教程版本原子写入 `onboarding.local.json`。教程选项与正式表单隔离，确认生成示例后才交给 `loadDemo` 按离线流程处理。

扩展输入格式时，在适配层归一化并覆盖双人、群聊、冲突身份和缺失日期测试。扩展关系框架时同步维护角色配置、理论注册表、八维定义、提示词、来源白名单及对应测试。更新分析规则时应使旧预览失效。
