"""Verify the local report against synthetic, redacted two-person messages."""
import json
import unittest

from local_analysis import local_analysis
from relationship_roles import RELATIONSHIPS
from sentiment import analyze_sentiment


def review(role, *texts):
    people = [{"id": "P1", "name": "PRIVATE_SELF", "isSelf": True},
              {"id": "P2", "name": "PRIVATE_OTHER", "isSelf": False}]
    sample = []
    for i, text in enumerate(texts):
        if text:  # An empty entry is a media-only message in the archive.
            sample.append({"id": f"m{i + 1}", "participantId": people[i % 2]["id"],
                           "time": "2026-12-20T08:00:00+08:00", "text": text + " PRIVATE_BODY"})
    stats = {"messageCount": len(texts), "activeDays": 1,
             "senderCounts": {"P1": len(texts[::2]), "P2": len(texts[1::2])},
             "sessions": {"count": 1, "initiations": {"P1": 1, "P2": 0}}}
    preview = {"participants": people, "sample": sample, "stats": stats,
               "relationship": role, "relationshipLabel": RELATIONSHIPS[role]}
    return local_analysis({"preview": preview}, analyze_sentiment(sample, people))


def topics(report):
    return [item for item in report["findings"] if item["title"].startswith("可回顾的")]


class LocalRoleTests(unittest.TestCase):
    def test_each_new_role_uses_three_specific_topics_and_actions(self):
        # Each snippet should lead to one cited topic and a relevant next step.
        cases = {
            "colleague": (("材料交接给谁", "交接"), ("项目排期有变化", "进度"), ("下班后再回", "上班")),
            "classmate": (("这道题怎么解", "思路"), ("有课堂笔记吗", "教材"), ("小组展示我来", "全组")),
            "mentor": (("看过论文修改意见", "修改步骤"), ("考核方式确定了吗", "评分"), ("可以预约答疑吗", "答疑")),
            "roommate": (("能不能关灯", "安静时段"), ("明天谁值日", "清洁任务"), ("水电费到了", "账单")),
            "client": (("需要重新报价", "新增需求"), ("验收了吗", "版本"), ("工单已经受理", "处理状态")),
            "dating": (("周末一起看电影吗", "邀约"), ("我们先做朋友", "继续了解"), ("我还没准备好", "先停下")),
            "spouse": (("我来买菜", "家务"), ("家庭预算要调整", "家庭开支"), ("意见不一致", "各自列出")),
            "parent_child": (("记得报平安", "报平安"), ("明天开家长会", "学习安排"), ("想自己决定", "自己决定")),
        }
        titles = set()
        for role, examples in cases.items():
            for phrase, action in examples:
                with self.subTest(role=role, phrase=phrase):
                    report = review(role, "收到", phrase, "明白")
                    self.assertEqual(len(topics(report)), 1)
                    item = topics(report)[0]
                    titles.add(item["title"])
                    self.assertEqual(item["evidenceIds"], ["m2"])
                    self.assertIn("本人 0 条、对方 1 条", item["observation"])
                    self.assertIn("不能判断", item["interpretation"])
                    self.assertIn(action, report["suggestions"][0])
                    self.assertNotIn("PRIVATE", json.dumps(report))
        self.assertEqual(len(titles), 24)

    def test_all_registered_roles_have_distinct_defaults_but_no_invented_observation(self):
        suggestions = set()
        for role in RELATIONSHIPS:
            with self.subTest(role=role):
                report = review(role, "收到", "好的")
                self.assertFalse(topics(report))
                self.assertIn("未命中", report["summary"])
                suggestions.add(report["suggestions"][0])
                self.assertNotIn("PRIVATE", json.dumps(report))
        self.assertEqual(len(suggestions), len(RELATIONSHIPS))

    def test_repeated_terms_and_cross_topic_hits_do_not_inflate_counts(self):
        report = review("client", "报价、报价，需求变更后何时交付？", "交付", "报价", "工单", "验收")
        scope, delivery, support = topics(report)
        self.assertIn("本人 2 条、对方 0 条", scope["observation"])
        self.assertIn("本人 2 条、对方 1 条", delivery["observation"])
        self.assertEqual(scope["evidenceIds"], ["m1", "m3"])
        self.assertCountEqual(delivery["evidenceIds"], ["m1", "m2", "m5"])
        self.assertEqual(support["evidenceIds"], ["m4"])
        self.assertIn("验收条件", report["suggestions"][0])
        self.assertIn("新增需求", report["suggestions"][1])
        self.assertEqual(report["portraits"][0]["participantId"], "P1")
        self.assertIn("交付与验收", report["portraits"][1]["description"])
        self.assertTrue(set(report["portraits"][1]["evidenceIds"]) <= {"m2", "m4"})

    def test_late_evidence_includes_both_sides_and_media_is_not_text(self):
        report = review("colleague", *(["交接", "收到"] * 12 + ["交接", "接手"]))
        evidence = topics(report)[0]["evidenceIds"]
        self.assertLessEqual(len(evidence), 4)
        self.assertIn("m26", evidence)
        self.assertNotIn("m2", evidence)
        report = review("mentor", "请教一下这条批注", "")
        self.assertEqual(topics(report)[0]["evidenceIds"], ["m1"])
        self.assertEqual(report["portraits"][1]["evidenceIds"], [])
        self.assertEqual(report["portraits"][1]["communicationNeeds"], [])
        self.assertIn("没有此人的有效文字", report["portraits"][1]["description"])

    def test_a_possible_refusal_takes_priority_over_frequent_invites(self):
        report = review("dating", "周末一起看电影吗", "慢慢来", "出来吃饭吗", "先做朋友", "想见你", "我不想见你")
        self.assertIn("先停下", report["suggestions"][0])
        self.assertNotIn("m6", topics(report)[0]["evidenceIds"])
        self.assertEqual(topics(report)[2]["evidenceIds"], ["m6"])

    def test_role_does_not_assign_power_or_family_status_to_either_person(self):
        for role, phrase, positions in (
            ("mentor", "批注", ("老师", "学生", "导师")),
            ("client", "需求变更", ("客户", "服务方")),
            ("parent_child", "给我一点空间", ("家长", "孩子", "父母")),
            ("colleague", "负责人", ("上级", "下级")),
        ):
            with self.subTest(role=role):
                report = review(role, phrase, phrase)
                for portrait in report["portraits"]:
                    for position in positions:
                        self.assertNotIn(position, portrait["description"])
