"""Local session sources and opt-in resumptions for the desktop controller."""

from collections import Counter
from dataclasses import dataclass
import os
from pathlib import Path
import secrets
import stat

from core import Cancelled
from local_sessions import LocalSessions
from mac_sessions import ClientSessions
from pending_report import PendingReport
from report_flow import ExportReport


class OutputUnavailable(ValueError):
    code = 'output_unavailable'


def _checked_output(raw):
    """Reject a known unusable destination before consuming a reviewed selection.

    No probe file is written. The actual save still handles disappearing media,
    quota changes and permissions changing after the check.
    """
    try:
        path = Path(raw).expanduser()
        if path.is_absolute():
            destination = path.resolve()
            for parent in (destination, *destination.parents):
                try:
                    mode = parent.stat().st_mode
                except FileNotFoundError:
                    continue
                if stat.S_ISDIR(mode) and os.access(parent, os.W_OK | os.X_OK):
                    return destination
                break
    except (OSError, ValueError, RuntimeError):
        pass
    raise OutputUnavailable('保存位置不可用。请点「更改位置」选择可写文件夹，已核对的选段会暂时保留。')


def public_qq_sessions(sessions):
    """Use per-connection handles so a reorder cannot silently change recipients."""
    names = [str(c.get('remark') or c.get('name') or c.get('peerName') or c['peerUid']) for c in sessions]
    frequencies = Counter(names)
    public = []
    for i, (name, c) in enumerate(zip(names, sessions)):
        row = dict(
            index=i,
            key=secrets.token_urlsafe(18),
            name=name,
            kind='群聊' if int(c['chatType']) == 2 else '私聊',
        )
        if c.get('recent') is True or c.get('lastMsgTime'):
            row['recent'] = True
        if frequencies[name] > 1:
            row['hint'] = '尾号 ' + str(c.get('uin') or c.get('groupCode') or c['peerUid'])[-4:]
        public.append(row)
    return public


def _identifier(p):
    if set(p) != {'id'} or not isinstance(p['id'], str) or not p['id']:
        raise ValueError('请重新选择一条有效的记录。')
    return p['id']


@dataclass(frozen=True, repr=False)
class ReviewedSource:
    """Form checks expire. An admitted job keeps checking its original snapshot."""

    folders: LocalSessions
    key: str
    path: str

    def __call__(self):
        self.folders.check_review(self.key, self.path)

    def bind(self):
        return self.folders.bind_review(self.key, self.path)


