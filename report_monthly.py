"""Responsive, sample-weighted composition of monthly text cues."""
from __future__ import annotations

import re

from report_figures import _SENTIMENT, _categories


def _month(index: int) -> str:
    year, month = divmod(index, 12)
    return f"{year:04d}-{month+1:02d}"


def _periods(sentiment):
    """Index calendar months, including gaps, without expanding long date ranges."""
    monthly = sentiment.get("monthly") if isinstance(sentiment, dict) else None
    if not isinstance(monthly, list):
        return []
    months = {}
    for item in monthly:
        counts = _categories(item)
        if counts is None:
            return []
        key = item.get("month")
        if not isinstance(key, str) or not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", key):
            return []
        index = int(key[:4]) * 12 + int(key[5:]) - 1
        if index < 12 or index in months:
            return []
        months[index] = counts
    if sum(any(row) for row in months.values()) < 2:
        return []
    totals = [sum(column) for column in zip(*months.values())]
    if sum(totals) != sentiment.get("total", sum(totals)):
        return []
    if "counts" in sentiment and totals != _categories(sentiment):
        return []

    start, end = min(months), max(months)
    width = (end - start + 12) // 12
    rows = [(_month(i), _month(min(i + width - 1, end)), [0] * len(_SENTIMENT))
            for i in range(start, end + 1, width)]
    for index, values in months.items():
        bucket = rows[(index - start) // width][2]
        for i, count in enumerate(values):
            bucket[i] += count
    return rows


def _bar(counts):
    total = sum(counts)
    if not total:
        return '<span style="color:#506578;text-align:center;border-bottom:1px dashed #b6c6cf">无样本</span>'
    # Keep text in HTML so it never stretches with the fluid SVG viewport.
    rects, labels, descriptions = [], [], []
    offset = 0
    for (key, (label, color)), value in zip(_SENTIMENT.items(), counts):
        pct = value * 100 / total
        desc = f"{label} {value:,} 条（{pct:.1f}%）"
        descriptions.append(desc)
        if not value:
            continue
        rects.append(f'<rect x="{offset:.7f}" y="0" width="{pct:.7f}" height="1" fill="{color}">'
                     f'<title>{desc}</title></rect>')
        if pct >= 30:
            ink = "white" if key in ("positive", "mixed") else "#152936"
            text = "100%" if value == total else ("&gt;99%" if pct > 99 else f"{pct:.0f}%")
            labels.append(f'<span style="position:absolute;top:0;left:{offset + pct / 2:.5f}%;'
                          f'transform:translateX(-50%);color:{ink};pointer-events:none;'
                          f'font:600 11px/18px Arial,sans-serif">{text}</span>')
        offset += pct
    return (f'<div role="img" aria-label="{"，".join(descriptions)}" style="position:relative">'
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 1" preserveAspectRatio="none" '
            'aria-hidden="true" style="display:block;width:100%;height:18px">'
            + "".join(rects) + "</svg>" + "".join(labels) + "</div>")


def monthly_figure(sentiment: dict) -> str:
    rows = _periods(sentiment)
    if not rows:
        return ""
    grouped = rows[0][0] != rows[0][1]
    parts = [
        '<figure class="figure wide" id="figure-4">',
        '<div style="font:13px/1.35 var(--sans,sans-serif);font-variant-numeric:tabular-nums">',
        '<div style="display:flex;justify-content:center;flex-wrap:wrap;gap:6px 16px;margin-bottom:10px">',
    ]
    for label, color in _SENTIMENT.values():
        parts.append(f'<span><i style="display:inline-block;border:5px solid {color};'
                     f'margin-right:5px"></i>{label}</span>')
    parts.append('</div><div style="display:grid;align-items:center;grid-template-columns:'
                 '5.5em minmax(0,1fr) 4.6em;gap:7px 5px">'
                 '<span>月份</span><span style="text-align:center">分类占比</span>'
                 '<span style="text-align:right">文字条数</span>')
    for first, last, counts in rows:
        period = first if first == last else f"{first}<br/>至{last}"
        parts.append(f'<span style="font-size:12px;white-space:nowrap">{period}</span>'
                     f'{_bar(counts)}<span style="text-align:right">{sum(counts):,}</span>')
    parts.append('</div><details class="no-print"><summary>查看分类条数</summary>'
                 '<div class="table-scroll" tabindex="0" role="region" aria-label="各期文字分类条数">'
                 '<table aria-label="各期文字分类条数"><thead><tr><th scope="col">月份</th>')
    parts.extend(f'<th scope="col">{label}</th>' for label, _ in _SENTIMENT.values())
    parts.append('</tr></thead><tbody>')
    for first, last, counts in rows:
        period = first if first == last else f"{first} 至 {last}"
        parts.append(f'<tr><th scope="row">{period}</th>' + "".join(f"<td>{v:,}</td>" for v in counts) + "</tr>")
    note = ("按连续自然月等宽分组，末组可能较短。先合计各类条数，再计算组内占比。"
            if grouped else "按自然月统计，未记录有效文字的月份留空。")
    parts.append('</tbody></table></div></details></div>'
                 '<figcaption class="figcaption"><strong>图 4　逐月情感表达。</strong>'
                 + note + '每根完整横条代表该期全部有效文字，右侧标出条数。样本较少时，单条消息就可能明显改变占比。'
                 '</figcaption></figure>')
    return "".join(parts)
