"""Reusable local QCE adapter. No account login or cloud transcription implemented here."""

from __future__ import annotations
import json, pathlib, zipfile, hashlib, time, urllib.request, urllib.parse, threading, wave
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parent


class Cancelled(Exception):
    pass


def child_python():
    import sys

    exe = pathlib.Path(sys.executable)
    console = exe.with_name('python.exe')
    return str(console) if exe.name.lower() == 'pythonw.exe' and console.is_file() else str(exe)


def child_command(helper, *args):
    import sys

    if helper not in ('filepicker', 'wechat_worker', 'wechat_connect'):
        raise ValueError('Unknown helper')
    if getattr(sys, 'frozen', False):
        return [sys.executable, '--helper', helper, *map(str, args)]
    return [child_python(), str(ROOT / (helper + '.py')), *map(str, args)]


def write_json(path, data):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


def safe_child(root, name):
    name = str(name)
    if pathlib.PureWindowsPath(name).drive or pathlib.PureWindowsPath(name).root:
        raise ValueError('非法文件路径')
    root = pathlib.Path(root).resolve()
    p = (root / name.replace('\\', '/')).resolve()
    if not p.is_relative_to(root):
        raise ValueError('非法文件路径')
    return p


def emojis(s):
    # Keep variation selectors, skin tones, keycaps, flags, and ZWJ sequences intact.
    out = []
    i = 0

    def base(c):
        return 0x1F000 <= ord(c) <= 0x1FAFF or 0x2600 <= ord(c) <= 0x27BF or c in '©®™'

    while i < len(s):
        c = s[i]
        keycap = (
            c in '#*0123456789'
            and i + 1 < len(s)
            and (s[i + 1] == '\u20e3' or s[i + 1 : i + 3] == '\ufe0f\u20e3')
        )
        if not base(c) and not keycap:
            i += 1
            continue
        j = i + 1
        if 0x1F1E6 <= ord(c) <= 0x1F1FF and j < len(s) and 0x1F1E6 <= ord(s[j]) <= 0x1F1FF:
            j += 1
        while j < len(s):
            if s[j] in ('\ufe0f', '\ufe0e', '\u20e3') or 0x1F3FB <= ord(s[j]) <= 0x1F3FF:
                j += 1
            elif s[j] == '\u200d' and j + 1 < len(s) and base(s[j + 1]):
                j += 2
            else:
                break
        out.append(s[i:j])
        i = j
    return out


