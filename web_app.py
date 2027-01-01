"""Local-only application server for the desktop web interface."""

from __future__ import annotations
import datetime, hashlib, json, os, pathlib, re, secrets, subprocess, sys, tempfile, threading, time, urllib.parse, webbrowser
from contextlib import contextmanager
from archive_text import export_text
from core import ROOT, QCE, QCEError, bundle, Cancelled
from wechat_adapter import export_wechat, bundle_wechat, runtime_path
from relationship import inspect_archive, prepare_analysis, analyze_prepared
from relationship_report import write_report
from report_flow import ExportReport, saved_group, check_group_stamp
from report_history import ReportHistory
from file_intake import FileIntake
from session_workspace import SessionWorkspace, public_qq_sessions
import mac_sessions
from evidence import EvidenceIndex
from group_report import analyze_group, write_group_report
from relationship_roles import public_roles
import desktop_exporters
import native_share
import screenshot_import
from platform_support import data_root, wechat_supported, require_wechat_support, voice_available
from web_assets import read_web_assets
from web_http import LocalHTTPServer as LocalHTTPServer  # Existing launchers import it from here.
from web_http import make_server as make_http_server

DEMO_SOURCE = ROOT / 'examples' / 'synthetic-chat' / 'messages.jsonl'
WEB_ASSETS = read_web_assets(ROOT)
ONBOARDING_FILE = 'onboarding.local.json'
# Version the tour separately from app releases. No session or user data is persisted.
ONBOARDING_MARKER = b'{"completedVersion":1}\n'


def onboarding_seen():
    try:
        marker = data_root(ROOT) / ONBOARDING_FILE
        if not marker.is_file():
            return False
        with marker.open('rb') as stream:
            return stream.read(len(ONBOARDING_MARKER) + 1) == ONBOARDING_MARKER
    except OSError:
        return False


def finish_onboarding():
    root = data_root(ROOT)
    root.mkdir(parents=True, exist_ok=True)
    # Keep the temporary file on the same volume and close it before replacing on Windows.
    tmp = tempfile.NamedTemporaryFile(dir=root, prefix='.onboarding-', delete=False)
    try:
        with tmp:
            tmp.write(ONBOARDING_MARKER)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, root / ONBOARDING_FILE)
    finally:
        pathlib.Path(tmp.name).unlink(missing_ok=True)


def model_path():
    for root in [ROOT / 'models', ROOT.parent.parent / 'work/voice-runtime/models']:
        for p in root.glob('models--Systran--faster-whisper-small/snapshots/*'):
            if (p / 'model.bin').exists():
                return str(p)
    return 'small'


def date_filter(begin='', end=''):
    result = {}
    for value, key, tail in [(begin, 'startTime', False), (end, 'endTime', True)]:
        if not value:
            continue
        try:
            d = datetime.datetime.strptime(value, '%Y-%m-%d').replace(
                tzinfo=datetime.timezone(datetime.timedelta(hours=8))
            )
        except ValueError:
            raise ValueError('日期请使用 YYYY-MM-DD 格式') from None
        if tail:
            d += datetime.timedelta(days=1, seconds=-1)
        result[key] = int(d.timestamp())
    if result.get('startTime', 0) > result.get('endTime', 2**63):
        raise ValueError('开始日期不能晚于结束日期')
    return result


