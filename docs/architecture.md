# 项目结构与扩展入口

| 文件／目录 | 职责 |
| --- | --- |
| `start.cmd`、`start.command`、`app.py` | Windows／Mac 启动、环境检查、日志、打包后的辅助进程分派 |
| `platform_support.py` | 平台能力、可写数据目录、系统文件夹打开 |
| `ChatArchiveTool.spec`、`scripts/`、`.github/workflows/release.yml` | 原生打包、实包冒烟验证、三平台 Release 发布 |
| `web_app.py`、`filepicker.py` | 本机 HTTP 服务、任务状态、文件选择、浏览器入口 |
| `native/mac_launcher.swift` · `native/mac_window.swift` | AppKit 协调进程生命周期，WebKit 负责窗口、菜单、文件选择与受限跳转 |
| `web/workspace.js` · `web/app.js` | 路由、主题、弹窗及导出工作流 |
| `web/onboarding.js` · `web/onboarding.css` | 首次启动判断、三步交互练习、离线动画与减少动态效果适配 |
| `web/export.js` · `web/import.js` | 按平台选择导出入口、隔离来源路径、核对微信私聊身份与另存状态 |
| `qq_messages.py` · `archive_text.py` | 由结构化消息生成无媒体的 QQ 档案，从统一档案流式写出可读 TXT / CSV |
| `report_flow.py` · `web/flow.js` | 归档后自动分析、暂停和恢复本人选择、任务面板 |
| `relationship_roles.py` · `web/roles.js` | 12 种视角的名称、分组、观察重点与推断边界，向各入口提供同一份配置 |
| `web/analysis.js` · `web/screenshots.js` | 身份确认、AI 预览与同意状态、示例分析及独立的 OCR 草稿 |
| `core.py` | QQ API、媒体关联、统一档案及本地语音转写 |
| `wechat_adapter.py`、`wechat_worker.py`、`setup_wechat.py` | 微信适配、Windows 独立读取进程、可选组件安装 |
| `desktop_exporters.py`、`mac_wechat.py` | QCE 组件管理与启动；Mac 微信官方导出能力状态（旧读取实现仅保留为历史源码） |
| `analysis_input.py` | 统一档案与 QCE JSON／JSONL／分块／ZIP 读取和校验 |
| `relationship.py` | 身份、日期、脱敏、任务编排、分批及兼容接口传输 |
| `local_analysis.py` · `sentiment.py` | 会话、联合时间矩阵、离线回顾、语气规则与分人分月计数 |
| `analysis_prompts.py` · `analysis_response.py` | 各轮提示、长度契约、结构、引用继承与回显检查 |
| `psychology_frameworks.py` | 按视角装配主辅理论、八维定义、固定推断要求 |
| `psychology_references.py` | 已核验的理论来源白名单 |
| `report_public.py` | HTML 和 JSON 共用的嵌套字段白名单与文献注册表 |
| `relationship_report.py` · `report_figures.py` · `report_monthly.py` | 中文论文排版、聚合图表、日历、跨月分组 |
| `web/report.css` · `web/report.js` | 写入报告的屏幕和打印样式、键盘读图与打印控件 |
| `report_method.py` · `web/report_method.js` · `web/report_png.js` | 按分析路径生成 SVG 和 PaperBanana 说明，在浏览器本地校验、导入插图和另存报告，不调用外部服务 |
| `viewer.html` | 归档聊天的离线浏览模板 |
| `tests/`、`run_tests.py` | 合成数据回归测试和前端交互检查 |
| `examples/` | 合成双人会话与本地示例报告 |
| `vendor/` | 带许可证和固定来源的第三方代码 |

```mermaid
flowchart TD
    A[已有导出或新导出] --> B[读取并校验消息]
    B --> C[确认身份、关系和日期]
    C --> D[本地行为统计]
    C --> E[脱敏并完整分批]
    E --> F[用户核对请求并确认发送]
    F --> G[所选关系的心理学规则与兼容 API]
    G --> H[逐批结构、引用和理论 ID 校验]
    H --> I[有界分层综合并校验继承引用]
    D --> J[离线 HTML 与结构化报告]
    I --> J
    G -->|失败| K[注明完成情况并回退本地统计]
    K --> J
```

扩展关系框架时同步维护理论注册表、八维定义、提示词、来源白名单及对应测试。扩展输入格式时在输入适配层归一化，避免业务层读取原始未知字段。AI 的每批、中间综合和最终综合均使用同一框架，改变规则需要使旧预览失效。

