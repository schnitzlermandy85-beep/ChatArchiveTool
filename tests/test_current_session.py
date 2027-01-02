"""Synthetic loopback checks for reading the already-open Mac conversation."""
import unittest
from unittest.mock import patch

import mac_sessions
import test_client_sessions as windows


class CurrentSessionTests(unittest.TestCase):
    def setUp(self):
        self.client = windows.ClientSessionTests()
        self.addCleanup(lambda: self.assertTrue(self.client.doCleanups()))
        self.client.setUp()
        self.post = self.client.post
        self.helper = self.client.helper
        self.other = dict(id='b2' * 32, name='另一合成窗口', isGroup=False)

    def listing(self, platform, **changes):
        active = dict(id=self.client.native_id, name=self.client.title, isGroup=platform == 'QQ')
        data = dict(ok=True, sessions=[self.other, active], currentId=active['id'])
        self.helper.return_value = {**data, **changes}
        self.helper.reset_mock()
        result = self.post('sessions/list', {'platform': platform})
        self.helper.assert_called_once_with('list', platform, None)
        self.helper.reset_mock()
        for native_id in (self.other['id'], active['id']):
            self.assertNotIn(native_id, str(result))
        return result

    def selection(self, platform):
        result = self.listing(platform)
        active, = [s for s in result['sessions'] if s['name'] == self.client.title]
        other, = [s for s in result['sessions'] if s['name'] == self.other['name']]
        self.assertEqual(result['currentId'], active['id'])
        self.assertNotEqual(active['id'], other['id'])
        return dict(platform=platform, id=active['id'], currentOnly=True), other['id']

    def test_wechat_read_only_first_screen_can_be_saved_and_analyzed(self):
        body, _ = self.selection('WeChat')
        self.helper.return_value = dict(ok=True, name=self.client.title, scope='visible',
                                        messages=self.client.rows, skipped=1)
        preview = self.post('sessions/read', body)
        self.helper.assert_called_once_with('extend', 'WeChat', self.client.native_id)
        self.assertEqual((preview['visibleScreenCount'], preview['overlapRows']), (1, 0))
        self.assertNotIn('山雀交接单', str(preview))
        self.assertNotIn(self.client.native_id, str(preview))
        self.helper.reset_mock()
        self.post('sessions/read', body, 400)
        self.helper.assert_not_called()
        export = self.client.export_body(preview, selfIndex=1)
        _, report = self.client.export('WeChat', export)
        self.assertEqual(report['stats']['senderCounts'], {'P1': 1, 'P2': 2})

    def test_ambiguous_unknown_or_truncated_current_id_is_omitted(self):
        active = dict(id=self.client.native_id, name=self.client.title)
        for change in ({'currentId': 'cd' * 32}, {'currentId': []},
                       {'sessions': [active, dict(active, name='同编号')]},
                       {'sessions': [active, dict(self.other, name=self.client.title)]},
                       {'sessions': [self.other] + [{}] * 1999 + [active]}):
            result = self.listing('QQ', **change)
            self.assertNotIn('currentId', result)
            self.post('sessions/read', dict(platform='QQ', id=result['sessions'][0]['id'], currentOnly=True), 400)
            self.helper.assert_not_called()

    def test_qq_rejects_other_rows_wrong_types_and_expired_handles_before_reading(self):
        with patch('mac_sessions.time') as clock:
            clock.monotonic.return_value = 100
            body, other = self.selection('QQ')
            self.post('sessions/read', body, 403, authenticated=False)
            for flag in (None, False, 1, 'true'):
                self.post('sessions/read', dict(body, currentOnly=flag), 400)
            for invalid in (dict(body, id=other), dict(body, id=self.client.native_id),
                            dict(body, platform='WeChat'), dict(body, messages=self.client.rows)):
                self.post('sessions/read', invalid, 400)
            self.helper.assert_not_called()
            self.helper.return_value = dict(ok=True, scope='visible', name=self.client.title,
                                            messages=self.client.rows)
            self.assertTrue(self.post('sessions/read', body)['group'])
            self.helper.assert_called_once_with('extend', 'QQ', self.client.native_id)
            body, _ = self.selection('QQ')
            clock.monotonic.return_value += mac_sessions.TTL
            self.post('sessions/read', body, 400)
            self.helper.assert_not_called()

    def test_changed_window_never_falls_back_to_switching_or_retries(self):
        for code in ('stale', 'unverified', 'ambiguous_window'):
            body, _ = self.selection('QQ')
            self.helper.return_value = dict(ok=False, code=code, error='合成私密窗口详情')
            result = self.post('sessions/read', body)
            self.assertEqual(result['code'], code)
            self.assertIn('未切换', result['error'])
            self.assertNotIn('合成私密窗口详情', str(result))
            self.post('sessions/read', body, 400)
            self.helper.assert_called_once_with('extend', 'QQ', self.client.native_id)
        body, _ = self.selection('QQ')
        self.helper.return_value = dict(ok=True, scope='visible', name=self.other['name'],
                                        messages=self.client.rows)
        self.post('sessions/read', body, 400)
        self.post('sessions/read', body, 400)
        self.helper.assert_called_once_with('extend', 'QQ', self.client.native_id)
        self.assertFalse(self.client.output.exists())

    def test_ordinary_read_also_consumes_the_current_window_hint(self):
        for reply in (dict(ok=True, scope='visible', name=self.other['name'], messages=self.client.rows),
                      dict(ok=False, code='stale', error='窗口已变化')):
            body, other = self.selection('WeChat')
            self.helper.return_value = reply
            result = self.post('sessions/read', {'platform': 'WeChat', 'id': other})
            self.assertIs(result['ok'], reply['ok'])
            self.post('sessions/read', body, 400)
            self.helper.assert_called_once_with('read', 'WeChat', self.other['id'])
