"""Offline v6.3.2 contracts. Every request uses synthetic replies, including errors."""
import io
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import Mock, patch
import urllib.error

from core import Cancelled, QCE, QCEError
from test_core import test_directory


def response(data):
    return io.BytesIO(json.dumps({'success': True, 'data': data}).encode())


def failure(status, code):
    payload = {'success': False, 'error': {'message': 'PRIVATE', 'context': {'code': code}}}
    return urllib.error.HTTPError('http://localhost', status, '', {}, io.BytesIO(json.dumps(payload).encode()))


class QCESessionTests(unittest.TestCase):
    def setUp(self):
        self.q = QCE(token='test-only')

    def test_recent_sort_uses_all_contacts_and_merges_aliases_without_losing_chat_type(self):
        friends = {'friends': [{'uid': 'uid_a', 'nick': '昵称', 'remark': '备注', 'uin': '1234567'}],
                   'currentPage': 1, 'hasNext': True}
        more = {'friends': [{'uid': 'uid_b', 'nick': '另一位'}], 'currentPage': 2, 'hasNext': False}
        groups = {'groups': [{'groupCode': 1234567, 'groupName': '讨论组', 'uid': 'ignored'}]}
        recent = {'contacts': [
            {'chatType': 1, 'peerUid': '1234567', 'name': '旧昵称', 'msgTime': '1790820000'},
            {'chatType': '1', 'peerUid': 'uid_a', 'lastMsgTime': '2026-10-01T03:00:00Z'},
            {'chatType': 2, 'peerUid': '1234567', 'msgTime': 1790820000250, 'peerUin': '1234567'},
            {'chatType': 1, 'peerUid': 'uid_c', 'peerName': '其他', 'msgTime': '2026-10-02T10:00:00+08:00',
             'lastMsgId': 'PRIVATE', 'avatarUrl': 'PRIVATE'},
            {'chatType': 118, 'peerUid': 'service'}, {'chatType': True, 'peerUid': 'bad'},
            None, {}, {'chatType': 2, 'peerUid': None}]}
        with patch.object(self.q, 'request', side_effect=[friends, more, groups, recent]) as request:
            rows = self.q.sessions(force_refresh=True)
        self.assertEqual([x['name'] for x in rows], ['其他', '备注', '讨论组', '另一位'])
        self.assertEqual(rows[1], {'name': '备注', 'chatType': 1, 'peerUid': 'uid_a', 'peerUin': '1234567', 'recent': True})
        self.assertEqual(rows[2], {'name': '讨论组', 'chatType': 2, 'peerUid': '1234567', 'recent': True})
        self.assertNotIn('recent', rows[3])
        self.assertNotIn('PRIVATE', str(rows))
        paths = [call.args[0] for call in request.call_args_list]
        self.assertIn('forceRefresh=true', paths[0])
        self.assertIn('page=2', paths[1])
        self.assertNotIn('forceRefresh', paths[1])
        self.assertIn('includeAll=true', paths[-1])

    def test_same_name_contacts_are_disambiguated_and_partial_sources_explained(self):
        replies = [{'friends': [{'uid': 'uid_' + str(i), 'uin': 13200000 + i, 'remark': '同名'}
                                for i in (1, 2)]}, QCEError('group unavailable', 503), {'contacts': []}]
        with patch.object(self.q, 'request', side_effect=replies):
            names = [item['name'] for item in self.q.sessions()]
        self.assertNotEqual(*names)
        self.assertNotIn('1320', str(names))
        self.assertIn('群聊', self.q.session_warnings[0])
        with patch.object(self.q, 'request', side_effect=[{'friends': []}, {'groups': []}, {'contacts': []}]):
            self.assertEqual(self.q.sessions(), [])
            self.assertFalse(self.q.session_warnings)

    def test_expired_access_and_standalone_never_return_a_stale_partial_list(self):
        for code, label, status in [(401, 'REFUSED', 401), (503, 'STANDALONE_MODE', 409)]:
            replies = [response({'friends': [{'uid': 'a'}]}), response({'groups': []}), failure(code, label)]
            with patch.object(self.q.op, 'open', side_effect=replies), self.assertRaises(QCEError) as caught:
                self.q.sessions()
            self.assertEqual(caught.exception.status, status)
            self.assertNotIn('PRIVATE', str(caught.exception))

    def test_offline_health_reconnect_after_login_and_invalid_port_response(self):
        healthy = {'mode': 'plugin', 'status': 'healthy'}
        replies = [response(dict(healthy, online=False)), response(dict(healthy, online=True)),
                   response({'friends': [{'uid': 'a', 'nick': '示例'}]}),
                   response({'groups': []}), response({'contacts': []}),
                   response(dict(healthy, online='false')), io.BytesIO(b'<html>PRIVATE</html>')]
        with patch.object(self.q.op, 'open', side_effect=replies):
            self.assertIs(self.q.health()['online'], False)
            self.assertIs(self.q.health()['online'], True)
            self.assertEqual(self.q.sessions()[0]['name'], '示例')
            for _ in range(2):
                with self.assertRaises(QCEError) as exc:
                    self.q.health()
                self.assertEqual(exc.exception.status, 502)
                self.assertNotIn('PRIVATE', str(exc.exception))

    def test_cancel_between_pages(self):
        stop = threading.Event()
        def page(_):
            stop.set()
            return {'friends': [{'uid': 'a'}], 'hasNext': True}
        with patch.object(self.q, 'request', side_effect=page) as call, self.assertRaises(Cancelled):
            self.q.sessions(stop)
        call.assert_called_once()


