"""Local desktop API through an isolated, synthetic QCE service and a WeChat file."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch

from test_core import test_directory
from test_onboarding import running_server
from test_qq_messages import records
from web_app import LocalHTTPServer


class ExportFlowTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(test_directory()))
        self.server = self.enterContext(running_server())

    def post(self, route, body, code=200, authenticated=True):
        conn = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        headers = {'Content-Type': 'application/json'}
        if authenticated:
            headers['X-Archive-Token'] = self.server.auth
        try:
            conn.request('POST', '/api/' + route, json.dumps(body), headers)
            response = conn.getresponse()
            data = json.load(response)
            self.assertEqual(response.status, code, data)
            return data
        finally:
            conn.close()

    def done(self, expected='complete'):
        for _ in range(300):
            state = self.server.controller.snapshot()
            if not state['busy']:
                self.assertEqual(state['status'], expected, state['stage'])
                return state
            time.sleep(.01)
        self.fail('worker did not finish')

    def test_cancel_login_before_selecting_contact(self):
        started = threading.Event()
        def offline():
            started.set()
            return {'mode': 'plugin', 'online': False}
        with patch('web_app.QCE') as client, patch('desktop_exporters.local_port_open',return_value=True):
            client.return_value.health.side_effect=offline
            self.post('component', {'action':'prepare-qq', 'token':'mock'})
            self.assertTrue(started.wait(3))
            self.post('stop', {})
            state = self.done('stopped')
            self.assertEqual(state['sessions'], [])
            self.assertEqual(state['connection'], '已停止连接')
            client.return_value.sessions.assert_not_called()

    def test_local_qq_session_dates_export_and_csv(self):
        calls = []
        class FakeQCE(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                route = self.path.partition('?')[0]
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))) or b'{}')
                calls.append((route, body))
                if route == '/api/messages/export':
                    target = Path(body['options']['outputDir']) / 'example.json'
                    target.write_text(json.dumps({'messages': records(), 'chatInfo': {'type': 'private', 'selfUid': 'a'}}), encoding='utf-8')
                    self.server.file = str(target)
                data = {
                    '/health': {'status': 'healthy', 'mode': 'plugin', 'online': True},
                    '/api/recent-contacts': {'contacts': []},
                    '/api/friends': {'friends': [{'uid': 'b', 'nick': '示例乙'}]},
                    '/api/groups': {'groups': []},
                    '/api/messages/export': {'taskId': 'test'},
                    '/api/tasks/test': {'status': 'completed', 'filePath': getattr(self.server, 'file', '')},
                }.get(route)
                self.send_response(200 if data else 404)
                self.end_headers()
                self.wfile.write(json.dumps({'success': True, 'data': data}).encode())
            do_POST = do_GET

        with LocalHTTPServer(('127.0.0.1', 0), FakeQCE) as local, \
                patch('desktop_exporters.install_component', side_effect=AssertionError('No installation')):
            worker = threading.Thread(target=local.serve_forever, args=(.02,), daemon=True)
            worker.start()
            try:
                base = {'address': 'http://127.0.0.1:' + str(local.server_port), 'token': 'test-only'}
                self.post('component', dict(base, action='prepare-qq'))
                state = self.done('connected')
                self.assertEqual(len(state['sessions']), 1)
                selected, = state['sessions']
                self.assertEqual((selected['index'], selected['name'], selected['kind']), (0, '示例乙','私聊'))
                self.assertTrue(selected['key'])
                self.post('start', dict(base,platform='QQ',mode='direct',session=0,
                                        sessionKey='stale',output=str(self.root)),400)
                base['sessionKey'] = selected['key']
                self.post('start', dict(base, platform='QQ', mode='direct', session=0, messagesOnly=True,
                                        reportFlow={'mode':'local','relationship':'mentor'},
                                        begin='2026-10-01', end='2026-10-01', output=str(self.root)))
                state = self.done()
            finally:
                local.shutdown()
                worker.join(1)
        jobs = [body for route, body in calls if route.startswith('/api/messages/')]
        self.assertEqual(len(jobs), 1)
        self.assertTrue(jobs[0]['options']['skipFileDownload'])
        self.assertEqual(jobs[0]['filter']['endTime'] - jobs[0]['filter']['startTime'], 86399)
        self.assertEqual(state['reportFlow']['phase'], 'complete')
        self.assertEqual(state['analysisSummary']['relationshipLabel'], '师生')
        self.assertEqual(state['analysisSummary']['coverage']['sentMessageCount'], 0)
        self.assertEqual(state['summary']['messageCount'], 3)
        self.assertFalse(state['summary']['mediaProvided'])
        req = {'archive': state['analysisArchive'], 'format': 'csv'}
        result = self.post('archive/save-text', req)
        self.assertEqual(result['count'], 3)
        self.assertIn('你好', (Path(req['archive']) / result['filename']).read_text(encoding='utf-8-sig'))
        self.assertNotIn('test-only', json.dumps(state))

    def test_wechat_confirmed_and_view_only_are_isolated(self):
        source = self.root / 'synthetic.txt'
        source.write_text('·小甲\n2026年10月8日 08:30\n早上好\n\n·小乙\n2026年10月8日 09:00\n你好', encoding='utf-8')
        body = {'source': str(source)}
        self.post('wechat/participants', body, 403, False)
        preview = self.post('wechat/participants', body)
        self.assertNotIn('早上好', str(preview))
        start = dict(body, output=str(self.root / 'archives'), mode='import', platform='WeChat', transcribe=False)
        self.server.controller.state.update(analysisResult=True, analysisSummary={'demo': True})
        self.post('start', start)
        unconfirmed = self.done()
        self.assertIsNone(unconfirmed['analysisSummary'])
        self.assertFalse(unconfirmed['analysisResult'])
        self.assertFalse(unconfirmed['summary']['analysisEligible'])
        identity = {'name': '小乙', 'fingerprint': preview['fingerprint'], 'privateChat': True}
        self.post('start', dict(start, confirmedSelf=dict(identity, privateChat=False)), 400)
        self.post('start', dict(start, confirmedSelf=identity))
        state = self.done()
        self.assertNotEqual(state['analysisArchive'], unconfirmed['analysisArchive'])
        info = self.post('analysis/inspect', {'archive': state['analysisArchive']})
        self.assertEqual(info['quality']['historyCompleteness'], 'selected_messages_only')
        self.assertTrue(info['quality']['warnings'])
        self.assertTrue(state['summary']['analysisEligible'])
        request = {'archive': state['analysisArchive'], 'format': 'txt'}
        self.post('archive/save-text', request, 403, False)
        self.post('archive/save-text', dict(request, format='../other'), 400)
        self.post('archive/save-text', dict(request, archive=unconfirmed['analysisArchive']), 400)
        result = self.post('archive/save-text', request)
        self.assertIn('早上好', (Path(request['archive']) / result['filename']).read_text(encoding='utf-8'))
        source.write_text(source.read_text(encoding='utf-8').replace('你好', '晚安'), encoding='utf-8')
        self.post('start', dict(start, confirmedSelf=identity))
        self.assertEqual(self.done('error')['analysisArchive'], state['analysisArchive'])