class QCEError(RuntimeError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class _LocalQCEOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward an authenticated local export request to a redirect target.
        return None


class QCE:
    """Client of the local, user-authorized QQChatExporter HTTP API."""

    def __init__(self, base='http://127.0.0.1:40653', token='', timeout=60):
        u = urllib.parse.urlsplit(base)
        if (
            u.scheme != 'http'
            or u.hostname not in ('localhost', '127.0.0.1', '::1')
            or u.username is not None
            or u.password is not None
            or u.query
            or u.fragment
            or u.port == 0
        ):
            raise ValueError('QCE 地址必须是本机 HTTP 地址，请单独填写令牌。')
        if not isinstance(token, str) or not token.isascii() or (token and not token.isprintable()):
            raise ValueError('请只粘贴 QCE 访问令牌。')
        self.timeout = timeout
        self.base = base.rstrip('/')
        self.token = token.strip()
        self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}), _LocalQCEOnly())
        self.session_warnings = ()
        self.roaming_partial = False

    @staticmethod
    def _failure(data, status=None):
        # QCE error.message and task.error may include raw paths, contact names or
        # message data. Translate only its documented codes, never show the payload.
        err = data.get('error')
        context = err.get('context') if isinstance(err, dict) else None
        code = str(context.get('code') if isinstance(context, dict) else data.get('errorCode'))
        if status in (401, 403):
            return QCEError(
                'QQ 导出服务拒绝访问。请重新连接以刷新令牌，手动填写时请核对当前 QCE 窗口的令牌。', status
            )
        if code == 'STANDALONE_MODE':
            return QCEError('QQ 导出服务处于独立模式，仅能查看旧文件。请启动完整服务后重新连接。', 409)
        errors = {
            'GET_FRIENDS_FAILED': 'QQ 好友列表暂时不可用，请确认已扫码登录并重新连接。',
            'GET_GROUPS_FAILED': 'QQ 群聊列表暂时不可用，请确认已扫码登录并重新连接。',
            'TASK_NOT_FOUND': 'QQ 导出任务已失效，请在 QCE 任务页检查结果后再试。',
            'INVALID_PEER': '该 QQ 会话已失效，请重新连接并选择会话。',
            'INVALID_PATH': 'QCE 无法使用所选文件夹，请更换本机导出位置。',
            'CREATE_EXPORT_DIR_FAILED': 'QCE 无法创建导出文件夹，请检查写入权限及剩余空间。',
            'INVALID_ROAMING_PEER': '漫游仅支持普通私聊，请重新选择好友或关闭漫游。',
            'INVALID_ROAMING_TIME_RANGE': '请填写有效的漫游开始和结束日期。',
            'ROAMING_RANGE_TOO_LARGE': '漫游最多支持 1461 个自然日，请缩短日期范围。',
            'ROAMING_API_UNAVAILABLE': '当前 QQ 版本不支持漫游，请关闭漫游后导出本机消息。',
            'ROAMING_QUERY_FAILED': 'QQ 漫游查询失败，请确认登录状态或改为导出本机消息。',
            'INVALID_ROAMING_RESPONSE': 'QQ 漫游响应与当前组件不兼容，请关闭漫游后重试。',
            'EXPORT_TASK_LIMIT_REACHED': 'QQ 导出队列已满，请等待其他任务完成。',
            'EXPORT_FAILED': 'QQ 导出失败，请在 QCE 任务页检查登录状态、日期范围和可用磁盘空间。',
        }
        fallback = '请在 QCE 任务页检查服务状态后重试。'
        if status == 404:
            fallback = '请核对 QQ 导出组件版本和本机服务地址。'
        if status == 429:
            fallback = 'QQ 导出服务繁忙，请等当前任务完成后再试。'
        return QCEError(
            errors.get(code, (f'QCE HTTP {status}，' if status else 'QCE 请求失败，') + fallback), status
        )

    def request(self, path, body=None):
        import http.client

        if not path.startswith('/') or path.startswith('//'):
            raise ValueError('非法API路径')
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'},
        )
        try:
            with self.op.open(req, timeout=self.timeout) as r:
                result = json.load(r)
        except urllib.error.HTTPError as e:
            with e:
                if 300 <= e.code < 400:
                    raise QCEError('已阻止 QQ 导出服务重定向，请核对本机 QCE 地址', e.code) from None
                try:
                    data = json.loads(e.read(16384))
                except (ValueError, OSError, http.client.HTTPException, RecursionError):
                    data = {}
            raise self._failure(data if isinstance(data, dict) else {}, e.code) from None
        except (TimeoutError, http.client.IncompleteRead):
            raise QCEError('QQ 导出服务响应超时，请保持导出窗口开启并确认已登录。', 504) from None
        except (OSError, http.client.HTTPException):
            raise QCEError(
                '无法连接 QQ 导出服务，请启动 QQ 导出组件并扫码登录。仅打开普通 QQ 无法连接。若已启动，请核对 QCE 地址与端口。',
                503,
            ) from None
        except (ValueError, RecursionError):
            raise QCEError('QQ 导出服务未返回有效的 JSON，请核对 QCE 地址和版本。', 502) from None
        if not isinstance(result, dict):
            raise QCEError('QQ 导出服务响应格式异常，请核对地址和版本。', 502)
        if not result.get('success', True):
            raise self._failure(result)
        data = result.get('data', result)
        if not isinstance(data, dict):
            raise QCEError('QQ 导出服务未返回有效数据，请核对地址和版本。', 502)
        return data

    def health(self):
        data = self.request('/health')
        if (
            not isinstance(data, dict)
            or data.get('status') != 'healthy'
            or data.get('mode') not in ('plugin', 'standalone')
            or type(data.get('online')) is not bool
        ):
            raise QCEError('这个端口没有返回受支持的 QQChatExporter 状态，请核对服务地址。', 502)
        return data

    def sessions(self, stop=None, *, force_refresh=False):
        from qq_sessions import list_sessions

        self.session_warnings = ()
        sessions, self.session_warnings = list_sessions(self.request, stop, force_refresh=force_refresh)
        return sessions

    def _wait_task(self, task, fmt, log, stop):
        tid = task.get('taskId')
        if not isinstance(tid, str) or not tid or tid in ('.', '..'):
            raise QCEError('QQ 导出服务未返回任务编号，请先在 QCE 任务页查看结果。', 502)
        url = '/api/tasks/' + urllib.parse.quote(tid, safe='')
        failures = 0
        while True:
            if stop.is_set():
                try:
                    self.request(url + '/cancel', {})
                except QCEError:
                    raise Cancelled('已停止等待，未能确认 QQ 任务已取消，请在 QCE 任务页查看。') from None
                raise Cancelled('已停止 QQ 导出任务')
            try:
                state = self.request(url)
            except QCEError as exc:
                # Only repeat idempotent status reads. Reposting an export can create duplicates.
                if exc.status not in (408, 429, 500, 503, 504) or failures >= 3:
                    raise
                failures += 1
                log(f'QQ 任务查询暂时中断，正在重连（{failures}/3）')
                stop.wait(2 ** (failures - 1))
                continue
            failures = 0
            status = state.get('status')
            if state.get('taskId', tid) != tid:
                raise QCEError('QQ 导出任务编号不一致，请检查 QCE 任务页。', 502)
            if status == 'completed':
                return state
            if status in ('cancelled', 'canceled'):
                raise Cancelled('QQ 导出任务已取消')
            if status in ('failed', 'error'):
                raise self._failure(state, state.get('errorHttpStatus'))
            if status not in ('queued', 'pending', 'running'):
                raise QCEError('QQ 导出任务状态无法识别，请检查 QCE 任务页。', 502)
            progress = state.get('progress')
            percent = min(100, max(0, progress)) if type(progress) in (int, float) else 0
            log(f'{fmt}：{percent:g}% ' + ('正在导出' if status == 'running' else '等待 QQ 导出任务开始'))
            stop.wait(2)

    def export(self, peer, dest, filter_, log, stop, roaming=False, messages_only=False):
        from qq_sessions import export_peer

        self.roaming_partial = False
        target, filters = export_peer(peer, filter_, roaming)
        # Keep the same upper bound if a new message arrives between the two tasks.
        if not messages_only:
            filters.setdefault('endTime', int(time.time()))
        dest = pathlib.Path(dest).resolve()
        source = dest / 'source'
        source.mkdir(parents=True, exist_ok=True)
        paths = []
        formats = [('JSON', '/api/messages/export')]
        if not messages_only:
            formats.append(('STREAMING_ZIP', '/api/messages/export-streaming-zip'))
        for fmt, endpoint in formats:
            if paths and stop.is_set():
                raise Cancelled('已停止 QQ 导出任务')
            # QCE v6.3.2 uses the explicit resource list ahead of skipFileDownload.
            # Keep media messages as placeholders even when downloading no attachments.
            options = {
                'outputDir': str(source.resolve()),
                'includeResourceLinks': not messages_only,
                'includeSystemMessages': True,
                'skipFileDownload': messages_only,
                'skipDownloadResourceTypes': ['image', 'video', 'audio', 'file'] if messages_only else [],
            }
            body = {
                'peer': target,
                'sessionName': peer.get('name') or peer.get('peerName') or '聊天',
                'format': fmt,
                'filter': filters,
                'options': options,
            }
            if roaming:
                endpoint = '/api/messages/roaming/export'
            log('创建 QCE ' + fmt + ' 导出任务')
            task = self.request(endpoint, body)
            state = self._wait_task(task, fmt, log, stop)
            value = state.get('filePath') or task.get('filePath')
            if not isinstance(value, str) or not value:
                raise QCEError('QQ 导出任务没有返回文件路径，请查看 QCE 任务页。', 502)
            path = pathlib.Path(value).resolve()
            if not path.is_relative_to(dest) or not path.is_file():
                raise QCEError('未在所选文件夹找到 QQ 导出文件，请检查 QCE 输出目录和写入权限。')
            paths.append(path)
            scan = state.get('roamingScan')
            if isinstance(scan, dict) and scan.get('partial') is True:
                self.roaming_partial = True
                log('本次 QQ 漫游结果可能不完整，请核对导出范围。')
        return [paths[0], None] if messages_only else paths


