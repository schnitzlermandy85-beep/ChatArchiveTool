"""Provenance must survive import without carrying contact or file metadata."""
import json
from pathlib import Path
import unittest
import zipfile

from analysis_input import iter_analysis_input
from relationship import _redactor, analyze_prepared, inspect_archive, prepare_analysis
from relationship_report import write_report
from test_core import test_directory as archive_directory
from wechat_native import bundle_native, preview_participants


class ArchiveScopeTests(unittest.TestCase):
    def make_archive(self, root, manifest, *, resolved=True):
        folder = Path(root) / 'PRIVATE_SOURCE'
        folder.mkdir()
        data = {
            'format': 'chatarchive/1', 'chat': {'type': 'private', 'name': 'PRIVATE_CONTACT'},
            'warnings': ['PRIVATE_WARNING'], 'messageCount': 3, 'sourcePath': str(folder),
            **manifest,
        }
        (folder / 'manifest.json').write_text(json.dumps(data), encoding='utf-8')
        messages = []
        for i, (name, text) in enumerate([('桦', '明天和合成昵称乙散步。'), ('合成昵称乙', '桦，好的。'), ('桦', '')]):
            messages.append({
                'id': f'PRIVATE_ID_{i}', 'time': '2026-10-03T18:40:00+08:00',
                'sender': {'name': name, 'isSelf': i != 1, 'uid': None,
                           'resolutionStatus': 'resolved' if resolved else 'unresolved_display_name'},
                'text': text, 'original': {'path': str(folder)},
                'parts': [{'type': 'text'}] if text else [{'type': 'image', 'path': 'PRIVATE_MEDIA'}],
            })
        (folder / 'messages.jsonl').write_text('\n'.join(map(json.dumps, messages)), encoding='utf-8')
        return folder

    def artifacts(self, folder, mode):
        prepared = prepare_analysis(folder, 'friend', {'mode': mode, 'customPrompt': '关注桦与合成昵称乙的安排'})
        preview = prepared['preview']
        report = analyze_prepared(prepared, log=lambda _: None)
        target = Path(write_report(report, folder.parent / 'output'))
        public = (target.parent / 'report-data.json').read_text(encoding='utf-8')
        html = target.read_text(encoding='utf-8')
        for secret in ('PRIVATE_', str(folder), '桦', '合成昵称乙', 'name:'):
            self.assertNotIn(secret, json.dumps(preview, ensure_ascii=False) + public + html)
        return preview, report, json.loads(public), html

    def test_confirmed_wechat_has_bounded_source_and_time_precision_across_outputs(self):
        flags = {'platform': 'WeChat', 'historyCompleteness': 'selected_messages_only',
                 'identitySource': 'user_confirmed_display_name', 'timestampPrecision': 'minute'}
        with archive_directory() as root:
            folder = self.make_archive(root, flags)
            archive = Path(root) / 'PRIVATE_ARCHIVE.zip'
            with zipfile.ZipFile(archive, 'w') as bundle:
                for file in folder.iterdir():
                    bundle.write(file, 'chat/' + file.name)
            for path, mode in ((folder, 'local'), (archive, 'ai')):
                with self.subTest(mode=mode):
                    inspection = inspect_archive(path)
                    preview, report, public, html = self.artifacts(path, mode)
                    for quality in (inspection['quality'], preview['quality'], public['quality']):
                        self.assertEqual({k: quality[k] for k in flags}, flags)
                    self.assertIn('同一分钟', html)
                    self.assertNotIn('>0 秒<', html)
                    self.assertEqual([p['name'] for p in public['participants']], ['我', '对方'])
                    notes = [inspection['quality']['warnings'], report['limitations'], html]
                    if mode == 'ai':
                        notes += [json.loads(preview['batches'][0]['payloadText'])['limitations'],
                                  json.loads(preview['synthesis']['payloadTemplate'])['limitations']]
                    for source in notes:
                        self.assertIn('选中的消息', str(source))
                        self.assertIn('手工确认', str(source))
                        self.assertIn('精确到分钟', str(source))

    def test_unresolved_wechat_identity_still_blocks_analysis(self):
        with archive_directory() as root:
            folder = self.make_archive(root, {'platform': 'WeChat', 'historyCompleteness': 'selected_messages_only'},
                                       resolved=False)
            self.assertEqual(inspect_archive(folder)['quality']['unresolvedSenders'], 3)
            with self.assertRaisesRegex(ValueError, '无法确认发送者'):
                prepare_analysis(folder, 'friend')

    def test_qq_without_media_keeps_counts_and_never_claims_attachment_content(self):
        with archive_directory() as root:
            folder = self.make_archive(root, {'platform': 'QQ', 'mediaProvided': False})
            preview, report, public, html = self.artifacts(folder, 'ai')
            self.assertFalse(public['quality']['mediaProvided'])
            self.assertEqual(public['stats']['typeCounts']['image'], 1)
            self.assertEqual(preview['coverage']['mediaOnlyMessageCount'], 1)
            self.assertEqual(public['sentiment']['total'], 2)
            for source in (inspect_archive(folder)['quality']['warnings'], report['limitations'], html,
                           json.loads(preview['payloadText'])['limitations']):
                self.assertIn('未提供媒体 ZIP', str(source))

    def test_unknown_provenance_flags_cannot_leak_freeform_metadata(self):
        with archive_directory() as root:
            folder = self.make_archive(root, dict.fromkeys(
                ('platform', 'timestampPrecision', 'mediaProvided', 'identitySource', 'historyCompleteness'),
                'PRIVATE_UNKNOWN'))
            _, _, meta = iter_analysis_input(folder)
            for key in ('timestampPrecision', 'identitySource', 'mediaProvided', 'historyCompleteness'):
                self.assertNotIn(key, meta)
            _, _, public, html = self.artifacts(folder, 'local')
            self.assertEqual(public['quality']['platform'], 'unknown')
            self.assertNotIn('未提供媒体 ZIP', html)

    def test_legacy_qq_archive_has_no_assumed_media_warning(self):
        with archive_directory() as root:
            folder = self.make_archive(root, {'platform': 'QQ'})
            _, _, public, html = self.artifacts(folder, 'local')
            self.assertNotIn('mediaProvided', public['quality'])
            self.assertNotIn('未提供媒体 ZIP', html)

    def test_initials_between_chinese_words_are_hidden_without_corrupting_english(self):
        redact, _ = _redactor([{'id': 'name:A', 'name': 'A'}], {'name:A': '我'})
        self.assertEqual(redact('请A确认，thanks at 8pm'), '请我确认，thanks at 8pm')

    def test_native_txt_preview_to_report(self):
        with archive_directory() as root:
            source = Path(root) / 'input' / 'PRIVATE_SOURCE.txt'
            source.parent.mkdir()
            source.write_text('·桦\n2026年12月2日 21:03\n合成昵称乙，好久不见！\n\n'
                              '·合成昵称乙\n2026年12月2日 21:03\n桦，今天好开心。\n\n'
                              '·桦\n2026年12月2日 21:04\n[图片] PRIVATE_BLOB.jpg\n', encoding='utf-8')
            choice = preview_participants(source)
            confirmation = {'name': '桦', 'privateChat': True, 'fingerprint': choice['fingerprint']}
            folder = Path(root) / 'archive'
            bundle_native(source, folder, confirmed_self=confirmation, log=lambda _: None)
            _, _, public, html = self.artifacts(folder, 'ai')
            self.assertEqual(public['quality']['identitySource'], 'user_confirmed_display_name')
            self.assertEqual(public['quality']['historyCompleteness'], 'selected_messages_only')
            self.assertIn('同一分钟', html)
            self.assertIn('约 1 分钟', html)