class Controller:
    def __init__(self):
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.last = None
        self.sessions = []
        self.token = ''
        self.logs = []
        self.seq = 0
        self.analysis_last = None
        self.analysis_preview = None
        self.flow = None
        self.screenshots = screenshot_import.ScreenshotImport()
        self.history = ReportHistory(data_root(ROOT))
        self.intake = FileIntake()
        self.workspace = SessionWorkspace(data_root(ROOT))
        self.qq_public = []
        self.qq_revision = 0
        self.qq_address = None
        self.evidence = None
        self.state = {
            'busy': False,
            'operation': None,
            'status': 'ready',
            'stage': '准备好后，开始创建你的聊天档案。',
            'progress': None,
            'messageCount': None,
            'voiceCount': None,
            'result': False,
            'summary': None,
            'connection': '未连接',
            'wechatSupported': wechat_supported(),
            'wechatReady': wechat_supported() and (runtime_path() / 'wechatauto').exists(),
        }
        self.snapshot_revision = 0
        self.refresh_platform()
        self.state.update(
            analysisArchive='',
            analysisResult=False,
            analysisReportUrl='',
            analysisHistoryId='',
            analysisSummary=None,
            evidenceId='',
            evidenceAvailable=False,
        )
        security = pathlib.Path.home() / '.qq-chat-exporter/security.json'
        if security.exists():
            try:
                self.token = json.loads(security.read_text(encoding='utf-8'))['accessToken']
            except Exception:
                pass

    def refresh_platform(self):
        status = desktop_exporters.status()
        self.state.update(status, **native_share.share_status())
        if sys.platform == 'darwin':
            self.state['wechatReady'] = status.get('wechatReady', False)

    def snapshot(self):
        with self.lock:
            if not self.state.get('localIO'):
                self.workspace.clients.expire()
            if (
                self.analysis_preview is not None
                and time.monotonic() - self.analysis_preview['created'] > 900
            ):
                self.analysis_preview = None
            self.refresh_platform()
            # Responses from a polling request and an explicit refresh may arrive out of order.
            self.snapshot_revision += 1
            return {
                **self.state,
                'snapshotRevision': self.snapshot_revision,
                'reportFlow': self.flow.public() if self.flow else None,
                'logs': list(self.logs),
                'sessions': self.qq_public,
                'sessionsRevision': self.qq_revision,
            }

    def set_qq_sessions(self, address, token, sessions, client):
        visible = public_qq_sessions(sessions)
        with self.lock:
            if self.state.get('operation') == 'connect' and self.stop.is_set():
                raise Cancelled('已停止连接 QQ。')
            self.token = token
            self.sessions = sessions
            self.qq_public = visible
            self.qq_revision += 1
            self.qq_address = address.rstrip('/')
            hint = (
                '已连接 QQ，选择好友或群聊即可导出。'
                if sessions
                else '暂时没有可用会话，请检查是否登录后刷新。'
            )
            warnings = getattr(client, 'session_warnings', ())
            self.state.update(
                connection=f'已连接 · {len(sessions)} 个会话',
                status='connected',
                stage=hint,
                qqWarnings=list(warnings) if isinstance(warnings, tuple) else [],
            )

    def log(self, message):
        with self.lock:
            self.seq += 1
            self.logs.append(
                {'id': self.seq, 'time': datetime.datetime.now().strftime('%H:%M:%S'), 'text': str(message)}
            )
            self.logs = self.logs[-160:]
            if self.state['status'] == 'running':
                self.state['stage'] = str(message)
                match = re.search(r'(?:处理消息|整合微信消息)\s+(\d+)/(\d+)', str(message))
                percent = re.search(r'：\s*(\d+(?:\.\d+)?)%', str(message))
                analysis_batch = re.search(r'AI (?:分析)?批次\s+(\d+)/(\d+)', str(message))
                if self.state['operation'] == 'analyze' and analysis_batch:
                    self.state['progress'] = min(
                        int(analysis_batch[1]) / max(int(analysis_batch[2]), 1) * 85, 85
                    )
                elif self.state['operation'] == 'analyze' and '正在综合' in str(message):
                    self.state['progress'] = 90
                elif self.state['operation'] == 'analyze' and '正在绘制' in str(message):
                    self.state['progress'] = 95
                elif match:
                    self.state.update(
                        progress=min(int(match[1]) / max(int(match[2]), 1) * 100, 100),
                        messageCount=int(match[1]),
                    )
                elif percent:
                    self.state['progress'] = min(float(percent[1]), 100)
                elif '创建 QCE' in str(message) or '加载本地语音模型' in str(message):
                    self.state['progress'] = None

    def launch(self, operation, job):
        with self.lock:
            if self.state['busy']:
                raise ValueError('已有任务正在运行，请等待完成或停止任务')
            if operation == 'connect':
                self.sessions = []
                self.qq_public = []
                self.qq_address = ''
                self.state.update(connection='正在连接…', qqWarnings=[])
            if operation in ('import', 'export'):
                # The previous archive stays available for manual analysis and history.
                # Only select_archive() may enable actions on the current task card.
                self.state.update(result=False, summary=None)
            self.stop.clear()
            self.state.update(
                busy=True, operation=operation, status='running', stage='正在准备，请稍候。', progress=None
            )
            if operation not in ('connect', 'analyze', 'report'):
                self.state.update(messageCount=None, voiceCount=None)

        def run():
            try:
                job()
            except Cancelled as e:
                self.log(str(e))
                with self.lock:
                    self.state.update(status='stopped', stage=str(e), progress=None)
            except Exception as e:
                self.log(str(e))
                with self.lock:
                    self.state.update(status='error', stage=str(e), progress=None)
                    if operation == 'connect':
                        self.state['connection'] = '连接失败'
            finally:
                with self.lock:
                    if self.flow and self.flow.phase == 'archiving' and operation in ('import', 'export'):
                        self.flow = None
                    self.state['busy'] = False

        threading.Thread(target=run, daemon=True).start()

    def connect(self, payload):
        token = payload.get('token') or desktop_exporters.refresh_qce_token() or self.token
        client = QCE(payload.get('address') or 'http://127.0.0.1:40653', token)

        def job():
            sessions = client.sessions(stop=self.stop)
            self.set_qq_sessions(
                payload.get('address') or 'http://127.0.0.1:40653', token, sessions, client
            )
            self.log(f'已读取 {len(sessions)} 个会话')

        self.launch('connect', job)

    @contextmanager
    def local_io(self, operation):
        # Serialize file work with imports, without replacing the last archive or its summary.
        with self.lock:
            if self.state['busy']:
                raise ValueError('请等待当前任务完成后再操作')
            self.state.update(busy=True, localIO=operation)
            self.stop.clear()
        try:
            yield
        finally:
            with self.lock:
                self.state.update(busy=False)
                self.state.pop('localIO', None)

    def wechat_participants(self, p):
        from wechat_native import preview_participants

        if set(p) != {'source'} or not isinstance(p['source'], str) or not p['source'].strip():
            raise ValueError('请选择微信聊天 TXT 或 ZIP')
        src = pathlib.Path(p['source'].strip()).expanduser().resolve()
        if not src.exists() or not (
            src.is_dir() or (src.is_file() and src.suffix.lower() in ('.txt', '.zip'))
        ):
            raise ValueError('请选择微信聊天 TXT、ZIP 或对应的文件夹')
        with self.local_io('participants'):
            return preview_participants(src, self.stop)

    def save_text(self, p):
        with self.local_io('save-text'):
            if self.last is None or p.get('archive') != str(self.last):
                raise ValueError('当前档案已变化，请核对后重试')
            if set(p) != {'archive', 'format'} or p['format'] not in ('txt', 'csv'):
                raise ValueError('请选择 TXT 或 CSV')
            return export_text(self.last, p['format'], self.stop)

    def select_archive(self, target):
        # Call under the controller lock. Leave previous reports on disk, but never
        # present one as the analysis of a newly exported conversation.
        self.last = target
        self.analysis_preview = None
        self.reset_report()
        self.state.update(
            analysisArchive=str(target), archiveRevision=secrets.token_urlsafe(12), result=True
        )

    def reset_report(self):
        self.analysis_last = self.evidence = None
        self.state.update(
            analysisResult=False,
            analysisReportUrl='',
            analysisHistoryId='',
            analysisSummary=None,
            evidenceId='',
            evidenceAvailable=False,
        )

    def read_evidence(self, p):
        with self.lock:
            if (
                self.state['busy']
                or not self.state['evidenceAvailable']
                or set(p) != {'id'}
                or p['id'] != self.state['evidenceId']
                or self.evidence is None
            ):
                raise ValueError('这份报告的会话依据已失效，请重新分析后查看。')
            return self.evidence.read()

    def resume_report(self, p):
        with self.lock:
            if self.state['busy'] or self.flow is None:
                raise ValueError('任务已变化，请查看当前导出结果')
            flow, target, summary = self.flow, self.last, self.state['summary']
            identity = flow.resume(p, target)
            self.workspace.consume_saved(self, flow)
            self.launch('report', lambda: flow.run(self, target, summary, identity))

    def start(self, p):
        flow = ExportReport.from_payload(p.get('reportFlow'))
        platform = p.get('platform')
        mode = p.get('mode')
        transcribe = bool(p.get('transcribe', True))
        if platform not in ('QQ', 'WeChat') or mode not in ('direct', 'import'):
            raise ValueError('请选择QQ或微信以及导出方式')
        if not str(p.get('output') or '').strip():
            raise ValueError('请选择保存位置')
        dest = pathlib.Path(p['output']).expanduser().resolve()
        model = str(p.get('model') or model_path())
        filters = date_filter(p.get('begin', ''), p.get('end', '')) if mode == 'direct' else {}
        client = peer = None
        keyword = str(p.get('keyword') or '').strip()
        dbdir = str(p.get('dbDir') or '').strip()
        src = str(p.get('source') or '').strip()
        media = str(p.get('media') or '').strip()
        roaming = bool(p.get('roaming', False))
        messages_only = p.get('messagesOnly', False)
        if not isinstance(messages_only, bool) or (messages_only and (mode, platform) != ('direct', 'QQ')):
            raise ValueError('仅消息选项适用于 QQ 直接导出')
        group = p.get('confirmedGroup')
        confirmed = p.get('confirmedSelf')
        if group is not None:
            if (
                (mode, platform) != ('import', 'WeChat')
                or confirmed is not None
                or not isinstance(group, dict)
                or set(group) != {'groupChat', 'fingerprint'}
                or group['groupChat'] is not True
                or not isinstance(group['fingerprint'], str)
                or not group['fingerprint']
            ):
                raise ValueError('请重新核对微信记录，确认选段来自同一个群聊')
        if confirmed is not None:
            if (
                (mode, platform) != ('import', 'WeChat')
                or not isinstance(confirmed, dict)
                or set(confirmed) != {'name', 'privateChat', 'fingerprint'}
                or confirmed['privateChat'] is not True
                or not isinstance(confirmed['name'], str)
                or not confirmed['name'].strip()
                or not isinstance(confirmed['fingerprint'], str)
                or not confirmed['fingerprint']
            ):
                raise ValueError('请重新核对微信双人聊天及本人身份')
        if mode == 'direct' and platform == 'QQ':
            index = p.get('session')
            with self.lock:
                if type(index) is not int or not 0 <= index < len(self.sessions):
                    raise ValueError('请先连接QQ并选择好友或群聊')
                if self.qq_public:
                    if p.get('sessionKey') != self.qq_public[index]['key']:
                        raise ValueError('会话列表已更新，请重新选择 QQ 会话。')
                    if (p.get('address') or 'http://127.0.0.1:40653').rstrip('/') != self.qq_address or (
                        p.get('token') and p['token'] != self.token
                    ):
                        raise ValueError('连接信息已改变，请重新连接并选择 QQ 会话。')
                peer = dict(self.sessions[index])
            client = QCE(p.get('address') or 'http://127.0.0.1:40653', p.get('token') or self.token)
            if roaming and (int(peer['chatType']) != 1 or len(filters) != 2):
                raise ValueError('私聊漫游需要填写完整日期范围')
            identity = [platform, peer['chatType'], peer['peerUid'], filters]
            if messages_only:
                identity.append('messages-only')
            if roaming:
                identity.append('roaming')
        elif mode == 'direct':
            require_wechat_support()
            if not keyword:
                raise ValueError('请填写微信好友准确备注、昵称或群名')
            if dbdir and not pathlib.Path(dbdir).is_dir():
                raise ValueError('微信数据目录不存在')
            if not self.snapshot()['wechatReady']:
                raise ValueError('请先安装 Windows 微信组件')
            identity = [platform, keyword, dbdir, filters]
        else:
            if not src or not pathlib.Path(src).exists():
                raise ValueError('请选择消息导出文件或目录')
            if platform == 'QQ' and media and not pathlib.Path(media).is_file():
                raise ValueError('请检查 QQ 媒体 ZIP 路径，或移除媒体包后只导入消息')
            identity = [
                platform,
                str(pathlib.Path(src).resolve()),
                str(pathlib.Path(media).resolve()) if platform == 'QQ' and media else '',
            ]
            if group is not None:
                identity.extend(['group', group['fingerprint']])
            if confirmed is not None:
                identity.extend([confirmed['name'], confirmed['fingerprint']])
        target = dest / (
            'chat-'
            + hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[
                :12
            ]
        )

        def job():
            if platform == 'WeChat':
                source = (
                    export_wechat(keyword, target, dbdir, self.log, self.stop, filters)
                    if mode == 'direct'
                    else src
                )
                options = {'confirmed_self': confirmed} if confirmed is not None else {}
                if group is not None:
                    options['confirmed_group'] = group
                summary = bundle_wechat(
                    source, target, model, transcribe, self.log, self.stop, filters, **options
                )
            else:
                options = {'messages_only': True} if messages_only else {}
                a, b = (
                    client.export(peer, target, filters, self.log, self.stop, roaming, **options)
                    if client
                    else (src, media)
                )
                summary = bundle(
                    a,
                    b,
                    target,
                    model,
                    transcribe,
                    self.log,
                    self.stop,
                    **({'group_chat': True} if peer and int(peer['chatType']) == 2 else {}),
                )
                if client and getattr(client, 'roaming_partial', False) is True:
                    from core import write_json

                    summary['historyCompleteness'] = 'partial'
                    summary.setdefault('warnings', []).append(
                        'QQ 漫游仅返回了部分结果，本次报告只覆盖收到的消息。'
                    )
                    write_json(target / 'manifest.json', summary)
            stage = '聊天档案已保存，可另存为 TXT 或 CSV，也可以继续分析。'
            if summary.get('isGroup') is True:
                stage = '群聊档案已保存，可在「关系分析」中读取并生成群聊报告。'
            elif summary.get('analysisEligible') is False:
                stage = '聊天档案已保存，可以浏览和另存。关系分析需要身份明确的双人私聊。'
            with self.lock:
                self.select_archive(target)
                self.state.update(
                    status='complete',
                    stage=stage,
                    progress=100,
                    messageCount=summary['messageCount'],
                    voiceCount=summary['voiceTranscription'].get('完成', 0),
                    summary=summary,
                )
            self.log('档案已保存：' + str(target))
            if flow:
                flow.run(self, target, summary)

        with self.lock:
            if self.state['busy']:
                raise ValueError('已有任务正在运行，请等待完成或停止任务')
            self.flow = flow
            self.launch('import' if mode == 'import' else 'export', job)

    def inspect_analysis(self, p):
        with self.lock:
            if self.state['busy']:
                raise ValueError('当前任务正在运行，请等待完成后加载档案')
            source = str(p.get('archive') or self.state['analysisArchive'] or '').strip()
        if not source:
            raise ValueError('请先导出聊天记录，或选择已有档案文件夹')
        group = saved_group(source) if not p.get('flowId') else None
        if group:
            return {
                'groupArchive': True,
                'participants': [],
                'messageCount': group['preview']['coverage']['totalMessages'],
                'quality': {'isGroup': True},
                'sourceFormat': 'chatarchive/1',
            }
        inspected = inspect_archive(source)
        if p.get('flowId'):
            with self.lock:
                if self.flow is None or self.flow.id != p['flowId'] or str(self.last) != source:
                    raise ValueError('当前任务已变化，请重新选择档案并核对身份。')
                self.flow.check_archive()
                inspected['selectedIndex'] = self.flow.public().get('selectedIndex')
        quality = inspected['quality']
        warnings = list(quality.get('warnings', []))
        if quality.get('unresolvedSenders'):
            warnings.append(f'有 {quality["unresolvedSenders"]} 条消息身份未确认，需要修复导出映射后分析')
        if quality.get('invalidTimes'):
            warnings.append(f'{quality["invalidTimes"]} 条消息时间无效，将从统计中排除')
        if quality.get('isGroup') or len(inspected['participants']) != 2:
            warnings.append('双人报告需要两位可识别的发言者。群聊源文件请从「聊天导出」整合并生成报告。')
        if not quality.get('identitySource') and any(
            person.get('identityFromName') for person in inspected['participants']
        ):
            warnings.append('部分身份依据显示名区分，请留意改名或重名')
        quality['warnings'] = warnings
        return inspected

    def prepare_analysis(self, p):
        with self.lock:
            if self.state['busy']:
                raise ValueError('当前任务正在运行，请等待完成后预览分析')
            source = str(p.get('archive') or self.state['analysisArchive'] or '').strip()
        if not source:
            raise ValueError('请选择聊天档案')
        options = {
            key: p[key]
            for key in ('selfId', 'selfRole', 'begin', 'end', 'customPrompt', 'batchChars', 'mode')
            if key in p
        }
        if options.get('mode') == 'local':
            options.pop('customPrompt', None)
        destination = None
        if options.get('mode') == 'ai':
            from relationship import api_destination

            destination = api_destination(p.get('endpoint'), p.get('model'))
        if p.get('relationship') == 'group':
            if set(p) != {'archive', 'mode', 'relationship'} or options.get('mode') != 'local':
                raise ValueError('群聊只支持本机统计，请读取已保存的群聊档案。')
            prepared = saved_group(source)
            if not prepared:
                raise ValueError('请从「聊天导出」整合群聊记录，核对后生成报告。')
        else:
            prepared = prepare_analysis(source, p.get('relationship', 'friend'), options)
        preview_id = secrets.token_urlsafe(24)
        with self.lock:
            if self.state['busy']:
                raise ValueError('当前任务正在运行，请稍后重新预览')
            self.analysis_preview = {
                'id': preview_id,
                'created': time.monotonic(),
                'prepared': prepared,
                'destination': destination,
            }
        if prepared.get('_localOnly'):
            # The local screen needs only a handle. Avoid returning chat text, prompts
            # or a serialized copy of the archive to the renderer.
            return {
                'previewId': preview_id,
                'preview': {'canUseAI': False, 'coverage': prepared['preview']['coverage']},
            }
        return {'previewId': preview_id, 'preview': prepared['preview']}

    def start_analysis(self, p):
        mode = p.get('mode', 'local')
        if mode not in ('local', 'ai'):
            raise ValueError('请选择本地统计或 AI 分析')
        config = None
        if mode == 'ai':
            if p.get('consent') is not True:
                raise ValueError('请查看发送预览，并勾选允许向指定 AI 服务发送这些内容')
            from relationship import validate_api_config

            config = validate_api_config(
                {
                    'endpoint': p.get('endpoint', ''),
                    'model': p.get('model', ''),
                    'apiKey': p.get('apiKey', ''),
                }
            )
        with self.lock:
            if self.state['busy']:
                raise ValueError('已有任务正在运行，请稍后开始分析')
            preview = self.analysis_preview
            if not preview or not secrets.compare_digest(str(p.get('previewId', '')), preview['id']):
                raise ValueError('请先预览本次分析内容')
            if time.monotonic() - preview['created'] > 900:
                raise ValueError('预览已过期，请重新生成预览')
            prepared = preview['prepared']
            if mode == 'ai' and prepared.get('_localOnly'):
                raise ValueError('离线任务不可发送，请重新预览 AI 分析内容')
            if (
                mode == 'ai'
                and preview.get('destination')
                and preview['destination'] != (config['endpoint'], config['model'])
            ):
                raise ValueError('AI 服务地址或模型已改变，请重新预览并授权')
            self.flow = None
            self.reset_report()
            self.launch('analyze', lambda: self.generate_report(prepared, config))
            self.analysis_preview = None

    def generate_report(self, prepared, config=None, flow=None):
        # Shared publication path for manual analysis, synthetic demos and exports.
        source = pathlib.Path(prepared['_sourcePath'])
        parent = source.parent if source.is_file() else source
        demo = source.resolve() == DEMO_SOURCE.resolve()
        if demo:
            parent = data_root(ROOT) / 'exports' / 'synthetic-chat'
        elif self.intake.owns(source):
            parent = data_root(ROOT) / 'exports' / 'imported-reports'
        target = (
            parent
            / 'relationship-reports'
            / (datetime.datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(3))
        )
        is_group = bool(flow and flow.is_group) or '_groupStamp' in prepared
        check_group_stamp(prepared)
        evidence = None
        if is_group:
            self.log('开始群聊分析：只在本机统计')
            report = analyze_group(source, stop=self.stop)
        else:
            self.log('开始关系分析：' + prepared['preview']['relationshipLabel'])
            try:
                report = analyze_prepared(prepared, config, self.log, self.stop)
            finally:
                if config is not None:
                    config.clear()
            try:
                evidence = EvidenceIndex(prepared, report)
            except Exception:
                self.log('本次无法提供上下文回看，报告仍将保存。')
        if demo:
            report['summary'] = '本报告使用程序生成的示例对话，仅用于演示。' + report['summary']
        if self.stop.is_set():
            raise Cancelled('关系分析已停止，没有发布新报告')
        if flow:
            flow.check_archive()
            with self.lock:
                flow.update('writing', '正在绘制图表与生成报告')
                self.state.update(progress=92)
        self.log('正在绘制图表与生成报告')
        # Stage the HTML and JSON together on the same volume. On cancellation or
        # a write failure, never expose a half-written report in the output folder.
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.draft-', dir=target.parent) as temporary:
            staged = pathlib.Path(temporary) / 'ready'
            writer = write_group_report if is_group else write_report
            path = target / pathlib.Path(writer(report, staged)).name
            with self.lock:
                if self.stop.is_set():
                    raise Cancelled('关系分析已停止，没有发布新报告')
                if flow:
                    flow.check_archive()
                check_group_stamp(prepared)
                staged.rename(target)
                self.publish_report(report, path, flow, demo, evidence)
        self.log(('群聊' if is_group else '关系') + '报告已保存：' + str(path))

    def publish_report(self, report, path, flow, demo, evidence):
        self.analysis_last = path.parent
        self.evidence = evidence if evidence is not None and evidence.available else None
        self.state.update(
            evidenceAvailable=self.evidence is not None,
            evidenceId=secrets.token_urlsafe(20) if self.evidence is not None else '',
        )
        entry = None
        if not demo:
            try:
                entry = self.history.record(path.parent, report)
                if flow:
                    flow.bookmark = entry
            except Exception:
                self.log('报告已生成，但无法写入本机历史。可在报告文件夹中查看。')
        failed_ai = report.get('aiStatus', {}).get('state') == 'failed'
        stage = (
            'AI 分析未完成，已生成本地统计报告。详情见报告与处理记录。'
            if failed_ai
            else '关系报告已生成。可查看互动节奏、情感线索与沟通建议。'
        )
        if report.get('relationship') == 'group':
            stage = '群聊统计报告已生成。'
        if flow:
            stage = '聊天档案和离线报告均已保存。'
            flow.update('complete', stage)
        self.state.update(
            status='complete',
            stage=stage,
            progress=100,
            analysisResult=True,
            analysisReportUrl='/analysis/report.html',
            analysisHistoryId=entry['id'] if entry else '',
            analysisSummary={
                'relationshipLabel': report['relationshipLabel'],
                'relationship': report.get('relationship'),
                'selfRoleLabel': report.get('selfRoleLabel', ''),
                'memberCount': report['stats'].get('memberCount'),
                'replyCount': report['stats'].get('replyCount'),
                'mode': 'local_fallback' if failed_ai else report['mode'],
                'messageCount': report['stats'].get('messageCount', 0),
                'coverage': report.get('coverage', {}),
                'sentiment': report.get('sentiment', {}).get('counts', {}),
                'demo': demo,
            },
        )

    def install(self):
        require_wechat_support()
        if sys.platform == 'darwin':
            self.component_action('install-wechat')
            return

        def job():
            from setup_wechat import install

            def log(s):
                if self.stop.is_set():
                    raise Cancelled('安装已停止，可重新安装继续')
                self.log(s)

            install(data_root(ROOT) / '.wechat-packages', log)
            with self.lock:
                self.state.update(
                    wechatReady=True,
                    status='installed',
                    stage='微信组件已就绪，可以开始导出。',
                    progress=100,
                )

        self.launch('install', job)

    def component_action(self, action, payload=None):
        if sys.platform == 'darwin' and action in (
            'install-wechat',
            'init-wechat',
            'check-wechat',
            'restore-wechat',
            'diagnose-wechat',
            'confirm-wechat-install',
        ):
            require_wechat_support()  # Retired Mac actions fail before any process/file access.
        if action not in (
            'install-qq',
            'start-qq',
            'prepare-qq',
            'install-wechat',
            'init-wechat',
            'check-wechat',
        ):
            raise ValueError('未知组件操作')

        def job():
            if action == 'prepare-qq':
                self.prepare_qq(payload or {})
                return
            if action == 'install-qq':
                desktop_exporters.install_component('qce', self.log, self.stop)
                stage = 'QQ 组件已安装。请先退出桌面 QQ，再点击启动服务，在终端扫码后点击连接 QQ。'
            elif action == 'start-qq':
                desktop_exporters.start_qce()
                stage = '已打开 QQ 导出终端；请按提示扫码登录，完成后点击连接 QQ。'
            elif action == 'install-wechat':
                desktop_exporters.install_component('wxvault', self.log, self.stop)
                stage = '微信组件已准备好。保持原微信登录，点击连接已登录微信。'
            elif action == 'init-wechat':
                desktop_exporters.initialize_wechat(str((payload or {}).get('dbDir') or ''))
                stage = '已打开授权终端。请查看微信区域的当前步骤；无需退出微信或重新登录。'
            else:
                if desktop_exporters.connection_status().get('active'):
                    raise ValueError('微信连接仍在进行，请先完成或取消本次连接')
                result = desktop_exporters.run_wxvault(['sessions', '--limit', '1', '--json'], self.stop)
                if result.get('meta', {}).get('unknown_shards') or result.get('meta', {}).get(
                    'status'
                ) not in (None, 'ok'):
                    raise ValueError('部分聊天尚不能读取，请查看微信连接帮助')
                desktop_exporters.mark_wechat_verified()
                stage = '微信本地读取连接已验证，请填写联系人或群名并开始导出。'
            self.log(stage)
            with self.lock:
                self.state.update(status='ready', stage=stage, progress=None)

        self.launch('connect' if action == 'prepare-qq' else 'component', job)

    def prepare_qq(self, payload):
        address = payload.get('address') or 'http://127.0.0.1:40653'
        QCE(address)  # Validate before installing or starting anything.
        parsed = urllib.parse.urlsplit(address)
        desktop_exporters.check_stop(self.stop)
        if not desktop_exporters.local_port_open(parsed.hostname, parsed.port or 80):
            if parsed.port != 40653:
                raise ValueError('自定义地址没有服务，请检查端口；默认安装请恢复 http://127.0.0.1:40653')
            desktop_exporters.install_component('qce', self.log, self.stop)
            desktop_exporters.check_stop(self.stop)
            desktop_exporters.start_qce()
        self.log('正在连接 QQ。若客户端要求扫码，登录后会自动显示会话。')
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            desktop_exporters.check_stop(self.stop)
            token = payload.get('token') or desktop_exporters.refresh_qce_token() or self.token
            try:
                client = QCE(address, token, timeout=4)
                health = client.health()
                if health.get('mode') == 'standalone':
                    raise QCEError(
                        'QQChatExporter 当前是只查看旧文件的独立模式，不能读取新的聊天。请在原版界面确认模式，关闭独立模式后启动完整 QQ 导出服务。',
                        409,
                    )
                if health.get('online') is False:
                    self.log('QQ 导出服务已启动，账号尚未登录。请在导出窗口完成扫码。')
                    self.stop.wait(2)
                    continue
                client.timeout = 15
                sessions = client.sessions(stop=self.stop, force_refresh=True)
            except Cancelled:
                raise
            except QCEError as error:
                if error.status not in (503, 504):
                    raise
                self.stop.wait(2)
                continue
            except (RuntimeError, OSError):
                self.stop.wait(2)
                continue
            desktop_exporters.check_stop(self.stop)
            self.set_qq_sessions(address, token, sessions, client)
            return
        raise ValueError(
            '等待 QQ 登录超时。请打开导出终端查看二维码；完成扫码后再点击连接。若终端已经退出，请先完全退出普通 QQ，再准备并连接。'
        )

    def cancel(self):
        with self.lock:
            if not self.state['busy']:
                return
            if (
                self.state['status'] == 'complete'
                and not self.state.get('localIO')
                and self.state.get('analysisResult')
            ):
                return
            if self.state.get('localIO'):
                self.stop.set()
                return
            if self.state['operation'] == 'connect':
                self.state['connection'] = '已停止连接'
            self.stop.set()
            self.state.update(status='stopping', stage='正在结束当前阶段，请稍候。已完成的档案会保留。')


