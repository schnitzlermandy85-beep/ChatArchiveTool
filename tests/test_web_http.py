"""Exercise the desktop HTTP boundary on loopback with a synthetic controller."""
from contextlib import closing, nullcontext
from http.client import HTTPConnection
import io
import json
from pathlib import Path
import socket
from threading import Event, Thread
import unittest
from unittest.mock import Mock, patch
from urllib.parse import quote

from test_core import test_directory
import web_app
from web_http import DesktopHandler


class DisconnectTests(unittest.TestCase):
    def handler(self, raw=b''):
        handler = DesktopHandler.__new__(DesktopHandler)
        handler.rfile = io.BytesIO(raw)
        handler.wfile = Mock()
        handler.client_address = ('127.0.0.1', 12345)
        handler.close_connection = False
        return handler

    def test_browser_can_abandon_a_connection_before_the_request_is_ready(self):
        for error in (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            with self.subTest(error=error):
                handler = self.handler()
                handler.rfile = Mock()
                handler.rfile.readline.side_effect = error()
                handler.handle_one_request()
                self.assertTrue(handler.close_connection)
                handler.wfile.write.assert_not_called()

    def test_disconnect_during_headers_or_body_never_replays_an_action(self):
        for responses in ([ConnectionResetError()], [None, BrokenPipeError()]):
            with self.subTest(chunk=len(responses)):
                handler = self.handler(b'GET / HTTP/1.1\r\nHost: localhost\r\n\r\n')
                handler.do_GET = Mock(side_effect=lambda: handler.send(200, b'data'))
                handler.wfile.write.side_effect = responses
                handler.handle_one_request()
                handler.do_GET.assert_called_once_with()
                self.assertEqual(handler.wfile.write.call_count, len(responses))
                self.assertTrue(handler.close_connection)

    def test_backend_errors_and_other_io_errors_still_surface(self):
        handler = self.handler(b'GET / HTTP/1.1\r\nHost: localhost\r\n\r\n')
        handler.do_GET = Mock(side_effect=ConnectionResetError('upstream'))
        with self.assertRaisesRegex(ConnectionResetError, 'upstream'):
            handler.handle_one_request()
        handler.wfile.write.side_effect = OSError('unexpected write failure')
        with self.assertRaisesRegex(OSError, 'unexpected write failure'):
            handler.send(200, b'data')


class DesktopHTTPTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(test_directory()))
        self.controller = Mock(stop=Event(), last=None, analysis_last=None)
        self.controller.snapshot.return_value = {'busy': False}
        self.controller.local_io.side_effect = lambda _: nullcontext()
        self.server = web_app.make_server(controller=self.controller)
        self.worker = Thread(target=self.server.serve_forever, args=(.01,), daemon=True)
        self.worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.worker.join, 2)
        self.addCleanup(self.server.shutdown)

    def request(self, path, data=None, *, status=200, headers=None, token=True):
        fields = {'X-Archive-Token': self.server.auth} if token else {}
        if data is not None:
            fields['Content-Type'] = 'application/json; charset=utf-8'
        fields.update(headers or {})
        with closing(HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)) as conn:
            conn.request('GET' if data is None else 'POST', path, data, fields)
            response = conn.getresponse()
            content = response.read()
            self.assertEqual(response.status, status, content[:150])
            self.assertEqual(int(response.headers['Content-Length']), len(content))
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
            self.assertEqual(response.headers['Referrer-Policy'], 'no-referrer')
            self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
            return content, response.headers

    def test_partial_transfer_cannot_dispatch_even_if_the_prefix_is_valid_json(self):
        # Close only the sending half so the response remains observable.
        with closing(HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)) as conn:
            with patch.object(self.server.actions, 'dispatch') as dispatch:
                conn.request('POST', '/api/start', b'{}', {
                    'Content-Type': 'application/json', 'Content-Length': '12',
                    'X-Archive-Token': self.server.auth,
                })
                conn.sock.shutdown(socket.SHUT_WR)
                response = conn.getresponse()
                self.assertEqual(response.status, 400)
                self.assertIn('未接收完整', json.loads(response.read())['error'])
                dispatch.assert_not_called()
        self.request('/api/state')

    def test_private_files_require_an_exact_session_cookie_and_stay_in_scope(self):
        page, headers = self.request('/', token=False)
        self.assertIn(self.server.auth.encode(), page)
        self.assertNotIn('unsafe-inline', headers['Content-Security-Policy'])
        cookie = headers['Set-Cookie'].split(';')[0]
        self.assertIn('HttpOnly', headers['Set-Cookie'])
        self.assertIn('SameSite=Strict', headers['Set-Cookie'])
        self.controller.last = self.root / 'archive'
        self.controller.analysis_last = self.root / 'report'
        self.controller.last.mkdir()
        self.controller.analysis_last.mkdir()
        (self.controller.last / '合成 图片.png').write_bytes(b'\x89PNG\x00\xff')
        (self.controller.analysis_last / 'report.html').write_bytes(b'<p>local</p>')
        self.controller.history.read_html.return_value = b'<p>history</p>'
        routes = {
            '/archive/' + quote('合成 图片.png'): (b'\x89PNG\x00\xff', 'image/png'),
            '/analysis/report.html': (b'<p>local</p>', 'text/html'),
            '/history/bookmark-1/report.html': (b'<p>history</p>', 'text/html'),
        }
        session = {'Cookie': 'theme=light; ' + cookie}
        for path, (expected, mime) in routes.items():
            with self.subTest(path=path):
                for wrong in ('', 'other_' + cookie, cookie + 'wrong'):
                    self.request(path, status=403, headers={'Cookie': wrong})
                data, fields = self.request(path, headers=session, token=False)
                self.assertEqual(data, expected)
                self.assertEqual(fields.get_content_type(), mime)
                self.assertIn("'unsafe-inline'", fields['Content-Security-Policy'])
                self.assertIn("frame-ancestors 'none'", fields['Content-Security-Policy'])
        self.request('/archive/%2e%2e%2freport/report.html', status=404, headers=session)
        self.request('/history/bookmark-1/report-data.json', status=404, headers=session)
        self.controller.history.read_html.assert_called_once_with('bookmark-1')

    def test_host_origin_and_token_are_checked_before_dispatch(self):
        self.request('/api/state', status=403, headers={'Host': 'unrelated.invalid'})
        self.request('/api/state', token=False, status=404)
        self.controller.snapshot.assert_not_called()
        with patch('web_actions.dispatch', return_value={'ok': True}) as dispatch:
            for fields in ({'Host': 'unrelated.invalid'}, {'Origin': 'https://unrelated.invalid'},
                           {'X-Archive-Token': 'wrong'}, {'X-Archive-Token': 'é'}):
                self.request('/api/test', b'{}', headers=fields, status=403)
            dispatch.assert_not_called()
            host = f'localhost:{self.server.server_port}'
            self.request('/api/test?view=1', b'{"id": 5}', headers={'Host': host, 'Origin': 'http://' + host})
            dispatch.assert_called_once_with(self.controller, '/api/test', {'id': 5})

    def test_json_shape_and_per_route_limits_apply_before_the_action(self):
        with patch('web_actions.dispatch', return_value={'ok': True}) as dispatch:
            for data in (b'', b'{', b'[]', b'null', b'"text"'):
                self.request('/api/test', data, status=400)
            self.request('/api/test', b'{}', headers={'Content-Type': 'text/plain'}, status=400)
            dispatch.assert_not_called()
            for route, limit in (('test', 65536), ('screenshots/upload', 12 * 1024 * 1024),
                                 ('screenshots/export', 2 * 1024 * 1024)):
                with self.subTest(route=route):
                    path = '/api/' + route
                    dispatch.reset_mock()
                    self.request(path, b'', headers={'Content-Length': str(limit + 1)}, status=400)
                    dispatch.assert_not_called()
                    self.request(path, b'{}'.ljust(limit))
                    dispatch.assert_called_once_with(self.controller, path, {})
        self.request('/api/no-such-action', b'{}', status=404)

    def test_raw_upload_decodes_the_filename_and_streams_large_files(self):
        name = '合成 记录.txt'
        headers = {'Content-Type': 'application/octet-stream', 'X-File-Name': quote(name)}
        route = '/api/intake/upload'
        self.request(route, b'bad', headers=headers, token=False, status=403)
        self.request(route, b'{}', status=400)
        self.controller.intake.receive.assert_not_called()
        observed = []

        def receive(stream, length, filename):
            observed.append((stream.seekable(), length, filename, stream.read(length)))
            return {'name': filename}

        self.controller.intake.receive.side_effect = receive
        with patch('web_actions.dispatch') as dispatch:
            for size in (32, 65537):
                body = b'x' * size
                result, _ = self.request(route, body, headers=headers)
                self.assertEqual(json.loads(result), {'name': name})
                self.assertEqual(observed.pop(), (size <= 65536, size, name, body))
            dispatch.assert_not_called()

    def test_onboarding_failure_is_distinct_from_a_bad_input(self):
        with patch('web_app.finish_onboarding', side_effect=OSError('private-path')) as finish:
            self.request('/api/onboarding/finish', b'{"extra":true}', status=400)
            finish.assert_not_called()
            result, _ = self.request('/api/onboarding/finish', b'{}', status=500)
            self.assertNotIn(b'private-path', result)
            finish.assert_called_once_with()

    def test_shutdown_waits_for_busy_work_then_releases_session_resources(self):
        busy = Event()
        idle = Event()

        def snapshot():
            busy.set()
            return {'busy': not idle.is_set()}

        self.controller.snapshot.side_effect = snapshot
        try:
            response, _ = self.request('/api/shutdown', b'{}')
            self.assertTrue(json.loads(response)['ok'])
            self.assertTrue(self.controller.stop.is_set())
            self.assertTrue(busy.wait(2))
            self.assertTrue(self.worker.is_alive())
        finally:
            idle.set()
        self.worker.join(2)
        self.assertFalse(self.worker.is_alive())
        self.doCleanups()
        self.controller.intake.close.assert_called_once_with()
        self.controller.screenshots.close.assert_called_once_with()
        self.controller.workspace.clients.clear.assert_called_once_with()
        self.controller.workspace.folders.clear.assert_called_once_with(reviews=True)
