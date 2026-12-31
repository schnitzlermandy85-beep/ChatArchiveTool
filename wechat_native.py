"""Import WeChat's own merged-forward ZIP/TXT without touching the live client.

TXT structure and attachment markers verified against qzz0518/Dukou (MIT),
commit 28f38d7ebb0f107d7bc8cc6ef367753c44250bef. Source bytes are preserved.
Display names are not account IDs; native TXT times have minute precision and
no timezone. Interpret them in this computer's local timezone and disclose it.
"""
from collections import Counter
from contextlib import contextmanager
import datetime
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
import threading
import unicodedata
import zipfile

from core import Cancelled, emojis, safe_child, save_archive, write_json

MAX_TOTAL = 1024 ** 3
MAX_TEXT = 16 * 1024 ** 2
HEADER = re.compile(r'^·([^\n]+)\n(\d{4}年\d{1,2}月\d{1,2}日 \d{2}:\d{2})\n', re.M)
MARKERS = {}
ATTACHMENT = re.compile(r'\[([^\]]+)\]\s*(.*)')
for kind, words in {
    'image': ('图片', '圖片', 'photo', 'image'),
    'video': ('视频', '小视频', '影片', '微影片', 'video'),
    'audio': ('语音', '語音', '录音', '錄音', '音频', '音訊', 'voice', 'audio', 'recording'),
    'sticker': ('表情', '动画表情', '動態貼圖', 'sticker'),
    'file': ('文件', '檔案', 'file'),
}.items():
    for word in words: MARKERS[word] = kind


def check(stop):
    if stop.is_set(): raise Cancelled('已停止整合微信导出文件')


def parse_transcript(body):
    body = body.lstrip('\ufeff').replace('\r\n', '\n')
    matches = list(HEADER.finditer(body))
    if not matches or matches[0].start() != 0:
        raise ValueError('无法识别微信聊天 TXT。请选择微信“多选 → 合并转发到其他应用”生成的 ZIP；不要选择普通附件或数据库。')
    records = []
    for i, match in enumerate(matches):
        try:
            date = datetime.datetime.strptime(match[2], '%Y年%m月%d日 %H:%M').astimezone()
        except ValueError:
            raise ValueError('微信 TXT 中的日期无效，原文件未修改') from None
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        records.append((match[1], date, body[match.end():end].strip('\n')))
    return records


def is_native(source):
    if source.is_dir():
        return not any((source / name).is_file() for name in ('chat_full_parsed.json', 'messages.jsonl'))
    return source.suffix.lower() in ('.zip', '.txt')


