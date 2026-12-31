"""Synthetic group fixtures exercise the same local adapters used by the app."""
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from core import Cancelled, bundle
from group_report import analyze_group, is_group_archive, write_group_report
from wechat_adapter import bundle_wechat
from wechat_native import preview_participants


def message(mid, author, **extra):
    return {"id": f"PRIVATE-msg-{mid}", "sender": {"uid": f"PRIVATE-user-{author}"},
            "time": "2026-01-31T16:01:00Z", "text": "PRIVATE 合成正文", **extra}


class GroupReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def archive(self, rows, **meta):
        (self.base / "manifest.json").write_text(json.dumps(meta), encoding="utf-8")
        (self.base / "messages.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return self.base

    def test_fast_flag_legacy_and_unconfirmed_sources(self):
        rows = [message(1, "a"), message(2, "b")]
        for value in (False, True):
            self.archive(rows, isGroup=value, analysisEligible=False)
            with patch("group_report._messages", side_effect=AssertionError("unexpected rescan")):
                self.assertIs(is_group_archive(self.base, {}), value)
        self.archive(rows + [message(3, "bot", system=True),
                             message(4, "x", sender={"name": "未知发送者"})], analysisEligible=False)
        self.assertFalse(is_group_archive(self.base, {}))
        with self.assertRaisesRegex(ValueError, "三位"):
            analyze_group(self.base)
        rows.append(message(3, "c"))
        self.assertTrue(is_group_archive(self.archive(rows), {}))
        self.assertEqual(analyze_group(self.base)["stats"]["memberCount"], 3)
        for kind in ("wechat-native", "Apple Vision OCR", "screenshot-ocr"):
            self.archive(rows, sourceExporter=kind, chat={"type": "group"}, analysisEligible=False)
            self.assertFalse(is_group_archive(self.base, {"isGroup": True}))
            with self.assertRaisesRegex(ValueError, "未确认为群聊"):
                analyze_group(self.base)
        for kind in ("wechat-native", "screenshot-ocr"):
            self.archive([dict(row, original={"source": kind}) for row in rows])
            self.assertFalse(is_group_archive(self.base, {}))
            with self.assertRaisesRegex(ValueError, "未确认为群聊"):
                analyze_group(self.base)

    def test_reply_resolution_and_public_allowlist(self):
        rows = [
            message(1, "a", replyToId="PRIVATE-msg-2", replyToUid="PRIVATE-user-b"),
            message(2, "b", parts=[{"type": "reply", "data": {"messageId": "PRIVATE-msg-1"}}]),
            message(3, "a", replyToUid="PRIVATE-user-b"),
            message(4, "a", replyToId="PRIVATE-msg-1"),
            message(5, "c", replyToId="PRIVATE-msg-1", replyToUid="PRIVATE-user-b"),
            message(6, "c", replyToId="PRIVATE-missing", replyToUid="PRIVATE-user-b"),
            message(7, "c", replyUnresolved=True, replyToUid="PRIVATE-user-b"),
            message(8, "c", parts=[{"type": "reply", "data": {"senderName": "PRIVATE"}}]),
        ]
        report = analyze_group(self.archive(rows, isGroup=True))
        s = report["stats"]
        self.assertEqual(s["memberCounts"], [4, 3, 1])
        self.assertEqual(s["replyCandidateCount"], 8)
        self.assertEqual(s["replyCount"], 3)
        self.assertEqual(s["replyStatus"], "verified")
        self.assertEqual(s["unresolvedReplyCount"], 4)
        self.assertEqual(s["selfReplyCount"], 1)
        self.assertEqual(s["replyEdges"], [{"from": 2, "to": 3, "count": 2},
                                            {"from": 3, "to": 2, "count": 1}])
        self.assertEqual(report["coverage"]["sentMessageCount"], 0)
        self.assertNotIn("PRIVATE", json.dumps(report))
        s["replyEdges"][0]["name"] = report["original"] = s["raw"] = "PRIVATE<script>alert(1)</script>"
        s["replyStatus"] = report["quality"]["platform"] = report["quality"]["historyCompleteness"] = "PRIVATE"
        path = Path(write_group_report(report, self.base / "result"))
        html = path.read_text(encoding="utf-8")
        data = path.with_name("report-data.json").read_text(encoding="utf-8")
        self.assertNotIn("PRIVATE", html + data)
        self.assertNotIn('src="http', html)
        self.assertIn('<svg class="network"', html)
        self.assertIn("@media print", html)
        self.assertEqual(json.loads(data)["relationship"], "group")

    def test_no_adjacent_reply_inference_and_local_calendar(self):
        rows = [message(1, "a"), message(2, "b", time="2026-01-31T15:59:00Z", text="@甲 回复"),
                message(3, "c", time="missing"), message(4, "x", sender={}),
                message(5, "bot", type="system")]
        report = analyze_group(self.archive(rows, isGroup=True, messageCount=5))
        s = report["stats"]
        self.assertEqual((s["messageCount"], s["systemMessageCount"], s["unknownSenderCount"]), (4, 1, 1))
        self.assertEqual((s["activeDays"], s["invalidTimeCount"]), (2, 1))
        self.assertEqual(s["monthlyCounts"], [{"month": "2026-01", "count": 1, "activeDays": 1},
                                              {"month": "2026-02", "count": 2, "activeDays": 1}])
        self.assertEqual(s["weekdayHourCounts"][6][0], 2)
        self.assertEqual(s["hourCounts"][23], 1)
        self.assertEqual(sum(s["weekdayCounts"]), 3)
        self.assertEqual(s["replyCandidateCount"], 0)
        self.assertEqual(s["replyStatus"], "missing")
        html = Path(write_group_report(report, self.base / "result")).read_text(encoding="utf-8")
        self.assertIn("没有结构化", html)
        self.assertIn("<dd>未知</dd>", html)
        self.assertNotIn('<svg class="network"', html)

    def test_ambiguous_uid_is_unresolved(self):
        rows = [message(1, "a", sender={"id": "first", "uid": "shared"}),
                message(2, "b", sender={"id": "second", "uid": "shared"}),
                message(3, "c", replyToUid="shared")]
        report = analyze_group(self.archive(rows, isGroup=True))
        self.assertEqual(report["stats"]["unresolvedReplyCount"], 1)
        self.assertEqual(report["stats"]["replyStatus"], "unresolved")
        html = Path(write_group_report(report, self.base / "result")).read_text(encoding="utf-8")
        self.assertIn("没有可核实的跨成员回复", html)
        self.assertIn("<dd>未知</dd>", html)
        self.assertNotIn('<svg class="network"', html)

    def test_self_references_do_not_create_an_interpersonal_network(self):
        rows = [message(1, "a"), message(2, "a", replyToId="PRIVATE-msg-1")]
        for status, label in (("self_only", "0"), ("self_and_unresolved", "未知")):
            with self.subTest(status=status):
                report = analyze_group(self.archive(rows, isGroup=True))
                s = report["stats"]
                self.assertEqual(s["replyStatus"], status)
                self.assertEqual((s["replyCount"], s["selfReplyCount"]), (0, 1))
                self.assertEqual(s["replyEdges"], [])
                html = Path(write_group_report(report, self.base / "result")).read_text(encoding="utf-8")
                self.assertIn("自引用", html)
                self.assertIn(f"<dd>{label}</dd>", html)
                self.assertNotIn('<svg class="network"', html)
                rows.append(message(3, "b", replyUnresolved=True))

    def test_visible_messages_require_manifest_consent_and_keep_source_boundary(self):
        rows = [message(i, name, original={"source": "mac-accessibility"},
                        sender={"name": f"PRIVATE-{name}", "resolutionStatus": "unresolved_display_name"})
                for i, name in enumerate("甲乙丙", 1)]
        scope = "visible_messages_only"
        summary = {"isGroup": True, "historyCompleteness": scope}
        for meta in ({}, {"isGroup": True, "sourceExporter": "mac-accessibility"},
                     {"historyCompleteness": scope, "chat": {"type": "group"}},
                     {"isGroup": 1, "historyCompleteness": scope},
                     {"isGroup": False, "historyCompleteness": scope}):
            with self.subTest(meta=meta):
                folder = self.archive(rows, **meta)
                self.assertFalse(is_group_archive(folder, summary))
                self.assertFalse(is_group_archive(folder, {}))
                with self.assertRaises(ValueError):
                    analyze_group(folder)
        with self.assertRaisesRegex(ValueError, "范围标记"):
            analyze_group(self.archive(rows, isGroup=True))
        folder = self.archive(rows, platform="WeChat", skippedRows=5, **summary)
        self.assertTrue(is_group_archive(folder, summary))
        report = analyze_group(folder)
        self.assertEqual(report["stats"]["nameOnlyCount"], 3)
        self.assertEqual(report["quality"]["scope"], scope)
        path = Path(write_group_report(report, self.base / "result"))
        html = path.read_text(encoding="utf-8")
        data = path.with_name("report-data.json").read_text(encoding="utf-8")
        quality = json.loads(data)["quality"]
        self.assertEqual(quality["historyCompleteness"], scope)
        self.assertEqual(quality["timestampPrecision"], "minute")
        self.assertIn("时间精确到分钟", html)
        self.assertEqual(quality["skippedRows"], 5)
        self.assertIn("可见消息", html)
        self.assertIn("5 行无法核对", html)
        self.assertIn("不能代表完整群聊", html)
        self.assertNotIn("PRIVATE", html + data)
        report["quality"]["skippedRows"] = "PRIVATE"
        write_group_report(report, self.base / "result")
        self.assertNotIn("skippedRows", path.with_name("report-data.json").read_text(encoding="utf-8"))

    def test_visible_group_timestamp_precision_is_allowlisted_and_rendered(self):
        rows = [message(1, "a", original={"source": "mac-accessibility"})]
        for raw, expected, unit in (("second", "second", "秒"), ("minute", "minute", "分钟"),
                                    ("PRIVATE", "minute", "分钟")):
            with self.subTest(precision=raw):
                report = analyze_group(self.archive(rows, isGroup=True, timestampPrecision=raw,
                                                    historyCompleteness="visible_messages_only"))
                self.assertEqual(report["quality"]["timestampPrecision"], expected)
                path = Path(write_group_report(report, self.base / "result"))
                data = json.loads(path.with_name("report-data.json").read_bytes())
                self.assertEqual(data["quality"]["timestampPrecision"], expected)
                self.assertIn(f"时间精确到{unit}", path.read_text(encoding="utf-8"))

    def test_partial_history_and_distinct_days_survive_public_export(self):
        rows = [message(1, "a"), message(2, "a"), message(3, "b", time="2026-02-08T09:32:00+08:00"),
                message(4, "a", time="2026-03-08T09:32:00+08:00"), message(5, "a", time="invalid")]
        report = analyze_group(self.archive(rows, isGroup=True, historyCompleteness="partial", platform="QQ"))
        path = Path(write_group_report(report, self.base / "result"))
        data = json.loads(path.with_name("report-data.json").read_bytes())
        self.assertEqual(data["quality"]["historyCompleteness"], "partial")
        self.assertIn("部分历史", path.read_text(encoding="utf-8"))
        self.assertEqual(data["stats"]["monthlyCounts"], [
            {"month": "2026-02", "count": 3, "activeDays": 2},
            {"month": "2026-03", "count": 1, "activeDays": 1}])
        self.assertEqual(data["stats"]["activeDays"], 3)

    def test_archive_validation_and_cancellation(self):
        row = message(1, "a")
        for rows, count, error in [([], 0, "非系统"), ([row], 2, "不一致"), ([row, row], 2, "重复")]:
            with self.assertRaisesRegex(ValueError, error):
                analyze_group(self.archive(rows, isGroup=True, messageCount=count))
        stop = Event()
        stop.set()
        with self.assertRaises(Cancelled):
            analyze_group(self.base, stop=stop)

    def test_qq_and_wechat_archives_join_explicit_reply_with_two_active_speakers(self):
        qq = {"chatInfo": {"type": "group"}, "messages": [
            {"id": 1, "timestamp": 1791421200, "sender": {"uid": "PRIVATE-a"}, "type": "text",
             "content": {"text": "PRIVATE 合成原话"}},
            {"id": 2, "timestamp": 1791421201, "sender": {"uid": "PRIVATE-b"},
             "content": {"elements": [{"type": "reply", "data": {"referencedMessageId": 1}},
                                      {"type": "text", "data": {"text": "PRIVATE 合成回复"}}]}}]}
        wx = {"exporter_version": "fixture", "chat_type": "group", "messages": [
            {"local_id": i, "server_id": 100+i, "timestamp": 1791421200+i, "type_code": 1,
             "sender": f"PRIVATE 姓名{i}", "sender_username": f"PRIVATE-user-{i}",
             "sender_status": "resolved", "content": "PRIVATE 合成消息"} for i in (1, 2)]}
        wx["messages"][1]["reply_to_server_id"] = 101
        for platform, data in (("qq", qq), ("wechat", wx)):
            with self.subTest(platform=platform):
                src, dest = self.base / "source.json", self.base / platform
                src.write_text(json.dumps(data), encoding="utf-8")
                if platform == "qq":
                    summary = bundle(src, None, dest, transcribe=False, log=lambda _: None)
                else:
                    summary = bundle_wechat(src, dest, transcribe=False, log=lambda _: None)
                self.assertTrue(is_group_archive(dest, summary))
                report = analyze_group(dest)
                self.assertEqual(report["stats"]["memberCount"], 2)
                self.assertEqual(report["stats"]["replyCount"], 1)
                self.assertNotIn("PRIVATE", json.dumps(report))

    def test_only_confirmed_native_group_counts_display_names(self):
        src = self.base / "native.txt"
        src.write_text("\n\n".join(f"·合成小{name}\n2026年10月8日 08:30\nPRIVATE 合成正文"
                                   for name in "甲乙丙"), encoding="utf-8")
        preview = preview_participants(src)
        consent = {"groupChat": True, "fingerprint": preview["groupFingerprint"]}
        for flag in (False, True):
            dest = self.base / str(flag)
            summary = bundle_wechat(src, dest, transcribe=False, log=lambda _: None,
                                    confirmed_group=consent if flag else None)
            self.assertIs(is_group_archive(dest, summary), flag)
            if flag:
                report = analyze_group(dest)
                self.assertEqual(report["stats"]["nameOnlyCount"], 3)
                self.assertEqual(report["quality"]["scope"], "selected_messages_only")
                self.assertNotIn("合成小", json.dumps(report, ensure_ascii=False))
            else:
                with self.assertRaises(ValueError):
                    analyze_group(dest)
