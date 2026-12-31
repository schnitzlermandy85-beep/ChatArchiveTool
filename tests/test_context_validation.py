"""Handwritten synthetic contrasts. These are regression targets, not a survey."""
import sys
import unittest
from collections import Counter
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from local_analysis import local_analysis
from relationship_roles import RELATIONSHIPS
from sentiment import analyze_sentiment


PEOPLE = [{"id": "P1", "name": "本人", "isSelf": True}, {"id": "P2", "name": "对方", "isSelf": False}]

# Deliberately vary a short context while keeping the salient term in place.
# The unmarked category includes both abstention and absence of salient terms.
EMOTION = (
    ("反讽", "太棒了", "positive", "呵呵，太棒了", "unmarked"),
    ("反讽", "太好了，明天放假", "positive", "太好了，明天又得加班", "unmarked"),
    ("反讽", "真好呀", "positive", "真好呀，才怪", "unmarked"),
    ("反讽", "谢谢你啊", "positive", "谢谢你啊，又让我背锅", "unmarked"),
    ("反讽", "真的很开心", "positive", "真的很开心🙃", "unmarked"),
    ("反讽", "谢谢你哦", "positive", "谢谢你哦，又搞砸了", "unmarked"),
    ("反讽", "开心死了", "positive", "开心死了，又要加班", "unmarked"),
    ("反讽", "开心又难过", "mixed", "开心个鬼。其实很难过", "negative"),
    ("否定", "我很喜欢", "positive", "我没有觉得很喜欢", "negative"),
    ("否定", "挺满意", "positive", "算不上满意", "negative"),
    ("否定", "我很高兴", "positive", "我高兴不起来", "negative"),
    ("否定", "我不太开心", "negative", "我不是不开心", "unmarked"),
    ("否定", "我很生气", "negative", "我没有生气", "unmarked"),
    ("否定", "我没那么开心", "negative", "我从没这么开心过", "positive"),
    ("安慰", "我很担心", "negative", "别为我担心", "unmarked"),
    ("安慰", "特别担心", "negative", "别替我担心", "unmarked"),
    ("安慰", "我很难过", "negative", "我知道你很难过", "unmarked"),
    ("安慰", "真的太累了", "negative", "别让自己太累了", "unmarked"),
    ("安慰", "有些伤心", "negative", "不用为这件事太伤心", "unmarked"),
    ("安慰", "我很委屈", "negative", "我能理解你的委屈", "unmarked"),
    ("安慰", "谢谢你，我很焦虑", "mixed", "谢谢你，没必要焦虑", "positive"),
    ("引述", "我很开心", "positive", "他说：我很开心", "unmarked"),
    ("引述", "我很沮丧", "negative", "她对我说她很沮丧", "unmarked"),
    ("引述", "我很失望", "negative", "他发了'我很失望'", "unmarked"),
    ("引述", "我很失落", "negative", "她刚才说自己很失落", "unmarked"),
    ("引述", "开心，但我很担心", "mixed", "『开心』，但我很担心", "negative"),
    ("引述", "听到消息很失望", "negative", "原话：听到消息很失望", "unmarked"),
    ("引述", "难受\n谢谢你", "mixed", "> 难受\n谢谢你", "positive"),
    ("引述", "我很难过，后来很开心", "mixed", "他很难过，我很开心", "positive"),
    ("疑问", "今天开心", "positive", "今天开不开心", "unmarked"),
    ("疑问", "有点不满意", "negative", "是不是有点不满意", "unmarked"),
    ("疑问", "你愿意我很高兴", "positive", "如果你愿意我很高兴", "unmarked"),
    ("疑问", "我会很开心", "positive", "如果你能来，我会很开心", "unmarked"),
    ("疑问", "他很难过吗？我很开心", "positive", "我很难过吗？", "unmarked"),
    ("进展", "没问题", "unmarked", "问题没解决", "negative"),
    ("进展", "问题解决了", "unmarked", "问题还没有解决", "negative"),
    ("进展", "没问题，谢谢你", "positive", "问题没解决，谢谢你帮我", "mixed"),
    ("进展", "问题仍未解决", "negative", "问题仍未解决吗？", "unmarked"),
    ("进展", "问题解决不了", "negative", "问题解决不了吗？", "unmarked"),
    ("进展", "这个问题并没有解决", "negative", "据说这个问题并没有解决", "unmarked"),
)

