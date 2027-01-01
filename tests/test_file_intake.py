"""Synthetic exports only. No client accounts, network or archive extraction."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from analysis_input import iter_analysis_input
from file_intake import FileIntake, MAX_DROP_BYTES
from local_sessions import LocalSessions


QQ = {'id': 1, 'sender': {'uid': 'test'}, 'timestamp': 1790820000,
      'content': {'elements': [{'type': 'text', 'data': {'text': 'PRIVATE'}}]}}
WX = {'exporter_version': 'test', 'messages': [{'local_id': 1, 'sender_username': 'user'}]}
TXT = '\ufeff·示例甲\r\n2026年10月8日 08:30\r\nPRIVATE\r\n'.encode()
CHAT = {'format': 'chatarchive/1', 'platform': 'WeChat', 'messageCount': 1}
CHUNKS = {'chunked': {'format': 'jsonl', 'chunks': [{'relativePath': 'rows/one.jsonl', 'count': 1}]}}


def packaged(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return stream.getvalue()


class FileIntakeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.intake = FileIntake()
        self.addCleanup(self.intake.close)

    def check(self, data, platform, kind, *, group=False):
        expected = {'platform', 'kind', 'name', 'path'}
        if group:
            expected.add('groupChat')
            self.assertIs(data.get('groupChat'), True)
        self.assertEqual(set(data), expected)
        self.assertTrue(Path(data['path']).is_absolute())
        self.assertEqual(data['name'], Path(data['path']).name)
        self.assertEqual((data['platform'], data['kind']), (platform, kind))
        self.assertNotIn('PRIVATE', json.dumps(data))
        return Path(data['path'])

    def receive(self, name, payload):
        return self.intake.receive(io.BytesIO(payload), len(payload), name)

    def test_content_rules_take_priority_over_file_names(self):
        for name, data, platform, kind in (
            ('chat_full_parsed.json', json.dumps({'messages': [QQ]}).encode(), 'QQ', 'qq'),
            ('微信.JSONL', b'\xef\xbb\xbf\n' + json.dumps(QQ).encode(), 'QQ', 'qq'),
            ('QQ.json', json.dumps(WX).encode(), 'WeChat', 'wechat-json'),
            ('other.txt', TXT, 'WeChat', 'wechat-native'),
            ('聊天记录.txt', b'not a chat', 'unknown', 'unknown'),
            ('chat_full_parsed.json', b'{}', 'unknown', 'unknown'),
            ('QQ.json', b'{"messages":[{"id":2}]}', 'unknown', 'unknown'),
            ('weixin.zip', packaged({'image.jpg': b'only media'}), 'unknown', 'unknown'),
        ):
            with self.subTest(name=name):
                self.check(self.receive(name, data), platform, kind)

    def test_large_json_reads_a_bounded_header(self):
        for doc, platform, kind in (
            ({'messages': [QQ]*50}, 'QQ', 'qq'),
            ({'exporter_version': 'test', 'messages': WX['messages']*50}, 'WeChat', 'wechat-json'),
            ({'messages': WX['messages']*50, 'exporter_version': 'test'}, 'WeChat', 'wechat-json'),
            ({'comment': 'messages fake exporter_version', 'nested': WX, 'messages': [QQ]*50}, 'QQ', 'qq'),
        ):
            path = self.root / 'file.json'
            path.write_text(json.dumps(doc, indent=2), encoding='utf-8')
            with patch('file_intake._READ_SIZE', 640):
                self.check(self.intake.inspect(path), platform, kind)

    def test_local_and_zipped_chunk_export(self):
        files = {'manifest.json': json.dumps(CHUNKS), 'rows/one.jsonl': json.dumps(QQ)}
        (self.root / 'rows').mkdir()
        for name, data in files.items():
            (self.root / name).write_text(data, encoding='utf-8')
        self.check(self.intake.inspect(self.root), 'QQ', 'qq')
        self.check(self.intake.inspect(self.root / 'manifest.json'), 'QQ', 'qq')
        self.check(self.receive('msg.zip', packaged({'export/'+k: v for k,v in files.items()})), 'QQ', 'qq')
        with self.assertRaisesRegex(ValueError, '目录'):
            self.receive('manifest.json', json.dumps(CHUNKS).encode())
        with self.assertRaisesRegex(ValueError, '缺少'):
            self.receive('export.zip', packaged({'manifest.json': json.dumps(CHUNKS)}))

    def test_group_hint_survives_picker_and_reinspection_for_all_qq_routes(self):
        metadata = {'chatInfo': {'name': '合成组', 'chatType': 2}}
        single = self.root / 'direct.json'
        single.write_text(json.dumps(dict(metadata, messages=[QQ])), encoding='utf-8')
        files = {'manifest.json': json.dumps(dict(CHUNKS, **metadata)), 'rows/one.jsonl': json.dumps(QQ)}
        folder = self.root / 'folder'
        (folder / 'rows').mkdir(parents=True)
        for name, data in files.items():
            (folder / name).write_text(data, encoding='utf-8')
        archive = self.root / 'group.zip'
        archive.write_bytes(packaged({'nested/' + k: v for k, v in files.items()}))
        self.check(self.intake.inspect(folder / 'manifest.json'), 'QQ', 'qq', group=True)
        picker = LocalSessions()
        rows = picker.scan(self.root)
        self.assertEqual(len(rows), 3)
        paths = set()
        for row in rows:
            self.assertEqual(row['kind'], '群聊')
            selected = picker.resolve(row['id'])
            self.assertIs(selected.get('groupChat'), True)
            path = self.check(self.intake.inspect(selected['path']), 'QQ', 'qq', group=True)
            paths.add(path)
            _, records, meta = iter_analysis_input(path)
            self.assertEqual(len(list(records)), 1)
            self.assertTrue(meta['isGroup'])
        self.assertEqual(paths, {single, folder, archive})

    def test_archive_and_wechat_directory_use_importer_metadata_rules(self):
        wx = self.root / 'chat_full_parsed.json'
        wx.write_text(json.dumps(dict(WX, chat_type='private', chat_username='room@chatroom')), encoding='utf-8')
        for source in (self.root, wx):
            self.check(self.intake.inspect(source), 'WeChat', 'wechat-json', group=True)
        folder = self.root / 'archive'
        folder.mkdir()
        files = {'manifest.json': json.dumps(dict(CHAT, chat={'type': 'private', 'peer': {'chatType': 2}})),
                 'messages.jsonl': json.dumps(dict(QQ, parts=[], analysisText='PRIVATE'))}
        for name, data in files.items():
            (folder / name).write_text(data, encoding='utf-8')
        for source in (folder, folder / 'manifest.json', folder / 'messages.jsonl'):
            self.check(self.intake.inspect(source), 'WeChat', 'archive', group=True)
        self.check(self.receive('archive.zip', packaged(files)), 'WeChat', 'archive', group=True)

    def test_group_preview_is_bounded_and_ignores_message_content_type(self):
        for metadata_first in (True, False):
            meta = {'chatInfo': {'type': 'group'}}
            body = {'messages': [QQ] * 200}
            doc = {**meta, **body} if metadata_first else {**body, **meta}
            with patch('file_intake._READ_SIZE', 640):
                self.check(self.receive('group.json', json.dumps(doc).encode()), 'QQ', 'qq', group=metadata_first)
        for first, group in ((dict(QQ, type=2), False), (dict(QQ, peer={'chatType': 2}), True)):
            self.check(self.receive('群聊.jsonl', json.dumps(first).encode()), 'QQ', 'qq', group=group)
            self.check(self.receive('群聊.json', json.dumps({'messages': [first]}).encode()), 'QQ', 'qq', group=group)
        invalid = dict(messages=[QQ], chatInfo='broken', isGroup=True)
        self.check(self.receive('broken.json', json.dumps(invalid).encode()), 'QQ', 'qq')
        unsupported = dict(messages=[{'id': 1}], isGroup=True)
        self.check(self.receive('unknown.json', json.dumps(unsupported).encode()), 'unknown', 'unknown')

    def test_zip_hint_uses_only_selected_manifest_and_never_opens_message_chunks(self):
        data = {'manifest.json': json.dumps(dict(CHUNKS, chatInfo={'type': 'group'})),
                'rows/one.jsonl': json.dumps(QQ), 'media/private.jpg': b'PRIVATE'}
        opened = []
        original = zipfile.ZipFile.open
        def observed(archive, member, *args, **kwargs):
            opened.append(getattr(member, 'filename', member))
            return original(archive, member, *args, **kwargs)
        payload = packaged(data)
        with patch.object(zipfile.ZipFile, 'open', observed):
            self.check(self.receive('drop.zip', payload), 'QQ', 'qq', group=True)
        self.assertEqual(opened, ['manifest.json'])
        with patch('file_intake.MAX_MANIFEST_BYTES', 32), self.assertRaisesRegex(ValueError, '清单过大'):
            self.receive('large.zip', payload)
        (self.root / 'manifest.json').write_text(data['manifest.json'], encoding='utf-8')
        with patch('file_intake.MAX_MANIFEST_BYTES', 32), self.assertRaisesRegex(ValueError, '清单过大'):
            self.intake.inspect(self.root)
        mixed = packaged({**data, '聊天记录.txt': TXT})
        self.check(self.receive('mixed.zip', mixed), 'unknown', 'unknown')
        invalid = {**data, 'manifest.json': json.dumps(dict(CHUNKS, chatInfo=[], groupCode='123'))}
        self.check(self.receive('malformed.zip', packaged(invalid)), 'QQ', 'qq')

    def test_archive_manifest_routes_back_to_its_folder(self):
        files = {'manifest.json': json.dumps(CHAT),
                 'messages.jsonl': json.dumps(dict(QQ, parts=[], analysisText='PRIVATE'))}
        for name, data in files.items():
            (self.root / name).write_text(data, encoding='utf-8')
        for selected in (self.root, self.root / 'messages.jsonl', self.root / 'manifest.json'):
            found = self.check(self.intake.inspect(selected), 'WeChat', 'archive')
            self.assertEqual(found, self.root if selected.name == 'manifest.json' else selected)
        self.check(self.receive('unified.zip', packaged(files)), 'WeChat', 'archive')
        self.check(self.receive('messages.jsonl', files['messages.jsonl'].encode()), 'unknown', 'archive')

    def test_plain_and_batched_wechat_exports(self):
        for name in ('聊天记录.txt', 'export/聊天记录.txt', 'batches/0001/聊天记录.txt'):
            folder = self.root / name.split('/')[0].replace('.txt','')
            path = folder / name
            path.parent.mkdir(parents=True)
            path.write_bytes(TXT)
            files = {name: TXT}
            if name.startswith('batches'):
                (folder / '聊天记录.txt').write_text('仅索引', encoding='utf-8')
                files['聊天记录.txt'] = b'index'
            self.check(self.intake.inspect(folder), 'WeChat', 'wechat-native')
            self.check(self.receive('export.zip', packaged(files)), 'WeChat', 'wechat-native')
        (self.root / 'chat_full_parsed.json').write_text(json.dumps(WX), encoding='utf-8')
        self.check(self.intake.inspect(self.root), 'WeChat', 'wechat-json')

    def test_unsafe_or_broken_zip_removed_and_media_never_opened(self):
        good = packaged({'聊天记录.txt': TXT, 'media/private.jpg': b'private'})
        opened = []
        normal_open = zipfile.ZipFile.open

        def observed(z, name, *args, **kwargs):
            opened.append(getattr(name, 'filename', name))
            return normal_open(z, name, *args, **kwargs)

        with patch.object(zipfile.ZipFile, 'open', observed):
            file = self.check(self.receive('聊天.zip', good), 'WeChat', 'wechat-native')
        self.assertEqual(opened, ['聊天记录.txt'])
        for data in (b'bad', packaged({'../escape': TXT}), packaged({'/absolute': TXT})):
            with self.assertRaises(ValueError):
                self.receive('bad.zip', data)
        self.assertEqual(list(file.parent.parent.glob('*/*')), [file])
        self.assertEqual(file.read_bytes(), good)

    def test_streaming_short_reads_do_not_consume_the_next_request(self):
        class Short(io.BytesIO):
            def read(self, size):
                if not 0 < size <= 256*1024:
                    raise AssertionError('unbounded read')
                return super().read(min(size, 1024))
        payload = TXT + b'a'*600000
        stream = Short(payload+b'extra')
        path = self.check(self.intake.receive(stream, len(payload), 'chat.txt'), 'WeChat', 'wechat-native')
        self.assertEqual(stream.read(5), b'extra')
        self.assertEqual(path.read_bytes(), payload)
        for length in (-1, 0, None, True, 1.5, MAX_DROP_BYTES+1, 20):
            with self.assertRaises(ValueError):
                self.intake.receive(io.BytesIO(b'a'), length, 'chat.txt')
        self.assertEqual(list(path.parent.parent.iterdir()), [path.parent])

    def test_rotates_only_staged_drops_and_cleans_up(self):
        original = self.root / 'chat.txt'
        original.write_bytes(TXT)
        self.assertFalse(self.intake.owns(original))
        paths = [Path(self.receive('chat.txt', TXT)['path']) for _ in range(3)]
        self.assertEqual(len(set(paths)), 3)
        self.assertFalse(paths[0].exists())
        for p in paths[1:]:
            self.assertTrue(p.is_file() and self.intake.owns(p))
            if os.name != 'nt':
                self.assertEqual(p.parent.stat().st_mode & 0o077, 0)
        self.intake.close()
        self.assertFalse(paths[2].parent.parent.exists())
        self.assertEqual(original.read_bytes(), TXT)
        with self.assertRaises(ValueError):
            self.receive('chat.txt', TXT)

    def test_rejects_device_paths_remote_mounts_and_traversal(self):
        for name in ('../chat.txt', 'folder/chat.json', r'C:\foo.txt', r'..\chat.txt',
                     'a.txt:stream.txt', 'NUL.txt', 'aux.json', '', None, 'x\x00.json', 'a.exe', 'a'*300+'.txt'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.receive(name, TXT)
        for path in ('', None, '../chat.txt', r'\\server\chat.txt', '//server/share/file.zip',
                     r'\\?\UNC\host\share\f.txt', 'smb://server/file.txt', 'https://example.invalid/a.txt'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.intake.inspect(path)
        with patch('file_intake._local_volume', return_value=False), self.assertRaisesRegex(ValueError,'本机'):
            self.intake.inspect(self.root)
        if os.name != 'nt':
            source = self.root / 'real.txt'
            source.write_bytes(TXT)
            shadow = self.root / 'link.txt'
            shadow.symlink_to(source)
            with self.assertRaisesRegex(ValueError, '链接'):
                self.intake.inspect(shadow)
