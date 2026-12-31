"""Build the macOS Accessibility helper without inspecting any running app."""
from pathlib import Path
import platform
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def build():
    work = ROOT / 'build/mac-sessions'
    work.mkdir(parents=True, exist_ok=True)
    output = work / 'mac-sessions'
    base = ['xcrun', 'swiftc', '-swift-version', '5', '-O',
            '-module-cache-path', str(work / 'module-cache'),
            '-target', platform.machine() + '-apple-macosx12.0',
            str(ROOT / 'native/mac_sessions_core.swift')]
    # Only link the synthetic test with the platform-independent parser.
    # Building a release must never request access or inspect a real client.
    smoke = work / 'sessions-smoke'
    subprocess.run([*base, str(ROOT / 'tests/mac_sessions_smoke.swift'),
                    '-o', str(smoke)], check=True)
    subprocess.run([str(smoke)], check=True, timeout=10)
    subprocess.run([*base, str(ROOT / 'native/mac_sessions.swift'),
                    '-framework', 'AppKit', '-framework', 'ApplicationServices',
                    '-o', str(output)], check=True)
    subprocess.run(['codesign', '--force', '--sign', '-', str(output)], check=True)
    subprocess.run(['codesign', '--verify', '--strict', str(output)], check=True)
    return output


if __name__ == '__main__':
    print(build())
