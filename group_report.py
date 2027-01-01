"""Anonymous, offline participation and explicit reply statistics for groups."""
from __future__ import annotations

from collections import Counter
import datetime as dt
import json
import math
from pathlib import Path

from analysis_input import MAX_LINE_CHARS, MAX_MANIFEST_BYTES, group_signal, reply_target, sender_key
from core import Cancelled
from relationship import TZ, _parse_time
from report_figures import circadian_chart


_VISIBLE = "visible_messages_only"
_EXCERPTS = {
    "mac-accessibility": _VISIBLE,
    "wechat-native": "selected_messages_only",
    "screenshot-ocr": "screenshots_only",
}


def _manifest(folder):
    path = Path(folder) / "manifest.json"
    if path.is_symlink():
        raise ValueError("档案清单不能是符号链接")
    if not path.exists():
        return {}
    if not path.is_file() or path.stat().st_size > MAX_MANIFEST_BYTES:
        raise ValueError("档案清单无效或过大")
    try:
        meta = json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, RecursionError):
        raise ValueError("档案清单格式无效") from None
    if not isinstance(meta, dict):
        raise ValueError("档案清单格式无效")
    return meta


def _scope(meta):
    kind = str(meta.get("sourceExporter") or meta.get("source") or "").lower()
    history = meta.get("historyCompleteness")
    if history == _VISIBLE or "mac-accessibility" in kind or "mac accessibility" in kind:
        return _VISIBLE
    if history == "screenshots_only" or "apple vision" in kind or "screenshot" in kind:
        return "screenshots_only"
    if history == "selected_messages_only" or "wechat native" in kind or "wechat-native" in kind:
        return "selected_messages_only"
    return "archive"


def _excerpt_scope(row):
    # Early archives may have lost their manifest. Never infer consent from
    # three display names, including those from a reviewed screenshot batch.
    source = row.get("original")
    if isinstance(source, dict):
        return _EXCERPTS.get(str(source.get("source", "")).lower())
    return None


def _group_flag(meta):
    # Native selected messages and OCR records need a separate explicit
    # confirmation. Missing identity consent is not itself group consent.
    scope = _scope(meta)
    if scope == _VISIBLE:
        return meta.get("historyCompleteness") == _VISIBLE and meta.get("isGroup") is True
    if scope != "archive":
        return meta.get("isGroup") is True
    if group_signal(meta):
        return True
    return False if meta.get("isGroup") is False else None


def _check(stop):
    if stop is not None and stop.is_set():
        raise Cancelled("群聊分析已停止")


def _messages(folder, stop=None):
    root = Path(folder)
    path = root / "messages.jsonl"
    if root.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("请选择含 messages.jsonl 的本机统一档案")
    with path.open("r", encoding="utf-8-sig") as stream:
        for i, line in enumerate(iter(lambda: stream.readline(MAX_LINE_CHARS + 1), ""), 1):
            _check(stop)
            if len(line) > MAX_LINE_CHARS:
                raise ValueError(f"第 {i} 行消息过长，请检查档案")
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                raise ValueError(f"第 {i} 行消息格式无效") from None
            if not isinstance(row, dict):
                raise ValueError(f"第 {i} 行消息格式无效")
            yield row


def _speaker(row, scope):
    sender = row.get("sender")
    if not isinstance(sender, dict):
        return None
    status = str(sender.get("resolutionStatus") or "").lower().strip()
    if status not in ("", "resolved"):
        if status != "unresolved_display_name" or scope not in ("selected_messages_only", _VISIBLE):
            return None
        sender = {"name": sender.get("name")}
    return sender_key(sender)


