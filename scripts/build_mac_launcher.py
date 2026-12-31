"""Install the AppKit reopen/lifecycle shell around the PyInstaller backend."""
from pathlib import Path
import platform
import plistlib
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def register_document_types(info_path):
    """Offer Finder's Open With without changing any system-wide default."""
    info = plistlib.loads(info_path.read_bytes())
    json_lines = 'com.chatarchivetool.json-lines'
    info['UTImportedTypeDeclarations'] = [{
        'UTTypeIdentifier': json_lines,
        'UTTypeDescription': 'JSON Lines',
        'UTTypeConformsTo': ['public.plain-text'],
        'UTTypeTagSpecification': {'public.filename-extension': ['jsonl']},
    }]
    info['CFBundleDocumentTypes'] = [{
        'CFBundleTypeName': '聊天记录',
        'CFBundleTypeRole': 'Viewer',
        'LSHandlerRank': 'Alternate',
        'LSItemContentTypes': ['public.zip-archive', 'com.pkware.zip-archive',
                               'public.plain-text', 'public.json', json_lines],
    }]
    info_path.write_bytes(plistlib.dumps(info))


def build(app):
    contents = Path(app) / 'Contents/MacOS'
    executable = contents / 'ChatArchiveTool'
    backend = contents / 'ChatArchiveToolBackend'
    executable.rename(backend)
    # The former main executable was sealed with the bundle's Info.plist.
    # Re-sign it as nested helper code before sealing the new main executable.
    subprocess.run(['codesign', '--force', '--sign', '-', str(backend)], check=True)
    register_document_types(contents.parent / 'Info.plist')
    work = ROOT / 'build/mac-launcher'
    work.mkdir(parents=True, exist_ok=True)
    subprocess.run(['xcrun', 'swiftc', '-swift-version', '5', '-O',
                    '-module-cache-path', str(work / 'module-cache'),
                    '-target', platform.machine() + '-apple-macosx12.0',
                    str(ROOT / 'native/mac_launcher.swift'), str(ROOT / 'native/mac_window.swift'),
                    '-framework', 'AppKit', '-framework', 'WebKit',
                    '-o', str(executable)], check=True)
    subprocess.run(['codesign', '--force', '--sign', '-', str(executable)], check=True)
