"""Check WKWebView and the real app. All client sessions and documents are synthetic."""
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(ROOT / 'tests'))

from synthetic_window import SyntheticWindow


def scenario(test, platform_name, directory):
    # The Swift window uses the real bridge. Stub the OS chat boundary before
    # launching the service so a regression can never inspect a running client.
    from web_app import make_server

    window = SyntheticWindow({'QQ': '读书分享会'})
    window.trusted = window.started = True
    with patch.dict(os.environ, CHATARCHIVE_DATA_DIR=str(directory)), \
            patch('mac_sessions.available', return_value=True), \
            patch('mac_sessions._run', side_effect=window.run) as helper, \
            patch('relationship._call_api', side_effect=AssertionError('Unexpected model request')) as model, \
            make_server() as server:
        worker = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
        worker.start()
        try:
            subprocess.run([str(test), f'http://127.0.0.1:{server.server_port}/', platform_name],
                           timeout=60, check=True)
            controller = server.controller
            snapshot = controller.snapshot()
            summary = snapshot['analysisSummary']
            assert summary['mode'] == 'local'
            assert (controller.analysis_last / 'report.html').is_file()
            model.assert_not_called()
            if platform_name == 'demo':
                helper.assert_not_called()
                assert controller.last is None, 'Opening a file must not start an export'
                assert summary['demo'] and sum(summary['sentiment'].values()) == 1724
                return
            first_read = 'extend' if platform_name == 'QQ' else 'read'
            assert [call.args[:2] for call in helper.call_args_list] == [
                (operation, platform_name) for operation in ('status', 'list', first_read, 'extend')]
            assert snapshot['summary']['historyCompleteness'] == 'visible_messages_only'
            if platform_name == 'WeChat':
                assert snapshot['summary']['visibleScreenCount'] == 2
                assert snapshot['summary']['overlapRows'] == 3
                assert summary['messageCount'] == 23
            else:
                assert 'visibleScreenCount' not in snapshot['summary']
                assert summary['messageCount'] == 16
            assert summary['relationship'] == ('friend' if platform_name == 'WeChat' else 'group')
            entry, = controller.history.entries()
            assert entry['id'] == snapshot['analysisHistoryId'] and entry['platform'] == platform_name
            assert controller.history.read_html(entry['id']) == (controller.analysis_last / 'report.html').read_bytes()
        finally:
            server.shutdown()
            worker.join()


def check():
    with tempfile.TemporaryDirectory(prefix='chatarchive-webkit-') as tmp, \
            patch.dict(os.environ, HOME=tmp, USERPROFILE=tmp, CHATARCHIVE_DATA_DIR=tmp):
        test = Path(tmp) / 'WindowSmoke'
        subprocess.run([
            'xcrun', 'swiftc', '-swift-version', '5', '-module-cache-path',
            str(ROOT / 'build/mac-launcher/module-cache'),
            '-target', platform.machine() + '-apple-macosx12.0',
            str(ROOT / 'native/mac_window.swift'), str(ROOT / 'tests/mac_window_smoke.swift'),
            '-framework', 'AppKit', '-framework', 'WebKit', '-o', str(test)
        ], check=True)
        for name in ('demo', 'WeChat', 'QQ'):
            scenario(test, name, Path(tmp) / name)


if __name__ == '__main__':
    check()
