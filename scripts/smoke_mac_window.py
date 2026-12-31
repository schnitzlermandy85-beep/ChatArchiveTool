"""Check the native WKWebView against the real app and the synthetic chat."""
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check():
    with tempfile.TemporaryDirectory(prefix='chatarchive-webkit-') as tmp:
        os.environ['CHATARCHIVE_DATA_DIR'] = tmp
        # Set the data directory before importing any application components.
        from web_app import make_server

        test = Path(tmp) / 'WindowSmoke'
        subprocess.run([
            'xcrun', 'swiftc', '-swift-version', '5', '-module-cache-path',
            str(ROOT / 'build/mac-launcher/module-cache'),
            '-target', platform.machine() + '-apple-macosx12.0',
            str(ROOT / 'native/mac_window.swift'), str(ROOT / 'tests/mac_window_smoke.swift'),
            '-framework', 'AppKit', '-framework', 'WebKit', '-o', str(test)
        ], check=True)
        with make_server() as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                subprocess.run([str(test), f'http://127.0.0.1:{server.server_port}/'],
                               timeout=60, check=True)
                assert server.controller.last is None, 'Opening a file must not start an export'
                summary = server.controller.snapshot()['analysisSummary']
                assert summary['demo'] and summary['mode'] == 'local'
                assert sum(summary['sentiment'].values()) == 1724
                assert (server.controller.analysis_last / 'report.html').is_file()
            finally:
                server.shutdown()


if __name__ == '__main__':
    check()
