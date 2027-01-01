"""Explicit macOS Accessibility handoff, separate from full archive exporters.

Only the user's selected conversation is read. The helper never receives a
path or a command from the page. Its short-lived preview remains in memory.
"""

from collections import Counter
from dataclasses import InitVar, dataclass, field
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
from threading import RLock, Timer
import time
import unicodedata

from core import ROOT, Cancelled, save_archive, write_json

TTL = 600
PLATFORMS = ('WeChat', 'QQ')
MAX_BYTES = 4 * 1024 * 1024
EXPIRED = '当前会话选择已过期，请刷新并重新选择。'


class SessionExpired(ValueError):
    """A fresh list is safe to request, but never replay the chosen identity."""

    code = 'session_expired'


def helper_path():
    if getattr(sys, 'frozen', False):
        return ROOT / 'mac-sessions'
    return ROOT / 'build/mac-sessions/mac-sessions'


def available():
    return sys.platform == 'darwin' and helper_path().is_file()


def _run(command, platform, session=None):
    if not available():
        raise ValueError('这个版本没有 Mac 会话组件。请使用 Mac 桌面包，或导入已导出的聊天文件。')
    args = [str(helper_path()), command, platform]
    if session is not None:
        args.append(session)
    try:
        result = subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=18,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise ValueError('客户端响应超时，请保持会话窗口可见，再试一次。') from None
    except OSError:
        raise ValueError('无法打开会话组件，请重新打开桌面应用。') from None
    if len(result.stdout) > MAX_BYTES:
        raise ValueError('可见记录过长，请改用聊天文件导入。')
    try:
        data = json.loads(result.stdout)
        if not isinstance(data, dict) or type(data.get('ok')) is not bool:
            raise ValueError
        if data['ok'] and result.returncode:
            raise ValueError
    except (ValueError, RecursionError, UnicodeError):
        raise ValueError('未获得可用的会话信息，请查看客户端状态或导入聊天文件。') from None
    return data


def _name(value):
    if not isinstance(value, str) or len(value) > 256 or any(ord(c) < 32 for c in value):
        raise ValueError('无法核对会话名称，请刷新列表。')
    if not value.strip():
        raise ValueError('会话中的昵称不完整，请改用聊天文件。')
    return value.strip()


def _parse(row):
    if not isinstance(row, dict) or row.get('timePrecision', 'minute') not in ('minute', 'second'):
        raise ValueError
    sender = _name(row.get('sender'))
    text = row.get('text')
    if not isinstance(text, str) or not text.strip() or len(text) > 100000:
        raise ValueError
    when = dt.datetime.fromisoformat(row['time'])
    if when.tzinfo is None or when.year < 1990 or when.year > 2100:
        raise ValueError
    # Keep the local offset at this instant (including daylight saving) in
    # both the in-memory review and the archive, even across a clock change.
    when = when.astimezone()
    return {
        'sender': sender,
        'text': text,
        'time': when.isoformat(),
        'timestamp': int(when.timestamp() * 1000),
        'precision': row.get('timePrecision', 'minute'),
        'isSelf': row.get('isSelf') if type(row.get('isSelf')) is bool else None,
    }


