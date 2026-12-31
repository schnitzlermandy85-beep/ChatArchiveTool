"""Build a local QQ archive from structured messages without a media export."""
from __future__ import annotations

from collections import Counter
import datetime as dt
from pathlib import Path

from analysis_input import iter_analysis_input
from core import Cancelled, emojis, save_archive, write_json


_BEIJING = dt.timezone(dt.timedelta(hours=8))
_MEDIA = {'image': '图片', 'audio': '语音', 'video': '视频', 'file': '文件', 'sticker': '表情包'}
_NO_MEDIA = '未提供媒体 ZIP。仅导入消息和已有语音转写，图片、语音等附件保留为占位。'


def _viewer_time(message):
    """The viewer expects epoch milliseconds. Exporters may supply only ISO time or seconds."""
    value = message['time']
    if isinstance(value, str):
        try:
            stamp = dt.datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
            return stamp if stamp.tzinfo else stamp.replace(tzinfo=_BEIJING)
        except ValueError:
            pass
    value = message['timestamp']
    if isinstance(value, bool):
        return None
    try:
        epoch = float(value)
        return dt.datetime.fromtimestamp(epoch / 1000 if abs(epoch) >= 1e11 else epoch, _BEIJING)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _viewer_parts(message, attachments, stats, voices):
    # The shared reader already concatenated text and deduplicated transcripts.
    # Never treat a reply preview, attachment path or display label as speech.
    text, voice = message['text'], message['voiceText']
    kinds = ['audio' if p['type'] == 'voice' else p['type'] for p in message['parts']]
    if text and 'text' not in kinds:
        kinds.insert(0, 'text')
    if voice and 'audio' not in kinds:
        kinds.append('audio')
    parts = []
    for kind in kinds:
        if kind == 'text':
            if text:
                parts.append({'type': 'text', 'text': text})
                text = ''
        elif kind in _MEDIA:
            item = {'type': kind, 'filename': _MEDIA[kind] + '（未提供媒体 ZIP）',
                    'available': False, 'path': None, 'reason': '未提供媒体 ZIP'}
            stats[kind] += 1
            stats['missing_' + kind] += 1
            if kind == 'audio':
                status = '完成' if voice else '缺失音频'
                item['transcription'] = {'status': status, 'text': voice, 'origin': 'source'}
                voices[status] += 1
                voice = ''
            parts.append(item)
            attachments.append({'messageId': message['id'], **item})
        elif kind in ('qqemoji', 'reply'):
            parts.append({'type': kind, 'text': '[QQ 表情]' if kind == 'qqemoji' else '[引用回复]'})
            stats[kind] += 1
        else:
            parts.append({'type': 'text', 'text': '[其他消息]'})
    return parts or [{'type': 'text', 'text': message['analysisText'] or '[无可显示正文]'}]


def bundle_messages(source, dest, log=print, stop=None, *, group_chat=False):
    """Read QCE JSON, JSONL, chunked folders or structured ZIPs without extracting resources."""
    def check():
        if stop is not None and stop.is_set():
            raise Cancelled('已停止导入 QQ 消息')

    check()
    path, messages, meta = iter_analysis_input(source)
    dest = Path(dest).resolve()
    if path.parent == dest:
        raise ValueError('请使用独立的输出目录，避免覆盖原始消息或清单')
    if meta['platform'].lower() != 'qq':
        raise ValueError('请选择 QQChatExporter 的聊天记录，微信记录请从微信入口导入')
    log(_NO_MEDIA)
    records, attachments = [], []
    stats, voices = Counter(), Counter()
    for i, message in enumerate(messages, 1):
        check()
        stamp = _viewer_time(message)
        message['timestamp'] = round(stamp.timestamp() * 1000) if stamp else None
        message['time'] = stamp.isoformat() if stamp else None
        message['parts'] = _viewer_parts(message, attachments, stats, voices)
        message['emoji'] = emojis(message['text'])
        stats['unicodeEmoji'] += len(message['emoji'])
        records.append(message)
        if i % 100 == 0:
            log(f'已读取 QQ 消息 {i} 条')
    if not records:
        raise ValueError('没有找到 QQ 消息，请检查导出范围')
    check()
    dest.mkdir(parents=True, exist_ok=True)
    chat = meta['chat']
    if group_chat or meta.get('isGroup'):
        chat['type'] = 'group'
    result = save_archive(records, attachments, {'chatInfo': chat}, dest, dict(stats), dict(voices),
                          log=log, group_checked=True)
    result.update(mediaProvided=False, warnings=[_NO_MEDIA], historyCompleteness=meta.get('historyCompleteness', 'unknown'))
    if result['isGroup']:
        result['warnings'].append('已归档群聊，可使用群聊分析。双人关系分析仅适用于私聊。')
    write_json(dest / 'manifest.json', result)
    return result
