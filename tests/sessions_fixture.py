"""Isolated, synthetic Mac client boundary for sessions_browser.cjs only."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class SyntheticWindow:
    trusted = False
    started = False

    def run(self, command, platform, session=None):
        if command in ('status', 'request'):
            running, self.started = self.started, True
            if command == 'request':
                self.trusted = True
            return dict(ok=True, running=running, trusted=self.trusted)
        assert self.trusted and platform in ('WeChat', 'QQ')
        choices = ['小禾', '读书分享会', '周五交稿', '无可核对消息']
        if command == 'list':
            return dict(ok=True, sessions=[dict(id=str(i)*64, name=name, isGroup=i == 1)
                                          for i, name in enumerate(choices)])
        assert command == 'read'
        index = int(session[0])
        if index == 3:
            return dict(ok=False, code='no_messages', error='未能核对发送者，请选择聊天文件。')
        people = ['阿岚', '小禾', '小森'] if index == 1 else ['阿岚', '小禾']
        lines = ['校样还有两张图没收到。', '我来核对，十点给你。', '谢谢你！', '都发到邮箱了。']
        rows = [dict(sender=people[i % len(people)], time=f'2026-12-11T09:{i:02d}:00+08:00',
                     text=lines[i % len(lines)], timePrecision='minute') for i in range(16)]
        return dict(ok=True, name=choices[index], scope='visible', messages=rows, skipped=2)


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
            stack.enter_context(patch('mac_sessions._run', SyntheticWindow().run))
            stack.enter_context(patch('mac_capture.capture_region', side_effect=pick))
            stack.enter_context(patch('screenshot_import.capability', return_value=True))
            vision=SimpleNamespace(run=lambda *a,**kw: SimpleNamespace(returncode=0, stdout=json.dumps(lines).encode()))
            stack.enter_context(patch('screenshot_import.subprocess',vision))
            with web_app.make_server() as server:
                print(json.dumps({'origin': f'http://127.0.0.1:{server.server_port}', 'dir':tmp}), flush=True)
                server.serve_forever(poll_interval=.1)
