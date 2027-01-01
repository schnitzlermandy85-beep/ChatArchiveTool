"""Evidence-linked analysis of normalized archives and QQChatExporter exports.

The local path uses only the Python standard library.  A compatible cloud API is
optional; preparation never performs a network request.  Private prepared jobs
must remain on the server; only their ``preview`` and final reports are public.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

from analysis_input import (archive_limitations, iter_analysis_input, limited_history,
                            message_time, sender_key, visible_capture_counts)
from analysis_prompts import SYSTEM_PROMPT as SYSTEM_PROMPT, analysis_system as _analysis_system
from analysis_response import cited_ids as _cited_ids, parse_completion, validate_ai as _validate_ai
from local_analysis import date_range as _date_range, interaction_statistics as _statistics, local_analysis
from psychology_frameworks import get_framework_profile
from psychology_references import get_references
from relationship_roles import RELATIONSHIPS, RELATIONSHIP_LENSES, selected_self_role
from sentiment import analyze_sentiment

try:
    from core import Cancelled
except ImportError:
    class Cancelled(Exception):
        pass


TZ = dt.timezone(dt.timedelta(hours=8))


def _framework_profile(relationship, self_role=""):
    profile = get_framework_profile(relationship, self_role)
    theories = [profile["primaryTheory"], *profile["auxiliaryTheories"]]
    profile["references"] = get_references(item["id"] for item in theories)
    return profile


_UNKNOWN = {"", "未知", "未知发送者", "unknown", "none", "null", "unknown sender"}
_PHONE = re.compile(r"(?<!\d)(?:\+?86[ -]?)?1[3-9]\d(?:[ -]?\d){8}(?!\d)")
_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_URL = re.compile(r"(?:https?://|www\.)[^\s<>\[\]，。！？；]+", re.I)
_HANDLE = re.compile(r"@[A-Za-z0-9_.\-\u4e00-\u9fff]{2,40}|(?<![A-Za-z0-9_])wxid_[A-Za-z0-9_\-]+", re.I)
_ACCOUNT = re.compile(r"(?i)(微信(?:号)?|QQ(?:号)?|账号|帐号|身份证(?:号)?)[：:\s]*[A-Za-z0-9_\-]{5,30}")
_LONG_NUMBER = re.compile(r"(?<!\d)\d{7,18}[Xx]?(?!\d)")
_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_-])(?:sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})"
    r"|(?:Bearer[ \t]+|(?:api[_ -]?key|access[_ -]?token|访问令牌|密钥)[\"']?\s*[:=：]\s*[\"']?)"
    r"[A-Za-z0-9_./+=~-]{8,}", re.I)


def _cancel(stop):
    if stop is not None and stop.is_set():
        raise Cancelled("关系分析已停止")


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _parse_time(message, *, visible=False, quality=None):
    instant, precision = message_time(message)
    if instant is None:
        return None
    value = instant.astimezone(TZ)
    if visible:
        if not 1990 <= value.year <= 2100:
            return None
        value = value.replace(microsecond=0)
    if precision == "minute" and quality is not None:
        quality["timestampPrecision"] = "minute"
    return value


def _identity(sender):
    if not isinstance(sender, dict):
        return None
    status = str(sender.get("resolutionStatus") or "").strip().lower()
    if status and status != "resolved":
        return None
    if key := sender_key(sender):
        return key
    # An explicit self flag can identify one side; False alone cannot identify
    # another person in a group and is deliberately not used as an identity.
    if sender.get("isSelf") is True:
        return "self:explicit"
    return None


def _load_archive(path, stop=None):
    source, input_messages, input_metadata = iter_analysis_input(path)
    records, participants, seen = [], {}, set()
    quality = {"systemMessages": 0, "unresolvedSenders": 0, "invalidTimes": 0,
               "emptyTextMessages": 0, "duplicateIds": 0, "voiceTextMessages": 0,
               "totalMessages": 0, "historyCompleteness": "unknown", "isGroup": False,
               "sourceFormat": input_metadata.get("sourceFormat", "chatarchive"),
               "platform": {"qq": "QQ", "wechat": "WeChat"}.get(input_metadata["platform"].lower(), "unknown")}
    chat = input_metadata.get("chat") or {}
    chat_type = chat.get("type", chat.get("chatType"))
    quality["isGroup"] = str(chat_type).strip().lower() in ("group", "groupchat", "group_chat", "2", "群聊", "群")
    quality["historyCompleteness"] = input_metadata.get("historyCompleteness", "unknown")
    visible = quality["historyCompleteness"] == "visible_messages_only"
    quality.update(visible_capture_counts(input_metadata))
    for key in ("identitySource", "timestampPrecision", "mediaProvided", "analysisEligible"):
        if key in input_metadata:
            quality[key] = input_metadata[key]
    for line_number, raw in enumerate(input_messages, 1):
        if line_number % 200 == 0:
            _cancel(stop)
        if not isinstance(raw, dict) or raw.get("id") is None:
            raise ValueError(f"第 {line_number} 行缺少消息 ID，请使用工具导出的统一档案")
        mid = str(raw["id"])
        if not mid or mid in seen:
            raise ValueError("档案存在空消息 ID 或重复消息 ID，无法可靠关联证据")
        seen.add(mid)
        quality["totalMessages"] += 1
        if quality["totalMessages"] > 500_000:
            raise ValueError("初级版本支持最多 50 万条消息，请缩小导出日期范围")
        if raw.get("system") is True or raw.get("type") == "system":
            quality["systemMessages"] += 1
            continue
        sender = raw.get("sender") or {}
        identity = _identity(sender)
        if identity is None:
            quality["unresolvedSenders"] += 1
            continue
        person = participants.setdefault(identity, {
            "id": identity, "name": str(sender.get("name") or sender.get("nickName") or "未命名参与者"),
            "count": 0, "isSelf": sender.get("isSelf") is True,
            "identityFromName": identity.startswith("name:"),
        })
        person["count"] += 1
        if sender.get("isSelf") is True:
            person["isSelf"] = True
        value = _parse_time(raw, visible=visible, quality=quality)
        if value is None:
            quality["invalidTimes"] += 1
            continue
        text = raw.get("analysisText")
        if text is None:
            text = "\n".join(str(raw.get(k) or "") for k in ("text", "voiceText")).strip()
        text = str(text or "").strip()
        if not text:
            quality["emptyTextMessages"] += 1
        if raw.get("voiceText"):
            quality["voiceTextMessages"] += 1
        # Deliberately do not retain original, media filenames, or source DBs.
        parts = raw.get("parts") if isinstance(raw.get("parts"), list) else []
        kinds = [str(part.get("type") or "other") for part in parts if isinstance(part, dict)]
        records.append({"sourceId": mid, "senderId": identity, "when": value,
                        "text": text, "kinds": kinds, "voice": bool(raw.get("voiceText"))})
    _cancel(stop)
    # A later minute-only row can lower the precision of a mixed export.
    # Normalize before sorting, so a missing second never wins a tie.
    if quality.get("timestampPrecision") == "minute":
        for i, message in enumerate(records):
            if i % 200 == 0:
                _cancel(stop)
            message["when"] = message["when"].replace(second=0, microsecond=0)
    # Preserve source order for simultaneous timestamps: lexical IDs are not a
    # reliable ordering of replies in legacy exports.
    records.sort(key=lambda message: message["when"])
    if not quality["totalMessages"]:
        raise ValueError("消息档案为空")
    quality["isGroup"] |= bool(input_metadata.get("isGroup"))
    if input_metadata.get("selfConflict") or sum(person["isSelf"] for person in participants.values()) > 1:
        quality["selfConflict"] = True
        for person in participants.values():
            person["isSelf"] = False
    return source, records, list(participants.values()), quality


def inspect_archive(path):
    source, records, participants, quality = _load_archive(path)
    quality["warnings"] = archive_limitations(quality)
    return {"archivePath": str(source.parent), "messageCount": quality["totalMessages"],
            "participants": participants, "dateRange": _date_range(records), "quality": quality,
            "sourceFormat": quality.get("sourceFormat")}


def _date_limit(value, end=False):
    if value is None or not str(value).strip():
        return None
    try:
        return dt.datetime.combine(dt.date.fromisoformat(str(value).strip()),
                                   dt.time.max if end else dt.time.min, TZ)
    except ValueError:
        raise ValueError("分析日期请使用 YYYY-MM-DD 格式") from None


def _bounded_int(value, default, minimum, maximum, label):
    if value in (None, ""):
        return default
    try:
        number = int(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(label + "必须是整数") from None
    return max(minimum, min(number, maximum))


def _redactor(participants, aliases):
    replacement_pairs = []
    counts = Counter()
    for person in participants:
        # A one-character display name can still identify someone. Keep the
        # length guard for short synthetic IDs (e.g. 'a') inside ordinary text.
        for original, min_length in ((person["id"].removeprefix("name:"), 2), (person["name"].strip(), 1)):
            if len(original) >= min_length and original.lower() not in _UNKNOWN:
                replacement_pairs.append((original, aliases[person["id"]]))
    # One substitution pass prevents a replacement alias being reinterpreted
    # as the other participant's name.
    replacements = {name.casefold(): alias for name, alias in replacement_pairs if name != alias}
    names = sorted({name for name, alias in replacement_pairs if name != alias}, key=len, reverse=True)
    # A single Latin initial or digit may stand alone next to Chinese text,
    # but is not a name inside e.g. "meeting at 8pm" or a date.
    patterns = [rf"(?<![A-Za-z0-9]){name}(?![A-Za-z0-9])"
                if len(name) == 1 and name.isascii() and name.isalnum() else re.escape(name)
                for name in names]
    name_pattern = re.compile("|".join(patterns), re.I) if names else None

    def redact(text, record_counts=True):
        # A nickname embedded in a URL, email or key must not split that
        # identifier and leave part of it readable.
        result = str(text)
        for label, pattern, token in (("urls", _URL, "[链接已隐藏]"),
                                      ("emails", _EMAIL, "[邮箱已隐藏]"),
                                      ("credentials", _TOKEN, "[密钥已隐藏]"),
                                      ("phones", _PHONE, "[电话已隐藏]"),
                                      ("handles", _HANDLE, "[用户名已隐藏]"),
                                      ("accounts", _ACCOUNT, "[账号已隐藏]"),
                                      ("longNumbers", _LONG_NUMBER, "[号码已隐藏]")):
            result, n = pattern.subn(token, result)
            if n and record_counts:
                counts[label] += n
        if name_pattern:
            result, n = name_pattern.subn(lambda m: replacements.get(m.group().casefold(), "[姓名已隐藏]"), result)
            if n and record_counts:
                counts["namesAndIds"] += n
        return result
    return redact, counts


def _safe_alias(value, fallback):
    result = str(value or "").strip()
    if not result:
        return fallback
    if (len(result) > 16 or re.search(r"[<>\x00-\x1f\x7f\u2028\u2029\u202a-\u202e\u2066-\u2069]", result)
            or any(pattern.search(result) for pattern in (_URL, _EMAIL, _PHONE, _ACCOUNT, _HANDLE, _LONG_NUMBER, _TOKEN))):
        raise ValueError("显示别名请使用不超过 16 字的普通称呼，不包含联系方式或标签")
    return result


def _public_message(message):
    return {"id": message["id"], "time": message["when"].isoformat(),
            "participantId": message["participantId"], "text": message["text"]}


def _request_statistics(stats, quality):
    """Keep local report fields intact, but avoid implying measured reply times."""
    compact = {key: stats[key] for key in ("messageCount", "textMessageCount", "activeDays", "dateRange", "senderCounts")}
    sessions = stats["sessions"]
    changes = stats["responseDelays"]
    if limited_history(quality) or quality.get("timestampPrecision") == "minute":
        # A median of minute bins can look like a precise, sub-minute delay.
        compact["segments"] = {"count": sessions["count"], "thresholdMinutes": sessions["thresholdMinutes"],
                               "firstRowsBySender": sessions["initiations"]}
        compact["speakerChanges"] = {sender: values["count"] for sender, values in changes.items()}
    else:
        compact.update(sessions=sessions, responseDelays=changes)
    return compact


def _plan_batches(messages, payload_base, custom_prompt, max_chars, framework_profile=None):
    """Pack every complete utterance once, in time order. Never sample or trim."""
    partial_system = _analysis_system(custom_prompt, partial=True, framework_profile=framework_profile)
    final_system = _analysis_system(custom_prompt, framework_profile=framework_profile)
    reserve = max(len(partial_system), len(final_system)) + 64
    base = {**payload_base, "phase": "batch", "batch": {"index": 0, "total": 0}, "messages": []}
    base_length = len(_json(base)) + reserve
    groups, current, current_chars, current_limit = [], [], base_length, max_chars
    for message in messages:
        message_chars = len(_json(message)) + 1
        if current and current_chars + message_chars > current_limit:
            groups.append((current, current_limit))
            current, current_chars, current_limit = [], base_length, max_chars
        if current_chars + message_chars > max_chars:
            # A long utterance receives its own enlarged but still bounded
            # request. Above the hard ceiling, retain a local usable job and
            # explicitly refuse cloud planning instead of omitting text.
            if current_chars + message_chars > 60000:
                return [], "有单条完整文字超过 60000 字符请求上限。没有截断或跳过该消息；请使用更大上下文的专用处理流程，本次仍可生成本地报告。"
            current_limit = 60000
        current.append(message)
        current_chars += message_chars
        if current_limit > max_chars:
            groups.append((current, current_limit))
            current, current_chars, current_limit = [], base_length, max_chars
    if current:
        groups.append((current, current_limit))
    batches = []
    for index, (group, limit) in enumerate(groups, 1):
        system = final_system if len(groups) == 1 else partial_system
        payload = {**payload_base, "phase": "analysis" if len(groups) == 1 else "batch",
                   "batch": {"index": index, "total": len(groups)}, "messages": group}
        text = _json(payload)
        if len(text) + len(system) > limit:
            return [], "完整批次超过请求字符上限，分析计划未发送任何文字。请提高每批字符上限后重试。"
        batches.append({"index": index, "messageCount": len(group), "messageIds": [message["id"] for message in group],
                        "systemPrompt": system, "payloadText": text, "sentChars": len(text) + len(system), "charLimit": limit})
    return batches, None


class IdentityRequired(ValueError):
    """A two-party archive is suitable, but a human must select their own side."""
    def __init__(self, people):
        super().__init__("请确认哪位是你，确认后直接生成报告。")
        self.people = people


def prepare_analysis(path, relationship, options=None, *, require_identity=False, stop=None):
    options = options or {}
    if not isinstance(options, dict):
        raise ValueError("分析选项格式不正确")
    direction = selected_self_role(relationship, options.get("selfRole", ""))
    role_fields = direction.fields() if direction else {}
    source, records, original_people, quality = _load_archive(path, stop)
    visible = quality["historyCompleteness"] == "visible_messages_only"
    if visible and not quality.get("analysisEligible"):
        raise ValueError("请在 Mac 客户端可见选段中核对双方显示昵称并确认双人私聊，再生成报告。")
    if quality["historyCompleteness"] == "screenshots_only" and quality["invalidTimes"]:
        raise ValueError("截图档案有未知时间，请先核对并补充完整时间后再分析；仍可打开档案浏览。")
    if quality["unresolvedSenders"]:
        raise ValueError(f"有 {quality['unresolvedSenders']} 条消息无法确认发送者；请修复导出身份映射后再分析")
    if len(original_people) != 2 or quality["isGroup"]:
        raise ValueError("初级版本只支持恰好两位可识别参与者的私聊，请选择双人会话")
    beginning, ending = _date_limit(options.get("begin") or options.get("startDate")), _date_limit(options.get("end") or options.get("endDate"), True)
    if beginning and ending and beginning > ending:
        raise ValueError("开始日期不能晚于结束日期")
    total_valid = len(records)
    records = [message for message in records if (beginning is None or message["when"] >= beginning) and (ending is None or message["when"] <= ending)]
    if not records:
        raise ValueError("所选日期范围内没有时间有效的非系统消息")
    if len({message["senderId"] for message in records}) != 2:
        raise ValueError("所选日期范围内需要有双方的消息，才能生成双人分析")
    if not any(message["text"] for message in records):
        raise ValueError("所选记录没有可分析文字，请先完成语音转写或选择含文字的会话")
    max_chars = _bounded_int(options.get("batchChars", options.get("maxChars")), 24000, 8000, 60000, "每批发送字符上限")
    self_id = options.get("selfId")
    if self_id is None:
        selves = [person["id"] for person in original_people if person["isSelf"]]
        if (require_identity or direction or visible) and len(selves) != 1:
            raise IdentityRequired(original_people)
        self_id = selves[0] if len(selves) == 1 else original_people[0]["id"]
    self_id = str(self_id)
    if self_id not in {person["id"] for person in original_people}:
        raise ValueError("请选择档案中真实存在的“我”的发送者身份")
    supplied_aliases = options.get("aliases") or {}
    if not isinstance(supplied_aliases, dict):
        raise ValueError("显示别名必须为发送者 ID 到称呼的映射")
    aliases = {person["id"]: _safe_alias(supplied_aliases.get(person["id"]), "我" if person["id"] == self_id else "对方") for person in original_people}
    if len(set(aliases.values())) != 2:
        raise ValueError("双方的显示别名不能相同")
    original_people.sort(key=lambda person: person["id"] != self_id)
    mapping = {person["id"]: f"P{index + 1}" for index, person in enumerate(original_people)}
    redact, redaction_counts = _redactor(original_people, aliases)
    custom_prompt = options.get("customPrompt", "")
    if custom_prompt is None:
        custom_prompt = ""
    if not isinstance(custom_prompt, str) or len(custom_prompt) > 2000:
        raise ValueError("补充分析要求必须为不超过 2000 字符的文本")
    custom_prompt = custom_prompt.strip()
    if any(ord(char) < 32 and char not in "\n\r\t" for char in custom_prompt):
        raise ValueError("补充分析要求包含不支持的控制字符")
    custom_prompt = redact(custom_prompt, False)
    people = [{"id": mapping[person["id"]], "name": aliases[person["id"]], "isSelf": person["id"] == self_id,
               "count": sum(message["senderId"] == person["id"] for message in records)} for person in original_people]
    for index, message in enumerate(records):
        if index % 200 == 0:
            _cancel(stop)
        message["id"] = f"m{index + 1}"
        message["participantId"] = mapping[message["senderId"]]
        message["text"] = redact(message["text"])
    stats = _statistics(records, people)
    quality["identityFromNames"] = any(person["identityFromName"] for person in original_people)
    quality["rangeExcluded"] = total_valid - len(records)
    quality["validAnalyzedMessages"] = len(records)
    framework_profile = _framework_profile(relationship, direction.id if direction else "")
    sample = [_public_message(message) for message in records if message["text"]]
    # The desktop offline mode never creates prompts or serializes a second
    # copy of every transcript into provider requests.
    if options.get("mode") == "local":
        coverage = {"mode": "local", "totalMessages": quality["totalMessages"],
                    "validMessageCount": len(records), "validTextMessageCount": len(sample),
                    "sentMessageCount": 0, "omittedTextMessages": len(sample),
                    "batchCount": 0, "mediaOnlyMessageCount": len(records) - len(sample)}
        preview = {"relationship": relationship, "relationshipLabel": RELATIONSHIPS[relationship], **role_fields,
                   "participants": people, "stats": stats, "sample": sample, "quality": dict(quality),
                   "coverage": coverage, "redaction": {"enabled": True, "counts": dict(redaction_counts)},
                   "limits": {"sentMessages": 0, "sentChars": 0}, "planningError": None, "canUseAI": False}
        return {"_preparedVersion": 1, "_localOnly": True, "_sourcePath": str(source),
                "_records": records, "_frameworkProfile": framework_profile, "preview": preview}

    framework_context = {"version": framework_profile["version"],
                         "primaryTheory": {key: framework_profile["primaryTheory"][key] for key in ("id", "name")},
                         "auxiliaryTheories": [{key: item[key] for key in ("id", "name")} for item in framework_profile["auxiliaryTheories"]],
                         "priorityDimensions": framework_profile["priorityDimensions"],
                         "dimensions": [{key: item[key] for key in ("id", "name")} for item in framework_profile["dimensionDefinitions"]],
                         "references": [{key: item[key] for key in ("id", "theoryId", "title")} for item in framework_profile["references"]]}
    payload_base = {"relationship": relationship, "relationshipLabel": RELATIONSHIPS[relationship], **role_fields,
               "focus": RELATIONSHIP_LENSES[relationship], "participants": people,
               "psychologyFramework": framework_context,
               "statistics": _request_statistics(stats, quality), "coverageMode": "full",
               "context": "档案内所选日期的有效文字按时间分批，每条完整消息只进入一个原文批次。没有文字的媒体只作本地统计。",
               "limitations": ["仅含导出记录，不代表线下互动或完整关系。", "语音文字可能包含转写错误，附件内容没有提供。",
                               *archive_limitations(quality)]}
    if limited_history(quality):
        payload_base["limitedHistory"] = True
        source_scope = "Mac 客户端可见选段" if visible else "档案选段"
        payload_base["context"] = (f"仅覆盖{source_scope}中所选日期内的有效文字，未覆盖完整历史。"
                                   "按档案时间分批，分段只记录段首和段内换人，不推测实际主动性或回复速度。")
    if quality.get("timestampPrecision") in ("minute", "second"):
        payload_base["timestampPrecision"] = quality["timestampPrecision"]
    if quality.get("timestampPrecision") == "minute":
        payload_base["context"] += "时间统一按分钟记录，秒位 :00 为占位，同一分钟按档案顺序展示。"
    batches, planning_error = _plan_batches(sample, payload_base, custom_prompt, max_chars, framework_profile)
    sample_people = {message["participantId"] for message in sample}
    if sample_people != {person["id"] for person in people} and not planning_error:
        planning_error = "当前有效文字只包含一位参与者，无法生成有双方文字证据的完整 AI 形象分析；本地统计仍可生成。"
    coverage = {"mode": "full", "totalMessages": quality["totalMessages"], "validMessageCount": len(records),
                "validTextMessageCount": len(sample), "sentMessageCount": sum(batch["messageCount"] for batch in batches),
                "omittedTextMessages": len(sample) - sum(batch["messageCount"] for batch in batches),
                "batchCount": len(batches), "mediaOnlyMessageCount": len(records) - len(sample)}
    synthesis_system = _analysis_system(custom_prompt, synthesis=True, framework_profile=framework_profile)
    intermediate_system = _analysis_system(custom_prompt, partial=True, synthesis=True, framework_profile=framework_profile)
    synthesis_template = {**payload_base, "phase": "synthesis", "coverage": "{{本次合并结果实际覆盖的消息数与批次范围}}",
                          "results": "{{所有经校验的下级结果，按时间连续分组；每项包含coverageMessageCount、firstBatch、lastBatch、report}}"}
    preview = {"relationship": relationship, "relationshipLabel": RELATIONSHIPS[relationship], **role_fields,
               "participants": people, "stats": stats, "sample": sample, "quality": dict(quality),
               "payloadText": batches[0]["payloadText"] if len(batches) == 1 else _json({"coverage": coverage, "batchRequests": len(batches)}),
               "systemPrompt": batches[0]["systemPrompt"] if batches else _analysis_system(custom_prompt, partial=True, framework_profile=framework_profile),
               "frameworkProfile": framework_profile,
               "customPrompt": custom_prompt, "batches": batches, "coverage": coverage, "planningError": planning_error,
               "synthesis": {"required": len(batches) > 1, "systemPrompt": synthesis_system,
                             "intermediateSystemPrompt": intermediate_system, "payloadTemplate": _json(synthesis_template),
                             "description": "综合请求由已校验的批次结果动态生成，可能按字符上限进行多层树形归并；每个下级结果均会进入归并。这里预览固定规则与模板，动态结果并非事先固定的聊天原文。",
                             "maxChars": max(16000, max_chars), "recursive": True},
               "redaction": {"enabled": True, "counts": dict(redaction_counts), "countsScope": "selectedDateRange", "bestEffort": True,
                              "warning": "已隐藏双方姓名、ID和常见联系方式；特殊事件、第三方姓名和地点仍可能识别个人，请检查完整发送预览。"},
               "limits": {"maxChars": max_chars, "sentMessages": coverage["sentMessageCount"],
                          "sentChars": sum(batch["sentChars"] for batch in batches)},
               "omissions": {"textMessages": coverage["omittedTextMessages"], "mediaMessagesWithoutText": len(records) - stats["textMessageCount"],
                             "systemMessages": quality["systemMessages"], "outsideDateRange": quality["rangeExcluded"],
                             "originalFieldsSent": False, "mediaFilesSent": False},
               "canUseAI": planning_error is None}
    return {"_preparedVersion": 1, "_sourcePath": str(source), "_records": records,
            "_redact": redact, "_messagesById": {message["id"]: message for message in sample},
            "_payloadBase": payload_base, "_frameworkProfile": framework_profile, "preview": preview}


def api_destination(endpoint, model):
    """The model and canonical destination shown for consent contain no API key."""
    endpoint, model = str(endpoint or "").strip(), str(model or "").strip()
    if not endpoint or any(ord(char) < 32 or char.isspace() for char in endpoint) or len(endpoint) > 2048:
        raise ValueError("请输入有效 API 地址")
    try:
        parsed = urllib.parse.urlsplit(endpoint)
        _ = parsed.port  # urlsplit validates an invalid or out-of-range port on access.
    except ValueError:
        raise ValueError("API 地址格式不正确") from None
    if parsed.scheme.lower() not in ("https", "http") or not parsed.hostname:
        raise ValueError("API 地址必须使用 HTTPS；本机服务可以使用 HTTP")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("API 地址不能包含用户名、密码、查询参数或片段")
    local = parsed.hostname.lower() in ("localhost", "127.0.0.1", "::1")
    if parsed.scheme.lower() == "http" and not local:
        raise ValueError("远程 API 必须使用 HTTPS，防止密钥与聊天明文传输")
    if not model or len(model) > 128 or any(ord(char) < 32 for char in model):
        raise ValueError("请输入不超过 128 字的模型名称")
    path = parsed.path.rstrip("/")
    if not path.endswith("/chat/completions"):
        path += "/chat/completions"
    normalized_endpoint = urllib.parse.urlunsplit((parsed.scheme.lower(), parsed.netloc, path, "", ""))
    return normalized_endpoint, model


def validate_api_config(config):
    """Normalize private credentials; never serialize the return value to a report."""
    if not isinstance(config, dict):
        raise ValueError("API 配置格式不正确")
    normalized_endpoint, model = api_destination(config.get("endpoint"), config.get("model"))
    local = urllib.parse.urlsplit(normalized_endpoint).hostname.lower() in ("localhost", "127.0.0.1", "::1")
    key = str(config.get("apiKey") or config.get("key") or "").strip()
    if not local and not key:
        raise ValueError("请输入 API Key；密钥仅在当前进程内使用")
    if len(key) > 4096 or any(ord(char) < 32 for char in key):
        raise ValueError("API Key 格式不正确")
    if _contains_secret(model, key):
        raise ValueError("模型名称似乎填成了密钥，请把模型名称与 API Key 分开填写")
    try:
        timeout = float(config.get("timeout") or 45)
    except (ValueError, TypeError, OverflowError):
        raise ValueError("API 超时需要是秒数") from None
    if not math.isfinite(timeout):
        raise ValueError("API 超时需要是有限秒数")
    timeout = max(5, min(timeout, 60))
    return {"endpoint": normalized_endpoint, "model": model, "apiKey": key, "timeout": timeout}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("API_REDIRECT_BLOCKED")


def _contains_secret(value, key):
    if not key:
        return False
    if isinstance(value, str):
        # A short local token such as 'q' is not proof that every q in prose is
        # a credential. Exact values still cannot be copied into the report.
        if len(key) >= 16:
            return key in value
        if len(key) >= 6:
            return bool(re.search(r"(?<![A-Za-z0-9_-])" + re.escape(key) + r"(?![A-Za-z0-9_-])", value))
        return value == key
    if isinstance(value, list):
        return any(_contains_secret(item, key) for item in value)
    if isinstance(value, dict):
        return any(_contains_secret(item, key) for item in value.values())
    return False


def _request_json(system_prompt, payload_text, config, stop, output_tokens=3000):
    _cancel(stop)
    request_body = {"model": config["model"], "messages": [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": payload_text}],
        "temperature": .2, "max_tokens": output_tokens}
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if config["apiKey"]:
        headers["Authorization"] = "Bearer " + config["apiKey"]
    request = urllib.request.Request(config["endpoint"], data=_json(request_body).encode("utf-8"), headers=headers, method="POST")
    opener = urllib.request.build_opener(_NoRedirect())
    # One request per planned step. Optional provider-specific JSON mode fields
    # are avoided so ordinary Chat Completions-compatible services can work.
    with opener.open(request, timeout=config["timeout"]) as response:
        raw = response.read(512_001)
    _cancel(stop)
    if len(raw) > 512_000:
        raise ValueError("AI_RESPONSE_TOO_LARGE")
    result = parse_completion(raw)
    if _contains_secret(result, config["apiKey"]):
        raise ValueError("AI_SECRET_IN_OUTPUT")
    return result


def _synthesis_payload(prepared, items, final):
    public_items = [{key: item[key] for key in ("firstBatch", "lastBatch", "coverageMessageCount", "report")} for item in items]
    return _json({**prepared["_payloadBase"], "phase": "synthesis", "final": final,
                  "coverage": {"mode": "full", "coveredTextMessages": sum(item["coverageMessageCount"] for item in items),
                               "totalTextMessages": prepared["preview"]["coverage"]["validTextMessageCount"],
                               "firstBatch": items[0]["firstBatch"], "lastBatch": items[-1]["lastBatch"]},
                  "results": public_items})


def _synthesis_groups(prepared, items):
    rule = prepared["preview"]["synthesis"]
    system_length = max(len(rule["systemPrompt"]), len(rule["intermediateSystemPrompt"]))
    groups, group = [], []
    for item in items:
        trial = group + [item]
        if len(_synthesis_payload(prepared, trial, False)) + system_length > rule["maxChars"]:
            if not group:
                raise ValueError("AI_SYNTHESIS_TOO_LARGE")
            groups.append(group)
            group = [item]
            if len(_synthesis_payload(prepared, group, False)) + system_length > rule["maxChars"]:
                raise ValueError("AI_SYNTHESIS_TOO_LARGE")
        else:
            group = trial
    if group:
        groups.append(group)
    if len(groups) == len(items) and len(items) > 1:
        raise ValueError("AI_SYNTHESIS_TOO_LARGE")
    return groups


def _call_api(prepared, config, stop, log=print, coverage=None):
    preview = prepared["preview"]
    if not preview["canUseAI"]:
        raise ValueError("AI_PLANNING_FAILED")
    coverage = coverage if coverage is not None else {}
    items = []
    for batch in preview["batches"]:
        _cancel(stop)
        log(f"AI 分析批次 {batch['index']}/{len(preview['batches'])}：完整处理 {batch['messageCount']} 条文字消息")
        coverage["attemptedBatchCount"] = coverage.get("attemptedBatchCount", 0) + 1
        coverage["attemptedTextMessageCount"] = coverage.get("attemptedTextMessageCount", 0) + batch["messageCount"]
        # This means submission was attempted, not confirmed provider receipt.
        # Even a failed response can follow a successful upload of the text.
        coverage["sentMessageCount"] = coverage["attemptedTextMessageCount"]
        raw = _request_json(batch["systemPrompt"], batch["payloadText"], config, stop,
                            1800 if len(preview["batches"]) > 1 else 3000)
        allowed = set(batch["messageIds"])
        persons = {prepared["_messagesById"][mid]["participantId"] for mid in allowed}
        result = _validate_ai(raw, prepared, allowed, persons, partial=len(preview["batches"]) > 1)
        coverage["completedBatchCount"] = coverage.get("completedBatchCount", 0) + 1
        coverage["analyzedTextMessageCount"] = coverage.get("analyzedTextMessageCount", 0) + batch["messageCount"]
        items.append({"firstBatch": batch["index"], "lastBatch": batch["index"],
                      "coverageMessageCount": batch["messageCount"], "report": result,
                      "_citedIds": _cited_ids(result), "_people": persons})
    if len(items) == 1:
        return items[0]["report"]
    level = 0
    while len(items) > 1:
        _cancel(stop)
        groups = _synthesis_groups(prepared, items)
        next_items, level = [], level + 1
        final = len(groups) == 1
        for group_index, group in enumerate(groups, 1):
            _cancel(stop)
            if len(group) == 1 and not final:
                next_items.append(group[0])
                continue
            log(f"正在综合第 {level} 层 {group_index}/{len(groups)} 组已校验结果")
            system = preview["synthesis"]["systemPrompt" if final else "intermediateSystemPrompt"]
            payload = _synthesis_payload(prepared, group, final)
            if len(system) + len(payload) > preview["synthesis"]["maxChars"]:
                raise ValueError("AI_SYNTHESIS_TOO_LARGE")
            raw = _request_json(system, payload, config, stop, 3000 if final else 1800)
            cited = set().union(*(item["_citedIds"] for item in group))
            persons = set().union(*(item["_people"] for item in group))
            result = _validate_ai(raw, prepared, cited, persons, partial=not final,
                                  source_results=[item["report"] for item in group])
            coverage["synthesisCallCount"] = coverage.get("synthesisCallCount", 0) + 1
            next_items.append({"firstBatch": group[0]["firstBatch"], "lastBatch": group[-1]["lastBatch"],
                               "coverageMessageCount": sum(item["coverageMessageCount"] for item in group),
                               "report": result, "_citedIds": _cited_ids(result), "_people": persons})
        items = next_items
    if items[0]["coverageMessageCount"] != preview["coverage"]["validTextMessageCount"]:
        raise ValueError("AI_INCOMPLETE_COVERAGE")
    return items[0]["report"]


def _api_error(error):
    if isinstance(error, urllib.error.HTTPError):
        return f"API 返回 HTTP {error.code}；请检查接口、模型与密钥。已保留本地统计报告。"
    code = str(error)
    messages = {"AI_INVALID_JSON": "AI 返回的内容不是有效 JSON。",
                "AI_INVALID_SCHEMA": "AI 返回的报告字段不符合格式要求。",
                "AI_INVALID_EVIDENCE": "AI 的引用不存在、归属错误或未覆盖所述双方，证据校验未通过。",
                "AI_UNSUPPORTED_SCOPE": "AI 的结论超出了档案覆盖范围或时间精度。",
                "AI_RESPONSE_TOO_LARGE": "AI 返回内容超过安全大小上限。",
                "AI_SUMMARY_TOO_LARGE": "AI 批次摘要过长，无法在有界请求中完整综合。",
                "AI_SYNTHESIS_TOO_LARGE": "下级分析结果超出综合请求上限，未生成全量 AI 结论。",
                "AI_INCOMPLETE_COVERAGE": "AI 综合结果的消息覆盖范围不完整。",
                "AI_PLANNING_FAILED": "当前档案无法构建完整的双人 AI 分析计划。",
                "AI_UNSUPPORTED_DIAGNOSIS": "AI 返回了不受支持的诊断或关系评分。",
                "AI_SECRET_IN_OUTPUT": "AI 返回内容含有密钥，已丢弃该内容。",
                "AI_VERBATIM_OUTPUT": "AI 回显了较长的连续消息原文，已丢弃该内容。",
                "AI_INVALID_PSYCHOLOGY": "AI 使用了未配置的心理学理论、维度或不受支持的解释强度。",
                "AI_REDIRECT_BLOCKED": "API 要求重定向；为保护密钥已阻止跳转。",
                "AI_SAMPLE_ONE_SIDED": "发送样本未包含双方文字，无法进行有证据的双人 AI 形象分析。"}
    # Never expose arbitrary exception messages: a provider can echo a key.
    return messages.get(code, "API 请求失败或超时，请检查网络与接口配置。") + " 已生成本地统计报告。"


def analyze_prepared(prepared, api_config=None, log=print, stop=None):
    if not isinstance(prepared, dict) or prepared.get("_preparedVersion") != 1:
        raise ValueError("请先准备并检查分析预览")
    _cancel(stop)
    preview = prepared["preview"]
    if prepared.get("_localOnly") and api_config is not None:
        raise ValueError("离线任务不能发送到 AI 服务，请重新预览发送内容")
    log("正在本机统计情感表达")
    sentiment = analyze_sentiment(preview["sample"], preview["participants"], check_cancel=lambda: _cancel(stop))
    _cancel(stop)
    local = local_analysis(prepared, sentiment)
    coverage = {**preview["coverage"], "sentMessageCount": 0, "analyzedTextMessageCount": 0,
                "attemptedTextMessageCount": 0, "attemptedBatchCount": 0,
                "completedBatchCount": 0, "synthesisCallCount": 0, "aiSucceeded": False, "status": "not_requested"}
    status, mode = {"state": "not_requested", "model": None, "error": None}, "local"
    if api_config is not None:
        config = validate_api_config(api_config)
        status["model"] = config["model"]
        log(f"准备全量 AI 分析：{coverage['validTextMessageCount']} 条有效文字，共 {coverage['batchCount']} 个批次")
        try:
            local = _call_api(prepared, config, stop, log, coverage)
            status["state"], mode = "succeeded", "ai"
            coverage["aiSucceeded"], coverage["status"] = True, "succeeded"
            log("全部有效文字批次及综合结果已校验，正在生成报告")
        except Cancelled:
            raise
        except Exception as error:
            status["state"], status["error"] = "failed", _api_error(error)
            coverage["status"] = "failed"
            status["error"] = f"全量 AI 分析未完成（已校验 {coverage['completedBatchCount']}/{coverage['batchCount']} 个批次）。" + status["error"]
            log(status["error"])
        finally:
            # The server owns the caller config; this local normalized copy is
            # never added to the prepared job or public report.
            config["apiKey"] = ""
    _cancel(stop)
    limitations = ["分析仅适用于这份导出记录；完整历史、线下互动和双方感受未知。",
                   "人物刻画描述文字行为，不是心理诊断、人格标签或关系评分。",
                   "消息量和发言间隔不能直接衡量关系好坏。段首不代表真实发起者，无法据此判断谁更主动。",
                   "本地统计使用 UTC+08:00；星期统计以周一为第一天。间隔只统计同一段内的相邻换人，不能据此确认回复关系或实际用时。",
                   "语音转写可能出错；图片、音频、视频及文件正文未参与分析。",
                   "脱敏为尽力处理，特殊事件、第三方姓名及地点可能仍可识别个人。"]
    if mode == "ai":
        limitations.append("档案内所选日期的有效文字按时间分批处理，综合只使用经校验的下级结果。消息 ID 校验确认来源存在，不证明解释正确。")
    else:
        limitations.append("本地模式使用描述性统计和词句规则，未标记不等于情感中性。")
        limitations.append("本地词句候选使用公开的关键词规则，可能遗漏、误匹配或包含否定、引用；词句出现不代表真实态度。")
    limitations.extend(archive_limitations(preview["quality"]))
    if preview["quality"]["invalidTimes"]:
        limitations.append(f"已排除 {preview['quality']['invalidTimes']} 条时间无效的消息。")
    if preview["quality"]["identityFromNames"] and not preview["quality"].get("identitySource"):
        limitations.append("部分发送者依据显示名识别；改名、重名可能影响身份归属。")
    if preview.get("planningError"):
        limitations.append(preview["planningError"])
    cited = _cited_ids(local)
    evidence = [message for message in preview["sample"] if message["id"] in cited]
    # The preparation preview intentionally has all outgoing texts. A report
    # must not silently become another copy of the entire private conversation.
    report_preview = {key: preview[key] for key in ("relationship", "relationshipLabel", "redaction", "limits", "coverage", "planningError")}
    direction = selected_self_role(preview["relationship"], preview.get("selfRole", ""))
    if direction:
        report_preview.update(direction.fields())
    report = {"schemaVersion": 2, "sentiment": {k: v for k, v in sentiment.items() if k != "evidenceIds"}, "relationship": preview["relationship"], "relationshipLabel": preview["relationshipLabel"],
              "mode": mode, "generatedAt": dt.datetime.now(TZ).isoformat(), "participants": preview["participants"],
              "analysisRequirements": preview.get("customPrompt", ""),
              "frameworkProfile": prepared.get("_frameworkProfile", preview.get("frameworkProfile")),
              "stats": preview["stats"], "quality": preview["quality"], "preview": report_preview, "coverage": coverage,
              **local, "evidence": evidence, "aiStatus": status, "limitations": limitations,
              **(direction.fields() if direction else {})}
    log("关系分析完成")
    return report
