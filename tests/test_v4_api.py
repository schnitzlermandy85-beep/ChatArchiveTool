"""Cross-feature tests against real loopback HTTP with synthetic files only."""
from http.client import HTTPConnection
import json
from pathlib import Path
import time
import unittest
from unittest.mock import patch
from urllib.parse import quote

from test_onboarding import running_server
import test_report_flow


def qq_data(group=False):
    messages = []
    for index, text in enumerate(('山雀交接单，请合成小乙联系 team@example.org。',
                                  '谢谢，明天我负责核对库存。', '这次进度同步得很及时。')):
        messages.append({
            'id': f'synthetic-id-{index}',
            'time': ('2026-09-12T10:00:00+08:00', '2026-09-12T10:05:00+08:00',
                     '2026-11-13T10:10:00+08:00')[index],
            'sender': {'uid': 'user-' + str(index % 2), 'name': ('合成小甲', '合成小乙')[index % 2]},
            'content': {'elements': [{'type': 'text', 'data': {'text': text}}]},
        })
    # A group can have just two people speaking in the selected period.
    if group:
        messages[1]['content']['elements'].insert(0, {
            'type': 'reply', 'data': {'referencedMessageId': messages[0]['id'],
                                       'senderUid': 'user-0', 'text': '伪造的引文仅供测试'},
        })
    info = {'chatType': 2 if group else 1, 'selfUid': 'user-0'}
    return json.dumps({'chatInfo': info, 'messages': messages}, ensure_ascii=False).encode()


def native_text(*, group):
    final_speaker = '合成小丙' if group else '合成小甲'
    return ('·合成小甲\n2026年10月8日 08:30\n山雀交接单已经发出。\n\n'
            '·合成小乙\n2026年10月8日 09:00\n收到，谢谢。\n\n'
            f'·{final_speaker}\n2026年10月8日 09:01\n我负责核对。').encode()


