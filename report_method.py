"""Portable methods illustration. Neither export accepts report text or counts."""
from html import escape


# The sole variable in the exported brief is the analysis path. Restrict inputs
# to three fixed descriptions so even free-form model responses cannot leak.
_ROUTES = {
    "local": ("本地统计", "节奏与情感线索", "仅在本机统计会话节奏和文字情感线索，不调用在线模型。"),
    "ai": ("统计与解读", "核对引用来源", "保留本地统计，对经确认的脱敏文字分批解读，检查引用来源后综合。"),
    "fallback": ("回退本地", "保留规则统计", "AI 分析未完成，只保留本地行为统计和文字规则结果，不采用部分解读。"),
}
_CAPTION = "双人会话分析流程与报告生成方法"
# Single, explicitly invoked candidate. This command is displayed, never executed
# by the desktop app or report. Use only fixed strings in shell arguments.
COMMAND = (
    'python skill/run.py --content-file paperbanana-method.txt '
    f'--caption "{_CAPTION}" --task diagram --aspect-ratio 21:9 '
    '--num-candidates 1 --max-critic-rounds 1 --output method.png'
)


def _steps(mode):
    return (
        ("筛选记录", "身份与时间范围"),
        ("文字脱敏", "双方使用别名"),
        _ROUTES[mode][:2],
        ("生成报告", "图表与方法说明"),
    )


def paperbanana_brief(mode):
    """UTF-8 input for the author's skill/run.py --content-file option."""
    sequence = " → ".join(f"{label}（{detail}）" for label, detail in _steps(mode))
    return (
        f"{_CAPTION}\n\n"
        "从双人会话中选择时间范围，核对发送者和时间。为双方设置别名，处理可识别信息。"
        + _ROUTES[mode][2]
        + "将汇总图表与方法说明写入报告。情感线索仅描述文字表达。\n\n"
        f"按以下顺序绘制四个步骤，保留中文标签。\n{sequence}\n\n"
        "使用横向白底画布，简洁的线条图标与圆角模块。主体用深蓝，分析环节用青绿。"
        "实线箭头从左到右连接。文字清晰，兼顾灰度打印。不要补充数字、对话、人物、"
        "评分、因果关系或图号。图题由排版软件添加。"
    )


# Original paths on a 32-unit grid. Standalone SVG uses no external fonts,
# symbols, URLs, scripts, CSS or embedded report metadata.
_ICONS = (
    'M4 6h24L19 17v8l-6 3V17Z',
    'M16 3 5 7v8c0 7 5 11 11 14 6-3 11-7 11-14V7Z M11 15l4 4 7-8',
    'M4 5v22h24 M10 21v-6 M17 21V8 M24 21V11',
    'M7 3h12l7 7v19H7Z M19 3v8h7 M12 16h9 M12 22h7',
)


def method_svg(mode):
    steps = _steps(mode)
    title = " → ".join(f"{a}（{b}）" for a, b in steps)
    parts = [
        '<svg id="method-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 94" '
        'width="1000" height="94" role="img" font-family="PingFang SC,Microsoft YaHei,Noto Sans CJK SC,sans-serif" '
        f'aria-label="{title}"><title>{title}</title>',
    ]
    for i, (label, detail) in enumerate(steps):
        x = i * 262
        ink, fill, line = (("#116b62", "#e5f4ef", "#83bbae") if i == 2
                           else ("#254d69", "#eff5f9", "#b5ccda"))
        parts.append(
            f'<g transform="translate({x} 0)">'
            f'<rect x="1" y="2" width="212" height="90" rx="10" fill="{fill}" stroke="{line}"/>'
            f'<path transform="translate(15 29) scale(1.12)" d="{_ICONS[i]}" fill="none" '
            f'stroke="{ink}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>'
            f'<text x="65" y="40" font-size="22" font-weight="650" fill="{ink}">{label}</text>'
            f'<text x="65" y="68" font-size="18" fill="#385167">{detail}</text></g>'
        )
        if i < 3:
            parts.append(f'<path transform="translate({x+222} 47)" d="M0 0h30m-7-7 7 7-7 7" '
                         'fill="none" stroke="#54748a" stroke-linejoin="round" stroke-width="2.4"/>')
    return "".join(parts) + "</svg>"


def method_figure(mode):
    mobile = "".join(f'<li><b>{label}</b><span>{detail}</span></li>' for label, detail in _steps(mode))
    return (
        '<figure id="method-figure" class="method-figure">'
        '<figcaption><strong>分析流程</strong><span id="method-origin" hidden>外部插图</span>'
        '<button class="no-print method-link" type="button" id="method-save" hidden>另存 HTML</button>'
        '<button class="no-print method-link" type="button" id="method-tools" aria-haspopup="dialog">'
        '方法图工具 · PaperBanana</button></figcaption>'
        '<div id="method-original">' + method_svg(mode) + '<ol class="method-compact">' + mobile + '</ol></div>'
        '<img id="method-custom" alt="导入的双人会话分析流程图" hidden></figure>'
    )


def method_dialog(mode):
    return (
        '<dialog class="no-print" id="method-dialog" aria-labelledby="method-title">'
        '<header><h2 id="method-title">方法图工具</h2><form method="dialog">'
        '<button class="method-link" autofocus>关闭</button></form></header>'
        '<div class="method-panel"><h3>本地矢量图</h3>'
        '<p>可用于论文或幻灯片，放大后文字和线条仍然清晰。</p>'
        '<button type="button" id="method-download">下载 SVG 原图</button></div>'
        '<div class="method-panel"><h3>用 PaperBanana 重绘</h3>'
        '<p>仅导出通用流程说明，不含聊天、身份、日期、统计结果或模型回复。'
        '本页不会自动联网。外部制图需另配模型，可能下载参考集并产生费用。</p>'
        '<details><summary>核对说明与生成命令</summary>'
        f'<pre id="method-brief">{escape(paperbanana_brief(mode))}</pre>'
        '<p>把下载的说明放在 PaperBanana 项目根目录，按'
        '<a href="https://github.com/dwzhu-pku/PaperBanana/blob/main/skill/SKILL.md" '
        'target="_blank" rel="noopener noreferrer">作者指引</a>配置环境后，在该目录运行以下命令。'
        '只生成一个候选图，最多审校一轮。</p>'
        f'<code id="method-command">{escape(COMMAND)}</code></details>'
        '<button type="button" id="method-export">下载方法说明 TXT</button>'
        '<button type="button" class="method-link" id="method-copy">复制生成命令</button>'
        '<span id="method-copy-status" role="status"></span></div>'
        '<div class="method-panel"><h3>导入已核对的插图</h3>'
        '<label for="method-import">选择横向 PNG，最大 8 MiB。请核对文字、分析方式与箭头顺序。</label>'
        '<input type="file" id="method-import" accept="image/png">'
        '<p id="method-error" role="alert"></p>'
        '<img id="method-preview" alt="待确认的方法图预览" hidden>'
        '<p>只替换方法图，统计图保持原样。可打印为 PDF 或另存 HTML。刷新后恢复原报告。</p>'
        '<button id="method-apply" type="button" disabled>确认使用此图</button>'
        '<button id="method-reset" type="button" class="method-link" hidden>恢复矢量原图</button></div>'
        '</dialog>'
    )
