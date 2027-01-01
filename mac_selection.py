"""Validate, review and publish manually selected macOS text on the local machine."""
from collections import Counter
from dataclasses import dataclass, field, replace
import datetime as dt
import hashlib
import json
from pathlib import Path
import secrets
import tempfile
import unicodedata

from core import Cancelled, save_archive, write_json
from mac_overlap import prepend_visible

MAX_SCREENS = 20
MAX_ROWS = 8000
MAX_PREVIEW_BYTES = 8 * 1024 * 1024


def checked_name(value):
    if not isinstance(value, str) or len(value) > 256 or any(ord(c) < 32 for c in value):
        raise ValueError('无法核对会话名称，请刷新列表。')
    if not value.strip():
        raise ValueError('会话中的昵称不完整，请改用聊天文件。')
    return value.strip()


def _parse(row):
    if not isinstance(row, dict) or row.get('timePrecision', 'minute') not in ('minute', 'second'):
        raise ValueError
    sender = checked_name(row.get('sender'))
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


def _read_screen(data, title):
    """Only parse a title-bound pane. Never accept rows from the web page."""
    if (
        data.get('scope') != 'visible'
        or data.get('name') != title
        or not isinstance(data.get('messages'), list)
    ):
        raise ValueError('会话已切换或记录范围无法确认，请核对原窗口。')
    skipped = data.get('skipped', 0)
    if type(skipped) is not int or not 0 <= skipped <= 1_000_000:
        raise ValueError('选段计数无效，请重新读取。')
    rows = []
    for raw in data['messages']:
        try:
            rows.append(_parse(raw))
        except (TypeError, ValueError, OverflowError, KeyError):
            skipped += 1
    if not rows:
        raise ValueError('没有同时具备时间、昵称和文字的可见消息，请改用分享或文件导入。')
    return rows, skipped


def _identity(rows):
    verified = {r['sender'] for r in rows if r['isSelf'] is True}
    rejected = {r['sender'] for r in rows if r['isSelf'] is False}
    return verified, rejected


@dataclass(frozen=True)
class ScreenAddition:
    """An undo record holds just counts. Earlier screens are never copied."""
    added: int
    overlap: int
    skipped: int


