"""Synthetic one-day samples for the public excerpt figure."""
import copy
import datetime as dt
import unittest
from xml.etree import ElementTree as ET

from local_analysis import interaction_statistics
from report_excerpt import excerpt_figure
from report_public import public_report


def sample(rows):
    base = dt.datetime(2026, 11, 12, 9)
    records = [{"when": base + dt.timedelta(minutes=minute), "participantId": sender,
                "text": "PRIVATE_BODY", "kinds": ["text"]} for sender, minute in rows]
    people = [{"id": key, "name": name, "count": sum(sender == key for sender, _ in rows),
               "rawName": "PRIVATE_ID"} for key, name in (("P1", "甲 & 乙"), ("P2", "对方"))]
    data = public_report({"participants": people, "stats": interaction_statistics(records, people)})
    return data["stats"], data["participants"]


class ExcerptFigureTests(unittest.TestCase):
    def setUp(self):
        # A 30-minute gap stays within the session, while 31 starts a new one.
        self.stats, self.people = sample([
            ("P1", 0), ("P1", 0), ("P2", 30), ("P1", 31), ("P1", 32),
            ("P1", 33), ("P1", 34), ("P2", 65), ("P2", 65), ("P1", 67),
        ])

    def test_counts_and_widths_share_one_scale_across_both_senders(self):
        before = copy.deepcopy((self.stats, self.people))
        result = excerpt_figure(self.stats, self.people)
        self.assertEqual(before, (self.stats, self.people))
        root = ET.fromstring(result)
        self.assertEqual(root.attrib, {"id": "figure-1", "class": "figure wide excerpt-figure"})
        self.assertEqual(root.find("figcaption/strong").text, "图 1　选段中的发言顺序。")
        self.assertIn("超过 30 分钟", result)
        self.assertIn("回复意图", result)
        self.assertNotIn("PRIVATE_", result)
        self.assertNotIn("2026-11-12", result)
        header, *rows = root.findall("./div/div")
        self.assertEqual([c.text for c in header], ["甲 & 乙", "条数", "对方"])
        self.assertEqual([row[1].text for row in rows], ["会话段首条", "换人后首条", "同一人续发"])
        self.assertEqual([[row[0][0].text, row[2][0].text] for row in rows],
                         [["1", "1"], ["2", "1"], ["4", "1"]])
        self.assertEqual([i.get("style") for i in root.iter("i")],
                         ["width:25%", "width:25%", "width:50%", "width:25%", "width:100%", "width:25%"])

    def test_two_messages_same_minute_or_in_separate_sessions(self):
        for gap, expected in [(0, [1, 0, 0, 1, 0, 0]), (30, [1, 0, 0, 1, 0, 0]), (31, [1, 1, 0, 0, 0, 0])]:
            with self.subTest(gap=gap):
                root = ET.fromstring(excerpt_figure(*sample([("P1", 0), ("P2", gap)])))
                values = [int(s.text) for s in root.findall('.//span[@class="excerpt-value"]')]
                self.assertEqual(values, expected)
                self.assertEqual([i.get("style") for i in root.iter("i")], [f"width:{v * 100}%" for v in expected])

    def test_sides_follow_public_ids_and_escape_aliases(self):
        self.people.reverse()
        self.people[0].update(name='<i>"甲"</i>', rawName="PRIVATE_ID")
        result = excerpt_figure(self.stats, self.people)
        self.assertNotIn("PRIVATE_", result)
        self.assertNotIn("<i>", result)
        header, _, switches, _ = ET.fromstring(result).findall("./div/div")
        self.assertEqual(header[0].text, '<i>"甲"</i>')
        self.assertEqual([switches[0][0].text, switches[2][0].text], ["1", "2"])

    def test_rejects_incomplete_or_ambiguous_people(self):
        one, two = self.people
        for people in (None, [], [one], [one, one], [one, two, two], [one, None],
                       [one, dict(two, id=[])], [one, dict(two, id="P3")],
                       [one, dict(two, count=4)], [one, dict(two, count=3.0)],
                       [one, dict(two, name=one["name"])], [one, dict(two, name=" \t")]):
            with self.subTest(people=people):
                self.assertEqual(excerpt_figure(self.stats, people), "")

    def test_one_day_must_agree_with_the_report_totals(self):
        day = self.stats["dailyCounts"][0]
        for rows in ([], None, [day, day], [dict(day, count=10.0)], [dict(day, count=8)],
                     [dict(day, bySender={"P1": 3, "P2": 7})], [dict(day, bySender={"P1": 7.0, "P2": 3})]):
            with self.subTest(rows=rows):
                self.assertEqual(excerpt_figure(dict(self.stats, dailyCounts=rows), self.people), "")

    def test_missing_invalid_and_inconsistent_counts_revert_to_calendar(self):
        for data in (None, [], {}, {"sessions": []}, sample([("P1", 0), ("P2", 1440)])[0]):
            self.assertEqual(excerpt_figure(data, self.people), "")
        overrides = {
            "activeDays": (True, 1.0, 0, 2),
            "messageCount": (0, 9, 11, 10.0, 2**64),
            "senderCounts": ({"P1": 10}, {"P1": 7, "P2": 3, "P3": 0}),
            "senderCounts.P1": (7.0, None, -1, 6),
            "sessions": (None, []),
            "sessions.count": (2.0, 0, 1, 3),
            "sessions.thresholdMinutes": (30.0, True, "30", 0, 15, 60),
            "sessions.initiations": ({"P1": 2}, {"P1": 3, "P2": -1}),
            "sessions.initiations.P2": (True, 1.0, "1", -1),
            "responseDelays": ({}, None),
            "responseDelays.P2": (None, [], {}),
            "responseDelays.P2.count": (True, "1", 1.0, -1, 3),
            # Four switches to P1 cannot follow only two runs by P2.
            "responseDelays.P1.count": (4, 7),
        }
        for path, values in overrides.items():
            for value in values:
                with self.subTest(path=path, value=value):
                    stats = copy.deepcopy(self.stats)
                    *prefix, leaf = path.split(".")
                    row = stats
                    for field in prefix:
                        row = row[field]
                    row[leaf] = value
                    self.assertEqual(excerpt_figure(stats, self.people), "")


if __name__ == "__main__":
    unittest.main()
