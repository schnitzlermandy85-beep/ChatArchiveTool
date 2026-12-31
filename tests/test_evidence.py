"""Synthetic excerpts stay scoped to a single analysis and its redacted rows."""
import datetime as dt
import gc
import json
from pathlib import Path
import tempfile
import unittest
import weakref

from evidence import EvidenceIndex
from relationship import analyze_prepared, prepare_analysis
from relationship_report import write_report


class Records(list):
    """Weak-referenceable list to verify the source is not retained."""


def fixture(size=7):
    start = dt.datetime(2026, 12, 30, 23, 58, 23, tzinfo=dt.timezone.utc)
    records = Records(
        {"id": f"m{i}", "sourceId": f"PRIVATE_SOURCE_{i}", "senderId": "PRIVATE_PERSON",
         "when": start + dt.timedelta(minutes=i - 1), "participantId": "P1" if i % 2 else "P2",
         "text": f"合成片段 {i}，呼叫测例乙", "original": "PRIVATE_ORIGINAL"}
        for i in range(1, size + 1)
    )
    return {"_sourcePath": "PRIVATE_PATH", "_records": records,
            "preview": {"redaction": {"enabled": True}, "quality": {},
                        "participants": [{"id": "P1", "name": "测例甲"}, {"id": "P2", "name": "测例乙"}]}}


def finding(*ids):
    return {"title": "与测例甲协商", "evidenceIds": list(ids), "observation": "PRIVATE_EXTRA"}


class EvidenceTests(unittest.TestCase):
    def test_deduplicated_windows_have_local_time_anonymous_labels_and_no_source_data(self):
        prepared = fixture()
        report = {"findings": [finding("m4", "m3", "m4")], "mode": "ai",
                  "portraits": [{"participantId": "P2", "evidenceIds": ["m4", "m3"]}]}
        index = EvidenceIndex(prepared, report)
        self.assertTrue(index.available)
        result = index.read()
        self.assertTrue(result["ai"])
        self.assertEqual(len(result["messages"]), 6)
        self.assertEqual(result["messages"][0]["time"], "2026-12-31 07:58:23")
        self.assertEqual(result["messages"][1]["speaker"], "对方")
        first, second = result["groups"]
        self.assertEqual(first["number"], "3.1")
        self.assertEqual(first["title"], "与本人协商")
        self.assertEqual(first["anchors"], [{"at": 2, "start": 0, "end": 4}, {"at": 3, "start": 1, "end": 5}])
        self.assertEqual(second["number"], "4.2")
        self.assertEqual(second["anchors"], [first["anchors"][1]])
        encoded = json.dumps(result, ensure_ascii=False)
        for secret in ("PRIVATE", "测例", "m4", "合成片段 7", "sourceId", "evidenceIds"):
            self.assertNotIn(secret, encoded)
        result["messages"][0]["text"] = "edited"
        self.assertNotIn("edited", index.read()["messages"][0]["text"])

    def test_windows_stop_at_session_boundary_and_retain_media_placeholders(self):
        prepared = fixture()
        records = prepared["_records"]
        prepared["preview"]["quality"]["timestampPrecision"] = "minute"
        records[0]["when"] -= dt.timedelta(minutes=30)
        records[1]["text"] = ""
        records[3]["when"] = records[2]["when"] + dt.timedelta(minutes=30)
        records[4]["when"] = records[3]["when"] + dt.timedelta(minutes=30, seconds=1)
        data = EvidenceIndex(prepared, {"findings": [finding("m2", "m3")]}).read()
        self.assertTrue(data["minutePrecision"])
        self.assertEqual(data["groups"][0]["anchors"], [{"at": 1, "start": 0, "end": 2}])
        self.assertEqual(len(data["messages"]), 3)
        self.assertTrue(data["messages"][0]["mediaOnly"])
        self.assertEqual(data["messages"][0]["time"], "2026-12-31 07:59")
        self.assertIn("片段 4", data["messages"][2]["text"])

    def test_failure_and_stale_or_forged_ids_never_fall_back_to_another_message(self):
        prepared = fixture()
        prepared["_records"][2]["id"] = "m9"
        for report in (None, {}, {"findings": [finding("m3", "m09", "m-2", "m0", "m20", [], "PRIVATE_SOURCE_1")]},
                       {"portraits": [{"participantId": "P2", "evidenceIds": ["m1"]}]}):
            with self.subTest(report=report):
                index = EvidenceIndex(prepared, report)
                self.assertFalse(index.available)
                self.assertEqual(index.read(), {})
        prepared["preview"]["redaction"]["enabled"] = False
        self.assertFalse(EvidenceIndex(prepared, {"findings": [finding("m1")]}).available)
        prepared["preview"]["redaction"]["enabled"] = True
        prepared["preview"]["quality"]["isGroup"] = True
        self.assertFalse(EvidenceIndex(prepared, {"findings": [finding("m1")]}).available)

    def test_large_input_is_not_retained_and_excerpts_are_bounded(self):
        prepared = fixture(10000)
        ref = weakref.ref(prepared["_records"])
        prepared["_records"][1]["text"] = "文" * 50000 + "PRIVATE_END"
        report = {"findings": [finding(*(f"m{j * 100 + i * 6 + 2}" for i in range(16))) for j in range(6)]}
        index = EvidenceIndex(prepared, report)
        del prepared
        gc.collect()
        self.assertIsNone(ref())
        data = index.read()
        self.assertLessEqual(len(data["messages"]), 6 * 4 * 5)
        self.assertEqual(data["groups"][0]["total"], 16)
        self.assertEqual(len(data["groups"][0]["anchors"]), 4)
        self.assertEqual(len(data["messages"][1]["text"]), 360)
        self.assertTrue(data["messages"][1]["clipped"])
        self.assertNotIn("PRIVATE_END", json.dumps(data))

    def test_real_local_report_does_not_publish_excerpts(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "messages.jsonl"
            entries = [
                {"id": f"PRIVATE_ID_{i}", "time": f"2026-10-02T18:0{i}:00+08:00",
                 "sender": {"uid": f"person{i}", "name": f"姓名{i}", "isSelf": i == 1},
                 "text": text}
                for i, text in enumerate(("姓名2，周末去看展？仅用于现场核对", "联系我 13812345678"), 1)
            ]
            source.write_text("\n".join(map(json.dumps, entries)), encoding="utf-8")
            prepared = prepare_analysis(source, "friend", {"mode": "local"})
            report = analyze_prepared(prepared, log=lambda _: None)
            view = EvidenceIndex(prepared, report)
            self.assertTrue(view.available)
            response = json.dumps(view.read(), ensure_ascii=False)
            self.assertIn("仅用于现场核对", response)
            for secret in ("13812345678", "姓名2", "PRIVATE_ID"):
                self.assertNotIn(secret, response)
            write_report(report, folder)
            for name in ("report.html", "report-data.json"):
                exported = (folder / name).read_text(encoding="utf-8")
                for field in ("仅用于现场核对", "evidenceIds", "PRIVATE_ID", "evidence-messages", "analysis/evidence"):
                    self.assertNotIn(field, exported)
