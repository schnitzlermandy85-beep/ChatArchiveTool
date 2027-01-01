"""Check explicit group links using local synthetic timestamps and identities."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core import bundle
from group_report import analyze_group, write_group_report
from wechat_adapter import bundle_wechat


def message(mid, uid, clock, **fields):
    return {
        "id": f"PRIVATE-{mid}", "sender": {"uid": f"PRIVATE-{uid}"} if uid else {},
        "time": f"2026-10-01T{clock}+08:00" if clock else None,
        "text": "PRIVATE 合成记录", **fields,
    }


class ReplyTimeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("socket.socket", side_effect=AssertionError("offline only")))

    def report(self, rows, **meta):
        manifest = {"isGroup": True, "messageCount": len(rows), **meta}
        (self.root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (self.root / "messages.jsonl").write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
        report = analyze_group(self.root)
        stats = report["stats"]
        self.assertEqual(stats["replyCandidateCount"],
                         stats["replyCount"] + stats["unresolvedReplyCount"] + stats["selfReplyCount"])
        self.assertEqual(stats["replyCount"], sum(item["count"] for item in stats["replyEdges"]))
        self.assertNotIn("PRIVATE", json.dumps(report))
        return report

    def test_future_message_rejected_in_either_file_order_even_with_matching_uid(self):
        for uid in (None, "PRIVATE-b"):
            rows = [message("m1", "a", "10:00", replyToId="PRIVATE-m4", replyToUid=uid),
                    message("m4", "b", "10:02")]
            for order in (rows, rows[::-1]):
                with self.subTest(uid=uid, first=order[0]["id"]):
                    report = self.report(order)
                    stats = report["stats"]
                    self.assertEqual(stats["replyCandidateCount"], 1)
                    self.assertEqual(stats["unresolvedReplyCount"], 1)
                    self.assertEqual(stats["replyStatus"], "unresolved")
                    self.assertEqual(stats["replyEdges"], [])
        path = Path(write_group_report(report, self.root / "output"))
        html = path.read_text(encoding="utf-8")
        self.assertIn("被引用的消息明确晚于回复", html)
        self.assertNotIn('<svg class="network"', html)
        self.assertNotIn("PRIVATE", html + path.with_name("report-data.json").read_text(encoding="utf-8"))

    def test_timezones_and_row_order_do_not_hide_real_earlier_targets(self):
        rows = [message(1, "a", "10:00:01", replyToId="PRIVATE-2"),
                message(2, "b", None, time="2026-10-01T02:00:00Z"),
                message(3, "a", "10:00:01", replyToId="PRIVATE-4"),
                message(4, "b", None, time="2026-09-30T19:00:02-07:00")]
        for order in (rows, rows[::-1]):
            stats = self.report(order)["stats"]
            self.assertEqual(stats["replyCount"], 1)
            self.assertEqual(stats["unresolvedReplyCount"], 1)
            self.assertEqual(stats["replyStatus"], "verified")

    def test_overlap_with_minute_precision_never_depends_on_line_order(self):
        for start, target, row_flag, manifest, expected in (
            ("10:00", "10:00:59.999", {}, {}, 1),
            ("10:00:04", "10:00:56", {"timestampPrecision": "minute"}, {}, 1),
            ("10:00:04", "10:00:56", {}, {"timestampPrecision": "minute"}, 1),
            ("10:00:04", "10:00:56", {}, {"historyCompleteness": "visible_messages_only"}, 1),
            ("10:00:04", "10:00:04", {}, {}, 1),
            ("10:00:04", "10:00:05", {}, {}, 0),
            ("10:00", "10:01:00", {}, {}, 0),
            ("10:00:59", "10:01", {}, {}, 0),
        ):
            rows = [message(1, "a", start, replyToId="PRIVATE-2"), message(2, "b", target, **row_flag),
                    message(3, "c", "09:59")]
            for order in (rows, rows[::-1]):
                with self.subTest(start=start, target=target, manifest=manifest, first=order[0]["id"]):
                    stats = self.report(order, **manifest)["stats"]
                    self.assertEqual(stats["replyCount"], expected)
                    self.assertEqual(stats["unresolvedReplyCount"], 1 - expected)

    def test_untimed_rows_and_member_only_links_keep_their_identity_rules(self):
        rows = [message(1, "a", None, replyToId="PRIVATE-2"),
                message(2, "b", "10:30:00"),
                message(3, "a", "10:00:00", replyToId="PRIVATE-4"),
                message(4, "b", None),
                message(5, "a", "09:00:00", replyToUid="PRIVATE-b"),
                message(6, "a", "10:00:00", replyToId="PRIVATE-missing", replyToUid="PRIVATE-b"),
                message(7, None, "10:00:00", replyToId="PRIVATE-4"),
                message(8, "a", "10:31:00", replyToId="PRIVATE-7")]
        stats = self.report(rows)["stats"]
        self.assertEqual(stats["invalidTimeCount"], 2)
        self.assertEqual(stats["unknownSenderCount"], 1)
        self.assertEqual(stats["replyCount"], 3)
        self.assertEqual(stats["unresolvedReplyCount"], 3)
        self.assertEqual(stats["replyEdges"], [{"from": 1, "to": 2, "count": 3}])

    def test_future_self_link_is_unresolved_and_valid_self_link_is_separate(self):
        rows = [message(1, "a", "10:00:00", replyToId="PRIVATE-2"),
                message(2, "a", "10:00:01", replyToId="PRIVATE-1")]
        stats = self.report(rows)["stats"]
        self.assertEqual(stats["replyStatus"], "self_and_unresolved")
        self.assertEqual(stats["selfReplyCount"], 1)
        self.assertEqual(stats["unresolvedReplyCount"], 1)
        self.assertEqual(stats["replyEdges"], [])

    def test_qq_and_wechat_importers_preserve_the_message_link_for_validation(self):
        qq = {"chatInfo": {"type": "group"}, "messages": [
            {"id": 1, "timestamp": 1790820000, "sender": {"uid": "PRIVATE-a"},
             "content": {"elements": [{"type": "reply", "data": {"referencedMessageId": 2}}]}},
            {"id": 2, "timestamp": 1790820120000, "sender": {"uid": "PRIVATE-b"},
             "content": {"elements": [{"type": "text", "data": {"text": "PRIVATE"}}]}},
        ]}
        wx = {"exporter_version": "synthetic", "chat_type": "group", "messages": [
            {"local_id": 1, "server_id": 101, "timestamp": 1790820000, "sender_username": "PRIVATE-a",
             "reply_to_server_id": 102, "content": "PRIVATE"},
            {"local_id": 2, "server_id": 102, "timestamp": 1790820120000, "sender_username": "PRIVATE-b",
             "content": "PRIVATE"},
        ]}
        for platform, data in (("QQ", qq), ("WeChat", wx)):
            with self.subTest(platform=platform):
                src, dest = self.root / "input.json", self.root / platform
                src.write_text(json.dumps(data), encoding="utf-8")
                if platform == "QQ":
                    bundle(src, None, dest, transcribe=False, log=lambda _: None)
                else:
                    bundle_wechat(src, dest, transcribe=False, log=lambda _: None)
                rows = [json.loads(line) for line in (dest / "messages.jsonl").read_bytes().splitlines()]
                self.assertEqual(str(rows[0]["replyToId"]), str(rows[1]["id"]))
                stats = analyze_group(dest)["stats"]
                self.assertEqual((stats["replyCount"], stats["unresolvedReplyCount"]), (0, 1))
                self.assertNotIn("PRIVATE", json.dumps(stats))
