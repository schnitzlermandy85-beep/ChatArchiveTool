"""Only a verified report for the last exported Mac selection can be reopened."""
from pathlib import Path
import unittest
from unittest.mock import patch

import test_client_sessions as clients


class RepeatWindowTests(unittest.TestCase):
    # Borrow the offline fixture and HTTP helpers without inheriting its tests.
    setUp = clients.ClientSessionTests.setUp
    restart = clients.ClientSessionTests.restart
    post = clients.ClientSessionTests.post
    http = clients.ClientSessionTests.http
    state = clients.ClientSessionTests.state
    idle = clients.ClientSessionTests.idle
    completed = clients.ClientSessionTests.completed
    history = clients.ClientSessionTests.history
    assert_private = clients.ClientSessionTests.assert_private
    listed = clients.ClientSessionTests.listed
    read = clients.ClientSessionTests.read
    export_body = clients.ClientSessionTests.export_body

    def publish(self, platform='WeChat'):
        preview = self.read(self.listed(platform))
        self.assertNotIn('matchingReport', preview)
        identity = {'groupChat': True} if preview['group'] else {'selfIndex': 1}
        self.post('sessions/export', self.export_body(preview, **identity))
        self.original = self.completed()
        self.report_path = self.server.controller.analysis_last / 'report.html'
        entry, = self.history()
        self.assertTrue(entry['available'])
        self.assert_private(str(entry))
        self.bookmark = {key: entry[key] for key in ('id', 'label')}
        self.assertEqual(self.original['analysisHistoryId'], entry['id'])
        self.url = '/history/' + entry['id'] + '/report.html'
        self.cookie = self.http('/')[1]['Set-Cookie'].split(';')[0]

    def reopen(self, *, platform='WeChat', native_id=None, title=None, group=False, rows=None, skipped=1):
        # Each listing issues a fresh browser handle. The native identifier
        # stays behind the helper boundary and cannot be sent by the page.
        native_id = native_id or self.native_id
        title = title or self.title
        self.helper.return_value = dict(ok=True, sessions=[dict(id=native_id, name=title, isGroup=group)])
        item, = self.post('sessions/list', {'platform': platform})['sessions']
        self.assertNotEqual(item['id'], native_id)
        self.helper.return_value = dict(ok=True, name=title, scope='visible',
                                        skipped=skipped, messages=self.rows if rows is None else rows)
        preview = self.post('sessions/read', {'platform': platform, 'id': item['id']})
        self.helper.assert_called_with('read', platform, native_id)
        self.assertNotIn(native_id, str(preview))
        self.assertNotIn('山雀交接单', str(preview))
        return preview

    def test_qq_match_opens_original_html_only_on_request_and_never_reexports(self):
        self.publish('QQ')
        html = self.report_path.read_bytes()
        self.post('history/alias', {'id': self.bookmark['id'], 'alias': '本机私有别名'})
        history = self.history()
        preview = self.reopen(platform='QQ', group=True)
        self.assertEqual(preview['matchingReport'], self.bookmark)
        self.assertNotIn('本机私有别名', str(preview))
        self.assert_private(str(preview))
        self.http(self.url, token=True, expected=(403,))
        self.assertTrue(self.http(self.url, cookie=self.cookie)[0] == html)
        # Reading the report neither consumes the ticket nor starts an export.
        self.post('sessions/discard', {'ticket': preview['ticket']})
        current = self.state()
        self.assertFalse(current['busy'])
        for key in ('reportFlow', 'analysisArchive', 'analysisSummary'):
            self.assertEqual(current[key], self.original[key])
        self.assertEqual(self.history(), history)
        self.assertEqual(list(self.output.iterdir()), [Path(self.original['analysisArchive'])])

    def test_wechat_matches_normalized_instants_and_only_verified_rows(self):
        self.publish()
        # Same instants, different offsets and AX order. The unparseable row
        # should only contribute to the skipped count, never to the signature.
        rows = [self.rows[2], dict(self.rows[0], time='2026-10-08T00:30:00+00:00'),
                self.rows[1], dict(self.rows[3], text='不同的缺时间条目')]
        preview = self.reopen(rows=rows)
        self.assertEqual(preview['matchingReport'], self.bookmark)
        self.assertNotIn('不同的缺时间条目', str(preview))

    def test_equal_counts_and_endpoints_do_not_hide_changed_message_fields(self):
        self.publish()
        original = self.reopen()
        self.assertEqual(original['matchingReport'], self.bookmark)
        for field, value in [('text', '谢谢，已经收好！'), ('sender', self.rows[0]['sender']),
                             ('time', '2026-10-08T08:31:00+08:00'), ('isSelf', False),
                             ('isSelf', None), ('timePrecision', 'second')]:
            with self.subTest(field=field, value=value):
                rows = [dict(row) for row in self.rows]
                rows[1][field] = value
                if field == 'sender':
                    # Preserve the same two participants as well as the range.
                    rows[2]['sender'] = self.rows[1]['sender']
                preview = self.reopen(rows=rows)
                for key in ('count', 'memberCount', 'coverage', 'skipped'):
                    self.assertEqual(preview[key], original[key])
                self.assertNotIn('matchingReport', preview)
        self.assertEqual(self.reopen()['matchingReport'], self.bookmark)

    def test_source_identity_and_skipped_count_must_all_match(self):
        self.publish()
        # Keep the private/group flag fixed when changing platform.
        for change in ({'platform': 'QQ'}, {'native_id': 'b2' * 32},
                       {'title': '同一窗口中的另一个标题'}, {'group': True}, {'skipped': 2}):
            with self.subTest(change=change):
                self.assertNotIn('matchingReport', self.reopen(**change))
        self.assertEqual(self.reopen()['matchingReport'], self.bookmark)

    def test_forgotten_bookmark_is_not_recovered_from_files(self):
        self.publish()
        self.post('history/forget', {'id': self.bookmark['id']})
        self.assertFalse(self.state()['analysisHistoryId'])
        self.assertTrue(self.report_path.is_file())
        self.assertNotIn('matchingReport', self.reopen())
        self.http(self.url, cookie=self.cookie, expected=(404,))
        self.assertEqual(self.history(), [])

    def test_known_bad_location_preserves_pending_selection_and_previous_report(self):
        self.publish()
        preview = self.reopen(title='新会话')
        body = self.export_body(preview, selfIndex=0)
        blocked = self.root / '文件不是目录'
        blocked.write_text('unchanged', encoding='utf-8')
        for invalid in (blocked, blocked / '不存在', Path('relative')):
            result = self.post('sessions/export', dict(body, output=str(invalid)), 400)
            self.assertEqual(result['code'], 'output_unavailable')
            self.assertNotIn(str(invalid), result['error'])
        self.assertEqual(blocked.read_text(encoding='utf-8'), 'unchanged')
        self.assertEqual(self.state()['reportFlow']['id'], self.original['reportFlow']['id'])
        with patch('session_workspace.os.access', return_value=False):
            self.assertEqual(self.post('sessions/export', body, 400)['code'], 'output_unavailable')
        self.post('sessions/export', body)
        self.assertNotEqual(self.completed()['analysisHistoryId'], self.bookmark['id'])

    def test_failed_save_never_offers_the_previous_archive_as_this_result(self):
        self.publish()
        preview = self.reopen(title='新会话')
        body = self.export_body(preview, selfIndex=0)
        with patch('mac_sessions.Selection.save', side_effect=OSError('synthetic device disconnected')):
            self.post('sessions/export', body)
            current = self.idle()
        self.assertGreater(current['snapshotRevision'], self.original['snapshotRevision'])
        self.assertEqual(current['status'], 'error')
        self.assertFalse(current['result'])
        self.assertIsNone(current['summary'])
        self.assertIsNone(current['reportFlow'])
        self.assertEqual(current['analysisArchive'], self.original['analysisArchive'])
        self.assertEqual(self.http(self.url, cookie=self.cookie)[0], self.report_path.read_bytes())

    def test_modified_report_does_not_offer_an_unusable_link(self):
        self.publish()
        for name in ('report.html', 'report-data.json'):
            with self.subTest(name=name):
                path = self.report_path.with_name(name)
                original = path.read_bytes()
                path.write_bytes(original + b' ')
                self.assertNotIn('matchingReport', self.reopen())
                self.http(self.url, cookie=self.cookie, expected=(404,))
                path.write_bytes(original)

    def test_restart_keeps_bookmark_but_forgets_selection_match(self):
        self.publish()
        html = self.report_path.read_bytes()
        self.restart()
        self.assertNotIn('matchingReport', self.reopen())
        entry, = self.history()
        self.assertEqual(entry['id'], self.bookmark['id'])
        fresh_cookie = self.http('/')[1]['Set-Cookie'].split(';')[0]
        self.assertTrue(self.http(self.url, cookie=fresh_cookie)[0] == html)

    def test_only_latest_successful_window_is_eligible_even_when_both_bookmarks_work(self):
        self.publish()
        other = 'b2' * 32
        preview = self.reopen(native_id=other)
        self.assertNotIn('matchingReport', preview)
        self.post('sessions/export', self.export_body(preview, selfIndex=1))
        self.completed()
        entries = self.history()
        self.assertEqual(len(entries), 2)
        newer, = [item for item in entries if item['id'] != self.bookmark['id']]
        self.assertNotIn('matchingReport', self.reopen())
        self.assertTrue(self.http(self.url, cookie=self.cookie)[0] == self.report_path.read_bytes())
        self.assertEqual(self.reopen(native_id=other)['matchingReport'],
                         {key: newer[key] for key in ('id', 'label')})

    def test_latest_export_without_a_registered_report_cannot_reuse_an_older_match(self):
        self.publish()
        preview = self.reopen()
        self.assertEqual(preview['matchingReport'], self.bookmark)
        # A second explicit export succeeds, but writing the history index
        # fails. The older identical selection remains available via history.
        with patch.object(self.server.controller.history, 'record', side_effect=OSError('synthetic')):
            self.post('sessions/export', self.export_body(preview, selfIndex=1))
            new = self.completed()
        self.assertNotEqual(new['reportFlow']['id'], self.original['reportFlow']['id'])
        self.assertNotIn('matchingReport', self.reopen())
        entry, = self.history()
        self.assertEqual(entry['id'], self.bookmark['id'])