# Only first-person wording and assignment wording are counted. A generic
# topic hit, a refusal or a question is neither of these two forms.
HANDOFF = (
    ("主体", "我来核对", "offer", "他说他来核对", "neither"),
    ("主体", "我负责核对", "offer", "他安排我负责核对", "assigned"),
    ("主体", "我来复核", "offer", "我被分派去复核", "assigned"),
    ("主体", "今晚由我来整理", "offer", "领导要我来整理", "assigned"),
    ("主体", "我会负责提交", "offer", "请你负责提交", "assigned"),
    ("主体", "这块我负责", "offer", "你来核对", "assigned"),
    ("主体", "我来核对", "offer", "公司派我来核对", "assigned"),
    ("主体", "由我来核对", "offer", "老板安排由我来核对", "assigned"),
    ("主体", "我来审核", "offer", "我被分配去审核", "assigned"),
    ("主体", "请帮我核对", "assigned", "我会核对", "offer"),
    ("语境", "我来核对吧", "offer", "我来核对吗？", "neither"),
    ("语境", "我来核对没问题", "offer", "不是我来核对", "neither"),
    ("语境", "下午我来跟进", "offer", "如果下午我来跟进", "neither"),
    ("语境", "我来处理", "offer", "他说，我来处理", "neither"),
    ("语境", "我来对接", "offer", "「我来对接」", "neither"),
    ("语境", "我来汇总", "offer", "我来汇总才怪", "neither"),
    ("语境", "我来核对，好的", "offer", "我来核对，好吗", "neither"),
    ("语境", "今天我来核对", "offer", "如果时间够，我来核对", "neither"),
)


def sample(*texts):
    return [{"id": f"m{i + 1}", "participantId": f"P{i % 2 + 1}", "time": "2026-01-01T14:00:00+08:00",
             "text": text} for i, text in enumerate(texts)]


def emotion(text):
    counts = analyze_sentiment(sample(text), PEOPLE)["counts"]
    return next(label for label, count in counts.items() if count)


def review(role, *texts):
    messages = sample(*texts)
    stats = {"messageCount": len(texts), "activeDays": 1,
             "senderCounts": {"P1": len(texts[::2]), "P2": len(texts[1::2])},
             "sessions": {"count": 1, "initiations": {"P1": 1, "P2": 0}}}
    preview = {"participants": PEOPLE, "sample": messages, "stats": stats,
               "relationship": role, "relationshipLabel": RELATIONSHIPS[role]}
    return local_analysis({"preview": preview}, analyze_sentiment(messages, PEOPLE))["findings"][2:]


def task(text):
    observation = "".join(item["observation"] for item in review("colleague", text, "收到"))
    forms = [key for key, phrase in (("offer", "第一人称接手表述"), ("assigned", "分派或请求表述"))
             if phrase in observation]
    return "+".join(forms) or "neither"


def comparisons():
    for cases, predict in ((EMOTION, emotion), (HANDOFF, task)):
        for group, first, expected, other, contrast in cases:
            for text, target in ((first, expected), (other, contrast)):
                yield group, text, target, predict(text)


class ContextTests(unittest.TestCase):
    def test_contrast_pairs(self):
        for group, text, expected, actual in comparisons():
            with self.subTest(group=group, text=text):
                self.assertEqual(actual, expected)

    def test_counts_and_evidence_distinguish_forms_without_claiming_completion(self):
        rows = review("colleague", "交接", "收到", "分工", "好", "我负责核对", "他说他来核对",
                      "领导安排我来核对", "你来核对，我来汇总")
        self.assertEqual(len(rows), 1)
        self.assertIn("第一人称接手表述 2 条", rows[0]["observation"])
        self.assertIn("分派或请求表述 2 条", rows[0]["observation"])
        self.assertCountEqual(rows[0]["evidenceIds"], ["m5", "m7", "m8"])
        self.assertIn("不能判断", rows[0]["interpretation"])

    def test_quote_is_not_an_author_topic_and_independent_clause_survives(self):
        for role, message in (("colleague", "我来核对"), ("dating", "先做朋友"), ("client", "需要报价"),
                              ("mentor", "修改意见"), ("family", "早点休息"), ("roommate", "明天值日")):
            with self.subTest(role=role):
                rows = review(role, f"转述：{message}", f"“{message}”", f"> {message}\n{message}")
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["evidenceIds"], ["m3"])

    def test_support_and_service_contexts_remain_separate(self):
        support = review("family", "不要难过", "别再为我担心了", "特别担心", "别替我担心")
        self.assertEqual([row["title"] for row in support], ["可回顾的关怀词句"])
        self.assertCountEqual(support[0]["evidenceIds"], ["m1", "m2", "m4"])
        self.assertEqual(review("friend", "我听你说", "听你说很难过")[0]["evidenceIds"], ["m1"])
        issues = review("client", "没问题", "问题还没解决", "他说问题还没解决")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["evidenceIds"], ["m2"])
        self.assertFalse(review("dating", "胃不舒服", "早点休息"))


if __name__ == "__main__":
    if sys.argv[1:] == ["--benchmark"]:
        rows = list(comparisons())
        print("合成规则回归用例 · 主题 / 文本 / 预期 / 实际")
        for group, text, expected, actual in rows:
            print(group, repr(text), expected, actual, sep="\t")
        total = Counter(group for group, *_ in rows)
        hits = Counter(group for group, _, target, actual in rows if target == actual)
        print("，".join(f"{group} {hits[group]}/{n}" for group, n in total.items()))
        passed = sum(hits.values())
        print(f"合成用例符合预期 {passed}/{len(rows)}，不能据此估计真实对话准确率。")
        sys.exit(int(passed != len(rows)))
    unittest.main()