@dataclass
class Selection:
    platform: str
    title: str = field(repr=False)
    rows: list = field(repr=False)
    skipped: int
    group: bool
    self_name: str | None = field(repr=False)
    native_id: str = field(default='', repr=False)
    additions: tuple[ScreenAddition, ...] = ()
    source_ordered: bool = field(init=False, repr=False)
    fingerprint: bytes = field(init=False, repr=False)

    @classmethod
    def from_window(cls, platform, selected, data):
        native_id, title, listed_group = selected
        rows, skipped = _read_screen(data, title)
        group = listed_group is True or data.get('isGroup') is True or len({r['sender'] for r in rows}) > 2
        return cls(platform, title, rows, skipped, group, None, native_id)

    def __post_init__(self):
        # Sort actual instants across time zones. A minute-only label has no
        # known second, so preserve window order within that entire minute.
        coarse = {row['timestamp'] // 60000 for row in self.rows if row['precision'] == 'minute'}

        def order(row):
            stamp = row['timestamp']
            minute = stamp // 60000
            return minute * 60000 if minute in coarse else stamp

        ordered = sorted(self.rows, key=order)
        self.source_ordered = ordered == self.rows
        self.rows = ordered
        # Compare the readable selection, before the user assigns an identity
        # or a role. This short-lived digest is never written to the archive.
        snapshot = [self.platform, self.native_id, self.title, self.group, self.skipped,
                    self.screen_count, self.overlap_rows, self.rows]
        encoded = json.dumps(snapshot, ensure_ascii=False, separators=(',', ':')).encode()
        if len(encoded) > MAX_PREVIEW_BYTES or len(self.rows) > MAX_ROWS:
            raise ValueError('选段过长。请分段保存，或改用聊天文件。')
        self.fingerprint = hashlib.sha256(encoded).digest()

    @property
    def screen_count(self):
        return len(self.additions) + 1

    @property
    def overlap_rows(self):
        return sum(part.overlap for part in self.additions)

    @property
    def extension_limit(self):
        if not self.source_ordered:
            return '本屏的时间顺序不稳定。可保存当前选段，或回到原窗口重新选择。'
        if len(self.rows) < 2:
            return '核对重叠至少需要两条可见消息。请先在原窗口显示更多文字，再重新选择。'
        if self.screen_count >= MAX_SCREENS:
            return f'已达到 {MAX_SCREENS} 屏上限。可撤销上一屏，或直接确认保存。'
        if len(self.rows) >= MAX_ROWS:
            return f'已达到 {MAX_ROWS} 条上限。可直接保存，或改用聊天文件。'
        return ''

    def check_extend(self):
        if reason := self.extension_limit:
            raise ValueError(reason)

    def extend(self, data):
        """Create a replacement only if the earlier screen matches this selection."""
        self.check_extend()
        earlier, skipped = _read_screen(data, self.title)
        if data.get('isGroup') is not None and data['isGroup'] is not self.group:
            raise ValueError('两屏的会话类型不一致。请回到原会话，已保留原选段。')
        rows, overlap = prepend_visible(self.rows, earlier)
        if not self.group and len({r['sender'] for r in rows}) > 2:
            raise ValueError('新屏出现其他发言者。请核对会话，已保留原选段。')
        verified, rejected = _identity(rows)
        if len(verified) > 1 or verified & rejected:
            raise ValueError('两屏的本人标记冲突。请核对会话，已保留原选段。')
        change = ScreenAddition(len(rows) - len(self.rows), overlap, skipped)
        return replace(self, rows=rows, skipped=self.skipped + skipped, additions=(*self.additions, change))

    def undo(self):
        if not self.additions:
            raise ValueError('当前只有一屏，没有可以撤销的追加。')
        change = self.additions[-1]
        return replace(
            self, rows=self.rows[change.added:], skipped=self.skipped - change.skipped,
            additions=self.additions[:-1],
        )

    def review(self):
        """The page sees totals and participant choices, never individual messages."""
        people = Counter(row['sender'] for row in self.rows)
        distinct = {unicodedata.normalize('NFKC', name).strip().casefold() for name in people}
        if len(distinct) != len(people) or (not self.group and len(distinct) not in (1, 2)):
            raise ValueError('本段无法区分双方。请将不同人的消息滚动到可见区域，或改用导出文件。')
        # The newest screen can be one long turn. It is still useful if it
        # has two possible anchors. It cannot be exported as a private pair.
        awaiting_peer = not self.group and len(people) == 1
        if awaiting_peer and not self.additions and (
            self.extension_limit or all(r['text'] == self.rows[0]['text'] for r in self.rows)
        ):
            raise ValueError('目前只看到一位发言者，无法核对重叠。请在原会话显示双方消息后再选。')
        verified, rejected = _identity(self.rows)
        hint = next(iter(verified)) if len(verified) == 1 and not (verified & rejected) else None
        result = {
            'ok': True,
            'name': self.title,
            'scope': 'visible',
            'group': self.group,
            'awaitingPeer': awaiting_peer,
            'count': len(self.rows),
            'skipped': self.skipped,
            'memberCount': len(people),
            'coverage': self.coverage,
            'visibleScreenCount': self.screen_count,
            'overlapRows': self.overlap_rows,
            'canExtend': not self.extension_limit,
            'extensionLimit': self.extension_limit,
            'participants': []
            if self.group
            else [{'name': n, 'count': c, 'suggested': n == hint} for n, c in people.items()],
        }
        return result, list(people)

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
            notices = ['仅含客户端本次可读取的带时间、发送者和正文的可见消息，未包含完整历史和媒体。']
            if self.additions:
                manifest.update(visibleScreenCount=self.screen_count, overlapRows=self.overlap_rows)
                notices.append(f'手动选取 {self.screen_count} 屏，已去掉 {self.overlap_rows} 条重叠记录。')
                if self.skipped:
                    notices.append(f'另有 {self.skipped} 次未能核对，跨屏可能重复计入。')
            elif self.skipped:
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
