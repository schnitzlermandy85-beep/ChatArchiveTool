# 项目结构与扩展入口

v0.4.0 先区分「打开已有档案」和「把来源文件保存为档案」。前者进入双人分析检查，后者可在保存成功后自动生成双人或群聊报告。两条路径共用报告发布和历史管理，原始档案与报告分别保存。

| 文件／目录 | 职责 |
| --- | --- |
| `start.cmd`、`start.command`、`app.py` | Windows／Mac 启动、环境检查、日志、打包后的辅助进程分派 |
| `platform_support.py` | 平台能力、可写数据目录、系统文件夹打开 |
| `ChatArchiveTool.spec`、`scripts/`、`.github/workflows/release.yml` | 原生打包、实包冒烟验证、三平台 Release 发布 |
| `web_app.py`、`filepicker.py` | 本机 HTTP 服务、任务状态、文件选择、浏览器入口 |
| `native/mac_launcher.swift` · `native/mac_window.swift` | AppKit 协调进程生命周期，WebKit 负责窗口、菜单、文件选择与受限跳转 |
| `native/wechat_share/ShareViewController.swift` · `native_share.py` | 可选的 Mac 微信分享扩展、用户选择保存 ZIP、交给主窗口打开 |
| `file_intake.py` · `web/intake.js` | 接收本机路径或浏览器拖入的单个文件，判断来源、暂存和分派 |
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
| `local_analysis.py` · `sentiment.py` | 会话、联合时间矩阵、离线回顾、语气规则与分人分月计数 |
| `analysis_prompts.py` · `analysis_response.py` | 各轮提示、长度契约、结构、引用继承与回显检查 |
| `psychology_frameworks.py` | 按视角装配主辅理论、八维定义、固定推断要求 |
| `psychology_references.py` | 已核验的理论来源白名单 |
| `report_public.py` | HTML 和 JSON 共用的嵌套字段白名单与文献注册表 |
| `group_report.py` · `web/group-report.css` | 群聊判定、匿名成员统计、明确回复网络及独立的报告输出白名单 |
| `evidence.py` · `web/evidence.js` | 当前双人报告的脱敏会话片段与临时回看窗口 |
| `report_history.py` · `web/history.js` | 本机历史索引、报告校验与回看、单份或两份报告的月度对比 |
| `relationship_report.py` · `report_figures.py` · `report_monthly.py` | 中文论文排版、聚合图表、日历、跨月分组 |
| `web/report.css` · `web/report.js` | 写入报告的屏幕和打印样式、键盘读图与打印控件 |
| `report_method.py` · `web/report_method.js` · `web/report_png.js` | 按分析路径生成 SVG 和 PaperBanana 说明，在浏览器本地校验、导入插图和另存报告，不调用外部服务 |
| `viewer.html` | 归档聊天的离线浏览模板 |
| `tests/`、`run_tests.py` | 合成数据回归测试和前端交互检查 |
| `examples/` | 合成双人会话与本地示例报告 |
| `vendor/` | 带许可证和固定来源的第三方代码 |

## 接收、归档与分析