def load_messages(source):
    source = pathlib.Path(source)
    if source.is_file() and source.suffix.lower() == '.zip':
        with zipfile.ZipFile(source) as z:
            for n in z.namelist():
                if n.endswith('manifest.json'):
                    meta = json.loads(z.read(n))
                    prefix = n[: -len('manifest.json')]
                    if 'chunked' not in meta:
                        continue
                    msgs = []
                    for c in meta['chunked']['chunks']:
                        msgs.extend(
                            json.loads(l)
                            for l in z.read(prefix + c['relativePath']).decode('utf-8-sig').splitlines()
                            if l.strip()
                        )
                    return validate_messages(meta, msgs)
        raise ValueError('不是QCE JSONL压缩包；请另选结构化消息文件')
    if source.is_dir():
        meta = json.loads((source / 'manifest.json').read_text(encoding='utf-8-sig'))
        msgs = []
        for c in meta['chunked']['chunks']:
            f = safe_child(source, c['relativePath'])
            msgs.extend(json.loads(l) for l in f.read_text(encoding='utf-8-sig').splitlines() if l.strip())
    elif source.suffix.lower() == '.jsonl':
        adjacent = source.parent / 'manifest.json'
        meta = (
            json.loads(adjacent.read_text(encoding='utf-8-sig'))
            if source.name.lower() == 'messages.jsonl' and adjacent.is_file()
            else {}
        )
        msgs = [json.loads(l) for l in source.read_text(encoding='utf-8-sig').splitlines() if l.strip()]
    else:
        meta = json.loads(source.read_text(encoding='utf-8-sig'))
        msgs = meta.get('messages', [])
    return validate_messages(meta, msgs)


