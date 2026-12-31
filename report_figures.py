"""Self-contained radial figures for aggregate, offline report data."""
from __future__ import annotations

import math
from html import escape


_WEEK = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
_SENTIMENT = {
    "positive": ("正向", "#257e76"),
    "negative": ("负向", "#df8458"),
    "mixed": ("混合", "#8068a1"),
    "unmarked": ("未标记", "#d2dce1"),
}
_PEOPLE = ("#234f70", "#52748d")
_HEAT = ("#e5ecf0", "#b4ded3", "#67b7ad", "#298784", "#194c68")
_INK = "#213c50"
_CX, _CY = 176, 152


def _is_count(value) -> bool:
    return type(value) is int and 0 <= value < 2**63


def _compact(value: int) -> str:
    """Keep large labels inside the rings. Tables always use exact counts."""
    if value < 1_000_000:
        return f"{value:,}"
    return f"{value:.1e}".replace("e+0", "e").replace("e+", "e")


def _point(radius: float, turn: float) -> tuple[float, float]:
    angle = math.tau * turn
    return _CX + radius * math.sin(angle), _CY - radius * math.cos(angle)


def _sector(inner, outer, start, sweep, color, label):
    """Clockwise annular sector in turns from noon, including a complete ring."""
    title = f"<title>{escape(label)}</title>"
    if sweep == 1:
        return (f'<circle cx="{_CX}" cy="{_CY}" r="{(inner+outer)/2:g}" fill="none" '
                f'stroke="{color}" stroke-width="{outer-inner:g}">{title}</circle>')

    def pos(radius, turn):
        x, y = _point(radius, turn)
        return f"{x:.3f},{y:.3f}"

    end, large = start + sweep, int(sweep > .5)
    # Leave a fine white split, without erasing narrow but non-zero sectors.
    border = min(1, sweep * inner)
    return (f'<path fill="{color}" stroke="white" stroke-width="{border:.3f}" '
            f'd="M{pos(inner, start)} L{pos(outer, start)} '
            f'A{outer:g},{outer:g} 0 {large} 1 {pos(outer, end)} L{pos(inner, end)} '
            f'A{inner:g},{inner:g} 0 {large} 0 {pos(inner, start)} Z">{title}</path>')


def _text(x, y, label, size=13, color=_INK, weight=400):
    return (f'<text x="{x:.2f}" y="{y:.2f}" fill="{color}" font-size="{size}" '
            f'font-weight="{weight}" text-anchor="middle">{escape(str(label))}</text>')


def _start(title, total, unit):
    number = _compact(total)
    return [
        '<div class="radial-figure" style="min-width:0">',
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 352 400" '
        'font-family="Arial, PingFang SC, Microsoft YaHei, sans-serif" '
        f'role="img" aria-label="{escape(title)}" style="display:block;width:100%;height:auto">',
        f'<title>{escape(title)}</title>',
        _text(_CX, _CY, number, 22 if len(number) < 6 else 16, _INK, 700),
        _text(_CX, _CY + 19, unit, 12),
        '<path d="M8 305 H344" stroke="#d6e0e4" fill="none"/>',
    ]


def _finish(parts, label, headers, rows):
    # A native disclosure exposes every value to keyboard, touch and assistive
    # technology users without hundreds of tab stops inside a dense SVG.
    parts.append('</svg><details class="no-print" style="font:13px/1.6 var(--sans,sans-serif)">'
                 f'<summary style="cursor:pointer;padding:6px 0">{label}</summary>'
                 f'<div style="overflow-x:auto" tabindex="0" role="region" aria-label="{label}">'
                 f'<table aria-label="{label}"><thead><tr>')
    parts.extend(f'<th scope="col">{escape(title)}</th>' for title in headers)
    parts.append("</tr></thead><tbody>")
    for heading, *counts in rows:
        parts.append(f'<tr><th scope="row" style="overflow-wrap:anywhere">{escape(heading)}</th>')
        parts.extend(f"<td>{value:,}</td>" for value in counts)
        parts.append("</tr>")
    parts.append("</tbody></table></div></details></div>")
    return "".join(parts)


