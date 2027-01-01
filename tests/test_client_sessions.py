"""Real local HTTP and report writers, with a synthetic macOS window helper."""
import json
from pathlib import Path
import unittest
from unittest.mock import call, patch

import mac_sessions
import test_v5_api as desktop


class ClientSessionTests(unittest.TestCase):
    # Reuse the isolated home, offline-only analysis and loopback client.
    restart = desktop.SessionWorkflowTests.restart
    post = desktop.SessionWorkflowTests.post
    http = desktop.SessionWorkflowTests.http
    state = desktop.SessionWorkflowTests.state
    idle = desktop.SessionWorkflowTests.idle
    completed = desktop.SessionWorkflowTests.completed
    history = desktop.SessionWorkflowTests.history
    report = desktop.SessionWorkflowTests.report
    assert_private = desktop.SessionWorkflowTests.assert_private

    def setUp(self):
        desktop.SessionWorkflowTests.setUp(self)
        self.helper = self.enterContext(patch('mac_sessions._run'))
        self.output = self.root / '选段'
        self.native_id = 'a1' * 32
        self.title = '合成会话窗口'
        self.rows = [
            dict(sender='合成小甲', text='山雀交接单请查收。', isSelf=False,
                 time='2026-10-08T08:30:00+08:00', timePrecision='minute'),
            dict(sender='合成小乙', text='谢谢，已经收到！', isSelf=True,
                 time='2026-10-08T08:32:00+08:00', timePrecision='minute'),
            dict(sender='合成小甲', text='明天记得核对。', isSelf=False,
                 time='2026-10-08T08:33:25+08:00', timePrecision='second'),
            dict(sender='合成小甲', text='未标时间的合成条目'),
        ]

    def listed(self, platform):
        self.helper.return_value = dict(ok=True, sessions=[
            dict(id=self.native_id, name=self.title, isGroup=platform == 'QQ'),
            dict(id='invalid', name='忽略此项'),
        ])
        result = self.post('sessions/list', {'platform': platform})
        self.assertNotIn(self.native_id, str(result))
        row, = result['sessions']
        self.assertEqual((row['platform'], row['name']), (platform, self.title))
        self.assertEqual(row['kind'], '群聊' if platform == 'QQ' else '私聊')
        return {'platform': platform, 'id': row['id']}

    def read(self, choice):
        self.helper.return_value = dict(ok=True, name=self.title, scope='visible',
                                        skipped=1, messages=self.rows)
        preview = self.post('sessions/read', choice)
        self.helper.assert_called_with('read', choice['platform'], self.native_id)
        self.assertEqual((preview['scope'], preview['count'], preview['memberCount']), ('visible', 3, 2))
        # One unreadable row reported by the helper plus one rejected by the parser.
        self.assertEqual(preview['skipped'], 2)
        self.assertNotIn('山雀交接单', str(preview))
        self.assertNotIn(self.native_id, str(preview))
        self.assertNotIn(preview['ticket'], str(self.state()))
        self.assertFalse(self.output.exists())
        return preview

    def authorize_and_read(self, platform):
        body = {'platform': platform}
        self.helper.return_value = dict(ok=True, trusted=False, running=True)
        self.assertFalse(self.post('sessions/status', body)['trusted'])
        self.assertFalse(self.post('sessions/request', body)['trusted'])
        # macOS grants access asynchronously. A fresh status call sees the change.
        self.helper.return_value = dict(ok=True, trusted=True, running=True)
        self.assertTrue(self.post('sessions/status', body)['trusted'])
        preview = self.read(self.listed(platform))
        self.assertEqual(self.helper.call_args_list, [
            call('status', platform, None), call('request', platform, None),
            call('status', platform, None), call('list', platform, None),
            call('read', platform, self.native_id),
        ])
        return preview

    def export_body(self, preview, **choice):
        return dict(ticket=preview['ticket'], output=str(self.output),
                    reportFlow=dict(mode='local', relationship='friend', includeGroups=True), **choice)

    def export(self, platform, body, *, precision='minute'):
        self.helper.reset_mock()
        self.assertTrue(self.post('sessions/export', body)['ok'])
        state = self.completed()
        self.assertNotIn('山雀交接单', str(state))
        archive = Path(state['analysisArchive'])
        self.assertEqual(archive.parent, self.output)
        rows = [json.loads(line) for line in (archive / 'messages.jsonl').read_bytes().splitlines()]
        self.assertEqual([row['text'] for row in rows], [row['text'] for row in self.rows[:3]])
        manifest = json.loads((archive / 'manifest.json').read_bytes())
        report = self.report()
        for item in (manifest, report['quality']):
            self.assertEqual(item['historyCompleteness'], 'visible_messages_only')
            self.assertEqual(item['platform'], platform)
            self.assertEqual(item['timestampPrecision'], precision)
            self.assertEqual(item['skippedRows'], 2)
        html = (self.server.controller.analysis_last / 'report.html').read_text(encoding='utf-8')
        self.assertTrue('可见' in html)
        unit = '秒' if precision == 'second' else '分钟'
        self.assertTrue('精确到' + unit in html)
        entry, = self.history()
        self.assert_private(str(entry))
        for marker in (self.native_id, self.title, body['ticket'], '未标时间的合成条目'):
            self.assertFalse(marker in html + str(report) + str(entry))
        self.post('sessions/export', body, 400)
        self.assertEqual(self.history(), [entry])
        self.assertEqual(list(self.output.iterdir()), [archive])
        self.helper.assert_not_called()
        return state, report

    def test_wechat_private_needs_self_confirmation_before_an_offline_report(self):
        preview = self.authorize_and_read('WeChat')
        self.assertFalse(preview['group'])
        people = preview['participants']
        self.assertEqual([p['name'] for p in people if p['suggested']], ['合成小乙'])
        body = self.export_body(preview)
        body['reportFlow'].update(relationship='colleague', selfRole='manager')
        self.post('sessions/export', body, 400)
        for index in (True, -1, 2, '1'):
            with self.subTest(index=index):
                self.post('sessions/export', dict(body, selfIndex=index), 400)
        self.assertFalse(self.output.exists())
        body['selfIndex'] = next(i for i, p in enumerate(people) if p['name'] == '合成小乙')
        state, report = self.export('WeChat', body)
        self.assertTrue(state['evidenceAvailable'])
        self.assertEqual(report['quality']['identitySource'], 'user_confirmed_display_name')
        self.assertEqual(report['stats']['senderCounts'], {'P1': 1, 'P2': 2})
        self.assertEqual((report['selfRoleLabel'], report['otherRoleLabel']), ('上级', '下属'))

    def test_qq_group_with_two_speakers_requires_group_confirmation(self):
        for row in self.rows[:3]:
            row['timePrecision'] = 'second'
        preview = self.authorize_and_read('QQ')
        self.assertTrue(preview['group'])
        self.assertEqual(preview['participants'], [])
        self.assert_private(str(preview))
        for choice in ({}, {'groupChat': False}, {'selfIndex': 0}, {'groupChat': True, 'selfIndex': 1}):
            with self.subTest(choice=choice):
                self.post('sessions/export', self.export_body(preview, **choice), 400)
        self.assertFalse(self.output.exists())
        state, report = self.export('QQ', self.export_body(preview, groupChat=True), precision='second')
        self.assertFalse(state['evidenceAvailable'])
        self.assertEqual(report['relationship'], 'group')
        self.assertEqual(report['stats']['memberCount'], 2)
        self.assertEqual(report['stats']['replyCount'], 0)

    def test_authentication_stale_handles_and_wrong_platform_never_read_a_window(self):
        for action in ('status', 'request', 'list', 'read', 'export', 'clear'):
            with self.subTest(action=action):
                self.post('sessions/' + action, {}, 403, authenticated=False)
        self.post('sessions/status', {'platform': 'unknown'}, 400)
        self.post('sessions/request', {'platform': 'QQ', 'id': self.native_id}, 400)
        self.helper.assert_not_called()
        stale = self.listed('WeChat')
        active = self.listed('WeChat')
        self.helper.reset_mock()
        for choice in (stale, dict(active, platform='QQ'), dict(active, id=self.native_id),
                       dict(active, id='unknown'), dict(active, id=None)):
            with self.subTest(choice=choice):
                self.post('sessions/read', choice, 400)
        self.helper.assert_not_called()
        preview = self.read(active)
        self.post('sessions/clear', {})
        self.helper.reset_mock()
        self.post('sessions/read', active, 400)
        self.post('sessions/export', self.export_body(preview, selfIndex=0), 400)
        self.helper.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_discard_revokes_only_the_current_preview_and_keeps_the_list(self):
        choice = self.listed('WeChat')
        first = self.read(choice)
        old = {'ticket': first['ticket']}
        self.helper.reset_mock()
        self.assertEqual(self.post('sessions/discard', old), {'ok': True})
        self.post('sessions/discard', old, 400)
        self.post('sessions/export', self.export_body(first, selfIndex=1), 400)
        self.helper.assert_not_called()
        self.assertEqual(self.history(), [])

        # A delayed Back action from the first review cannot cancel the next one.
        current = self.read(choice)
        self.assertNotEqual(current['ticket'], old['ticket'])
        ticket = {'ticket': current['ticket']}
        self.helper.reset_mock()
        self.post('sessions/discard', ticket, 403, authenticated=False)
        for payload in (old, {}, {'ticket': ''}, {'ticket': None}, {'ticket': []},
                        {'id': current['ticket']}, dict(ticket, platform='WeChat')):
            with self.subTest(payload=payload):
                self.post('sessions/discard', payload, 400)
        self.helper.assert_not_called()
        self.export('WeChat', self.export_body(current, selfIndex=1))

    def test_discard_does_not_extend_the_existing_list_deadline(self):
        with patch('mac_sessions.time') as clock:
            clock.monotonic.return_value = 100
            choice = self.listed('QQ')
            preview = self.read(choice)
            self.helper.reset_mock()
            clock.monotonic.return_value += mac_sessions.TTL - 1
            self.assertEqual(self.post('sessions/discard', {'ticket': preview['ticket']}), {'ok': True})
            clock.monotonic.return_value += 1
            self.post('sessions/read', choice, 400)
            self.helper.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_reread_revokes_ticket_and_refuses_injected_export_data(self):
        choice = self.listed('WeChat')
        first = self.read(choice)
        second = self.read(choice)
        self.assertNotEqual(first['ticket'], second['ticket'])
        self.post('sessions/export', self.export_body(first, selfIndex=1), 400)
        # A manual choice takes precedence over the direction suggested by the client.
        valid = self.export_body(second, selfIndex=0)
        for extra in ({'messages': self.rows}, {'apiKey': 'synthetic'}, {'output': 'relative'},
                      {'reportFlow': dict(valid['reportFlow'], mode='ai')},
                      {'reportFlow': dict(valid['reportFlow'], includeGroups=False)}):
            with self.subTest(keys=list(extra)):
                self.post('sessions/export', {**valid, **extra}, 400)
        self.assertFalse(self.output.exists())
        _, report = self.export('WeChat', valid)
        self.assertEqual(report['stats']['senderCounts'], {'P1': 2, 'P2': 1})

    def test_expired_window_and_preview_require_a_fresh_selection(self):
        # Advance only the native session clock, keeping HTTP server timeouts intact.
        with patch('mac_sessions.time') as clock:
            clock.monotonic.return_value = 100
            old = self.listed('QQ')
            clock.monotonic.return_value += mac_sessions.TTL + 1
            self.helper.reset_mock()
            self.post('sessions/read', old, 400)
            self.helper.assert_not_called()
            current = self.listed('QQ')
            preview = self.read(current)
            self.helper.reset_mock()
            clock.monotonic.return_value += mac_sessions.TTL + 1
            self.post('sessions/discard', {'ticket': preview['ticket']}, 400)
            self.post('sessions/export', self.export_body(preview, groupChat=True), 400)
            self.post('sessions/read', current, 400)
            self.helper.assert_not_called()
        self.assertFalse(self.output.exists())
        self.assertEqual(self.history(), [])

    def test_permission_failure_and_changed_window_are_recoverable(self):
        self.helper.return_value = dict(ok=False, code='permission', error='需要授权')
        failure = self.post('sessions/list', {'platform': 'QQ'})
        self.assertFalse(failure['ok'])
        self.assertEqual(failure['code'], 'permission')
        choice = self.listed('QQ')
        previous = self.read(choice)
        valid = dict(ok=True, name=self.title, scope='visible', messages=self.rows)
        for change in ({'name': '另一个合成会话'}, {'scope': 'full'}, {'messages': []},
                       {'skipped': -1}, {'skipped': True}):
            with self.subTest(keys=list(change)):
                self.helper.return_value = {**valid, **change}
                failure = self.post('sessions/read', choice, 400)
                self.assert_private(str(failure))
        self.post('sessions/export', self.export_body(previous, groupChat=True), 400)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.history(), [])
        self.assertTrue(self.read(choice)['group'])
