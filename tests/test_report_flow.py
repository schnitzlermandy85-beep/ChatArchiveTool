"""Exercise the optional export-to-report workflow over the authenticated local API."""
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch

from test_core import test_directory
import test_export_flow
from test_onboarding import running_server
from test_qq_messages import records
import web_app


class ReportFlowTests(unittest.TestCase):
    post = test_export_flow.ExportFlowTests.post

    def setUp(self):
        self.root = Path(self.enterContext(test_directory()))
        self.enterContext(patch.dict(os.environ, {'CHATARCHIVE_DATA_DIR': str(self.root)}))
        self.server = self.enterContext(running_server())
        for function in ('relationship._plan_batches', 'relationship._call_api'):
            blocked = self.enterContext(patch(function, side_effect=AssertionError('Offline jobs only')))
            self.addCleanup(blocked.assert_not_called)

    def state(self):
        conn = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            conn.request('GET', '/api/state', headers={'X-Archive-Token': self.server.auth})
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            return json.load(response)
        finally:
            conn.close()

    def done(self, phase):
        deadline = time.monotonic() + 8
        while (state := self.state())['busy'] and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertFalse(state['busy'], state['stage'])
        self.assertTrue(state['result'], state['stage'])
        archive = Path(state['analysisArchive'])
        for filename in ('index.html', 'messages.jsonl', 'manifest.json'):
            self.assertTrue((archive / filename).is_file(), filename)
        flow = state.get('reportFlow') or {}
        self.assertEqual(flow.get('phase'), phase, state['stage'])
        if phase is not None:
            self.assertTrue(flow['id'])
            self.assertEqual(flow['relationship'], 'colleague')
            self.assertTrue(flow['relationshipLabel'])
        if phase != 'complete':
            self.assertFalse(state['analysisResult'])
            self.assertIsNone(state['analysisSummary'])
            self.assertFalse(state['analysisReportUrl'])
        return state

    def request_body(self, platform, source):
        return dict(platform=platform, source=str(source), mode='import', transcribe=False,
                    output=str(self.root / 'exports'), reportFlow=dict(mode='local', relationship='colleague'))

    def qq(self, **info):
        source = self.root / 'synthetic.json'
        source.write_text(json.dumps({'messages': records(), 'chatInfo': info or {'type': 'private'}}),
                          encoding='utf-8')
        return self.request_body('QQ', source)

    def assert_report(self, state):
        self.assertTrue(state['analysisResult'])
        self.assertEqual(state['analysisReportUrl'], '/analysis/report.html')
        summary = state['analysisSummary']
        self.assertEqual(summary['mode'], 'local')
        self.assertEqual(summary['relationshipLabel'], state['reportFlow']['relationshipLabel'])
        self.assertEqual(summary['messageCount'], 3)
        directory = self.server.controller.analysis_last
        self.assertTrue(directory.is_relative_to(Path(state['analysisArchive'])))
        self.assertTrue((directory / 'report.html').is_file())
        public = json.loads((directory / 'report-data.json').read_bytes())
        self.assertEqual(public['relationship'], 'colleague')
        self.assertEqual(public['aiStatus']['state'], 'not_requested')
        self.assertEqual(public['coverage']['sentMessageCount'], 0)
        self.assertEqual(public['sentiment']['counts'], summary['sentiment'])
        # Both fixtures deliberately choose the second sender as self.
        self.assertEqual(public['stats']['senderCounts'], {'P1': 1, 'P2': 2})
        return public

    def test_confirmed_wechat_stays_busy_until_the_local_report_is_written(self):
        source = self.root / 'synthetic.txt'
        source.write_text('·小甲\n2026年10月8日 08:30\n早上好\n\n·小乙\n2026年10月8日 09:00\n你好\n\n'
                          '·小甲\n2026年10月8日 09:02\n很开心', encoding='utf-8')
        body = self.request_body('WeChat', source)
        preview = self.post('wechat/participants', {'source': str(source)})
        body['confirmedSelf'] = dict(name='小乙', privateChat=True, fingerprint=preview['fingerprint'])
        entered, release = threading.Event(), threading.Event()
        write = web_app.write_report

        def paused_write(*args, **kwargs):
            entered.set()
            if not release.wait(8):
                raise TimeoutError('report writer was not released')
            return write(*args, **kwargs)

        with patch('web_app.write_report', side_effect=paused_write):
            try:
                self.post('start', body)
                self.assertTrue(entered.wait(5), self.state()['stage'])
                state = self.state()
                self.assertTrue(state['busy'])
                self.assertFalse(state['analysisResult'])
                self.post('start', body, 400)
            finally:
                release.set()
            state = self.done('complete')
        public = self.assert_report(state)
        self.assertEqual(public['quality']['identitySource'], 'user_confirmed_display_name')
        self.assertEqual(public['sentiment']['total'], 3)
        self.assertNotIn('早上好', str(state))

    def test_qq_identity_resumes_once_from_saved_archive(self):
        body = self.qq()
        with patch('web_app.bundle', wraps=web_app.bundle) as export:
            self.post('start', body)
            waiting = self.done('identity')
            flow = waiting['reportFlow']
            people = flow['participants']
            self.assertEqual({p['name']: p['count'] for p in people}, {'示例甲': 2, '示例乙': 1})
            self.assertEqual({p['index'] for p in people}, {0, 1})
            for person in people:
                self.assertEqual(set(person), {'index', 'name', 'count'})
            self.assertNotIn('你好', str(flow))
            choice = dict(id=flow['id'], index=next(p['index'] for p in people if p['name'] == '示例乙'))
            resume = 'report-flow/resume'
            self.post(resume, choice, 403, authenticated=False)
            self.post(resume, dict(choice, id='stale'), 400)
            for index in (-1, 2, True, '0', None):
                with self.subTest(index=index):
                    self.post(resume, dict(choice, index=index), 400)
            self.assertEqual(self.state()['reportFlow']['phase'], 'identity')
            # Resuming must not re-read the original or ask QQ to export again.
            Path(body['source']).unlink()
            self.post(resume, choice)
            state = self.done('complete')
            self.post(resume, choice, 400)
            export.assert_called_once()
        self.assertEqual(state['analysisArchive'], waiting['analysisArchive'])
        self.assertEqual(self.assert_report(state)['sentiment']['total'], 2)

    def test_legacy_export_without_report_flow_invalidates_pending_identity(self):
        body = self.qq()
        self.post('start', body)
        old = self.done('identity')['reportFlow']
        del body['reportFlow']
        self.post('start', body)
        self.done(None)
        self.post('report-flow/resume', {'id': old['id'], 'index': 0}, 400)
        self.assertIsNone(self.server.controller.analysis_last)

    def test_group_with_only_two_visible_senders_is_archive_only(self):
        self.post('start', self.qq(chatType=2, selfUid='a'))
        state = self.done('archive_only')
        self.assertFalse(state['summary']['analysisEligible'])
        self.assertFalse(state['reportFlow'].get('participants'))
        self.post('report-flow/resume', {'id': state['reportFlow']['id'], 'index': 0}, 400)

    def test_report_failure_preserves_browsable_archive_and_removes_stale_result(self):
        body = self.qq(type='private', selfUid='b')
        self.post('start', body)
        self.assert_report(self.done('complete'))
        previous = self.server.controller.analysis_last
        with patch('web_app.write_report', side_effect=OSError('disk full')) as write:
            self.post('start', body)
            state = self.done('failed')
            write.assert_called_once()
        self.assertTrue((previous / 'report.html').is_file())
        self.assertIsNone(self.server.controller.analysis_last)
        saved = self.post('archive/save-text', dict(archive=state['analysisArchive'], format='txt'))
        self.assertEqual(saved['count'], 3)

    def test_invalid_flow_rejected_before_export(self):
        body = self.qq()
        self.post('start', body, 403, authenticated=False)
        with patch('web_app.bundle') as export:
            for flow in (True, [], 'local', {}, {'mode': 'ai', 'relationship': 'friend'},
                         {'mode': 'local', 'relationship': 'unknown'}, {'mode': 'local', 'relationship': []},
                         dict(body['reportFlow'], apiKey='not-a-key')):
                with self.subTest(flow=flow):
                    self.post('start', dict(body, reportFlow=flow), 400)
            export.assert_not_called()
        self.assertFalse(self.state()['busy'])
        self.assertFalse(self.state()['result'])

    def test_identity_choice_does_not_apply_to_replaced_file(self):
        self.post('start', self.qq())
        state = self.done('identity')
        folder = Path(state['analysisArchive'])
        question = {'id': state['reportFlow']['id'], 'index': 1}
        self.post('report-flow/resume', question)
        self.done('complete')
        request = {'archive': str(folder), 'flowId': question['id']}
        self.assertEqual(self.post('analysis/inspect', request)['selectedIndex'], 1)
        with (folder / 'messages.jsonl').open('ab') as stream:
            stream.write(b'\n')
        self.post('analysis/inspect', request, 400)
        self.assertNotIn('selectedIndex', self.post('analysis/inspect', {'archive': str(folder)}))

    def test_cancellation_during_publication_leaves_only_archive(self):
        original = web_app.write_report
        def interrupted(*args):
            result = original(*args)
            self.server.controller.cancel()
            return result
        with patch('web_app.write_report', side_effect=interrupted):
            self.post('start', self.qq(selfUid='b'))
            state = self.done('stopped')
        self.assertFalse(list((Path(state['analysisArchive']) / 'relationship-reports').iterdir()))

    def test_stale_report_cleared_when_manual_analysis_fails(self):
        self.post('start', self.qq(selfUid='b'))
        state = self.done('complete')
        previous = self.server.controller.analysis_last
        preview = self.post('analysis/prepare', dict(archive=state['analysisArchive'],
                            mode='local', selfId='b', relationship='classmate'))
        with patch('web_app.write_report', side_effect=OSError('cannot write')):
            self.post('analysis/start', dict(previewId=preview['previewId'], mode='local'))
            self.assertEqual(self.done(None)['status'], 'error')
        self.assertTrue((previous / 'report.html').is_file())
        self.assertIsNone(self.server.controller.analysis_last)

    def test_screenshot_report_requires_review_and_complete_times(self):
        service = self.server.controller.screenshots
        generation = service.reset()['generation']
        image = self.root / 'page.png'
        image.write_bytes(b'placeholder for a reviewed text-only import')
        service.images['page'] = dict(original=image, extension='png', width=100, height=100)
        rows = [dict(image='page', sender=who, kind='text', text='已核对文字',
                     box=[.1, .2, .3, .1], time='2026-10-10T09:31:00+08:00')
                for who in ('other', 'self')]
        body = dict(generation=generation, order=['page'], rows=rows, output=str(self.root),
                    reportFlow=dict(mode='local', relationship='colleague'))
        self.post('screenshots/export', body, 400)
        self.post('screenshots/export', dict(body, reviewed=True))
        state = self.done('complete')
        self.assertEqual(state['reportFlow']['origin'], 'screenshots')
        self.assertEqual(state['analysisSummary']['messageCount'], 2)
        rows[0]['time'] = ''
        self.post('screenshots/export', dict(body, reviewed=True))
        self.done('archive_only')
