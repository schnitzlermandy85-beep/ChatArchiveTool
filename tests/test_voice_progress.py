"""Resume synthetic QQ/WeChat voice work through the desktop job controller."""

from pathlib import Path
import json
import tempfile
import time
import unittest
from unittest.mock import patch

import test_core
import test_wechat
import web_app


class VoiceProgressTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.output = self.root / 'output'
        self.enterContext(patch('pathlib.Path.home', return_value=self.root))
        self.enterContext(patch('web_app.data_root', return_value=self.root))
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
