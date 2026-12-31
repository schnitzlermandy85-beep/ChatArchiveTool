import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

from test_core import test_directory
from test_relationship_report import sample_report
from group_report import analyze_group, write_group_report
from relationship_report import write_report
from report_history import ReportHistory


def month(name, positive, negative, mixed, unmarked):
    counts = dict(positive=positive, negative=negative, mixed=mixed, unmarked=unmarked)
    return {"month": name, "total": sum(counts.values()), "counts": counts}


class ReportHistoryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(test_directory()))
        self.store = self.root / "private"
        self.history = ReportHistory(self.store)
        self.folder = self.root / "relationship-reports" / "20261003-170000-1a2b3c"
        self.report = sample_report()
        self.report.update(relationship="colleague", relationshipLabel="PRIVATE_label",
                           selfRole="manager", selfRoleLabel="PRIVATE_role", apiKey="PRIVATE_token",
                           summary="PRIVATE_summary", analysisRequirements="PRIVATE_prompt")
        self.report["participants"][0]["name"] = "PRIVATE_name"
        self.report["evidence"][0]["text"] = "PRIVATE_text"
        self.report["sentiment"] = {"monthly": [month("2026-01", 0, 0, 0, 0),
                                                month("2025-12", 1, 0, 0, 0)]}
        self.report["stats"]["textMessageCount"] = 1

    def publish(self):
        write_report(self.report, self.folder)
        return self.history.record(self.folder, self.report)

    def group(self, timestamp="2026-01-10T10:00:00+08:00"):
        folder = self.folder.with_name("20261104-120000-123abc")
        lines = [json.dumps({"time": timestamp, "sender": {"uid": f"PRIVATE_{i}"},
                             "text": "PRIVATE_chat"}) for i in range(5)]
        (self.root / "messages.jsonl").write_text("\n".join(lines), encoding="utf-8")
        data = analyze_group(self.root)
        data["generatedAt"] = "2026-11-04T12:00:00+08:00"
        write_group_report(data, folder)
        return self.history.record(folder, data)

    def test_lazy_private_restart_and_remove_only_bookmarks(self):
        self.assertEqual(self.history.entries(), [])
        self.history.clear()
        self.assertFalse(self.store.exists())
        group = self.group()
        pair = self.publish()
        fresh = ReportHistory(self.store)
        self.assertEqual(fresh.entries(), [group, pair])
        self.assertIn("同事", pair["label"])
        self.assertIn("上级", pair["label"])
        self.assertEqual(set(pair), {"id", "label", "mode", "messageCount", "activeDays", "generatedAt",
                                     "start", "end", "available"})
        self.assertEqual(fresh.resolve(pair["id"]), self.folder)
        self.assertEqual(fresh.read_html(pair["id"]), (self.folder / "report.html").read_bytes())
        index = next(self.store.glob("*.json")).read_text(encoding="utf-8")
        self.assertNotIn("PRIVATE_", index)
        self.assertNotIn("monthly", index)
        public = json.dumps([fresh.entries(), fresh.compare(pair["id"])], ensure_ascii=False)
        self.assertNotIn("PRIVATE_", public)
        self.assertNotIn(self.root.name, public)
        fresh.forget(group["id"])
        self.assertEqual(self.history.entries(), [pair])
        with self.assertRaises(ValueError):
            fresh.resolve(group["id"])
        self.history.clear()
        self.assertEqual(fresh.entries(), [])
        self.assertEqual(len(list(self.folder.parent.glob("*/report.html"))), 2)
        self.assertEqual(len(list(self.folder.parent.glob("*/report-data.json"))), 2)

    def test_compare_reads_published_data_skips_calendar_gaps_and_absent_group_sentiment(self):
        stats = self.report["stats"]
        stats["dateRange"]["start"] = "2025-11-30"
        stats["monthlyCounts"][0]["month"] = "2025-11"
        stats["monthlyCounts"].append({"month": "2025-12", "count": 0})
        self.report["sentiment"]["monthly"][1]["month"] = "2025-11"
        self.report["aiStatus"]["state"] = "failed"
        self.report["mode"] = "local"
        pair = self.publish()
        self.assertEqual(pair["mode"], "local_fallback")
        self.report["sentiment"]["monthly"].clear()  # in-memory edits must have no effect
        one, = self.history.compare(pair["id"])["series"]
        self.assertEqual([m["month"] for m in one["monthly"]], ["2025-11", "2026-01"])
        self.assertEqual(one["monthly"][0]["counts"]["positive"], 1)
        self.assertEqual(one["monthly"][1]["textCount"], 0)
        self.assertEqual(one["monthly"][1]["messageCount"], 2)
        group = self.group()
        comparison = self.history.compare(group["id"], pair["id"])
        self.assertTrue(comparison["limitations"])
        first, second = comparison["series"]
        self.assertEqual(second, one)
        self.assertEqual(first["monthly"], [{"month": "2026-01", "messageCount": 5,
                                            "counts": None, "textCount": None}])

    def test_no_group_dates_does_not_invent_any_month(self):
        group = self.group(None)
        self.assertIsNone(group["start"])
        self.assertIsNone(group["end"])
        comparison = self.history.compare(group["id"])
        self.assertEqual(comparison["series"][0]["monthly"], [])
        self.assertIn("无法归入月份", "".join(comparison["limitations"]))

    def test_missing_directory_invalid_id_and_strict_artifact_names(self):
        entry = self.publish()
        for value in ("../../../report.html", str(self.folder), None, [entry["id"]]):
            with self.assertRaises(ValueError):
                self.history.resolve(value)
        moved = self.folder.rename(self.root / "elsewhere")
        self.assertFalse(ReportHistory(self.store).entries()[0]["available"])
        with self.assertRaises(ValueError):
            self.history.record(moved, self.report)
        for action in (self.history.resolve, self.history.compare):
            with self.assertRaises(ValueError) as error:
                action(entry["id"])
            self.assertNotIn(str(self.folder), str(error.exception))
        self.history.forget(entry["id"])
        self.assertTrue((moved / "report.html").exists())

    def test_detect_replaced_report_or_injected_index_path(self):
        entry = self.publish()
        for filename in ("report-data.json", "report.html"):
            file = self.folder / filename
            original = file.read_bytes()
            file.write_bytes(original + b" ")
            for action in (self.history.resolve, self.history.read_html, self.history.compare):
                with self.assertRaises(ValueError):
                    action(entry["id"])
            file.write_bytes(original)
        copy = self.folder.with_name("20261003-170000-abcdef")
        shutil.copytree(self.folder, copy)
        index = next(self.store.glob("*.json"))
        index.write_text(index.read_text(encoding="utf-8").replace(self.folder.name, copy.name), encoding="utf-8")
        with self.assertRaises(ValueError):
            ReportHistory(self.store).resolve(entry["id"])
        self.history.clear()
        self.assertTrue((copy / "report.html").is_file())

    def test_symlink_even_with_identical_contents_is_not_a_registered_file(self):
        entry = self.publish()
        for path in (self.folder / "report.html", self.folder / "report-data.json", self.folder.parent):
            actual = path.rename(self.root / ("moved-" + path.name))
            try:
                path.symlink_to(actual, target_is_directory=actual.is_dir())
            except OSError as exc:
                if getattr(exc, "winerror", None) == 1314:
                    self.skipTest("Creating symlinks requires Developer Mode on Windows")
                raise
            self.assertFalse(self.history.entries()[0]["available"])
            with self.assertRaises(ValueError):
                self.history.resolve(entry["id"])
            path.unlink()
            actual.rename(path)

    def test_reject_inconsistent_monthly_aggregates(self):
        self.report["sentiment"]["monthly"][0]["total"] = 999
        entry = self.publish()
        with self.assertRaisesRegex(ValueError, "月度"):
            self.history.compare(entry["id"])

    def test_failed_atomic_replace_preserves_previous_bookmarks(self):
        pair = self.publish()
        with patch("report_history.os.replace", side_effect=OSError("PRIVATE_path")):
            with self.assertRaisesRegex(ValueError, "保存") as error:
                self.group()
        self.assertNotIn("PRIVATE_", str(error.exception))
        self.assertEqual(ReportHistory(self.store).entries(), [pair])
        self.assertEqual(len(list(self.store.iterdir())), 2)
