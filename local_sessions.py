"""Discover chat exports inside one explicitly chosen local folder.

The picker holds opaque, short-lived references, not message bodies. Inspection
is advisory: the selected source still goes through the usual import checks.
"""

from __future__ import annotations

import codecs
from contextlib import closing
from datetime import datetime
from itertools import groupby
import json
import os
from pathlib import Path
import secrets
import stat
import threading
from time import monotonic
from typing import NamedTuple
import unicodedata
import zipfile
import zlib

from analysis_input import MAX_ARCHIVE_BYTES, MAX_MANIFEST_BYTES, _chunks, _expected_count, chat_metadata
from core import Cancelled
from file_intake import FileIntake, MAX_DROP_BYTES, _EXTENSIONS, _json_header, _link, _prefix, _source_path
from wechat_native import HEADER, MAX_TEXT, _MEDIA_FOLDERS, validated_entries

MAX_DEPTH = 6
MAX_ENTRIES = 5000
MAX_CANDIDATES = 512
MAX_SESSIONS = 200
MAX_REVIEWS = 8
MAX_REVIEW_STAMPS = 2 * (MAX_ENTRIES + 1)
REVIEW_TTL_SECONDS = 10 * 60
_PREVIEW = 256 * 1024
_SKIP = {
    '__macosx',
    'resources',
    'media',
    'attachments',
    'source-native',
    'relationship-reports',
    'node_modules',
    'library',
    'appdata',
    'containers',
    'db',
    'database',
    'databases',
    'db_storage',
    'filestorage',
    'nt_qq',
    'xwechat_files',
    'wechat files',
    'tencent files',
    *_MEDIA_FOLDERS,
}
_EXPIRED = '会话来源已变化或选择已失效，请重新扫描导出目录'


def _check(stop):
    if stop is not None and stop.is_set():
        raise Cancelled('已停止扫描导出目录')


class _Stamp(NamedTuple):
    identity: tuple[int, int]
    size: int
    mtime_ns: int
    ctime_ns: int


