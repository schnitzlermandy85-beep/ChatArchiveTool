"""Mirrored message counts for a one-day excerpt, from public aggregates only."""
from __future__ import annotations

from html import escape

from report_figures import _is_count


_LABELS = ("会话段首条", "换人后首条", "同一人续发")
_PAIR = {"P1", "P2"}


def _pair(mapping):
    return isinstance(mapping, dict) and mapping.keys() == _PAIR


def _same_day_counts(rows, total, counts):
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        return False
    daily = rows[0].get("count")
    per_sender = rows[0].get("bySender")
    return (_is_count(daily) and daily == total and _pair(per_sender)
            and all(map(_is_count, per_sender.values())) and per_sender == counts)


def _columns(stats, people):
    if not isinstance(stats, dict) or not isinstance(people, list) or len(people) != 2:
        return None
    if not all(isinstance(p, dict) and p.get("id") in ("P1", "P2") for p in people):
        return None
    if {p["id"] for p in people} != _PAIR:
        return None
    names = [p.get("name") for p in people]
    if (not all(isinstance(name, str) and name.strip() and len(name) <= 16 and name.isprintable()
                for name in names) or names[0].strip() == names[1].strip()):
        return None

    sessions = stats.get("sessions")
    if not isinstance(sessions, dict):
        return None
    days, total = stats.get("activeDays"), stats.get("messageCount")
    segments, threshold = sessions.get("count"), sessions.get("thresholdMinutes")
    if not all(map(_is_count, (days, total, segments, threshold))):
        return None
    if days != 1 or threshold != 30 or not 0 < segments <= total:
        return None
    counts, starts, delays = stats.get("senderCounts"), sessions.get("initiations"), stats.get("responseDelays")
    if not all(map(_pair, (counts, starts, delays))):
        return None
    if not all(map(_is_count, (*counts.values(), *starts.values()))):
        return None
    if sum(counts.values()) != total or sum(starts.values()) != segments:
        return None
    if "dailyCounts" in stats and not _same_day_counts(stats["dailyCounts"], total, counts):
        return None

    columns = []
    for person in people:
        key = person["id"]
        sent, first, delay = counts[key], starts[key], delays[key]
        if not sent or not isinstance(delay, dict) or not _is_count(delay.get("count")):
            return None
        if "count" in person and (not _is_count(person["count"]) or person["count"] != sent):
            return None
        switched = delay["count"]
        if not 0 < first + switched <= sent:
            return None
        columns.append((first, switched, sent - first - switched))
    # Every switch consumes one run by the other sender. Continuations
    # cannot create extra runs, even if a sender has many more messages.
    left, right = columns
    if left[1] > right[0] + right[1] or right[1] > left[0] + left[1]:
        return None
    return columns


def _side(side, value, maximum):
    width = 100 * value / maximum
    return (f'<div class="excerpt-side excerpt-{side}" role="cell">'
            f'<span class="excerpt-value">{value:,}</span>'
            f'<span class="excerpt-track" aria-hidden="true"><i style="width:{width:.9g}%"></i></span></div>')


def excerpt_figure(stats, people) -> str:
    """Return an empty string when the caller should keep its calendar."""
    columns = _columns(stats, people)
    if not columns:
        return ""
    maximum = max(map(max, columns))
    digits = len(f"{maximum:,}")
    left, right = (escape(p["name"]) for p in people)
    parts = [
        '<figure class="figure wide excerpt-figure" id="figure-1">',
        '<div class="excerpt-chart" role="table" aria-label="选段内双方的消息条数" '
        f'style="--excerpt-digits:{digits}ch">',
        '<div class="excerpt-row excerpt-header" role="row">',
        f'<strong class="excerpt-left" role="columnheader">{left}</strong>',
        '<span role="columnheader">条数</span>',
        f'<strong class="excerpt-right" role="columnheader">{right}</strong></div>',
    ]
    for label, (a, b) in zip(_LABELS, zip(*columns)):
        parts.extend(('<div class="excerpt-row" role="row">', _side("left", a, maximum),
                      f'<span class="excerpt-label" role="rowheader">{label}</span>',
                      _side("right", b, maximum), '</div>'))
    parts.append('</div><figcaption class="figcaption"><strong>图 1　选段中的发言顺序。</strong>'
                 '首条消息或间隔超过 30 分钟后的首条消息计为段首。段内按发送者是否变化分为换人和续发。'
                 '左右条长采用同一线性刻度。仅反映当前选段的记录顺序，不能据此判断谁实际发起对话或是否有回复意图。'
                 '</figcaption></figure>')
    return "".join(parts)