class QCEExportTests(unittest.TestCase):
    def setUp(self):
        self.q = QCE()
        self.dest = Path(self.enterContext(test_directory()))
        self.stop = Mock()
        self.stop.is_set.return_value = False
        self.peer = {'chatType': 1, 'peerUid': 'uid_a', 'peerUin': '1234567', 'name': '示例'}
        self.logs = []

    def export(self, **kw):
        return self.q.export(self.peer, self.dest, kw.pop('filters', {}), self.logs.append, self.stop, **kw)

    def test_only_message_request_uses_explicit_skip_list_and_retries_get_only(self):
        source = self.dest / 'result.json'
        source.touch()
        replies = [{'taskId': 'export_1', 'filePath': str(source)}, QCEError('transient', 504),
                   {'status': 'running', 'message': 'PRIVATE', 'progress': 23},
                   {'status': 'completed', 'roamingScan': {'partial': True}}]
        dates = {'startTime': 1790820000, 'endTime': 1790906399}
        with patch.object(self.q, 'request', side_effect=replies) as request:
            self.assertEqual(self.export(filters=dates, roaming=True, messages_only=True), [source, None])
        route, body = request.call_args_list[0].args
        self.assertEqual(route, '/api/messages/roaming/export')
        self.assertEqual(body['filter'], dates)
        self.assertEqual(body['peer']['peerUin'], '1234567')
        self.assertEqual(set(body['options']['skipDownloadResourceTypes']), {'audio', 'image', 'video', 'file'})
        self.assertFalse(body['options'].get('filterPureImageMessages'))
        self.assertTrue(self.q.roaming_partial)
        self.assertNotIn('PRIVATE', str(self.logs))
        self.assertTrue(all(c.args == ('/api/tasks/export_1',) for c in request.call_args_list[1:]))

    def test_group_exports_have_the_same_snapshot_boundary_and_no_private_uin(self):
        self.peer['chatType'] = 2
        dates = {'startTime': 30}
        files = [self.dest / name for name in ('a.json', 'a.zip')]
        replies = []
        for i, path in enumerate(files):
            path.touch()
            replies.extend([{'taskId': str(i)}, {'status': 'completed', 'filePath': str(path)}])
        with patch('core.time.time', return_value=1234), patch.object(self.q, 'request', side_effect=replies) as call:
            self.assertEqual(self.export(filters=dates), files)
        self.assertEqual(dates, {'startTime': 30})
        for job in call.call_args_list[::2]:
            self.assertEqual(job.args[1]['filter'], {'startTime': 30, 'endTime': 1234})
            self.assertNotIn('peerUin', job.args[1]['peer'])
            self.assertEqual(job.args[1]['options']['skipDownloadResourceTypes'], [])

    def test_malformed_export_status_and_error_text_are_not_echoed(self):
        for response_data in ({'status': 'PRIVATE'}, {'status': 'completed'},
                              {'status': 'failed', 'errorCode': 'ROAMING_API_UNAVAILABLE', 'error': 'PRIVATE'},
                              {'status': 'running', 'taskId': 'other'}):
            with patch.object(self.q, 'request', side_effect=[{'taskId': 'a'}, response_data]), \
                    self.assertRaises(QCEError) as caught:
                self.export()
            self.assertNotIn('PRIVATE', str(caught.exception))
            if response_data.get('errorCode'):
                self.assertIn('关闭漫游', str(caught.exception))

    def test_bad_ranges_and_non_private_roaming_are_rejected_before_start(self):
        with patch.object(self.q, 'request') as request:
            for filters in ({}, {'startTime': 0, 'endTime': 1}, {'startTime': 3, 'endTime': 1},
                            {'startTime': 1, 'endTime': 1800000000000},
                            {'startTime': 1, 'endTime': 1500 * 86400}):
                with self.assertRaises(ValueError):
                    self.export(filters=filters, roaming=True)
            for kind, uid in ((2, 'group'), (1, '1234567')):
                self.peer.update(chatType=kind, peerUid=uid)
                with self.assertRaises(ValueError):
                    self.export(filters={'startTime': 1, 'endTime': 2}, roaming=True)
            request.assert_not_called()