def validated_entries(archive):
    entries = archive.infolist()
    if not entries or len(entries) > 10000 or sum(e.file_size for e in entries) > MAX_TOTAL:
        raise ValueError('微信 ZIP 太大，请分批导出（每批解压后不超过 1 GB）')
    seen, prefixes = set(), {}
    for entry in entries:
        name = entry.filename.rstrip('/')
        parts = name.split('/')
        mode = stat.S_IFMT(entry.external_attr >> 16)
        if (entry.orig_filename != entry.filename or not name or any(p in ('', '.', '..') for p in parts) or '\\' in name or ':' in name
                or any(ord(c) < 32 for c in name) or mode not in (0, stat.S_IFREG, stat.S_IFDIR)
                or entry.flag_bits & 1 or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
            raise ValueError('微信 ZIP 含不安全路径、链接或不支持的压缩方式')
        if name in seen: raise ValueError('微信 ZIP 含重复路径')
        seen.add(name)
        for i in range(1, len(parts) + 1):
            prefix = '/'.join(parts[:i]); key = unicodedata.normalize('NFC', prefix).casefold()
            if key in prefixes and prefixes[key] != prefix: raise ValueError('微信 ZIP 含大小写或 Unicode 冲突路径')
            prefixes[key] = prefix
    files = {e.filename for e in entries if not e.is_dir()}
    for name in files:
        if any(str(parent) in files for parent in PurePosixPath(name).parents if str(parent) != '.'):
            raise ValueError('微信 ZIP 中文件和目录冲突')
    return entries


@contextmanager
def unpack(source, stop):
    if source.is_dir() or source.suffix.lower() != '.zip':
        yield source.parent if source.is_file() else source
        return
    if source.stat().st_size > MAX_TOTAL: raise ValueError('微信 ZIP 超过 1 GB，请分批导出')
    with tempfile.TemporaryDirectory(prefix='chatarchive-wechat-') as tmp:
        root = Path(tmp)
        try:
            with zipfile.ZipFile(source) as archive:
                for entry in validated_entries(archive):
                    check(stop); target = safe_child(root, entry.filename)
                    if entry.is_dir(): target.mkdir(parents=True, exist_ok=True); continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(entry) as incoming, target.open('xb') as out:
                        remaining = entry.file_size
                        while block := incoming.read(1024 * 1024):
                            check(stop); remaining -= len(block)
                            if remaining < 0: raise ValueError('ZIP 解压大小与清单不符')
                            out.write(block)
                        if remaining: raise ValueError('ZIP 内容不完整')
                    target.chmod(0o600)
            yield root
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
            raise ValueError('微信 ZIP 已损坏或受密码保护，请重新从微信导出') from None


def transcripts(root, source):
    if source.is_file() and source.suffix.lower() == '.txt': return [source]
    # Both pathlib.Path and zipfile.Path support these operations. A preview
    # reads only the selected transcripts, never extracting or opening media.
    batches = root / 'batches'
    if batches.is_dir():
        # Dukou merges use batches/0001/...; the root TXT is only an index.
        candidates = [p / '聊天记录.txt' for p in batches.iterdir()
                      if p.is_dir() and (p / '聊天记录.txt').is_file()]
        if candidates:
            return sorted(candidates, key=lambda p: p.parent.name)
    primary = root / '聊天记录.txt'
    candidates = [primary] if primary.is_file() else [
        p / '聊天记录.txt' for p in root.iterdir() if p.is_dir() and (p / '聊天记录.txt').is_file()]
    if not candidates:
        candidates = [p for p in root.iterdir() if p.is_file() and p.suffix.lower() == '.txt']
    if len(candidates) != 1:
        raise ValueError('没有找到唯一的聊天记录.txt，请选择微信生成的 ZIP 或具体 TXT 文件')
    return candidates


def _read_text(path, root):
    if isinstance(path, zipfile.Path):
        size = path.root.getinfo(path.at).file_size
    else:
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
            raise ValueError('聊天 TXT 路径无效或超过 16 MB')
        size = path.stat().st_size
    if size > MAX_TEXT:
        raise ValueError('聊天 TXT 路径无效或超过 16 MB')
    raw = path.read_bytes()
    try:
        records = parse_transcript(raw.decode('utf-8-sig'))
    except UnicodeDecodeError:
        raise ValueError('聊天 TXT 不是 UTF-8，请重新从微信导出') from None
    return raw, records, hashlib.sha256(raw).hexdigest()


_UNKNOWN_NAMES = {'', 'unknown', 'unknown sender', 'none', 'null', '未命名', '已注销',
                  '微信用户', '系统', '系统消息', '系统通知', '群公告', '群通知', '?'}
# A missing sender or broken header otherwise becomes part of the preceding
# message's text. Keep browsing available but never infer its speaker.
_BROKEN_HEADER = re.compile(r'^[ \t]*(?:·|\d{4}年\d{1,2}月\d{1,2}日\s+\d{1,2}:\d{2})', re.M)


def _name_key(name):
    key = unicodedata.normalize('NFKC', name).casefold().strip().replace('\ufe0f', '')
    if (name != name.strip() or len(name) > 100 or key in _UNKNOWN_NAMES
            or key.startswith('未知') or any(unicodedata.category(c) in ('Cc', 'Cf') for c in name)):
        return None
    return key


def _has_text(body):
    for line in body.splitlines():
        marker = ATTACHMENT.fullmatch(line.strip())
        if line.strip() and not (marker and marker[1].lower() in MARKERS):
            return True
    return False


def _inspect_texts(root, texts, stop):
    names, digests, distinct = Counter(), [], set()
    count, ambiguous, has_text = 0, False, False
    for path in texts:
        check(stop)
        _, parsed, digest = _read_text(path, root)
        digests.append(digest)
        for name, _, body in parsed:
            check(stop)
            count += 1
            if len(names) <= 2:
                names[name] += 1
            key = _name_key(name)
            if len(distinct) < 3:
                distinct.add(key)
            if not key or _BROKEN_HEADER.search(body):
                ambiguous = True
            has_text = has_text or _has_text(body)
    reason = ''
    if ambiguous:
        reason = '存在身份不明的发送者或不完整的消息头，请核对原始导出。'
    elif len(names) != 2 or len({_name_key(name) for name in names}) != 2:
        reason = '需要恰好两个可区分的昵称。同名或仅一方发言的选段只能浏览。'
    elif not has_text:
        reason = '这些记录缺少可分析的文字，请选择包含文字的双人私聊。'
    elif count > 500_000:
        reason = '关系分析最多支持 50 万条消息，请缩小导出范围。'
    # Ordered, fixed-width digests bind the choice to the exact text of all
    # batches. Do not publish file paths, message contents or group rosters.
    fingerprint = hashlib.sha256(''.join(digests).encode('ascii')).hexdigest()
    # Three distinct nicknames could come from separate forwarded conversations.
    # Require the user to confirm one group, and bind it to this exact selection.
    group = not ambiguous and len(distinct) >= 3 and count <= 500_000
    if group:
        reason = '识别到至少三个昵称，私聊需恰好两个昵称。若来自同一个群聊，可按昵称匿名统计。'
    return {'canConfirm': not reason, 'reason': reason, 'messageCount': count,
            **({'groupFingerprint': fingerprint} if group else {}),
            'participants': [{'name': name, 'count': n} for name, n in names.items()] if not reason else [],
            'fingerprint': fingerprint if not reason else ''}, digests


def preview_participants(source, stop=None):
    """Check native TXT, ZIP or extracted transcripts without assuming a private chat."""
    stop = stop or threading.Event()
    check(stop)
    source = Path(source).expanduser().resolve()
    if not is_native(source) or not (source.is_file() or source.is_dir()):
        raise ValueError('请选择微信原生导出的 TXT、ZIP 或解压目录，JSON 档案请使用原有身份信息')
    if source.is_dir():
        return _inspect_texts(source, transcripts(source, source), stop)[0]
    if source.suffix.lower() == '.txt':
        return _inspect_texts(source.parent, [source], stop)[0]
    if source.stat().st_size > MAX_TOTAL:
        raise ValueError('微信 ZIP 超过 1 GB，请分批导出')
    try:
        with zipfile.ZipFile(source) as archive:
            validated_entries(archive)
            root = zipfile.Path(archive)
            return _inspect_texts(root, transcripts(root, source), stop)[0]
    except (zipfile.BadZipFile, NotImplementedError):
        raise ValueError('微信 ZIP 已损坏或受密码保护，请重新从微信导出') from None


def _verify_confirmation(confirmation, preview):
    if not preview['canConfirm']:
        raise ValueError(preview['reason'])
    if not isinstance(confirmation, dict) or confirmation.get('privateChat') is not True:
        raise ValueError('请明确确认这是双方昵称可区分的双人私聊')
    if confirmation.get('fingerprint') != preview['fingerprint']:
        raise ValueError('微信记录已变化，请重新核对双方昵称')
    if confirmation.get('name') not in [person['name'] for person in preview['participants']]:
        raise ValueError('请选择原始记录中代表你的昵称')
    return confirmation['name']


_MEDIA_FOLDERS = ('聊天记录内的图片、视频和文件', '聊天記錄內的圖片、影片和檔案')


def _attachment_index(text_file, standalone, dest, stop):
    # A selected TXT may live on the Desktop. Limit discovery and references
    # to WeChat's designated media folders, never to arbitrary sibling files.
    parent = text_file.parent
    roots = [parent / name for name in _MEDIA_FOLDERS] if standalone else [parent]
    paths, by_name = {}, {}
    for root in roots:
        if root.is_symlink() or not root.resolve().is_relative_to(parent.resolve()):
            raise ValueError('微信导出目录中不能包含符号链接')
        if dest.is_relative_to(root):
            raise ValueError('档案保存目录不能位于微信原始导出目录内，请选择另一个保存位置')
        if not root.is_dir():
            continue
        for path in root.rglob('*'):
            check(stop)
            if path.is_symlink():
                raise ValueError('微信导出目录中不能包含符号链接')
            if path.is_file() and path != text_file:
                relative = path.relative_to(parent).as_posix()
                paths[relative] = path
                by_name.setdefault(path.name, []).append(relative)
                if len(paths) > 10000:
                    raise ValueError('微信导出目录文件过多，请选择本次导出的具体目录')
    return paths, by_name


def bundle_native(source, dest, model='', transcribe=False, log=print, stop=None, filters=None, *, confirmed_self=None, confirmed_group=None):
    stop = stop or threading.Event(); filters = filters or {}; source = Path(source).resolve(); dest = Path(dest).resolve()
    records, attachments, stats, voices = [], [], Counter(), Counter()
    warnings = ['仅包含在微信中选中的消息，不代表全部历史。',
                '来源只有显示昵称，无法确认微信账号 ID、同名者或哪一方是本人。',
                '来源时间精确到分钟且不含时区；按这台电脑的本地时区解释。']
    with unpack(source, stop) as root:
        root = root.resolve()
        texts = transcripts(root, source)
        standalone = source.is_file() and source.suffix.lower() == '.txt'
        if root.is_relative_to(dest) or (not standalone and dest.is_relative_to(root)):
            raise ValueError('档案保存目录不能位于微信原始导出目录内，请选择另一个保存位置')
        self_name = None
        group = confirmed_group is not None
        if group or confirmed_self is not None:
            if not is_native(source):
                raise ValueError('确认昵称时请选择微信原生导出的 TXT、ZIP 或解压目录')
            # Always include all senders, even outside a requested date range.
            preview, digests = _inspect_texts(root, texts, stop)
            if group:
                # A selected group excerpt can have just two speakers. Reuse
                # the audited two-name preview only on explicit group consent.
                digest = preview.get('groupFingerprint') or preview['fingerprint']
                if (confirmed_self is not None or not digest
                        or confirmed_group != {'groupChat': True, 'fingerprint': digest}
                        or confirmed_group['groupChat'] is not True):
                    raise ValueError('请重新核对微信记录并确认这些消息来自同一个群聊')
                warnings[1] = '已确认群聊选段。报告按显示昵称匿名统计，同名或改名可能影响人数。'
            else:
                self_name = _verify_confirmation(confirmed_self, preview)
                warnings[1] = '用户已确认双人私聊和本人昵称，仅依据显示昵称区分双方，未验证微信账号 ID。'
        dest.mkdir(parents=True, exist_ok=True)
        for batch_index, text_file in enumerate(texts):
            check(stop)
            raw, parsed, digest = _read_text(text_file, root)
            if (group or self_name is not None) and digests[batch_index] != digest:
                raise ValueError('微信记录已变化，请重新核对双方昵称')
            # Include batch position: repeated messages and equal TXT batches must not collapse.
            paths, by_name = _attachment_index(text_file, standalone, dest, stop)
            for i, (sender, date, body) in enumerate(parsed):
                check(stop); stamp = int(date.timestamp() * 1000)
                if stamp < filters.get('startTime', 0) * 1000 or stamp > filters.get('endTime', 2**63) * 1000: continue
                mid = 'wx-native-' + hashlib.sha256(f'{batch_index}:{digest}:{i}'.encode()).hexdigest()[:24]
                parts, text_lines = [], []
                for line in body.split('\n'):
                    match = ATTACHMENT.fullmatch(line.strip())
                    kind = MARKERS.get(match[1].lower()) if match else None
                    if not kind:
                        text_lines.append(line); parts.append({'type': 'text', 'text': line}); continue
                    reference = match[2].removeprefix('./')
                    relative = reference if reference in paths else None
                    if relative is None and '/' not in reference and len(by_name.get(reference, [])) == 1:
                        relative = by_name[reference][0]
                    candidate = paths.get(relative) if relative else None
                    output = None
                    if candidate:
                        if candidate.stat().st_size > MAX_TOTAL: raise ValueError('媒体文件超过 1 GB')
                        with candidate.open('rb') as media_file:
                            hasher = hashlib.sha256()
                            while block := media_file.read(1024 * 1024):
                                check(stop); hasher.update(block)
                            content_hash = hasher.hexdigest()
                        output = safe_child(dest, 'resources/' + kind + '/' + content_hash + candidate.suffix.lower())
                        output.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(candidate, output)
                    item = {'type': kind, 'filename': reference or '[' + match[1] + ']', 'available': bool(output),
                            'path': output.relative_to(dest).as_posix() if output else None,
                            'reason': None if output else '微信原生导出未提供可唯一匹配的附件，原文已保留'}
                    stats[kind] += 1
                    if not output: stats['missing_' + kind] += 1
                    if kind == 'audio':
                        item['transcription'] = {'status': '未转写' if output else '缺失音频', 'text': ''}
                        voices[item['transcription']['status']] += 1
                    parts.append(item); attachments.append({'messageId': mid, **item})
                text = '\n'.join(text_lines); emoji = emojis(text); stats['unicodeEmoji'] += len(emoji)
                identity = {'uid': None, 'name': sender, 'isSelf': None, 'resolutionStatus': 'unresolved_display_name'}
                if self_name is not None:
                    identity.update(isSelf=sender == self_name, resolutionStatus='resolved',
                                    identitySource='user_confirmed_display_name')
                records.append({'id': mid, 'timestamp': stamp, 'time': date.isoformat(),
                                'sender': identity,
                                'system': False, 'text': text, 'voiceText': '', 'analysisText': text, 'emoji': emoji,
                                'parts': parts, 'original': {'source': 'wechat-native', 'batch': batch_index,
                                'recordIndex': i, 'text': body, 'timestampPrecision': 'minute'}})
            # Retain original TXT, including unsupported cards and unmatched file references.
            original = dest / 'source-native' / str(batch_index)
            original.mkdir(parents=True, exist_ok=True)
            (original / '聊天记录.txt').write_bytes(raw)
            log(f'整合微信原生导出：第 {batch_index + 1} 批，{len(parsed)} 条消息')
        if source.is_file() and source.suffix.lower() == '.zip':
            shutil.copyfile(source, dest / 'source-native/original.zip')
        if not records: raise ValueError('所选日期范围内没有微信消息')
        if voices: warnings.append('微信原生导出中的语音暂不自动转写；有原文件则保留，没有则标注缺失。')
        records.sort(key=lambda m: m['timestamp'])
        confirmed = self_name is not None
        if confirmed and (len({m['sender']['name'] for m in records}) != 2 or not any(m['text'].strip() for m in records)):
            raise ValueError('所选日期范围缺少双方消息或有效文字，请调整日期后再确认')
        chat = {'name': source.stem, 'type': 'group' if group else 'private' if confirmed else 'unknown'}
        result = save_archive(records, attachments, {'chatInfo': chat},
                              dest, dict(stats), dict(voices), platform='WeChat', exporter='WeChat native merged-forward', log=log)
        result.update(historyCompleteness='selected_messages_only', analysisEligible=confirmed, warnings=warnings,
                      senderResolutionCounts={'resolved' if confirmed else 'unresolved_display_name': len(records)},
                      filter=filters, timestampPrecision='minute')
        if group:
            result['isGroup'] = True
        if confirmed:
            result['identitySource'] = 'user_confirmed_display_name'
        write_json(dest / 'manifest.json', result)
        for warning in warnings: log(warning)
        return result
