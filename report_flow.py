"""One export, one optional local report. No provider config or remote requests."""
from pathlib import Path
import json
from analysis_input import MAX_MANIFEST_BYTES
import secrets

from core import Cancelled
from group_report import is_group_archive
from relationship_roles import validate_self_role
from relationship import IdentityRequired, RELATIONSHIPS, prepare_analysis


def _stamp(folder):
    """Detect a replaced/edited archive before reusing a user's identity choice."""
    files = []
    for name in ('messages.jsonl', 'manifest.json'):
        path = Path(folder) / name
        if not path.is_file() or path.is_symlink():
            raise ValueError('档案文件已变化，请重新读取。')
        info = path.stat()
        files.append((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns))
    return tuple(files)


def saved_group(source):
    """Recognize an explicitly marked, complete local group archive only."""
    path = Path(source).expanduser()
    folder = path.parent if path.is_file() and path.name in ('messages.jsonl', 'manifest.json') else path
    manifest = folder / 'manifest.json'
    if (folder.is_symlink() or manifest.is_symlink() or not manifest.is_file()
            or manifest.stat().st_size > MAX_MANIFEST_BYTES):
        return None
    try:
        meta = json.loads(manifest.read_text(encoding='utf-8-sig'))
    except (ValueError, RecursionError):
        return None
    if not isinstance(meta, dict) or meta.get('format') != 'chatarchive/1' or meta.get('isGroup') is not True:
        return None
    stamp = _stamp(folder)
    count = meta.get('messageCount')
    if type(count) is not int or count <= 0 or not is_group_archive(folder, meta):
        raise ValueError('请重新选择含完整清单和消息的群聊档案。')
    return {'_groupStamp': stamp, '_localOnly': True, '_sourcePath': str(folder.resolve()),
            'preview': {'coverage': {'totalMessages': count, 'sentMessageCount': 0, 'batchCount': 0}}}


def check_group_stamp(prepared):
    if '_groupStamp' in prepared and prepared['_groupStamp'] != _stamp(prepared['_sourcePath']):
        raise ValueError('群聊档案已变化，请重新读取。')


class ExportReport:
    """A session-local job. Only a paused job holds names and participant IDs."""
    def __init__(self, relationship, origin, self_role='', include_groups=False):
        self.relationship = relationship
        self.origin = origin
        self.self_role = validate_self_role(relationship, self_role)
        self.include_groups = include_groups
        self.is_group = False
        self.id = secrets.token_urlsafe(18)
        self.phase = 'archiving'
        self.message = '正在保存聊天档案'
        # Internal only. A repeat window selection may link to a verified
        # bookmark, but no fingerprint or history record goes into public().
        self.source_fingerprint = self.bookmark = None
        self._people = ()
        self._stamp = self._path = self._selected = None

    @classmethod
    def from_payload(cls, value, origin='export'):
        # Old clients and the explicit archive-only option do no further work.
        if value is None:
            return None
        if (not isinstance(value, dict) or not {'mode', 'relationship'} <= set(value)
                or set(value) - {'mode', 'relationship', 'selfRole', 'includeGroups'}
                or type(value.get('includeGroups', False)) is not bool
                or value['mode'] != 'local' or not isinstance(value['relationship'], str)
                or value['relationship'] not in RELATIONSHIPS):
            raise ValueError('自动报告仅支持离线分析，请选择有效的关系视角')
        return cls(value['relationship'], origin, value.get('selfRole', ''), value.get('includeGroups', False))

    def public(self):
        value = {'id': self.id, 'phase': self.phase, 'origin': self.origin,
                 'relationship': self.relationship, 'relationshipLabel': RELATIONSHIPS[self.relationship],
                 'message': self.message}
        if self.is_group:
            value.update(relationship='group', relationshipLabel='群聊')
        elif self.self_role:
            value['selfRole'] = self.self_role
        if self.phase == 'identity':
            value['participants'] = [{'index': i, 'name': p['name'], 'count': p['count']}
                                     for i, p in enumerate(self._people)]
        if self.phase == 'complete' and self._selected is not None:
            value['selectedIndex'] = self._selected
        return value

    def update(self, phase, message):
        self.phase, self.message = phase, message
        if phase not in ('identity', 'inspecting', 'analyzing', 'writing'):
            self._people = ()

    def resume(self, payload, target):
        if (self.phase != 'identity' or self._path != target or set(payload) != {'id', 'index'}
                or payload['id'] != self.id or type(payload['index']) is not int
                or not 0 <= payload['index'] < len(self._people)):
            raise ValueError('请选择当前档案中的本人身份，旧任务不能继续。')
        self.check_archive()
        self._selected = payload['index']
        choice = self._people[self._selected]['id']
        self._people = ()
        self.update('inspecting', '正在核对档案')
        return choice

    def check_archive(self):
        if self._stamp != _stamp(self._path):
            raise ValueError('档案内容已变化，请重新读取并核对身份。')

    def run(self, controller, target, summary, self_id=None):
        """Change phases inside the same worker. The archive is already committed."""
        def set_phase(phase, message, progress=None):
            with controller.lock:
                self.update(phase, message)
                controller.state.update(status='running' if progress is not None else 'complete',
                                        stage=message, progress=progress if progress is not None else 100)

        try:
            if controller.stop.is_set():
                raise Cancelled('已取消分析')
            if self.include_groups and self_id is None and self.origin != 'screenshots':
                self._path, self._stamp = target, _stamp(target)
                set_phase('inspecting', '正在核对会话类型', 62)
                if is_group_archive(target, summary):
                    self.is_group = True
                    self.check_archive()
                    set_phase('analyzing', '正在统计群聊发言、时段和明确回复', 75)
                    controller.generate_report({'_sourcePath': str(target)}, flow=self)
                    return
            if summary.get('analysisEligible') is False:
                set_phase('archive_only', '已保存档案。当前记录不满足分析条件，可浏览和另存。')
                return
            set_phase('inspecting', '正在核对双方身份和有效消息', 65)
            if self_id is None and self._stamp is None:
                self._path, self._stamp = target, _stamp(target)
            self.check_archive()
            try:
                prepared = prepare_analysis(target, self.relationship, {'selfId': self_id, 'mode': 'local',
                                                                           'selfRole': self.self_role},
                                            require_identity=True, stop=controller.stop)
            except IdentityRequired as question:
                self.check_archive()
                with controller.lock:
                    self._people = tuple(question.people)
                    set_phase('identity', str(question))
                return
            except ValueError as error:
                set_phase('archive_only', '已保存档案。' + str(error))
                return
            self.check_archive()
            if controller.stop.is_set():
                raise Cancelled('已取消分析')
            set_phase('analyzing', '正在本机分析互动与表达', 78)
            controller.generate_report(prepared, flow=self)
        except Cancelled:
            set_phase('stopped', '已停止分析，聊天档案已保留。')
        except Exception as error:
            # An export must remain accessible even if a renderer or disk fails.
            controller.log('自动报告未完成：' + type(error).__name__)
            set_phase('failed', '档案已保存。报告生成失败，请检查保存位置和可用空间后重试。')
