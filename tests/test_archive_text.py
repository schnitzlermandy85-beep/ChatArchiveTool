import csv
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import Mock, patch

from archive_text import export_text
from core import Cancelled, bundle
from wechat_adapter import bundle_wechat


class ArchiveTextTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.archive = self.root / "本机聊天档案"
        self.archive.mkdir()
        self.source = self.archive / "messages.jsonl"

    def write_rows(self, *rows):
        with self.source.open("w", encoding="utf-8-sig") as out:
            for row in rows:
                out.write(json.dumps(row, ensure_ascii=False) + "\n")

    def export(self, fmt, count):
        result = export_text(self.archive, fmt)
        self.assertEqual(set(result), {"filename", "count"})
        self.assertEqual(result["count"], count)
        name = result["filename"]
        self.assertRegex(name, rf"^聊天记录-\d{{8}}-\d{{6}}-[0-9a-f]{{8}}\.{fmt}$")
        path = self.archive / name
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        return path

    def read_csv(self, count):
        path = self.export("csv", count)
        self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"))
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.reader(stream))
        self.assertEqual(rows[0], ["时间（北京时间）", "发送者", "内容", "语音转写"])
        self.assertEqual(len(rows), count + 1)
        return rows[1:]

    def test_qq_json_to_both_formats(self):
        src = self.root / "qq.json"
        message = {"id": "qq-123", "time": "2026-09-09T08:15:00+08:00",
                   "sender": {"uid": "PRIVATE_UID", "nickName": "甲同学"},
                   "content": {"elements": [
                       {"type": "text", "data": {"text": "早上好👋"}},
                       {"type": "image", "data": {"filename": "PRIVATE_IMAGE"}},
                       {"type": "audio", "data": {"voiceTranscript": "明天见"}}]}}
        src.write_text(json.dumps({"messages": [message]}), encoding="utf-8")
        bundle(src, None, self.archive, log=lambda _: None)
        before = self.source.read_bytes()
        self.assertEqual(self.read_csv(1), [["2026-09-09 08:15:00", "甲同学", "早上好👋[图片][语音]", "明天见"]])
        txt = self.export("txt", 1).read_text(encoding="utf-8")
        self.assertIn("[2026-09-09 08:15:00] 甲同学", txt)
        self.assertIn("早上好👋[图片][语音]", txt)
        self.assertEqual(txt.count("明天见"), 1)
        self.assertNotIn("PRIVATE_", txt)
        self.assertEqual(self.source.read_bytes(), before)

    def test_wechat_system_voice_and_mixed_lines(self):
        src = self.root / "chat_full_parsed.json"
        content = '你好, "同学"\n第二行'
        values = [(1, content), (34, "[语音]"), (47, "[动画表情]"), (10000, "拍了拍")]
        rows = [{"local_id": i, "time": "2026-05-01T18:00:00Z", "sender": "乙",
                 "type_code": code, "content": value} for i, (code, value) in enumerate(values)]
        rows[1]["transcript"] = "已经收到"
        src.write_text(json.dumps({"exporter_version": "mock", "messages": rows}), encoding="utf-8")
        bundle_wechat(src, self.archive, transcribe=False, log=lambda _: None)
        out = self.read_csv(4)
        self.assertEqual(out[0], ["2026-05-02 02:00:00", "乙", content, ""])
        self.assertEqual(out[1][-2:], ["[语音]", "已经收到"])
        self.assertEqual(out[2][2], "[表情包]")
        self.assertEqual(out[3][1:3], ["系统", "拍了拍"])
        self.assertIn(content, self.export("txt", 4).read_text(encoding="utf-8"))

    def test_csv_cell_escaping_does_not_change_txt_or_split_rows(self):
        values = ["=1+2", "+1", "-2", "@A1", " ＝1", "\u200b\ufeff＠x", "\ttext", "\r=1", "\n+1"]
        self.write_rows(*[{"sender": {"name": "=1"}, "text": val, "voiceText": " ＋1"}
                          for val in values], {"text": '测试",=1;\n"下一行"'})
        rows = self.read_csv(len(values) + 1)
        for val, row in zip(values, rows):
            self.assertEqual(row, ["时间未知", "'=1", "'" + val, "' ＋1"])
        self.assertEqual(rows[-1][2], '测试",=1;\n"下一行"')
        self.assertIn("\n=1+2\n", self.export("txt", len(rows)).read_text(encoding="utf-8"))

    def test_parts_in_place_and_timestamp_fallback(self):
        self.write_rows({"timestamp": 1767225600000, "sender": {"isSelf": True}, "text": "甲乙",
                         "parts": [{"type": "text", "text": "甲"}, {"type": "qqemoji", "text": "[笑]"},
                                   {"type": "text", "text": "乙"}, {"type": "file", "path": "PRIVATE_PATH"},
                                   {"type": "audio", "transcription": {"status": "完成", "text": "收到"}}]},
                        {"timestamp": 1767225600, "parts": [{"type": "video"}]})
        a, b = self.read_csv(2)
        self.assertEqual(a, ["2026-01-01 08:00:00", "我", "甲[笑]乙[文件][语音]", "收到"])
        self.assertEqual(b, [a[0], "未知发送者", "[视频]", ""])

    def test_bad_format_or_record_never_leaves_output(self):
        self.write_rows({"text": "第一条"})
        for fmt in ["../csv", "TXT", ".txt", "", None, []]:
            with self.subTest(fmt=fmt), self.assertRaises(ValueError):
                export_text(self.archive, fmt)
        for data in [b"", b'{"text":"OK"}\n{INVALID_PRIVATE}', b"[]", b'{"text":{}}', b"\xff"]:
            self.source.write_bytes(data)
            with self.assertRaises(ValueError) as caught:
                export_text(self.archive, "csv")
            self.assertNotIn("INVALID_PRIVATE", str(caught.exception))
            self.assertEqual(list(self.archive.iterdir()), [self.source])

    def test_cancellation_and_io_failure_rollback(self):
        self.write_rows({"text": "1"}, {"text": "2"})
        stop = Mock()
        for checks in [[True], [False, False, True], [False, False, False, True]]:
            stop.is_set.side_effect = checks
            with self.assertRaises(Cancelled):
                export_text(self.archive, "txt", stop)
            self.assertEqual(list(self.archive.iterdir()), [self.source])
        with patch("archive_text.os.fsync", side_effect=OSError("no space")), self.assertRaises(OSError):
            export_text(self.archive, "csv")
        self.assertEqual(list(self.archive.iterdir()), [self.source])

    def test_name_collision_and_concurrent_creation_preserve_existing_copy(self):
        self.write_rows({"text": "新内容"})
        real_publish = os.rename if os.name == "nt" else os.link
        existing = []

        def collide_once(src, dest):
            if not existing:
                existing.append(dest)
                dest.write_text("旧内容", encoding="utf-8")
            return real_publish(src, dest)

        with patch("archive_text.os." + real_publish.__name__, side_effect=collide_once):
            new = self.export("txt", 1)
        self.assertNotEqual(new, existing[0])
        self.assertIn("新内容", new.read_text(encoding="utf-8"))
        self.assertEqual(existing[0].read_text(encoding="utf-8"), "旧内容")
        self.assertEqual(set(self.archive.iterdir()), {self.source, new, existing[0]})

    def test_source_changed_during_copy_rejects_partial_snapshot(self):
        self.write_rows({"text": "正在归档"})

        def append_message(_fd):
            with self.source.open("a", encoding="utf-8") as out:
                out.write('{"text":"又一条"}\n')

        with patch("archive_text.os.fsync", side_effect=append_message):
            with self.assertRaisesRegex(ValueError, "正在更新"):
                export_text(self.archive, "txt")
        self.assertEqual(list(self.archive.iterdir()), [self.source])
        self.export("txt", 2)

    def test_source_and_archive_links_rejected(self):
        other = self.root / "other.jsonl"
        other.write_text('{"text":"不可导出"}', encoding="utf-8")
        try:
            self.source.symlink_to(other)
            alias = self.root / "alias"
            alias.symlink_to(self.archive, target_is_directory=True)
        except OSError:
            self.skipTest("This environment cannot create symlinks")
        with self.assertRaises(ValueError):
            export_text(self.archive, "csv")
        self.source.unlink()
        self.write_rows({"text": "合法档案"})
        with self.assertRaises(ValueError):
            export_text(alias, "txt")
        self.assertEqual(list(self.archive.iterdir()), [self.source])


if __name__ == "__main__":
    unittest.main()