def circadian_chart(stats: dict) -> str:
    """Use the joint distribution only. Marginal counts cannot reconstruct it."""
    matrix = stats.get("weekdayHourCounts") if isinstance(stats, dict) else None
    if not (isinstance(matrix, list) and len(matrix) == 7
            and all(isinstance(row, list) and len(row) == 24 and all(map(_is_count, row)) for row in matrix)):
        return '<div class="empty-chart">缺少完整的星期与小时交叉统计。</div>'
    hours = [sum(column) for column in zip(*matrix)]
    weekdays = [sum(row) for row in matrix]
    total = sum(hours)
    if (stats.get("hourCounts", hours) != hours or stats.get("messageCount", total) != total
            or stats.get("weekdayCounts", weekdays) != weekdays):
        return '<div class="empty-chart">星期与小时交叉统计和消息总数不一致。</div>'
    if not total:
        return '<div class="empty-chart">暂无带时间的消息记录。</div>'

    peak = max(hours)
    peak_time = hours.index(peak)
    peak_info = f"{hours.count(peak)} 个时段并列" if hours.count(peak) > 1 else f"{peak_time:02d} 时"
    peak_label = f"外柱按小时合计 · {peak_info}最高 {_compact(peak)} 条"
    parts = _start(f"星期与小时热图，UTC+08:00，共 {total:,} 条消息。{peak_label}", total, "条消息")
    maximum = max(map(max, matrix))
    steps = min(4, maximum)
    colors = [_HEAT[round(i * 4 / steps)] for i in range(steps + 1)]
    for hour, count in enumerate(hours):
        turn = hour / 24
        for day, row in enumerate(matrix):
            level = (row[hour] * steps + maximum - 1) // maximum
            radius = 42 + day * 9
            parts.append(_sector(radius, radius + 9, turn - 1/48, 1/24, colors[level],
                                 f"{_WEEK[day]} {hour:02d} 时，{row[hour]:,} 条消息"))
        if count:
            parts.append(_sector(108, 108 + 21 * count / peak, turn - .016, .032,
                                 _PEOPLE[0], f"{hour:02d} 时合计 {count:,} 条消息"))
        x, y = _point(142, turn)
        parts.append(_text(x, y + 4.5, f"{hour:02d}", 14, _INK, 700 if hour % 6 == 0 else 400))

    parts.append(_text(_CX, 325, "由内向外为周一至周日 · 每格消息数"))
    for i, color in enumerate(colors):
        x = 346 * (i + .5) / len(colors) + 3
        parts.append(f'<rect x="{x-27:g}" y="335" width="54" height="7" fill="{color}"/>')
        limit = maximum * i // steps
        label = str(i) if not i or maximum == steps else f"≤{_compact(limit)}"
        parts.append(_text(x, 360, label))
    parts.append(_text(_CX, 386, peak_label, 13 if len(peak_label) < 25 else 12))
    rows = [(f"{h:02d} 时", *counts, hours[h]) for h, counts in enumerate(zip(*matrix))]
    return _finish(parts, "查看各小时消息数（UTC+08:00）", ("时段", *_WEEK, "合计"), rows)


def _categories(item):
    counts = item.get("counts") if isinstance(item, dict) else None
    if isinstance(counts, dict):
        values = [counts.get(key) for key in _SENTIMENT]
        if _is_count(item.get("total")) and all(map(_is_count, values)) and sum(values) == item["total"]:
            return values
    return None


def sentiment_chart(sentiment: dict, people: list[dict]) -> str:
    """A sender's inner arc and its visible sub-arcs have the same denominator."""
    missing = '<div class="empty-chart">缺少完整的双方文字情感统计。</div>'
    senders = sentiment.get("bySender") if isinstance(sentiment, dict) else None
    if not (isinstance(senders, dict) and isinstance(people, list) and len(people) == 2
            and all(isinstance(p, dict) and isinstance(p.get("id"), str) for p in people)
            and len(senders) == 2 and {p["id"] for p in people} == set(senders)):
        return missing
    rows = [_categories(senders[p["id"]]) for p in people]
    totals = _categories(sentiment)
    if None in rows or totals is None:
        return missing
    if [sum(col) for col in zip(*rows)] != totals:
        return '<div class="empty-chart">双方文字分类与合计不一致。</div>'
    total = sum(totals)
    if not total:
        return '<div class="empty-chart">暂无可统计的文字消息。</div>'

    names = [p["name"] if isinstance(p.get("name"), str) and p["name"] else f"P{i+1}"
             for i, p in enumerate(people)]
    short = [name if len(name) <= 3 else name[:2] + "…" for name in names]
    if short[0] == short[1]:
        short = ["P1", "P2"]
        names = [f"{key} · {name}" for key, name in zip(short, names)]
    parts = _start(f"情感线索旭日图，共 {total:,} 条有效文字。内圈按参与者，外圈按线索类别。", total, "条有效文字")
    offset = 0
    for i, counts in enumerate(rows):
        size = sum(counts)
        if not size:
            continue
        share = size / total
        parts.append(_sector(49, 91, offset / total, share, _PEOPLE[i], f"{names[i]}，{size:,} 条有效文字"))
        if share >= .16:
            x, y = _point(70, (offset + size / 2) / total)
            parts.append(_text(x, y + 4, short[i], 12 if len(short[i]) == 3 else 14, "white", 600))
        for count, (key, (label, color)) in zip(counts, _SENTIMENT.items()):
            if count:
                parts.append(_sector(92, 137, offset / total, count / total, color,
                                     f"{names[i]}，{label} {count:,} 条"))
                if count / total >= .03 * len(label):
                    x, y = _point(114, (offset + count / 2) / total)
                    ink = "white" if key in ("positive", "mixed") else "#152936"
                    parts.append(_text(x, y + 4.5, label, 12.5, ink, 600))
                offset += count

    parts.append(_text(43, 326, "文字数"))
    for i, (label, color) in enumerate(_SENTIMENT.values()):
        x = 112 + i * 66
        parts.append(f'<rect x="{x-25}" y="316" width="10" height="10" fill="{color}"/>')
        parts.append(_text(x+6, 326, label))
    for i, (label, counts) in enumerate(zip([*short, "合计"], [*rows, totals])):
        y = 347 + i * 21
        if i < 2:
            parts.append(f'<rect x="6" y="{y-10}" width="10" height="10" fill="{_PEOPLE[i]}"/>')
        parts.append(_text(47, y, label, 13, _INK, 600))
        for j, count in enumerate(counts):
            parts.append(_text(112 + j * 66, y, _compact(count), 13, _INK, 600 if i == 2 else 400))
    table = [(name, *counts, sum(counts)) for name, counts in zip(names, rows)]
    headers = ("参与者", *(label for label, _ in _SENTIMENT.values()), "合计")
    return _finish(parts, "查看双方文字分类明细", headers, table)