class DesktopApiTests(unittest.TestCase):
    # Isolated CHATARCHIVE_DATA_DIR and service, with AI planning and calls forbidden.
    setUp = test_report_flow.ReportFlowTests.setUp
    post = test_report_flow.ReportFlowTests.post
    state = test_report_flow.ReportFlowTests.state
    request_body = test_report_flow.ReportFlowTests.request_body

    def http(self, path, *, data=None, token=False, cookie='', name=None, expected=(200,)):
        headers = {}
        if token:
            headers['X-Archive-Token'] = self.server.auth
        if cookie:
            headers['Cookie'] = cookie
        if data is not None:
            headers['Content-Type'] = 'application/octet-stream'
            if name is not None:
                headers['X-File-Name'] = quote(name, safe='')
        conn = HTTPConnection('127.0.0.1', self.server.server_port, timeout=8)
        try:
            conn.request('GET' if data is None else 'POST', path, body=data, headers=headers)
            response = conn.getresponse()
            body = response.read()
            self.assertIn(response.status, expected, body[:250])
            return body, response.headers
        finally:
            conn.close()

    def cookie(self):
        return self.http('/')[1]['Set-Cookie'].split(';')[0]

    def history(self):
        data, _ = self.http('/api/history', token=True)
        return json.loads(data)['entries']

    def upload(self, name, data):
        body, _ = self.http('/api/intake/upload', data=data, name=name, token=True)
        file = json.loads(body)
        self.assertEqual(file['name'], name)
        self.assertEqual(Path(file['path']).read_bytes(), data)
        inspected = self.post('intake/inspect', {'path': file['path']})
        for key in ('platform', 'kind', 'path'):
            self.assertEqual(file[key], inspected[key])
        return file

    def qq(self, group=False):
        file = self.upload('群聊.json' if group else '双人记录.json', qq_data(group))
        self.assertEqual((file['kind'], file['platform']), ('qq', 'QQ'))
        self.assertEqual(file.get('groupChat', False), group)
        body = self.request_body('QQ', file['path'])
        body['reportFlow'].update(selfRole='manager', includeGroups=True)
        return body

    def idle(self):
        deadline = time.monotonic() + 8
        while (state := self.state())['busy'] and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertFalse(state['busy'], state['stage'])
        return state

    def completed(self, phase='complete'):
        state = self.idle()
        self.assertEqual(state['status'], 'complete', state['stage'])
        self.assertEqual((state.get('reportFlow') or {}).get('phase'), phase, state['stage'])
        self.assertEqual(state['analysisResult'], phase == 'complete')
        if phase == 'complete':
            summary = state['analysisSummary']
            self.assertEqual(summary['mode'], 'local')
            self.assertEqual(summary['relationship'], state['reportFlow']['relationship'])
            self.assertEqual(summary['messageCount'], 3)
            self.assertEqual(summary['coverage']['sentMessageCount'], 0)
        return state

    def report(self):
        folder = self.server.controller.analysis_last
        payload = (folder / 'report-data.json').read_text(encoding='utf-8')
        html = (folder / 'report.html').read_text(encoding='utf-8')
        self.assert_private(payload + html)
        data = json.loads(payload)
        self.assertEqual(data['coverage']['sentMessageCount'], 0)
        return data

    def assert_private(self, text):
        for marker in ('山雀交接单', '合成小甲', '合成小乙', '合成小丙', '伪造的引文',
                       'team@example.org', 'synthetic-id-', str(self.root)):
            if marker in text:
                self.fail(f'Unexpected private field in response or report: {marker!r}')

    def test_denied_upload_gets_json_even_with_a_separate_body_packet(self):
        conn = HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
        try:
            with patch.object(self.server.controller.intake, 'receive') as receive:
                conn.putrequest('POST','/api/intake/upload')
                conn.putheader('Content-Type','application/octet-stream')
                conn.putheader('Content-Length','8192')
                conn.endheaders()
                conn.send(b'x'*8192)
                response = conn.getresponse()
                self.assertEqual(response.status,403)
                self.assertIn('error',json.load(response))
                receive.assert_not_called()
        finally:
            conn.close()

    def test_new_endpoints_require_authentication_and_validate_input(self):
        upload = '/api/intake/upload'
        self.http(upload, data=qq_data(), name='消息.json', expected=(403,))
        self.http('/api/history', expected=(403, 404))
        for route in ('history/compare', 'history/forget', 'history/clear',
                      'analysis/evidence', 'intake/inspect'):
            with self.subTest(route=route):
                self.post(route, {}, 403, authenticated=False)
        for bad_name in (None, '../消息.json', '消息.exe'):
            with self.subTest(name=bad_name):
                self.http(upload, data=qq_data(), token=True, name=bad_name, expected=(400,))
        self.post('intake/inspect', {'path': str(self.root / 'missing.json')}, 400)
        self.post('intake/upload', {'name': '消息.json'}, 400)
        self.post('analysis/evidence', {'id': 'expired'}, 400)
        self.post('history/compare', {'id': 'unknown'}, 400)
        self.assertEqual(self.history(), [])

    def test_private_chat_evidence_lives_only_for_the_current_result(self):
        body = self.qq()
        self.post('start', body)
        state = self.completed()
        self.assertTrue(state['evidenceAvailable'])
        self.assertNotIn('山雀交接单', str(state))
        data = self.report()
        self.assertEqual((data['relationship'], data['selfRoleLabel'], data['otherRoleLabel']),
                         ('colleague', '上级', '下属'))
        self.assertEqual(state['reportFlow']['selfRole'], 'manager')
        self.assertEqual(state['analysisSummary']['selfRoleLabel'], '上级')
        ticket = {'id': state['evidenceId']}
        self.assertTrue(ticket['id'])
        self.post('analysis/evidence', ticket, 403, authenticated=False)
        self.post('analysis/evidence', {'id': 'wrong'}, 400)
        self.post('analysis/evidence', dict(ticket, path=body['source']), 400)
        evidence = self.post('analysis/evidence', ticket)
        self.assertTrue(evidence['groups'])
        self.assertIn('山雀交接单', str(evidence['messages']))
        self.assert_private(str(evidence).replace('山雀交接单', ''))
        # Reusing the same path in archive-only mode must not keep the last excerpts.
        del body['reportFlow']
        self.post('start', body)
        self.assertFalse(self.completed(None)['evidenceAvailable'])
        self.post('analysis/evidence', ticket, 400)

    def test_same_chat_rerun_has_distinct_history_and_monthly_totals(self):
        body = self.qq()
        self.post('start', body)
        first = self.completed()
        first_html = self.server.controller.analysis_last / 'report.html'
        old, = self.history()
        self.assertIn('上级', old['label'])
        body['reportFlow']['selfRole'] = 'report'
        self.post('start', body)
        second = self.completed()
        self.assertEqual(first['analysisArchive'], second['analysisArchive'])
        self.post('analysis/evidence', {'id': first['evidenceId']}, 400)
        reverse = self.report()
        self.assertEqual((reverse['selfRoleLabel'], reverse['otherRoleLabel']), ('下属', '上级'))
        second_html = self.server.controller.analysis_last / 'report.html'
        self.assertNotEqual(first_html, second_html)
        entries = self.history()
        self.assertEqual(len(entries), 2)
        self.assert_private(str(entries))
        new, = [entry for entry in entries if entry['id'] != old['id']]
        self.assertIn('下属', new['label'])
        compare = self.post('history/compare', {'id': old['id'], 'otherId': new['id']})
        self.assert_private(str(compare))
        self.assertEqual(len(compare['series']), 2)
        for series in compare['series']:
            values = [(item['month'], item['messageCount']) for item in series['monthly']]
            self.assertEqual(values, [('2026-09', 2), ('2026-11', 1)])
            for item in series['monthly']:
                self.assertEqual(item['textCount'], item['messageCount'])
                self.assertEqual(sum(item['counts'].values()), item['textCount'])

        path = '/history/' + old['id'] + '/report.html'
        self.http(path, token=True, expected=(403,))
        cookie = self.cookie()
        self.assertTrue(self.http(path, cookie=cookie)[0] == first_html.read_bytes(),
                        'Opening the first report must return its original HTML')
        self.http(path.replace('report.html', 'report-data.json'), cookie=cookie, expected=(403, 404))
        # A fresh process must re-establish the session cookie, not the private excerpts.
        with running_server() as other:
            original = self.server
            self.server = other
            try:
                self.assertEqual({e['id'] for e in self.history()}, {old['id'], new['id']})
                self.http(path, cookie=cookie, expected=(403,))
                self.assertTrue(self.http(path, cookie=self.cookie())[0] == first_html.read_bytes(),
                                'The selected report must remain available across sessions')
                self.post('analysis/evidence', {'id': second['evidenceId']}, 400)
            finally:
                self.server = original
        self.post('history/clear', {'id': old['id']}, 400)
        remaining = self.post('history/forget', {'id': old['id']})['entries']
        self.assertEqual([e['id'] for e in remaining], [new['id']])
        self.http(path, cookie=cookie, expected=(403, 404))
        self.assertEqual(self.post('history/clear', {})['entries'], [])
        self.assertEqual(self.history(), [])
        self.assertTrue(first_html.is_file() and second_html.is_file())

    def test_qq_group_never_inherits_private_identity_or_relationship(self):
        self.post('start', self.qq(group=True))
        state = self.completed()
        self.assertFalse(state['evidenceAvailable'])
        self.assertNotIn('participants', state['reportFlow'])
        self.assertNotIn('selfRole', state['reportFlow'])
        self.assertEqual(state['analysisSummary']['memberCount'], 2)
        self.assertEqual(state['analysisSummary']['replyCount'], 1)
        data = self.report()
        self.assertEqual(data['relationship'], 'group')
        self.assertFalse(data.get('selfRoleLabel'))
        self.assertEqual(data['stats']['memberCount'], 2)
        self.assertEqual(data['stats']['replyCount'], 1)
        entry, = self.history()
        self.assertIn('群聊', entry['label'])
        series, = self.post('history/compare', {'id': entry['id']})['series']
        self.assertEqual([item['messageCount'] for item in series['monthly']], [2, 1])
        for month in series['monthly']:
            self.assertIsNone(month['counts'])
            self.assertIsNone(month['textCount'])

    def test_reopen_saved_group_is_local_only_and_avoids_participant_list(self):
        self.post('start', self.qq(group=True))
        source = self.completed()['analysisArchive']
        info = self.post('analysis/inspect', {'archive': source})
        self.assertTrue(info['groupArchive'])
        self.assertEqual(info['participants'], [])
        options = {'archive': source, 'relationship': 'group', 'mode': 'local'}
        self.post('analysis/prepare', dict(options, selfRole='student'), 400)
        self.post('analysis/prepare', dict(options, mode='ai'), 400)
        preview = self.post('analysis/prepare', options)
        self.assertFalse(preview['preview']['canUseAI'])
        self.post('analysis/start', dict(previewId=preview['previewId'], mode='local'))
        state = self.idle()
        self.assertTrue(state['analysisResult'], state['stage'])
        self.assertEqual(state['analysisSummary']['replyCount'], 1)
        self.assertEqual(len(self.history()), 2)

    def test_wechat_private_upload_uses_confirmed_sender_and_selected_role(self):
        item = self.upload('微信选段.txt', native_text(group=False))
        preview = self.post('wechat/participants', {'source': item['path']})
        self.assertTrue(preview['canConfirm'])
        self.assertNotIn('groupFingerprint', preview)
        self.assertNotIn('山雀交接单', str(preview))
        body = self.request_body('WeChat', item['path'])
        body['confirmedSelf'] = dict(privateChat=True, name='合成小乙', fingerprint=preview['fingerprint'])
        body['reportFlow'].update(relationship='mentor', selfRole='student', includeGroups=True)
        self.post('start', body)
        state = self.completed()
        self.assertTrue(state['evidenceAvailable'])
        data = self.report()
        self.assertEqual(data['quality']['identitySource'], 'user_confirmed_display_name')
        self.assertEqual(data['stats']['senderCounts'], {'P1': 1, 'P2': 2})
        self.assertEqual((data['selfRoleLabel'], data['otherRoleLabel']), ('学生', '教师'))
        entry, = self.history()
        self.assertIn('学生', entry['label'])
        self.assert_private(str(entry))

    def test_group_excerpt_can_have_only_two_active_speakers(self):
        item = self.upload('群聊选段.txt', native_text(group=False))
        preview = self.post('wechat/participants', {'source': item['path']})
        body = self.request_body('WeChat', item['path'])
        body['reportFlow'] = dict(mode='local', relationship='friend', includeGroups=True)
        body['confirmedGroup'] = dict(groupChat=True, fingerprint=preview['fingerprint'])
        self.post('start', body)
        self.completed()
        report = self.report()
        self.assertEqual(report['relationship'], 'group')
        self.assertEqual(report['stats']['memberCount'], 2)

    def test_wechat_group_confirmation_bound_to_original_file(self):
        item = self.upload('多人选段.txt', native_text(group=True))
        self.assertEqual((item['kind'], item['platform']), ('wechat-native', 'WeChat'))
        body = self.request_body('WeChat', item['path'])
        body['reportFlow'] = dict(mode='local', relationship='friend', includeGroups=True)
        preview = self.post('wechat/participants', {'source': item['path']})
        self.assertFalse(preview['canConfirm'])
        self.assert_private(str(preview))
        self.assertTrue(preview['groupFingerprint'])
        self.post('start', body)
        self.completed('archive_only')
        self.assertEqual(self.history(), [])
        confirm = dict(groupChat=True, fingerprint=preview['groupFingerprint'])
        self.post('start', dict(body, confirmedGroup=dict(confirm, groupChat=False)), 400)
        identity = dict(privateChat=True, name='合成小乙', fingerprint=preview['groupFingerprint'])
        self.post('start', dict(body, confirmedGroup=confirm, confirmedSelf=identity), 400)
        self.post('start', dict(body, confirmedGroup=confirm))
        self.completed()
        report = self.report()
        self.assertEqual(report['relationship'], 'group')
        self.assertEqual(report['stats']['memberCount'], 3)
        self.assertEqual(report['stats']['replyCount'], 0)
        changed = Path(item['path'])
        changed.write_bytes(native_text(group=True).replace('核对'.encode(), '更正'.encode()))
        self.post('start', dict(body, confirmedGroup=confirm))
        self.assertEqual(self.idle()['status'], 'error')
        self.assertEqual(len(self.history()), 1)

    def test_invalid_role_and_group_options_rejected_before_export(self):
        body = self.qq()
        for field, value in [('selfRole', 'teacher'), ('selfRole', None),
                             ('includeGroups', 'true'), ('includeGroups', 1)]:
            with self.subTest(field=field, value=value):
                self.post('start', dict(body, reportFlow={**body['reportFlow'], field: value}), 400)
        self.assertFalse(self.state()['result'])
        self.assertEqual(self.history(), [])
