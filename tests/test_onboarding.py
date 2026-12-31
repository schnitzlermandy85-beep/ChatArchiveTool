"""The versioned tour preference follows the app's data directory, not its port."""
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

from test_core import test_directory
import web_app


@contextmanager
def running_server():
    with web_app.make_server() as server:
        worker = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join(2)


class OnboardingTests(unittest.TestCase):
    def request(self, server, body=None, expected=200, authenticated=True):
        conn = HTTPConnection('127.0.0.1', server.server_port, timeout=5)
        headers = {'Content-Type': 'application/json'}
        if authenticated:
            headers['X-Archive-Token'] = server.auth
        try:
            if body is None:
                conn.request('GET', '/api/config', headers=headers)
            else:
                conn.request('POST', '/api/onboarding/finish', json.dumps(body), headers)
            response = conn.getresponse()
            data = json.load(response)
            self.assertEqual(response.status, expected, data)
            return data
        finally:
            conn.close()

    def test_finish_persists_only_version_across_ports(self):
        with test_directory() as folder, patch.dict(os.environ, {'CHATARCHIVE_DATA_DIR': folder}), \
                running_server() as first:
            marker = Path(folder) / web_app.ONBOARDING_FILE
            self.assertIs(self.request(first)['onboardingSeen'], False)
            self.request(first, {}, expected=403, authenticated=False)
            self.request(first, {'name': 'private', 'text': 'private'}, expected=400)
            self.assertFalse(marker.exists())
            self.assertEqual(self.request(first, {}), {'ok': True})
            self.assertEqual(json.loads(marker.read_bytes()), {'completedVersion': 1})
            with running_server() as second:
                self.assertNotEqual(first.server_port, second.server_port)
                self.assertIs(self.request(second)['onboardingSeen'], True)
                self.assertEqual(self.request(second, {}), {'ok': True})
                self.assertIs(self.request(first)['onboardingSeen'], True)

    def test_invalid_marker_and_failed_save_are_recoverable(self):
        with test_directory() as folder, patch.dict(os.environ, {'CHATARCHIVE_DATA_DIR': folder}), \
                running_server() as server:
            marker = Path(folder) / web_app.ONBOARDING_FILE
            marker.mkdir()
            self.assertIs(self.request(server)['onboardingSeen'], False)
            marker.rmdir()
            marker.write_bytes(b'\xff')
            self.assertIs(self.request(server)['onboardingSeen'], False)
            with patch('web_app.os.replace', side_effect=PermissionError('private-path')):
                failure = self.request(server, {}, expected=500)
            self.assertIn('未能保存引导状态', failure['error'])
            self.assertNotIn('private-path', failure['error'])
            self.assertEqual(marker.read_bytes(), b'\xff')
            self.assertFalse(list(marker.parent.glob('.onboarding-*')))
            self.assertIs(self.request(server)['onboardingSeen'], False)
            self.assertEqual(self.request(server, {}), {'ok': True})
            self.assertIs(self.request(server)['onboardingSeen'], True)
