"""Manually scrolled Mac excerpts over loopback HTTP, with synthetic windows only."""
import datetime as dt
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import mac_sessions
import test_client_sessions as windows


class ExtendWindowTests(unittest.TestCase):
    # Use the same isolated home, stubbed native reader and offline-only report checks.
    setUp = windows.ClientSessionTests.setUp
    restart = windows.ClientSessionTests.restart
    listed = windows.ClientSessionTests.listed
    read = windows.ClientSessionTests.read
    export_body = windows.ClientSessionTests.export_body
    post = windows.ClientSessionTests.post
    http = windows.ClientSessionTests.http
    state = windows.ClientSessionTests.state
    idle = windows.ClientSessionTests.idle
    history = windows.ClientSessionTests.history
    report = windows.ClientSessionTests.report
    assert_private = windows.ClientSessionTests.assert_private

    def earlier(self, minutes, sender='合成小甲'):
        first = dt.datetime.fromisoformat(self.rows[0]['time'])
        return dict(sender=sender, isSelf=sender == '合成小乙', text=f'旧屏合成文字第{minutes}行',
                    time=(first - dt.timedelta(minutes=minutes)).isoformat(), timePrecision='minute')

    def assert_no_text(self, value):
        for marker in ('旧屏合成文字', '山雀交接单', '谢谢，已经收到', '明天记得核对', self.native_id):
            if marker in value:
                self.fail(f'Window content or native ID escaped the local archive: {marker}')

    def check_preview(self, preview, *, screens, count, overlap, skipped):
        self.assertTrue(preview['ok'])
        self.assertEqual(preview['scope'], 'visible')
        self.assertEqual(preview['visibleScreenCount'], screens)
        self.assertEqual(preview['count'], count)
        self.assertEqual(preview['overlapRows'], overlap)
        self.assertEqual(preview['skipped'], skipped)
        self.assertIs(preview['canExtend'], screens < 20 and count < 8000)
        self.assertEqual(preview['expiresInSeconds'], mac_sessions.TTL)
        self.assert_no_text(str(preview))
        self.assertNotIn(preview['ticket'], str(self.state()))
        self.assertFalse(self.output.exists())

    def extend(self, preview, messages, *, platform='WeChat', status=200, **fields):
        data = dict(ok=True, name=self.title, scope='visible', isGroup=platform == 'QQ',
                    messages=messages, skipped=0)
        self.helper.reset_mock()
        self.helper.return_value = {**data, **fields}
        result = self.post('sessions/extend', {'ticket': preview['ticket']}, status)
        self.helper.assert_called_once_with('extend', platform, self.native_id)
        self.assert_no_text(str(result))
        if result.get('ok'):
            self.assertNotEqual(result['ticket'], preview['ticket'])
        return result

    def undo(self, preview):
        self.helper.reset_mock()
        result = self.post('sessions/undo', {'ticket': preview['ticket']})
        self.helper.assert_not_called()
        self.assertNotEqual(result['ticket'], preview['ticket'])
        return result

    def save(self, preview, expected, *, platform='WeChat'):
        if platform == 'QQ':
            body = self.export_body(preview, groupChat=True)
        else:
            index = next(i for i, p in enumerate(preview['participants']) if p['name'] == '合成小乙')
            body = self.export_body(preview, selfIndex=index)
        self.helper.reset_mock()
        self.assertTrue(self.post('sessions/export', body)['ok'])
        state = self.idle()
        self.assertTrue(state['analysisResult'], state['stage'])
        self.assertEqual(state['reportFlow']['phase'], 'complete')
        self.assertEqual(state['analysisSummary']['mode'], 'local')
        self.assertEqual(state['analysisSummary']['messageCount'], len(expected))
        archive = Path(state['analysisArchive'])
        self.assertEqual(archive.parent, self.output)
        saved = [json.loads(line) for line in (archive / 'messages.jsonl').read_bytes().splitlines()]
        self.assertEqual([(row['sender']['name'], row['text']) for row in saved],
                         [(row['sender'], row['text']) for row in expected])
        self.assertEqual([row['timestamp'] for row in saved], [
            int(dt.datetime.fromisoformat(row['time']).timestamp() * 1000) for row in expected
        ])
        self.assertEqual(len({row['id'] for row in saved}), len(expected))
        manifest = json.loads((archive / 'manifest.json').read_bytes())
        self.assertEqual(manifest['messageCount'], len(expected))
        report = self.report()
        for scope in (manifest, report['quality']):
            self.assertEqual(scope['platform'], platform)
            self.assertEqual(scope['historyCompleteness'], 'visible_messages_only')
            self.assertEqual(scope['visibleScreenCount'], preview['visibleScreenCount'])
            self.assertEqual(scope['overlapRows'], preview['overlapRows'])
            self.assertEqual(scope['skippedRows'], preview['skipped'])
        entry, = self.history()
        html = (self.server.controller.analysis_last / 'report.html').read_text(encoding='utf-8')
        self.assert_no_text(str(report) + str(entry) + html)
        self.assertNotIn(preview['ticket'], str(manifest))
        self.helper.assert_not_called()
        return report

    def test_one_speaker_can_extend_but_only_a_verified_pair_can_export(self):
        choice = self.listed('WeChat')
        newest = [self.earlier(2), self.earlier(1)]
        self.helper.return_value = dict(ok=True, name=self.title, scope='visible', messages=newest)
        partial = self.post('sessions/read', choice)
        self.assertTrue(partial['awaitingPeer'])
        for fields in ({'groupChat': True}, {'selfIndex': 0}):
            self.post('sessions/export', self.export_body(partial, **fields), 400)
        self.assertFalse(self.output.exists())
        middle = [self.earlier(4), self.earlier(3)]
        awaiting = self.extend(partial, middle + newest)
        self.assertTrue(awaiting['awaitingPeer'])
        earlier = self.earlier(5, '合成小乙')
        pair = self.extend(awaiting, [earlier] + middle)
        self.assertFalse(pair['awaitingPeer'])
        self.assertEqual(pair['memberCount'], 2)
        restored = self.undo(pair)
        self.assertTrue(restored['awaitingPeer'])
        self.post('sessions/export', self.export_body(restored, selfIndex=0), 400)
        fresh = self.extend(restored, [earlier] + middle)
        self.save(fresh, [earlier] + middle + newest)

    def test_single_speaker_without_two_distinct_anchors_needs_a_new_selection(self):
        choice = self.listed('WeChat')
        for rows in ([self.earlier(1)], [self.earlier(1)] * 2,
                     [self.earlier(1), self.earlier(2)]):
            with self.subTest(count=len(rows)):
                self.helper.return_value = dict(ok=True, name=self.title, scope='visible', messages=rows)
                error = self.post('sessions/read', choice, 400)
                self.assertNotIn('ticket', error)
                self.assert_no_text(str(error))
        self.assertFalse(self.output.exists())

    def test_wechat_keeps_repeated_rows_outside_the_two_verified_seams(self):
        first = self.read(self.listed('WeChat'))
        self.check_preview(first, screens=1, count=3, overlap=0, skipped=2)
        middle = [self.earlier(3), self.earlier(2), self.earlier(1)]
        second = self.extend(first, middle + self.rows[:2], skipped=1)
        self.check_preview(second, screens=2, count=6, overlap=2, skipped=3)
        # All rows on this older screen have the same speaker. Two identical
        # messages in one minute are still two records outside the overlap.
        oldest = [self.earlier(5), self.earlier(5), self.earlier(4)]
        third = self.extend(second, oldest + middle, skipped=2)
        self.check_preview(third, screens=3, count=9, overlap=5, skipped=5)
        self.assertEqual(third['coverage']['end'], first['coverage']['end'])
        self.assertLess(third['coverage']['start'], second['coverage']['start'])
        self.assertEqual({p['name']: p['count'] for p in third['participants']},
                         {'合成小甲': 8, '合成小乙': 1})
        report = self.save(third, oldest + middle + self.rows[:3])
        self.assertEqual(report['relationship'], 'friend')
        self.assertEqual(report['stats']['senderCounts'], {'P1': 1, 'P2': 8})

    def test_qq_undo_restores_counts_and_members_without_reviving_old_tickets(self):
        first = self.read(self.listed('QQ'))
        middle = [self.earlier(2, '合成小丙'), self.earlier(1)]
        second = self.extend(first, middle + self.rows[:2], platform='QQ', skipped=2)
        third = self.extend(second, [self.earlier(3, '合成小丁')] + middle, platform='QQ', skipped=1)
        self.check_preview(third, screens=3, count=6, overlap=4, skipped=5)
        self.assertEqual(third['memberCount'], 4)
        restored = self.undo(third)
        self.check_preview(restored, screens=2, count=5, overlap=2, skipped=4)
        self.assertEqual(restored['memberCount'], 3)
        self.assertEqual(restored['participants'], [])
        self.assertEqual(restored['coverage'], second['coverage'])
        for stale in (first, second, third):
            self.assertNotEqual(stale['ticket'], restored['ticket'])
            ticket = {'ticket': stale['ticket']}
            self.post('sessions/extend', ticket, 400)
            self.post('sessions/undo', ticket, 400)
            self.post('sessions/export', self.export_body(stale, groupChat=True), 400)
        self.helper.assert_not_called()
        report = self.save(restored, middle + self.rows[:3], platform='QQ')
        self.assertEqual(report['relationship'], 'group')
        self.assertEqual(report['stats']['memberCount'], 3)

    def test_invalid_windows_and_reader_errors_preserve_the_existing_selection(self):
        first = self.read(self.listed('WeChat'))
        middle = [self.earlier(2), self.earlier(1, '合成小乙')]
        window = middle + self.rows[:2]
        current = self.extend(first, window, skipped=1)
        self.check_preview(current, screens=2, count=5, overlap=2, skipped=3)
        earlier = self.earlier(3)
        valid = [earlier] + middle
        for label, messages, extra in (
            ('same screen', window, {}),
            ('no overlap', [self.earlier(4), earlier], {}),
            ('only one row matches', [earlier, middle[0]], {}),
            ('same time but changed text', [earlier, middle[0], dict(middle[1], text='不同版本')], {}),
            ('changed precision', [earlier, middle[0], dict(middle[1], timePrecision='second')], {}),
            ('overlap away from start', [earlier] + self.rows[:2], {}),
            ('different participant', [dict(earlier, sender='合成小丙')] + middle, {}),
            ('conflicting identity', [dict(earlier, isSelf=True)] + middle, {}),
            ('different chat type', valid, {'isGroup': True}),
            ('different title', valid, {'name': '另一合成窗口'}),
            ('wrong scope', valid, {'scope': 'full'}),
        ):
            with self.subTest(reason=label):
                self.extend(current, messages, status=400, **extra)
        failed = self.extend(current, valid, ok=False, code='unavailable', error=earlier['text'])
        self.assertFalse(failed['ok'])
        self.assertNotIn('ticket', failed)
        self.assertFalse(self.output.exists())
        self.save(current, middle + self.rows[:3])

    def test_repeated_overlap_pair_in_the_same_minute_is_ambiguous(self):
        self.rows[1]['time'] = self.rows[0]['time']
        current = self.read(self.listed('WeChat'))
        pair = self.rows[:2]
        self.extend(current, [self.earlier(1)] + pair + pair, status=400)
        valid = self.extend(current, [self.earlier(1)] + pair)
        self.check_preview(valid, screens=2, count=4, overlap=2, skipped=2)

    def test_only_the_authenticated_ticket_can_change_the_preview(self):
        first = self.read(self.listed('WeChat'))
        ticket = {'ticket': first['ticket']}
        self.helper.reset_mock()
        self.post('sessions/undo', ticket, 400)
        for action in ('sessions/extend', 'sessions/undo'):
            self.post(action, ticket, 403, authenticated=False)
            for body in ({}, {'ticket': None}, {'ticket': []}, dict(ticket, id=self.native_id),
                         dict(ticket, messages=self.rows), dict(ticket, platform='QQ')):
                with self.subTest(route=action, keys=list(body)):
                    error = self.post(action, body, 400)
                    self.assert_no_text(str(error))
        self.helper.assert_not_called()
        second = self.extend(first, [self.earlier(1)] + self.rows[:2])
        restored = self.undo(second)
        self.check_preview(restored, screens=1, count=3, overlap=0, skipped=2)
        self.assertNotEqual(restored['ticket'], first['ticket'])
        self.post('sessions/undo', {'ticket': restored['ticket']}, 400)
        fresh = self.read(self.listed('QQ'))
        self.helper.reset_mock()
        for action in ('sessions/extend', 'sessions/undo'):
            self.post(action, {'ticket': restored['ticket']}, 400)
        self.helper.assert_not_called()
        self.extend(fresh, [self.earlier(1)] + self.rows[:2], platform='QQ')

    def test_expired_revisions_never_call_the_native_helper(self):
        with patch('mac_sessions.time') as clock:
            clock.monotonic.return_value = 100
            current = self.read(self.listed('WeChat'))
            revised = self.extend(current, [self.earlier(1)] + self.rows[:2])
            clock.monotonic.return_value += mac_sessions.TTL
            self.helper.reset_mock()
            for action in ('sessions/extend', 'sessions/undo'):
                error = self.post(action, {'ticket': revised['ticket']}, 400)
                self.assertEqual(error['code'], 'session_expired')
            self.helper.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_limit_allows_undo_and_a_different_twentieth_screen(self):
        current = self.read(self.listed('WeChat'))
        rows = self.rows[:3]
        for step in range(1, 20):
            older = self.earlier(step)
            current = self.extend(current, [older] + rows[:2])
            rows.insert(0, older)
        self.check_preview(current, screens=20, count=22, overlap=38, skipped=2)
        self.helper.reset_mock()
        self.post('sessions/extend', {'ticket': current['ticket']}, 400)
        self.helper.assert_not_called()
        restored = self.undo(current)
        self.check_preview(restored, screens=19, count=21, overlap=36, skipped=2)
        replacement = self.extend(restored, [self.earlier(21)] + rows[1:3])
        self.check_preview(replacement, screens=20, count=22, overlap=38, skipped=2)

    def test_cumulative_record_limit_does_not_replace_the_ticket(self):
        current = self.read(self.listed('WeChat'))
        # 7,998 earlier rows plus 3 retained rows exceed the merged record limit.
        many = [self.earlier(i) for i in range(7998, 0, -1)]
        self.extend(current, many + self.rows[:2], status=400)
        valid = self.extend(current, many[1:] + self.rows[:2])
        self.check_preview(valid, screens=2, count=8000, overlap=2, skipped=2)

    def test_cumulative_byte_limit_preserves_the_last_accepted_screen(self):
        # Each helper response stays below 4 MiB. Three 3 MB additions together
        # exceed 8 MiB in UTF-8 while remaining well below the row limit.
        current = self.read(self.listed('WeChat'))
        seam = self.rows[:2]
        for start in (36, 72, 108):
            block = [dict(self.earlier(i), text=f'旧屏合成文字{i}' + '录' * 28500)
                     for i in range(start, start - 36, -1)]
            if start == 108:
                self.extend(current, block + seam, status=400)
            else:
                current = self.extend(current, block + seam)
                seam = block[:2]
        valid = self.extend(current, [self.earlier(73)] + seam)
        self.check_preview(valid, screens=4, count=76, overlap=6, skipped=2)
