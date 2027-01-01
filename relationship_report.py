"""Offline two-column Chinese reports with native SVG figures.

Public artifacts contain aggregate results only. Original excerpts, request
previews and API credentials remain outside HTML and report-data.json.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import math
from pathlib import Path
from typing import Any
from analysis_input import archive_limitations, limited_history
from relationship_roles import RELATIONSHIPS as RELATIONSHIP_LABELS, ROLE_PROFILES, selected_self_role
from report_figures import circadian_chart, sentiment_chart
from report_excerpt import excerpt_figure
from report_method import method_dialog, method_figure
from report_monthly import monthly_figure
from report_public import public_report


DEMO_NOTICE = "本报告使用程序生成的示例对话，仅用于演示。"
COLORS = ["#315878", "#318985", "#e99c61", "#786699", "#b76172", "#7da4bd", "#87949c"]
TYPE_LABELS = {"text": "文字", "audio": "语音", "image": "图片", "video": "视频", "sticker": "表情", "file": "文件", "other": "其他"}
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _e(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _n(value: Any) -> int:
    try:
        return max(0, int(value))
    except (ValueError, TypeError, OverflowError):
        return 0


def _number(value: Any) -> str:
    return f"{_n(value):,}"


def _date(value: Any) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        return None


def _duration(value: Any, *, minute_precision: bool = False) -> str:
    if value is None:
        return "—"
    try:
        seconds = max(0, float(value))
    except (ValueError, TypeError):
        return "—"
    if not math.isfinite(seconds):
        return "—"
    if minute_precision:
        return "同一分钟" if seconds == 0 else f"约 {seconds / 60:g} 分钟"
    if seconds < 60:
        # The median of two whole-second gaps can fall between seconds.
        return f"{seconds:g} 秒"
    if seconds < 3600:
        return f"{seconds / 60:.1f} 分钟"
    return f"{seconds / 3600:.1f} 小时"


def _paragraphs(value: Any) -> str:
    if isinstance(value, list):
        return "".join(f"<p>{_e(item)}</p>" for item in value if item)
    return "".join(f"<p>{_e(line)}</p>" for line in str(value or "").split("\n") if line.strip())


def _list(items: Any) -> str:
    if not isinstance(items, list) or not items:
        return "<p class=muted>暂无可确认内容。</p>"
    return "<ul>" + "".join(f"<li>{_e(item)}</li>" for item in items) + "</ul>"


def _svg_open(width: int, height: int, label: str, extra: str = "") -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{_e(label)}" {extra}><title>{_e(label)}</title>'


def _empty_chart(text: str) -> str:
    return f'<div class="empty-chart">{_e(text)}</div>'


def _bar_chart(values: Any, labels: list[str], title: str) -> str:
    counts = [_n(value) for value in (values if isinstance(values, list) else [])]
    counts = (counts + [0] * len(labels))[:len(labels)]
    if not any(counts):
        return _empty_chart("没有可用于此图的有效时间记录。")
    width, height, left, right, top, bottom = 420, 230, 40, 410, 24, 184
    # Round up to a multiple of four so each tick denotes a distinct integer,
    # even when the busiest hour contains only one or two messages.
    maximum = 4 * math.ceil(max(counts) / 4)
    left = max(left, 12 + 8 * len(str(maximum)))
    step = (right - left) / len(labels)
    parts = [_svg_open(width, height, title)]
    for i in range(5):
        y = bottom - i / 4 * (bottom - top)
        parts.append(f'<line class="grid-line" x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}"/><text class="axis-label" x="{left-10}" y="{y+4:.1f}" text-anchor="end">{round(maximum*i/4)}</text>')
    for index, (label, count) in enumerate(zip(labels, counts)):
        x = left + index * step + step * .18
        h = count / maximum * (bottom - top)
        parts.append(f'<rect x="{x:.1f}" y="{bottom-h:.1f}" width="{step*.64:.1f}" height="{h:.1f}" fill="#346789" tabindex="0" aria-label="{_e(label)}：{count} 条消息"><title>{_e(label)}：{count} 条消息</title></rect>')
        if len(labels) <= 8 or index % 3 == 0:
            parts.append(f'<text class="axis-label" x="{left+(index+.5)*step:.1f}" y="{bottom+24}" text-anchor="middle">{_e(label)}</text>')
    parts.append(f'<text class="axis-label" x="{left}" y="12">消息条数</text><text class="axis-label" x="{right}" y="226" text-anchor="end">小时（UTC+08:00）</text></svg>')
    parts.append('<details class="no-print"><summary>逐小时条数</summary><ul class="hour-values">')
    parts.extend(f'<li>{_e(label)} 时　{_number(count)} 条</li>' for label, count in zip(labels, counts))
    parts.append('</ul></details>')
    return "".join(parts)


def _donut(counts: dict, labels: dict, title: str) -> str:
    rows = [(str(key), _n(value)) for key, value in counts.items() if _n(value)]
    total = sum(count for _, count in rows)
    if not total:
        return _empty_chart("没有可用于此图的消息记录。")
    parts = ['<div class="media-chart">', _svg_open(260, 230, title)]
    radius, cx, cy = 66, 130, 115
    circumference = 2 * math.pi * radius
    offset = 0.0
    for index, (key, count) in enumerate(rows):
        length = count / total * circumference
        parts.append(f'<circle cx="{cx}" cy="{cy}" r="{radius}" fill="none" stroke="{COLORS[index%len(COLORS)]}" stroke-width="25" stroke-dasharray="{length:.3f} {circumference-length:.3f}" stroke-dashoffset="{-offset:.3f}" transform="rotate(-90 {cx} {cy})"><title>{_e(labels.get(key,key))}：{count} 条消息</title></circle>')
        offset += length
    parts.append(f'<text x="{cx}" y="{cy}" text-anchor="middle" class="donut-number">{_number(total)}</text><text x="{cx}" y="{cy+23}" text-anchor="middle" class="axis-label">条消息</text></svg>')
    parts.append('<ul class="chart-legend">')
    for index, (key, count) in enumerate(rows):
        parts.append(f'<li><i style="background:{COLORS[index%len(COLORS)]}"></i><span>{_e(labels.get(key,key))}</span><strong>{_number(count)}</strong></li>')
    parts.append("</ul></div>")
    return "".join(parts)


def _calendar_data(stats: dict) -> tuple[dict[dt.date, int], dt.date | None, dt.date | None]:
    daily = {}
    for item in stats.get("dailyCounts", []):
        if isinstance(item, dict) and (date := _date(item.get("date"))):
            daily[date] = _n(item.get("count"))
    date_range = stats.get("dateRange") or {}
    start = _date(date_range.get("start")) or (min(daily) if daily else None)
    end = _date(date_range.get("end")) or (max(daily) if daily else None)
    if start and end and start > end:
        return daily, None, None
    return daily, start, end


def _heat_level(count: int, maximum: int) -> int:
    if not count:
        return 0
    return min(4, max(1, math.ceil(count / max(1, maximum) * 4)))


def _year_calendar(year: int, daily: dict, start: dt.date, end: dt.date, maximum: int, three_d: bool = False) -> str:
    first = dt.date(year, 1, 1)
    last = dt.date(year, 12, 31)
    aligned = first - dt.timedelta(days=first.weekday())
    total_weeks = ((last - aligned).days // 7) + 1
    step = 13
    width = 62 + total_weeks * step + (45 if three_d else 0)
    height = 132 if three_d else 125
    parts = [_svg_open(width, height, f"{year} 年{'立体' if three_d else '日历'}消息热力图；无记录不代表没有联系", 'class="calendar-svg"')]
    for month in range(1, 13):
        date = dt.date(year, month, 1)
        week = (date - aligned).days // 7
        x = 49 + week * step
        parts.append(f'<text class="axis-label" x="{x}" y="15">{month}月</text>')
    for weekday in range(7):
        y = (52 + weekday * 10) if three_d else (37 + weekday * step)
        parts.append(f'<text class="axis-label" x="4" y="{y}">{WEEKDAYS[weekday]}</text>')
    for week in range(total_weeks):
        for weekday in range(7):
            offset = week * 7 + weekday
            if offset > (last - aligned).days:
                break
            date = aligned + dt.timedelta(days=offset)
            if date.year != year:
                continue
            valid = start <= date <= end
            count = daily.get(date, 0) if valid else 0
            level = _heat_level(count, maximum)
            label = f"{date.isoformat()}：{count} 条消息" if count else f"{date.isoformat()}：无记录（不代表没有联系）"
            if not valid:
                label = f"{date.isoformat()}：不在本次记录日期范围内"
            attributes = f'aria-label="{_e(label)}"'
            if valid and three_d:
                tab_index = 0 if date == max(first, start) else -1
                attributes += f' tabindex="{tab_index}" data-day=""'
            css = f"heat-{level}" if valid else "heat-outside"
            if not three_d:
                x, y = 49 + week * step, 28 + weekday * step
                parts.append(f'<rect x="{x}" y="{y}" width="10" height="10" rx="2" class="{css}" {attributes}><title>{_e(label)}</title></rect>')
            else:
                x, y = 49 + week * step + weekday * 4, 48 + weekday * 10
                h = (2 + 24 * math.sqrt(count / maximum)) if count and valid else 1
                parts.append(f'<g class="bar3d {css}" {attributes}><title>{_e(label)}</title><polygon class="face-left" points="{x},{y-h:.1f} {x+5},{y-h+3:.1f} {x+5},{y+3} {x},{y}"/><polygon class="face-right" points="{x+5},{y-h+3:.1f} {x+10},{y-h:.1f} {x+10},{y} {x+5},{y+3}"/><polygon class="face-top" points="{x},{y-h:.1f} {x+5},{y-h-3:.1f} {x+10},{y-h:.1f} {x+5},{y-h+3:.1f}"/></g>')
    parts.append("</svg>")
    return "".join(parts)


def _heatmaps(stats: dict) -> str:
    daily, start, end = _calendar_data(stats)
    if not start or not end:
        return _empty_chart("消息缺少有效日期，无法绘制日历热力图。")
    maximum = max((count for day, count in daily.items() if start <= day <= end), default=0)
    chunks = []
    # A corrupt timestamp can otherwise allocate thousands of complete SVGs.
    years = range(start.year, end.year + 1)
    if len(years) > 20:
        populated = sorted({day.year for day in daily if start <= day <= end})
        if not populated or len(populated) > 20:
            return _empty_chart("日期跨度过大，请先检查时间或缩小日期范围。")
        years = populated
        chunks.append('<p class="table-note">记录跨度超过 20 年，仅绘出有记录的年份。</p>')
    for year in years:
        year_start, year_end = max(start, dt.date(year, 1, 1)), min(end, dt.date(year, 12, 31))
        year_count = sum(n for day, n in daily.items() if year_start <= day <= year_end)
        chunks.append(f'<div class="calendar-year"><div class="calendar-heading"><strong>{year}</strong><span>{_number(year_count)} 条消息</span></div><div class="calendar-scroll calendar-3d" role="group" aria-label="{year} 年每日条数，方向键选择日期">{_year_calendar(year,daily,start,end,maximum,True)}</div><output class="calendar-readout no-print" aria-live="polite">选择日期可查看当天的条数</output><div class="calendar-scroll calendar-2d print-only" aria-hidden="true">{_year_calendar(year,daily,start,end,maximum)}</div></div>')
    chunks.append('<div class="heat-legend"><span>无记录</span>' + "".join(f'<i class="heat-{level}"></i>' for level in range(5)) + f'<span>较多 · 本次最高 {_number(maximum)} 条 / 日</span></div>')
    return "".join(chunks)


def _coverage_description(data: dict, stats: dict, ai_success: bool, failed: bool) -> str:
    coverage = data.get("coverage") or {}
    quality = data.get("quality") or {}
    visible = quality.get("historyCompleteness") == "visible_messages_only"
    eligible = _n(coverage.get("validTextMessageCount", stats.get("textMessageCount")))
    if not coverage:
        return f"有效文字消息共 {_number(eligible)} 条。" + ("AI 已完成文本解释；本次输入覆盖信息未提供。" if ai_success else "当前报告未调用 AI。" if not failed else "AI 分析未完成，采用本地描述性统计。")
    batches = _n(coverage.get("batchCount"))
    completed = _n(coverage.get("completedBatchCount"))
    analyzed = _n(coverage.get("analyzedTextMessageCount"))
    sent = _n(coverage.get("sentMessageCount"))
    omitted = _n(coverage.get("omittedTextMessages"))
    full = (coverage.get("mode") == "full" and not omitted and sent == eligible
            and analyzed == eligible and completed == batches)
    if ai_success:
        lead = f"全部 {_number(eligible)} 条有效文字由 {_number(batches)} 个批次分析" if full else f"本次选取 {_number(sent)} / {_number(eligible)} 条有效文字进行分析"
        prefix = "可见选段内" if visible else "档案内" if limited_history(quality) else ""
        return prefix + lead + f"，已完成 {_number(completed)} 批。" + (f"另有 {_number(omitted)} 条文字未参与 AI 分析。" if omitted else "")
    if failed:
        return f"AI 分析未完成。本次计划覆盖 {_number(eligible)} 条有效文字、{_number(batches)} 个批次，已完成 {_number(completed)} 批、{_number(analyzed)} 条文字。本报告采用本地统计结果。"
    scope = "可见选段中时间有效的消息" if visible else "档案内符合所选日期且时间有效的消息"
    return f"有效文字消息共 {_number(eligible)} 条。当前报告未调用 AI。本地行为统计覆盖{scope}。"


def _excerpt_range(values: dict, precision: str, day: str) -> str:
    """Use existing, verified endpoints, at most as precise as the capture."""
    try:
        start, end = (dt.datetime.fromisoformat(values[key]) for key in ("start", "end"))
        offset = dt.timedelta(hours=8)
        if start > end or any(t.utcoffset() != offset or t.date().isoformat() != day for t in (start, end)):
            return day
    except (ValueError, KeyError, TypeError, OverflowError):
        return day
    pattern = "%H:%M:%S" if precision == "秒" else "%H:%M"
    first, last = start.strftime(pattern), end.strftime(pattern)
    times = first if first == last else f"{first} 至 {last}"
    return f"{day}　{times}（UTC+08:00）"


def _peak_description(stats: dict) -> str:
    hours = stats.get("hourCounts") or []
    if len(hours) != 24 or not any(hours):
        return ""
    maximum = max(_n(value) for value in hours)
    indices = [hour for hour, value in enumerate(hours) if _n(value) == maximum]
    if len(indices) == 1 and maximum == _n(stats.get("messageCount")):
        return f"所有记录均落在 {indices[0]:02d} 时这一小时段。"
    if len(indices) > 3:
        return f"有 {len(indices)} 个小时段并列最多，各有 {_number(maximum)} 条记录。"
    times = "、".join(f"{index:02d} 时" for index in indices)
    return f"按小时汇总，{times}的记录最多" + ("，各" if len(indices) > 1 else "，共") + f"有 {_number(maximum)} 条。"


def _sentiment_description(sentiment: dict, stats: dict) -> str:
    total = _n(sentiment.get("total"))
    counts = sentiment.get("counts") or {}
    labels = {"positive": "正向", "negative": "负向", "mixed": "混合", "unmarked": "未标记"}
    if not total or total != _n(stats.get("textMessageCount")) or total != sum(_n(counts.get(k)) for k in labels):
        return '<p class="method-detail">有效文字与情感分类汇总不完整，暂不解释情感分布。</p>'
    rows = "、".join(f"{label} {_number(counts.get(k))} 条" for k, label in labels.items())
    method = _e(sentiment.get("method") or "").rstrip("。")
    return (f'<p>本地规则在 {_number(total)} 条有效文字中标出{rows}。'
            '每条只归一类，未标记表示线索不足，不能据此判断情绪中性。</p>'
            + (f'<p class="method-detail">{method}。</p>' if method else ""))


def _figures(stats: dict, sentiment: dict, people: list, *, visible: bool = False) -> str:
    """Legacy reports have three individual figures. New ones add paired panels."""
    # A one-day window has just one populated cell on a year calendar.
    # Reuse verified counts without publishing additional message times.
    excerpt = excerpt_figure(stats, people) if visible else ""
    if excerpt and _n(sentiment.get("total")) == _n(stats.get("textMessageCount")):
        return "".join([
            '<div class="wide figure-row excerpt-pair">', excerpt,
            '<figure class="figure" id="figure-2">', sentiment_chart(sentiment, people),
            '<figcaption class="figcaption"><strong>图 2　双方文字中的情感线索。</strong>'
            '内圈分发送者，外圈分规则类别。扇区弧长表示有效文字条数，不能推断真实感受。</figcaption>',
            '</figure></div>',
        ])
    parts = [
        '<figure class="figure wide calendars" id="figure-1">', _heatmaps(stats),
        '<figcaption class="figcaption"><strong>图 1　每日消息量。</strong>一格代表一天，颜色越深表示条数越多。'
        '屏幕柱高按平方根缩放，打印采用平面图。日期范围外留白。</figcaption></figure>',
    ]
    hours = _bar_chart(stats.get("hourCounts"), [f"{hour:02d}" for hour in range(24)], "各小时消息条数")
    media = _donut(stats.get("typeCounts") or {}, TYPE_LABELS, "各主要媒介消息条数")
    if not sentiment and not stats.get("weekdayHourCounts"):
        parts.extend([
            '<div class="figure-row wide"><figure class="figure" id="figure-2">', hours,
            '<figcaption class="figcaption"><strong>图 2　日内时段分布。</strong>按 UTC+08:00 统计各小时消息量。</figcaption></figure>',
            '<figure class="figure" id="figure-3">', media,
            '<figcaption class="figcaption"><strong>图 3　消息媒介构成。</strong>每条消息计入一个主要媒介类别。</figcaption></figure></div>',
        ])
    else:
        parts.extend([
            '<figure class="figure wide" id="figure-2"><div class="figure-row">',
            '<div><h3>A　日内时段分布</h3>', hours, '</div>',
            '<div><h3>B　主要消息媒介</h3>', media, '</div></div>',
            '<figcaption class="figcaption"><strong>图 2　消息时段与媒介构成。</strong>'
            'A 按 UTC+08:00 统计各小时的消息条数。B 中每条消息只计入一个主要媒介类别。</figcaption></figure>',
            '<figure class="figure wide" id="figure-3"><div class="figure-row">',
            '<div><h3>A　星期与小时的交叉分布</h3>', circadian_chart(stats), '</div>',
            '<div><h3>B　双方文字中的情感线索</h3>',
            (sentiment_chart(sentiment, people)
             if _n(sentiment.get("total")) == _n(stats.get("textMessageCount"))
             else _empty_chart("情感汇总与有效文字数不符，无法绘制。")),
            '</div></div><figcaption class="figcaption"><strong>图 3　互动节奏与情感线索。</strong>'
            'A 统计所有有效消息，由内向外为周一至周日，外柱表示各小时总量。'
            'B 只统计有效文字，内圈分发送者，外圈分规则类别。扇区弧长表示条数，不能推断真实感受。</figcaption></figure>',
        ])
    return "".join(parts)


def render_report(data: dict) -> str:
    """Render verified aggregate results in a two-column Chinese paper layout."""
    return _render(public_report(data))


def _cited_theory(theory: dict, references: list[dict]) -> str:
    # Some lenses use theories without a source in the curated registry. Never
    # attach another theory's paper, even if it is the only available link.
    citations = "".join(
        f'<a href="#ref-{index}">[{index}]</a>'
        for index, item in enumerate(references, 1) if item["theoryId"] == theory["id"]
    )
    return _e(theory["name"]) + (f"<sup>{citations}</sup>" if citations else "")


def _render(data: dict) -> str:
    stats = data.get("stats") or {}
    people = [person for person in data.get("participants", []) if isinstance(person, dict)]
    aliases = {str(person.get("id")): str(person.get("name") or ("我" if person.get("isSelf") else "对方")) for person in people}
    role_id = data.get("relationship")
    relation = RELATIONSHIP_LABELS.get(role_id) or str(data.get("relationshipLabel") or "关系")
    status = data.get("aiStatus") or {}
    ai_success = status.get("state") == "succeeded" and data.get("mode") == "ai"
    failed = status.get("state") == "failed"
    route = "fallback" if failed else "ai" if ai_success else "local"
    quality = data.get("quality") or {}
    date_range = stats.get("dateRange") or {}
    start, end = _date(date_range.get("start")), _date(date_range.get("end"))
    range_label = f"{start.isoformat()} 至 {end.isoformat()}" if start and end else "日期资料不足"
    names = "、".join(aliases.values()) or "我、对方"
    generated = str(data.get("generatedAt") or "")[:19].replace("T", " ")
    coverage_description = _coverage_description(data, stats, ai_success, failed)
    visible = quality.get("historyCompleteness") == "visible_messages_only"
    limited = limited_history(quality)
    precision = "秒" if quality.get("timestampPrecision") == "second" else "分钟"
    if start and start == end:
        range_label = start.isoformat()
        if limited:
            range_label = _excerpt_range(date_range, precision, range_label)
    framework = data.get("frameworkProfile") or {}
    dimension_names = {item["id"]: item["name"] for item in framework.get("dimensionDefinitions", [])}
    theory_names = {item["id"]: item["name"] for item in ([framework["primaryTheory"]] + framework.get("auxiliaryTheories", []))} if framework.get("primaryTheory") else {}
    threshold = _n((stats.get("sessions") or {}).get("thresholdMinutes")) or 30
    sender_counts = stats.get("senderCounts") or {}
    sessions = stats.get("sessions") or {}
    sentiment = data.get("sentiment") or {}
    references = framework.get("references", [])
    style = (Path(__file__).parent / "web" / "report.css").read_text(encoding="utf-8")
    parts = [
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        '<meta name="referrer" content="no-referrer">',
        f'<title>双人聊天记录的关系互动分析 · {_e(relation)}视角</title>',
        '<style>', style, '</style></head><body>',
        '<nav class="toolbar no-print" aria-label="报告导航"><a href="#paper">离线报告</a>',
        '<div class="chapters"><a href="#methods">方法</a><a href="#behavior">统计图表</a>',
        '<a href="#findings">互动模式</a><a href="#portraits">双方表达</a>',
        '<a href="#suggestions">沟通建议</a></div>',
        '<button type="button" id="print-report">打印 / 保存 PDF</button></nav>',
        '<article class="paper" id="paper">',
        '<header class="paper-header">',
        f'<p class="kicker"><span>双人会话研究　/　{_e(relation)}视角</span><span>{_e(range_label)}</span></p>',
        '<h1>双人聊天记录的关系互动分析</h1>',
        f'<p class="metadata">观察对象　{_e(names)}<span>生成于 {_e(generated)}</span></p>',
        '</header>',
        '<section class="abstract" id="abstract"><h2>摘　要</h2>',
        *([f'<p><strong>样本范围</strong>　Mac 客户端可见选段，仅含时间有效的消息，精确到{precision}。</p>'] if visible else []),
        _paragraphs(data.get("summary") or "本文根据双人聊天记录，统计消息的时间分布、媒介构成和双方发起与回应的情况。"),
    ]
    if failed:
        parts.append('<p class="analysis-state failed"><strong>AI 分析未完成。</strong>下文仅呈现本地统计与规则观察。</p>')
    elif ai_success:
        model = f"（{_e(status.get('model'))}）" if status.get("model") else ""
        parts.append(f'<p class="analysis-state">本地统计与 AI 文本分析{model}。消息来源已校验，解释仍需结合语境核实。</p>')
    else:
        parts.append('<p class="analysis-state">本地分析依据档案中可观察的文字和互动行为。</p>')
    keywords = "、文字情感线索" if sentiment else ""
    parts.append(f'<p class="keywords"><strong>关键词：</strong>{_e(relation)}、聊天互动、时间分布{keywords}、交流形象</p></section>')
    parts.append(method_figure(route))
    parts.append('<div class="paper-body"><section class="section" id="methods"><h2>1　数据与分析方法</h2>')
    focus = "，关注" + ROLE_PROFILES[role_id]["hint"] if role_id in ROLE_PROFILES else ""
    parts.append(f'<p>本次从{_e(relation)}视角出发{_e(focus)}。共纳入 {_number(stats.get("messageCount"))} 条有效消息，'
                 f'分布在 {_number(stats.get("activeDays"))} 天。双方以别名表示。时间统一为 UTC+08:00，'
                 f'相邻消息间隔超过 {threshold} 分钟时划分新会话。</p>')
    if data.get("selfRole"):
        direction = selected_self_role(role_id, data["selfRole"])
        parts.append(f'<p>用户指定本人为{_e(direction.label)}，对方为{_e(direction.other_label)}。'
                     f'该选择只用于组织问题和建议，不改变统计结果。{_e(direction.question)}</p>')
    parts.append(f'<p>{_e(coverage_description)}已有语音转写按文字处理，附件内容不参与分析。</p>')
    if framework:
        primary = _cited_theory(framework["primaryTheory"], references)
        auxiliary = "、".join(_cited_theory(item, references) for item in framework["auxiliaryTheories"])
        priorities = "、".join(dimension_names[key] for key in framework["priorityDimensions"][:4])
        applied = "AI 文本解释以" if ai_success else "配置的 AI 观察框架以"
        basis = f"{applied}{primary}为主，辅以{auxiliary}"
        parts.append(f'<p>{basis}，关注{_e(priorities)}。理论用于组织观察，不作心理诊断或关系评分。</p>')
    excluded = []
    for field, label in [("systemMessages", "系统消息"), ("invalidTimes", "时间无效的消息"),
                         ("unresolvedSenders", "身份不明的消息"), ("rangeExcluded", "范围外的消息")]:
        if _n(quality.get(field)):
            excluded.append(f"{_number(quality[field])} 条{label}")
    if excluded:
        parts.append('<p class="method-detail">已排除' + _e("、".join(excluded)) + '。</p>')
    for note in archive_limitations(quality):
        parts.append(f'<p class="method-detail">{_e(note)}</p>')
    if quality.get("identityFromNames") and not quality.get("identitySource"):
        parts.append('<p class="method-detail">部分身份依据显示名识别，改名或重名可能影响归属。</p>')
    if data.get("analysisRequirements"):
        parts.append('<p class="method-detail"><strong>本次补充分析要求</strong>　' + _e(data["analysisRequirements"]) + '</p>')
    parts.append('</section><section class="section" id="behavior"><h2>2　互动行为统计</h2>')
    parts.append(f'<p>档案共划分为 {_number(sessions.get("count"))} 个会话段。{_peak_description(stats)}'
                 '消息时间分布只反映所选记录，无记录不代表无联系。</p>')
    if sentiment:
        parts.append(_sentiment_description(sentiment, stats))
    parts.append('</section></div>')
    compact = limited and bool(start) and start == end and stats.get("activeDays") == 1
    figures = _figures(stats, sentiment, people, visible=compact)
    if not compact:
        parts.append(figures)
    table_title = '双人选段中的相邻发言' if limited else '双方发起与回应行为统计'
    first, changes = ('段首条数', '换人次数') if limited else ('会话开启数', '回复样本数')
    parts.append('<figure class="table-block wide" id="table-1">'
                 f'<figcaption class="figcaption" id="table-title"><strong>表 1　{table_title}</strong></figcaption>'
                 '<div class="table-scroll" role="region" tabindex="0" aria-labelledby="table-title">'
                 '<table><thead><tr><th scope="col">人物</th><th scope="col">消息条数</th>'
                 f'<th scope="col">{first}</th><th scope="col">{changes}</th>'
                 '<th scope="col">间隔中位数</th><th scope="col">第 90 百分位</th></tr></thead><tbody>')
    minute_precision = quality.get("timestampPrecision") == "minute"
    for participant_id, name in aliases.items():
        response = (stats.get("responseDelays") or {}).get(participant_id) or {}
        initiated = (sessions.get("initiations") or {}).get(participant_id)
        parts.append(f'<tr><th scope="row">{_e(name)}</th><td>{_number(sender_counts.get(participant_id))}</td>'
                     f'<td>{_number(initiated)}</td><td>{_number(response.get("count"))}</td>'
                     f'<td>{_e(_duration(response.get("medianSeconds"), minute_precision=minute_precision))}</td>'
                     f'<td>{_e(_duration(response.get("p90Seconds"), minute_precision=minute_precision))}</td></tr>')
    note = ('段首为选段中每个会话段的第一条消息。换人次数和间隔按段内相邻消息的后一位发送者统计。'
            '间隔受记录范围和时间精度影响，不能据此认定回复关系或实际用时。' if limited else
            '会话开启者为该段首条消息的发送者。回复间隔取同一段内发送者切换时的相邻消息时间差，按回复方归类。')
    parts.append(f'</tbody></table></div><p class="table-note">注　{note}“—”表示无样本。</p></figure>')
    if compact:
        # Keep the short counts table with the methods and both plots together.
        parts.append(figures)
    parts.append('<div class="paper-body"><section class="section" id="findings"><h2>3　关系互动模式</h2>')
    findings = [item for item in data.get("findings", []) if isinstance(item, dict)]
    if not findings:
        parts.append('<p>当前未生成关系互动解释，可依据第 2 节的行为统计进行回顾。</p>')
    for index, finding in enumerate(findings, 1):
        parts.append(f'<article class="finding"><h3>3.{index}　{_e(finding.get("title") or "互动观察")}</h3>')
        if (finding.get("dimensionId") in dimension_names and finding.get("theoryId") in theory_names
                and finding.get("supportLevel") in ("tentative", "contextual")):
            support = "暂时解释" if finding.get("supportLevel") == "tentative" else "多片段支持的解释"
            parts.append('<p class="method-detail">' + _e(dimension_names[finding["dimensionId"]] + " · " + theory_names[finding["theoryId"]] + " · " + support) + '</p>')
        if finding.get("observation"):
            parts.append('<p><strong>观察</strong>　' + _e(finding.get("observation")) + '</p>')
        if finding.get("interpretation"):
            parts.append('<p><strong>' + ('文本解释' if ai_success else '回顾提示') + '</strong>　' + _e(finding.get("interpretation")) + '</p>')
        alternatives = finding.get("alternatives")
        if isinstance(alternatives, list) and alternatives:
            parts.append('<p class="alternative"><strong>其他解释</strong>　' + _e(" ".join(str(item) for item in alternatives)) + '</p>')
        parts.append('</article>')
    parts.append('</section></div>')
    # Keep the two short local profiles side by side. Model responses may be
    # several paragraphs long, so allow them to flow across columns and pages.
    layout = "paper-body" if ai_success else "portrait-pair"
    parts.append(f'<section class="section" id="portraits"><h2>4　双方交流形象</h2><div class="{layout}">')
    portraits = {str(item.get("participantId")): item for item in data.get("portraits", []) if isinstance(item, dict)}
    for index, (participant_id, name) in enumerate(aliases.items(), 1):
        portrait = portraits.get(participant_id)
        parts.append(f'<article class="portrait"><h3>4.{index}　{_e(name)}</h3>')
        if ai_success and portrait:
            parts.append(_paragraphs(portrait.get("description")))
            if portrait.get("strengths"):
                parts.append('<p class="sub-label">表达特点</p>' + _list(portrait.get("strengths")))
            if portrait.get("communicationNeeds"):
                parts.append('<p class="sub-label">沟通需要</p>' + _list(portrait.get("communicationNeeds")))
        else:
            parts.append('<p class="descriptor-label">可观察的表达习惯 · 本地统计</p>')
            parts.append(_paragraphs(portrait.get("description")) if portrait and portrait.get("description") else f'<p>本次记录中发送了 {_number(sender_counts.get(participant_id))} 条消息。</p>')
        parts.append('</article>')
    parts.append('</div></section>')
    if sentiment and _n(sentiment.get("total")) == _n(stats.get("textMessageCount")):
        parts.append(monthly_figure(sentiment))
        rules = sentiment.get("ruleCounts") or {}
        if rules:
            examples = [("negation", "否定"), ("contrast", "转折"), ("intensified", "程度加强"),
                        ("softened", "语气缓和"), ("emoji", "表情"), ("uncertain", "语境存疑")]
            signals = "、".join(f'{label} {_number(rules[key])} 条' for key, label in examples if _n(rules.get(key)))
            if signals:
                parts.append('<section class="section wide rule-note"><h2>判读说明</h2>'
                             f'<p>本地规则记录到{signals}。一条文字可能触发多项规则，以上条数不可相加。'
                             '例如，“不太开心”含缓和与否定，“别难过”可能是在安慰他人。'
                             '反讽、转述和语音转写误差都可能改变含义。</p></section>')
    parts.append('<section class="section wide" id="suggestions"><h2>5　沟通建议</h2>')
    suggestions = data.get("suggestions") or ["选取双方愿意讨论的互动情境，询问对方当时的感受，再说明自己的理解。", "对互动解释出现分歧时，结合双方说明调整理解与后续沟通方式。"]
    parts.append('<ol>' + ''.join(f'<li>{_e(item)}</li>' for item in suggestions) + '</ol></section>')
    if references:
        parts.append('<section class="references wide" id="references"><h2>框架参考文献</h2><ol>')
        for index, item in enumerate(references, 1):
            parts.append(f'<li id="ref-{index}"><span>[{index}]</span> <a href="{_e(item["url"])}" target="_blank" '
                         f'rel="noopener noreferrer">{_e(item["title"])}</a></li>')
        parts.append('</ol></section>')
    parts.append('<footer class="footer"><span>ChatArchiveTool　·　双人会话分析报告</span>'
                 '<a class="no-print" href="#paper">返回页首 ↑</a></footer></article>')
    parts.append(method_dialog(route))
    web = Path(__file__).parent / "web"
    script = "\n".join((web / name).read_text(encoding="utf-8")
                       for name in ("report.js", "report_png.js", "report_method.js"))
    parts.append('<script>' + script.replace("</script", "<\\/script") + '</script></body></html>')
    return "".join(parts)


def write_report(data: dict, dest: str | Path) -> str:
    """Write self-contained HTML and aggregate report JSON; return HTML path."""
    target = Path(dest).expanduser().resolve()
    if target.suffix.lower() == ".html":
        report_path, directory = target, target.parent
    else:
        directory, report_path = target, target / "report.html"
    directory.mkdir(parents=True, exist_ok=True)
    public = public_report(data)
    report_path.write_text(_render(public), encoding="utf-8")
    (directory / "report-data.json").write_text(json.dumps(public, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(report_path)
