"""Synthetic window selections. No client, permission or account is consulted."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
import unittest
from unittest.mock import patch
import weakref

import mac_sessions
from mac_sessions import ClientSessions, SessionExpired


def synthetic_window(command, platform, selected=None):
    if command == 'list':
        return {'ok': True, 'sessions': [{'id': 'ac' * 32, 'name': '合成会话', 'isGroup': False}]}
    if command == 'read':
        return {
            'ok': True, 'name': '合成会话', 'scope': 'visible',
            'messages': [
                {'sender': '示例甲', 'text': '山雀交接单', 'time': '2026-11-10T08:00:00+08:00'},
                {'sender': '示例乙', 'text': '收到', 'time': '2026-11-10T08:01:00+08:00'},
            ],
        }
    return {'ok': True, 'trusted': True, 'running': True, 'ticket': 'ignored', 'listingId': 'ignored'}


class ManualTimer:
    """Deliberately fire even a cancelled timer, simulating a queued callback."""

    def __init__(self, delay, callback, args):
        self.delay = delay
        self.fire = lambda: callback(*args)
        self.cancelled = False

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True


class SessionLifetimeTests(unittest.TestCase):
    def setUp(self):
        self.helper = self.enterContext(patch('mac_sessions._run', side_effect=synthetic_window))
        self.stop = Event()
        self.client = ClientSessions()
        self.addCleanup(self.client.clear)

    def listing(self):
        return self.client.query('list', {'platform': 'WeChat'}, self.stop)

    def read(self, listing):
        row, = listing['sessions']
        return self.client.query('read', {'platform': row['platform'], 'id': row['id']}, self.stop)

    def revise(self, preview, action='extend'):
        return self.client.revise(action, {'ticket': preview['ticket']}, self.stop)

    @staticmethod
    def earlier():
        data = synthetic_window('read', 'WeChat')
        data['messages'].insert(0, {'sender': '示例乙', 'text': '前一屏',
                                    'time': '2026-11-10T07:59:00+08:00'})
        return data

    def assert_cleared(self):
        # Inspect state directly so lazy expiration cannot make this assertion pass.
        self.assertIsNone(self.client.preview)
        self.assertIsNone(self.client.platform)
        self.assertFalse(self.client.items)
        self.assertIsNone(self.client._listing_id)
        self.assertIsNone(self.client._timer)
        self.assertEqual(self.client.deadline, 0)

    def test_real_daemon_timer_releases_the_selection_without_polling(self):
        listing = self.listing()
        with patch('mac_sessions.TTL', .25):
            self.read(listing)
        selection = weakref.ref(self.client.preview[1])
        timer = self.client._timer
        self.assertTrue(timer.daemon)
        timer.join(3)
        self.assertFalse(timer.is_alive())
        self.assert_cleared()
        self.assertIsNone(selection())

    def test_each_success_renews_the_deadline_but_back_and_status_do_not(self):
        with patch('mac_sessions.Timer', ManualTimer), patch('mac_sessions.time') as clock:
            clock.monotonic.return_value = 10
            listing = self.listing()
            self.assertEqual(listing['expiresInSeconds'], 600)
            self.assertRegex(listing['listingId'], r'^[A-Za-z0-9_-]{27}$')
            old_timer = self.client._timer
            clock.monotonic.return_value = 130
            preview = self.read(listing)
            self.assertEqual(preview['expiresInSeconds'], 600)
            self.assertNotIn('listingId', preview)
            self.assertTrue(old_timer.cancelled)
            timer = self.client._timer
            clock.monotonic.return_value = 610
            old_timer.fire()
            self.assertIs(self.client._timer, timer)
            self.client.check_ticket(preview['ticket'])
            for command in ('status', 'request'):
                status = self.client.query(command, {'platform': 'WeChat'}, self.stop)
                self.assertEqual(status, {'ok': True, 'trusted': True, 'running': True})
            self.client.discard(preview['ticket'])
            self.assertIsNone(self.client.preview)
            self.assertTrue(self.client.items)
            self.assertIs(self.client._timer, timer)
            timer.fire()  # An early wake-up waits only for the remaining time.
            self.assertEqual(self.client._timer.delay, 120)
            clock.monotonic.return_value = 730
            self.client._timer.fire()
            self.assert_cleared()

    def test_stale_read_and_close_cannot_invalidate_a_new_window(self):
        old = self.listing()
        current = self.listing()
        self.assertNotEqual(old['listingId'], current['listingId'])
        preview = self.read(current)
        self.helper.reset_mock()
        for row in (old['sessions'][0], dict(current['sessions'][0], platform='QQ'),
                    {'platform': 'WeChat', 'id': []}):
            with self.subTest(row=row), self.assertRaises(SessionExpired):
                self.read({'sessions': [row]})
        self.helper.assert_not_called()
        self.client.clear_listing(old['listingId'])
        self.client.clear_listing(preview['ticket'])
        for bad in (None, [], 'short', '!' * 27, 'a' * 28):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.client.clear_listing(bad)
        self.client.check_ticket(preview['ticket'])
        timer = self.client._timer
        self.client.clear_listing(current['listingId'])
        self.client.clear_listing(current['listingId'])
        self.assertTrue(timer.finished.is_set())
        self.assert_cleared()

    def test_helper_finishing_after_close_refresh_or_expiry_cannot_publish(self):
        for action in ('close', 'refresh', 'reread', 'expire', 'replace-list'):
            with self.subTest(action=action), patch('mac_sessions.time') as clock:
                clock.monotonic.return_value = 100
                listing = self.listing()
                started, release = Event(), Event()

                def delayed(*args):
                    if not started.is_set():
                        started.set()
                        if not release.wait(4):
                            raise TimeoutError('Session state was locked during a window read')
                    return synthetic_window(*args)

                current = None
                with patch('mac_sessions._run', side_effect=delayed), ThreadPoolExecutor(1) as pool:
                    if action == 'replace-list':
                        pending = pool.submit(self.listing)
                    else:
                        pending = pool.submit(self.read, listing)
                    try:
                        self.assertTrue(started.wait(2))
                        if action == 'close':
                            self.client.clear_listing(listing['listingId'])
                        elif action == 'expire':
                            clock.monotonic.return_value += mac_sessions.TTL
                            self.client.expire()
                        else:
                            current = self.read(listing if action == 'reread' else self.listing())
                    finally:
                        release.set()
                    with self.assertRaises(SessionExpired):
                        pending.result(timeout=2)
                if current:
                    self.client.check_ticket(current['ticket'])
                else:
                    self.assert_cleared()

    def test_concurrent_exports_consume_the_ticket_once(self):
        preview = self.read(self.listing())
        barrier = Barrier(2, timeout=3)

        def take(index):
            barrier.wait()
            try:
                return self.client.take({'ticket': preview['ticket'], 'selfIndex': index})
            except SessionExpired:
                return None

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(take, (0, 1)))
        self.assertEqual(results.count(None), 1)
        winner = next(i for i, item in enumerate(results) if item is not None)
        self.assertEqual(results[winner].self_name, preview['participants'][winner]['name'])
        self.assert_cleared()

    def test_inflight_extension_cannot_revive_or_overwrite_another_preview(self):
        for action in ('back', 'clear', 'reread', 'expire', 'take', 'extend', 'stop'):
            with self.subTest(action=action), patch('mac_sessions.time') as clock:
                clock.monotonic.return_value = 1
                self.stop.clear()
                listing = self.listing()
                preview = self.read(listing)
                entered, release = Event(), Event()

                def delayed(command, *args):
                    if command != 'extend':
                        return synthetic_window(command, *args)
                    if not entered.is_set():
                        entered.set()
                        if not release.wait(4):
                            raise TimeoutError('Window revision held the preview lock')
                    return self.earlier()

                current = None
                with patch('mac_sessions._run', side_effect=delayed), ThreadPoolExecutor(1) as pool:
                    future = pool.submit(self.revise, preview)
                    try:
                        self.assertTrue(entered.wait(2))
                        if action == 'back':
                            self.client.discard(preview['ticket'])
                        elif action == 'clear':
                            self.client.clear_listing(listing['listingId'])
                        elif action == 'reread':
                            current = self.read(listing)
                        elif action == 'expire':
                            clock.monotonic.return_value += mac_sessions.TTL
                        elif action == 'take':
                            saved = self.client.take({'ticket': preview['ticket'], 'groupChat': True})
                            self.assertTrue(saved.group)
                            self.assertEqual(len(saved.rows), 2)
                        elif action == 'extend':
                            current = self.revise(preview)
                        else:
                            self.stop.set()
                            current = preview
                    finally:
                        release.set()
                    error = mac_sessions.Cancelled if action == 'stop' else SessionExpired
                    with self.assertRaises(error):
                        future.result(timeout=2)
                if current:
                    self.client.check_ticket(current['ticket'])
                    self.assertEqual(len(self.client.preview[1].rows), current['count'])
                else:
                    self.assertIsNone(self.client.preview)

    def test_revision_deadlines_only_move_on_success_and_undo_releases_added_text(self):
        with patch('mac_sessions.Timer', ManualTimer), patch('mac_sessions.time') as clock:
            clock.monotonic.return_value = 10
            preview = self.read(self.listing())
            first_timer = self.client._timer
            original = self.client.preview[1].fingerprint
            self.helper.side_effect = None
            self.helper.return_value = dict(ok=False, code='ambiguous_window', error='敏感内容')
            clock.monotonic.return_value = 20
            refused = self.revise(preview)
            self.assertNotIn('敏感内容', str(refused))
            self.assertIn('主窗口', refused['error'])
            self.assertIs(self.client._timer, first_timer)
            self.assertEqual(self.client.deadline, 610)
            self.helper.return_value = self.earlier()
            updated = self.revise(preview)
            self.assertEqual(self.client.deadline, 620)
            added = weakref.ref(self.client.preview[1])
            self.assertNotEqual(added().fingerprint, original)
            self.helper.reset_mock()
            clock.monotonic.return_value = 121
            restored = self.revise(updated, 'undo')
            self.helper.assert_not_called()
            self.assertIsNone(added())
            self.assertEqual(self.client.deadline, 721)
            self.assertNotEqual(restored['ticket'], preview['ticket'])
            self.assertTrue(self.client.matches(restored['ticket'], original))
            self.client.discard(updated['ticket'])
            clock.monotonic.return_value = 621
            first_timer.fire()
            self.client.check_ticket(restored['ticket'])
            clock.monotonic.return_value = 721
            self.client._timer.fire()
            self.assert_cleared()

    def test_timer_start_failure_leaves_no_private_rows(self):
        listing = self.listing()
        with patch('mac_sessions.Timer') as timer:
            timer.return_value.start.side_effect = RuntimeError('cannot create a thread')
            with self.assertRaises(ValueError):
                self.read(listing)
        self.assert_cleared()
