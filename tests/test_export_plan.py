"""Folder identity must stay compatible across the desktop controller split."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from export_plan import ExportPlan, date_filter


def legacy_name(parts):
    raw = json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()
    return 'chat-' + hashlib.sha256(raw).hexdigest()[:12]


class ExportPlanTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.output = root / '输出 目录'
        self.source = root / '消息.txt'
        self.media = root / '媒体.zip'
        for file in (self.source, self.media):
            file.touch()
        self.model = Mock(return_value='small')

    def plan(self, **fields):
        return ExportPlan.parse(
            {
                'platform': 'QQ',
                'mode': 'import',
                'source': str(self.source),
                'output': str(self.output),
                **fields,
            },
            self.model,
        )

    def test_chat_folder_for_file_only_and_optional_media(self):
        for file in ('', str(self.media)):
            plan = self.plan(media=file, begin='not used', end='not used')
            self.assertEqual(plan.target(), self.output / legacy_name(['QQ', str(self.source), file]))
            self.assertEqual(plan.filters, {})
        self.assertFalse(self.output.exists())

    def test_wechat_confirmation_isolated_and_folder_stable(self):
        group = dict(groupChat=True, fingerprint='stamp')
        person = dict(privateChat=True, name='小禾', fingerprint='stamp')
        base = ['WeChat', str(self.source), '']
        for args, extra in (
            ({}, []),
            ({'confirmedGroup': group}, ['group', 'stamp']),
            ({'confirmedSelf': person}, ['小禾', 'stamp']),
        ):
            plan = self.plan(platform='WeChat', media=str(self.media), **args)
            self.assertEqual(plan.target(), self.output / legacy_name(base + extra))
        person.update(name='另一个人')
        self.assertEqual(plan.confirmations['confirmed_self']['name'], '小禾')
        for args in (
            {'confirmedGroup': group},
            {'confirmedSelf': person},
            {'platform': 'WeChat', 'confirmedGroup': group, 'confirmedSelf': person},
            {'platform': 'WeChat', 'confirmedSelf': dict(person, privateChat=1)},
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.plan(**args)

    def test_direct_qq_keeps_date_and_option_order(self):
        bounds = {'begin': '2026-10-01', 'end': '2026-10-01'}
        filters = {'startTime': 1790784000, 'endTime': 1790870399}
        self.assertEqual(date_filter(**bounds), filters)
        for chat_type in (1, 2):
            peer = {'chatType': chat_type, 'peerUid': 'synthetic'}
            for text, roaming in ((False, False), (True, False), (True, True), (False, True)):
                plan = self.plan(mode='direct', messagesOnly=text, roaming=roaming, **bounds)
                with self.subTest(chat_type=chat_type, text=text, roaming=roaming):
                    if roaming and chat_type == 2:
                        with self.assertRaisesRegex(ValueError, '漫游'):
                            plan.target(peer)
                    else:
                        extra = (['messages-only'] if text else []) + (['roaming'] if roaming else [])
                        parts = ['QQ', chat_type, 'synthetic', filters, *extra]
                        self.assertEqual(plan.target(peer), self.output / legacy_name(parts))

    def test_unused_fields_and_credentials_never_become_plan_attributes(self):
        plan = self.plan(
            model='custom',
            address='PRIVATE_ADDRESS',
            token='PRIVATE_TOKEN',
            keyword='PRIVATE_QUERY',
            apiKey='PRIVATE_SECRET',
            dbDir='PRIVATE_PATH',
        )
        self.model.assert_not_called()
        self.assertEqual(plan.model, 'custom')
        self.assertNotIn('PRIVATE_', repr(vars(plan)))
        self.assertNotIn(str(self.source), repr(plan))
        self.assertFalse(self.output.exists())

    def test_reject_invalid_inputs_before_any_writer(self):
        for args in (
            {'mode': 'other'},
            {'platform': 'other'},
            {'output': []},
            {'output': ' '},
            {'messagesOnly': 1},
            {'messagesOnly': True},
            {'source': ' '},
            {'mode': 'direct', 'begin': [], 'end': 'bad'},
            {'mode': 'direct', 'end': '2026-02-29'},
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.plan(**args)
        self.assertFalse(self.output.exists())