def is_group_archive(folder, summary):
    """Modern exporters supply an audited flag. Only inspect rows for legacy files."""
    meta = _manifest(folder)
    if isinstance(summary, dict) and _scope(summary) == _VISIBLE:
        # A UI summary cannot authorize an accessibility capture on its own.
        return meta.get("historyCompleteness") == _VISIBLE and meta.get("isGroup") is True
    choice = _group_flag(meta)
    if choice is not None:
        return choice
    if isinstance(summary, dict):
        choice = _group_flag(summary)
        if choice is not None:
            return choice
    people = set()
    for row in _messages(folder):
        if _excerpt_scope(row):
            return False
        if group_signal(row, message=True):
            return True
        if row.get("system") or row.get("type") == "system":
            continue
        if person := _speaker(row, "archive"):
            people.add(person)
            if len(people) >= 3:
                return True
    return False


def _token(value):
    if type(value) in (str, int):
        value = str(value).strip()
        if value and value not in ("0", "-1"):
            return value
    return None


def _reply(row):
    target = reply_target(row)
    if target is not None:
        return target.get("replyToId"), target.get("replyToUid")
    return None


def _join_edges(refs, messages, members, stop):
    edges = Counter()
    unknown = own = 0
    for source, mid, uid, latest_reply in refs:
        _check(stop)
        targets = set()
        if mid:
            author, earliest_target = messages.get(mid, (None, None))
            # A matching user ID cannot rescue an impossible message link.
            # Unknown times and equal labels provide no evidence of order.
            if earliest_target is not None and latest_reply is not None and earliest_target > latest_reply:
                unknown += 1
                continue
            targets.add(author)
        if uid:
            targets.add(members.get(uid))
        if not source or len(targets) != 1 or None in targets:
            unknown += 1
        elif source in targets:
            own += 1
        else:
            edges[source, targets.pop()] += 1
    return edges, unknown, own


def analyze_group(folder, stop=None):
    """One pass over messages. Names and join keys never enter the returned data."""
    _check(stop)
    meta = _manifest(folder)
    scope, group = _scope(meta), _group_flag(meta)
    if group is False:
        raise ValueError("此档案未确认为群聊")
    # An explicit archive-wide limit governs every row. Otherwise use each
    # message's own precision so an unrelated coarse label cannot change
    # whether a reference is accepted earlier or later in the input stream.
    coarse_archive = (meta.get("timestampPrecision") == "minute" or
                      (scope == _VISIBLE and meta.get("timestampPrecision") != "second"))
    speakers, months = Counter(), Counter()
    matrix = [[0] * 24 for _ in range(7)]
    days, refs = set(), []
    messages, members = {}, {}
    total = system = unknown = untimed = texts = 0
    for row in _messages(folder, stop):
        if excerpt := _excerpt_scope(row):
            if meta.get("isGroup") is not True:
                raise ValueError("此档案未确认为群聊")
            if excerpt == _VISIBLE and meta.get("historyCompleteness") != _VISIBLE:
                raise ValueError("缺少 Mac 可见选段的范围标记")
            if scope not in ("archive", excerpt):
                raise ValueError("群聊档案的来源范围不一致")
            scope = excerpt
        group = group or group_signal(row, message=True)
        if row.get("system") or row.get("type") == "system":
            system += 1
            continue
        total += 1
        who = _speaker(row, scope)
        if who:
            speakers[who] += 1
            if not who.startswith("name:"):
                for field in ("uid", "wxid"):
                    key = _token(row["sender"].get(field))
                    if key and members.setdefault(key, who) != who:
                        members[key] = None
        else:
            unknown += 1
        precision = {}
        when = _parse_time(row, visible=scope == _VISIBLE, quality=precision)
        earliest = latest = when
        if when and (coarse_archive or precision.get("timestampPrecision") == "minute"):
            # The minute label represents an interval. Keep only the end
            # needed for each side of the join, never infer order from lines.
            meta["timestampPrecision"] = "minute"
            earliest = when.replace(second=0, microsecond=0)
            latest = when.replace(second=59, microsecond=999999)
        mid = _token(row.get("id"))
        if mid:
            if mid in messages:
                raise ValueError("群聊档案存在重复消息编号，无法可靠核对引用")
            messages[mid] = (who, earliest)
        if (reply := _reply(row)) is not None:
            refs.append((who, *reply, latest))
        if any(isinstance(row.get(k), str) and row[k].strip() for k in ("text", "voiceText", "analysisText")):
            texts += 1
        if when:
            matrix[when.weekday()][when.hour] += 1
            day = when.date().isoformat()
            days.add(day)
            months[day[:7]] += 1
        else:
            untimed += 1
    _check(stop)
    if not total:
        raise ValueError("没有可统计的非系统消息")
    expected = meta.get("messageCount")
    if expected is not None and (type(expected) is not int or expected != total + system):
        raise ValueError("群聊档案与清单消息数不一致，请重新选择完整档案")
    if not group and len(speakers) < 3:
        raise ValueError("档案未标记为群聊，也没有三位可区分的发言者")

    edges, unresolved, own = _join_edges(refs, messages, members, stop)
    ranks = {key: i for i, (key, _) in enumerate(speakers.most_common(), 1)}
    links = [{"from": ranks[source], "to": ranks[target], "count": count}
             for (source, target), count in edges.most_common()]
    active_days = Counter(day[:7] for day in days)
    stats = {
        "messageCount": total, "textMessageCount": texts, "systemMessageCount": system,
        "activeDays": len(days), "dateRange": {"start": min(days, default=None), "end": max(days, default=None)},
        "invalidTimeCount": untimed, "weekdayHourCounts": matrix,
        "hourCounts": list(map(sum, zip(*matrix))), "weekdayCounts": list(map(sum, matrix)),
        "monthlyCounts": [{"month": key, "count": months[key], "activeDays": active_days[key]}
                          for key in sorted(months)],
        "memberCount": len(speakers), "memberCounts": [speakers[key] for key in ranks],
        "unknownSenderCount": unknown, "nameOnlyCount": sum(key.startswith("name:") for key in ranks),
        "replyCandidateCount": len(refs), "replyCount": sum(edges.values()), "replyEdges": links,
        "unresolvedReplyCount": unresolved, "selfReplyCount": own,
    }
    return _report(stats, scope, dt.datetime.now(TZ).isoformat(timespec="seconds"), meta)


