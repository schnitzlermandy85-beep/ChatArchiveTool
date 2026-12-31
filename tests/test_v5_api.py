"""Desktop HTTP workflows using isolated local data and synthetic conversations."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
from threading import Event
import unittest
from unittest.mock import patch

from test_core import test_directory
from test_onboarding import running_server
import test_v4_api as previous
from web_app import write_report


class SessionWorkflowTests(unittest.TestCase):
    post = previous.DesktopApiTests.post
    http = previous.DesktopApiTests.http
    state = previous.DesktopApiTests.state
    idle = previous.DesktopApiTests.idle
    completed = previous.DesktopApiTests.completed
    request_body = previous.DesktopApiTests.request_body
    history = previous.DesktopApiTests.history
    report = previous.DesktopApiTests.report
    assert_private = previous.DesktopApiTests.assert_private

    def setUp(self):
        self.root = Path(self.enterContext(test_directory()))
        self.sources = self.root / '会话文件夹'
        self.sources.mkdir()
        self.enterContext(patch.dict(os.environ, {
            'CHATARCHIVE_DATA_DIR': str(self.root / 'app-data'),
            'HOME': str(self.root), 'USERPROFILE': str(self.root),
        }))
        for function in ('relationship._plan_batches', 'relationship._call_api'):
            blocked = self.enterContext(patch(function, side_effect=AssertionError('Offline jobs only')))
            self.addCleanup(blocked.assert_not_called)
        self.servers = self.enterContext(ExitStack())
        self.restart()

    def restart(self):
        # Close the first controller and discard its staged uploads before opening another.
        self.servers.close()
        self.server = self.servers.enter_context(running_server())

    def pending(self):
        raw, _ = self.http('/api/pending', token=True)
        value = json.loads(raw)['pending']
        self.assert_private(str(value))
        return value

    def qq(self, *, identity=True):
        dataset = json.loads(previous.qq_data())
        if not identity:
            del dataset['chatInfo']['selfUid']
        source = self.sources / '工作交接.json'
        source.write_text(json.dumps(dataset, ensure_ascii=False), encoding='utf-8')
        body = self.request_body('QQ', source)
        body['reportFlow'].update(selfRole='manager', includeGroups=True)
        return body

    def pause(self):
        body = self.qq(identity=False)
        row, = self.post('sessions/folder', {'path': str(self.sources)})['sessions']
        source = self.post('sessions/resolve', {'id': row['id']})
        self.assertEqual((source['path'], source['kind'], source['platform']),
                         (body['source'], 'qq', 'QQ'))
        body['source'] = source['path']
        self.post('start', body)
        state = self.completed('identity')
        self.assertIsNone(self.pending())
        ticket = {'id': state['reportFlow']['id']}
        self.post('pending/save', dict(ticket, path=body['source']), 400)
        self.post('pending/save', {'id': 'expired'}, 400)
        self.assertIsNone(self.pending())
        saved = self.post('pending/save', ticket)['pending']
        self.assertEqual(saved, self.pending())
        self.assertEqual((saved['messageCount'], saved['selfRoleLabel']), (3, '上级'))
        self.assertNotEqual(saved['id'], ticket['id'])
        Path(body['source']).unlink()
        return state, {'id': saved['id']}

    def test_authentication_and_invalid_payloads(self):
        self.http('/api/pending', expected=(403, 404))
        self.post('sessions/clear', {}, 403, authenticated=False)
        for route in ('sessions/folder', 'sessions/resolve', 'pending/save',
                      'pending/restore', 'pending/clear', 'history/alias'):
            with self.subTest(route=route):
                self.post(route, {}, 403, authenticated=False)
                self.post(route, {}, 400)
        self.post('sessions/folder', {'path': str(self.sources / 'missing')}, 400)
        self.post('sessions/resolve', {'id': 'expired'}, 400)
        self.post('history/alias', {'id': 'expired', 'alias': '工作'}, 400)
        self.assertIsNone(self.pending())
        self.assertEqual(self.history(), [])

    def test_folder_listing_routes_only_the_selected_chat(self):
        source = self.qq()['source']
        text = self.sources / '微信选段.txt'
        text.write_bytes(previous.native_text(group=False))
        (self.sources / '非聊天记录.json').write_bytes(b'{"irrelevant":42}')
        result = self.post('sessions/folder', {'path': str(self.sources)})
        self.assertFalse(result['truncated'])
        self.assert_private(str(result))
        sessions = result['sessions']
        self.assertEqual(len(sessions), 2)
        self.assertEqual(len({s['id'] for s in sessions}), 2)
        self.assertFalse(self.state()['result'])
        self.assertEqual(self.history(), [])
        for row in sessions:
            self.assertTrue({'id', 'name', 'platform', 'kind', 'count', 'format', 'sourceKind'} <= row.keys())
            self.assertNotIn('path', row)
        qq, = [row for row in sessions if row['platform'] == 'QQ']
        wx, = [row for row in sessions if row['platform'] == 'WeChat']
        self.assertEqual((qq['name'], qq['sourceKind'], qq['kind'], qq['count']),
                         ('工作交接', 'qq', '私聊', 3))
        self.assertEqual((wx['name'], wx['sourceKind'], wx['kind'], wx['count']),
                         ('微信选段', 'wechat-native', '待确认', 3))
        self.post('sessions/resolve', {'id': qq['id'], 'path': source}, 400)
        choice = self.post('sessions/resolve', {'id': wx['id']})
        self.assertEqual((choice['kind'], choice['platform']), ('wechat-native', 'WeChat'))
        self.assertEqual(Path(choice['path']), text)
        preview = self.post('wechat/participants', {'source': choice['path']})
        body = self.request_body(choice['platform'], choice['path'])
        body['confirmedSelf'] = dict(privateChat=True, name='合成小乙', fingerprint=preview['fingerprint'])
        self.post('start', body)
        self.completed()
        self.assertEqual(self.report()['stats']['senderCounts'], {'P1': 1, 'P2': 2})
        self.restart()
        self.post('sessions/resolve', {'id': qq['id']}, 400)
        self.assertEqual(len(self.history()), 1)

    def test_rescan_and_file_changes_invalidate_selections(self):
        source = Path(self.qq()['source'])
        folder = {'path': str(self.sources)}
        old, = self.post('sessions/folder', folder)['sessions']
        fresh, = self.post('sessions/folder', folder)['sessions']
        self.post('sessions/resolve', {'id': old['id']}, 400)
        source.write_bytes(previous.qq_data(group=True))
        failure = self.post('sessions/resolve', {'id': fresh['id']}, 400)
        self.assert_private(str(failure))
        changed, = self.post('sessions/folder', folder)['sessions']
        self.assertEqual(changed['kind'], '群聊')
        selected = self.post('sessions/resolve', {'id': changed['id']})
        self.assertTrue(selected['groupChat'])
        self.assertEqual(Path(selected['path']), source)
        self.assertTrue(self.post('sessions/clear', {})['ok'])
        self.post('sessions/resolve', {'id': changed['id']}, 400)
        self.assertFalse(self.state()['result'])

    def test_restore_rechecks_identity_and_finishes_without_original_source(self):
        original, saved = self.pause()
        self.restart()
        self.assertEqual(self.pending()['id'], saved['id'])
        self.assertFalse(self.state()['result'])
        self.assertEqual(self.history(), [])
        self.post('pending/restore', saved, 403, authenticated=False)
        self.post('pending/restore', {'id': 'expired'}, 400)
        self.post('pending/restore', dict(saved, index=0), 400)
        self.assertFalse(self.state()['result'])
        self.assertTrue(self.post('pending/restore', saved)['ok'])
        restored = self.completed('identity')
        self.assertEqual(restored['analysisArchive'], original['analysisArchive'])
        flow = restored['reportFlow']
        self.assertNotEqual(flow['id'], original['reportFlow']['id'])
        self.assertEqual(flow['selfRole'], 'manager')
        self.assertEqual(flow['participants'], original['reportFlow']['participants'])
        self.assertNotIn('山雀交接单', str(restored))
        self.assertEqual(self.history(), [])
        self.post('report-flow/resume', {'id': original['reportFlow']['id'], 'index': 0}, 400)
        self.post('report-flow/resume', {'id': flow['id'], 'index': 2}, 400)
        self.assertEqual(self.pending()['id'], saved['id'])
        selected = next(p['index'] for p in flow['participants'] if p['name'] == '合成小乙')
        self.post('report-flow/resume', {'id': flow['id'], 'index': selected})
        state = self.completed()
        self.assertIsNone(self.pending())
        self.assertTrue(state['evidenceAvailable'])
        data = self.report()
        self.assertEqual(data['stats']['senderCounts'], {'P1': 1, 'P2': 2})
        self.assertEqual((data['selfRoleLabel'], data['otherRoleLabel']), ('上级', '下属'))
        self.post('pending/save', {'id': flow['id']}, 400)
        self.post('pending/restore', saved, 400)
        self.assertEqual(len(self.history()), 1)

    def test_finishing_a_different_chat_preserves_the_saved_task(self):
        first, saved = self.pause()
        second = self.qq(identity=False)
        # Same displayed participants, different source and roles.
        second['source'] = str(Path(second['source']).rename(self.sources / '学习记录.json'))
        second['reportFlow'].update(relationship='mentor', selfRole='student')
        self.post('start', second)
        waiting = self.completed('identity')
        self.assertNotEqual(first['analysisArchive'], waiting['analysisArchive'])
        self.post('pending/save', {'id': first['reportFlow']['id']}, 400)
        writing, release = Event(), Event()

        def pause_writer(*args, **kwargs):
            writing.set()
            if not release.wait(8):
                raise TimeoutError('report writer was not released')
            return write_report(*args, **kwargs)

        with patch('web_app.write_report', side_effect=pause_writer):
            try:
                self.post('report-flow/resume', {'id': waiting['reportFlow']['id'], 'index': 0})
                self.assertTrue(writing.wait(5), self.state()['stage'])
                self.post('pending/restore', saved, 400)
                self.post('pending/clear', saved, 400)
                self.post('sessions/folder', {'path': str(self.sources)}, 400)
            finally:
                release.set()
            done = self.completed()
        self.assertEqual(done['analysisSummary']['selfRoleLabel'], '学生')
        self.assertTrue(done['evidenceAvailable'])
        self.assertEqual(self.pending()['id'], saved['id'])
        self.post('pending/restore', saved)
        restored = self.completed('identity')
        self.assertEqual(restored['analysisArchive'], first['analysisArchive'])
        self.assertEqual(restored['reportFlow']['selfRole'], 'manager')
        self.assertFalse(restored['evidenceAvailable'])
        self.post('analysis/evidence', {'id': done['evidenceId']}, 400)
        self.assertEqual(len(self.history()), 1)

    def test_changed_archive_cannot_be_restored_and_clear_keeps_files(self):
        state, saved = self.pause()
        folder = Path(state['analysisArchive'])
        self.restart()
        messages = folder / 'messages.jsonl'
        messages.write_bytes(messages.read_bytes() + b'\n')
        failure = self.post('pending/restore', saved, 400)
        self.assert_private(str(failure))
        self.assertFalse(self.state()['result'])
        self.assertEqual(self.history(), [])
        self.post('pending/clear', saved, 403, authenticated=False)
        self.post('pending/clear', {'id': None}, 400)
        self.post('pending/clear', {'id': 'expired'}, 400)
        self.assertEqual(self.pending()['id'], saved['id'])
        self.assertIsNone(self.post('pending/clear', saved)['pending'])
        self.restart()
        self.assertIsNone(self.pending())
        self.assertTrue(messages.is_file() and (folder / 'index.html').is_file())

    def test_alias_is_local_persistent_and_never_rewrites_the_report(self):
        self.post('start', self.qq())
        self.completed()
        original, = self.history()
        folder = self.server.controller.analysis_last
        files = [folder / name for name in ('report.html', 'report-data.json')]
        before = [path.read_bytes() for path in files]
        ticket = {'id': original['id'], 'alias': '秋季复盘'}
        self.post('history/alias', ticket, 403, authenticated=False)
        for alias in (None, '一行\n另一行', '长' * 41):
            with self.subTest(alias=alias):
                self.post('history/alias', dict(ticket, alias=alias), 400)
        self.assertEqual(self.history(), [original])
        renamed, = self.post('history/alias', ticket)['entries']
        self.assertEqual(renamed, dict(original, alias=ticket['alias']))
        self.assert_private(str(renamed))
        self.restart()
        self.assertEqual(self.history(), [renamed])
        self.assertTrue(all(path.read_bytes() == old for path, old in zip(files, before)))
        self.assertEqual(self.post('history/alias', dict(ticket, alias=''))['entries'], [original])
        self.assertEqual(self.history(), [original])
