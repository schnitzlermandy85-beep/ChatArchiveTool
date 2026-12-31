"""Loopback-only helper for qq_service_browser.cjs. All contacts and messages are synthetic."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
from threading import Thread
from urllib.parse import parse_qs, urlsplit


HOME = Path.home().resolve()
DATA = HOME / 'app-data'
TOKEN = 'synthetic-browser-only'


class SyntheticQCE(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data, status=200):
        raw = json.dumps({'success': status == 200, 'data': data}).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.headers.get('Authorization') != 'Bearer ' + TOKEN:
            return self.reply({}, 401)
        url = urlsplit(self.path)
        params = parse_qs(url.query)
        if url.path == '/health':
            return self.reply(dict(status='healthy', mode='plugin', online=True))
        if url.path == '/api/friends':
            if params.get('page') == ['1'] and params.get('forceRefresh') == ['true']:
                return self.reply(dict(currentPage=1, hasNext=True, friends=[
                    dict(uid='fixture-a', uin='10001234', remark='同名好友'),
                    dict(uid='fixture-other', nick='其他好友'),
                ]))
            if params.get('page') == ['2']:
                return self.reply(dict(currentPage=2, hasNext=False, friends=[
                    dict(uid='fixture-b', uin='10004888', remark='同名好友'),
                ]))
        if url.path == '/api/groups':
            return self.reply(dict(groups=[dict(groupCode='12340000', groupName='合成测试群')]))
        if url.path == '/api/recent-contacts' and params.get('includeAll') == ['true']:
            return self.reply(dict(contacts=[
                dict(chatType=1, peerUid='10004888', msgTime=1790822000),
                dict(chatType=2, peerUid='12340000', msgTime=1790821000),
            ]))
        if url.path == '/api/tasks/synthetic-task' and self.server.output:
            return self.reply(dict(taskId='synthetic-task', status='completed', filePath=self.server.output))
        self.reply({}, 404)

    def do_POST(self):
        if self.headers.get('Authorization') != 'Bearer ' + TOKEN:
            return self.reply({}, 401)
        if self.path != '/api/messages/export' or self.server.output:
            return self.reply({}, 409)
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        options = body['options']
        folder = Path(options['outputDir']).resolve(strict=True)
        if (folder.parent.parent != DATA / 'exports' or folder.name != 'source'
                or body.get('peer') != dict(chatType=1, peerUid='fixture-b', peerUin='10004888')
                or body.get('format') != 'JSON' or options.get('skipFileDownload') is not True):
            return self.reply({}, 400)
        lines = ['今天一起检查进度吗？', '好呀，下午确认。', '我已发来清单。', '收到了，谢谢你的帮助。']
        messages = [
            dict(id=str(i), timestamp=1790820000 + 100 * i,
                 sender=dict(uid=('fixture-self', 'fixture-b')[i % 2], name=('合成甲', '合成乙')[i % 2]),
                 content=dict(elements=[dict(type='text', data=dict(text=text))]))
            for i, text in enumerate(lines)
        ]
        output = folder / 'synthetic.json'
        with output.open('x', encoding='utf-8') as stream:
            json.dump(dict(chatInfo=dict(chatType=1, selfUid='fixture-self'), messages=messages), stream)
        self.server.output = str(output)
        self.reply(dict(taskId='synthetic-task'))


def main():
    if not HOME.name.startswith('chatarchive-qq-browser-') or os.environ.get('CHATARCHIVE_DATA_DIR') != str(DATA):
        raise SystemExit('Launch this fixture only through qq_service_browser.cjs in an isolated HOME.')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import web_app

    with ThreadingHTTPServer(('127.0.0.1', 0), SyntheticQCE) as qce:
        if qce.server_port == 40653:
            raise SystemExit('Refusing the default QCE port.')
        qce.output = None

        # The real QCE HTTP client can only connect to this fixture. No
        # subprocesses, client probes, token-file discovery or installers.
        def guard(event, args):
            if event == 'socket.connect' and args[1] != qce.server_address:
                raise RuntimeError('Unexpected outbound connection')
            if event in ('subprocess.Popen', 'os.system', 'os.posix_spawn', 'os.exec'):
                raise RuntimeError('External processes are disabled in this fixture')

        sys.addaudithook(guard)
        web_app.desktop_exporters.status = lambda: dict(desktopOS='test', qceInstallSupported=False)
        web_app.desktop_exporters.refresh_qce_token = lambda: ''
        web_app.native_share.share_status = lambda: {}
        web_app.screenshot_import.capability = web_app.mac_sessions.available = lambda: False
        web_app.voice_available = web_app.wechat_supported = lambda: False
        web_app.model_path = lambda: 'small'
        web_app.finish_onboarding()
        with web_app.make_server() as app:
            for server in (qce, app):
                Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
            try:
                print(json.dumps(dict(app=app.server_port, qce=qce.server_port, token=TOKEN)), flush=True)
                sys.stdin.readline()  # Parent closes stdin on both success and failure.
            finally:
                app.controller.stop.set()
                app.shutdown()
                qce.shutdown()


if __name__ == '__main__':
    main()
