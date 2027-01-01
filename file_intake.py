"""Classify user-selected local exports and stage browser drops for this session.

Detection is a routing hint. The normal importers still validate the full source
before archiving or analyzing it. No archive member is extracted here.
"""

from __future__ import annotations

import codecs
import json
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import sys
import tempfile
import threading
from typing import NamedTuple
import zipfile

from analysis_input import MAX_MANIFEST_BYTES, _chunks, chat_metadata, group_signal
from wechat_native import HEADER, transcripts, validated_entries


class _Hint(NamedTuple):
    platform: str
    kind: str
    group: bool = False


MAX_DROP_BYTES = 256 * 1024 * 1024
_READ_SIZE = 256 * 1024
_EXTENSIONS = {'.json', '.jsonl', '.txt', '.zip'}
_UNKNOWN = _Hint('unknown', 'unknown')
_NATIVE = _Hint('WeChat', 'wechat-native')
_WECHAT = _Hint('WeChat', 'wechat-json')
_QQ = _Hint('QQ', 'qq')
_LOCAL_ONLY = '请选择本机上的文件或目录。网络共享请先复制到本机。'
_WHITESPACE = re.compile(r'\s*')
_COLON = re.compile(r'\s*:\s*')
_COMMA = re.compile(r'\s*,')


def _reserved(filename):
    # Apply Windows device-name rules to drops even on a Mac.
    if hasattr(ntpath, 'isreserved'):
        return ntpath.isreserved(filename)
    return PureWindowsPath(filename).is_reserved()


def _local_volume(path):
    if sys.platform == 'win32':
        import ctypes

        # Refuse mapped network drives as well as explicit UNC paths.
        return ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3, 5, 6)
    if sys.platform == 'darwin':
        import ctypes

        # Darwin sys/mount.h, statfs64.f_flags at byte 64, MNT_LOCAL.
        # Python's statvfs exposes only a subset of Darwin's flags.
        info = ctypes.create_string_buffer(4096)
        if ctypes.CDLL(None).statfs64(os.fsencode(path), info) != 0:
            return False
        return bool(ctypes.c_uint32.from_buffer(info, 64).value & 0x1000)
    if sys.platform.startswith('linux'):
        # Match the most specific mount, including bind mounts.
        mounts = Path('/proc/self/mountinfo')
        if mounts.is_file():
            fs, depth = '', -1
            for line in mounts.read_text(errors='replace').splitlines():
                config, _, device = line.partition(' - ')
                root = Path(re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), config.split()[4]))
                if len(root.parts) >= depth and path.is_relative_to(root):
                    depth, fs = len(root.parts), device.split()[0]
            return fs not in {'nfs', 'nfs4', 'cifs', 'smb3', 'smbfs', 'fuse.sshfs', 'fuse.davfs'}
    return True


def _link(path):
    return path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction())


def _source_path(value):
    if not isinstance(value, (str, Path)) or not str(value).strip():
        raise ValueError('请选择要导入的聊天记录')
    text = str(value)
    path = Path(text)
    if (
        not path.is_absolute()
        or text.replace('\\', '/').startswith('//')
        or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in text)
        or sys.platform == 'win32'
        and (':' in text[2:] or _reserved(path.name) or not _local_volume(path))
    ):
        raise ValueError(_LOCAL_ONLY)
    if _link(path):
        raise ValueError('请选择聊天记录原文件或目录，不能使用链接')
    path = path.resolve(strict=True)
    if str(path).replace('\\', '/').startswith('//') or not _local_volume(path):
        raise ValueError(_LOCAL_ONLY)
    if not path.is_file() and not path.is_dir():
        raise ValueError('请选择普通聊天文件或导出目录')
    return path


def _prefix(path, size=_READ_SIZE):
    with path.open('rb') as stream:
        return stream.read(size)


def _native(raw):
    text = codecs.getincrementaldecoder('utf-8-sig')('replace').decode(raw)
    return _NATIVE if HEADER.match(text.replace('\r\n', '\n')) else _UNKNOWN


def _platform(manifest):
    return {'qq': 'QQ', 'wechat': 'WeChat'}.get(str(manifest.get('platform')).lower(), 'unknown')


def _row_type(row):
    if not isinstance(row, dict):
        return _UNKNOWN
    if row.get('id') is not None and isinstance(row.get('sender'), dict):
        if 'analysisText' in row or ('parts' in row and 'text' in row):
            return _Hint('unknown', 'archive')
        if 'content' in row or 'text' in row:
            return _QQ
    return _UNKNOWN


def _session_hint(route, manifest, first=None):
    """Keep explicit group evidence attached to the matching route only.

    Use the importer's metadata rules. A preview can use an already decoded
    first row, but never reads additional chunks or estimates participant counts.
    """
    if route == _UNKNOWN:
        return route
    try:
        chat = chat_metadata(manifest)
    except ValueError:
        # The full importer reports malformed session metadata on selection.
        return route
    if chat.get('type') == 'group' or (isinstance(first, dict) and group_signal(first, message=True)):
        return route._replace(group=True)
    return route