def _reply_status(stats):
    if stats["replyCount"]:
        return "verified"
    if not stats["replyCandidateCount"]:
        return "missing"
    if not stats["selfReplyCount"]:
        return "unresolved"
    return "self_and_unresolved" if stats["unresolvedReplyCount"] else "self_only"


def _report(stats, scope, generated, metadata):
    platform = metadata.get("platform")
    history = metadata.get("historyCompleteness")
    if scope != "archive":
        history = scope
    elif history not in ("partial", "complete", "unverified"):
        history = "unknown"
    quality = {"isGroup": True, "scope": scope, "historyCompleteness": history,
               "platform": platform if platform in ("QQ", "WeChat") else "unknown"}
    if scope == _VISIBLE:
        quality["timestampPrecision"] = "second" if metadata.get("timestampPrecision") == "second" else "minute"
        skipped = metadata.get("skippedRows")
        if type(skipped) is int and 0 <= skipped < 2**63:
            quality["skippedRows"] = skipped
    stats["replyStatus"] = _reply_status(stats)
    return {"schemaVersion": 1, "relationship": "group", "relationshipLabel": "群聊", "mode": "local",
            "generatedAt": generated, "stats": stats, "quality": quality,
            "coverage": {"sentMessageCount": 0}, "aiStatus": {"state": "not_requested"}}


def _number(value):
    if type(value) is not int or value < 0:
        raise ValueError("群聊统计值无效")
    return value


