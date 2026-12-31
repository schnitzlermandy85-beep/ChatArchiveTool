"""Synthetic exports only: no client, account, model or network required."""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

from analysis_input import iter_analysis_input
from core import bundle, Cancelled
from local_sessions import LocalSessions
from wechat_adapter import bundle_wechat
from wechat_native import preview_participants


QQ = {'id': 1, 'timestamp': 1790820000, 'sender': {'uid': 'hidden-id', 'name': 'SENDER'},
      'content': {'elements': [{'type': 'text', 'data': {'text': 'SECRET'}}]}}
QQ_CHAT = {'chatInfo': {'name': '同事', 'chatType': 1}, 'messages': [QQ]}
CHUNK = {'chatInfo': {'name': '小组', 'chatType': 2},
         'chunked': {'chunks': [{'relativePath': 'pages/1.jsonl', 'count': 1}]}}
WX = {'exporter_version': 'fixture', 'chat_name': '微信朋友', 'chat_type': 'private',
      'message_count': 1, 'messages': [{'local_id': 1, 'type_code': 1, 'time': '2026-10-01 10:00:00',
      'sender': 'SENDER', 'is_self': False, 'sender_username': 'hidden-id', 'content': 'SECRET'}]}
TXT = '\ufeff·SENDER\r\n2026年10月8日 08:30\r\nSECRET\r\n\r\n·乙\r\n2026年10月8日 08:33\r\n谢谢'
ARCHIVE = {'format': 'chatarchive/1', 'platform': 'WeChat', 'messageCount': 1,
           'chat': {'name': '旧档案', 'type': 'group'}}
ROW = dict(QQ, parts=[], analysisText='SECRET', text='SECRET')


class LocalSessionsTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.base / 'exports'
        self.root.mkdir()
        self.picker = LocalSessions()

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((data if isinstance(data, str) else json.dumps(data)).encode())
        return path

    def package(self, name, members):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
            for key, value in members.items():
                archive.writestr(key, value if isinstance(value, str) else json.dumps(value))
        return path

    def scan(self):
        with patch('socket.socket', side_effect=AssertionError('must stay offline')):
            rows = self.picker.scan(str(self.root))
        public = json.dumps(rows, ensure_ascii=False)
        for secret in ('SENDER', 'SECRET', 'hidden-id', str(self.base), '"path"', '"messages"'):
            self.assertNotIn(secret, public)
        return rows

    def test_nested_sources_can_be_handed_to_existing_importers(self):
        self.write('qq/data/2026-12/同事.json', QQ_CHAT)
        self.write('qq/data/2026-12/group/manifest.json', CHUNK)
        self.write('qq/data/2026-12/group/pages/1.jsonl', QQ)
        self.write('wechat/output/session/chat_full_parsed.json', WX)
        self.write('合并转发/聊天记录.txt', TXT)
        self.write('unified/manifest.json', ARCHIVE)
        self.write('unified/messages.jsonl', ROW)
        self.write('unified/source-native/1/聊天记录.txt', TXT)
        self.write('unified/resources/chat.json', QQ_CHAT)
        self.write('not-a-chat.txt', 'random string')
        rows = self.scan()
        self.assertEqual(len(rows), 5)
        expected = {'小组': ('QQ', '群聊', 'qq', 1), '同事': ('QQ', '私聊', 'qq', 1),
                    '微信朋友': ('WeChat', '私聊', 'wechat-json', 1),
                    '合并转发': ('WeChat', '待确认', 'wechat-native', 2),
                    '旧档案': ('WeChat', '群聊', 'archive', 1)}
        self.assertEqual({r['name']: (r['platform'], r['kind'], r['sourceKind'], r['count'])
                          for r in rows}, expected)
        for i, row in enumerate(rows):
            item = self.picker.resolve(row['id'])
            source = Path(item['path'])
            self.assertTrue(source.is_relative_to(self.root))
            self.assertEqual(item['kind'], row['sourceKind'])
            dest = self.base / str(i)
            if item['kind'] == 'qq':
                bundle(source, None, dest, transcribe=False, log=lambda _: None)
            elif item['kind'].startswith('wechat-'):
                bundle_wechat(source, dest, transcribe=False, log=lambda _: None)
            else:
                self.assertEqual(source, self.root / 'unified')
                dest = source
            _, messages, _ = iter_analysis_input(dest)
            self.assertEqual(len(list(messages)), row['count'])

    def test_zip_formats_no_extraction_or_reading_attachments(self):
        self.package('qq.zip', {'folder/manifest.json': CHUNK, 'folder/pages/1.jsonl': QQ})
        self.package('old.zip', {'manifest.json': ARCHIVE, 'messages.jsonl': ROW})
        self.package('微信原生.zip', {'nested/聊天记录.txt': TXT, 'media/a.jpg': 'never opened'})
        self.package('unsafe.zip', {'../escape': TXT, '聊天记录.txt': TXT})
        self.write('bad.zip', 'broken')
        self.write('bad.json', '{')
        original = zipfile.ZipFile.open
        def guard(archive, member, *args, **kwargs):
            self.assertFalse(getattr(member, 'filename', member).endswith(('.jpg', '.jsonl')))
            return original(archive, member, *args, **kwargs)
        with patch.object(zipfile.ZipFile, 'open', guard), patch.object(
                zipfile.ZipFile, 'extract', side_effect=AssertionError('no extraction')):
            rows = self.scan()
        self.assertEqual({r['name']: r['sourceKind'] for r in rows},
                         {'小组': 'qq', '旧档案': 'archive', '微信原生': 'wechat-native'})
        for row in rows:
            self.assertIn('ZIP', row['format'])
            src = self.picker.resolve(row['id'])['path']
            if row['sourceKind'] == 'wechat-native':
                self.assertEqual(preview_participants(src)['messageCount'], 2)
            else:
                self.assertEqual(len(list(iter_analysis_input(src)[1])), 1)

    def test_replacements_rescans_and_clear_invalidate_selection(self):
        original = self.write('one.json', QQ_CHAT)
        old = self.scan()[0]['id']
        key = self.scan()[0]['id']
        for invalid in (old, '', [], str(original), None):
            with self.assertRaisesRegex(ValueError, '重新扫描'):
                self.picker.resolve(invalid)
        self.write('new.json', QQ_CHAT).replace(original)
        with self.assertRaisesRegex(ValueError, '重新扫描'):
            self.picker.resolve(key)
        key = self.scan()[0]['id']
        self.picker.clear()
        with self.assertRaises(ValueError):
            self.picker.resolve(key)

    def test_dependent_file_change_invalidates_folder_and_batch(self):
        self.write('qce/manifest.json', CHUNK)
        part = self.write('qce/pages/1.jsonl', QQ)
        self.write('wx/聊天记录.txt', '索引')
        self.write('wx/batches/0001/聊天记录.txt', TXT)
        second = self.write('wx/batches/0002/聊天记录.txt', TXT)
        rows = self.scan()
        self.assertEqual(len(rows), 2)
        for row in rows:
            source = self.picker.resolve(row['id'])
            self.assertTrue(Path(source['path']).is_dir())
        second.unlink()
        part.write_bytes(b'')
        for row in rows:
            with self.assertRaises(ValueError):
                self.picker.resolve(row['id'])

    def test_incomplete_manifests_never_offer_partial_sessions(self):
        self.write('damaged/manifest.json', '{')
        self.write('damaged/rows/1.jsonl', QQ)
        self.write('missing/manifest.json', {'chunked': {'chunks': [
            {'relativePath': 'part1.jsonl'}, {'relativePath': 'part2.jsonl'}]}})
        self.write('missing/part1.jsonl', QQ)
        self.write('other/manifest.json', {'project': 'unrelated'})
        self.write('other/export.jsonl', QQ)
        self.write('single/messages.jsonl', ROW)
        rows = self.scan()
        self.assertEqual({r['name'] for r in rows}, {'export', 'single'})
        key = next(r['id'] for r in rows if r['name'] == 'single')
        self.write('single/manifest.json', ARCHIVE)
        with self.assertRaises(ValueError):
            self.picker.resolve(key)

    def test_chunk_manifest_is_not_shadowed_by_adjacent_messages(self):
        manifest = self.write('qce/manifest.json', CHUNK)
        self.write('qce/pages/1.jsonl', QQ)
        self.write('qce/messages.jsonl', dict(QQ, id=42))
        row, = self.scan()
        selected = self.picker.resolve(row['id'])
        self.assertEqual(Path(selected['path']), manifest)
        self.assertTrue(selected['groupChat'])
        self.assertEqual(str(next(iter_analysis_input(selected['path'])[1])['id']), '1')

    @unittest.skipIf(os.name == 'nt', 'symlinks may require developer mode')
    def test_no_symlink_to_another_folder_or_chunk_on_resolve(self):
        self.write('session/chat.json', QQ_CHAT)
        key = self.scan()[0]['id']
        (self.root / 'session').rename(self.base / 'moved')
        (self.root / 'session').symlink_to(self.base / 'moved', target_is_directory=True)
        with self.assertRaisesRegex(ValueError, '重新扫描'):
            self.picker.resolve(key)
        self.write('qq/manifest.json', CHUNK)
        (self.root / 'qq/pages').symlink_to(self.base / 'moved', target_is_directory=True)
        (self.base / 'moved/1.jsonl').write_bytes(json.dumps(QQ).encode())
        self.assertEqual(self.scan(), [])

    def test_no_private_directories_links_or_unrelated_files(self):
        path = self.write('ordinary/chat.json', QQ_CHAT)
        for folder in ('db_storage', 'FileStorage', '.hidden', 'nt_qq', 'xwechat_files'):
            self.write(folder + '/private.json', QQ_CHAT)
        self.write('chat.db', QQ_CHAT)
        self.write('bad/manifest.json', {'chunked': {'chunks': [{'relativePath': '../escape.jsonl'}]}})
        if os.name != 'nt':
            (self.root / 'hard.json').hardlink_to(path)
            (self.root / 'link.json').symlink_to(path)
            (self.root / 'out').symlink_to(self.base, target_is_directory=True)
            os.mkfifo(self.root / 'pipe.jsonl')
        self.assertEqual(len(self.scan()), 1)
        for invalid in ('', '.', '//server/folder', r'\\server\share', path, path.anchor, self.root/'nt_qq'):
            with self.assertRaises(ValueError):
                self.picker.scan(invalid)
        with patch('file_intake._local_volume', return_value=False), self.assertRaises(ValueError):
            self.picker.scan(self.root)

    def test_limits_cancellation_and_partial_header(self):
        self.write('qq.json', {**QQ_CHAT, 'messages': [QQ] * 3000})
        row = self.scan()[0]
        self.assertEqual(row['kind'], '私聊')
        self.assertIsNone(row['count'])
        self.write('wx.txt', TXT)
        with patch('local_sessions.MAX_SESSIONS', 1):
            self.assertEqual(len(self.scan()), 1)
            self.assertTrue(self.picker.truncated)
        with patch('local_sessions.MAX_ENTRIES', 0):
            self.assertEqual(self.scan(), [])
            self.assertTrue(self.picker.truncated)
        event = threading.Event()
        event.set()
        with self.assertRaises(Cancelled):
            self.picker.scan(self.root, event)
        with patch.object(event, 'is_set', side_effect=[False, False, False, True]), self.assertRaises(Cancelled):
            self.picker.scan(self.root, event)
        self.assertEqual(len(self.scan()), 2)
        self.assertFalse(self.picker.truncated)


if __name__ == '__main__':
    unittest.main()
