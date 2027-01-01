# 从本机工作区到论文报告

## 操作失误后如何继续

Mac 首页直接给出微信和 QQ 两个窗口入口，已有文件和文件夹提供独立选择。首次练习可以随时进入真实操作，减少动态效果时改用静态图解。来源切换前后，保留与当前任务有关的提示。

- **找不到会话** 时可按类型和多个关键词缩小范围。目录中的同名记录显示批次差异。仅有一个匹配项时可按回车选择，多项结果需主动定位。
- **选错会话** 时，退回列表保留筛选词和保存目录，清除本人、角色与群聊确认。过期后需再次选择，避免后台自动切换会话。
- **不确定是否已经生成** 时，核对页可打开仍可验证的相同选段报告。历史窗口允许按别名、平台和视角组合查找。搜索时禁用清空索引，降低误删记录的风险。
- **需要协助** 时，先查看固定字段组成的本机摘要，用户决定是否复制。界面不会自动提交问题。

[窗口核对](images/mac-session.png) · [同名批次](images/session-batches.png) · [历史筛选](images/history-search.png) · [排查摘要](images/support.png)

## 让下一步容易找到

工作区把聊天导出、截图导入、关系分析和帮助放在固定位置。宽窗口用左侧导航，宽度不超过 960 像素时改用底部导航。两种布局共用表单，切换宽度时保留未完成的输入。示例入口使用程序合成的记录，可以在选择文件前先检查结果。

- [Steve Schoger 在 X 分享的按钮布局](https://x.com/steveschoger/status/1159895731286790147) 由 [Smashing Magazine 的多步流程分析](https://www.smashingmagazine.com/2022/08/back-button-ux-design/) 引用。工作区区分主要操作、返回与辅助链接。结果生成后，“打开关系报告”是最醒目的动作，打开目录保留为次级操作。
- [Emil Kowalski 在 X 讨论的动效取舍](https://x.com/emilkowalski_/status/1959952049627365474) 可对照其[作者文章](https://emilkowal.ski/ui/you-dont-need-animations)。频繁切换的导航直接响应，焦点与选中状态不依赖动画。系统要求减少动效时，界面遵从该设置。

X 原帖的直接访问受限。以上做法依据作者文章、原帖存档与媒体引用交叉核对。交互验收包括切换浅色与深色、用键盘关闭弹窗、从帮助定位到对应章节，以及修改 AI 分析条件后撤回旧授权。

## 让图表可以复核

论文结构参考 K-Dense 开源的 [Scientific Writing](https://github.com/K-Dense-AI/scientific-agent-skills/blob/main/skills/scientific-writing/SKILL.md) 与 [Scientific Visualization](https://github.com/K-Dense-AI/scientific-agent-skills/blob/main/skills/scientific-visualization/SKILL.md)。摘要交代范围与主要计数，正文分开方法、观察、可能解释和建议。图题给出统计口径，表注说明缺值，理论来源取自项目核验过的文献表。设计资料只用于实现界面和版式。

| 视觉参考 | 报告中的做法 | 如何复核 |
| --- | --- | --- |
| 参考图 1 的多面板布局 | 相邻面板共用图号，分别用 A、B 标注。正文采用双栏，表格通栏。 | 标注坐标与单位，按编号回查图注。 |
| 参考图 2 的旭日图与分层色带 | 旭日图内圈区分两人，外圈划分每个人的正向、负向、混合和未标记文字。月份比较改用同一刻度的条形图。 | 分类条数合计等于有效文字数。无记录月份留空，跨月合并先求和再求比例。 |
| 参考图 3 的环形热图 | 七圈分别代表周一到周日，24 个扇区代表北京时间各小时。 | 由每条消息的星期和小时联合计数。矩阵与日期、时段总量不符时不绘制该分布。 |

图形由项目根据输入数据绘制。导出的 HTML 内嵌样式与脚本，打开时无需下载字体或图表库。屏幕可用方向键查看日历。A4 打印将日历转换为平面，避免柱体遮挡。短版的双方画像并排放置，窄屏改为依次阅读。较长的模型文字允许跨栏分页。

[查看合成报告源码](../examples/sample-report.html) · [手机宽度预览](images/report-mobile.png) · [验证步骤](validation.md)

## 方法插图与统计图分别处理

方法图参考 PaperBanana 作者仓库的[流程图风格指南](https://github.com/dwzhu-pku/PaperBanana/blob/a167e5bbca68b48d3d4778917e49b676d86b04ef/style_guides/neurips2025_diagram_style_guide.md)和[统计图指南](https://github.com/dwzhu-pku/PaperBanana/blob/a167e5bbca68b48d3d4778917e49b676d86b04ef/style_guides/neurips2025_plot_style_guide.md)。以浅色分区、实线箭头和短标签表达步骤，窄屏改用有序列表。第三步区分本地处理、AI 解读、失败回退。默认方法图由项目在本机生成。统计图保留原始汇总和明细，不交由图像模型绘制。

可选重绘遵循[官方 Skill 输入格式](https://github.com/dwzhu-pku/PaperBanana/blob/a167e5bbca68b48d3d4778917e49b676d86b04ef/skill/SKILL.md)。应用只生成纯文本、图意和命令，用户独立启动外部工具。制图说明只取自三套固定流程，不拼接用户输入、模型描述、统计量或文件路径。默认请求一张候选图，最多一轮审校，一张图仍可能需要多次模型调用。

导入只接收横向静态 PNG，最大 8 MiB，宽高各不超过 8,192 像素，总像素至多 1,600 万，宽高比在 1.2 至 4.5 之间。导入时丢弃附带元数据并重绘，宽度上限为 3,600 像素。像素中仍可能含有个人信息或错误标注，请在确认与分享前检查。另存的 HTML 包含报告正文与插图，不能作为制图说明发送。
