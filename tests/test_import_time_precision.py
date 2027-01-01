"""Synthetic local inputs only. Never start an app, AX helper or AI provider."""
import datetime as dt
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from analysis_input import message_time
from core import bundle
from group_report import analyze_group
from mac_sessions import Selection, _parse
from relationship import IdentityRequired, analyze_prepared, inspect_archive, prepare_analysis
from relationship_report import write_report
from wechat_adapter import bundle_wechat


def quiet(_):
    pass


class ImportTimeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("socket.socket", side_effect=AssertionError("offline only")))
        self.enterContext(patch("mac_sessions._run", side_effect=AssertionError("no AX")))

    def write(self, name, data):
        path = self.root / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def qq(self, rows, **meta):
        messages = [
            {"id": i + 1, "sender": {"uid": f"user{i % 2}", "name": f"测试{i % 2}", "isSelf": i % 2 == 0},
             "content": {"elements": [{"type": "text", "data": {"text": "合成消息"}}]}, **row}
            for i, row in enumerate(rows)
        ]
        return self.write("qq.json", {"chatInfo": {"chatType": 1}, "messages": messages, **meta})

    def wechat(self, rows, *, filters=None, **meta):
        messages = [
            {"local_id": i + 1, "sender": f"测试{i % 2}", "is_self": i % 2 == 0,
             "sender_username": f"user{i % 2}", "type_code": 1, "content": "合成消息", **row}
            for i, row in enumerate(rows)
        ]
        source = self.write("chat_full_parsed.json", {"exporter_version": "synthetic", "chat_type": "private",
                                                    "messages": messages, **meta})
        dest = self.root / "wx"
        bundle_wechat(source, dest, transcribe=False, log=quiet, filters=filters)
        return dest

    def offline(self, source):
        job = prepare_analysis(source, "colleague", {"mode": "local"}, require_identity=True)
        return analyze_prepared(job, log=quiet)

    def assert_same_minute(self, source):
        report = self.offline(source)
        self.assertEqual(report["quality"]["timestampPrecision"], "minute")
        stats = report["stats"]
        self.assertEqual(stats["dateRange"], {"start": "2026-10-01T10:30:00+08:00",
                                             "end": "2026-10-01T10:30:00+08:00"})
        self.assertEqual(stats["sessions"]["initiations"], {"P1": 1, "P2": 0})
        self.assertEqual(stats["responseDelays"]["P2"]["count"], 1)
        html = Path(write_report(report, self.root / "out")).read_text(encoding="utf-8")
        self.assertIn("同一分钟", html)
        self.assertNotIn(">0 秒<", html)

    def test_mac_mixed_precision_preserves_window_order_within_minute(self):
        rows = [_parse({"sender": name, "text": "合成消息", "time": stamp, "timePrecision": unit})
                for name, stamp, unit in (("合成甲", "2026-10-01T02:30:45Z", "second"),
                                          ("合成乙", "2026-10-01T10:30:00+08:00", "minute"))]
        for platform in ("QQ", "WeChat"):
            with self.subTest(platform=platform):
                selection = Selection(platform, "合成窗口", rows, 0, False, "合成甲")
                self.assertEqual(selection.rows, rows)
                source, meta = selection.save(self.root, Event(), quiet)
                self.assertLessEqual(dt.datetime.fromisoformat(meta["firstTime"]),
                                     dt.datetime.fromisoformat(meta["lastTime"]))
                self.assert_same_minute(source)

    def test_mac_exact_seconds_still_sort_and_preserve_delay(self):
        rows = [_parse({"sender": name, "text": "合成消息", "time": stamp, "timePrecision": "second"})
                for name, stamp in (("合成乙", "2026-10-01T02:30:45Z"), ("合成甲", "2026-10-01T10:30:20+08:00"))]
        source, _ = Selection("WeChat", "合成窗口", rows, 0, False, "合成甲").save(self.root, Event(), quiet)
        report = self.offline(source)
        self.assertEqual(report["quality"]["timestampPrecision"], "second")
        self.assertEqual(report["stats"]["responseDelays"]["P2"]["medianSeconds"], 25)

    def test_wechat_placeholder_uses_real_iso_and_untimed_is_not_midnight(self):
        rows = [{"timestamp": 0, "time": "2026-10-01T02:30:45Z"}, {"time": "2026-10-01 10:33:46"},
                {"time": "2026-10-01"}, {"timestamp": 0}, {"timestamp": False}]
        src = self.wechat(rows)
        archive = [json.loads(line) for line in (src / "messages.jsonl").read_bytes().splitlines()]
        self.assertEqual(len(archive), 5)
        self.assertTrue(all(row["time"] is None and row["timestamp"] is None for row in archive[2:]))
        self.assertEqual(json.loads((src / "manifest.json").read_bytes())["lastTime"], archive[1]["time"])
        report = self.offline(src)
        self.assertEqual(report["quality"]["invalidTimes"], 3)
        self.assertEqual(report["stats"]["messageCount"], 2)
        self.assertEqual(report["stats"]["activeDays"], 1)
        self.assertEqual(report["stats"]["responseDelays"]["P2"]["medianSeconds"], 181)
        filtered = self.wechat(rows, filters={"endTime": 1790823600})
        self.assertEqual(inspect_archive(filtered)["messageCount"], 2)

    def test_wechat_numeric_time_and_milliseconds_remain_valid(self):
        src = self.wechat([{"time": 1790820000}, {"timestamp": 1790820004500}])
        report = self.offline(src)
        self.assertEqual(report["stats"]["responseDelays"]["P2"]["medianSeconds"], 4.5)

    def test_wechat_inferred_and_declared_minutes_survive_iso_conversion(self):
        for other, flags in (({"time": "2026-10-01 10:30"}, {}),
                             ({"time": "2026-10-01 10:30:51"}, {"timestampPrecision": "minute"})):
            with self.subTest(flags=flags):
                src = self.wechat([{"time": "2026-10-01 10:30:45"}, other], **flags)
                self.assert_same_minute(src)

    def test_qq_direct_without_media_and_with_paired_media_keep_minutes(self):
        media = self.root / "media.zip"
        with ZipFile(media, "w") as archive:
            archive.writestr("data/manifest.json", json.dumps({"chunks": [{"file": "data/a.js"}]}))
            archive.writestr("data/a.js", '\n'.join(json.dumps({"id": f"msg-{i}"}) for i in (1, 2)))
        for last, meta in (({"time": "2026-10-01T02:30Z"}, {}),
                           ({"time": "2026-10-01T02:30:56Z", "timestampPrecision": "minute"}, {}),
                           ({"time": "2026-10-01T02:30:56Z"}, {"timestampPrecision": "minute"})):
            with self.subTest(last=last, meta=meta):
                raw = self.qq([{"time": "2026-10-01T10:30:45+08:00"}, last], **meta)
                self.assert_same_minute(raw)
                for index, paired in enumerate((None, media)):
                    dest = self.root / f"qq{index}"
                    summary = bundle(raw, paired, dest, transcribe=False, log=quiet)
                    self.assertEqual(summary["timestampPrecision"], "minute")
                    self.assert_same_minute(dest)

    def test_qq_invalid_dates_and_groups_keep_distinct_denominators(self):
        raw = self.qq([{"timestamp": 1790820000, "time": "2026-10-01"},
                       {"timestamp": 1790820060000}, {"time": "2026-10-01"}, {"timestamp": "0"}])
        for group in (False, True):
            dest = self.root / str(group)
            bundle(raw, None, dest, transcribe=False, log=quiet, group_chat=group)
            if group:
                stats = analyze_group(dest)["stats"]
                self.assertEqual((stats["messageCount"], stats["invalidTimeCount"]), (4, 2))
                self.assertEqual(sum(stats["hourCounts"]), 2)
            else:
                for src in (raw, dest):
                    report = self.offline(src)
                    self.assertEqual(report["quality"]["invalidTimes"], 2)
                    self.assertEqual(report["stats"]["responseDelays"]["P2"]["medianSeconds"], 60)

    def test_naive_and_zoned_times_and_explicit_midnight_remain_valid(self):
        expected = dt.datetime.fromisoformat("2026-10-01T00:00:00+08:00")
        for value in ("2026-10-01 00:00:00", "2026-09-30T16:00:00Z", "20261001T000000+0800",
                      "2026-09-30T09:00:00-07:00"):
            self.assertEqual(message_time({"time": value}), (expected, "second"))
        for invalid in (None, False, 0, "0", "NaN", "2026-10-01", "bad timestamp"):
            self.assertEqual(message_time({"timestamp": invalid}), (None, None))

    def test_time_normalization_does_not_supply_a_missing_identity(self):
        raw = self.qq([{"time": "2026-10-01 10:30", "sender": {"name": "甲"}},
                       {"time": "2026-10-01 10:31", "sender": {"name": "乙"}}])
        with self.assertRaises(IdentityRequired):
            self.offline(raw)
