"""Resume desktop voice work without carrying old messages into a fresh archive."""

from __future__ import annotations

import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading


_CACHE = 'transcription-cache.json'
_FORMAT = 'chatarchive/voice-progress-1'
_STATUSES = {'完成', '未识别出语音'}
_PROGRESS_LOCK = threading.Lock()


def _linked(path):
    return path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction())


def _stamp(path):
    if _linked(path.parent) or _linked(path) or not path.is_file():
        return None
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _unique_object(pairs):
    # Duplicate names would silently discard data on the next write.
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('转写进度包含重复字段')
    return result


def _read(path):
    try:
        stamp = _stamp(path)
        if stamp:
            raw = path.read_bytes()
            data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object)
            if isinstance(data, dict) and stamp == _stamp(path):
                return data, (stamp, hashlib.sha256(raw).digest())
    except (OSError, ValueError, RecursionError):
        pass
    return {}, None


def _completed(entries):
    """Accept only finished model results bound to real audio, with no extra fields."""
    if not isinstance(entries, dict):
        return {}
    clean = {}
    for key, value in entries.items():
        if not isinstance(value, dict):
            continue
        model, status, text = value.get('model'), value.get('status'), value.get('text')
        if not isinstance(model, str) or not isinstance(status, str) or status not in _STATUSES:
            continue
        if not isinstance(text, str) or bool(text) != (status == '完成'):
            continue
        if not key.endswith(':' + model):
            continue
        message, _, digest = key[: -len(model) - 1].rpartition(':')
        if message and re.fullmatch('[a-f0-9]{64}', digest):
            clean[key] = {'model': model, 'status': status, 'text': text, 'machineGenerated': True}
    return clean


def _publish_new(draft, target):
    """Publish without replacing a file that arrived after the initial check."""
    if os.name == 'nt':
        draft.rename(target)  # Windows rename refuses an existing destination.
        return
    try:
        os.link(draft, target)
    except OSError as error:
        if error.errno not in (errno.ENOTSUP, errno.EPERM, errno.ENOSYS):
            raise
        # Removable volumes such as exFAT may not support hard links.
        with draft.open('rb') as source:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as output:
                shutil.copyfileobj(source, output)


class VoiceProgress:
    """One job's lookup table. Only a requested, exact match goes to the new archive."""

    def __init__(self, target: Path, previous: Path | None = None):
        self.path = target.with_name(f'.{target.name}.voice.local.json')
        self._target = target.name
        self._stamp = None
        self._paused = {}
        self._records = {}
        candidates = [target]
        if previous and previous.parent == target.parent and re.fullmatch(
            re.escape(target.name) + '-[0-9a-f]{10}', previous.name
        ):
            candidates.append(previous)
        for folder in candidates:
            entries, _ = _read(folder / _CACHE)
            self._records.update(_completed(entries))
        data, stamp = _read(self.path)
        # Older archive caches are read-only and may contain extra fields.
        # A checkpoint we might replace or delete must match our full schema.
        completed = _completed(data.get('completed'))
        if (
            set(data) == {'format', 'target', 'completed'}
            and data['format'] == _FORMAT
            and data['target'] == target.name
            and completed
            and completed == data['completed']
            and all(value['machineGenerated'] is True for value in data['completed'].values())
        ):
            self._stamp = stamp
            self._paused = completed
            self._records.update(self._paused)

    def options(self):
        return {'resume': self._lookup} if self._records else {}

    def _lookup(self, key):
        self._paused.pop(key, None)
        return self._records.get(key)

    def _unchanged(self):
        if self._stamp is None:
            return not _linked(self.path.parent) and not os.path.lexists(self.path)
        # A sync or restore can preserve both byte count and modification time.
        stamp, digest = self._stamp
        if _stamp(self.path) != stamp:
            return False
        current = hashlib.sha256()
        with self.path.open('rb') as stream:
            while block := stream.read(1024 * 1024):
                current.update(block)
        return current.digest() == digest and _stamp(self.path) == stamp

    def pause(self, staged: Path):
        entries, _ = _read(staged / _CACHE)
        completed = _completed(entries)
        if not completed:
            return False
        payload = {
            'format': _FORMAT,
            'target': self._target,
            'completed': {**self._paused, **completed},
        }
        # Keep the temporary file in the private draft so cleanup also covers a failed write.
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=staged, delete=False) as stream:
            json.dump(payload, stream, ensure_ascii=False)
        with _PROGRESS_LOCK:
            if not self._unchanged():
                raise FileExistsError('转写进度文件已变化')
            draft = Path(stream.name)
            if self._stamp is None:
                _publish_new(draft, self.path)
            else:
                draft.replace(self.path)
        return True

    def finish(self):
        """Only remove the checkpoint this job opened, never an unrelated file."""
        with _PROGRESS_LOCK:
            if self._stamp and not self._paused and self._unchanged():
                self.path.unlink()
