"""Only verified capture counters may leave a multi-screen Mac selection."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from analysis_input import visible_capture_counts, visible_capture_note
from group_report import analyze_group, write_group_report
from relationship import analyze_prepared, inspect_archive, prepare_analysis
from relationship_report import write_report
from report_public import public_report


VISIBLE = "visible_messages_only"
COUNTS = {"visibleScreenCount": 3, "overlapRows": 6, "skippedRows": 2}


class MultiscreenReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        no_network = patch("urllib.request.build_opener", side_effect=AssertionError("no network"))
        no_network.start()
        self.addCleanup(no_network.stop)

    def archive(self, *, group=False, **fields):
        manifest = {"format": "chatarchive/1", "platform": "WeChat", "messageCount": 6,
                    "chat": {"type": "group" if group else "private", "name": "PRIVATE_WINDOW"},
                    "isGroup": group, "analysisEligible": not group, "historyCompleteness": VISIBLE,
                    "timestampPrecision": "minute", "warnings": ["PRIVATE_WARNING"],
                    "captureScreens": ["PRIVATE_SCREEN"], **fields}
        if not group:
            manifest["identitySource"] = "user_confirmed_display_name"
        rows = [{"id": f"PRIVATE_ROW_{i}", "time": f"2026-12-01T18:0{i}:00+08:00",
                 "sender": {"name": f"PRIVATE_NAME_{i % (3 if group else 2)}",
                            "isSelf": not group and i % 2 == 0, "resolutionStatus": "resolved"},
                 "text": f"合成文字 {i}", "parts": [{"type": "text"}]} for i in range(6)]
        (self.root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (self.root / "messages.jsonl").write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
        return self.root

    def assert_note(self, text):
        self.assertIn("手动选取 3 屏，已去掉 6 条重叠记录", text)
        self.assertIn("另有 2 次未能核对", text)
        self.assertIn("可能重复计入", text)
        self.assertNotIn("2 行", text)
        self.assertNotIn("PRIVATE_", text)

    def assert_export(self, report, writer):
        path = Path(writer(report, self.root / "result"))
        html = path.read_text(encoding="utf-8")
        public = path.with_name("report-data.json").read_text(encoding="utf-8")
        self.assert_note(html)
        self.assertNotIn("PRIVATE_", public)
        data = json.loads(public)
        for item in (report, data):
            self.assertEqual({k: item["quality"][k] for k in COUNTS}, COUNTS)
            self.assertEqual(item["stats"]["messageCount"], 6)
            self.assertEqual(item["stats"]["textMessageCount"], 6)
        return html

    def test_pair_inspection_offline_report_and_ai_preview_share_capture_scope(self):
        folder = self.archive(**COUNTS)
        inspection = inspect_archive(folder)
        self.assertEqual(inspection["messageCount"], 6)
        self.assert_note(str(inspection["quality"]["warnings"]))
        for mode in ("local", "ai"):
            job = prepare_analysis(folder, "friend", {"mode": mode})
            preview = job["preview"]
            self.assertEqual({k: preview["quality"][k] for k in COUNTS}, COUNTS)
            self.assertEqual(preview["coverage"]["validTextMessageCount"], 6)
            if mode == "ai":
                self.assertEqual(preview["coverage"]["sentMessageCount"], 6)
                for text in [b["payloadText"] for b in preview["batches"]] + [preview["synthesis"]["payloadTemplate"]]:
                    self.assertNotIn("PRIVATE_", text)
                    payload = json.loads(text)
                    self.assert_note(str(payload["limitations"]))
                    self.assertTrue(payload["limitedHistory"])
                    self.assertEqual(payload["statistics"]["messageCount"], 6)
            else:
                report = analyze_prepared(job, log=lambda _: None)
                self.assert_note(str(report["limitations"]))
                self.assertIn("未覆盖完整历史", self.assert_export(report, write_report))

    def test_group_report_uses_same_counts_and_revalidates_before_writing(self):
        report = analyze_group(self.archive(group=True, **COUNTS))
        self.assertIn("不能代表完整群聊", self.assert_export(report, write_group_report))
        report["quality"]["overlapRows"] = "PRIVATE_VALUE"
        path = Path(write_group_report(report, self.root / "edited"))
        public = path.with_name("report-data.json").read_text(encoding="utf-8")
        html = path.read_text(encoding="utf-8")
        self.assertNotIn("PRIVATE_", html + public)
        self.assertNotIn("手动选取", html)
        self.assertTrue(COUNTS.keys().isdisjoint(json.loads(public)["quality"]))

    def test_strict_pair_bounds_and_scope_at_import_and_public_projection(self):
        for screens, overlap in ((2, 2), (20, 38), (20, 80_000)):
            counts = {"visibleScreenCount": screens, "overlapRows": overlap, "skippedRows": 0}
            quality = {"historyCompleteness": VISIBLE, **counts}
            self.assertEqual(visible_capture_counts(quality), counts)
            self.assertNotIn("未能核对", visible_capture_note(quality))
        invalid = [{"visibleScreenCount": 2}, {"overlapRows": 4}]
        for field, values in (("visibleScreenCount", (1, 21, 3.0, True, "3", {}, None)),
                              ("overlapRows", (3, 80_001, 6.0, False, "6", ["PRIVATE"], None))):
            invalid.extend({**COUNTS, field: value} for value in values)
        invalid.extend({**COUNTS, "historyCompleteness": scope}
                       for scope in ("partial", "unknown", "complete", "selected_messages_only", "screenshots_only"))
        for fields in invalid:
            with self.subTest(fields=fields):
                raw = {"historyCompleteness": VISIBLE, **fields}
                self.assertFalse(visible_capture_note(raw))
                self.assertTrue(COUNTS.keys().isdisjoint(public_report({"quality": raw})["quality"]))
                self.assertTrue(COUNTS.keys().isdisjoint(inspect_archive(self.archive(**fields))["quality"]))
                group = analyze_group(self.archive(group=True, **fields))
                self.assertTrue(COUNTS.keys().isdisjoint(group["quality"]))

    def test_single_screen_uses_rows_and_invalid_skips_do_not_discard_valid_joins(self):
        single = inspect_archive(self.archive(skippedRows=2))["quality"]
        self.assertIn("2 行未能核对", str(single["warnings"]))
        self.assertNotIn("手动选取", str(single["warnings"]))
        for skipped in ("PRIVATE", False, -1, 2**63):
            quality = inspect_archive(self.archive(**{**COUNTS, "skippedRows": skipped}))["quality"]
            self.assertNotIn("skippedRows", quality)
            self.assertIn("手动选取 3 屏", str(quality["warnings"]))
