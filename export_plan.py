"""Validated inputs for file imports and direct exports.

The plan intentionally has no client credentials, AI settings or raw request.
A Mac window selection uses a different, short-lived ticket in session_workspace.
"""

from __future__ import annotations

from dataclasses import dataclass
import datetime
import hashlib
import json
from pathlib import Path


def date_filter(begin='', end=''):
    """Direct exporters use inclusive calendar dates at UTC+8."""
    result = {}
    for value, key, tail in [(begin, 'startTime', False), (end, 'endTime', True)]:
        if not value:
            continue
        try:
            day = datetime.datetime.strptime(value, '%Y-%m-%d').replace(
                tzinfo=datetime.timezone(datetime.timedelta(hours=8))
            )
            if tail:
                day += datetime.timedelta(days=1, seconds=-1)
            result[key] = int(day.timestamp())
        except (TypeError, ValueError, OverflowError):
            raise ValueError('日期请使用 YYYY-MM-DD 格式') from None
    if result.get('startTime', 0) > result.get('endTime', 2**63):
        raise ValueError('开始日期不能晚于结束日期')
    return result


def _confirmations(body, wechat_import):
    """Only a reviewed WeChat import may carry either confirmation."""
    group, person = body.get('confirmedGroup'), body.get('confirmedSelf')
    if group is not None and (
        not wechat_import
        or person is not None
        or not isinstance(group, dict)
        or set(group) != {'groupChat', 'fingerprint'}
        or group['groupChat'] is not True
        or not isinstance(group['fingerprint'], str)
        or not group['fingerprint']
    ):
        raise ValueError('请重新核对微信记录，确认选段来自同一个群聊')
    if person is not None and (
        not wechat_import
        or not isinstance(person, dict)
        or set(person) != {'name', 'privateChat', 'fingerprint'}
        or person['privateChat'] is not True
        or not isinstance(person['name'], str)
        or not person['name'].strip()
        or not isinstance(person['fingerprint'], str)
        or not person['fingerprint']
    ):
        raise ValueError('请重新核对微信双人聊天及本人身份')
    if group:
        return {'confirmed_group': group.copy()}
    if person:
        return {'confirmed_self': person.copy()}
    return {}


@dataclass(frozen=True, repr=False)
class ExportPlan:
    platform: str
    mode: str
    folder: Path
    model: str
    transcribe: bool
    filters: dict
    source: str
    media: str
    keyword: str
    db_dir: str
    messages_only: bool
    roaming: bool
    confirmations: dict

    @classmethod
    def parse(cls, body, default_model):
        platform, mode = body.get('platform'), body.get('mode')
        if platform not in ('QQ', 'WeChat') or mode not in ('direct', 'import'):
            raise ValueError('请选择QQ或微信以及导出方式')
        output = body.get('output')
        if not isinstance(output, str) or not output.strip():
            raise ValueError('请选择保存位置')
        folder = Path(output).expanduser().resolve()
        direct = mode == 'direct'
        filters = date_filter(body.get('begin', ''), body.get('end', '')) if direct else {}
        messages_only = body.get('messagesOnly', False)
        if not isinstance(messages_only, bool) or (messages_only and not (direct and platform == 'QQ')):
            raise ValueError('仅消息选项适用于 QQ 直接导出')
        confirmations = _confirmations(body, not direct and platform == 'WeChat')
        source = media = keyword = db_dir = ''
        if not direct:
            source = str(body.get('source') or '').strip()
            if not source or not Path(source).exists():
                raise ValueError('请选择消息导出文件或目录')
            if platform == 'QQ':
                media = str(body.get('media') or '').strip()
                if media and not Path(media).is_file():
                    raise ValueError('请检查 QQ 媒体 ZIP 路径，或移除媒体包后只导入消息')
        elif platform == 'WeChat':
            keyword = str(body.get('keyword') or '').strip()
            db_dir = str(body.get('dbDir') or '').strip()
        return cls(
            platform=platform,
            mode=mode,
            folder=folder,
            model=str(body.get('model') or default_model()),
            transcribe=bool(body.get('transcribe', True)),
            filters=filters,
            source=source,
            media=media,
            keyword=keyword,
            db_dir=db_dir,
            messages_only=messages_only,
            roaming=bool(body.get('roaming', False)) if direct and platform == 'QQ' else False,
            confirmations=confirmations,
        )

    def target(self, peer=None):
        """Preserve the historical directory layout, including option order."""
        if self.mode == 'import':
            identity = [
                self.platform,
                str(Path(self.source).resolve()),
                str(Path(self.media).resolve()) if self.media else '',
            ]
            if group := self.confirmations.get('confirmed_group'):
                identity.extend(['group', group['fingerprint']])
            if person := self.confirmations.get('confirmed_self'):
                identity.extend([person['name'], person['fingerprint']])
        elif self.platform == 'QQ':
            if not peer:
                raise ValueError('请先连接QQ并选择好友或群聊')
            if self.roaming and (int(peer['chatType']) != 1 or len(self.filters) != 2):
                raise ValueError('私聊漫游需要填写完整日期范围')
            identity = [self.platform, peer['chatType'], peer['peerUid'], self.filters]
            if self.messages_only:
                identity.append('messages-only')
            if self.roaming:
                identity.append('roaming')
        else:
            identity = [self.platform, self.keyword, self.db_dir, self.filters]
        raw = json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()
        return self.folder / ('chat-' + hashlib.sha256(raw).hexdigest()[:12])
