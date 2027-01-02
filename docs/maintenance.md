# ChatArchiveTool 维护指南

第一次接手时，先跑一次基础检查，再用[内置示例](../README.md#先试一份示例)了解用户走过的步骤。排查时从用户最后一次成功的操作入手，只用合成记录复现。

[按界面找代码](#按界面找代码) · [排查选段问题](#排查选段问题) · [验证改动](#验证改动) · [检查安装包](#检查安装包)

## 开始工作

源码开发推荐 Python 3.12 和 Node.js 22。从仓库根目录执行以下命令。Windows 的虚拟环境命令见[开发与验证](../README.md#开发与验证)。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python scripts/check.py
```

基础检查包含 Python 测试、界面行为和 QQ 会话两组 Node 测试。每组在单独的临时目录运行，允许测试服务绑定本机回环地址。检查程序不会自动安装工具。失败时看首个未通过的脚本和测试名，修复后重跑整组。运行桌面成品无需 Node.js。

## 按界面找代码

| 用户遇到的情况 | 从这里开始 | 重点复查 |
| --- | --- | --- |
| 启动、首次教学、窄窗口、深色主题 | `web/index.html`、`web/workspace.js`、`web/onboarding.js` | 键盘焦点、减少动态效果、跳过与重播 |
| 进度卡住，旧结果覆盖新任务 | `web/connection.js`、`web/app.js`、`web_app.Controller` | 请求返回顺序、前后台切换、失败恢复 |
| 点按钮后接口报错 | `web_http.py` → `web_actions.py` → `web_app.py` | 请求体和会话校验、动作分发、任务状态 |
| 微信或 QQ 会话找不到、重选或过期 | `web/session-list.js`、`web/sessions.js`、`session_workspace.py`、`mac_sessions.py` | 区分列表与预览，核对权限、候选 ID 和有效期 |
| 窗口能选中，文字或时间缺失 | `native/mac_sessions.swift`、`native/mac_sessions_core.swift` | 用合成辅助功能树复现，核对时间精度、昵称和跳过数 |
| 上翻追加、撤销或本人顺序异常 | `web/session-review.js`、`mac_selection.py`、`mac_overlap.py` | 先核对当前会话，再确认新屏末尾与已选开头唯一重叠。只按已核对的姓名恢复本人 |
| 报告的多屏统计或范围有误 | `analysis_input.py` 的 `visible_capture_counts` 和 `visible_capture_note` | 双人、群聊与 AI 使用相同的计数校验。多屏跳过次数可能含重复 |
| 同名文件、分批导出、文件被替换 | `local_sessions.py`、`file_intake.py`、`web/intake.js` | 列举和使用前都要核对来源，避免混入旁边的档案 |
| QQ 独立服务、日期或保存路径 | `qq_sessions.py`、`web/qq-sessions.js`、`export_plan.py` | 连接、筛选与归档计划各自验证，保留旧目录规则 |
| 重新导出后多出旧消息、任务停止、恢复转写 | `archive_delivery.py`、`voice_progress.py`、`core.py`、`wechat_adapter.py` | 先校验再发布，原档案不变，转写仅按消息编号、音频和模型复用 |
| 日期偏移、同一分钟乱序、截图被当成全量 | `analysis_input.py`、`relationship.py`、`group_report.py` | 共用 `message_time` 与 `limited_history`，检查来源精度和实际收录范围 |
| 归档后等待选本人或恢复待办 | `report_flow.py`、`pending_report.py`、`web/pending.js` | 档案身份、待办替换和原档案保留 |
| 关系视角、情感、AI 预览 | `relationship_roles.py`、`sentiment.py`、`analysis_prompts.py`、`analysis_response.py` | 角色切换清空旧授权，检查引文、分母及[语境对照](context-validation.md) |
| 报告数字、排版、群聊匿名性 | `report_public.py`、`relationship_report.py`、`report_figures.py`、`report_excerpt.py`、`group_report.py` | 显示范围、HTML 与 JSON 一致性、打印和匿名字段 |
| 别名、对比、重复报告 | `report_history.py`、`web/history.js`、`session_workspace.py` | 历史 ID、文件完整性、筛选状态与旧索引兼容 |

页面按钮发出的请求从 `web/connection.js` 进入本机服务。新增操作时，将请求大小、身份和响应格式留在 `web_http.py`。将业务分派放在 `web_actions.py`，由控制器协调互斥、取消与结果发布。日期、来源选项和目录规则由 `ExportPlan` 处理。不要在 HTTP 处理器里重复解析聊天或写报告。完整数据流见[项目结构](architecture.md)。

## 排查选段问题

在 **使用帮助** 或 **处理记录** 打开 **查看排查摘要**，按需刷新，核对后手动复制。摘要来自 `web/support.js` 定义的固定选项，显示最近的选段提示。它不会主动探测系统授权，也不会上传内容。新增提示时同步更新文案和 `tests/support_checks.cjs`，让未知内容保持隐藏。

| 提示码 | 请使用者先尝试 |
| --- | --- |
| `not_running` | 登录目标客户端，展开主窗口，再刷新会话。 |
| `permission` | 核对系统列出的辅助功能授权对象。也可以直接导入已有文件。 |
| `unavailable` | 展开会话列表，关闭遮挡列表的弹窗，再刷新。 |
| `stale` | 客户端列表已经改变。重新选择并核对名称和时间范围。 |
| `unverified` | 保持目标会话可见，重试。仍无法核对时使用已有文件。 |
| `ambiguous_window` | 只保留客户端主窗口，手动回到原会话，再点追加。 |
| `no_messages` | 让带日期、昵称和文字的消息出现在窗口中。 |
| `session_expired` | 在刷新的列表中重新选择会话并核对本人或群聊。 |
| `output_unavailable` | 在核对页更改到可写目录，再点确认。 |

反馈只需说明最后成功的步骤、预期和实际表现。请勿索取聊天内容、未遮挡的截图、整份日志、用户目录、服务地址、登录凭据或密钥。[排查窗口示例](images/support.png)使用合成数据。

## 验证改动

| 改动 | 先运行 | 重点 |
| --- | --- | --- |
| 桌面页面、静态资源 | `python scripts/check_frontend.py` | 页面引用、静态 ID 和文件登记，动态节点需浏览器覆盖 |
| 日期、来源与目录 | `python -m unittest discover -s tests -p test_export_plan.py` | 合法上下界、反向日期、平台与目标目录 |
| 目录更换、旧文件或进度丢失 | `python -m unittest discover -s tests -p test_archive_delivery.py` | 同时检查 `test_source_review.py`、`test_voice_progress.py` 和 `test_session_lifetime.py` |
| 新增 API、分析规则或状态 | `python scripts/check.py` | HTTP、控制器、报告与 Node 交互 |
| 窗口中途关闭、按钮请求中断 | `python -m unittest discover -s tests -p test_web_http.py` | JSON 接收不全时禁止分派。发送响应时断开不重试操作，保留业务层异常处理 |
| 首页、选会话、报告或历史 | `python scripts/check.py --browser` | 基础三组加 Chromium 六组，已有基础结果时可用 `--only-browser` |
| Mac 辅助功能解析 | `python scripts/build_mac_sessions.py` | 编译 Swift 并验证合成树，不读取真实聊天 |
| 已打开会话置顶或快捷键 | `python -m unittest discover -s tests -p test_current_session.py` | 检查临时 ID、一次性标记、只读首屏。浏览器测试 `current_session_checks.cjs` 检查过滤、显示上限与键盘 |
| 追加和撤销 | `python -m unittest discover -s tests -p test_session_extend.py` | 同时检查 `test_mac_overlap.py`、`test_session_lifetime.py`、`test_multiscreen_report.py` 与浏览器的 `screen_checks.cjs` |
| Mac 原生窗口 | `python scripts/smoke_mac_window.py` | 需要图形会话和 Swift，实际 WebKit 搭配模拟客户端 |
| 随包文档、截图和示例 | `python -m unittest discover -s tests -p test_release_files.py` | 版本号、公开文件清单、相对链接 |

### 可选的 Chromium 环境

已有 Playwright 和 Chromium 可直接复用。需要单独准备时，以下命令将 Node 依赖放入本仓库忽略的目录。首次安装需要联网。

```sh
npm install --prefix .test-work/browser-tools --no-save --no-package-lock playwright@1.62.1
export NODE_PATH="$PWD/.test-work/browser-tools/node_modules"
node "$NODE_PATH/playwright/cli.js" install chromium
python scripts/check.py --browser
```

PowerShell 中将第二行换成 `$env:NODE_PATH = "$PWD/.test-work/browser-tools/node_modules"`，第三行使用 `node "$env:NODE_PATH/playwright/cli.js" install chromium`。指定已有 Chromium 执行文件可使用 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`。

### 改动页面资源

1. 在 `web/index.html` 使用 `/文件名.js` 或 `/文件名.css` 的形式，文件名用英文、数字、点、短横线或下划线。带 `defer` 的脚本按依赖顺序排列。
2. `web_assets.py` 从入口页生成桌面公开资源清单。只嵌入报告的脚本或样式列入 `REPORT_ASSETS`，由报告写入器读取。不要开放整个目录。
3. 同时检查浅色、深色、320 像素窄屏、键盘和减少动态效果。测试用户连续点击、退回重选、取消目录选择、旧响应迟到和报告文件移走等情形。

### 更新报告样例

改动图表、用词或排版后，运行 `python scripts/sample_report.py`。如果提示示例过期，运行 `python scripts/sample_report.py --write`，打开 [随包示例](../examples/sample-report.html) 核对桌面、窄屏与 A4 打印。脚本固定使用内置合成对话和朋友视角，比较时忽略生成时间。请保留合成示例的声明，避免把真实档案用于公开演示。

## 检查安装包

变更版本时同步更新 `VERSION`、[首页说明](../README.md)和[更新记录](release-notes.md)。公开文档、截图和合成示例按文件名加入 `scripts/build_release.py` 的 `RELEASE_FILES`。避免递归复制工作目录或个人报告。发布前运行[原生构建与打包检查](releases.md)，再对解压后的程序确认离线启动、生成与回看。检查范围和未覆盖的真实环境见[验证记录](validation.md)。

应用资源由 `scripts/runtime_assets.py` 逐项收录。新增网页资源时优先更新页面入口或报告资源表，新增依赖时核对所需文件和许可。构建完成自动检查 ZIP 内容，下载 CI 产物后可在对应提交再次运行 `python scripts/verify_release.py 下载目录`。如果提示资源不一致，先核对提交，再检查文件清单和构建目录，保留检查规则。
