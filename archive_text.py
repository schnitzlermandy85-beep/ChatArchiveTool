"""Stream human-readable copies of a completed local chatarchive/1 archive."""
from __future__ import annotations

import csv
import datetime as dt
import errno
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile
import unicodedata

from core import Cancelled


_TZ = dt.timezone(dt.timedelta(hours=8))
_HEADERS = ("时间（北京时间）", "发送者", "内容", "语音转写")
_PLACEHOLDERS = {
    "audio": "[语音]", "voice": "[语音]", "image": "[图片]", "video": "[视频]",
    "sticker": "[表情包]", "file": "[文件]", "reply": "[引用回复]", "qqemoji": "[QQ 表情]",
}


def _time(message):
    value = message.get("time")
    if isinstance(value, str):
        try:
            when = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            if not when.tzinfo:
                when = when.replace(tzinfo=_TZ)
            return when.astimezone(_TZ).isoformat(" ", timespec="seconds")[:19]
        except (ValueError, OverflowError):
            pass
    stamp = message.get("timestamp")
    if not isinstance(stamp, bool):
        try:
            seconds = float(stamp)
            if abs(seconds) >= 1e11:
                seconds /= 1000
            return dt.datetime.fromtimestamp(seconds, _TZ).isoformat(" ", timespec="seconds")[:19]
        except (ValueError, TypeError, OverflowError, OSError):
            pass
    return "时间未知"


def _text(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError
    return value.replace("\x00", "�")


def _row(message):
    if not isinstance(message, dict) or not any(key in message for key in ("text", "parts", "voiceText", "analysisText")):
        raise ValueError
    sender = message.get("sender") or {}
    parts = message.get("parts") or []
    if not isinstance(sender, dict) or not isinstance(parts, list) or not all(isinstance(p, dict) for p in parts):
        raise ValueError
    name = sender.get("name") or sender.get("nickName") or sender.get("nickname") or sender.get("remark")
    name = " ".join(_text(name).split()) or ("我" if sender.get("isSelf") else "未知发送者")
    if message.get("system") is True:
        name = "系统"

    text = _text(message.get("text"))
    voice = _text(message.get("voiceText"))
    # Some older archives store individual display fragments only. Preserve
    # their order without duplicating the canonical text or its transcript.
    fragments = "".join(_text(p.get("text")) for p in parts if p.get("type") == "text")
    use_parts = not text or text == fragments
    body = [] if use_parts else [text]
    transcripts = []
    for part in parts:
        kind = part.get("type")
        if kind == "text":
            if use_parts:
                body.append(_text(part.get("text")))
        elif kind == "qqemoji":
            body.append(_text(part.get("text")) or _PLACEHOLDERS[kind])
        else:
            body.append(_PLACEHOLDERS.get(kind, "[其他消息]"))
        if not voice and kind in ("audio", "voice"):
            transcript = part.get("transcription")
            if isinstance(transcript, dict) and transcript.get("status") in (None, "完成"):
                transcripts.append(_text(transcript.get("text")))
    voice = voice or "\n".join(filter(None, transcripts))
    content = "".join(body)
    if not content:
        content = "[语音]" if voice else _text(message.get("analysisText")) or "[其他消息]"
    return _time(message), name, content, voice


def _safe_cell(value):
    # Quoting alone protects delimiters but does not prevent formula parsing.
    for char in value:
        if char in "=+-@＝＋－＠\t\r\n":
            return "'" + value
        if not (char.isspace() or unicodedata.category(char) in ("Cf", "Cc")):
            break
    return value


def _check(stop):
    if stop is not None and stop.is_set():
        raise Cancelled("已停止另存聊天记录")


def _write(source, output, fmt, stop):
    writer = csv.writer(output, quoting=csv.QUOTE_ALL) if fmt == "csv" else None
    if writer:
        writer.writerow(_HEADERS)
    else:
        output.write("聊天记录（北京时间）\n\n")
    count = 0
    for line, raw in enumerate(source, 1):
        _check(stop)
        if not raw.strip():
            continue
        try:
            row = _row(json.loads(raw.decode("utf-8-sig")))
            if writer:
                writer.writerow(map(_safe_cell, row))
            else:
                when, name, content, voice = row
                output.write(f"[{when}] {name}\n{content}\n")
                if voice:
                    output.write(f"语音转写　{voice}\n")
                output.write("\n")
        except (ValueError, TypeError, RecursionError):
            raise ValueError(f"档案第 {line} 行消息格式无效，请检查统一档案") from None
        count += 1
    if not count:
        raise ValueError("档案中没有可以另存的消息")
    return count


def _publish(temp, fmt):
    # POSIX rename can replace a destination. Link the finished inode instead.
    # On Windows rename itself fails if the destination already exists.
    stamp = dt.datetime.now(_TZ).strftime("%Y%m%d-%H%M%S")
    for _ in range(10):
        filename = f"聊天记录-{stamp}-{secrets.token_hex(4)}.{fmt}"
        try:
            if os.name == "nt":
                os.rename(temp, temp.with_name(filename))
            else:
                os.link(temp, temp.with_name(filename))
            return filename
        except FileExistsError:
            continue
    raise ValueError("另存文件名冲突，请重试")


def export_text(archive, format, stop=None):
    """Write to the selected archive directory only. Return no absolute path."""
    if format not in ("txt", "csv"):
        raise ValueError("仅支持 txt 或 csv 格式")
    _check(stop)
    root = Path(archive)
    path = root / "messages.jsonl"
    if (root.is_symlink() or (hasattr(root, "is_junction") and root.is_junction())
            or not root.is_dir() or path.is_symlink() or not path.is_file()):
        raise ValueError("请选择完整的本机档案，消息文件和档案目录不能是符号链接")
    before = path.lstat()

    def open_regular(name, flags):
        return os.open(name, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))

    temp = None
    try:
        with open(path, "rb", opener=open_regular) as source:
            opened = os.fstat(source.fileno())
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(before, opened):
                raise ValueError("消息文件已更换，请重新选择档案")
            # NamedTemporaryFile uses exclusive creation with mode 0600 on POSIX.
            with tempfile.NamedTemporaryFile(
                dir=root, prefix=".chat-export-", suffix=".tmp", delete=False,
                mode="w", encoding="utf-8-sig" if format == "csv" else "utf-8", newline="",
            ) as output:
                temp = Path(output.name)
                count = _write(source, output, format, stop)
                output.flush()
                os.fsync(output.fileno())
            current = path.lstat()
            if (not os.path.samestat(opened, current) or opened.st_size != current.st_size
                    or opened.st_mtime_ns != current.st_mtime_ns):
                raise ValueError("档案正在更新，请等待归档完成后重试")
        _check(stop)
        filename = _publish(temp, format)
        if os.name == "nt":
            temp = None  # rename has already removed the temporary entry.
        return {"filename": filename, "count": count}
    except OSError as error:
        if error.errno == errno.ENOSPC:
            raise OSError("磁盘可用空间不足，请清理空间后重试") from None
        if error.errno == getattr(errno, "ENOTSUP", -1):
            raise OSError("当前磁盘不支持安全另存，请将档案移至本机磁盘后重试") from None
        raise OSError("无法另存聊天记录，请检查档案完整性和目录读写权限") from None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
