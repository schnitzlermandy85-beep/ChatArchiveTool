"""Descriptive statistics and relationship-specific observations without a provider."""
from __future__ import annotations

from collections import Counter, defaultdict
import datetime as dt
import math
import re
import statistics

_LEXICAL_CUES = {
    "care": ("关怀词句", re.compile(r"注意安全|早点休息|辛苦了|还好吗|照顾好|记得吃饭|好好吃饭|多喝水")),
    "needs": ("需求与请求词句", re.compile(r"我需要|我希望|希望你|能不能|可以帮|想让你|请你")),
    "plans": ("共同活动与安排词句", re.compile(r"一起|周末|明天|下周|见面|到时候|安排")),
    "thanks": ("感谢与回应词句", re.compile(r"谢谢|我理解|理解你|听你说|我在呢|陪你|没关系")),
    "boundaries": ("边界与暂缓词句", re.compile(r"不方便|不想|暂时不|需要空间|先别|不要|别再|晚点回复")),
    "repair": ("道歉与澄清词句", re.compile(r"抱歉|对不起|我说重了|误会|重新说|冷静一下")),
}
_CUE_FOCUS = {
    "friend": ("plans", "thanks", "needs"),
    "family": ("care", "needs", "boundaries"),
    "partner": ("needs", "repair", "care"),
    "best_friend": ("thanks", "care", "boundaries"),
}


def date_range(records):
    return {"start": records[0]["when"].isoformat() if records else None,
            "end": records[-1]["when"].isoformat() if records else None}


def _percentile(values, quantile):
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(len(ordered) * quantile) - 1)], 1)


def interaction_statistics(records, people):
    daily, months, sender_counts = {}, Counter(), Counter()
    hours, weekdays, kinds = [0] * 24, [0] * 7, Counter()
    weekday_hours = [[0] * 24 for _ in range(7)]
    initiations, delays = Counter(), defaultdict(list)
    session_count, last = 0, None
    for message in records:
        stamp, sender = message["when"], message["participantId"]
        day = stamp.date().isoformat()
        item = daily.setdefault(day, {"date": day, "count": 0, "bySender": {person["id"]: 0 for person in people}})
        item["count"] += 1
        item["bySender"][sender] += 1
        sender_counts[sender] += 1
        months[stamp.strftime("%Y-%m")] += 1
        hours[stamp.hour] += 1
        weekdays[stamp.weekday()] += 1
        weekday_hours[stamp.weekday()][stamp.hour] += 1
        # Type counts are mutually exclusive per message, for meaningful pies.
        media_kinds = [kind for kind in message["kinds"] if kind in ("audio", "image", "video", "sticker", "file")]
        category = media_kinds[0] if media_kinds else "text" if message["text"] else "other"
        kinds[category] += 1
        gap = (stamp - last["when"]).total_seconds() if last else None
        if last is None or gap > 30 * 60:
            session_count += 1
            initiations[sender] += 1
        elif sender != last["participantId"]:
            delays[sender].append(gap)
        last = message
    # Preserve calendar spacing in trend charts. A zero means no messages in
    # this archive for that month, not proof that the people did not interact.
    monthly_counts = []
    if records:
        month_cursor = records[0]["when"].date().replace(day=1)
        last_month = records[-1]["when"].date().replace(day=1)
        while month_cursor <= last_month:
            month_key = month_cursor.strftime("%Y-%m")
            monthly_counts.append({"month": month_key, "count": months[month_key]})
            if month_cursor == last_month:
                break
            month_cursor = dt.date(month_cursor.year + (month_cursor.month == 12),
                                   1 if month_cursor.month == 12 else month_cursor.month + 1, 1)
    return {"messageCount": len(records), "textMessageCount": sum(bool(message["text"]) for message in records),
            "activeDays": len(daily), "dateRange": date_range(records),
            "senderCounts": {person["id"]: sender_counts[person["id"]] for person in people},
            "dailyCounts": list(daily.values()),
            "monthlyCounts": monthly_counts,
            "hourCounts": hours, "weekdayCounts": weekdays, "weekdayHourCounts": weekday_hours,
            "typeCounts": {kind: kinds[kind] for kind in ("text", "audio", "image", "video", "sticker", "file", "other")},
            "sessions": {"count": session_count, "initiations": {person["id"]: initiations[person["id"]] for person in people}, "thresholdMinutes": 30},
            "responseDelays": {person["id"]: {"count": len(delays[person["id"]]),
                    "medianSeconds": round(statistics.median(delays[person["id"]]), 1) if delays[person["id"]] else None,
                    "p90Seconds": _percentile(delays[person["id"]], .9)} for person in people}}