def _desktop_config(controller):
    return {
        'macSessions': mac_sessions.available(),
        'relationshipRoles': public_roles(),
        'onboardingSeen': onboarding_seen(),
        'demoArchive': str(DEMO_SOURCE) if DEMO_SOURCE.is_file() else '',
        'screenshotAvailable': screenshot_import.capability(),
        'output': str(data_root(ROOT) / 'exports'),
        **desktop_exporters.status(),
        **native_share.share_status(),
        'wechatSupported': wechat_supported(),
        'voiceAvailable': voice_available(),
        'model': model_path(),
        'address': 'http://127.0.0.1:40653',
        'tokenDetected': bool(controller.token),
        'wechatReady': controller.state['wechatReady'],
    }


def make_server(controller=None, port=0):
    return make_http_server(
        controller or Controller(),
        port,
        web_dir=ROOT / 'web',
        assets=WEB_ASSETS,
        config=_desktop_config,
        diagnostics=lambda: desktop_exporters.diagnostics(),
        finish_onboarding=lambda: finish_onboarding(),
    )


def browser_candidates():
    # Prefer a known installed browser instead of relying solely on URL association.
    if sys.platform != 'win32':
        return []
    bases = [
        pathlib.Path(os.environ.get('PROGRAMFILES(X86)', 'C:/Program Files (x86)')),
        pathlib.Path(os.environ.get('PROGRAMFILES', 'C:/Program Files')),
        pathlib.Path(os.environ.get('LOCALAPPDATA', str(pathlib.Path.home() / 'AppData/Local'))),
    ]
    return [
        p
        for base in bases
        for suffix in ('Microsoft/Edge/Application/msedge.exe', 'Google/Chrome/Application/chrome.exe')
        if (p := base / suffix).is_file()
    ]