class SessionWorkspace:
    def __init__(self, root):
        self.folders = LocalSessions()
        self.clients = ClientSessions()
        self.pending = PendingReport(root)
        self.saved = None

    def source_review(self, body, field, *, start_job=False):
        """Bind the folder picker handle to the same path across background work."""
        if 'sourceReview' not in body:
            return None
        check = ReviewedSource(self.folders, body['sourceReview'], body.get(field))
        if start_job:
            return check.bind()
        check()
        return check

    def consume_saved(self, controller, flow):
        if self.saved and self.saved[0] == flow.id:
            _, saved_id = self.saved
            self.saved = None
            try:
                self.pending.clear(saved_id)
            except ValueError:
                controller.log('待办可能已更新，请在工作台确认待办状态。')

    def handle(self, controller, route, body):
        if route == 'sessions/export':
            return self._export(controller, body)
        with controller.local_io('sessions'):
            if route.startswith('pending/'):
                identifier = _identifier(body)
                if route == 'pending/clear':
                    self.pending.clear(identifier)
                    self.saved = None
                    return {'pending': None}
                if route == 'pending/save':
                    flow = controller.flow
                    if not flow or flow.id != identifier:
                        raise ValueError('任务已更新，请重新选择。')
                    record = self.pending.save(flow, controller.last)
                    self.saved = (flow.id, record['id'])
                    return {'pending': record}
                if route == 'pending/restore':
                    flow, target, summary = self.pending.restore(identifier)
                    if controller.stop.is_set():
                        raise Cancelled('已停止恢复。')
                    with controller.lock:
                        controller.select_archive(target)
                        controller.flow = flow
                        self.saved = (flow.id, identifier)
                        controller.state.update(
                            operation='report',
                            status='complete',
                            stage=flow.message,
                            progress=100,
                            messageCount=summary['messageCount'],
                            voiceCount=summary.get('voiceTranscription', {}).get('完成', 0),
                            summary=summary,
                        )
                    return {'ok': True}
            if route == 'sessions/folder' and set(body) == {'path'} and isinstance(body['path'], str):
                files = self.folders.scan(body['path'], stop=controller.stop)
                return {'sessions': files, 'truncated': self.folders.truncated}
            if route == 'sessions/resolve':
                return self.folders.resolve(_identifier(body))
            if route == 'sessions/discard' and set(body) == {'ticket'}:
                self.clients.discard(body['ticket'])
                return {'ok': True}
            if route == 'sessions/clear' and set(body) == {'listingId'}:
                self.clients.clear_listing(body['listingId'])
                return {'ok': True}
            if route == 'sessions/clear' and set(body) == {'folder'} and body['folder'] is True:
                self.folders.clear()
                return {'ok': True}
            if route == 'sessions/clear' and not body:
                self.folders.clear()
                self.clients.clear()
                return {'ok': True}
            if route in ('sessions/status', 'sessions/request', 'sessions/list', 'sessions/read'):
                result = self.clients.query(route.split('/')[1], body, controller.stop)
            elif route in ('sessions/extend', 'sessions/undo'):
                result = self.clients.revise(route.split('/')[1], body, controller.stop)
            else:
                raise ValueError('无效的会话操作。')
            if result.get('ticket'):
                self._link_previous_report(controller, result)
            return result

    def _link_previous_report(self, controller, preview):
        """Offer an exact repeat only for the current, successfully published job."""
        flow = controller.flow
        if (
            not flow
            or flow.phase != 'complete'
            or not flow.bookmark
            or not self.clients.matches(preview['ticket'], flow.source_fingerprint)
        ):
            return
        # A moved, edited or forgotten report must not block a fresh export.
        try:
            controller.history.resolve(flow.bookmark['id'])
        except ValueError:
            return
        preview['matchingReport'] = {key: flow.bookmark[key] for key in ('id', 'label')}

    def _export(self, controller, body):
        # Never let a page supply messages, arbitrary sender identities or AI credentials.
        if (
            set(body) - {'ticket', 'output', 'selfIndex', 'groupChat', 'reportFlow'}
            or not isinstance(body.get('output'), str)
            or not body['output'].strip()
        ):
            raise ValueError('请核对会话与本机保存位置。')
        flow = ExportReport.from_payload(body.get('reportFlow'))
        if flow and not flow.include_groups:
            raise ValueError('请使用本机离线报告。')
        with controller.lock:
            if controller.state['busy']:
                raise ValueError('当前任务尚未结束。')
            self.clients.check_ticket(body.get('ticket'))
        # Avoid holding the job lock while checking an external drive.
        destination = _checked_output(body['output'])

        def job():
            target, summary = selection.save(destination, controller.stop, controller.log)
            with controller.lock:
                controller.select_archive(target)
                controller.state.update(
                    status='complete',
                    stage='已保存本次可见选段。',
                    progress=100,
                    messageCount=summary['messageCount'],
                    voiceCount=0,
                    summary=summary,
                )
            if flow:
                flow.run(controller, target, summary)

        with controller.lock:
            if controller.state['busy']:
                raise ValueError('当前任务尚未结束。')
            selection = self.clients.take(body)
            if flow:
                flow.source_fingerprint = selection.fingerprint
            controller.flow = flow
            controller.launch('export', job)
        return {'ok': True}