def local_analysis(prepared, sentiment):
    preview, records = prepared["preview"], prepared["_records"]
    stats, people, sample = preview["stats"], preview["participants"], preview["sample"]
    label = preview["relationshipLabel"]
    findings = [{"title": "互动节奏", "observation": f"所选范围内共有 {stats['messageCount']:,} 条非系统消息，分布在 {stats['activeDays']:,} 个有记录的日期；按超过 30 分钟的间隔切分，共有 {stats['sessions']['count']:,} 个会话段。",
                 "interpretation": "这些数字描述导出记录中的联系节奏。频率高低本身不能判定亲密程度或谁更在乎。",
                 "alternatives": ["工作、作息和线下交流会改变聊天节奏。", "记录可能缺失，未出现消息的日期不能视为没有交流。"],
                 "evidenceIds": [sample[0]["id"], sample[-1]["id"]] if len(sample) > 1 else [sample[0]["id"]]}]
    contributions = "；".join(f"{person['name']} {stats['senderCounts'][person['id']]} 条，开启 {stats['sessions']['initiations'][person['id']]} 个会话段" for person in people)
    findings.append({"title": "双方表达与开启会话", "observation": contributions + "。", "interpretation": "消息条数受拆分习惯和媒体消息影响；开启会话段也可能只是接续旧话题。",
                     "alternatives": ["有人习惯一次发完整段落，有人分成多条。", "未记录的通话或面对面交流可能承担了主要沟通。"],
                     "evidenceIds": [message["id"] for message in sample[:2]]})
    for cue in _CUE_FOCUS[preview["relationship"]]:
        cue_label, pattern = _LEXICAL_CUES[cue]
        matched = [message for message in records if pattern.search(message["text"])]
        cited = [message["id"] for message in sample if pattern.search(message["text"])][:4]
        if matched and cited:
            findings.append({"title": "可回顾的" + cue_label,
                    "observation": f"本地规则找到 {len(matched)} 条含相关词句的文字消息；这里只标出可回顾的候选片段。",
                    "interpretation": "词句匹配不能判断语气、真诚程度或行为效果。可以回顾当时语境，再确认彼此的期待与感受。",
                    "alternatives": ["相关词句可能是引用、玩笑或事务安排。", "没有命中词句的消息也可能表达同样的意思。"],
                    "evidenceIds": cited})
    portraits = []
    for person in people:
        own = [message for message in records if message["participantId"] == person["id"] and message["text"]]
        own_sample = [message for message in sample if message["participantId"] == person["id"]]
        candidate_evidence = [message["id"] for message in own_sample
                if any(_LEXICAL_CUES[cue][1].search(message["text"]) for cue in _CUE_FOCUS[preview["relationship"]])]
        evidence = list(dict.fromkeys(candidate_evidence + [message["id"] for message in own_sample]))[:4]
        count = len(own)
        average = round(statistics.mean(len(message["text"]) for message in own), 1) if own else 0
        questions = sum("?" in message["text"] or "？" in message["text"] for message in own)
        share = round(stats["senderCounts"][person["id"]] / stats["messageCount"] * 100, 1)
        description = f"在所选记录中，{person['name']}发送了 {stats['senderCounts'][person['id']]} 条消息，占消息条数 {share}%。其中 {count} 条包含可分析文字；脱敏后平均每条 {average} 字，{questions} 条带有问号。"
        bucket = sentiment["bySender"].get(person["id"], {})
        if count and bucket.get("total") == count:
            cues = bucket["counts"]
            marked = count - cues["unmarked"]
            description += (f"其中 {marked:,} 条出现可归类的情感线索，占该发送者有效文字的 {marked / count:.1%}。"
                            if marked else "这些文字没有触发可归类的情感线索。")
        if not evidence:
            description += "记录中没有此人的有效文字，无法给出基于聊天语境的形象描述。"
        else:
            description += "样本中的表达习惯不能用于推断稳定性格。"
        strengths = []
        for cue in _CUE_FOCUS[preview["relationship"]]:
            cue_label, pattern = _LEXICAL_CUES[cue]
            matched_count = sum(bool(pattern.search(message["text"])) for message in own)
            if matched_count:
                strengths.append(f"{matched_count} 条文字含{cue_label}，可作为表达特点的回顾线索；具体含义需确认上下文。")
        if not strengths:
            strengths = ["可结合当时语境回顾表达特点；当前本地规则无法判断支持方式或稳定性格。"] if count else ["当前记录缺少文字，无法判断表达特点。"]
        needs = ["可以直接询问对方喜欢的联系频率、回应方式和讨论边界。", "回复间隔的含义需要结合实际日程确认。"]
        portraits.append({"participantId": person["id"], "description": description,
                         "strengths": strengths, "communicationNeeds": needs, "evidenceIds": evidence})
    suggestions = {
        "friend": ["挑选一段彼此愿意回顾的聊天，确认共同活动和互助方式是否仍合适。", "直接讨论联系频率，避免把消息条数理解为友情价值。"],
        "family": ["把关心、事务安排和个人需求分别说清楚，确认双方期待的回应。", "若某段交流有压力，可从具体原话出发讨论边界，避免给亲人贴标签。"],
        "partner": ["选择一段需求表达，分别说明当时希望得到倾听、建议还是实际帮助。", "共同确认联系与回复预期，并讨论忙碌时如何告知对方。"],
        "best_friend": ["确认倾诉时更希望获得倾听还是建议，让支持方式更贴近彼此需要。", "回顾共同记忆，并明确各自愿意分享及暂时保留的话题边界。"],
    }[preview["relationship"]]
    counts = sentiment["counts"]
    tagged = sentiment["total"] - counts["unmarked"]
    summary = (f"本次从“{label}”视角回顾 {stats['activeDays']:,} 个活跃日的 {stats['messageCount']:,} 条消息。"
               f"在 {sentiment['total']:,} 条含文字或转写的消息中，规则识别出 {tagged:,} 条带有情感线索的表达，"
               f"其中正向 {counts['positive']:,} 条、负向 {counts['negative']:,} 条、正负并存 {counts['mixed']:,} 条。"
               f"其余 {counts['unmarked']:,} 条未标记，可能缺少明确用词或需要更多上下文。"
               "这些结果描述文字表达，无法据此判断双方的真实感受。")
    return {"summary": summary,
            "findings": findings, "portraits": portraits, "suggestions": suggestions}