def _json_header(text):
    """Read leading top-level fields and a single message from large JSON."""
    decoder = json.JSONDecoder()
    text = text.lstrip()
    if not text.startswith('{'):
        return {}
    pos, header = 1, {}
    while True:
        pos = _WHITESPACE.match(text, pos).end()
        key, pos = decoder.raw_decode(text, pos)
        colon = _COLON.match(text, pos)
        if not colon or not isinstance(key, str):
            break
        pos = colon.end()
        if key == 'messages' and text[pos : pos + 1] == '[':
            pos = _WHITESPACE.match(text, pos + 1).end()
            row, _ = decoder.raw_decode(text, pos)
            header[key] = [row]
            break
        header[key], pos = decoder.raw_decode(text, pos)
        comma = _COMMA.match(text, pos)
        if not comma:
            break
        pos = comma.end()
    return header


def _json_hint(path):
    suffix = path.suffix.lower()
    manifest = path.name.lower() == 'manifest.json'
    size = MAX_MANIFEST_BYTES if manifest else _READ_SIZE
    raw = _prefix(path, size + 1)
    if manifest and len(raw) > size:
        raise ValueError('聊天清单过大，请选择单个会话')
    if suffix == '.jsonl':
        line = next((line for line in raw.decode('utf-8-sig', 'replace').splitlines() if line.strip()), '')
        first = json.loads(line) if line else None
        return _session_hint(_row_type(first), {}, first)
    if len(raw) > size:
        text = codecs.getincrementaldecoder('utf-8-sig')().decode(raw)
        data = _json_header(text)
    else:
        data = json.loads(raw.decode('utf-8-sig'))
    if not isinstance(data, dict):
        return _UNKNOWN
    if data.get('format') == 'chatarchive/1':
        companion = path.parent / 'messages.jsonl'
        if _link(companion) or not companion.is_file():
            raise ValueError('请选含 messages.jsonl 的完整聊天档案目录')
        return _session_hint(_Hint(_platform(data), 'archive'), data)
    if 'chunked' in data:
        for relative, _ in _chunks(data):
            target = path.parent
            for name in Path(relative).parts:
                target = target / name
                if _link(target):
                    raise ValueError('分块目录包含链接，请选择原始导出文件夹')
            if not target.is_file() or not target.resolve().is_relative_to(path.parent):
                raise ValueError('分块清单需要配套消息，请选择 QQ 导出目录或完整 ZIP')
        return _session_hint(_QQ, data)
    rows = data.get('messages')
    if not isinstance(rows, list):
        return _UNKNOWN
    first = rows[0] if rows and isinstance(rows[0], dict) else {}
    if 'exporter_version' in data or (
        len(raw) > size and 'local_id' in first and 'sender_username' in first
    ):
        return _session_hint(_WECHAT, data, first)
    if _row_type(first) == _QQ or isinstance(data.get('chatInfo'), dict):
        return _session_hint(_QQ, data, first)
    return _UNKNOWN


def _zip_hint(path):
    with zipfile.ZipFile(path) as archive:
        # Enforce the native importer's existing path, type and size checks
        # before reading even a small preview from an untrusted ZIP.
        entries = validated_entries(archive)
        files = {entry.filename for entry in entries if not entry.is_dir()}
        found = []
        remaining = MAX_MANIFEST_BYTES
        for name in files:
            if name.split('/')[-1] != 'manifest.json':
                continue
            remaining -= archive.getinfo(name).file_size
            if remaining < 0:
                raise ValueError('ZIP 中的聊天清单过大，请选择单个会话')
            data = json.loads(archive.read(name).decode('utf-8-sig'))
            if not isinstance(data, dict):
                continue
            prefix = name[: -len('manifest.json')]
            if 'chunked' in data:
                if any(prefix + filename not in files for filename, _ in _chunks(data)):
                    raise ValueError('ZIP 缺少分块消息文件，请选择完整的 QQ 会话导出')
                found.append(_session_hint(_QQ, data))
            elif data.get('format') == 'chatarchive/1' and prefix + 'messages.jsonl' in files:
                found.append(_session_hint(_Hint(_platform(data), 'archive'), data))
        if len(found) > 1:
            raise ValueError('ZIP 包含多个聊天档案，请选择其中一个会话')
        try:
            selected = transcripts(zipfile.Path(archive), path)
        except ValueError:
            selected = []
        if selected and _native(_prefix(selected[0], 8192)) == _NATIVE:
            return _UNKNOWN if found else _NATIVE
        return found[0] if found else _UNKNOWN


