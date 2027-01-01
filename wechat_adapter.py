"""WeChat upstream process bridge and chatarchive/1 normalizer."""

from __future__ import annotations
import pathlib, json, subprocess, sys, os, queue, threading, hashlib, shutil, datetime
from collections import Counter
from analysis_input import IdentityCheck, chat_metadata, message_time, normalize_sender, reply_target
from core import ROOT, Cancelled, Transcriber, write_json, safe_child, emojis, save_archive, child_command

from platform_support import data_root, require_wechat_support


def runtime_path():
    local = data_root(ROOT) / '.wechat-packages'
    return (
        local
        if local.exists() or getattr(sys, 'frozen', False)
        else ROOT.parent.parent / 'work/wechat-runtime/packages'
    )


def export_wechat(keyword, dest, db_dir='', log=print, stop=None, filters=None):
    require_wechat_support()
    stop = stop or threading.Event()
    dest = pathlib.Path(dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    if not keyword.strip():
        raise ValueError('请输入微信好友准确备注、昵称、wxid或群名')
    if not (runtime_path() / 'wechatauto').exists():
        raise RuntimeError('微信导出依赖尚未安装，请先点击“安装微信组件”')
    request = dest / 'wechat-request.json'
    cancel = dest / 'wechat-cancel'
    cancel.unlink(missing_ok=True)
    write_json(
        request,
        {
            'keyword': keyword.strip(),
            'out': str(dest / 'source'),
            'db_dir': db_dir or None,
            'cancel': str(cancel),
            'runtime': str(runtime_path()),
            'filters': filters or {},
        },
    )
    env = os.environ.copy()
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONUTF8'] = '1'
    events = queue.Queue()
    process = subprocess.Popen(
        child_command('wechat_worker', request),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding='utf-8',
        errors='replace',
        env=env,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )

    def reader():
        try:
            for line in process.stdout:
                events.put(line.rstrip())
        finally:
            events.put(None)

    threading.Thread(target=reader, daemon=True).start()
    result = None
    error = None
    sent = False
    while True:
        if stop.is_set() and not sent:
            cancel.write_text('cancel', encoding='ascii')
            sent = True
            log('正在停止微信导出，等待当前读取阶段结束并清理临时缓存…')
        try:
            line = events.get(timeout=0.2)
        except queue.Empty:
            continue
        if line is None:
            break
        if line.startswith('CHATARCHIVE_RESULT:'):
            result = json.loads(line.split(':', 1)[1])
        elif line.startswith('CHATARCHIVE_ERROR:'):
            error = line.split(':', 1)[1]
        else:
            log(line)
    code = process.wait()
    request.unlink(missing_ok=True)
    cancel.unlink(missing_ok=True)
    if stop.is_set():
        raise Cancelled('微信导出已停止，临时缓存清理流程已执行')
    if code or not result:
        raise RuntimeError(error or '微信导出组件失败，请检查Windows微信版本及登录状态')
    return pathlib.Path(result['json'])


def timestamp_ms(value):
    if isinstance(value, (int, float)):
        return int(value if value > 10**11 else value * 1000)
    d = datetime.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
    return int(d.timestamp() * 1000)


def _archive_sender(message, chat):
    # The parsed exporter stores sender identity separately from the display
    # name. Preserve a nested sender object when provided by a structured export.
    original = message.get('sender')
    sender = dict(original) if isinstance(original, dict) else {'name': original or '未知发送者'}
    uid = message.get('sender_username')
    if uid:
        if sender.get('uid') and sender['uid'] != uid:
            sender['selfConflict'] = True
        sender['uid'] = uid
    status = message.get('sender_status')
    if status and sender.get('resolutionStatus') in (None, '', 'resolved'):
        sender['resolutionStatus'] = status
    return normalize_sender({**message, 'sender': sender}, chat)


def _message_body(message, code):
    # The parsed exporter appends a rendered quote to the reply. That preview
    # may contain a display name and further quoted text, never a reliable ID.
    content = message.get('content') or ''
    target = reply_target(message)
    if isinstance(content, dict):
        content = content.get('title') or content.get('text') or ''
    text = content if isinstance(content, str) else ''
    if code == 49 or target is not None:
        for separator in ('\n    ↳ 引用 ', '\n  ↪ 引用 '):
            if separator in text:
                text = text.partition(separator)[0].rstrip()
                if target is None:
                    target = {}
        if text == '[引用回复]':
            text = ''
    return text, target


def _resolve_reply_ids(records):
    # A WeChat server_id is not the deterministic archive ID. Resolve only
    # explicitly referenced IDs, in either source order, across the chosen rows.
    linked = {m['replyToId']: None for m in records if 'replyToId' in m}
    if not linked:
        return
    for row in records:
        original = row['original']
        for value in (original.get('server_id'), original.get('id'), row['id']):
            if not isinstance(value, (int, str)) or isinstance(value, bool):
                continue
            key = str(value).strip()
            if key not in linked:
                continue
            if row['system'] or linked[key] not in (None, row['id']):
                linked[key] = False
            else:
                linked[key] = row['id']
    for row in records:
        if 'replyToId' not in row:
            continue
        target = linked[row['replyToId']]
        if target and target != row['id']:
            row['replyToId'] = target
        else:
            # Keep the reply marker. Do not silently turn a broken or ambiguous
            # reference into a different, sender-only link.
            row.pop('replyToId')
            row.pop('replyToUid', None)


def bundle_wechat(
    source,
    dest,
    model='',
    transcribe=True,
    log=print,
    stop=None,
    filters=None,
    *,
    confirmed_self=None,
    confirmed_group=None,
    resume=None,
):
    stop = stop or threading.Event()
    filters = filters or {}
    source = pathlib.Path(source).resolve()
    from wechat_native import is_native, bundle_native

    if is_native(source):
        return bundle_native(
            source,
            dest,
            model,
            transcribe,
            log,
            stop,
            filters,
            confirmed_self=confirmed_self,
            confirmed_group=confirmed_group,
        )
    if confirmed_group is not None:
        raise ValueError('仅微信原生 TXT、ZIP 或解压目录可手工确认群聊')
    if confirmed_self is not None:
        raise ValueError('仅微信原生 TXT、ZIP 或解压目录可手工确认双人昵称')
    if source.is_dir():
        source = source / 'chat_full_parsed.json'
        if not source.is_file():
            raise ValueError('请直接在关系分析中打开统一档案，或选择微信原生导出目录')
    meta = json.loads(source.read_text(encoding='utf-8-sig'))
    if (
        not isinstance(meta, dict)
        or 'exporter_version' not in meta
        or not isinstance(meta.get('messages'), list)
    ):
        raise ValueError('请选择wechat-chat-export导出的chat_full_parsed.json或它所在的文件夹')
    original = meta['messages']
    expected = meta.get('message_count')
    if expected is not None and expected != len(original):
        raise ValueError('微信消息数与导出清单不一致')
    dest = pathlib.Path(dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    cache_file = dest / 'transcription-cache.json'
    cache = json.loads(cache_file.read_text(encoding='utf-8')) if cache_file.exists() else {}
    engine = None
    records = []
    attachments = []
    stats = Counter()
    voices = Counter()
    seen = set()
    chat = chat_metadata(meta)
    check = IdentityCheck(chat)
    minute = meta.get('timestampPrecision') == 'minute'
    for i, m in enumerate(original):
        if stop.is_set():
            raise Cancelled('已停止整合聊天记录。')
        rawtype = m.get('type_code', 1)
        try:
            code = int(rawtype)
            code = code & 0xFF if code > 0xFFFF else code
        except (ValueError, TypeError):
            code = 1
        sender = _archive_sender(m, chat)
        # A date range containing just two active members is still a group export.
        check.observe(m, sender, code == 10000)
        when, precision = message_time(m, timestamp_first=True)
        stamp = round(when.timestamp() * 1000) if when else None
        if stamp is None:
            # Keep untimed messages for browsing, never place them in a date filter.
            if 'startTime' in filters or 'endTime' in filters:
                continue
        elif stamp < filters.get('startTime', 0) * 1000 or stamp > filters.get('endTime', 2**63) * 1000:
            continue
        if precision == 'minute' and code != 10000:
            minute = True
        identity = [m.get('source_db'), m.get('local_id'), m.get('server_id'), m.get('sort_seq')]
        if all(v is None for v in identity):
            raise ValueError('微信消息缺少稳定ID，无法可靠关联转写')
        mid = (
            'wx-'
            + hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[
                :24
            ]
        )
        if mid in seen:
            raise ValueError('微信消息ID重复，请核对来源数据库与local_id')
        seen.add(mid)
        media = m.get('media') or {}
        text, target = _message_body(m, code)
        kind = {3: 'image', 34: 'audio', 43: 'video', 62: 'video', 47: 'sticker'}.get(code)
        if not kind and media:
            kind = {'voice': 'audio', 'emoji': 'sticker'}.get(media.get('kind'), media.get('kind'))
        parts = []
        voice = ''
        item = None
        if target is not None:
            parts.append({'type': 'reply', 'text': '[引用回复]'})
        if text and text not in ('[图片]', '[语音]', '[视频]', '[动画表情]'):
            parts.append({'type': 'text', 'text': text})
        else:
            text = ''
        if kind in ('image', 'audio', 'video', 'sticker', 'file'):
            path = None
            name = pathlib.Path(str(media.get('path') or '')).name
            if media.get('path'):
                candidate = safe_child(source.parent, str(media['path']))
                if candidate.is_file():
                    hasher = hashlib.sha256()
                    with candidate.open('rb') as stream:
                        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                            hasher.update(chunk)
                    digest = hasher.hexdigest()
                    out = safe_child(dest, 'resources/' + kind + '/' + digest + candidate.suffix.lower())
                    out.parent.mkdir(parents=True, exist_ok=True)
                    if candidate != out:
                        shutil.copyfile(candidate, out)
                    path = out
            item = {
                'type': kind,
                'filename': name or '[' + kind + ']',
                'available': bool(path),
                'path': path.relative_to(dest).as_posix() if path else None,
                'md5': media.get('md5'),
                'duration': media.get('duration'),
                'reason': media.get('reason'),
                'quality': media.get('quality'),
            }
            stats[kind] += 1
            if not path:
                stats['missing_' + kind] += 1
            if kind == 'audio':
                prior = m.get('transcript') or media.get('transcript') or ''
                key = (
                    mid
                    + ':'
                    + (hashlib.sha256(path.read_bytes()).hexdigest() if path else 'missing')
                    + ':'
                    + model
                )
                if prior:
                    result = {
                        'status': '完成',
                        'text': str(prior),
                        'origin': m.get('transcript_source') or 'source',
                        'machineGenerated': True,
                    }
                elif key in cache and cache[key]['status'] in ('完成', '未识别出语音'):
                    result = cache[key]
                elif transcribe and path and resume and (saved := resume(key)):
                    result = cache[key] = saved
                    write_json(cache_file, cache)
                elif not path:
                    result = {'status': '缺失音频', 'text': ''}
                elif path.suffix.lower() == '.silk':
                    result = {
                        'status': '解码失败',
                        'text': '',
                        'error': '保留SILK原文件，需安装rust-silk解码器后重新导出',
                    }
                elif not transcribe:
                    result = {'status': '未转写', 'text': ''}
                else:
                    if engine is None:
                        log('加载本地语音模型')
                        engine = Transcriber(model)
                    try:
                        transcript = engine.run(path)
                        result = {
                            'status': '完成' if transcript else '未识别出语音',
                            'text': transcript,
                            'model': model,
                            'machineGenerated': True,
                        }
                    except Exception as e:
                        result = {'status': '失败', 'text': '', 'error': str(e)}
                    cache[key] = result
                    write_json(cache_file, cache)
                item['transcription'] = result
                voices[result['status']] += 1
                voice = result['text']
            parts.append(item)
            attachments.append({'messageId': mid, **item})
        if not parts:
            label = m.get('content')
            parts = [{'type': 'text', 'text': label if isinstance(label, str) and label else '[消息]'}]
        emoji = emojis(text)
        stats['unicodeEmoji'] += len(emoji)
        time_iso = (
            datetime.datetime.fromtimestamp(stamp / 1000, datetime.timezone.utc).isoformat()
            if stamp is not None
            else None
        )
        records.append(
            {
                'id': mid,
                'timestamp': stamp,
                'time': time_iso,
                'sender': sender,
                'system': code == 10000,
                'text': text,
                'voiceText': voice,
                'analysisText': '\n'.join(t for t in [text, voice] if t),
                'emoji': emoji,
                'parts': parts,
                'original': m,
                **(target or {}),
            }
        )
        if i % 100 == 0:
            log(f'整合微信消息 {i + 1}/{len(original)}')
    if not records:
        raise ValueError('所选日期范围内没有微信消息')
    _resolve_reply_ids(records)
    unit = 60000 if minute else 1
    records.sort(key=lambda m: m['timestamp'] // unit if m['timestamp'] is not None else float('inf'))
    metadata = {'chatInfo': {'name': meta.get('chat_name'), **chat}}
    result = save_archive(
        records,
        attachments,
        metadata,
        dest,
        dict(stats),
        dict(voices),
        platform='WeChat',
        exporter='wechat-chat-export',
        log=log,
        group_checked=True,
    )
    result['historyCompleteness'] = meta.get('historyCompleteness', 'source_defined')
    # Unknown times remain in the archive, outside its known time range.
    if minute or records[-1]['timestamp'] is None:
        result['firstTime'] = min((m['time'] for m in records if m['time']), default=None)
        result['lastTime'] = max((m['time'] for m in records if m['time']), default=None)
    if minute:
        result['timestampPrecision'] = 'minute'
    result['exporter'] = meta.get('exporter_version') or result.get('exporter', 'wechat-chat-export')
    thumbs = sum(1 for a in attachments if a.get('quality') == 'thumbnail')
    if thumbs:
        result['warnings'] = [f'{thumbs} 张图片仅保存了本机缩略图，原图不可用']
    result['senderResolutionCounts'] = dict(
        Counter(m['sender'].get('resolutionStatus') or 'unknown' for m in records)
    )
    result['filter'] = filters
    write_json(dest / 'manifest.json', result)
    return result
