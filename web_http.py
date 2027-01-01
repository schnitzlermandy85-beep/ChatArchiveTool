"""Loopback HTTP transport for the desktop UI, archives and JSON actions."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import mimetypes
import re
import secrets
from socketserver import TCPServer
import subprocess
import threading
import time
from urllib.parse import unquote, urlsplit

from core import Cancelled, safe_child


JSON_LIMIT = 64 * 1024
JSON_LIMITS = {
    '/api/screenshots/upload': 12 * 1024 * 1024,
    '/api/screenshots/export': 2 * 1024 * 1024,
}
DESKTOP_CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; media-src 'self'; frame-ancestors 'none'"
)
ARCHIVE_CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self' 'unsafe-inline'; media-src 'self'; frame-ancestors 'none'"
)
HTML = 'text/html; charset=utf-8'
_DISCONNECTED = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


class LocalHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        # HTTPServer normally performs a reverse DNS lookup even for loopback.
        TCPServer.server_bind(self)
        self.server_name = 'localhost'
        self.server_port = self.socket.getsockname()[1]

    def request_shutdown(self):
        self.controller.stop.set()

        def close_when_idle():
            while self.controller.snapshot()['busy']:
                time.sleep(0.2)
            self.shutdown()

        threading.Thread(target=close_when_idle, daemon=True).start()

    def server_close(self):
        super().server_close()
        controller = getattr(self, 'controller', None)
        if controller is not None:
            controller.workspace.clients.clear()
            controller.workspace.folders.clear(reviews=True)
            controller.intake.close()
            controller.screenshots.close()


class DesktopHandler(BaseHTTPRequestHandler):
    def handle_one_request(self):
        # A browser may discard a speculative connection without sending a
        # request. Do not hide a connection error raised by application code.
        self._reading_headers = True
        try:
            super().handle_one_request()
        except _DISCONNECTED:
            if not self._reading_headers:
                raise
            self.close_connection = True

    def parse_request(self):
        parsed = super().parse_request()
        self._reading_headers = False
        return parsed

    def log_message(self, *args):
        # URLs can include private archive names.
        pass

    def send(
        self, code, data, content_type='application/json; charset=utf-8', *, cookie=False, archive=False
    ):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', ARCHIVE_CSP if archive else DESKTOP_CSP)
        if cookie:
            self.send_header(
                'Set-Cookie', f'archive_session={self.server.auth}; HttpOnly; SameSite=Strict; Path=/'
            )
        try:
            self.end_headers()
            self.wfile.write(data)
        except _DISCONNECTED:
            # Closing a view while a report is loading is normal. Never
            # attempt a second response or repeat a completed operation.
            self.close_connection = True

    def allowed_host(self):
        port = self.server.server_port
        return self.headers.get('Host') in (f'127.0.0.1:{port}', f'localhost:{port}')

    def authenticated(self):
        token = self.headers.get('X-Archive-Token', '')
        return token.isascii() and secrets.compare_digest(token, self.server.auth)

    def has_session(self):
        expected = 'archive_session=' + self.server.auth
        return any(part.strip() == expected for part in self.headers.get('Cookie', '').split(';'))

    def do_GET(self):
        if not self.allowed_host():
            return self.send(403, {'error': '非法访问地址'})
        path = urlsplit(self.path).path
        if path == '/':
            page = (self.server.web_dir / 'index.html').read_text(encoding='utf-8')
            data = page.replace('__ARCHIVE_TOKEN__', self.server.auth).encode('utf-8')
            return self.send(200, data, HTML, cookie=True)
        if path.startswith('/') and path[1:] in self.server.assets:
            data = (self.server.web_dir / path[1:]).read_bytes()
            mime = 'text/css' if path.endswith('.css') else 'text/javascript'
            return self.send(200, data, mime + '; charset=utf-8')
        if path.startswith('/history/'):
            return self.serve_history(path)
        if path.startswith(('/archive/', '/analysis/')):
            return self.serve_archive(path)
        if path.startswith('/api/') and self.authenticated():
            return self.serve_api(path)
        self.send(404, {'error': '未找到请求'})

    def serve_api(self, path):
        controller = self.server.controller
        if path == '/api/state':
            return self.send(200, controller.snapshot())
        if path == '/api/config':
            return self.send(200, self.server.config(controller))
        if path == '/api/diagnostics':
            return self.send(200, self.server.diagnostics())
        if path == '/api/pending':
            return self.send(200, {'pending': controller.workspace.pending.info()})
        if path == '/api/history':
            try:
                entries = controller.history.entries()
            except (ValueError, OSError):
                return self.send(400, {'error': '无法读取本机历史，请检查应用数据目录。'})
            return self.send(200, {'entries': entries})
        self.send(404, {'error': '未找到请求'})

    def serve_history(self, path):
        if not self.has_session():
            return self.send(403, {'error': '报告不可用'})
        match = re.fullmatch(r'/history/([a-zA-Z0-9_-]{1,100})/report[.]html', path)
        try:
            if not match:
                raise ValueError('无效报告')
            data = self.server.controller.history.read_html(match[1])
        except (ValueError, OSError):
            return self.send(404, {'error': '这份报告已移除、移动或发生变化。'})
        self.send(200, data, HTML, archive=True)

    def serve_archive(self, path):
        controller = self.server.controller
        root = controller.analysis_last if path.startswith('/analysis/') else controller.last
        if root is None or not self.has_session():
            return self.send(403, {'error': '档案或报告不可用'})
        try:
            file = safe_child(root, unquote(path.split('/', 2)[2]))
            if not file.is_file():
                raise ValueError('文件不存在')
            data = file.read_bytes()
        except (ValueError, OSError):
            return self.send(404, {'error': '文件不存在'})
        self.send(200, data, mimetypes.guess_type(file.name)[0] or 'application/octet-stream', archive=True)

    def reject_post(self):
        # On Windows, closing with unread bytes can hide a 403 behind a socket reset.
        # Reply immediately, then discard only a small, bounded body without parsing it.
        self.send(403, {'error': '请求验证失败'})
        try:
            length = int(self.headers.get('Content-Length', 0))
            if 0 < length <= JSON_LIMIT:
                self.connection.settimeout(0.25)
                self.rfile.read(length)
        except (ValueError, OSError):
            pass

    def receive_upload(self, length, media_type):
        # Drain small drops before filename/content checks for the same reason.
        # Larger requests stay on the socket for FileIntake's bounded streaming reads.
        self.connection.settimeout(45)
        stream = io.BytesIO(self.rfile.read(length)) if 0 < length <= JSON_LIMIT else self.rfile
        if media_type != 'application/octet-stream':
            raise ValueError('拖入的文件格式不正确')
        name = unquote(self.headers.get('X-File-Name', ''), errors='strict')
        controller = self.server.controller
        with controller.local_io('intake'):
            return controller.intake.receive(stream, length, name)

    def read_json(self, path, length, media_type):
        if not 0 < length <= JSON_LIMITS.get(path, JSON_LIMIT) or media_type != 'application/json':
            raise ValueError('请求格式不正确')
        data = self.rfile.read(length)
        if len(data) != length:
            raise ValueError('请求未接收完整，操作未执行。')
        payload = json.loads(data)
        if not isinstance(payload, dict):
            raise ValueError('请求格式不正确')
        return payload

    def do_POST(self):
        origin = self.headers.get('Origin')
        expected = 'http://' + self.headers.get('Host', '')
        if not self.allowed_host() or not self.authenticated() or (origin and origin != expected):
            return self.reject_post()
        try:
            length = int(self.headers.get('Content-Length', 0))
            media_type = self.headers.get('Content-Type', '').split(';')[0]
            path = urlsplit(self.path).path
            if path == '/api/intake/upload':
                return self.send(200, self.receive_upload(length, media_type))
            payload = self.read_json(path, length, media_type)
            if path == '/api/shutdown':
                self.server.request_shutdown()
                return self.send(200, {'ok': True})
            if path == '/api/onboarding/finish':
                if payload:
                    raise ValueError('完成引导只需提交空对象')
                try:
                    self.server.finish_onboarding()
                except OSError:
                    return self.send(
                        500, {'error': '未能保存引导状态，请检查应用数据目录的写入权限和可用空间。'}
                    )
                return self.send(200, {'ok': True})
            result = self.server.actions.dispatch(self.server.controller, path, payload)
        except self.server.actions.UnknownRoute:
            return self.send(404, {'error': '未找到请求'})
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError, Cancelled) as error:
            body = {'error': str(error)}
            if getattr(error, 'code', None) in ('session_expired', 'output_unavailable'):
                body['code'] = error.code
            return self.send(400, body)
        self.send(200, result)


def make_server(controller, port, *, web_dir, assets, config, diagnostics, finish_onboarding):
    import web_actions

    server = LocalHTTPServer(('127.0.0.1', port), DesktopHandler)
    server.controller = controller
    server.auth = secrets.token_urlsafe(32)
    server.web_dir = web_dir
    server.assets = assets
    server.config = config
    server.diagnostics = diagnostics
    server.finish_onboarding = finish_onboarding
    server.actions = web_actions
    return server
