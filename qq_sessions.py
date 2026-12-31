"""Join QCE's paginated rosters with recent conversations, entirely in memory."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from core import Cancelled, QCEError


def identifier(value):
    if type(value) not in (int, str):
        return ''
    text = str(value).strip()
    if (text in ('0', '-1') or not text.isprintable() or any(c.isspace() for c in text)
            or len(text.encode('utf-8')) > 256):
        return ''
    return text


def _timestamp(row):
    for key in ('lastMsgTime', 'msgTime'):
        value = row.get(key)
        if type(value) not in (int, str):
            continue
        try:
            if str(value).isdigit():
                stamp = int(value)
                if 0 < stamp <= 253402300799999:
                    return stamp if stamp >= 100_000_000_000 else stamp * 1000
            else:
                date = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
                return int((date if date.tzinfo else date.replace(tzinfo=timezone.utc)).timestamp() * 1000)
        except (ValueError, OSError, OverflowError):
            pass
    return 0


def _label(row, uid, uin):
    for key in ('remark', 'groupName', 'peerName', 'nick', 'nickname', 'name'):
        value = row.get(key)
        if isinstance(value, str) and value.strip() not in ('', uid, uin):
            return ' '.join(value.split())[:256]
    return ''


def _merge(friends, groups, contacts):
    peers, aliases, activity = {}, {}, {}
    for kind, rows in ((1, friends), (2, groups)):
        for row in rows:
            uin = identifier(row.get('uin')) if kind == 1 else ''
            if not uin.isascii() or not uin.isdigit():
                uin = ''
            uid = (identifier(row.get('uid')) or uin) if kind == 1 else identifier(row.get('groupCode'))
            if not uid:
                continue
            if uin and aliases.setdefault(uin, uid) != uid:
                aliases[uin] = None  # Never guess if an account number is ambiguous.
            item = peers.setdefault((kind, uid), {'chatType': kind, 'peerUid': uid})
            if uin:
                item.setdefault('peerUin', uin)
            if name := _label(row, uid, uin):
                item.setdefault('name', name)

    for row in contacts:
        kind = {'1': 1, '2': 2}.get(str(row.get('chatType')))
        uid = identifier(row.get('peerUid'))
        if not kind or not uid:
            continue
        uin = identifier(row.get('peerUin')) if kind == 1 else ''
        if kind == 1 and uid.isdigit():
            uid = aliases.get(uid, uid)
            if not uid:
                continue
        key = (kind, uid)
        item = peers.setdefault(key, {'chatType': kind, 'peerUid': uid})
        item['recent'] = True
        if uin.isascii() and uin.isdigit():
            item.setdefault('peerUin', uin)
        if name := _label(row, uid, uin):
            item.setdefault('name', name)
        activity[key] = max(activity.get(key, 0), _timestamp(row))

    for (kind, uid), item in peers.items():
        item.setdefault('name', '未命名私聊' if kind == 1 else '未命名群聊')
    # Use masked endings only to distinguish contacts with identical display names.
    counts = Counter((kind, item['name']) for (kind, _), item in peers.items())
    for (kind, uid), item in peers.items():
        if counts[kind, item['name']] > 1:
            account = item.get('peerUin', uid)
            if len(account) > 4:
                item['name'] += ' · …' + account[-4:]
    ordered = sorted(peers, key=lambda k: (-activity.get(k, 0), k not in activity,
                                          peers[k]['name'].casefold(), k))
    return [peers[k] for k in ordered]


def list_sessions(request, stop=None, *, force_refresh=False):
    """One broken contact source need not hide the other two. Never mask auth errors."""
    lists = {'friends': [], 'groups': [], 'contacts': []}
    warnings, failure = [], None
    for source, title in [('friends', '好友'), ('groups', '群聊'), ('contacts', '最近会话')]:
        try:
            page = 1
            while True:
                if stop is not None and stop.is_set():
                    raise Cancelled('已停止读取 QQ 会话')
                if source == 'contacts':
                    # v6.3.2 defaults to special contacts only unless includeAll is set.
                    url = '/api/recent-contacts?limit=2000&includeAll=true'
                else:
                    url = f'/api/{source}?page={page}&limit=2000'
                    if force_refresh and page == 1:
                        url += '&forceRefresh=true'
                data = request(url)
                rows = data.get(source) if isinstance(data, dict) else None
                if not isinstance(rows, list) or data.get('currentPage', page) != page:
                    raise QCEError(f'QQ {title}列表格式异常，请更新 QQ 导出组件。', 502)
                lists[source].extend(row for row in rows if isinstance(row, dict))
                if source == 'contacts' or data.get('hasNext') is not True:
                    break
                if not rows or page >= 100:
                    raise QCEError(f'QQ {title}分页未正常结束，请重新连接。', 502)
                page += 1
        except RuntimeError as exc:
            status = getattr(exc, 'status', None)
            if status in (401, 403, 409) or (status and 300 <= status < 400):
                raise
            warnings.append(f'{title}列表未完整读取，可重新连接刷新。')
            if source != 'contacts' and failure is None:
                failure = exc
    if stop is not None and stop.is_set():
        raise Cancelled('已停止读取 QQ 会话')
    sessions = _merge(**lists)
    if not sessions and failure is not None:
        raise failure
    return sessions, tuple(warnings)


def export_peer(peer, filters, roaming):
    """Validate QCE's peer and second-based date filters before scheduling work."""
    kind = {'1': 1, '2': 2}.get(str(peer.get('chatType')))
    uid = identifier(peer.get('peerUid'))
    if not kind or not uid:
        raise ValueError('请选择有效的 QQ 私聊或群聊。')
    target = {'chatType': kind, 'peerUid': uid}
    uin = identifier(peer.get('peerUin'))
    if kind == 1 and uin.isascii() and uin.isdigit():
        target['peerUin'] = uin
    filters = dict(filters or {})
    start, end = filters.get('startTime'), filters.get('endTime')
    for key in ('startTime', 'endTime'):
        if key in filters and (type(filters[key]) is not int or not 0 <= filters[key] <= 9_999_999_999):
            raise ValueError('QQ 日期范围需要秒级时间戳，请重新选择日期。')
    if start is not None and end is not None and end < start:
        raise ValueError('开始日期不能晚于结束日期。')
    if roaming:
        if kind != 1 or uid.isdigit() or peer.get('guildId'):
            raise ValueError('QQ 漫游需要普通私聊会话，请重新连接并选择好友。')
        if not start or not end:
            raise ValueError('私聊漫游需要填写完整日期范围。')
        if (datetime.fromtimestamp(end).date() - datetime.fromtimestamp(start).date()).days >= 1461:
            raise ValueError('漫游最多支持 1461 个自然日，请缩短日期范围。')
    return target, filters
