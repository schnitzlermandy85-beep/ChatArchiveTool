import copy
import unittest
from xml.etree import ElementTree as ET

from report_monthly import monthly_figure


def month(key, positive=0, negative=0, mixed=0, unmarked=0):
    return {"month": key, "total": positive + negative + mixed + unmarked,
            "counts": dict(positive=positive, negative=negative, mixed=mixed, unmarked=unmarked)}


class MonthlyFigureTests(unittest.TestCase):
    def test_requires_two_months_with_text(self):
        for data in [None, {}, {"monthly": []}, {"monthly": [month("2026-03", 50), month("2026-04")]}]:
            self.assertEqual(monthly_figure(data), "")

    def test_gaps_cross_years_and_exact_composition(self):
        data = {"monthly": [month("2026-02", 1, 1, 1, 1), month("2025-12", 7, 0, 0, 3)]}
        original = copy.deepcopy(data)
        result = monthly_figure(data)
        self.assertEqual(data, original)
        root = ET.fromstring(result)
        self.assertEqual(root.get("id"), "figure-4")
        self.assertEqual(root.find("figcaption/strong").text, "图 4　逐月情感表达。")
        self.assertIn("无样本", result)
        self.assertEqual([row[0].text for row in root.findall(".//tbody/tr")],
                         ["2025-12", "2026-01", "2026-02"])
        bars = root.findall(".//{*}svg")
        self.assertEqual(len(bars), 2)
        widths = [[float(rect.get("width")) for rect in svg] for svg in bars]
        self.assertEqual(widths, [[70, 30], [25, 25, 25, 25]])
        self.assertIn("7 条（70.0%）", result)

    def test_grouped_counts_are_weighted_and_never_drop_a_partial_group(self):
        data = {"monthly": [month("2025-01", 1), month("2025-02", 0, 99), month("2026-01", 0, 0, 7)]}
        result = monthly_figure(data)
        root = ET.fromstring(result)
        rows = root.findall(".//tbody/tr")
        self.assertEqual(len(rows), 7)
        self.assertEqual([c.text for c in rows[0]], ["2025-01 至 2025-02", "1", "99", "0", "0"])
        self.assertEqual([c.text for c in rows[-1]], ["2026-01", "0", "0", "7", "0"])
        self.assertIn("99 条（99.0%）", result)
        self.assertEqual(result.count("无样本"), 5)

    def test_long_range_limited_to_twelve_rows(self):
        root = ET.fromstring(monthly_figure({"monthly": [month("0001-01", 499999), month("9999-12", 1)]}))
        self.assertEqual(len(root.findall(".//tbody/tr")), 12)
        self.assertIn("499,999", "".join(root.itertext()))

    def test_reject_bad_dates_duplicate_periods_and_inconsistent_totals(self):
        a, b = month("2026-01", 1), month("2026-02", 3)
        for data in [{"monthly": [a, a, b]}, {"monthly": [a, b, month("<script>", 2)]},
                     {"monthly": [a, b, month("2026-13", 2)]}, {"monthly": [a, b], "total": 5},
                     {"monthly": [a, b, month("2026-03", -1)]}]:
            self.assertEqual(monthly_figure(data), "")


if __name__ == "__main__":
    unittest.main()
