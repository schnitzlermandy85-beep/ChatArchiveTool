"""Synthetic QQ exports only. No running QCE process, login or model is needed."""
import io
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import patch
import urllib.response
import zipfile

from test_core import test_directory
from core import Cancelled, QCE, QCEError, bundle
from relationship import inspect_archive, prepare_analysis


def quiet(_):
    pass


def records():
    return [
        {'id': 1, 'time': '2026-10-01T10:00:00+08:00', 'sender': {'uid': 'a', 'name': '示例甲'},
         'content': {'elements': [
             {'type': 'text', 'data': {'text': '你好'}},
             {'type': 'text', 'data': {'text': '😊'}},
             {'type': 'reply', 'data': {'content': '隐藏的引用内容'}},
             {'type': 'image', 'data': {'filename': 'private.png', 'url': 'https://example.test/private'}}]}},
        {'id': 2, 'timestamp': 1790820060, 'sender': {'uid': 'b', 'nickname': '示例乙'},
         'content': {'elements': [{'type': 'audio', 'data': {'transcript': '谢谢你'}}]},
         'voiceTranscription': {'text': '谢谢你', 'status': '完成'}},
        {'id': 3, 'timestamp': 1790820120000, 'sender': {'uid': 'a', 'name': '示例甲'},
         'content': {'elements': [{'type': 'voice'}, {'type': 'image', 'data': {'subType': 'sticker'}}]}},
    ]