本地服务绑定环回地址并使用当次授权令牌。语音和微信组件在可选路径加载；程序目录附近的开发运行环境回退仅用于旧工作区兼容，源码仓库不附带这些组件。

桌面包中的 `ROOT` 只定位只读资源；`data_root(ROOT)` 定位用户日志、默认导出和可选微信组件。`CHATARCHIVE_DATA_DIR` 可为测试或便携部署显式指定数据目录。冻结程序通过 `--helper filepicker` 或 `--helper wechat_worker` 启动已知辅助入口，不将应用当成 Python 解释器。Mac 文件选择使用系统 `osascript`，Windows 使用独立进程的 Tkinter。

## 从导出到报告

`POST /api/start` 与 `POST /api/screenshots/export` 可附带 `"reportFlow":{"mode":"local","relationship":"colleague"}`。旧调用省略该字段时仍只归档，自动任务拒绝云端配置与额外参数。视角来自 `/api/config` 的 `relationshipRoles`。完整分析问题、理论及观察边界留在本机引擎。

- `archiving → inspecting → analyzing → writing → complete`。档案先独立保存，自动流程与手动分析共用同一报告生成函数。HTML 和汇总 JSON 在同一磁盘暂存，检查取消和输入变化后一次重命名发布。
- 身份不明时进入 `identity`。前端只拿本次任务 ID、参与者序号、昵称和发言条数，向 `/api/report-flow/resume` 提交 ID 和序号。恢复前校验任务和消息、清单文件的标识、大小及修改时间。应用进程仍在时刷新页面可继续。重启后可从保存的档案发起新分析。
- 明确的群聊信号优先于双人消息计数。身份矛盾时不按第一条消息猜测本人。无法分析的档案进入 `archive_only`。取消分析进入 `stopped`，写入异常进入 `failed`，两者均保留已有档案。
- 每次保存产生新的 `archiveRevision`，即使目录相同也清空旧身份、AI 预览和授权。切换视角需重新预览。进入 AI 设置不会发送聊天，也不会沿用自动流程的本地任务作为授权。

## 数据与界面边界

微信原生导入可选两阶段核对。认证请求 `/api/wechat/participants` 检查聊天文本，返回候选昵称、数量和文本指纹。只有用户明确确认私聊并选择昵称后，`/api/start` 才提交 `confirmedSelf`。导入时重新校验批次、指纹与候选人。确认过的档案与只读浏览档案分开保存。分析只将数据范围、身份依据及时间精度说明带入报告。

QQ 仅消息模式通过本机 QCE 发起一次 JSON 导出，使用与导入已有文件相同的标准化路径。认证请求 `/api/archive/save-text` 仅允许对上次成功生成的档案另存，校验当前档案、文件类型及写入期间源文件的一致性，不接受自定义输出文件名。

1. 显式离线请求在分批前返回。服务端仅把预览句柄和覆盖条数交给界面，拒绝把离线句柄用于 AI 调用。
2. 桌面 AI 预览绑定规范化后的接口地址和模型。界面编辑会清空同意状态和预览正文，成功提交的句柄只能用一次。15 分钟后句柄失效，状态轮询回收过期预览。密钥只在实际调用时提交。
3. `weekdayHourCounts` 每行对应周一至周日，每列对应北京时间 0 至 23 时。图表校验行列合计与总量。只有单维统计的旧报告无法恢复联合分布，按已有数据呈现。
4. 情感统计按文字消息计数，规则计数则允许一条消息出现多个特征。两者不可混加。证据 ID 只在内部使用，公开文件不包含消息数组。带有模型解释与补充要求的文件仍需在分享前检查。
5. 原生视图使用临时网站存储。系统浏览器需先从本地根页面取得会话 Cookie，再由固定片段进入报告或档案。片段不携带密钥、令牌、路径或任意跳转地址。
6. 教程在首轮配置和任务状态加载后判断是否显示，跳过带片段的导航、已有结果和正在运行的任务。跳过或完成后，应用通过本机认证接口在数据目录原子写入 `onboarding.local.json`，仅记录教程版本。换端口、换窗口或应用小版本升级都无需重学。教程中的选择与实际表单隔离，确认生成示例后才交给 `loadDemo` 按离线流程处理。