def validate_messages(meta, msgs):
    if not msgs:
        raise ValueError('没有找到消息')
    if len({str(m['id']) for m in msgs}) != len(msgs):
        raise ValueError('消息ID重复，不能可靠关联媒体和转写')
    expected = meta.get('statistics', {}).get('totalMessages')
    if expected is not None and expected != len(msgs):
        raise ValueError('消息数量与导出清单不一致')
    return meta, msgs


class Transcriber:
    def __init__(self, model):
        import numpy as np
        from faster_whisper import WhisperModel

        self.np = np
        self.model = WhisperModel(model, device='cpu', compute_type='int8', cpu_threads=4)

    def run(self, path):
        np = self.np
        if path.suffix.lower() == '.wav':
            with wave.open(str(path)) as w:
                if w.getsampwidth() != 2:
                    raise ValueError('WAV不是PCM16')
                rate = w.getframerate()
                channels = w.getnchannels()
                a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
                if channels > 1:
                    a = a.reshape(-1, channels).mean(axis=1)
            if rate != 16000:
                a = np.interp(
                    np.arange(round(len(a) * 16000 / rate)) * rate / 16000, np.arange(len(a)), a
                ).astype(np.float32)
        else:
            import av

            chunks = []
            resampler = av.audio.resampler.AudioResampler(format='s16', layout='mono', rate=16000)
            with av.open(str(path), mode='r') as container:
                for frame in container.decode(audio=0):
                    for res in resampler.resample(frame):
                        chunks.append(res.to_ndarray().reshape(-1))
                for res in resampler.resample(None):
                    chunks.append(res.to_ndarray().reshape(-1))
            a = (
                np.concatenate(chunks).astype(np.float32) / 32768
                if chunks
                else np.zeros(0, dtype=np.float32)
            )
        if len(a) == 0:
            return ''
        segments, _ = self.model.transcribe(
            a, language='zh', beam_size=5, vad_filter=True, condition_on_previous_text=False
        )
        return ''.join(s.text for s in segments).strip()


