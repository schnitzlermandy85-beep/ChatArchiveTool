"""Resume synthetic QQ/WeChat voice work through the desktop job controller."""

from pathlib import Path
import errno
import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch

import test_core
import test_wechat
import voice_progress
from voice_progress import VoiceProgress
import web_app


class VoiceProgressTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.output = self.root / 'output'
        self.enterContext(patch('pathlib.Path.home', return_value=self.root))
        self.enterContext(patch('web_app.data_root', return_value=self.root))
        self.enterContext(patch('web_app.Controller.refresh_platform', return_value=None))
        self.enterContext(patch('web_app.wechat_supported', return_value=False))
        self.restart()

    def restart(self):
        self.controller = web_app.Controller()
        self.addCleanup(self.controller.intake.close)
        self.addCleanup(self.controller.screenshots.close)

    def source(self, platform):
        if platform == 'QQ':
            source, media = test_core.ArchiveTests().fixture(self.root)
            self.model = 'core.Transcriber'
            extra = {'media': str(media)}
        else:
            source = test_wechat.WeChatTests().fixture(self.root)
            self.model = 'wechat_adapter.Transcriber'
            extra = {}
        self.body = {
            'platform': platform,
            'mode': 'import',
            'source': str(source),
            'model': 'synthetic',
            'transcribe': True,
            'output': str(self.output),
            **extra,
        }

    def run_job(self, *, cancel=False, expect_model=True, transcript='上次识别的合成语音'):
        def transcribe(_):
            if cancel:
                self.controller.stop.set()
            return transcript

        with patch(self.model) as engine:
            engine.return_value.run.side_effect = transcribe
            self.controller.start(self.body)
            for _ in range(500):
                state = self.controller.snapshot()
                if not state['busy']:
                    break
                time.sleep(0.01)
            self.assertEqual(state['status'], 'stopped' if cancel else 'complete', state['stage'])
            if expect_model:
                engine.return_value.run.assert_called_once()
            else:
                engine.assert_not_called()
        self.assertFalse(list(self.output.glob('.chat-draft-*')))
        return state['stage'] if cancel else Path(state['analysisArchive'])

    def resume(self):
        self.assertIn('已保存完成的转写', self.run_job(cancel=True))
        checkpoint, = self.output.iterdir()
        self.assertTrue(checkpoint.name.endswith('.voice.local.json'))
        self.assertFalse(self.controller.snapshot()['result'])
        self.restart()
        first = self.run_job(expect_model=False)
        self.assertFalse(checkpoint.exists())
        self.assertIn('上次识别的合成语音', (first / 'messages.jsonl').read_text('utf-8'))
        original = first / 'transcription-cache.json'
        entries = json.loads(original.read_text('utf-8'))
        value, = entries.values()
        value['extra'] = 'PRIVATE_EXTRA'
        entries['deleted:' + 'a' * 64 + ':synthetic'] = dict(value, text='PRIVATE_OLD')
        original.write_text(json.dumps(entries), encoding='utf-8')
        before = original.read_bytes()
        second = self.run_job(expect_model=False)
        self.assertNotEqual(first, second)
        self.assertEqual(before, original.read_bytes())
        clean = (second / 'transcription-cache.json').read_text('utf-8')
        self.assertEqual(len(json.loads(clean)), 1)
        self.assertNotIn('PRIVATE_', clean)
        self.assertNotIn('PRIVATE_', (second / 'messages.jsonl').read_text('utf-8'))

    def test_qq_resume_after_restart_without_copying_unrelated_results(self):
        self.source('QQ')
        self.resume()

    def test_wechat_resume_after_restart_without_copying_unrelated_results(self):
        self.source('WeChat')
        self.resume()

    def test_same_name_same_id_different_audio_and_different_model(self):
        self.source('WeChat')
        first = self.run_job()
        (self.root / 'media' / 'voice.wav').write_bytes(b'other-voice')
        second = self.run_job(transcript='第二段语音')
        third = self.run_job(expect_model=False)
        self.assertIn('上次识别的合成语音', (first / 'analysis.txt').read_text('utf-8'))
        for archive in (second, third):
            self.assertNotIn('上次识别的合成语音', (archive / 'messages.jsonl').read_text('utf-8'))
            self.assertIn('第二段语音', (archive / 'analysis.txt').read_text('utf-8'))
        self.body['model'] = 'another-model'
        fourth = self.run_job(transcript='新模型的结果')
        self.assertIn('新模型的结果', (fourth / 'analysis.txt').read_text('utf-8'))

    def test_disabling_transcription_preserves_interrupted_job_without_including_voice(self):
        self.source('QQ')
        self.run_job(cancel=True)
        progress, = self.output.iterdir()
        self.body['transcribe'] = False
        archive = self.run_job(expect_model=False)
        self.assertFalse((archive / 'transcription-cache.json').exists())
        self.assertNotIn('上次识别的合成语音', (archive / 'analysis.txt').read_text('utf-8'))
        self.assertTrue(progress.exists())
        self.body['transcribe'] = True
        self.run_job(expect_model=False)
        self.assertFalse(progress.exists())

    def test_unrelated_checkpoint_is_never_overwritten_or_deleted(self):
        self.source('QQ')
        self.run_job(cancel=True)
        progress, = self.output.iterdir()
        progress.write_bytes(b'personal file')
        self.assertIn('进度未保存', self.run_job(cancel=True))
        self.run_job()
        self.assertEqual(progress.read_bytes(), b'personal file')

    def test_damaged_checkpoint_survives_cancellation_and_successful_export(self):
        self.source('WeChat')
        self.run_job(cancel=True)
        progress, = self.output.iterdir()
        data = json.loads(progress.read_bytes())
        data['completed'] = {'unrecognized': {'note': 'unrelated data'}}
        original = json.dumps(data).encode()
        progress.write_bytes(original)
        self.assertIn('进度未保存', self.run_job(cancel=True))
        self.run_job()
        self.assertEqual(progress.read_bytes(), original)


class CheckpointOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.target = self.root / 'chat-synthetic'
        self.staged = self.root / 'draft'
        self.staged.mkdir()
        self.key = '1:' + 'a' * 64 + ':model'
        self.entry = {'model': 'model', 'status': '完成', 'text': 'A', 'machineGenerated': True}
        self.cache = self.staged / 'transcription-cache.json'
        self.cache.write_text(json.dumps({self.key: self.entry}), encoding='utf-8')
        fresh = VoiceProgress(self.target)
        self.path = fresh.path
        self.assertTrue(fresh.pause(self.staged))

    def assert_preserved(self, job):
        before = self.path.read_bytes()
        job.finish()
        self.assertEqual(self.path.read_bytes(), before)
        with self.assertRaises(FileExistsError):
            job.pause(self.staged)
        self.assertEqual(self.path.read_bytes(), before)

    def test_same_size_edit_with_unchanged_file_metadata_is_not_ours(self):
        before = self.path.stat()
        original = voice_progress._stamp
        snapshot = original(self.path)
        # Some filesystems do not report changed timestamps for rapid edits.
        def coarse_stamp(path):
            return snapshot if path == self.path else original(path)

        with patch('voice_progress._stamp', side_effect=coarse_stamp):
            job = VoiceProgress(self.target)
            self.assertEqual(job.options()['resume'](self.key)['text'], 'A')
            updated = self.path.read_bytes().replace(b'"A"', b'"B"')
            self.path.write_bytes(updated)
            os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
            self.assertEqual(self.path.stat().st_size, before.st_size)
            self.assertEqual(json.loads(updated)['completed'][self.key]['text'], 'B')
            self.assert_preserved(job)

    def test_extra_or_invalid_fields_do_not_confer_ownership(self):
        valid = json.loads(self.path.read_bytes())
        for data in (
            dict(valid, note='private'),
            dict(valid, completed={}),
            dict(valid, completed={self.key: dict(self.entry, note='private')}),
            dict(valid, completed={self.key: dict(self.entry, machineGenerated=1)}),
            dict(valid, completed={**valid['completed'], 'other': self.entry}),
        ):
            with self.subTest(data=data):
                self.path.write_text(json.dumps(data), encoding='utf-8')
                job = VoiceProgress(self.target)
                self.assertFalse(job.options())
                self.assert_preserved(job)
        self.path.write_text('{"completed": "private", ' + json.dumps(valid)[1:], encoding='utf-8')
        self.assert_preserved(VoiceProgress(self.target))

    def test_newer_pause_cannot_be_replaced_or_removed_by_older_job(self):
        older = VoiceProgress(self.target)
        older.options()['resume'](self.key)
        newer = VoiceProgress(self.target)
        second = '2:' + 'b' * 64 + ':model'
        self.cache.write_text(json.dumps({second: self.entry}), encoding='utf-8')
        self.assertTrue(newer.pause(self.staged))
        self.assert_preserved(older)
        final = VoiceProgress(self.target)
        lookup = final.options()['resume']
        self.assertEqual(lookup(self.key), self.entry)
        self.assertEqual(lookup(second), self.entry)
        final.finish()
        self.assertFalse(self.path.exists())

    def test_first_publish_does_not_clobber_file_created_after_check(self):
        self.path.unlink()
        job = VoiceProgress(self.target)

        def concurrent_file():
            self.path.write_bytes(b'other task')
            return True

        with patch.object(job, '_unchanged', side_effect=concurrent_file), self.assertRaises(FileExistsError):
            job.pause(self.staged)
        self.assertEqual(self.path.read_bytes(), b'other task')

    @unittest.skipIf(os.name == 'nt', 'Windows uses exclusive rename')
    def test_checkpoint_still_works_without_hard_links(self):
        self.path.unlink()
        with patch('voice_progress.os.link', side_effect=OSError(errno.ENOTSUP, 'unsupported')):
            self.assertTrue(VoiceProgress(self.target).pause(self.staged))
        self.assertEqual(VoiceProgress(self.target).options()['resume'](self.key), self.entry)