def _directory_hint(folder):
    manifest, rows, wechat = (
        folder / name for name in ('manifest.json', 'messages.jsonl', 'chat_full_parsed.json')
    )
    if any(_link(f) for f in (manifest, rows, wechat)):
        raise ValueError('导出目录存在链接，请选择原始聊天文件')
    if wechat.is_file():
        if rows.is_file() or manifest.is_file():
            return _UNKNOWN
        hint = _json_hint(wechat)
        return hint if hint.kind == 'wechat-json' else _UNKNOWN
    if manifest.is_file():
        hint = _json_hint(manifest)
        if hint != _UNKNOWN:
            return hint
    if rows.is_file():
        return _json_hint(rows)
    batches = folder / 'batches'
    if _link(batches):
        return _UNKNOWN
    # Match native exports including Dukou's batches, without traversing the
    # rest of a user's folders or following links to unrelated files.
    primary = folder / '聊天记录.txt'
    if not batches.is_dir() and not _link(primary) and primary.is_file():
        return _native(_prefix(primary, 8192))
    native, other = [], []
    scan = batches if batches.is_dir() else folder
    for i, item in enumerate(scan.iterdir()):
        if i >= 10000:
            return _UNKNOWN
        if _link(item):
            continue
        if item.is_dir():
            text = item / '聊天记录.txt'
            if not _link(text) and text.is_file():
                native.append(text)
        elif item.suffix.lower() == '.txt' and item.is_file():
            other.append(item)
    candidates = native or other
    if len(candidates) == 1 or (native and scan == batches):
        return _native(_prefix(min(candidates), 8192))
    return _UNKNOWN


class FileIntake:
    """Private, bounded staging for dropped files; never delete originals."""

    def __init__(self):
        self._temp = tempfile.TemporaryDirectory(prefix='chatarchive-intake-')
        self._root = Path(self._temp.name).resolve()
        self._slots = []
        self._lock = threading.RLock()
        self._closed = False

    def owns(self, path):
        return Path(path).resolve().is_relative_to(self._root)

    def inspect(self, path):
        try:
            source = _source_path(path)
        except (OSError, RuntimeError, UnicodeError):
            raise ValueError('无法读取选中的导出，请核对文件位置和访问权限') from None
        try:
            suffix = source.suffix.lower()
            if source.is_dir():
                hint = _directory_hint(source)
            elif suffix == '.zip':
                hint = _zip_hint(source)
            elif suffix == '.txt':
                hint = _native(_prefix(source, 8192))
            elif suffix in ('.json', '.jsonl'):
                if source.name.lower() == 'messages.jsonl' and (source.parent / 'manifest.json').is_file():
                    hint = _directory_hint(source.parent)
                else:
                    hint = _json_hint(source)
                if hint.kind == 'archive' and suffix == '.json':
                    source = source.parent
            else:
                raise ValueError('请选择 JSON、JSONL、TXT、ZIP 或聊天导出目录')
        except (json.JSONDecodeError, UnicodeError, RecursionError):
            hint = _UNKNOWN
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError):
            raise ValueError('ZIP 损坏或格式不支持，请重新选择完整导出') from None
        except OSError:
            raise ValueError('无法读取选中的导出，请核对文件位置和访问权限') from None
        return {
            'path': str(source),
            'platform': hint.platform,
            'kind': hint.kind,
            'name': source.name,
            **({'groupChat': True} if hint.group else {}),
        }

    def receive(self, stream, length, filename):
        if type(length) is not int or not 0 < length <= MAX_DROP_BYTES:
            raise ValueError('请选择非空且不超过 256 MB 的文件，大文件请使用本机文件选择器')
        if (
            not isinstance(filename, str)
            or not filename
            or filename != filename.strip()
            or any(ord(c) < 32 or c in '/\\:*?"<>|' for c in filename)
            or _reserved(filename)
            or len(filename.encode('utf-8')) > 255
            or Path(filename).suffix.lower() not in _EXTENSIONS
        ):
            raise ValueError('请拖入一个有效的 JSON、JSONL、TXT 或 ZIP 文件')
        with self._lock:
            if self._closed:
                raise ValueError('本次导入已结束，请重新打开应用')
            if not _local_volume(self._root):
                raise ValueError(_LOCAL_ONLY)
            slot = Path(tempfile.mkdtemp(dir=self._root))
            try:
                dest = slot / filename
                with dest.open('xb') as output:
                    remaining = length
                    while remaining:
                        limit = min(remaining, _READ_SIZE)
                        data = stream.read(limit)
                        if not isinstance(data, bytes) or not 0 < len(data) <= limit:
                            raise ValueError('文件接收不完整，请重新拖入')
                        output.write(data)
                        remaining -= len(data)
                result = self.inspect(dest)
                if len(self._slots) == 2:
                    shutil.rmtree(self._slots[0])
                    self._slots.pop(0)
                self._slots.append(slot)
                return result
            except BaseException:
                shutil.rmtree(slot, ignore_errors=True)
                raise

    def close(self):
        with self._lock:
            self._closed = True
            self._temp.cleanup()