def bundle(
    source,
    media_zip,
    dest,
    model='',
    transcribe=True,
    log=print,
    stop=None,
    cache_seed=None,
    *,
    group_chat=False,
    resume=None,
):
    from analysis_input import (
        IdentityCheck,
        chat_metadata,
        group_signal,
        message_time,
        normalize_sender,
        reply_target,
    )

    if media_zip is None or not str(media_zip).strip():
        from qq_messages import bundle_messages

        return bundle_messages(source, dest, log, stop, group_chat=group_chat)
    stop = stop or threading.Event()
    dest = pathlib.Path(dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    meta, msgs = load_messages(source)
    log(f'读取 {len(msgs)} 条消息')
    media_root = dest / 'resources'
    media_root.mkdir(exist_ok=True)
    allfiles = []
    with zipfile.ZipFile(media_zip) as z:
        if z.testzip():
            raise ValueError('媒体ZIP校验失败')
        native = json.loads(z.read('data/manifest.json'))
        native_ids = set()
        for c in native['chunks']:
            for line in z.read(c['file']).decode('utf-8-sig').splitlines():
                line = line.strip().rstrip(',')
                if line.startswith('{"id":'):
                    native_ids.add(str(json.loads(line)['id']).removeprefix('msg-'))
        if native_ids != {str(m['id']) for m in msgs}:
            raise ValueError('消息文件和媒体ZIP的消息ID不一致，请选择同一会话和日期范围的两份导出')
        for n in z.namelist():
            if n.startswith('resources/') and not n.endswith('/'):
                path = safe_child(dest, n)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(z.read(n))
                allfiles.append(path)
    # Exact original filename/stem or QCE's hash_filename naming, never size/time guessing.
    file_index = {}
    for f in allfiles:
        file_index.setdefault(f.name.lower(), []).append(f)
        if '_' in f.name:
            file_index.setdefault(f.name.split('_', 1)[1].lower(), []).append(f)
        if f.suffix.lower() == '.wav':
            stem = f.stem.split('_', 1)[-1]
            file_index.setdefault(stem + '.amr', []).append(f)
            file_index.setdefault(stem + '.silk', []).append(f)
    cache_file = dest / 'transcription-cache.json'
    cache = json.loads(cache_file.read_text(encoding='utf-8')) if cache_file.exists() else {}
    engine = None
    # Paired media can disqualify a group, but cannot establish who the user is.
    chat = chat_metadata(meta, group_chat=group_chat or group_signal(native))
    check = IdentityCheck(chat)
    minute = meta.get('timestampPrecision') == 'minute'
    seed = cache_seed or {}
    normalized = []
    attachments = []
    stats = Counter()
    voice_states = Counter()
    for i, m in enumerate(msgs):
        if stop.is_set():
            raise Cancelled('已停止整合聊天记录。')
        content = m.get('content', {})
        elements = content.get('elements', [])
        parts = []
        body = []
        voice_text = []
        seen_media = set()
        for e in elements:
            typ = e.get('type')
            d = e.get('data') or {}
            if typ == 'text':
                t = str(d.get('text') or d.get('content') or '')
                parts.append(t)
                body.append({'type': 'text', 'text': t})
            elif typ in ('image', 'audio', 'video', 'file'):
                fn = str(d.get('filename') or '')
                kind = 'sticker' if typ == 'image' and d.get('subType') == 'sticker' else typ
                if (typ, fn) in seen_media:
                    continue
                seen_media.add((typ, fn))
                candidates = list(dict.fromkeys(file_index.get(fn.lower(), [])))
                path = candidates[0] if len(candidates) == 1 else None
                item = {
                    'type': kind,
                    'filename': fn,
                    'path': path.relative_to(dest).as_posix() if path else None,
                    'available': bool(path),
                    'md5': d.get('md5'),
                    'duration': d.get('duration'),
                }
                stats[kind] += 1
                if not path:
                    stats['missing_' + kind] += 1
                if typ == 'audio':
                    digest = hashlib.sha256(path.read_bytes()).hexdigest() if path else None
                    key = f'{m["id"]}:{digest}:{model}'
                    prior = m.get('voiceTranscription') or {}
                    if prior.get('status') in ('完成', '未识别出语音'):
                        result = {
                            'status': prior['status'],
                            'text': prior.get('text', ''),
                            'origin': 'source',
                            'machineGenerated': True,
                        }
                    elif str(m['id']) in seed and seed[str(m['id'])].get('状态') in (
                        '完成',
                        '未识别出语音',
                    ):
                        sr = seed[str(m['id'])]
                        result = {
                            'status': sr['状态'],
                            'text': sr['转写'],
                            'origin': 'seed',
                            'machineGenerated': True,
                        }
                    elif key in cache and cache[key]['status'] in ('完成', '未识别出语音'):
                        result = cache[key]
                    elif transcribe and path and resume and (saved := resume(key)):
                        result = cache[key] = saved
                        write_json(cache_file, cache)
                    elif not path:
                        result = {'status': '缺失音频', 'text': ''}
                    elif not transcribe:
                        result = {'status': '未转写', 'text': ''}
                    else:
                        if engine is None:
                            if not model:
                                raise ValueError('请选择已下载的Whisper模型目录或模型名称')
                            log('加载本地语音模型')
                            engine = Transcriber(model)
                        try:
                            text = engine.run(path)
                            result = {
                                'status': '完成' if text else '未识别出语音',
                                'text': text,
                                'model': model,
                                'machineGenerated': True,
                            }
                        except Exception as exc:
                            result = {'status': '失败', 'text': '', 'error': str(exc)}
                        cache[key] = result
                        write_json(cache_file, cache)
                    item['transcription'] = result
                    voice_states[result['status']] += 1
                    if result['text']:
                        voice_text.append(result['text'])
                body.append(item)
                attachments.append({'messageId': str(m['id']), **item})
            elif typ in ('face', 'emoji', 'marketface', 'sticker'):
                body.append(
                    {
                        'type': 'qqemoji',
                        'text': str(
                            d.get('text')
                            or d.get('name')
                            or '[' + str(d.get('id') or d.get('faceIndex') or d.get('faceId') or typ) + ']'
                        ),
                        'data': d,
                    }
                )
                stats['qqemoji'] += 1
            elif typ in ('reply', 'quote'):
                body.append({'type': 'reply', 'text': '[引用回复]'})
        target = reply_target(m)
        if (
            not parts
            and not body
            and (target is None or ('elements' not in content and m.get('type') == 'text'))
        ):
            text = content.get('text') or ''
            if isinstance(text, str):
                body = [{'type': 'text', 'text': text}]
                parts = [text]
        if target is not None and not any(item['type'] == 'reply' for item in body):
            body.append({'type': 'reply', 'text': '[引用回复]'})
        text = ''.join(parts)
        unicode_emoji = emojis(text)
        stats['unicodeEmoji'] += len(unicode_emoji)
        sender = normalize_sender(m, chat)
        system = bool(m.get('system') or m.get('type') == 'system')
        check.observe(m, sender, system)
        if not minute and not system and message_time(m)[1] == 'minute':
            minute = True
        normalized.append(
            {
                'id': str(m['id']),
                'timestamp': m.get('timestamp'),
                'time': m.get('time'),
                'sender': sender,
                'system': system,
                'text': text,
                'voiceText': '\n'.join(voice_text),
                'analysisText': '\n'.join([t for t in [text, *voice_text] if t]),
                'emoji': unicode_emoji,
                'parts': body,
                'original': m,
                **(target or {}),
            }
        )
        if i % 100 == 0 or i == len(msgs) - 1:
            log(f'处理消息 {i + 1}/{len(msgs)}，语音：' + str(dict(voice_states)))
    metadata = {'chatInfo': {**(meta.get('chatInfo') or {}), **chat}}
    if minute:
        metadata['timestampPrecision'] = 'minute'
    return save_archive(
        normalized,
        attachments,
        metadata,
        dest,
        dict(stats),
        dict(voice_states),
        log=log,
        group_checked=True,
    )


def save_archive(
    normalized,
    attachments,
    meta,
    dest,
    stats,
    voice_states,
    platform='QQ',
    exporter='QQChatExporter',
    log=print,
    *,
    group_checked=False,
):
    from analysis_input import group_signal

    dest = pathlib.Path(dest)
    msgs = normalized
    chat = meta.get('chatInfo') or {}
    if chat.get('selfConflict') is True:
        for message in msgs:
            message['sender'].pop('isSelf', None)

    with (dest / 'messages.jsonl').open('w', encoding='utf-8') as f:
        for m in normalized:
            f.write(json.dumps(m, ensure_ascii=False) + '\n')
    write_json(dest / 'media-manifest.json', attachments)
    summary = {
        'format': 'chatarchive/1',
        'platform': platform,
        'chat': meta.get('chatInfo', {}),
        'messageCount': len(msgs),
        'firstTime': msgs[0].get('time'),
        'lastTime': msgs[-1].get('time'),
        'media': stats,
        'voiceTranscription': dict(voice_states),
        'historyCompleteness': 'unknown',
        'sourceExporter': exporter,
        'originalMediaNotRecoverable': True,
    }
    if meta.get('timestampPrecision') == 'minute':
        summary['timestampPrecision'] = 'minute'
    is_group = group_signal(meta)
    if group_checked or is_group:
        summary['isGroup'] = is_group
    if is_group:
        summary['analysisEligible'] = False
    write_json(dest / 'manifest.json', summary)
    with (dest / 'analysis.txt').open('w', encoding='utf-8') as f:
        for m in normalized:
            if not m['system'] and m['analysisText']:
                f.write(f'[{m["time"]}] {m["sender"].get("name", "未知")}：{m["analysisText"]}\n')
    data = dest / 'data'
    data.mkdir(exist_ok=True)
    chunks = []
    for i in range(0, len(normalized), 1000):
        name = f'messages-{i // 1000:05d}.js'
        chunks.append('data/' + name)
        view = [
            {k: v for k, v in m.items() if k not in ('original', 'replyToId', 'replyToUid')}
            for m in normalized[i : i + 1000]
        ]
        encoded = (
            json.dumps(view, ensure_ascii=False)
            .replace('<', '\\u003c')
            .replace('\u2028', '\\u2028')
            .replace('\u2029', '\\u2029')
        )
        (data / name).write_text('window.CHAT.push(...' + encoded + ');', encoding='utf-8')
    template = (ROOT / 'viewer.html').read_text(encoding='utf-8')
    template = template.replace(
        '<!--CHUNKS-->', ''.join('<script src="' + x + '"></script>' for x in chunks)
    )
    (dest / 'index.html').write_text(template, encoding='utf-8')
    log('完成：' + str(dest / 'index.html'))
    return summary