```mermaid
flowchart TD
    A[本机文件或目录] --> B[识别来源]
    B -->|已有统一档案| C[手动双人分析检查]
    B -->|微信或 QQ 导出| D[核对来源与导入选项]
    E[本机 QCE 或 Windows 微信组件] --> F[保存统一档案]
    D --> F
    G[已核对的截图] --> F
    F -->|只归档| H[浏览或另存]
    F -->|自动离线报告| I{核对会话类型}
    I -->|允许且已识别群聊| J[匿名群聊统计]
    I -->|符合双人条件| K[核对本人身份和关系视角]
    I -->|不符合条件| H
    K --> L[本机双人统计与情感线索]
    C -->|身份和日期核对通过| L
    C -->|手动选择 AI| M[预览脱敏批次并确认发送]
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

### 来源适配

| 来源 | 归档与校验 |
| --- | --- |
| QQ 直接导出 | `core.QCE` 只连接本机 HTTP 服务，禁用代理和重定向。会话列表中的群聊标记随导出传入。默认请求 JSON 与媒体 ZIP，`messagesOnly: true` 只创建 JSON 任务并跳过媒体下载。 |
| 已有 QQ 导出 | 没有媒体包时，`qq_messages.bundle_messages` 复用 `analysis_input.iter_analysis_input` 读取 QCE JSON、JSONL、分块目录或受支持的消息 ZIP，标明 `mediaProvided=false`。另有媒体 ZIP 时，由 `core.bundle` 校验媒体并关联消息，按选项进行本机语音转写。 |
| 微信结构化导出 | `wechat_adapter.bundle_wechat` 解析支持的 JSON 或含 `chat_full_parsed.json` 的目录。直接读取仅在 Windows 通过可选组件和独立进程运行。Mac 使用已有导出、合并转发或截图。 |
| 微信合并转发 | `wechat_native.py` 接受符合微信原生格式的 TXT、ZIP 或解压目录。Mac 分享扩展可先将 ZIP 保存到用户选定的位置，再交给主窗口核对。选段按分钟记录时间，标注 `selected_messages_only`。 |
| 截图 | 支持 OCR 组件的 Mac 在本机识别。用户核对文字、发送者、时间与重复消息后再保存，标注 `screenshots_only`。发送者或时间未补全时只归档，截图不进入自动群聊分支。 |

`core.save_archive` 生成 `manifest.json`、`messages.jsonl`、`media-manifest.json`、`analysis.txt`、浏览分块和 `index.html`。档案包含聊天内容，可能还保留来源文件、截图和媒体。`POST /api/archive/save-text` 只对当前成功保存的档案另存 TXT 或 CSV，校验格式和写入期间的来源一致性。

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
3. **双人分支**。`relationship.prepare_analysis` 要求恰有两位可识别参与者、无群聊信号和未解析发送者，所选日期内有双方的有效消息及可分析文字。本人标记冲突时撤销自动认定。自动任务无法唯一确定本人时进入 `identity`。界面用任务 ID 和候选序号调用 `POST /api/report-flow/resume`，服务端校验任务、当前档案与文件状态。刷新页面可继续，同一进程结束后需重新分析。手动页面通过 `/api/analysis/inspect` 读取候选人，再携带 `selfId` 预览。
4. `analyzing → writing → complete`。双人和群聊共用 `Controller.generate_report` 发布流程。HTML 与 JSON 在目标磁盘暂存，检查取消和自动任务的档案状态后，整目录重命名至 `relationship-reports/YYYYMMDD-HHMMSS-xxxxxx/`。默认在档案目录或来源文件所在目录发布。直接分析浏览器暂存档案时，改用数据目录下的 `exports/imported-reports`。内置教程示例写入 `exports/synthetic-chat`，不登记到历史。
5. **分支结束**。不满足双人条件可进入 `archive_only`。自动分析被取消时进入 `stopped`，生成异常进入 `failed`。这些状态均保留已经保存的档案。历史登记失败只提示用户通过报告文件夹查看，已发布文件仍然有效。

### 双人统计与 AI

- `local_analysis.py` 按北京时间生成周一至周日、0 至 23 时的联合计数矩阵。旧报告只有单维统计时，按已有数据呈现。`sentiment.py` 按有效文字消息统计正向、负向、混合、未标记，规则特征可在同一消息中多次命中。未标记不能视作中性。
- `POST /api/analysis/prepare` 在显式离线模式下跳过 AI 分批，只向页面返回预览句柄和覆盖信息。离线句柄不能用于 AI 发送。
- 手动 AI 预览绑定规范化后的接口地址和模型。界面修改选择或参数会清除预览与同意状态。`POST /api/analysis/start` 需要匹配的预览和明确同意，密钥在实际调用时提交。预览有效期为 15 分钟，状态轮询回收过期预览，成功提交后不能重用。
- 各批次与中间、最终综合使用同一关系框架，校验结构、理论标识和引用继承。调用失败时注明完成情况并回退本地统计。`report_public.py` 投影双人报告字段，`report.html` 与 `report-data.json` 不写入消息数组和证据索引。模型解释和用户补充要求仍可能涉及隐私，分享前应检查。

### 群聊统计

在「关系分析」中重新打开含 `isGroup: true` 的统一档案时，`saved_group` 核对清单与消息文件，只返回总数，不返回成员名单。`analysis/prepare` 仅允许 `archive`、`mode: local` 与 `relationship: group` 三项。启动和发布前重新核对档案。

`group_report.py` 读取统一档案，排除系统消息，统计匿名发言者分布、活跃日、月度消息量与时段。无有效时间的消息单独计数，不能用于补全月份。成员以发言数排序编号，编号只在本份报告内有效。

回复网络仅使用明确的引用消息或目标成员。无法定位、多个标识指向不同成员、回复自己等情况分别计数，不按相邻发言顺序推断边。群聊采用独立的聚合字段白名单，不输出成员昵称、原始账号、引文或双人情感构成。

## 本机数据生命周期

| 对象 | 保存位置与失效条件 |
| --- | --- |
| 浏览器拖入的文件 | `FileIntake` 在临时目录中隔离每次接收，最多保留最近两次成功接收的文件。接收失败清理该次副本，服务正常关闭清理暂存。通过路径选择的原文件不受影响。 |
| 当前双人报告的证据 | `EvidenceIndex` 仅在开启脱敏且有有效引用时，从已按日期筛选的消息构建。每个观察或人物描述最多展示 4 处引用，每处向前、向后各取至多 2 条，不跨越 30 分钟以上的间隔，每条最多 360 字符。仅保留在当前进程内存。 |
| 证据窗口 | `POST /api/analysis/evidence` 要求服务空闲且 `id` 与当前 `evidenceId` 匹配。关闭弹窗、页面隐藏或切换结果时清理页面片段。成功选择新档案、开始新的手动分析或退出进程后，旧证据失效。历史回看不会恢复证据。 |
| 本机历史 | `report-history.local.json` 仅保存随机 ID、白名单摘要、报告位置和两个文件的大小与 SHA-256 摘要。`report-history.local.key` 是随机生成的本机索引校验密钥，用于 HMAC 校验。两者默认持久化。索引包含本机路径，应作为私有数据保管。 |
| 档案与报告 | 保存在本机，独立于临时文件、内存证据与历史索引。移除一条历史记录或清空历史均不删除档案、报告或另存的副本。清空历史同时删除索引和其校验密钥。 |

### 历史回看与月度对比

- `GET /api/history` 按生成时间倒序返回摘要与文件可用状态，不公开路径。`GET /history/{id}/report.html` 需要本次会话 Cookie，只返回已登记报告的 HTML。读取前校验索引、目录命名、符号链接和两个文件的内容摘要。文件移走或被修改后拒绝回看和对比。
- `POST /api/history/compare` 接收 `id` 和可选的 `otherId`。从各自的 `report-data.json` 读取实际月度统计，按月份升序返回 `series` 与 `limitations`。只列出有消息的月份，缺月不补零。文字情感缺失时 `textCount` 与 `counts` 为 `null`，分母为零时不计算比例。不同报告不合并计数，也不匹配成员身份。
- `POST /api/history/forget` 按 ID 移除记录，`POST /api/history/clear` 清空索引。历史界面只操作登记记录，无需向服务端提交本机路径。

## 运行环境与扩展

本机服务监听 `127.0.0.1`，工作区 API 使用本次启动的 `X-Archive-Token`。原生视图使用临时网站存储。Mac 交给系统浏览器打开报告或档案时，先从本地根页面取得 `HttpOnly` 会话 Cookie，再由固定片段或受限的历史 ID 导航。片段不包含密钥、本机路径或任意跳转地址。

桌面包中的 `ROOT` 定位只读资源，`data_root(ROOT)` 定位日志、默认导出、历史索引和可选组件。`CHATARCHIVE_DATA_DIR` 可为测试或便携部署指定数据目录。冻结程序通过 `--helper filepicker` 或 `--helper wechat_worker` 启动已知辅助入口。Mac 文件选择使用系统能力，Windows 使用独立进程的 Tkinter。

教程在首轮配置和任务状态加载后判断是否显示，跳过带片段的导航、已有结果和正在进行的任务。跳过或完成后，仅将教程版本原子写入 `onboarding.local.json`。教程选项与正式表单隔离，确认生成示例后才交给 `loadDemo` 按离线流程处理。

扩展输入格式时，在适配层归一化并覆盖双人、群聊、冲突身份和缺失日期测试。扩展关系框架时同步维护角色配置、理论注册表、八维定义、提示词、来源白名单及对应测试。更新分析规则时应使旧预览失效。
