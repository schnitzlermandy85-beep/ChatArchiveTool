"""End-to-end invariants for folder selections and publishing archives."""
from pathlib import Path
from threading import Event
import json
import tempfile
import unittest
from unittest.mock import patch

import test_export_flow
import test_report_flow
from test_v4_api import qq_data, native_text
from archive_delivery import publish_archive
from core import Cancelled
import web_app


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.stop = Event()
        self.preferred = self.root / 'chat-existing'
        self.preferred.mkdir()
        self.original = self.preferred / 'keep.txt'
        self.original.write_bytes(b'previous')

    def test_interruption_or_source_change_never_overwrites_an_existing_directory(self):
        def interrupted(folder):
            (folder / 'partial.txt').write_text('test', encoding='utf-8')
            self.stop.set()
            return {}

        with self.assertRaises(Cancelled):
            publish_archive(self.preferred, interrupted, stop=self.stop)
        self.stop.clear()
        with self.assertRaisesRegex(ValueError, 'changed'):
            publish_archive(self.preferred, lambda _: {}, stop=self.stop,
                            review=unittest.mock.Mock(side_effect=[None, ValueError('changed')]))
        with self.assertRaises(OSError):
            publish_archive(self.preferred, unittest.mock.Mock(side_effect=OSError()), stop=self.stop)
        self.assertEqual(list(self.root.iterdir()), [self.preferred])
        self.assertEqual(self.original.read_bytes(), b'previous')

    def test_first_publish_keeps_the_preferred_name_and_never_merges_a_conflict(self):
        def write(folder):
            (folder / 'index.html').write_bytes(b'new')
            return {'count': 1}
        first, _ = publish_archive(self.root / 'unused', write, stop=self.stop)
        self.assertEqual(first, self.root / 'unused')
        other, summary = publish_archive(self.preferred, write, stop=self.stop, previous=self.preferred)
        self.assertNotEqual(other, self.preferred)
        self.assertEqual(summary, {'count': 1})
        self.assertEqual([p.name for p in other.iterdir()], ['index.html'])
        self.assertEqual(self.original.read_bytes(), b'previous')


