"""One user-drawn rectangle per request. No automatic screenshot fallback."""
import io
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
import warnings

from PIL import Image
import screenshot_import


_TIMEOUT = 90
_RETRY = '无法完成框选，请检查系统的屏幕录制权限，或手动导入截图。'


def _select(path, stop):
    # -i requires interaction, -s locks the picker to a drawn rectangle.
    # If the user holds Control, macOS may redirect the selection itself.
    # Never request or retrieve clipboard data, even if no file appears.
    process = subprocess.Popen(
        ['/usr/sbin/screencapture', '-i', '-s', '-t', 'png', str(path)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + _TIMEOUT
        while process.poll() is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError('框选已超时，请重新框选。')
            if stop.wait(min(remaining, 0.1)):
                return False
        if stop.is_set():
            return False
        if process.returncode == 0:
            return path.exists()
        if process.returncode == 1 and not path.exists():
            return False  # Escape can also produce status 1 with no file.
        raise ValueError(_RETRY)
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def _read_png(path):
    # The private directory starts empty. Only accept a single regular output
    # file and bound the read before passing the image to the OCR importer.
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(_RETRY)
    limit = screenshot_import.MAX_BYTES
    with open(path, 'rb', opener=lambda p, flags: os.open(p, flags | getattr(os, 'O_NOFOLLOW', 0))) as image:
        if not os.path.samestat(info, os.fstat(image.fileno())):
            raise ValueError(_RETRY)
        data = image.read(limit + 1)
    if len(data) > limit:
        raise ValueError('截图超过 8 MB，请缩小框选范围。')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=['PNG']) as png:
                if png.width * png.height > screenshot_import.MAX_PIXELS:
                    raise ValueError('截图超过 2500 万像素，请缩小框选范围。')
                png.verify()
    except (OSError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValueError('框选图片不完整，请重新框选。') from None
    return data


def capture_region(stop) -> bytes | None:
    """Return a selected PNG, or None if the user cancelled or stopped."""
    if stop.is_set():
        return None
    if sys.platform != 'darwin':
        raise ValueError('系统框选仅支持 macOS，请手动导入截图。')
    try:
        with tempfile.TemporaryDirectory(prefix='chatarchive-selection-') as directory:
            path = Path(directory) / 'selection.png'
            if stop.is_set() or not _select(path, stop):
                return None
            data = _read_png(path)
            return None if stop.is_set() else data
    except OSError:
        raise ValueError(_RETRY) from None
