"""Synthetic source snapshots only. No real clients, user data or network."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from local_sessions import LocalSessions, REVIEW_TTL_SECONDS


MESSAGE = {'id': 1, 'sender': {'uid': 'PRIVATE'}, 'content': {'elements': []}}
QQ = {'chatInfo': {'type': 'private'}, 'messages': [MESSAGE]}
UNIFIED = {'format': 'chatarchive/1', 'platform': 'QQ', 'messageCount': 1}
TRANSCRIPT = '·合成甲\n2026年10月8日 08:30\nPRIVATE\n'


class SourceReviewTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.picker = LocalSessions()

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((value if isinstance(value, str) else json.dumps(value)).encode())
        return path

    def select(self, folder):
        row, = self.picker.scan(folder)
        self.assertNotIn('sourceReview', row)
        info = self.picker.resolve(row['id'])
        key = info['sourceReview']
        self.assertRegex(key, r'^[A-Za-z0-9_-]{24,}$')
        self.assertNotEqual(key, row['id'])
        self.assertEqual(self.picker.resolve(row['id']), info)
        return row['id'], key, Path(info['path'])

    def expired(self, key, path):
        with self.assertRaisesRegex(ValueError, '重新扫描') as error:
            self.picker.check_review(key, path)
        self.assertNotIn(str(self.root), str(error.exception))
        self.assertNotIn('PRIVATE', str(error.exception))

    def test_clear_and_rescan_keep_independent_page_choices_without_reading_content(self):
        self.write('PRIVATE/one.json', QQ)
        row_id, first, path = self.select(self.root)
        self.picker.clear()
        with self.assertRaises(ValueError):
            self.picker.resolve(row_id)
        _, second, _ = self.select(self.root)
        self.assertNotEqual(first, second)
        self.picker.clear()
        original = Path.open

        def forbid_message_read(target, *args, **kwargs):
            if target.is_relative_to(self.root):
                self.fail('review must not reopen messages')
            return original(target, *args, **kwargs)

        with patch.object(Path, 'open', forbid_message_read):
            for key in (first, second, first):
                self.assertIsNone(self.picker.check_review(key, str(path)))
        with self.assertRaises(ValueError):
            LocalSessions().check_review(first, path)

    def test_key_is_bound_to_exact_source_without_probing_another_path(self):
        original = self.write('PRIVATE.json', QQ)
        row_id, key, _ = self.select(self.root)
        other = self.write('unrelated.json', QQ)
        with patch('local_sessions._same_source', side_effect=AssertionError('mismatched source')):
            for invalid in ('', None, row_id, {}, [], str(original)):
                self.expired(invalid, original)
            for path in (other, None, [], original.name, str(original) + ' ', 'unused/../PRIVATE.json'):
                self.expired(key, path)
        self.assertIsNone(self.picker.check_review(key, original))

    def test_same_size_replacement_after_choice_invalidates_only_the_changed_source(self):
        self.write('one/a.json', QQ)
        self.write('two/b.json', QQ)
        _, key, path = self.select(self.root / 'one')
        _, other, second = self.select(self.root / 'two')
        before = path.stat()
        replacement = self.write('replacement.json', QQ)
        os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
        replacement.replace(path)
        self.expired(key, path)
        self.assertIsNone(self.picker.check_review(other, second))

    def test_check_all_qce_chunks_but_allow_output_next_to_the_source(self):
        parts = [{'relativePath': f'pages/{i}.jsonl'} for i in range(2)]
        self.write('manifest.json', {'chunked': {'chunks': parts}})
        for i, part in enumerate(parts):
            self.write(part['relativePath'], dict(MESSAGE, id=i))
        _, key, path = self.select(self.root)
        self.assertEqual(path, self.root)
        self.picker.clear()
        self.write('.temporary-export/report.txt', 'output')
        self.assertIsNone(self.picker.check_review(key, path))
        (self.root / '.temporary-export').rename(self.root / 'output')
        self.assertIsNone(self.picker.check_review(key, path))
        self.write('pages/1.jsonl', dict(MESSAGE, id=12345))
        self.expired(key, path)
        _, key, path = self.select(self.root)
        self.write('messages.jsonl', MESSAGE)
        self.expired(key, path)

    def test_new_manifest_and_archive_data_changes_still_invalidate(self):
        self.write('messages.jsonl', dict(MESSAGE, analysisText='PRIVATE', parts=[]))
        _, key, path = self.select(self.root)
        self.write('output/report.txt', 'output')
        self.assertIsNone(self.picker.check_review(key, path))
        self.write('manifest.json', UNIFIED)
        self.expired(key, path)
        _, key, path = self.select(self.root)
        self.assertEqual(path, self.root)
        (path / '.report-stage').mkdir()
        self.assertIsNone(self.picker.check_review(key, path))
        self.write('messages.jsonl', dict(MESSAGE, analysisText='changed contents', parts=[]))
        self.expired(key, path)

    def test_new_wechat_batches_are_not_treated_as_unrelated_output(self):
        self.write('batches/0001/聊天记录.txt', TRANSCRIPT)
        _, key, path = self.select(self.root)
        (path / 'output').mkdir()
        self.assertIsNone(self.picker.check_review(key, path))
        self.write('batches/0002/聊天记录.txt', TRANSCRIPT)
        self.expired(key, path)

    def test_expiry_is_fixed_even_if_a_page_checks_or_resolves_again(self):
        self.write('one.json', QQ)
        with patch('local_sessions.monotonic', return_value=100) as now:
            row_id, key, path = self.select(self.root)
            now.return_value += REVIEW_TTL_SECONDS - 1
            self.assertIsNone(self.picker.check_review(key, path))
            self.assertEqual(self.picker.resolve(row_id)['sourceReview'], key)
            now.return_value += 1
            self.expired(key, path)
            self.assertNotEqual(self.picker.resolve(row_id)['sourceReview'], key)

    def test_expiry_does_not_abandon_an_active_long_import_or_weaken_its_final_check(self):
        self.write('one.json', QQ)
        with patch('local_sessions.monotonic', return_value=100) as now:
            _, key, path = self.select(self.root)
            verify = self.picker.bind_review(key, path)
            now.return_value += REVIEW_TTL_SECONDS + 1
            self.expired(key, path)
            with self.assertRaisesRegex(ValueError, '重新扫描'):
                self.picker.bind_review(key, path)
            verify()
            self.write('one.json', dict(QQ, edited=True))
            with self.assertRaisesRegex(ValueError, '重新扫描'):
                verify()

    def test_shutdown_clears_both_reviewed_choices_and_the_candidate_list(self):
        self.write('one.json', QQ)
        row, key, path = self.select(self.root)
        self.picker.clear(reviews=True)
        self.expired(key, path)
        with self.assertRaisesRegex(ValueError, '重新扫描'):
            self.picker.resolve(row)

    def test_oldest_review_evicted_by_count_or_snapshot_budget(self):
        self.write('one.json', QQ)
        for limit in ('MAX_REVIEWS', 'MAX_REVIEW_STAMPS'):
            with self.subTest(limit=limit), patch('local_sessions.' + limit, 2):
                self.picker = LocalSessions()
                _, first, path = self.select(self.root)
                _, second, _ = self.select(self.root)
                _, third, _ = self.select(self.root)
                self.expired(first, path)
                for key in (second, third):
                    self.assertIsNone(self.picker.check_review(key, path))
