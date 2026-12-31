import copy
import unittest
from xml.etree import ElementTree as ET

from report_figures import circadian_chart, sentiment_chart


PEOPLE = [{"id": "P1", "name": "我"}, {"id": "P2", "name": "对方"}]


def distribution(a, b):
    def bucket(values):
        return {"total": sum(values),
                "counts": dict(zip(("positive", "negative", "mixed", "unmarked"), values))}

    return {**bucket([x + y for x, y in zip(a, b)]),
            "bySender": {"P1": bucket(a), "P2": bucket(b)}}


class ReportFigureTests(unittest.TestCase):
    def parse(self, markup):
        tree = ET.fromstring(markup)
        svg = tree.find("{*}svg")
        self.assertEqual(svg.get("role"), "img")
        self.assertTrue(svg.get("aria-label"))
        self.assertIsNotNone(tree.find("details/summary"))
        self.assertNotIn("<script", markup)
        self.assertNotIn("href=", markup)
        table = [[cell.text for cell in row] for row in tree.findall(".//tbody/tr")]
        return svg, table

    def test_joint_cells_preserve_weekday_hour_positions_and_totals(self):
        matrix = [[0] * 24 for _ in range(7)]
        matrix[0][0], matrix[0][23], matrix[6][23] = 7, 8, 5
        stats = {"weekdayHourCounts": matrix, "hourCounts": [7] + [0] * 22 + [13],
                 "messageCount": 20, "weekdayCounts": [15] + [0] * 5 + [5]}
        original = copy.deepcopy(stats)
        svg, table = self.parse(circadian_chart(stats))
        self.assertEqual(stats, original)
        titles = [node.text for node in svg.findall("{*}path/{*}title")]
        self.assertEqual(len(titles), 7 * 24 + 2)
        self.assertIn("周一 00 时，7 条消息", titles)
        self.assertIn("周日 23 时，5 条消息", titles)
        self.assertIn("23 时合计 13 条消息", titles)
        self.assertEqual(len(table), 24)
        self.assertEqual(table[23], ["23 时", "8", "0", "0", "0", "0", "0", "5", "13"])
        self.assertEqual(table[1], ["01 时"] + ["0"] * 8)

    def test_unavailable_or_inconsistent_matrix_does_not_impute_joint_counts(self):
        matrix = [[1] * 24 for _ in range(7)]
        for stats in [None, {"hourCounts": [7] * 24, "weekdayCounts": [24] * 7},
                      {"weekdayHourCounts": [[0] * 24] * 7}, {"weekdayHourCounts": matrix[:6]},
                      {"weekdayHourCounts": [[0] * 23] * 7}, {"weekdayHourCounts": [[-1] * 24] * 7},
                      {"weekdayHourCounts": matrix, "messageCount": 167},
                      {"weekdayHourCounts": matrix, "hourCounts": [6] * 24},
                      {"weekdayHourCounts": matrix, "weekdayCounts": [0] * 7}]:
            with self.subTest(stats=stats):
                self.assertNotIn("<svg", circadian_chart(stats))

    def test_sparse_and_tied_matrices_keep_exact_values(self):
        for count in [1, 2, 3, 4, 5, 500_000]:
            matrix = [[0] * 24 for _ in range(7)]
            matrix[2][3] = matrix[2][13] = count
            svg, table = self.parse(circadian_chart({"weekdayHourCounts": matrix}))
            self.assertIn("2 个时段并列", svg.get("aria-label"))
            self.assertEqual(table[3][-1], f"{count:,}")

    def test_nesting_respects_sender_identity_even_when_reordered(self):
        data = distribution([1, 0, 2, 3], [4, 2, 1, 7])
        data.update({"rawText": "PRIVATE_EXCERPT", "evidenceIds": {"positive": ["PRIVATE_ID"]}})
        original = copy.deepcopy(data)
        markup = sentiment_chart(data, PEOPLE[::-1])
        self.assertEqual(data, original)
        self.assertNotIn("PRIVATE_", markup)
        svg, table = self.parse(markup)
        self.assertEqual(table, [["对方", "4", "2", "1", "7", "14"],
                                 ["我", "1", "0", "2", "3", "6"]])
        self.assertEqual(len(svg.findall("{*}path/{*}title")), 2 + 7)
        self.assertIn("对方，负向 2 条", markup)
        self.assertIn("我，混合 2 条", markup)

    def test_one_sender_or_highly_imbalanced_slices(self):
        data = distribution([0] * 4, [0, 0, 0, 500_000])
        svg, table = self.parse(sentiment_chart(data, PEOPLE))
        self.assertEqual(len(svg.findall("{*}circle")), 2)
        self.assertEqual(table[0][-1], "0")
        self.assertEqual(table[1][-1], "500,000")
        data = distribution([1, 0, 0, 0], [0, 0, 0, 499_999])
        svg, table = self.parse(sentiment_chart(data, PEOPLE))
        self.assertEqual(len(svg.findall("{*}path/{*}title")), 4)
        self.assertEqual(table[0][1], "1")
        self.assertEqual(table[1][-1], "499,999")

    def test_aliases_escaped_and_unambiguous_after_shortening(self):
        names = ["很长" * 8 + '</title><script>"&"', "很长" * 9]
        people = [{"id": p["id"], "name": name} for p, name in zip(PEOPLE, names)]
        svg, rows = self.parse(sentiment_chart(distribution([1] * 4, [1] * 4), people))
        self.assertEqual(rows[0][0], "P1 · " + names[0])
        self.assertEqual(rows[1][0], "P2 · " + names[1])
        self.assertFalse(any("很长" in node.text for node in svg.findall("{*}text")))

    def test_missing_or_inconsistent_participant_counts(self):
        valid = distribution([1] * 4, [2] * 4)
        mismatched = copy.deepcopy(valid)
        mismatched["counts"].update(negative=2, positive=4)
        negative = distribution([-1, 1, 1, 1], [2] * 4)
        for data, people in [(valid, PEOPLE[:1]), (valid, [PEOPLE[0]] * 2),
                             (distribution([0] * 4, [0] * 4), PEOPLE),
                             ({"bySender": {}}, PEOPLE), (mismatched, PEOPLE),
                             (negative, PEOPLE), (None, PEOPLE)]:
            with self.subTest(data=data, people=people):
                self.assertNotIn("<svg", sentiment_chart(data, people))


if __name__ == "__main__":
    unittest.main()
