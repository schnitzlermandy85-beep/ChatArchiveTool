"""Publish complete desktop archives without merging files from different exports."""

from __future__ import annotations

import os
from pathlib import Path
import re
import secrets
import tempfile
from typing import Callable

from core import Cancelled


# Only an unmodified text-only export can reuse a directory. Folders with
# resources, source copies, transcription caches or user files stay separate.
_TEXT_FILES = {'index.html', 'manifest.json', 'analysis.txt', 'media-manifest.json', 'messages.jsonl'}
_CHUNK = re.compile(r'messages-\d{5,}\.js')
_SUFFIX_BYTES = 5
_ARCHIVE_NAME = re.compile(r'(chat-[0-9a-f]{12})(?:-[0-9a-f]{%d})?' % (2 * _SUFFIX_BYTES))


def archive_family(folder: Path) -> Path | None:
    """Return the common base of a published archive and its non-overwriting variants."""
    match = _ARCHIVE_NAME.fullmatch(folder.name)
    return folder.with_name(match[1]) if match else None


def _linked(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction())


def _identical_file(left: Path, right: Path, stop) -> bool:
    if _linked(left) or _linked(right) or not left.is_file() or not right.is_file():
        return False
    if left.stat().st_size != right.stat().st_size:
        return False
    # A file's size and timestamps alone do not establish equality.
    with left.open('rb') as a, right.open('rb') as b:
        while True:
            if stop.is_set():
                raise Cancelled('已停止核对档案。')
            block = a.read(1024 * 1024)
            if block != b.read(1024 * 1024):
                return False
            if not block:
                return True


def _same_text_archive(existing: Path, staged: Path, stop) -> bool:
    """Never follow existing links or trust a stale viewer chunk."""
    try:
        if _linked(existing) or not existing.is_dir():
            return False
        expected = _TEXT_FILES | {'data'}
        if {item.name for item in staged.iterdir()} != expected:
            return False
        if {item.name for item in existing.iterdir()} - {'relationship-reports'} != expected:
            return False
        reports = existing / 'relationship-reports'
        if _linked(reports) or (reports.exists() and not reports.is_dir()):
            return False
        if _linked(existing / 'data') or _linked(staged / 'data'):
            return False
        chunks = {path.name for path in (staged / 'data').iterdir()}
        if not chunks or not all(_CHUNK.fullmatch(name) for name in chunks):
            return False
        if chunks != {path.name for path in (existing / 'data').iterdir()}:
            return False
        files = _TEXT_FILES | {'data/' + name for name in chunks}
        return all(_identical_file(existing / name, staged / name, stop) for name in sorted(files))
    except OSError:
        # Failure to compare an older archive never justifies overwriting it.
        return False


def publish_archive(
    preferred: Path,
    write: Callable[[Path], dict],
    *,
    stop,
    previous: Path | None = None,
    review: Callable[[], None] | None = None,
    on_cancel: Callable[[Path], bool] | None = None,
) -> tuple[Path, dict]:
    """Write beside the destination, recheck a chosen source, then publish once."""
    if review:
        review()
    preferred.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.chat-draft-', dir=preferred.parent) as temporary:
        # Keep QCE's output depth at <exports>/<job>/source. Renaming the
        # temporary directory itself publishes it in one operation.
        staged = Path(temporary)
        try:
            summary = write(staged)
            reuse = previous == preferred and _same_text_archive(preferred, staged, stop)
            if review:
                review()
            if stop.is_set():
                raise Cancelled('已停止保存档案。')
        except Cancelled:
            if on_cancel:
                if review:
                    review()
                try:
                    saved = on_cancel(staged)
                except OSError:
                    raise Cancelled('已停止。本次语音进度未保存，请检查保存位置。') from None
                if saved:
                    raise Cancelled('已停止。已保存完成的转写，重选相同来源、模型和保存位置即可继续。') from None
            raise
        if reuse:
            return preferred, summary
        target = preferred
        # Preserve historical names for the first successful export. Do not
        # remove old chunks, attachments or reports, including partial exports.
        while os.path.lexists(target):
            target = preferred.with_name(f'{preferred.name}-{secrets.token_hex(_SUFFIX_BYTES)}')
        staged.rename(target)
        return target, summary