@dataclass
class Selection:
    platform: str
    title: str
    rows: list
    skipped: int
    group: bool
    self_name: str | None
    native_id: InitVar[str] = ''
    fingerprint: bytes = field(init=False, repr=False)

    def __post_init__(self, native_id):
        # Sort actual instants across time zones. A minute-only label has no
        # known second, so preserve window order within that entire minute.
        coarse = {row['timestamp'] // 60000 for row in self.rows if row['precision'] == 'minute'}

        def order(row):
            stamp = row['timestamp']
            minute = stamp // 60000
            return minute * 60000 if minute in coarse else stamp

        self.rows = sorted(self.rows, key=order)
        # Compare the readable selection, before the user assigns an identity
        # or a role. This short-lived digest is never written to the archive.
        snapshot = [self.platform, native_id, self.title, self.group, self.skipped, self.rows]
        self.fingerprint = hashlib.sha256(json.dumps(snapshot, separators=(',', ':')).encode()).digest()

    @property
    def precision(self):
        return 'second' if all(row['precision'] == 'second' for row in self.rows) else 'minute'

    @property
    def coverage(self):
        precision = self.precision
        pattern = '%Y-%m-%d %H:%M:%S' if precision == 'second' else '%Y-%m-%d %H:%M'
        return {
            'start': dt.datetime.fromisoformat(self.rows[0]['time']).strftime(pattern),
            'end': dt.datetime.fromisoformat(self.rows[-1]['time']).strftime(pattern),
            'precision': precision,
        }

    def save(self, output, stop, log):
        speakers = {row['sender'] for row in self.rows}
        if not speakers or (not self.group and (len(speakers) != 2 or self.self_name not in speakers)):
            raise ValueError('请核对本人和会话类型。')
        parent = Path(output).expanduser().resolve()
        parent.mkdir(parents=True, exist_ok=True)
        target = parent / ('chat-' + secrets.token_hex(6))
        normalized = []
        for i, row in enumerate(self.rows):
            if stop.is_set():
                raise Cancelled('已停止保存选段。')
            who = row['sender']
            sender = {
                'name': who,
                'resolutionStatus': 'unresolved_display_name' if self.group else 'resolved',
            }
            if not self.group:
                sender.update(isSelf=who == self.self_name, identitySource='user_confirmed_display_name')
            normalized.append(
                {
                    'id': str(i + 1),
                    'time': row['time'],
                    'timestamp': row['timestamp'],
                    'system': False,
                    'sender': sender,
                    'text': row['text'],
                    'voiceText': '',
                    'analysisText': row['text'],
                    'parts': [{'type': 'text', 'text': row['text']}],
                    'original': {'source': 'mac-accessibility', 'timestampPrecision': row['precision']},
                }
            )
        chat = {'type': 'group' if self.group else 'private', 'name': self.title}
        with tempfile.TemporaryDirectory(prefix='.visible-', dir=parent) as temp:
            staged = Path(temp) / 'archive'
            staged.mkdir()
            manifest = save_archive(
                normalized,
                [],
                {'chatInfo': chat},
                staged,
                {},
                {},
                platform=self.platform,
                exporter='macOS Accessibility',
                group_checked=True,
                log=lambda _: None,
            )
            notices = ['仅含客户端本次可读取的带时间、发送者和正文的可见消息，较早记录与媒体未导出。']
            if self.skipped:
                notices.append(f'另有 {self.skipped} 个条目未能完整核对，已跳过。')
            manifest.update(
                historyCompleteness='visible_messages_only',
                skippedRows=self.skipped,
                analysisEligible=not self.group,
                timestampPrecision=self.precision,
                # The first displayed row may be second-precise while the
                # next row in that same minute has a padded :00 timestamp.
                firstTime=min(self.rows, key=lambda row: row['timestamp'])['time'],
                lastTime=max(self.rows, key=lambda row: row['timestamp'])['time'],
                warnings=notices,
            )
            if not self.group:
                manifest['identitySource'] = 'user_confirmed_display_name'
            write_json(staged / 'manifest.json', manifest)
            if stop.is_set():
                raise Cancelled('已停止保存选段。')
            staged.rename(target)
        log(f'已在本机保存 {len(normalized)} 条可见消息。')
        return target, manifest


class ClientSessions:
    """One short-lived list and at most one reviewed selection per local server."""

    def __init__(self):
        self._lock = RLock()
        self._timer = None
        self.clear()

    def clear(self):
        with self._lock:
            self._request = object()
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._listing_id = None
            self.platform = self.preview = None
            self.items = {}
            self.deadline = 0

    @staticmethod
    def _valid_token(value):
        # token_urlsafe(20) issues 27 URL-safe characters.
        return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_-]{27}', value) is not None

    def clear_listing(self, listing_id):
        """Closing an older window must never clear a newer list or selection."""
        if not self._valid_token(listing_id):
            raise ValueError('会话列表凭证无效，请刷新并重新选择。')
        with self._lock:
            self.expire()
            if self._listing_id and secrets.compare_digest(self._listing_id, listing_id):
                self.clear()

    def expire(self):
        # Requests must still respect the deadline if a timer thread runs late.
        with self._lock:
            if self.deadline and time.monotonic() >= self.deadline:
                self.clear()

    def _schedule_expiry(self, delay):
        if self._timer is not None:
            self._timer.cancel()
        # A cancelled callback may already be waiting for the lock. Pass an
        # opaque generation only, never the ticket or the selection itself.
        self._timer_generation = object()
        self._timer = Timer(delay, self._on_timeout, args=(self._timer_generation,))
        self._timer.daemon = True
        try:
            self._timer.start()
        except RuntimeError:
            self.clear()
            raise ValueError('无法设置会话有效期，请重新选择。') from None

    def _on_timeout(self, generation):
        with self._lock:
            if self._timer is None or generation is not self._timer_generation:
                return
            remaining = self.deadline - time.monotonic()
            if remaining > 0:
                self._schedule_expiry(remaining)
            else:
                self.clear()

    def query(self, command, body, stop):
        platform = body.get('platform')
        if platform not in PLATFORMS or command not in ('status', 'request', 'list', 'read'):
            raise ValueError('请选择微信或 QQ。')
        expected = {'platform', 'id'} if command == 'read' else {'platform'}
        if set(body) != expected:
            raise ValueError('请重新选择会话。')
        selected = None
        with self._lock:
            self.expire()
            if command == 'read':
                selected = self.items.get(body['id']) if isinstance(body['id'], str) else None
                if self.platform != platform or not selected:
                    raise SessionExpired(EXPIRED)
                self.preview = None
                self._request = object()
            elif command == 'list':
                self.clear()
            request = self._request

        # Keep the helper and parsing outside the lock. The list can still
        # expire while a window responds, and closing the app must not wait.
        data = _run(command, platform, selected[0] if selected else None)
        if stop.is_set():
            raise Cancelled('已停止读取。')
        if not data['ok']:
            return {
                'ok': False,
                'code': str(data.get('code', 'unavailable'))[:40],
                'error': str(data.get('error') or '未读到会话，请改用导出文件。')[:300],
            }
        if command in ('request', 'status'):
            return {
                'ok': True,
                'trusted': data.get('trusted') is True,
                'running': data.get('running') is True,
            }
        if command == 'list':
            result, items = self._list_result(platform, data)
        else:
            result, preview = self._review_result(platform, selected, data)
        with self._lock:
            self.expire()
            if request is not self._request:
                raise SessionExpired(EXPIRED)
            if stop.is_set():
                raise Cancelled('已停止读取。')
            if command == 'list':
                self._listing_id = secrets.token_urlsafe(20)
                result['listingId'] = self._listing_id
                self.platform, self.items = platform, items
            else:
                self.preview = preview
            self.deadline = time.monotonic() + TTL
            self._schedule_expiry(TTL)
            result['expiresInSeconds'] = TTL
            return result

    def _list_result(self, platform, data):
        """Give the page short-lived handles, keeping native row IDs in memory."""
        if not isinstance(data.get('sessions'), list):
            raise ValueError('会话列表为空，请检查客户端是否打开。')
        sessions, items = [], {}
        for record in data['sessions'][:2000]:
            if (
                not isinstance(record, dict)
                or not isinstance(record.get('id'), str)
                or not re.fullmatch('[0-9a-f]{64}', record['id'])
            ):
                continue
            name = _name(record.get('name'))
            handle = secrets.token_urlsafe(20)
            group = record.get('isGroup')
            items[handle] = (record['id'], name, group)
            sessions.append(
                {
                    'id': handle,
                    'name': name,
                    'platform': platform,
                    'kind': '群聊' if group is True else '私聊' if group is False else '待确认',
                }
            )
        result = {'ok': True, 'sessions': sessions, 'truncated': len(data['sessions']) > 2000}
        omitted = data.get('omittedNames')
        if type(omitted) is int and 0 < omitted <= 2000:
            result['omittedNames'] = omitted
        return result, items

    def _review_result(self, platform, selected, data):
        """Bind a ticket to validated rows without returning their text to the page."""
        if (
            data.get('scope') != 'visible'
            or data.get('name') != selected[1]
            or not isinstance(data.get('messages'), list)
        ):
            raise ValueError('会话已切换或记录范围无法确认，请重新选择。')
        rows = []
        skipped = data.get('skipped', 0)
        if type(skipped) is not int or not 0 <= skipped <= 1000000:
            raise ValueError('选段计数无效，请重新读取。')
        for raw in data['messages']:
            try:
                rows.append(_parse(raw))
            except (TypeError, ValueError, OverflowError, KeyError):
                skipped += 1
        if not rows:
            raise ValueError('没有同时具备时间、昵称和文字的可见消息，请改用分享或文件导入。')
        people = Counter(row['sender'] for row in rows)
        distinct = {unicodedata.normalize('NFKC', name).strip().casefold() for name in people}
        group = selected[2] is True or data.get('isGroup') is True or len(distinct) > 2
        if len(distinct) != len(people) or (not group and len(distinct) != 2):
            raise ValueError('本段无法区分双方。请将不同人的消息滚动到可见区域，或改用导出文件。')
        verified = {r['sender'] for r in rows if r['isSelf'] is True}
        rejected = {r['sender'] for r in rows if r['isSelf'] is False}
        hint = next(iter(verified)) if len(verified) == 1 and not (verified & rejected) else None
        ticket = secrets.token_urlsafe(20)
        selection = Selection(platform, selected[1], rows, skipped, group, None, native_id=selected[0])
        result = {
            'ok': True,
            'ticket': ticket,
            'name': selected[1],
            'scope': 'visible',
            'group': group,
            'count': len(rows),
            'skipped': skipped,
            'memberCount': len(people),
            'coverage': selection.coverage,
            'participants': []
            if group
            else [{'name': n, 'count': c, 'suggested': n == hint} for n, c in people.items()],
        }
        return result, (ticket, selection, list(people))

    def _require_preview(self, ticket):
        self.expire()
        if not self.preview or self.preview[0] != ticket:
            raise SessionExpired(EXPIRED)
        return self.preview

    def discard(self, ticket):
        # A delayed Back or retry is a no-op once its own preview has gone away.
        if not self._valid_token(ticket):
            raise ValueError('选段凭证无效，请刷新并重新选择。')
        with self._lock:
            self.expire()
            if self.preview and secrets.compare_digest(self.preview[0], ticket):
                self.preview = None

    def matches(self, ticket, fingerprint):
        with self._lock:
            return self._require_preview(ticket)[1].fingerprint == fingerprint

    def check_ticket(self, ticket):
        with self._lock:
            self._require_preview(ticket)

    def take(self, body):
        with self._lock:
            _, selection, people = self._require_preview(body.get('ticket'))
            if body.get('groupChat') is True and 'selfIndex' not in body:
                selection.group = True
            elif (
                not selection.group
                and 'groupChat' not in body
                and type(body.get('selfIndex')) is int
                and 0 <= body['selfIndex'] < len(people)
            ):
                selection.self_name = people[body['selfIndex']]
            else:
                raise ValueError('请确认同一个群聊或核对本人。')
            self.clear()
            return selection
