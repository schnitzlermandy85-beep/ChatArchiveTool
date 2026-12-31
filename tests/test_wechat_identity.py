"""All inputs here are fabricated native-format transcripts and attachments."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

from core import Cancelled
from relationship import analyze_prepared, inspect_archive, prepare_analysis
from wechat_adapter import bundle_wechat
from wechat_native import preview_participants


def entry(name, text, day=8):
    return f"·{name}\n2026年10月{day}日 09:00\n{text}\n\n"


TEXT = entry("合成甲", "这个测试有点难过") + entry("合成乙", "合成甲，谢谢你告诉我") + entry("合成甲", "明天见")


class WeChatIdentityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = self.root / "导出"
        self.folder.mkdir()
        self.txt = self.folder / "记录.txt"
        self.txt.write_bytes(("\ufeff" + TEXT).replace("\n", "\r\n").encode())
        self.zip = self.folder / "合成.zip"
        self.out = self.root / "档案"

    def confirmation(self, source, name="合成乙"):
        preview = preview_participants(source)
        return {"name": name, "privateChat": True, "fingerprint": preview["fingerprint"]}

    def bundle(self, source, confirmation=None, **kwargs):
        return bundle_wechat(source, self.out, log=lambda _: None, confirmed_self=confirmation, **kwargs)

    def test_txt_preview_has_only_counts_and_names_and_no_side_effects(self):
        original = self.txt.read_bytes()
        preview = preview_participants(self.txt)
        self.assertTrue(preview["canConfirm"])
        self.assertEqual(preview["messageCount"], 3)
        self.assertEqual(preview["participants"], [{"name": "合成甲", "count": 2}, {"name": "合成乙", "count": 1}])
        self.assertEqual(preview["reason"], "")
        self.assertNotIn("难过", json.dumps(preview, ensure_ascii=False))
        self.assertNotIn(str(self.folder), json.dumps(preview, ensure_ascii=False))
        self.assertFalse(self.out.exists())
        self.assertEqual(self.txt.read_bytes(), original)

    def test_default_is_browse_only_even_if_both_names_are_known(self):
        preview_participants(self.txt)
        result = self.bundle(self.txt)
        self.assertFalse(result["analysisEligible"])
        self.assertEqual(result["chat"]["type"], "unknown")
        self.assertEqual(inspect_archive(self.out)["quality"]["unresolvedSenders"], 3)
        with self.assertRaises(ValueError):
            prepare_analysis(self.out, "friend")

    def test_standalone_txt_only_finds_files_in_native_media_folder(self):
        self.out = self.folder / "生成的档案"
        media = self.folder / "聊天记录内的图片、视频和文件"
        media.mkdir()
        (media / "合成.png").write_bytes(b"synthetic")
        (self.folder / "不可引用.txt").write_text("unrelated", encoding="utf-8")
        (self.folder / "其他").mkdir()
        (self.folder / "其他/无关.png").write_bytes(b"unrelated")
        self.txt.write_text(TEXT + entry("合成甲", "[文件] 不可引用.txt\n[图片] 其他/无关.png\n"
                                      "[图片] 合成.png\n[图片] ./聊天记录内的图片、视频和文件/合成.png"), encoding="utf-8")
        self.bundle(self.txt, self.confirmation(self.txt))
        items = json.loads((self.out / "media-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual([item["available"] for item in items], [False, False, True, True])
        self.assertEqual((self.out / items[2]["path"]).read_bytes(), b"synthetic")

    def test_confirmed_txt_can_be_analyzed_without_inventing_account_ids(self):
        result = self.bundle(self.txt, self.confirmation(self.txt))
        self.assertTrue(result["analysisEligible"])
        self.assertEqual(result["chat"]["type"], "private")
        self.assertEqual(result["historyCompleteness"], "selected_messages_only")
        self.assertEqual(result["timestampPrecision"], "minute")
        self.assertEqual(result["identitySource"], "user_confirmed_display_name")
        self.assertEqual(result["senderResolutionCounts"], {"resolved": 3})
        self.assertEqual((self.out / "source-native/0/聊天记录.txt").read_bytes(), self.txt.read_bytes())
        rows = [json.loads(line) for line in (self.out / "messages.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertTrue(all(row["sender"]["uid"] is None for row in rows))
        self.assertEqual([row["sender"]["isSelf"] for row in rows], [False, True, False])
        people = inspect_archive(self.out)["participants"]
        self.assertTrue(all(person["identityFromName"] for person in people))
        self.assertEqual([person["name"] for person in people if person["isSelf"]], ["合成乙"])
        prepared = prepare_analysis(self.out, "friend")
        self.assertEqual(prepared["preview"]["sample"][1]["participantId"], "P1")
        report = analyze_prepared(prepared, log=lambda _: None)
        self.assertEqual(report["stats"]["messageCount"], 3)
        self.assertEqual(report["sentiment"]["total"], 3)
        self.assertNotIn("合成甲", json.dumps(report, ensure_ascii=False))

    def test_cannot_guess_confirmation_or_reuse_after_edits(self):
        valid = self.confirmation(self.txt)
        for invalid in ("合成乙", {}, False, {**valid, "name": "其他人"}, {**valid, "privateChat": 1},
                        {**valid, "privateChat": False}, {**valid, "fingerprint": ""}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.bundle(self.txt, invalid)
        self.txt.write_text(TEXT.replace("明天见", "周末见"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "重新核对"):
            self.bundle(self.txt, valid)
        self.assertFalse(self.out.exists())

    def test_no_group_unknown_sender_or_partial_header_is_inferred_as_private(self):
        for body in (entry("甲", "只有我"), TEXT + entry("第三人", "群消息", 10),
                     TEXT.replace("合成甲", "未知发送者"), TEXT.replace("合成乙", "系统消息"),
                     TEXT.replace("合成甲", "Ａ").replace("合成乙", "a"), TEXT + entry("", "缺姓名"),
                     TEXT.replace("合成甲", "合成乙\u200b"), TEXT + "·第三人\n日期无效\n迟到的消息",
                     entry("甲", "[图片] 1.png") + entry("乙", "[语音]")):
            with self.subTest(body=body):
                self.txt.write_text(body, encoding="utf-8")
                info = preview_participants(self.txt)
                self.assertFalse(info["canConfirm"])
                self.assertTrue(info["reason"])
                self.assertEqual(info["participants"], [])
                with self.assertRaises(ValueError):
                    self.bundle(self.txt, self.confirmation(self.txt),
                                filters={"endTime": 1791504000})
        self.assertFalse(self.out.exists())

    def test_zip_checks_all_batches_without_extracting_or_reading_media(self):
        with zipfile.ZipFile(self.zip, "w") as archive:
            archive.writestr("聊天记录.txt", "合成索引")
            archive.writestr("batches/0001/聊天记录.txt", entry("合成甲", "第一条"))
            archive.writestr("batches/0002/聊天记录.txt", entry("合成乙", "第二条\n[图片] 样本.png"))
            archive.writestr("batches/0002/media/样本.png", b"image")
        real_open = zipfile.ZipFile.open

        def check_text_only(archive, filename, *args, **kwargs):
            self.assertTrue(str(getattr(filename, "filename", filename)).endswith("聊天记录.txt"))
            return real_open(archive, filename, *args, **kwargs)

        with patch.object(zipfile.ZipFile, "open", check_text_only):
            info = preview_participants(self.zip)
        self.assertTrue(info["canConfirm"])
        self.assertEqual(info["messageCount"], 2)
        confirmation = self.confirmation(self.zip)
        result = self.bundle(self.zip, confirmation)
        self.assertEqual(result["media"]["image"], 1)
        self.assertEqual(result["senderResolutionCounts"], {"resolved": 2})
        with zipfile.ZipFile(self.zip, "a") as archive:
            archive.writestr("batches/0003/聊天记录.txt", entry("合成丙", "第三条", 10))
        self.assertFalse(preview_participants(self.zip)["canConfirm"])
        with self.assertRaisesRegex(ValueError, "恰好两个"):
            self.bundle(self.zip, confirmation, filters={"endTime": 1791504000})

    def test_preview_reuses_zip_checks_size_and_cancellation(self):
        with zipfile.ZipFile(self.zip, "w") as archive:
            archive.writestr("聊天记录.txt", TEXT)
            archive.writestr("../invalid", b"not read")
        with self.assertRaisesRegex(ValueError, "不安全"):
            preview_participants(self.zip)
        with patch("wechat_native.MAX_TEXT", 8), self.assertRaisesRegex(ValueError, "16 MB"):
            preview_participants(self.txt)
        stop = threading.Event()
        stop.set()
        with self.assertRaises(Cancelled):
            preview_participants(self.txt, stop)

    def test_extracted_native_folder_accepts_only_native_records(self):
        confirmation = self.confirmation(self.folder)
        result = self.bundle(self.folder, confirmation)
        self.assertTrue(result["analysisEligible"])
        for marker in ("chat_full_parsed.json", "messages.jsonl"):
            with self.subTest(marker=marker):
                (self.folder / marker).write_text("{}", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "JSON"):
                    preview_participants(self.folder)
                with self.assertRaisesRegex(ValueError, "原生"):
                    self.bundle(self.folder, confirmation)
                (self.folder / marker).unlink()