class ReviewedExportTests(unittest.TestCase):
    setUp = test_report_flow.ReportFlowTests.setUp
    post = test_export_flow.ExportFlowTests.post
    done = test_export_flow.ExportFlowTests.done
    request_body = test_report_flow.ReportFlowTests.request_body

    def choose(self, folder):
        row, = self.post('sessions/folder', {'path': str(folder)})['sessions']
        source = self.post('sessions/resolve', {'id': row['id']})
        self.post('sessions/clear', {'folder': True})
        return source

    def select(self, name='input.json', content=None):
        source = self.root / 'picker' / name
        source.parent.mkdir(exist_ok=True)
        source.write_bytes(content or qq_data())
        info = self.choose(source.parent)
        self.assertEqual(info['path'], str(source.resolve()))
        reviewed = {'sourceReview': info['sourceReview']}
        self.post('intake/inspect', {'path': info['path'], **reviewed})
        return source, dict(self.request_body(info['platform'], info['path']), **reviewed)

    def test_replacing_folder_source_after_preview_rejects_import(self):
        source, body = self.select()
        source.write_bytes(qq_data(group=True))
        self.assertIn('重新扫描', self.post('start', body, 400)['error'])
        self.assertFalse(Path(body['output']).exists())
        self.assertNotIn(body['sourceReview'], str(self.server.controller.snapshot()))

    def test_replacing_source_during_bundle_discards_the_unpublished_copy(self):
        source, body = self.select()
        original = web_app.bundle

        def replace(*args, **kwargs):
            result = original(*args, **kwargs)
            source.write_bytes(qq_data(group=True))
            return result

        with patch.object(web_app, 'bundle', side_effect=replace):
            self.post('start', body)
            state = self.done('error')
        self.assertIn('重新扫描', state['stage'])
        self.assertFalse(state['result'])
        self.assertEqual(list(Path(body['output']).iterdir()), [])

    def test_archive_review_stays_bound_through_manual_analysis(self):
        _, body = self.select()
        self.post('start', body)
        self.done()
        info = self.choose(Path(body['output']))
        request = {'archive': info['path'], 'sourceReview': info['sourceReview']}
        self.post('analysis/inspect', request)
        preview = self.post('analysis/prepare', dict(request, mode='local', relationship='friend'))
        self.assertNotIn(request['sourceReview'], str(preview))
        archive = Path(info['path'])
        existing = list(archive.glob('relationship-reports/*/report.html'))
        self.assertEqual(len(existing), 1)
        (archive / 'messages.jsonl').write_bytes(b'{}\n')
        self.post('analysis/prepare', dict(request, mode='local', relationship='friend'), 400)
        self.post('analysis/start', dict(mode='local', previewId=preview['previewId']))
        self.assertIn('重新扫描', self.done('error')['stage'])
        self.assertEqual(list(archive.glob('relationship-reports/*/report.html')), existing)

    def test_wechat_review_refuses_changed_input_before_displaying_nicknames(self):
        source, body = self.select('record.txt', native_text(group=False))
        request = {key: body[key] for key in ('source', 'sourceReview')}
        self.assertTrue(self.post('wechat/participants', request)['canConfirm'])
        source.write_bytes(native_text(group=True) + b'\n')
        self.assertIn('重新扫描', self.post('wechat/participants', request, 400)['error'])

    def test_analysis_must_start_in_time_but_may_finish_after_the_selection_expires(self):
        _, body = self.select()
        self.post('start', body)
        self.done()
        original = web_app.analyze_prepared
        with patch('local_sessions.monotonic', return_value=10) as now:
            choice = self.choose(Path(body['output']))
            request = dict(archive=choice['path'], sourceReview=choice['sourceReview'],
                           mode='local', relationship='friend')
            preview = self.post('analysis/prepare', request)
            now.return_value += 601
            with patch.object(web_app, 'analyze_prepared') as analyze:
                self.post('analysis/start', dict(mode='local', previewId=preview['previewId']))
                self.assertIn('重新扫描', self.done('error')['stage'])
                analyze.assert_not_called()

            choice = self.choose(Path(body['output']))
            request['sourceReview'] = choice['sourceReview']
            preview = self.post('analysis/prepare', request)

            def slow_job(*args, **kwargs):
                now.return_value += 1200
                return original(*args, **kwargs)

            with patch.object(web_app, 'analyze_prepared', side_effect=slow_job):
                self.post('analysis/start', dict(mode='local', previewId=preview['previewId']))
                self.assertTrue(self.done()['analysisResult'])
            self.assertIn('重新扫描', self.post('analysis/prepare', request, 400)['error'])

    def test_short_reexport_preserves_old_report_without_copying_older_chunks(self):
        data = json.loads(qq_data())
        messages = data['messages']
        data['messages'] = [dict(messages[i % 2], id=str(i)) for i in range(1001)]
        source, body = self.select(content=json.dumps(data).encode('utf-8'))
        self.post('start', body)
        old = Path(self.done()['analysisArchive'])
        original = (old / 'messages.jsonl').read_bytes()
        old_html, = old.glob('relationship-reports/*/report.html')
        chunk = 'data/messages-00001.js'
        self.assertTrue((old / chunk).is_file())
        source.write_bytes(qq_data())
        info = self.choose(source.parent)
        self.post('start', dict(body, sourceReview=info['sourceReview']))
        state = self.done()
        latest = Path(state['analysisArchive'])
        self.assertNotEqual(latest, old)
        self.assertEqual(state['messageCount'], 3)
        self.assertFalse((latest / chunk).exists())
        self.assertEqual(len(list(latest.glob('relationship-reports/*/report.html'))), 1)
        self.assertTrue(old_html.is_file())
        self.assertEqual((old / 'messages.jsonl').read_bytes(), original)
        self.assertTrue((old / chunk).is_file())
        self.assertNotIn('.chat-draft-', str(state))
