"""Explicit offline jobs should neither build AI requests nor publish chat text."""
from collections import Counter
from datetime import datetime
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch

import web_app
from test_core import test_directory
from test_relationship_web import fixture


class LocalWorkflowTests(unittest.TestCase):
    def test_local_preview_is_a_handle_and_cannot_be_upgraded_to_ai(self):
        with test_directory() as root, patch('relationship._plan_batches') as batches, \
                patch('relationship._analysis_system') as prompt, patch('relationship._call_api') as send:
            controller = web_app.Controller()
            result = controller.prepare_analysis({'mode': 'local', 'archive': str(fixture(root)),
                                                  'customPrompt': 'PRIVATE_PROMPT'})
            batches.assert_not_called()
            prompt.assert_not_called()
            preview = result['preview']
            self.assertFalse(preview['canUseAI'])
            self.assertEqual(preview['coverage']['batchCount'], 0)
            self.assertEqual(preview['coverage']['sentMessageCount'], 0)
            for field in ('sample', 'systemPrompt', 'batches', 'payloadText', 'synthesis'):
                self.assertNotIn(field, preview)
            for private in ('PRIVATE_PROMPT', '谢谢你愿意听', '真实姓名甲', root):
                self.assertNotIn(private, json.dumps(result, ensure_ascii=False))
            config = {'endpoint': 'https://example.test/v1', 'model': 'mock', 'apiKey': 'fake-key'}
            with self.assertRaisesRegex(ValueError, '离线'):
                controller.start_analysis(dict(config, mode='ai', consent=True, previewId=result['previewId']))
            with self.assertRaisesRegex(ValueError, '离线'):
                web_app.analyze_prepared(controller.analysis_preview['prepared'], config)
            send.assert_not_called()

    def test_bundled_demo_writes_only_to_user_data_and_opens_its_report_directory(self):
        with test_directory() as root, patch('web_actions.open_folder') as opened:
            demo = Path(root) / 'bundle' / 'messages.jsonl'
            demo.parent.mkdir()
            demo.write_bytes(web_app.DEMO_SOURCE.read_bytes())
            user_data = Path(root) / 'user'
            with patch.object(web_app, 'DEMO_SOURCE', demo), \
                    patch.dict(os.environ, {'CHATARCHIVE_DATA_DIR': str(user_data)}), \
                    web_app.make_server() as server:
                thread = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
                thread.start()

                def api(route, payload=None, expected=200, authenticated=True):
                    conn = HTTPConnection('127.0.0.1', server.server_port, timeout=5)
                    headers = {'Content-Type': 'application/json'}
                    if authenticated:
                        headers['X-Archive-Token'] = server.auth
                    try:
                        body = None if payload is None else json.dumps(payload)
                        conn.request('GET' if body is None else 'POST', '/api/' + route, body, headers)
                        response = conn.getresponse()
                        data = json.load(response)
                        self.assertEqual(response.status, expected, data)
                        return data
                    finally:
                        conn.close()

                try:
                    route = 'analysis/open-folder'
                    api(route, {}, 400)
                    archive = api('config')['demoArchive']
                    self.assertEqual(Path(archive), demo)
                    preview = api('analysis/prepare', {'archive': archive, 'mode': 'local'})
                    api('analysis/start', {'previewId': preview['previewId'], 'mode': 'local'})
                    deadline = time.monotonic() + 10
                    while (state := api('state'))['busy'] and time.monotonic() < deadline:
                        time.sleep(.02)
                    self.assertEqual(state['status'], 'complete', state['stage'])
                    summary = state['analysisSummary']
                    self.assertTrue(summary['demo'])
                    self.assertEqual(api('history')['entries'], [])
                    report_dir = server.controller.analysis_last
                    self.assertTrue(report_dir.is_relative_to(user_data))
                    self.assertEqual(list(demo.parent.iterdir()), [demo])
                    api(route, {}, 403, authenticated=False)
                    opened.assert_not_called()
                    api(route, {'path': str(demo.parent)})
                    opened.assert_called_once_with(report_dir)
                finally:
                    server.shutdown()
                    thread.join(2)

            public = (report_dir / 'report-data.json').read_text(encoding='utf-8')
            html = (report_dir / 'report.html').read_text(encoding='utf-8')
            records = [json.loads(row) for row in demo.read_text(encoding='utf-8').splitlines()]
            for private in ('evidenceIds', records[0]['text'], records[0]['sender']['name'], str(demo)):
                self.assertNotIn(private, public + html)
            report = json.loads(public)
            self.assertIn('演示', report['summary'])
            self.assertEqual(report['sentiment']['counts'], summary['sentiment'])
            self.assertEqual(sum(summary['sentiment'].values()), report['stats']['textMessageCount'])
            times = (datetime.fromisoformat(row['time']) for row in records)
            bins = Counter((stamp.weekday(), stamp.hour) for stamp in times)
            self.assertEqual(report['stats']['weekdayHourCounts'],
                             [[bins[d, h] for h in range(24)] for d in range(7)])
