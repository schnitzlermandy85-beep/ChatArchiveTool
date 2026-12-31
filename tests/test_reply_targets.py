"""Synthetic local references. Never require a real account or a running exporter."""
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from analysis_input import iter_analysis_input, normalize_analysis_message
from core import bundle
from wechat_adapter import bundle_wechat


def quiet(_):
    pass


def wx_row(mid, sender, body, **extra):
    return dict(local_id=mid, server_id=mid, timestamp=1791421200 + mid,
                sender=sender, sender_username=sender, sender_status='resolved',
                content=body, **extra)


class ReplyTargetTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'source.json'

    def check_archive(self, destination, summary, group):
        self.assertIs(summary['isGroup'], group)
        manifest = json.loads((destination / 'manifest.json').read_bytes())
        self.assertEqual(manifest, summary)
        if group:
            self.assertIs(summary['analysisEligible'], False)
        _, rows, meta = iter_analysis_input(destination)
        rows = list(rows)
        self.assertIs(meta['isGroup'], group)
        self.assertNotIn('PRIVATE', json.dumps(rows))
        for path in ('analysis.txt', 'data/messages-00000.js'):
            text = (destination / path).read_text(encoding='utf-8')
            for key in ('PRIVATE', 'replyToUid', 'replyToId'):
                self.assertNotIn(key, text)
        return rows

    def test_no_inference_from_names_mentions_element_ids_or_conflicts(self):
        ordinary = normalize_analysis_message({'id': 99, 'replyMsgId': 0, 'text': '普通消息'})
        self.assertEqual(ordinary['parts'], [])
        unresolved = normalize_analysis_message({'id': 98, 'replyUnresolved': True,
                                                 'replyToUid': 'a', 'text': '引用失效'})
        self.assertEqual(unresolved['parts'], [{'type': 'reply'}])
        self.assertNotIn('replyToUid', unresolved)
        for part in ({'type': 'at', 'data': {'senderUid': 'a'}},
                     {'type': 'quote', 'id': '21', 'data': {'senderName': 'a'}},
                     {'type': 'reply', 'data': {'messageId': 12, 'replyMsgId': 42, 'senderUid': 'a'}},
                     {'type': 'reply', 'data': {'messageId': 12, 'senderUid': 'a', 'targetUid': 'b'}},
                     {'type': 'reply', 'data': {'messageId': True, 'senderUid': '未知'}}):
            with self.subTest(part=part):
                row = normalize_analysis_message({'id': 44, 'text': '@甲 回复 #21', 'parts': [part]})
                self.assertNotIn('replyToId', row)
                self.assertNotIn('replyToUid', row)
                kind = 'at' if part['type'] == 'at' else 'reply'
                self.assertEqual(row['parts'], [{'type': kind}])

    def test_legacy_parts_and_explicit_aliases_keep_only_link_and_author_text(self):
        for data in ({'replyToMessageId': 1, 'replyToUid': 'a'},
                     {'parts': [{'type': 'reply', 'data': {'messageId': 1, 'senderUid': 'a'}}]},
                     {'quote': {'id': '1', 'sender': {'uid': 'a'}, 'content': 'PRIVATE'}}):
            row = normalize_analysis_message(dict(id=2, text='好的', analysisText='PRIVATE',
                                                  voiceText='稍等', **data))
            self.assertEqual((row['replyToId'], row['replyToUid']), ('1', 'a'))
            self.assertEqual(row['analysisText'], '好的\n稍等')
            self.assertNotIn('PRIVATE', json.dumps(row))

    def test_qq_with_and_without_media_have_the_same_explicit_links(self):
        rows = [{'id': 1, 'timestamp': 1791421200, 'sender': {'uid': 'a'}, 'type': 'text',
                 'content': {'text': '合成原话'}},
                {'id': 2, 'timestamp': 1791421201, 'sender': {'uid': 'b'},
                 'analysisText': 'PRIVATE', 'text': 'PRIVATE', 'content': {'elements': [
                     {'type': 'reply', 'data': {'referencedMessageId': 1, 'senderUid': 'a',
                                                'content': {'replyToId': 7, 'text': 'PRIVATE'}}},
                     {'type': 'text', 'data': {'text': '新正文'}}]}},
                {'id': 3, 'timestamp': 1791421202, 'sender': {'uid': 'a'}, 'type': 'text',
                 'replyToMessageId': 2, 'content': {'text': '再回复'}}]
        media = self.root / 'media.zip'
        with zipfile.ZipFile(media, 'w') as archive:
            archive.writestr('data/manifest.json', json.dumps({'chunks': [{'file': 'data/chunk'}]}))
            archive.writestr('data/chunk', '\n'.join(json.dumps({'id': f"msg-{r['id']}"}) for r in rows))
        for group in (False, True):
            self.source.write_text(json.dumps({'messages': rows, 'isGroup': group,
                                               'chatInfo': {'type': 'private', 'isGroup': False}}), encoding='utf-8')
            for pair in (None, media):
                with self.subTest(group=group, paired=bool(pair)):
                    dest = self.root / f'qq-{group}-{bool(pair)}'
                    result = bundle(self.source, pair, dest, transcribe=False, log=quiet)
                    _, second, third = self.check_archive(dest, result, group)
                    self.assertEqual((second['replyToId'], second['replyToUid']), ('1', 'a'))
                    self.assertEqual((second['analysisText'], third['analysisText']), ('新正文', '再回复'))
                    self.assertEqual(third['replyToId'], '2')

    def export_wechat(self, rows, **filters):
        self.source.write_text(json.dumps({'exporter_version': 'fixture', 'messages': rows,
                                           'isGroup': False}), encoding='utf-8')
        dest = self.root / 'wx'
        summary = bundle_wechat(self.source, dest, transcribe=False, log=quiet, filters=filters)
        return dest, summary

    def test_wechat_server_id_maps_to_archive_id_even_with_filtered_group_member(self):
        sid = 9223372036854775806
        first = wx_row(1, 'a', '合成原话')
        first['server_id'] = sid
        reply = wx_row(2, 'b', '新正文\n    ↳ 引用 甲：PRIVATE', type_code=49,
                       refermsg={'svrid': str(sid), 'fromusr': 'room@chatroom', 'chatusr': 'a'})
        rendered = wx_row(3, 'b', '再回复\n  ↪ 引用 甲：PRIVATE', type_code=49)
        dest, summary = self.export_wechat([reply, first, rendered, wx_row(4, 'c', '已过滤')],
                                           endTime=1791421203)
        a, b, c = self.check_archive(dest, summary, True)
        self.assertEqual((b['replyToId'], b['replyToUid']), (a['id'], 'a'))
        self.assertEqual([b['analysisText'], c['analysisText']], ['新正文', '再回复'])
        self.assertIn({'type': 'reply'}, c['parts'])
        self.assertNotIn('replyToUid', c)
        self.assertNotIn('replyToId', c)

    def test_wechat_ambiguous_or_filtered_targets_never_downgrade_to_uid(self):
        for filtered in (False, True):
            rows = [wx_row(1, 'a', '原文'),
                    wx_row(2, 'a', '另一条'),
                    wx_row(3, 'b', {'title': '回复', 'refermsg': {'svrid': 1, 'fromusr': 'a',
                                                                  'content': 'PRIVATE'}}, type_code=49),
                    wx_row(4, 'b', '仅有发送者', reply_to_username='a')]
            if not filtered:
                rows[1]['server_id'] = 1
            dest, summary = self.export_wechat(rows, startTime=1791421202 if filtered else 0)
            reply, uid_only = self.check_archive(dest, summary, False)[-2:]
            self.assertEqual(reply['analysisText'], '回复')
            self.assertIn({'type': 'reply'}, reply['parts'])
            self.assertNotIn('replyToId', reply)
            self.assertNotIn('replyToUid', reply)
            self.assertEqual(uid_only['replyToUid'], 'a')
        for flag in (True, False):
            with self.assertRaisesRegex(ValueError, '原生'):
                bundle_wechat(self.source, dest, transcribe=False, log=quiet, confirmed_group=flag)