class MessageArchiveTests(unittest.TestCase):
    def test_structured_exports_without_media_round_trip_and_remain_analyzable(self):
        with test_directory() as folder, patch('core.Transcriber') as transcriber, \
                patch('socket.socket', side_effect=AssertionError('must stay offline')):
            root = Path(folder)
            chat = {'type': 'private', 'selfUid': 'a'}
            single = root / 'qq.json'
            single.write_text(json.dumps({'messages': records(), 'chatInfo': chat}), encoding='utf-8')
            lines = root / 'qq.jsonl'
            lines.write_text('\n'.join(map(json.dumps, records())), encoding='utf-8')
            chunks = root / 'chunks'
            chunks.mkdir()
            manifest = {'chatInfo': chat, 'statistics': {'totalMessages': 3},
                        'chunked': {'chunks': [{'relativePath': 'part.jsonl', 'count': 3}]}}
            (chunks / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
            (chunks / 'part.jsonl').write_bytes(lines.read_bytes())
            archive = root / 'qq.zip'
            with zipfile.ZipFile(archive, 'w') as z:
                for entry in chunks.iterdir():
                    z.write(entry, 'qce/' + entry.name)
                z.writestr('resources/private.png', b'not imported')

            for index, source in enumerate([single, lines, chunks, archive]):
                with self.subTest(source=source.name):
                    out = root / str(index)
                    summary = bundle(source, '' if index % 2 else None, out, log=quiet)
                    self.assertEqual(summary, json.loads((out / 'manifest.json').read_bytes()))
                    self.assertFalse(summary['mediaProvided'])
                    self.assertIn('未提供媒体 ZIP', summary['warnings'][0])
                    self.assertEqual(summary['messageCount'], 3)
                    self.assertEqual(summary['voiceTranscription'], {'完成': 1, '缺失音频': 1})
                    self.assertEqual(summary['media']['missing_audio'], 2)
                    self.assertEqual(summary['media']['missing_sticker'], 1)
                    self.assertFalse((out / 'resources').exists())
                    self.assertIn('data/messages-00000.js', (out / 'index.html').read_text(encoding='utf-8'))
                    self.assertIn('谢谢你', (out / 'data/messages-00000.js').read_text(encoding='utf-8'))
                    attachments = json.loads((out / 'media-manifest.json').read_bytes())
                    self.assertEqual(len(attachments), 4)
                    self.assertTrue(all(not a['available'] and a['path'] is None for a in attachments))
                    raw = (out / 'messages.jsonl').read_text(encoding='utf-8')
                    self.assertNotIn('private.png', raw)
                    self.assertNotIn('隐藏的引用内容', raw)
                    imported = [json.loads(row) for row in raw.splitlines()]
                    self.assertEqual([m['timestamp'] for m in imported], [1790820000000, 1790820060000, 1790820120000])
                    self.assertEqual([m['analysisText'] for m in imported], ['你好😊', '谢谢你', ''])
                    self.assertEqual(imported[0]['emoji'], ['😊'])
                    if source != lines:
                        self.assertTrue(imported[0]['sender']['isSelf'])
                    job = prepare_analysis(out, 'friend', {'mode': 'local', 'selfId': 'a'})
                    self.assertEqual(job['preview']['stats']['textMessageCount'], 2)
            transcriber.assert_not_called()

    def test_groups_missing_media_and_invalid_or_cancelled_imports(self):
        with test_directory() as folder:
            root = Path(folder)
            source = root / 'qq.json'
            source.write_text(json.dumps({'chatInfo': {'chatType': 2}, 'messages': records()}), encoding='utf-8')
            result = bundle(source, None, root / 'group', log=quiet)
            self.assertFalse(result['analysisEligible'])
            self.assertTrue(inspect_archive(root / 'group')['quality']['isGroup'])
            with self.assertRaisesRegex(ValueError, '独立'):
                bundle(source, None, root, log=quiet)
            stop = threading.Event()
            stop.set()
            with self.assertRaises(Cancelled):
                bundle(source, None, root / 'invalid', log=quiet, stop=stop)
            for rows in ([], [records()[0]] * 2):
                source.write_text(json.dumps({'messages': rows}), encoding='utf-8')
                with self.assertRaises(ValueError):
                    bundle(source, None, root / 'invalid', log=quiet)
            self.assertFalse((root / 'invalid' / 'manifest.json').exists())

    def test_qce_can_skip_the_media_task_or_keep_the_existing_pair(self):
        with test_directory() as folder:
            root = Path(folder)
            source, media = root / 'data.json', root / 'media.zip'
            source.touch()
            media.touch()
            responses = [{'taskId': 'first'}, {'status': 'completed', 'filePath': str(source)},
                         {'taskId': 'second'}, {'status': 'completed', 'filePath': str(media)}]
            client = QCE()
            args = ({'chatType': 1, 'peerUid': 'synthetic'}, root, {'startTime': 1}, quiet, threading.Event())
            with patch.object(client, 'request', side_effect=responses) as call:
                self.assertEqual(client.export(*args, messages_only=True), [source, None])
                self.assertEqual(call.call_count, 2)
                route, body = call.call_args_list[0].args
                self.assertEqual((route, body['format']), ('/api/messages/export', 'JSON'))
                self.assertTrue(body['options']['skipFileDownload'])
                self.assertFalse(body['options']['includeResourceLinks'])
            with patch.object(client, 'request', side_effect=responses) as call:
                self.assertEqual(client.export(*args), [source, media])
                self.assertEqual(call.call_count, 4)
                self.assertFalse(call.call_args_list[0].args[1]['options']['skipFileDownload'])
                self.assertEqual(call.call_args_list[2].args[1]['format'], 'STREAMING_ZIP')

    def test_qce_never_forwards_the_local_token_on_redirect(self):
        redirect = urllib.response.addinfourl(io.BytesIO(), {'location': 'http://127.0.0.1:5050/other'},
                                             'http://127.0.0.1:40653/health', 302)
        redirect.msg = 'Found'
        with patch('urllib.request.HTTPHandler.http_open', return_value=redirect) as transport:
            with self.assertRaisesRegex(QCEError, '重定向') as raised:
                QCE(token='synthetic-key').health()
            self.assertEqual(raised.exception.status, 302)
            self.assertNotIn('synthetic-key', str(raised.exception))
            transport.assert_called_once()
