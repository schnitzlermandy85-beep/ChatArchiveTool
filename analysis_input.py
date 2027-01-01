"""Read chatarchive/1 and QQChatExporter records without changing their source.

The public iterator emits an explicit allowlist of analysis fields.  Original
records, attachment locations, reply previews and resource metadata never leave
this module.  All archives are read in place; ZIP files are never extracted.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import math
import pathlib
import re
import zipfile
from collections.abc import Iterator


MAX_ARCHIVE_BYTES = 150 * 1024 * 1024
MAX_MANIFEST_BYTES = 2_000_000
MAX_LINE_CHARS = 2_000_000
_BEIJING = dt.timezone(dt.timedelta(hours=8))
# datetime.fromisoformat accepts a bare date by adding midnight. A message
# needs an explicit clock. Accept both basic and extended ISO representations.
_CLOCK = re.compile(r"^\d{4}(?:-?\d{2}-?\d{2}|-?W\d{2}-?\d)[ Tt]\d{2}:?\d{2}(?P<seconds>:?\d{2})?")


def message_time(row, *, timestamp_first=False):
    """Return an aware instant and the source precision, or (None, None).

    WeChat JSON normally supplies a Unix timestamp and a formatted display
    string. Other exports prioritize ISO time because legacy epoch units vary.
    Numeric zero is an unknown-time placeholder, not a 1970 conversation.
    """
    fields = ("timestamp", "time") if timestamp_first else ("time", "timestamp")
    for field in fields:
        value = row.get(field)
        if value is None or isinstance(value, bool):
            continue
        minute = row.get("timestampPrecision") == "minute" or row.get("timePrecision") == "minute"
        try:
            text = value.strip() if isinstance(value, str) else ""
            if text and (clock := _CLOCK.match(text)):
                instant = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
                if instant.tzinfo is None:
                    instant = instant.replace(tzinfo=_BEIJING)
                minute = minute or not clock["seconds"]
            elif field == "timestamp" or (timestamp_first and isinstance(value, (int, float))):
                # WeChat exports may put a numeric Unix instant in "time".
                epoch = float(value)
                if not epoch or not math.isfinite(epoch):
                    continue
                instant = dt.datetime.fromtimestamp(epoch / 1000 if abs(epoch) >= 1e11 else epoch, _BEIJING)
            else:
                continue
            # Reject extreme offsets that cannot be represented in report time.
            instant.astimezone(_BEIJING)
            return instant, "minute" if minute else "second"
        except (TypeError, ValueError, OverflowError, OSError):
            continue
    return None, None


def _read_json(path: pathlib.Path, limit=MAX_ARCHIVE_BYTES):
    if path.stat().st_size > limit:
        raise ValueError("消息档案或导出清单过大，请缩小导出日期范围")
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeError, ValueError):
        raise ValueError("所选文件不是有效的 UTF-8 JSON") from None


def _count(value, label):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(label + "必须是非负整数")
    return value


def _expected_count(manifest):
    stats = manifest.get("statistics")
    if isinstance(stats, dict) and "totalMessages" in stats:
        return _count(stats["totalMessages"], "导出清单消息数量")
    return _count(manifest.get("messageCount"), "导出清单消息数量")


_ACCOUNT_FIELDS = (("selfUid", "uid"), ("selfUin", "uin"))
_UNKNOWN_IDS = {"", "0", "-1", "unknown", "none", "null", "undefined", "未知", "未知发送者", "unknown sender"}


def _account(value):
    """Compare only like-for-like account fields, never nicknames or peer IDs."""
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        text = str(value).strip()
        if text.casefold() not in _UNKNOWN_IDS:
            return text
    return None


def _group_fields(item, *, message=False):
    # Message 'type' denotes content. It is not a session type.
    for key in (("chatType", "chat_type") if message else ("type", "chatType", "chat_type")):
        kind = str(item.get(key, "")).strip().lower().replace("_", "").replace("-", "").replace(" ", "")
        if kind in ("group", "groupchat", "chatroom", "2", "群聊", "群组", "群", "聊天室"):
            return True
    if any(str(item.get(key, "")).strip().lower() in ("true", "1")
           for key in ("isGroup", "is_group", "isGroupChat", "group")):
        return True
    if any(_account(item.get(key)) for key in ("groupCode", "groupId", "group_id", "chatroomId")):
        return True
    addresses = ("peerUid", "peerId", "chat_username", "chatUsername", "talker", "username", "chatId")
    if not message:
        addresses += ("id", "uid", "wxid")
    return any(str(item.get(key, "")).strip().lower().endswith("@chatroom") for key in addresses)


def group_signal(raw, *, message=False):
    return (_group_fields(raw, message=message)
            or any(isinstance(raw.get(k), dict) and _group_fields(raw[k]) for k in ("peer", "chat", "chatInfo")))


def chat_metadata(manifest, *, group_chat=False):
    """Preserve explicit hints across both QQ export paths and WeChat JSON."""
    sources = [manifest.get(k) for k in ("chat", "chatInfo") if manifest.get(k) is not None]
    if not all(isinstance(s, dict) for s in sources):
        raise ValueError("导出清单的会话信息格式无效")
    sources.append(manifest)
    sources += [source["peer"] for source in sources if isinstance(source.get("peer"), dict)]
    chat = {}
    for source in sources:
        for key in ("type", "chatType", "chat_type"):
            if key in source and isinstance(source[key], (int, str)):
                chat.setdefault("type" if key == "chat_type" else key, source[key])
        for hint, _ in _ACCOUNT_FIELDS:
            value = _account(source.get(hint))
            if value is not None and chat.setdefault(hint, value) != value:
                chat["selfConflict"] = True
        if source.get("selfConflict") is True:
            chat["selfConflict"] = True
        if group_chat or _group_fields(source):
            chat["type"] = "group"
    return chat


class IdentityCheck:
    """Accumulate flags as rows stream past. A group indication cannot be undone."""

    def __init__(self, chat):
        self.chat = chat
        self.flags = {}

    def observe(self, raw, sender, system=False):
        if self.chat.get("type") != "group":
            if (group_signal(raw, message=True)
                    or any(str(sender.get(k, "")).lower().endswith("@chatroom") for k in ("uid", "wxid"))):
                self.chat["type"] = "group"
        if system:
            return
        for hint, _ in _ACCOUNT_FIELDS:
            value = _account(raw.get(hint))
            if value is not None and self.chat.setdefault(hint, value) != value:
                self.chat["selfConflict"] = True
        if sender.get("selfConflict") is True:
            self.chat["selfConflict"] = True
        if len(self.flags) > 2:
            return
        key = sender_key(sender)
        if not key:
            return
        flags = self.flags.setdefault(key, set())
        if len(self.flags) > 2:
            self.chat["type"] = "group"
        if isinstance(sender.get("isSelf"), bool):
            flags.add(sender["isSelf"])
            if len(flags) > 1 or sum(True in f for f in self.flags.values()) > 1:
                self.chat["selfConflict"] = True


def sender_key(sender):
    for field in ("id", "uid", "userId", "wxid", "uin", "qq"):
        if value := _account(sender.get(field)):
            return value
    name = str(sender.get("name") or "").strip()
    if name.casefold() not in _UNKNOWN_IDS and not name.startswith("未知"):
        return "name:" + name
    return None


def visible_capture_counts(metadata: dict) -> dict:
    """Allow only typed counters from an explicitly visible selection."""
    if metadata.get("historyCompleteness") != "visible_messages_only":
        return {}
    counts = {}
    if "visibleScreenCount" in metadata or "overlapRows" in metadata:
        screens, overlap = metadata.get("visibleScreenCount"), metadata.get("overlapRows")
        # Each join needs at least two matching rows. An invalid pair also
        # leaves the unit of skippedRows ambiguous (rows or observations).
        if not (type(screens) is int and 2 <= screens <= 20
                and type(overlap) is int and 2 * (screens - 1) <= overlap <= 80_000):
            return {}
        counts.update(visibleScreenCount=screens, overlapRows=overlap)
    skipped = metadata.get("skippedRows")
    if type(skipped) is int and 0 <= skipped < 2**63:
        counts["skippedRows"] = skipped
    return counts


def visible_capture_note(quality: dict, *, group=False) -> str:
    counts = visible_capture_counts(quality)
    skipped = counts.get("skippedRows")
    if screens := counts.get("visibleScreenCount"):
        note = f"手动选取 {screens} 屏，已去掉 {counts['overlapRows']:,} 条重叠记录。"
        if skipped:
            note += f"另有 {skipped:,} 次未能核对，同一行跨屏出现时可能重复计入。该次数不计入消息总数。"
        return note
    if not skipped:
        return ""
    if group:
        return f"另有 {skipped:,} 行无法核对，已跳过。"
    return f"采集时另有 {skipped:,} 行未能核对昵称、时间或正文，未计入档案消息量。"


def _meta(manifest, source, source_format):
    chat = chat_metadata(manifest)
    result = {"sourceFormat": source_format,
              "platform": str(manifest.get("platform") or "QQ"),
              "sourceName": "聊天统一档案" if source_format == "chatarchive/1" else "QQChatExporter",
              "sourcePath": str(source), "archivePath": str(source.parent),
              "expectedMessageCount": _expected_count(manifest),
              "chat": chat, "fileCount": 1}
    completeness = manifest.get("historyCompleteness")
    if completeness in ("unknown", "complete", "partial", "unverified", "screenshots_only",
                        "selected_messages_only", "visible_messages_only"):
        result["historyCompleteness"] = completeness
    # Only carry typed provenance flags. The raw warnings, attachment names
    # and sender mappings may contain private information.
    if manifest.get("identitySource") == "user_confirmed_display_name":
        result["identitySource"] = "user_confirmed_display_name"
    if manifest.get("timestampPrecision") == "minute" or completeness == "visible_messages_only":
        result["timestampPrecision"] = "minute"
    if completeness == "visible_messages_only":
        # Seeing two speakers in a window is not evidence of a private chat.
        # A user-applied nickname mapping is required even for two named rows.
        result["analysisEligible"] = (chat.get("type") == "private"
                                      and manifest.get("analysisEligible") is True
                                      and result.get("identitySource") == "user_confirmed_display_name")
        if manifest.get("timestampPrecision") == "second":
            result["timestampPrecision"] = "second"
        result.update(visible_capture_counts(manifest))
    if isinstance(manifest.get("mediaProvided"), bool):
        result["mediaProvided"] = manifest["mediaProvided"]
    return result


def limited_history(quality: dict) -> bool:
    """True only when the source explicitly declares a subset of the conversation."""
    return isinstance(quality, dict) and quality.get("historyCompleteness") in (
        "partial", "selected_messages_only", "screenshots_only", "visible_messages_only",
    )


def archive_limitations(quality: dict) -> list[str]:
    """Describe the archive, separately from how many of its rows were analyzed."""
    notes = []
    scope = quality.get("historyCompleteness")
    if scope == "selected_messages_only":
        notes.append("档案仅包含选中的消息，未覆盖完整历史。会话起点和回复间隔可能受选取范围影响。")
    elif scope == "visible_messages_only":
        notes.append("仅分析 Mac 客户端采集时可见且时间有效的消息选段，未覆盖完整历史。未采集媒体文件，选段之外的上下文可能缺失。")
        if quality.get("analysisEligible") is False:
            notes.append("此选段尚未确认双人私聊和显示昵称，不能生成双人报告。")
        if note := visible_capture_note(quality):
            notes.append(note)
    elif scope == "screenshots_only":
        notes.append("仅包含所选截图。文字识别、时间和发送者标记可能有误，截图之间可能漏记或重复。")
    elif scope == "partial":
        notes.append("导出记录不完整，不能据此推断完整聊天历史。")
    if quality.get("identitySource") == "user_confirmed_display_name" and quality.get("analysisEligible") is not False:
        notes.append("双方身份由用户按显示昵称手工确认，未经账号 ID 核验，重名或改名可能影响归属。")
    if scope == "visible_messages_only" and quality.get("timestampPrecision") == "second":
        notes.append("客户端显示时间精确到秒。可见记录之间可能漏掉其他消息，间隔不能证明实际回复用时。")
    elif scope == "visible_messages_only":
        notes.append("客户端显示时间仅精确到分钟。同一分钟内无法判定实际回复用时，不能将相同时间标记解释为即时回复。")
    elif scope == "selected_messages_only" and quality.get("timestampPrecision") == "minute":
        notes.append("原始时间精确到分钟，按导入设备的本地时区解释。同一分钟内无法判定实际回复用时。")
    elif quality.get("timestampPrecision") == "minute":
        notes.append("记录中有时间仅精确到分钟，统计时统一按分钟计算。同一分钟内无法判定实际回复用时。")
    if quality.get("platform") == "QQ" and quality.get("mediaProvided") is False:
        notes.append("QQ 未提供媒体 ZIP。附件仅按消息类型计数，文字分析只使用消息正文和已有语音转写。")
    return notes


def _relative_name(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("分块清单缺少文件路径")
    # Reject Windows drives, UNC paths, traversal and non-file entries before
    # resolution, including when a ZIP is opened on a different OS.
    value = value.replace("\\", "/")
    path = pathlib.PurePosixPath(value)
    if path.is_absolute() or ":" in value or "\x00" in value or ".." in path.parts:
        raise ValueError("分块清单包含非法文件路径")
    if not path.parts or value.endswith("/"):
        raise ValueError("分块清单包含非法文件路径")
    return path.as_posix()


def _chunks(manifest):
    chunked = manifest.get("chunked")
    if not isinstance(chunked, dict) or not isinstance(chunked.get("chunks"), list):
        raise ValueError("所选文件夹缺少有效的 QQChatExporter 分块清单")
    if str(chunked.get("format") or "jsonl").lower() != "jsonl":
        raise ValueError("当前关系分析支持 QQChatExporter 的 JSONL 分块格式")
    chunks = chunked["chunks"]
    if not chunks:
        raise ValueError("导出分块清单为空")
    if not all(isinstance(chunk, dict) for chunk in chunks):
        raise ValueError("导出分块清单格式无效")
    indexed = ["index" in chunk for chunk in chunks]
    if any(indexed) and not all(indexed):
        raise ValueError("导出分块清单的顺序索引不完整")
    if all(indexed):
        indices = [_count(chunk["index"], "分块顺序索引") for chunk in chunks]
        if any(index is None for index in indices):
            raise ValueError("导出分块清单的顺序索引无效")
        if len(set(indices)) != len(indices):
            raise ValueError("导出分块清单存在重复顺序索引")
        chunks = sorted(chunks, key=lambda chunk: chunk["index"])
    result, seen = [], set()
    for chunk in chunks:
        name = _relative_name(chunk.get("relativePath"))
        if pathlib.PurePosixPath(name).suffix.lower() != ".jsonl":
            raise ValueError("分块清单需要指向 JSONL 消息文件")
        if name.casefold() in seen:
            raise ValueError("导出分块清单包含重复文件")
        seen.add(name.casefold())
        result.append((name, _count(chunk.get("count"), "分块消息数量")))
    return result


def normalize_sender(raw, chat):
    original = raw.get("sender")
    if original is None:
        original = {}
    if not isinstance(original, dict):
        raise ValueError("消息发送者字段格式无效")
    result = {key: original[key] for key in
              ("id", "uid", "userId", "wxid", "uin", "qq", "resolutionStatus")
              if key in original and isinstance(original[key], (str, int)) and not isinstance(original[key], bool)}
    name = original.get("name") or original.get("nickName") or original.get("nickname") or original.get("remark")
    if isinstance(name, str):
        result["name"] = name
    flags = {obj[key] for obj in (original, raw) for key in ("isSelf", "is_self")
             if isinstance(obj.get(key), bool)}
    for hint, field in _ACCOUNT_FIELDS:
        sender_id = _account(result.get(field))
        if sender_id is not None:
            for source in (chat, raw):
                account = _account(source.get(hint))
                if account is not None:
                    flags.add(account == sender_id)
    if len(flags) > 1 or original.get("selfConflict") is True:
        result["selfConflict"] = True
    elif (flags and not chat.get("selfConflict") and sender_key(result)
          and str(result.get("resolutionStatus") or "").strip().lower() in ("", "resolved")):
        result["isSelf"] = flags.pop()
    return result


def _string(value, label):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(label + "应为文字，不能直接分析未知结构化内容")
    return value


_REPLY_IDS = ("replyToId", "replyToMessageId", "reply_to_id", "reply_to_message_id",
              "replyMsgId", "referencedMessageId", "reply_to_server_id")
_REPLY_UIDS = ("replyToUid", "reply_to_uid", "replySenderUid", "referencedSenderUid",
               "reply_to_username")
_REPLY_OBJECTS = ("reply", "replyTo", "reply_to", "quote", "refermsg")


def reply_target(raw):
    """Local linkage only. None = no reply, {} = reply without a unique target.

    Look one level into an explicit reply, never into a quoted message's own
    content, mentions, resource IDs, display names or the previous message.
    """
    if raw.get("replyUnresolved") is True:
        return {}
    ids, users = set(), set()
    marked = False

    def collect(source, fields, values):
        nonlocal marked
        for field in fields:
            value = source.get(field)
            if value is None or value == "":
                continue
            key = _account(value)
            if key and len(key) <= 256 and not any(char.isspace() for char in key):
                marked = True
                values.add(key)

    def target(obj, *, nested=False):
        nonlocal marked
        marked = True
        if not isinstance(obj, dict):
            return
        collect(obj, _REPLY_IDS + ("messageId", "msgId", "targetMessageId", "sourceMsgId",
                                  "replayMsgId", "server_id", "svrid"), ids)
        # Only a nested message object has a message "id". Element IDs
        # identify the part itself and must not be treated as message IDs.
        if nested:
            collect(obj, ("id",), ids)
        collect(obj, _REPLY_UIDS + ("senderUid", "sender_uid", "targetUid",
                                    "sender_username", "chatusr"), users)
        if isinstance(obj.get("sender"), dict):
            collect(obj["sender"], ("uid", "wxid"), users)
        # In a WeChat group fromusr may be the room, chatusr is the member.
        if not str(obj.get("fromusr", "")).lower().endswith("@chatroom"):
            collect(obj, ("fromusr",), users)

    content = raw.get("content")
    for source in (raw, content) if isinstance(content, dict) else (raw,):
        collect(source, _REPLY_IDS, ids)
        collect(source, _REPLY_UIDS, users)
        for key in _REPLY_OBJECTS:
            if isinstance(source.get(key), dict):
                target(source[key], nested=True)
        for field in ("elements", "parts"):
            elements = source.get(field)
            if not isinstance(elements, list):
                continue
            for element in elements:
                if isinstance(element, dict) and element.get("type") in ("reply", "quote"):
                    target(element)
                    if isinstance(element.get("data"), dict):
                        target(element["data"])
    if not marked:
        return None
    if len(ids) > 1 or len(users) > 1:
        return {}
    result = {}
    if ids:
        result["replyToId"] = ids.pop()
    if users:
        result["replyToUid"] = users.pop()
    return result


def _transcript(raw, content, elements):
    candidates = []
    if "voiceText" in raw:
        candidates.append(_string(raw.get("voiceText"), "语音转写"))
    prior = raw.get("voiceTranscription")
    if isinstance(prior, dict):
        # A failed or pending transcription must not become a quoted utterance.
        status = str(prior.get("status") or "").strip().lower()
        if status not in ("失败", "未转写", "处理中", "缺失音频", "failed", "error", "pending"):
            candidates.append(_string(prior.get("text"), "语音转写"))
    elif isinstance(prior, str):
        candidates.append(prior)
    elif prior is not None:
        raise ValueError("导出的语音转写格式无效")
    if isinstance(content, dict) and "voiceTranscript" in content:
        candidates.append(_string(content.get("voiceTranscript"), "语音转写"))
    for element in elements:
        if element.get("type") not in ("audio", "voice"):
            continue
        data = element.get("data") or {}
        for key in ("voiceTranscript", "transcript"):
            if key in data:
                value = data[key]
                if isinstance(value, dict):
                    value = value.get("text")
                candidates.append(_string(value, "语音转写"))
    unique = []
    for candidate in candidates:
        candidate = candidate.strip()
        if candidate and candidate not in unique:
            unique.append(candidate)
    return "\n".join(unique)


def normalize_analysis_message(raw, chat=None):
    """Normalize one record without treating quoted or media labels as speech."""
    if not isinstance(raw, dict) or raw.get("id") is None:
        raise ValueError("消息记录缺少消息 ID，请选择结构化 JSON／JSONL 档案")
    if not isinstance(raw["id"], (str, int)) or isinstance(raw["id"], bool):
        raise ValueError("消息 ID 格式无效")
    content = raw.get("content")
    parts, elements = [], []
    if content is not None and not isinstance(content, (dict, str)):
        raise ValueError("未知的消息内容格式，请选择 QQChatExporter 的 JSON／JSONL 导出")
    if isinstance(content, dict) and "elements" in content:
        elements = content["elements"]
        if not isinstance(elements, list):
            raise ValueError("消息 content.elements 必须是列表")
        for element in elements:
            if not isinstance(element, dict) or not isinstance(element.get("type"), str):
                raise ValueError("消息内容元素格式无效")
            if element.get("data") is not None and not isinstance(element.get("data"), dict):
                raise ValueError("消息内容元素 data 格式无效")
            kind = element["type"]
            if kind == "image" and (element.get("data") or {}).get("subType") == "sticker":
                kind = "sticker"
            if kind in ("face", "emoji", "marketface", "market_face"):
                kind = "qqemoji"
            parts.append({"type": kind})
    elif isinstance(raw.get("parts"), list):
        parts = [{"type": part["type"] if isinstance(part.get("type"), str) and part["type"] else "other"}
                 for part in raw["parts"] if isinstance(part, dict)]

    target = reply_target(raw)
    for part in parts:
        if part["type"] == "quote":
            part["type"] = "reply"
    if target is not None and not any(part["type"] == "reply" for part in parts):
        parts.append({"type": "reply"})
    normalized = any(key in raw for key in ("analysisText", "text", "voiceText"))
    # QCE may accompany explicit elements with a flattened string containing
    # the quoted preview. Only direct text elements are the author's words.
    if target is not None and isinstance(content, dict) and "elements" in content:
        normalized = False
    if normalized:
        text = _string(raw.get("text"), "消息正文")
        voice = _transcript(raw, content, elements)
        analysis = None if target is not None and "text" in raw else raw.get("analysisText")
        analysis = _string(analysis, "分析正文") if analysis is not None else "\n".join(value for value in (text, voice) if value).strip()
    else:
        utterances = []
        for element in elements:
            if element["type"] == "text":
                data = element.get("data") or {}
                utterances.append(_string(data.get("text", data.get("content")), "消息正文"))
        text = "".join(utterances)
        # Older QCE JSON may omit elements for a known plain-text message.
        # Existing elements (even []) are authoritative: content.text may be a
        # synthetic '[图片]' label, a quoted message or a resource description.
        if isinstance(content, dict) and "elements" not in content:
            if content and "text" not in content:
                raise ValueError("未知的结构化消息内容，请选择含 content.elements 的导出")
            if raw.get("type") == "text":
                text = _string(content.get("text"), "消息正文")
                if text:
                    parts.append({"type": "text"})
        elif isinstance(content, str):
            if raw.get("type") != "text":
                raise ValueError("无法判断文字内容来源，请使用 QQChatExporter 的结构化导出")
            text = content
            parts.append({"type": "text"})
        elif content is None:
            raise ValueError("消息缺少统一分析正文或 QQChatExporter 内容字段")
        voice = _transcript(raw, content, elements)
        analysis = "\n".join(value for value in (text, voice) if value).strip()
    minute = raw.get("timestampPrecision") == "minute" or raw.get("timePrecision") == "minute"
    return {"id": str(raw["id"]), "time": raw.get("time"),
            **({"timestampPrecision": "minute"} if minute else {}),
            "timestamp": raw.get("timestamp"), "sender": normalize_sender(raw, chat or {}),
            "system": raw.get("system") is True or raw.get("type") == "system",
            "analysisText": analysis, "text": text, "voiceText": voice, "parts": parts,
            **(target or {})}


def _jsonl(stream):
    for number, line in enumerate(stream, 1):
        if not line.strip():
            continue
        if len(line) > MAX_LINE_CHARS:
            raise ValueError(f"消息文件第 {number} 行过长，请检查档案格式")
        try:
            yield json.loads(line)
        except (UnicodeError, ValueError):
            raise ValueError(f"消息文件第 {number} 行不是有效 JSON") from None


def _validated(records, meta):
    count, seen = 0, set()
    check = IdentityCheck(meta["chat"])
    for raw in records:
        message = normalize_analysis_message(raw, meta.get("chat"))
        check.observe(raw, message["sender"], message["system"])
        if not message["id"] or message["id"] in seen:
            raise ValueError("档案存在空消息 ID 或重复消息 ID，无法可靠关联证据")
        seen.add(message["id"])
        count += 1
        if count > 500_000:
            raise ValueError("初级版本支持最多 50 万条消息，请缩小导出日期范围")
        yield message
    expected = meta.get("expectedMessageCount")
    if expected is not None and count != expected:
        raise ValueError("消息数量与导出清单不一致，请重新选择完整导出")
    meta["isGroup"] = meta["chat"].get("type") == "group"
    meta["selfConflict"] = meta["chat"].get("selfConflict", False)


def _folder_records(paths):
    for path, expected in paths:
        count = 0
        with path.open("r", encoding="utf-8-sig") as stream:
            for raw in _jsonl(stream):
                count += 1
                yield raw
        if expected is not None and count != expected:
            raise ValueError("分块消息数量与导出清单不一致，请重新选择完整导出")


def _zip_records(source, chunks):
    with zipfile.ZipFile(source) as archive:
        for name, expected in chunks:
            count = 0
            with archive.open(name) as binary:
                with io.TextIOWrapper(binary, encoding="utf-8-sig") as stream:
                    for raw in _jsonl(stream):
                        count += 1
                        yield raw
            if expected is not None and count != expected:
                raise ValueError("压缩包分块消息数量与导出清单不一致")


def _zip_input(source):
    try:
        with zipfile.ZipFile(source) as archive:
            entries = archive.infolist()
            names = [entry.filename for entry in entries]
            if len(set(names)) != len(names):
                raise ValueError("压缩包存在重复文件路径")
            # Reject suspicious members even though extraction is never used.
            for entry in entries:
                _relative_name(entry.filename.rstrip("/"))
            candidates = []
            for entry in entries:
                if not entry.filename.endswith("manifest.json") or entry.is_dir():
                    continue
                if entry.file_size > MAX_MANIFEST_BYTES:
                    raise ValueError("压缩包导出清单过大")
                try:
                    manifest = json.loads(archive.read(entry).decode("utf-8-sig"))
                except (UnicodeError, ValueError):
                    raise ValueError("压缩包导出清单不是有效 JSON") from None
                if isinstance(manifest, dict) and ("chunked" in manifest or manifest.get("format") == "chatarchive/1"):
                    candidates.append((entry.filename, manifest))
            if len(candidates) != 1:
                raise ValueError("压缩包应包含且仅包含一个聊天档案清单，请选择具体会话")
            manifest_name, manifest = candidates[0]
            prefix = manifest_name[:-len("manifest.json")]
            source_format = "chatarchive/1" if manifest.get("format") == "chatarchive/1" else "qce-zip"
            chunks = [(prefix + name, count) for name, count in _chunks(manifest)] if "chunked" in manifest else [(prefix + "messages.jsonl", None)]
            size = 0
            for name, _ in chunks:
                if name not in names or archive.getinfo(name).is_dir():
                    raise ValueError("压缩包缺少清单指定的消息分块")
                size += archive.getinfo(name).file_size
            if size > MAX_ARCHIVE_BYTES:
                raise ValueError("初级版本支持不超过 150 MB 的消息档案")
    except zipfile.BadZipFile:
        raise ValueError("所选文件不是完整的 ZIP 压缩包") from None
    meta = _meta(manifest, source, source_format)
    meta["fileCount"] = len(chunks)
    return source, _validated(_zip_records(source, chunks), meta), meta


def iter_analysis_input(path: str | pathlib.Path) -> tuple[pathlib.Path, Iterator[dict], dict]:
    """Return canonical source file, normalized iterator and local source metadata.

    Manifest/chunk paths are checked immediately. Record schemas, duplicates and
    message counts are verified as the single-use iterator is consumed. Only
    after exhaustion are metadata.isGroup and metadata.selfConflict final.
    """
    if not str(path or "").strip():
        raise ValueError("请选择统一档案或 QQChatExporter 的 JSON／JSONL／分块文件夹")
    selected = pathlib.Path(path).expanduser().resolve()
    if not selected.exists():
        raise ValueError("所选聊天档案不存在，请重新选择导出位置")
    source = selected
    if selected.is_dir():
        if (selected / "messages.jsonl").is_file():
            source = selected / "messages.jsonl"
        elif (selected / "manifest.json").is_file():
            source = selected / "manifest.json"
        else:
            raise ValueError("所选文件夹没有 messages.jsonl 或 QQChatExporter manifest.json")
    if not source.is_file():
        raise ValueError("请选择有效的聊天档案文件")
    if source.suffix.lower() == ".zip":
        return _zip_input(source)
    if source.suffix.lower() == ".jsonl":
        if source.stat().st_size > MAX_ARCHIVE_BYTES:
            raise ValueError("初级版本支持不超过 150 MB 的消息档案")
        manifest = {}
        adjacent = source.parent / "manifest.json"
        if adjacent.is_file() and source.name.lower() == "messages.jsonl":
            manifest = _read_json(adjacent, MAX_MANIFEST_BYTES)
            if not isinstance(manifest, dict):
                raise ValueError("导出清单必须是 JSON 对象")
        source_format = "chatarchive/1" if manifest.get("format") == "chatarchive/1" or source.name.lower() == "messages.jsonl" else "qce-jsonl"
        meta = _meta(manifest, source, source_format)
        return source, _validated(_folder_records([(source, None)]), meta), meta
    if source.suffix.lower() != ".json":
        raise ValueError("请选择 JSON、JSONL、ZIP 或含 manifest.json 的聊天导出文件夹")
    document = _read_json(source, MAX_MANIFEST_BYTES if source.name.lower() == "manifest.json" else MAX_ARCHIVE_BYTES)
    if not isinstance(document, dict):
        raise ValueError("所选 JSON 必须是包含 messages 或 chunked 的导出对象")
    if "chunked" in document:
        chunks = _chunks(document)
        paths = []
        size = 0
        for name, count in chunks:
            chunk = (source.parent / pathlib.PurePosixPath(name)).resolve()
            if not chunk.is_relative_to(source.parent.resolve()):
                raise ValueError("导出清单包含越界文件路径")
            if not chunk.is_file():
                raise ValueError("导出文件夹缺少清单指定的消息分块，请选择完整导出")
            size += chunk.stat().st_size
            paths.append((chunk, count))
        if size > MAX_ARCHIVE_BYTES:
            raise ValueError("初级版本支持不超过 150 MB 的消息档案")
        meta = _meta(document, source, "qce-chunked-jsonl")
        meta["fileCount"] = len(paths)
        return source, _validated(_folder_records(paths), meta), meta
    messages = document.get("messages")
    if not isinstance(messages, list):
        raise ValueError("所选 JSON 没有 messages 消息列表，请选择 QQChatExporter 结构化导出")
    meta = _meta(document, source, "qce-json")
    return source, _validated(iter(messages), meta), meta
