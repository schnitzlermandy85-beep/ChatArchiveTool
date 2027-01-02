"""Isolated, synthetic Mac client boundary for sessions_browser.cjs only."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from synthetic_window import SyntheticWindow

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


if __name__ == '__main__':
    with TemporaryDirectory(prefix='MacChatTest-') as tmp:
        os.environ.update(HOME=tmp, USERPROFILE=tmp, CHATARCHIVE_DATA_DIR=tmp)
        import web_app
        # Stub only the OS picker and Vision. Keep draft management, HTTP,
        # identity confirmation, archival and analysis on the normal backend.
        import io
        from PIL import Image
        import contextlib
        from types import SimpleNamespace
        from threading import Event
        image = io.BytesIO()
        Image.new('RGB', (200, 180), 'white').save(image, 'PNG')
        lines = [{'text':t, 'confidence':.95, 'box':[x,y,.3,.12]}
                 for t,x,y in [('谢谢你',.1,.1),('没问题',.6,.6)]]
        def pick(stop):
            assert isinstance(stop, Event)
            return next(results)
        results = iter([None, image.getvalue(), None])
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch('mac_sessions.available', return_value=True))
            window = SyntheticWindow({'WeChat': '周五交稿', 'QQ': '读书分享会'})
            stack.enter_context(patch('mac_sessions._run', window.run))
            stack.enter_context(patch('mac_capture.capture_region', side_effect=pick))
            stack.enter_context(patch('screenshot_import.capability', return_value=True))
            vision=SimpleNamespace(run=lambda *a,**kw: SimpleNamespace(returncode=0, stdout=json.dumps(lines).encode()))
            stack.enter_context(patch('screenshot_import.subprocess',vision))
            with web_app.make_server() as server:
                print(json.dumps({'origin': f'http://127.0.0.1:{server.server_port}', 'dir':tmp}), flush=True)
                server.serve_forever(poll_interval=.1)
