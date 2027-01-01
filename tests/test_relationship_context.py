"""Synthetic contrasts for the offline dating review. No provider or archive."""
import unittest

from test_context_validation import review
from test_local_roles import review as full_report


def consent_findings(*messages):
    return [row for row in review("dating", *messages) if row["title"] == "可回顾的意愿与拒绝"]


class DatingContextTests(unittest.TestCase):
    def test_clothing_does_not_become_a_boundary_finding_or_portrait(self):
        messages = ("这件衣服不合适", "已换一件")
        self.assertEqual(review("dating", *messages), [])
        report = full_report("dating", *messages)
        self.assertNotIn("意愿与拒绝", str(report["portraits"]))
        self.assertNotIn("先停下", report["suggestions"][0])

    def test_non_relationship_objects_and_unresolved_short_phrases(self):
        for message in (
            "尺寸不合适，换大一号", "你愿意换个颜色吗", "商家拒绝了退款申请", "别碰我的衣服",
            "天气不合适", "闷热的天气让我不舒服", "这双鞋让我不舒服", "胃不舒服",
            "你愿意和我换班吗", "我不愿意继续加班", "我不想继续排夜班", "这班车的时间不合适",
            "我还没准备好明天的材料", "排班表还没准备好", "这周不方便见客户", "不想见经理",
            "别再约客户了", "我不勉强你换班", "别碰我手机", "我不想继续联系客户",
            "不合适", "拒绝", "不愿意",
        ):
            with self.subTest(message=message):
                self.assertFalse(consent_findings(message, "知道了"))

    def test_explicit_invitation_contact_and_boundary_language_has_evidence(self):
        for message in (
            "我拒绝这次邀请", "我不想接受你的邀约", "先别再约我了", "我不想见你",
            "暂时不方便见面", "我不想继续和你交往", "我觉得我们不合适", "我还没准备好",
            "请不要碰我", "我不想牵手", "我拒绝肢体接触", "我不愿意和你有身体接触",
            "请别再碰我的手", "我不喜欢你碰我", "我不想被你抱", "请不要靠近我",
            "我不想继续联系", "我拒绝你的约会邀请", "我不想参加这次约会",
            "别靠我太近", "靠得太近让我不舒服", "请尊重我的边界", "我尊重你的选择",
            "你愿意和我见面吗？", "我可以牵你的手吗？",
        ):
            with self.subTest(message=message):
                finding, = consent_findings("好的", message)
                self.assertEqual(finding["evidenceIds"], ["m2"])
                self.assertIn("本人 0 条、对方 1 条", finding["observation"])
                self.assertIn("不能判断当事人的意图", finding["interpretation"])
                self.assertNotIn("哪一次邀请或接触", finding["interpretation"])

    def test_independent_boundary_survives_quotes_and_is_counted_once(self):
        finding, = consent_findings(
            "你愿意换班吗？见面再说", "“我不想牵手”", "转述：我拒绝这次邀请",
            "这件衣服不合适，但也请不要碰我，别再约我了。",
        )
        self.assertEqual(finding["evidenceIds"], ["m4"])
        self.assertIn("共有 1 条文字", finding["observation"])

    def test_contact_boundary_still_takes_priority_over_repeated_invites(self):
        report = full_report("dating", "周末一起看电影吗", "明天一起喝咖啡", "请不要再抱我")
        self.assertIn("先停下", report["suggestions"][0])