def _public(report):
    """Reconstruct the public schema. Never serialize caller-supplied extra fields."""
    source = report["stats"]
    stats = {key: _number(source[key]) for key in (
        "messageCount", "textMessageCount", "systemMessageCount", "activeDays", "invalidTimeCount",
        "memberCount", "unknownSenderCount", "nameOnlyCount", "replyCandidateCount", "replyCount",
        "unresolvedReplyCount", "selfReplyCount",
    )}
    stats["dateRange"] = {}
    for key in ("start", "end"):
        value = source["dateRange"].get(key)
        stats["dateRange"][key] = dt.date.fromisoformat(value).isoformat() if value else None
    for key in ("memberCounts", "hourCounts", "weekdayCounts"):
        stats[key] = list(map(_number, source[key]))
    stats["weekdayHourCounts"] = [list(map(_number, row)) for row in source["weekdayHourCounts"]]
    stats["monthlyCounts"] = []
    for item in source["monthlyCounts"]:
        row = {"month": dt.date.fromisoformat(item["month"]+"-01").isoformat()[:7],
               "count": _number(item["count"])}
        if "activeDays" in item:  # Earlier reports did not retain per-month day counts.
            row["activeDays"] = _number(item["activeDays"])
        stats["monthlyCounts"].append(row)
    stats["replyEdges"] = [{k: _number(item[k]) for k in ("from", "to", "count")}
                           for item in source["replyEdges"]]
    scope = report["quality"]["scope"]
    if scope not in _EXCERPTS.values():
        scope = "archive"
    generated = dt.datetime.fromisoformat(report["generatedAt"]).isoformat(timespec="seconds")
    return _report(stats, scope, generated, report["quality"])


def _distribution(stats):
    values = stats["memberCounts"]
    if not values:
        return '<p class="quiet">没有可区分的发言者，无法绘制分布。</p>'
    parts = ['<ol class="share">']
    for rank, count in enumerate(values[:10], 1):
        pct = count * 100 / stats["messageCount"]
        label = f"{pct:.1f}%" if pct >= .1 else "&lt;0.1%"
        parts.append(f'<li><span>成员 {rank:02d}</span><svg aria-hidden="true" viewBox="0 0 100 1" '
                     'preserveAspectRatio="none"><rect width="100" height="1" fill="#eaf0f2"/>'
                     f'<rect width="{count * 100 / values[0]:.5f}" height="1" fill="#267d76"/></svg>'
                     f'<b>{count:,}</b><small>{label}</small></li>')
    parts.append("</ol>")
    if len(values) > 10:
        parts.append(f'<p class="quiet">其余 {len(values) - 10:,} 位发言者合计 {sum(values[10:]):,} 条。</p>')
    return "".join(parts)


def _network(edges):
    """Draw the strongest actual directions. Reciprocal links bend apart."""
    visible = edges[:10]
    people = sorted({edge[key] for edge in visible for key in ("from", "to")})
    points = {}
    for i, person in enumerate(people):
        a = math.tau * i / len(people) + (math.pi / 2 if len(people) == 2 else 0)
        points[person] = (180 + 142 * math.sin(a), 180 - 142 * math.cos(a))
    parts = ['<svg class="network" viewBox="0 0 360 360" role="img" aria-label="可核实的回复方向与次数，详见明细表" '
             'xmlns="http://www.w3.org/2000/svg"><title>从发言者指向被回复者</title>'
             '<defs><marker id="arrow" markerUnits="userSpaceOnUse" markerWidth="10" markerHeight="10" '
             'refX="9" refY="5" orient="auto"><path d="M0 0 L10 5 L0 10 L2 5 Z" fill="#226c72"/></marker></defs>'
             '<circle cx="180" cy="180" r="142" fill="none" stroke="#d6e2e6" stroke-dasharray="3 5"/>']
    for edge in reversed(visible):
        a, b, n = edge["from"], edge["to"], edge["count"]
        x, y = points[a]
        u, v = points[b]
        # Pull long chords slightly towards the centre, then offset the
        # control point to separate opposite directions on the same chord.
        cx = .39 * (x + u) + .22 * 180 - .14 * (v-y)
        cy = .39 * (y + v) + .22 * 180 + .14 * (u-x)
        distance = math.hypot(cx-u, cy-v)
        ex, ey = u + (cx-u)*22/distance, v + (cy-v)*22/distance
        width = 1 + 4 * math.sqrt(n / visible[0]["count"])
        parts.append(f'<path d="M{x:.1f},{y:.1f} Q{cx:.1f},{cy:.1f} {ex:.1f},{ey:.1f}" fill="none" '
                     f'stroke="#308786" stroke-opacity=".76" stroke-width="{width:.1f}" marker-end="url(#arrow)">'
                     f'<title>成员 {a:02d} 回复成员 {b:02d}，{n:,} 次</title></path>')
    for person, (x, y) in points.items():
        size = min(15, 50 / len(str(person)))
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="18" fill="#234f70"/>'
                     f'<text x="{x:.1f}" y="{y + size/3:.1f}" font-size="{size:g}" fill="white" '
                     f'text-anchor="middle" font-weight="600">{person:02d}</text>')
    parts.append('</svg><table><thead><tr><th>发言者</th><th>回复对象</th><th>次数</th></tr></thead><tbody>')
    for edge in visible:
        parts.append(f'<tr><td>成员 {edge["from"]:02d}</td><td>成员 {edge["to"]:02d}</td>'
                     f'<td>{edge["count"]:,}</td></tr>')
    parts.append("</tbody></table>")
    return "".join(parts)