def _stamp(path):
    info = path.stat(follow_symlinks=False)
    identity = info.st_dev, info.st_ino
    # Saving alongside the source creates temporary directories. Track folder
    # identity only. _same_source checks additions that affect importer choice.
    if stat.S_ISDIR(info.st_mode):
        return _Stamp(identity, 0, 0, 0)
    return _Stamp(identity, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _local(path):
    # Never follow a link inserted into a previously listed parent directory.
    if _source_path(path) != path:
        raise ValueError(_EXPIRED)
    return path


def _inventory(root, stop):
    """Bound the entire walk, including unrelated entries and deep folders."""
    todo, files, visited, truncated = [(root, 0)], set(), 0, False
    while todo:
        folder, depth = todo.pop()
        _check(stop)
        try:
            with os.scandir(_local(folder)) as entries:
                for entry in entries:
                    _check(stop)
                    visited += 1
                    if visited > MAX_ENTRIES:
                        return files, True
                    if entry.name.startswith('.') or entry.name.casefold() in _SKIP:
                        continue
                    path = folder / entry.name
                    if _link(path):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if depth < MAX_DEPTH:
                            todo.append((path, depth + 1))
                        else:
                            truncated = True
                    elif path.suffix.lower() in _EXTENSIONS and entry.is_file(follow_symlinks=False):
                        files.add(path)
        except (OSError, ValueError, RuntimeError):
            if folder == root:
                raise ValueError('无法读取所选导出目录，请核对位置和权限') from None
    return files, truncated


def _json_details(path):
    limit = MAX_MANIFEST_BYTES if path.name.lower() == 'manifest.json' else _PREVIEW
    raw = _prefix(path, limit + 1)
    if len(raw) <= limit:
        data = json.loads(raw.decode('utf-8-sig'))
        if not isinstance(data, dict):
            return {}, None
        rows = data.get('messages')
        return data, len(rows) if isinstance(rows, list) else None
    if path.name.lower() == 'manifest.json':
        raise ValueError('清单过大')
    return _json_header(codecs.getincrementaldecoder('utf-8-sig')().decode(raw)), None


def _zip_details(path):
    # FileIntake has already identified one structured export. Read only its
    # manifest, without opening any attachments or extracting members.
    with zipfile.ZipFile(path) as archive:
        remaining = MAX_MANIFEST_BYTES
        for item in validated_entries(archive):
            if item.is_dir() or item.filename.split('/')[-1] != 'manifest.json':
                continue
            remaining -= item.file_size
            if remaining < 0:
                break
            data = json.loads(archive.read(item).decode('utf-8-sig'))
            if isinstance(data, dict) and ('chunked' in data or data.get('format') == 'chatarchive/1'):
                return data
    raise ValueError('缺少清单')


def _display_name(data, path):
    info = data.get('chatInfo') or data.get('chat') or {}
    fallback = path.name if path.is_dir() else path.stem
    if path.name.lower() in ('chat_full_parsed.json', 'manifest.json', 'messages.jsonl', '聊天记录.txt'):
        fallback = path.parent.name
    for value in (data.get('chat_name'), info.get('name'), info.get('peerName'), fallback):
        if isinstance(value, str):
            name = ' '.join(''.join(c for c in value if c.isprintable() or c.isspace()).split())
            if name and '/' not in name and '\\' not in name:
                return name[:80]
    return '未命名会话'


def _row(source, data, observed_count):
    path = Path(source['path'])
    kind = source['kind']
    suffix = ' ' + path.suffix[1:].upper() if path.is_file() else '目录'
    label = {'qq': 'QQ', 'wechat-json': '微信', 'wechat-native': '微信原生', 'archive': '统一档案'}[kind]
    if kind == 'qq' and 'chunked' in data:
        label += ' 分块'
    if kind == 'wechat-native' and path.is_dir():
        label += '分批'
    meta = chat_metadata(data)
    types = {str(meta.get(key, '')).strip().lower() for key in ('type', 'chatType')}
    if source.get('groupChat') or 'group' in types:
        chat = '群聊'
    elif types & {'private', 'friend', 'single', 'c2c', '1', '私聊'}:
        chat = '私聊'
    else:
        chat = '待确认'
    count = _expected_count(data)
    if count is None:
        count = data.get('message_count', observed_count)
    if count is None and 'chunked' in data:
        counts = [n for _, n in _chunks(data)]
        if None not in counts:
            count = sum(counts)
    return {
        'id': secrets.token_urlsafe(16),
        'name': _display_name(data, path),
        'kind': chat,
        'platform': source['platform'],
        'sourceKind': kind,
        'format': label + suffix,
        'count': count if type(count) is int and count >= 0 else None,
    }


def _label_batches(rows, items, files):
    """Distinguish colliding display names without publishing path fragments.

    The ordinal only distinguishes sources in this listing. A matching name,
    timestamp or file size says nothing about whether the messages overlap.
    """

    def name_key(row):
        return unicodedata.normalize('NFKC', row['name']).casefold()

    # Use the private path as a deterministic tie-breaker. Random IDs change
    # on every scan, and different exports can have identical size and mtime.
    rows.sort(key=lambda row: (name_key(row), row['platform'], items[row['id']][0]['path']))
    for _, matches in groupby(rows, name_key):
        group = list(matches)
        if len(group) < 2:
            continue
        for index, row in enumerate(group, 1):
            row.update(batchLabel=f'批次 {index:02d}', duplicateCount=len(group))
            _, stamps = items[row['id']]
            # Reuse the same snapshot checked on selection. Exclude directory
            # metadata, unrelated files and external media from bundle totals.
            parts = [stamp for path, stamp in stamps.items() if path in files]
            if parts:
                row['sizeBytes'] = sum(part.size for part in parts)
                seconds = max(part.mtime_ns for part in parts) // 1_000_000_000
                try:
                    row['modifiedAt'] = datetime.fromtimestamp(seconds).isoformat(' ', timespec='minutes')
                except (OSError, OverflowError, ValueError):
                    # A filesystem may preserve dates outside the local OS range.
                    row['modifiedAt'] = ''


def _batches(folder, files, stop):
    """Dukou keeps one transcript per batch and an unrelated index at root."""
    batches = folder / 'batches'
    watched = [folder, batches]
    found = False
    with os.scandir(_local(batches)) as entries:
        for i, item in enumerate(entries):
            _check(stop)
            child = batches / item.name
            if i >= MAX_ENTRIES or _link(child):
                raise ValueError('批次目录不完整')
            if item.is_dir(follow_symlinks=False):
                watched.append(_local(child))
                text = child / '聊天记录.txt'
                if text not in files or text.stat().st_size > MAX_TEXT:
                    raise ValueError('缺少批次聊天文件')
                watched.append(text)
                found = True
    if not found:
        raise ValueError('未找到有效批次')
    return watched


def _inspect(path, before, files, covered, intake, stop):
    watched, data, count = [path], {}, None
    suffix = path.suffix.lower()
    target = path
    if path.is_dir():
        watched = _batches(path, files, stop)
    elif path.name.lower() == 'messages.jsonl' and os.path.lexists(path.parent / 'manifest.json'):
        # Never let a skipped or unsafe manifest be loaded implicitly.
        return None
    elif suffix == '.json':
        data, count = _json_details(path)
        if 'chunked' in data:
            parts = [path.parent / name for name, _ in _chunks(data)]
            covered.update(parts)
            if any(part not in files for part in parts):
                raise ValueError('分块超出扫描范围')
            watched += parts
            # The analysis reader prefers a sibling messages.jsonl when
            # opening a directory. Never let it override the selected chunks.
            if path.name == 'manifest.json' and not os.path.lexists(path.parent / 'messages.jsonl'):
                target = path.parent
        elif data.get('format') == 'chatarchive/1':
            rows = path.parent / 'messages.jsonl'
            if path.name != 'manifest.json' or rows not in files:
                raise ValueError('缺少完整档案')
            covered.add(rows)
            watched.append(rows)
            target = path.parent
    elif suffix in {'.txt', '.jsonl'} and before.size <= _PREVIEW:
        text = _prefix(path, _PREVIEW).decode('utf-8-sig').replace('\r\n', '\n')
        if suffix == '.txt':
            count = sum(1 for _ in HEADER.finditer(text))
        else:
            count = sum(1 for line in text.splitlines() if line.strip())
    # Record the directory identity alongside its current dependencies.
    # _same_source also checks for additions, independently of the timestamp.
    if target == path.parent or path.name.lower() == 'messages.jsonl':
        watched.append(path.parent)
    stamps = {}
    for dependency in watched:
        _check(stop)
        stamps[dependency] = _stamp(_local(dependency))
    if stamps[path] != before:
        raise ValueError(_EXPIRED)
    if 'chunked' in data and sum(stamps[p].size for p in parts) > MAX_ARCHIVE_BYTES:
        raise ValueError('消息分块过大')
    source = intake.inspect(target)
    if source['kind'] == 'unknown' or (path.is_dir() and source['kind'] != 'wechat-native'):
        return None
    if suffix == '.zip' and source['kind'] != 'wechat-native':
        data = _zip_details(path)
    row = _row(source, data, count)
    if row['kind'] == '群聊':
        source['groupChat'] = True
    return row, source, stamps


def _same_source(source, stamps):
    """Also check absent inputs which would change what the importer reads."""
    if any(_stamp(_local(path)) != stamp for path, stamp in stamps.items()):
        return False
    target = Path(source['path'])
    if target.is_dir():
        # Directory timestamps can be stale on Windows. These names decide
        # which importer wins and a new messages.jsonl can shadow QCE chunks.
        candidates = (target / name for name in ('manifest.json', 'messages.jsonl', 'chat_full_parsed.json'))
        if source['kind'] == 'wechat-native':
            # Refuse new or incomplete batches even if all original files and
            # folders still exist. Reuse the bounded, link-safe scan.
            _batches(target, stamps, stop=None)
    elif target.name.lower() == 'messages.jsonl':
        candidates = (target.parent / 'manifest.json',)
    else:
        return True
    for path in candidates:
        if path not in stamps:
            try:
                path.lstat()
            except FileNotFoundError:
                continue
            return False
    return True


class _Review(NamedTuple):
    source: dict
    stamps: dict[Path, _Stamp]
    expires: float


class LocalSessions:
    """A scan owns the candidate list. Reviewed choices outlive that list briefly."""

    def __init__(self):
        self._lock = threading.Lock()
        self._epoch = 0
        self._items = {}
        self._reviews = {}
        self.truncated = False

    def clear(self, *, reviews=False):
        with self._lock:
            self._epoch += 1
            self._items.clear()
            if reviews:
                self._reviews.clear()
            self.truncated = False
            return self._epoch

    def scan(self, folder, stop=None):
        current = self.clear()
        _check(stop)
        try:
            root = _source_path(folder)
        except (OSError, RuntimeError, UnicodeError):
            raise ValueError('请重新选择可读取的本机导出目录') from None
        home = Path.home().resolve()
        if (
            not root.is_dir()
            or root == root.parent
            or root in (home, home.parent)
            or root.name.casefold() in _SKIP
        ):
            raise ValueError('请选择具体的聊天导出目录')
        files, truncated = _inventory(root, stop)
        batch_roots = {
            p.parents[2]
            for p in files
            if len(p.relative_to(root).parts) >= 3
            and p.name == '聊天记录.txt'
            and p.parents[1].name == 'batches'
        }
        covered = {
            p
            for p in files
            if (p.parent in batch_roots and p.name == '聊天记录.txt')
            or (p.parents[1].name == 'batches' and p.parents[2] in batch_roots)
        }
        # Process manifests before loose JSONL so their chunks never become
        # separate sessions. An incomplete export should never look complete.
        paths = sorted(
            files | batch_roots,
            key=lambda p: (p.name.lower() != 'manifest.json', p.suffix.lower() == '.jsonl', str(p)),
        )
        result, items, seen = [], {}, set()
        incomplete = {p.parent for p in files if p.name.lower() == 'manifest.json'}
        attempted = 0
        with closing(FileIntake()) as intake:
            for path in paths:
                _check(stop)
                if path in covered or (
                    path.suffix.lower() == '.jsonl' and any(parent in incomplete for parent in path.parents)
                ):
                    continue
                if len(result) >= MAX_SESSIONS or attempted >= MAX_CANDIDATES:
                    truncated = True
                    break
                attempted += 1
                try:
                    info = _stamp(_local(path))
                    if info.identity in seen:
                        continue
                    limit = {'.txt': MAX_TEXT, '.jsonl': MAX_ARCHIVE_BYTES}.get(
                        path.suffix.lower(), MAX_DROP_BYTES
                    )
                    if info.size > limit:
                        truncated = True
                        continue
                    inspected = _inspect(path, info, files, covered, intake, stop)
                    if path.name.lower() == 'manifest.json':
                        incomplete.discard(path.parent)
                    if not inspected:
                        continue
                    row, source, stamps = inspected
                except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, zlib.error, EOFError):
                    continue
                seen.update(stamp.identity for stamp in stamps.values())
                items[row['id']] = source, stamps
                result.append(row)
        _label_batches(result, items, files)
        _check(stop)
        with self._lock:
            if self._epoch != current:
                raise Cancelled('扫描结果已更新')
            self._items, self.truncated = items, truncated
        return result

    def _prune_reviews(self, now):
        for key, review in list(self._reviews.items()):
            if now >= review.expires:
                del self._reviews[key]

    def _review_key(self, source, stamps):
        """Called under the picker lock. Reusing a key never extends its lifetime."""
        now = monotonic()
        self._prune_reviews(now)
        for key, review in self._reviews.items():
            if review.source is source:
                return key
        # Keep independent tabs usable, but bound retained state even for large
        # multi-part exports. Reuse the scan's stamps without copying them.
        total = len(stamps) + sum(len(review.stamps) for review in self._reviews.values())
        while self._reviews and (len(self._reviews) >= MAX_REVIEWS or total > MAX_REVIEW_STAMPS):
            oldest = self._reviews.pop(next(iter(self._reviews)))
            total -= len(oldest.stamps)
        key = secrets.token_urlsafe(24)
        self._reviews[key] = _Review(source, stamps, now + REVIEW_TTL_SECONDS)
        return key

    def resolve(self, id):
        with self._lock:
            entry = self._items.get(id) if isinstance(id, str) else None
            if entry:
                source, stamps = entry
                try:
                    if _same_source(source, stamps):
                        return dict(source, sourceReview=self._review_key(source, stamps))
                except (OSError, ValueError, RuntimeError):
                    pass
                del self._items[id]
        raise ValueError(_EXPIRED)

    def bind_review(self, key, path):
        """Admit a live picker choice once, then recheck that snapshot for the job's lifetime."""
        with self._lock:
            self._prune_reviews(monotonic())
            review = self._reviews.get(key) if isinstance(key, str) else None
            # Reject a different path before probing any caller-supplied file.
            # _same_source rechecks locality and link safety for the saved paths.
            if not review or not isinstance(path, (str, Path)) or str(path) != review.source['path']:
                raise ValueError(_EXPIRED)

        def verify():
            try:
                if _same_source(review.source, review.stamps):
                    return
            except (OSError, ValueError, RuntimeError):
                pass
            with self._lock:
                if self._reviews.get(key) is review:
                    del self._reviews[key]
            raise ValueError(_EXPIRED)

        verify()
        return verify

    def check_review(self, key, path):
        """Check a picker choice without granting any further use after expiry."""
        self.bind_review(key, path)
