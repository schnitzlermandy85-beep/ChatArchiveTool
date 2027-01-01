"""Exact, portable data files for the desktop runtime. No directory globs."""

from pathlib import Path


VENDOR_LICENSES = (
    'vendor/licenses/Dukou-LICENSE',
    'vendor/licenses/README.md',
    'vendor/licenses/Whisper-MIT.txt',
    'vendor/licenses/rust-silk-BSD.txt',
    'vendor/licenses/wechat-exporter-mac-LICENSE',
    'vendor/licenses/wxvault/LICENSE',
    'vendor/licenses/wxvault/NOTICE',
)
_RUNTIME_FILES = (
    'VERSION',
    'THIRD_PARTY_NOTICES.md',
    'viewer.html',
    'examples/synthetic-chat/messages.jsonl',
    'vendor/wechat_export/LICENSE',
    'vendor/wechat_export/UPSTREAM.txt',
    'vendor/wechat_export/exporter_core.py',
    'vendor/wechat_export/wechat_data_dirs.py',
    *VENDOR_LICENSES,
)


def runtime_files(root: Path) -> tuple[str, ...]:
    """Derive UI resources from the entry page, and reject local substitutions."""
    from web_assets import REPORT_ASSETS, read_web_assets

    root = root.resolve()
    names = ('index.html', *read_web_assets(root), *REPORT_ASSETS)
    files = (*_RUNTIME_FILES, *('web/' + name for name in names))
    for name in files:
        path = root / name
        if not path.is_file() or path.resolve() != path:
            raise ValueError(f'应用资源不存在或指向其他位置，请核对 {name}')
    return files
