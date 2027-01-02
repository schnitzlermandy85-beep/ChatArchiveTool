"""Explicit macOS Accessibility handoff, separate from full archive exporters.

Only the user's selected conversation is read. The helper never receives a
path or a command from the page. Its short-lived preview remains in memory.
"""

from copy import copy
import json
import re
import secrets
import subprocess
import sys
from threading import RLock, Timer
import time

from core import ROOT, Cancelled
# Re-export the original bridge types used by the archive readers and fixtures.
from mac_selection import Selection, _parse as _parse, checked_name

TTL = 600
PLATFORMS = ('WeChat', 'QQ')
MAX_BYTES = 4 * 1024 * 1024
EXPIRED = '当前会话选择已过期，请刷新并重新选择。'
_EXTEND_HELP = {
    'ambiguous_window': '请只保留客户端主窗口，在原会话中再试一次。',
    'permission': '无法读取窗口，请在系统设置中核对辅助功能权限。',
    'not_running': '客户端已退出。可以先保存当前选段，再登录并重新选择。',
    'stale': '会话列表已变化。可先保存当前选段，再刷新会话列表。',
    'no_messages': '请让带日期、昵称和文字的消息完整显示在原窗口中，再试一次。',
    'unverified': '请手动返回同一会话，等消息显示稳定后再试一次。',
    'unavailable': '无法核对原会话。请保持同一聊天窗口可见后重试。',
}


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
            self._current_id = None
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
        current_only = command == 'read' and body.get('currentOnly') is True
        if current_only:
            expected.add('currentOnly')
        if set(body) != expected:
            raise ValueError('请重新选择会话。')
        selected = None
        with self._lock:
            self.expire()
            if command == 'read':
                selected = self.items.get(body['id']) if isinstance(body['id'], str) else None
                if self.platform != platform or not selected:
                    raise SessionExpired(EXPIRED)
                if current_only and body['id'] != self._current_id:
                    raise ValueError('无法核对已打开的会话，请刷新会话列表。')
                # Any read can make the list's one-time indication obsolete,
                # including a failed attempt to change the client selection.
                self._current_id = None
                self.preview = None
                self._request = object()
            elif command == 'list':
                self.clear()
            request = self._request

        # Keep the helper and parsing outside the lock. The list can still
        # expire while a window responds, and closing the app must not wait.
        # The native extend command only verifies and reads the *open* pane.
        # Here it supplies the first screen. Never retry with a switching read.
        data = _run('extend' if current_only else command, platform, selected[0] if selected else None)
        if stop.is_set():
            raise Cancelled('已停止读取。')
        if not data['ok']:
            if current_only and data.get('code') in ('stale', 'unverified', 'ambiguous_window'):
                return {
                    'ok': False,
                    'code': data['code'],
                    'error': '无法确认当前窗口仍是这段会话，未切换对话。请核对客户端后点「刷新会话」。',
                }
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
            result, preview = self._review_result(Selection.from_window(platform, selected, data))
        with self._lock:
            self.expire()
            if request is not self._request:
                raise SessionExpired(EXPIRED)
            if stop.is_set():
                raise Cancelled('已停止读取。')
            if command == 'list':
                self._listing_id = secrets.token_urlsafe(20)
                self._current_id = result.get('currentId')
                result['listingId'] = self._listing_id
                self.platform, self.items = platform, items
            else:
                self.preview = preview
            return self._renew(result)

    def _renew(self, result):
        """Called under the lock only after publishing a successful change."""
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
            name = checked_name(record.get('name'))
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
        current = data.get('currentId')
        if isinstance(current, str) and not result['truncated']:
            matches = [handle for handle, row in items.items() if row[0] == current]
            if len(matches) == 1:
                handle = matches[0]
                name = items[handle][1]
                if sum(row[1] == name for row in items.values()) == 1:
                    result['currentId'] = handle
        omitted = data.get('omittedNames')
        if type(omitted) is int and 0 < omitted <= 2000:
            result['omittedNames'] = omitted
        return result, items

    @staticmethod
    def _review_result(selection):
        result, people = selection.review()
        ticket = secrets.token_urlsafe(20)
        result['ticket'] = ticket
        return result, (ticket, selection, people)

    def revise(self, command, body, stop):
        """Only a current ticket can replace a preview. Never reselect a client row."""
        if (
            command not in ('extend', 'undo')
            or set(body) != {'ticket'}
            or not self._valid_token(body['ticket'])
        ):
            raise ValueError('请选择当前选段。')
        with self._lock:
            previous = self._require_preview(body['ticket'])
            selection = previous[1]
            if command == 'extend':
                selection.check_extend()

        # The native helper, merging and formatting must not block cancellation,
        # the expiry timer, or changing the selection in another local window.
        if stop.is_set():
            raise Cancelled('已停止读取。')
        if command == 'undo':
            replacement = selection.undo()
        else:
            data = _run('extend', selection.platform, selection.native_id)
            if stop.is_set():
                raise Cancelled('已停止读取。')
            if not data['ok']:
                with self._lock:
                    self._require_preview(body['ticket'])
                # The previous selection survives. Only return a known code
                # and our own recovery instructions, never arbitrary AX text.
                code = str(data.get('code'))
                if code not in _EXTEND_HELP:
                    code = 'unavailable'
                return {'ok': False, 'code': code, 'error': _EXTEND_HELP[code] + '已保留原选段。'}
            replacement = selection.extend(data)
        result, preview = self._review_result(replacement)
        with self._lock:
            self.expire()
            if previous is not self.preview:
                raise SessionExpired(EXPIRED)
            if stop.is_set():
                raise Cancelled('已停止读取。')
            self.preview = preview
            return self._renew(result)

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
            _, original, people = self._require_preview(body.get('ticket'))
            # A revision thread may still hold the immutable reviewed rows.
            # Bind the export identity on a separate object, preserving the
            # fingerprint from before the user elected to treat it as a group.
            selection = copy(original)
            if not selection.group and len(people) != 2:
                raise ValueError('目前只看到一位发言者。请先补齐另一位的消息，再核对身份。')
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
