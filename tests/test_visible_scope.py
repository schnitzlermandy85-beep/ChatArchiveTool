"""Mac visible selections are partial even when every usable row is analyzed."""
import json
from pathlib import Path
from threading import Event
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from relationship import IdentityRequired, analyze_prepared, inspect_archive, prepare_analysis
from mac_sessions import Selection, _parse
from relationship_report import _duration, _excerpt_range, write_report
from report_public import public_report
from test_core import test_directory as archive_directory


class VisibleScopeTests(unittest.TestCase):
    def setUp(self):
        folder = archive_directory()
        self.root = Path(folder.__enter__())
        self.addCleanup(folder.__exit__, None, None, None)
        self.source = self.root / "PRIVATE_SOURCE"
        self.source.mkdir()
        self.rows = []
        for i, (when, body) in enumerate([
            ("2026-01-31T23:59:55+08:00", "阿辰，能一起讨论一下吗？"),
            ("2026-01-31T23:59:58+08:00", "小李，好的。"),
            ("2026-02-01T00:01:05+08:00", "谢谢！"),
            ("2026-02-05T09:02:03+08:00", "明天上午可以。"),
            ("2026-03-05", "PRIVATE_DATE_HEADING"),
            ("unknown", "PRIVATE_BAD_TIME"),
            (None, "PRIVATE_UNTIMED"),
        ]):
            self.rows.append({
                "id": f"PRIVATE_RAW_ID_{i}", "time": when,
                "sender": {"name": ("小李", "阿辰")[i % 2], "uid": None, "isSelf": i % 2 == 0,
                           "resolutionStatus": "resolved"},
                "text": body, "parts": [{"type": "text"}],
            })
        self.rows[-1]["timestamp"] = 0
        self.manifest = {
            "format": "chatarchive/1", "chat": {"type": "private", "name": "PRIVATE_TITLE"},
            "platform": "WeChat", "analysisEligible": True,
            "identitySource": "user_confirmed_display_name", "timestampPrecision": "minute",
            "historyCompleteness": "visible_messages_only", "skippedRows": 3,
            "warnings": ["PRIVATE_WARNING"], "messageCount": len(self.rows),
        }
        self.save()

    def save(self):
        (self.source / "manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        (self.source / "messages.jsonl").write_text("\n".join(map(json.dumps, self.rows)), encoding="utf-8")

    def assert_scope(self, value):
        for phrase in ("Mac 客户端", "可见", "未覆盖完整历史", "精确到分钟", "手工确认", "未经账号 ID 核验", "3 行"):
            self.assertIn(phrase, str(value))

    def assert_export(self, result):
        self.assert_scope(result["limitations"])
        path = Path(write_report(result, self.root / "out"))
        html = path.read_text(encoding="utf-8")
        saved = (path.parent / "report-data.json").read_text(encoding="utf-8")
        self.assert_scope(html)
        self.assertIn("同一分钟", html)
        self.assertNotIn(">0 秒<", html)
        self.assertIn("3 条时间无效的消息", html)
        for secret in ("PRIVATE_", "小李", "阿辰", "name:", "evidenceIds", str(self.source)):
            self.assertNotIn(secret, saved + html)
        public = json.loads(saved)
        for key in ("historyCompleteness", "identitySource", "timestampPrecision", "skippedRows"):
            self.assertEqual(public["quality"][key], self.manifest[key])
        self.assertEqual(public["stats"]["messageCount"], 4)
        self.assertEqual(public["stats"]["activeDays"], 3)
        self.assertEqual([(day["date"], day["count"]) for day in public["stats"]["dailyCounts"]],
                         [("2026-01-31", 2), ("2026-02-01", 1), ("2026-02-05", 1)])
        self.assertEqual(public["sentiment"]["total"], 4)

    def test_local_report_excludes_untimed_rows_and_does_not_count_capture_skips_twice(self):
        overview = inspect_archive(self.source)
        self.assert_scope(overview["quality"]["warnings"])
        self.assertEqual(overview["quality"]["invalidTimes"], 3)
        self.assertEqual(overview["messageCount"], 7)
        job = prepare_analysis(self.source, "friend", {"mode": "local"})
        self.assertEqual(job["preview"]["coverage"]["sentMessageCount"], 0)
        self.assert_export(analyze_prepared(job, log=lambda _: None))

    def test_one_day_excerpt_uses_verified_counts_and_a_precise_range(self):
        self.rows = self.rows[:2]
        self.manifest["messageCount"] = 2
        self.save()
        job = prepare_analysis(self.source, "friend", {"mode": "local"})
        report = analyze_prepared(job, log=lambda _: None)
        html = Path(write_report(report, self.root / "pair")).read_text(encoding="utf-8")
        self.assertIn("2026-01-31　23:59（UTC+08:00）", html)
        self.assertNotIn("23:59:55", html)
        self.assertIn("图 1　选段中的发言顺序", html)
        self.assertIn("图 2　双方文字中的情感线索", html)
        self.assertNotIn('class="calendar-year"', html)
        self.assertIn("换人次数", html)
        self.assertNotIn("回复样本数", html)
        self.assertLess(html.index('id="table-1"'), html.index('id="figure-1"'))
        self.assertNotIn("PRIVATE_", html)
        self.assertIn("无法据此判断谁更主动", html)

    def test_excerpt_precision_does_not_round_or_invent_times(self):
        self.assertEqual(_duration(.5), "0.5 秒")
        self.assertEqual(_duration(0, minute_precision=True), "同一分钟")
        values = {"start": "2026-01-31T10:05:05+08:00", "end": "2026-01-31T10:06:58+08:00"}
        self.assertIn("10:05:05 至 10:06:58", _excerpt_range(values, "秒", "2026-01-31"))
        self.assertIn("10:05 至 10:06", _excerpt_range(values, "分钟", "2026-01-31"))
        for invalid in (None, "2026-01-31", "2026-01-31T01:30+00:00", "2026-01-31T09:00+08:00"):
            self.assertEqual(_excerpt_range(dict(values, end=invalid), "秒", "2026-01-31"), "2026-01-31")

    def test_other_partial_sources_report_adjacent_messages_without_claiming_mac_capture(self):
        self.rows = self.rows[:2]
        self.manifest["messageCount"] = len(self.rows)
        for scope in ("partial", "selected_messages_only", "screenshots_only"):
            with self.subTest(scope=scope):
                self.manifest["historyCompleteness"] = scope
                self.save()
                job = prepare_analysis(self.source, "friend", {"mode": "local"})
                result = analyze_prepared(job, log=lambda _: None)
                html = Path(write_report(result, self.root / scope)).read_text(encoding="utf-8")
                for text in ("段首条数", "换人次数", "无法据此判断谁更主动", "档案内", "选段中的发言顺序"):
                    self.assertIn(text, html)
                for text in ("会话开启数", "回复样本数", "按回复方归类", "全部有效消息", "Mac 客户端"):
                    self.assertNotIn(text, html)

    def test_confirmed_qq_zip_and_online_preview_declare_restricted_coverage(self):
        self.manifest["platform"] = "QQ"
        self.save()
        bundle = self.root / "PRIVATE_SOURCE.zip"
        with ZipFile(bundle, "w") as archive:
            for file in self.source.iterdir():
                archive.write(file, "chat/" + file.name)
        job = prepare_analysis(bundle, "colleague", {"mode": "ai"})
        preview = job["preview"]
        self.assertEqual(preview["coverage"]["validMessageCount"], 4)
        self.assertEqual(preview["coverage"]["sentMessageCount"], 4)
        self.assertEqual(preview["sample"][0]["time"], "2026-01-31T23:59:00+08:00")
        for phrase in ("PRIVATE_", "小李", "阿辰", "name:"):
            self.assertNotIn(phrase, json.dumps(preview, ensure_ascii=False))
        for text in [b["payloadText"] for b in preview["batches"]] + [preview["synthesis"]["payloadTemplate"]]:
            payload = json.loads(text)
            self.assert_scope(payload["limitations"])
            self.assertIn("可见选段", payload["context"])
        output = {
            "summary": "双方讨论了一项安排。", "findings": [], "suggestions": [],
            "portraits": [{"participantId": person, "description": "参与讨论。",
                           "strengths": [], "communicationNeeds": [], "evidenceIds": [mid]}
                          for person, mid in (("P1", "m1"), ("P2", "m2"))],
        }
        config = {"endpoint": "http://localhost:9137", "model": "test", "apiKey": ""}
        with patch("relationship._request_json", return_value=output):
            report = analyze_prepared(job, config, log=lambda _: None)
        self.assertEqual(report["mode"], "ai")
        self.assert_export(report)

    def test_unconfirmed_selection_cannot_be_promoted_by_choosing_a_self_id(self):
        original = self.manifest.copy()
        for flags in ({"analysisEligible": False}, {"analysisEligible": "true"}, {"analysisEligible": None},
                      {"identitySource": "unknown"}, {"chat": {"type": "unknown"}},
                      {"chat": {"type": "group"}}):
            self.manifest = {**original, **flags}
            self.save()
            with self.subTest(flags=flags):
                self.assertFalse(inspect_archive(self.source)["quality"]["analysisEligible"])
                with self.assertRaisesRegex(ValueError, "核对双方显示昵称"):
                    prepare_analysis(self.source, "friend", {"mode": "ai", "selfId": "name:小李"})

    def test_bridge_preserves_seconds_only_if_all_rows_have_them(self):
        for mixed in (False, True):
            with self.subTest(mixed=mixed):
                rows = [_parse({"sender": row["sender"]["name"], "time": row["time"],
                                "text": row["text"], "timePrecision": "minute" if mixed and i else "second"})
                        for i, row in enumerate(self.rows[:2])]
                source, _ = Selection("WeChat", "PRIVATE_WINDOW", rows, 1, False, "小李").save(
                    self.root, Event(), lambda _: None)
                job = prepare_analysis(source, "friend", {"mode": "ai"})
                preview = job["preview"]
                unit = "分钟" if mixed else "秒"
                self.assertIn("精确到" + unit, preview["payloadText"])
                self.assertNotIn("PRIVATE_WINDOW", preview["payloadText"])
                report = analyze_prepared(job, log=lambda _: None)
                self.assertEqual(report["stats"]["responseDelays"]["P2"]["medianSeconds"], 0 if mixed else 3)
                html = Path(write_report(report, source / "output")).read_text(encoding="utf-8")
                self.assertIn("精确到" + unit, html)
                self.assertIn("同一分钟" if mixed else ">3 秒<", html)
                self.assertNotIn("PRIVATE_WINDOW", html)

    def test_unassigned_self_is_not_guessed_from_first_speaker(self):
        for row in self.rows:
            row["sender"].pop("isSelf")
        self.save()
        with self.assertRaises(IdentityRequired):
            prepare_analysis(self.source, "friend", {"mode": "local"})

    def test_invalid_capture_counters_are_never_echoed(self):
        for counter in ("PRIVATE_INPUT", True, -1, {"name": "PRIVATE_INPUT"}):
            self.manifest["skippedRows"] = counter
            self.save()
            quality = inspect_archive(self.source)["quality"]
            self.assertNotIn("skippedRows", quality)
            quality["skippedRows"] = counter
            self.assertNotIn("skippedRows", public_report({"quality": quality})["quality"])