def _replies(stats):
    candidates = stats["replyCandidateCount"]
    known = stats["replyCount"]
    own, unresolved = stats["selfReplyCount"], stats["unresolvedReplyCount"]
    status = stats["replyStatus"]
    if status == "missing":
        return '<p>档案没有结构化的引用或回复标记。无法判断成员间是否发生过回复，因此不绘制网络。</p>'
    if status == "unresolved":
        return (f'<p>{candidates:,} 条消息带有引用或回复标记，均无法核实。'
                '没有可核实的跨成员回复，本次不绘制网络。</p>')
    if status == "self_only":
        return f'<p>{own:,} 条引用均为成员引用自己的消息。仅有自引用，不绘制跨成员回复网络。</p>'
    if status == "self_and_unresolved":
        return (f'<p>已核实的 {own:,} 条均为自引用，另有 {unresolved:,} 条无法核实。'
                '没有可核实的跨成员回复，本次不绘制网络。</p>')
    edges = stats["replyEdges"]
    note = (f'<p>{candidates:,} 条消息带有回复标记。其中 {known:,} 条为跨成员回复，'
            f'{own:,} 条为自引用，{unresolved:,} 条无法核实。</p>')
    limit = f'仅展示 {len(edges):,} 个方向中次数最多的 10 个。' if len(edges) > 10 else ""
    return (note + '<figure><div class="pair">' + _network(edges) + '</div>'
            '<figcaption><strong>图 3　明确引用与回复网络。</strong>箭头由发言者指向被回复者，'
            f'线宽随次数的平方根增加。{limit}编号与图 1 一致。</figcaption></figure>')


def _coverage(quality):
    platform = {"QQ": " QQ ", "WeChat": "微信", "unknown": ""}[quality["platform"]]
    history = quality["historyCompleteness"]
    if history == _VISIBLE:
        precision = "秒" if quality["timestampPrecision"] == "second" else "分钟"
        note = f'仅统计 Mac 上所选{platform}会话的可见消息，时间精确到{precision}，不能代表完整群聊。'
        if quality.get("skippedRows"):
            note += f'另有 {quality["skippedRows"]:,} 行无法核对，已跳过。'
        return note
    if history == "selected_messages_only":
        return "只统计用户勾选的微信消息片段，可能缺少上下文。"
    if history == "screenshots_only":
        return "只统计已核对的截图记录，可能存在识别误差。"
    if history == "partial":
        return f'仅统计已导出的{platform}记录。来源标注为部分历史，可能缺少消息。'
    return f'统计范围限于本次导入的{platform}档案，不推断未导出的记录。'