def open_browser_window(url):
    for browser in browser_candidates():
        try:
            process = subprocess.Popen(
                [str(browser), '--app=' + url, '--new-window', '--window-size=1280,880'],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            try:
                code = process.wait(timeout=0.75)
            except subprocess.TimeoutExpired:
                return True
            # A zero exit can mean the existing browser accepted the new window.
            # A fast nonzero exit means this candidate failed; try the next one.
            if code == 0:
                return True
        except OSError:
            continue
    try:
        return bool(webbrowser.open(url))
    except (OSError, webbrowser.Error):
        return False


def run(open_browser=True):
    server = make_server()
    url = f'http://127.0.0.1:{server.server_port}/'
    print('ChatArchive: ' + url, flush=True)
    try:
        writable = data_root(ROOT)
        (writable / 'logs').mkdir(parents=True, exist_ok=True)
        (writable / 'logs/current-url.txt').write_text(url + '\n', encoding='utf-8')
        (writable / '打开界面.html').write_text(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta http-equiv="refresh" content="0;url='
            + url
            + '"><title>打开 ChatArchive</title><p>请保持启动窗口运行。<a href="'
            + url
            + '">打开聊天工具</a></p></html>',
            encoding='utf-8',
        )
    except OSError:
        pass
    print('Keep this window open. If no browser opens, paste the address above into a browser.', flush=True)

    def launch_browser():
        try:
            opened = open_browser_window(url)
        except Exception:
            opened = False
        if not opened:
            print('Browser did not open. Use the local address above or 打开界面.html.', flush=True)

    try:
        # URL associations can block while opening a browser. The local server must
        # still become available for the manual URL/HTML entry in that case.
        ready_path = os.environ.get('CHATARCHIVE_LAUNCH_READY')
        if ready_path:
            ready = pathlib.Path(ready_path)
            temporary = ready.with_suffix('.tmp')
            temporary.write_text(
                json.dumps({'url': url, 'pid': os.getpid(), 'token': server.auth}), encoding='utf-8'
            )
            temporary.replace(ready)
        if open_browser:
            threading.Thread(target=launch_browser, daemon=True).start()
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        server.controller.stop.set()
        while server.controller.snapshot()['busy']:
            time.sleep(0.2)
    finally:
        server.server_close()
        if os.environ.get('CHATARCHIVE_LAUNCH_READY'):
            pathlib.Path(os.environ['CHATARCHIVE_LAUNCH_READY']).unlink(missing_ok=True)


if __name__ == '__main__':
    run()
