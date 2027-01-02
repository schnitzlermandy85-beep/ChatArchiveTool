"""Build and archive a native desktop package without including local user data."""
import argparse
import hashlib
from importlib.metadata import distribution
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import sysconfig

ROOT = Path(__file__).resolve().parents[1]


# Ship a reviewed list. A local run can create private reports beside a
# source file. Never copy docs/, examples/ or the repository recursively.
RELEASE_FILES = (
    'README.md', 'THIRD_PARTY_NOTICES.md',
    'docs/architecture.md', 'docs/maintenance.md', 'docs/context-validation.md',
    'docs/design.md', 'docs/relationship-roles.md', 'docs/psychology-requirements.txt',
    'docs/releases.md', 'docs/release-notes.md', 'docs/validation.md',
    'docs/images/quick-start.png', 'docs/images/mac-session.png', 'docs/images/mac-overlap.png',
    'docs/images/session-batches.png', 'docs/images/mac-current.png',
    'docs/images/history-search.png', 'docs/images/support.png', 'docs/images/flow-ready.png',
    'docs/images/flow-complete.png', 'docs/images/analysis.png', 'docs/images/report-mobile.png',
    'docs/images/paperbanana.png', 'docs/images/onboarding.gif', 'docs/images/qq-routes.png',
    'docs/images/wechat-identity.png', 'docs/images/review-excerpts.png', 'docs/images/group-ready.png',
    'examples/sample-report.html', 'examples/synthetic-chat/README.txt',
    'examples/synthetic-chat/messages.jsonl',
)


def main():
    sys.path.insert(0, str(ROOT))
    from scripts.runtime_assets import VENDOR_LICENSES, runtime_files

    parser = argparse.ArgumentParser()
    parser.add_argument('--version', default='dev')
    parser.add_argument('--skip-native-launcher-check', action='store_true',
                        help='Only for restricted shells without a macOS GUI session; validate native launch separately')
    args = parser.parse_args()
    if not args.version or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-_' for c in args.version):
        parser.error('Version may only contain ASCII letters, digits, dots, underscores and hyphens')
    expected_version = (ROOT / 'VERSION').read_text(encoding='ascii').strip()
    if args.version != 'dev' and args.version != expected_version:
        parser.error('Release version must match VERSION: ' + expected_version)
    arch = platform.machine().lower()
    if sys.platform == 'darwin':
        target = 'macOS-AppleSilicon' if arch == 'arm64' else 'macOS-Intel' if arch == 'x86_64' else None
    elif sys.platform == 'win32' and arch in ('amd64', 'x86_64'):
        target = 'Windows-x64'
    else:
        target = None
    if target is None:
        parser.error('Build on Windows x64 or macOS arm64/x86_64')
    runtime_files(ROOT)  # Fail before compiling any native helpers.
    if sys.platform == 'darwin':
        from build_screenshot_ocr import build as build_ocr
        build_ocr()
        from build_mac_sessions import build as build_sessions
        build_sessions()
    subprocess.run([sys.executable, '-m', 'PyInstaller', '--clean', '--noconfirm',
                    '--distpath', str(ROOT / 'dist'), '--workpath', str(ROOT / 'build/pyinstaller'),
                    str(ROOT / 'ChatArchiveTool.spec')], cwd=ROOT, check=True,
                   env={**os.environ, 'PYINSTALLER_CONFIG_DIR': str(ROOT / 'build/cache')})
    if sys.platform == 'darwin':
        from build_mac_launcher import build as build_launcher
        build_launcher(ROOT / 'dist/ChatArchiveTool.app')
        from build_wechat_share import build
        build(ROOT / 'dist/ChatArchiveTool.app', expected_version)
    name = f'ChatArchiveTool-{args.version}-{target}'
    stage = ROOT / 'build/release' / name
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    if sys.platform == 'darwin':
        shutil.copytree(ROOT / 'dist/ChatArchiveTool.app', stage / 'ChatArchiveTool.app', symlinks=True)
        executable = stage / 'ChatArchiveTool.app/Contents/MacOS/ChatArchiveTool'
    else:
        shutil.copytree(ROOT / 'dist/ChatArchiveTool', stage / 'ChatArchiveTool')
        executable = stage / 'ChatArchiveTool/ChatArchiveTool.exe'
    for filename in RELEASE_FILES:
        destination = stage / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / filename, destination)
    for filename in VENDOR_LICENSES:
        destination = stage / Path(filename).relative_to('vendor')
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / filename, destination)
    # Preserve runtime notices alongside the application's vendored licenses.
    for package in ('pyinstaller', 'packaging', 'certifi', 'Pillow', 'zstandard'):
        metadata = distribution(package)
        for item in metadata.files or []:
            if '.dist-info/' in str(item) and any(word in item.name.lower() for word in ('license', 'copying', 'notice')):
                target = stage / 'licenses' / package / Path(*item.parts[1:])
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(metadata.locate_file(item), target)
    candidates = [Path(sysconfig.get_path('stdlib')) / 'LICENSE.txt']
    for base in (Path(sys.base_prefix).resolve(), *Path(sys.base_prefix).resolve().parents):
        candidates += [base / 'LICENSE.txt', base / 'LICENSE']
    python_license = next((path for path in candidates if path.is_file()), None)
    if python_license is None:
        raise RuntimeError('Python runtime LICENSE not found; do not distribute without its notice')
    shutil.copy2(python_license, stage / 'licenses/Python-LICENSE.txt')
    # Exercise the actual packaged server and analysis engine before publishing.
    subprocess.run([sys.executable, str(ROOT / 'scripts/smoke_packaged.py'), str(executable)] +
                   (['--skip-native-launcher-check'] if args.skip_native_launcher_check else []), check=True)
    release_dir = ROOT / 'dist/release'
    release_dir.mkdir(parents=True, exist_ok=True)
    archive = release_dir / (name + '.zip')
    if sys.platform == 'darwin':
        # ditto preserves .app executable permissions and symlinks.
        subprocess.run(['ditto', '-c', '-k', '--sequesterRsrc', '--keepParent', str(stage), str(archive)], check=True)
    else:
        shutil.make_archive(str(archive.with_suffix('')), 'zip', stage.parent, stage.name)
    with archive.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    # macOS shasum treats a Windows carriage return as part of the file name.
    archive.with_suffix('.zip.sha256').write_bytes(f'{digest}  {archive.name}\n'.encode('utf-8'))
    from scripts.verify_release import verify_archive
    verify_archive(archive)
    print(f'Release package: {archive}')


if __name__ == '__main__':
    main()