def _render(data):
    css = (Path(__file__).parent / "web" / "group-report.css").read_text(encoding="utf-8")
    s = data["stats"]
    dates = s["dateRange"]
    span = dates["start"] or "未记录有效日期"
    if dates["start"] and dates["start"] != dates["end"]:
        span += f' 至 {dates["end"]}'
    scope = _coverage(data["quality"])
    timed = s["messageCount"] - s["invalidTimeCount"]
    if s["systemMessageCount"]:
        scope += f'已排除 {s["systemMessageCount"]:,} 条系统消息。'
    if s["unknownSenderCount"]:
        scope += f'{s["unknownSenderCount"]:,} 条消息未能区分发送者，不计入成员发言量和回复网络。'
    if s["invalidTimeCount"]:
        scope += f'{s["invalidTimeCount"]:,} 条消息缺少有效时间，不计入日期与时段统计。'
    clock = circadian_chart({**s, "messageCount": timed})
    replies = f'{s["replyCount"]:,}' if s["replyStatus"] in ("verified", "self_only") else "未知"
    cards = "".join(f'<div><dt>{label}</dt><dd>{value}</dd></div>' for label, value in (
        ("非系统消息", f'{s["messageCount"]:,}'), ("可区分发言者", f'{s["memberCount"]:,}'),
        ("活跃天数", f'{s["activeDays"]:,}'), ("已核实跨成员回复", replies)))
    has_network = "network-page" if s["replyEdges"] else ""
    names = (f'其中 {s["nameOnlyCount"]:,} 位只能按昵称区分，同名或改名可能使人数偏低或偏高。'
             if s["nameOnlyCount"] else "")
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>群聊互动报告</title><style>{css}</style></head><body>
<nav class="no-print"><span>ChatArchiveTool　/　离线报告</span><button id="print-report">打印或存为 PDF</button></nav>
<main><header><div class="meta"><b>群聊研究　/　描述性统计</b><span>生成于 {data["generatedAt"][:10]}</span></div>
<h1>群聊互动报告</h1><p>{span}　·　北京时间</p></header><dl>{cards}</dl>
<section><h2><span>01</span>发言分布与活跃时段</h2>
<p>{scope}</p>
<div class="pair"><figure>{_distribution(s)}
<figcaption><strong>图 1　各成员的发言量。</strong>按条数降序匿名编号，最多显示前十位。
条长相对最高值缩放，百分比以全部非系统消息为分母。</figcaption></figure>
<figure>{clock}<figcaption><strong>图 2　星期与小时分布。</strong>以 {timed:,} 条时间有效的消息为样本，
色阶表示对应时段的消息数，外柱表示每小时合计。</figcaption></figure></div>
<p class="quiet">人数仅反映有发言记录且可区分的成员。{names}条数受拆分习惯影响，不能衡量成员贡献或影响力。</p></section>
<section class="{has_network}"><h2><span>02</span>谁在回复谁</h2>{_replies(s)}
<p class="quiet">仅按明确的消息编号或发送者标记关联，每条消息最多计一次。相邻发言、文字相似或提及某人均不算回复。
被引用的消息明确晚于回复时，计入无法核实。时间缺失或精度不足时，仅核对引用标记，不按文件顺序推测先后。
导出工具可能丢失引用字段，统计结果无法覆盖所有对话。</p></section>
<footer>统计在本机完成，未发送聊天记录。编号仅限本报告，跨报告请勿按编号追踪个人。分享前请检查日期和人数能否识别群体。</footer>
</main><script>document.getElementById('print-report').addEventListener('click',()=>window.print())</script></body></html>"""


def write_group_report(report, dest):
    """Output only the fields needed by the offline report and its history entry."""
    target = Path(dest)
    target.mkdir(parents=True, exist_ok=True)
    data = _public(report)
    text = _render(data)
    (target / "report-data.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    path = target / "report.html"
    path.write_text(text, encoding="utf-8")
    return str(path)
