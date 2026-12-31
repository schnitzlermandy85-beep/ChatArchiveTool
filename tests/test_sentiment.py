import copy
import json
import unittest
from unittest import mock

from sentiment import analyze_sentiment


PEOPLE = [{"id": "P1", "name": "alias-one"}, {"id": "P2", "name": "alias-two"}]


def message(number, text, sender="P1", month="2026-02"):
    return {"id": f"m{number}", "text": text, "participantId": sender,
            "time": f"{month}-12T08:08:08+08:00"}


def classify(*texts):
    return analyze_sentiment((message(i, text) for i, text in enumerate(texts, 1)), PEOPLE)


class SentimentTests(unittest.TestCase):
    def test_local_wording_and_context(self):
        cases = {
            "positive": [
                "今天很开心！", "謝謝你的幫忙", "抱抱你", "谢谢你，别担心", "太棒了！", "我特别喜欢",
                "我从没这么开心过",
                "你难过吗？我很开心", "我不，开心！", "你说的“我很难过”，现在听来让人很感动",
            ],
            "negative": [
                "我没有很喜欢这个安排", "真的不太开心", "有点烦。", "有点累，想先回家",
                "不觉得开心", "我很失望", "没那么满意", "我一点都不舒服", "我放心不下", "我今天心情不好",
            ],
            "mixed": [
                "我开心又有点难过", "谢谢你，不过我也很失望。", "累但是很开心", "我很不开心。谢谢你陪我。",
                "很喜欢，后来却不喜欢了", "我开心但也失落", "真好[心碎]", "😢🥰",
            ],
            "unmarked": [
                "到家了", "周末六点见", "好的", "你开心吗", "她喜欢？", "别担心", "不要难过",
                "不用太担心", "我不想你难过", "没有生气", "并不讨厌", "不是不喜欢", "你是不是不开心",
                "如果你特别难受", "你可真棒🙃", "有人说“很难过”，我知道了", "「我很开心」", "开心个鬼",
                '> 你开不开心？\n明天再说', "任务累计三小时", "麻烦你了", "[链接已隐藏] [账号已隐藏]",
            ],
        }
        for expected, texts in cases.items():
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual(classify(text)["counts"][expected], 1)

    def test_emoji_and_phrase_matches_are_counted_once_per_message(self):
        result = classify("谢谢谢谢❤️❤️👍", "😞😞[大哭]", "很好！[爱心]💔", "🙃")
        self.assertEqual(result["counts"], {"positive": 1, "negative": 1, "mixed": 1, "unmarked": 1})
        self.assertEqual(result["ruleCounts"]["emoji"], 3)
        self.assertEqual(result["evidenceIds"], {"positive": ["m1"], "negative": ["m2"], "mixed": ["m3"]})

    def test_features_are_overlapping_message_counts(self):
        result = classify("很开心，非常开心！", "我不太喜欢，有点难过", "没那么开心", "我难受但很开心",
                          "“难过”是什么意思？谢谢你！", "你喜欢吗？", "别担心")
        self.assertEqual(result["ruleCounts"], {
            "negation": 2, "intensified": 2, "softened": 2, "contrast": 1,
            "emoji": 0, "uncertain": 3,
        })
        self.assertEqual(result["counts"], {"positive": 2, "negative": 2, "mixed": 1, "unmarked": 2})

    def test_totals_match_both_sender_and_calendar_distributions(self):
        result = analyze_sentiment([
            message(1, "谢谢", "P1", "2025-12"), message(2, "失望", "P2", "2025-12"),
            message(3, "我好开心，也很难过"), message(4, "周末有空吗？", "P2"),
            message(5, "😊", "P1"), message(6, "", "P2"), message(7, "  \t", "P1"),
        ], PEOPLE)
        self.assertEqual(result["total"], 5)
        self.assertEqual(result["bySender"]["P1"]["counts"], {
            "positive": 2, "negative": 0, "mixed": 1, "unmarked": 0,
        })
        self.assertEqual([(m["month"], m["total"]) for m in result["monthly"]],
                         [("2025-12", 2), ("2026-01", 0), ("2026-02", 3)])
        for level in (result["bySender"].values(), result["monthly"]):
            for bucket in level:
                self.assertEqual(sum(bucket["counts"].values()), bucket["total"])
            for key in result["counts"]:
                self.assertEqual(sum(bucket["counts"][key] for bucket in level), result["counts"][key])

    def test_empty_data_one_sided_text_and_redaction(self):
        empty = classify()
        self.assertEqual(empty["total"], 0)
        self.assertEqual(empty["monthly"], [])
        self.assertTrue(all(not ids for ids in empty["evidenceIds"].values()))
        sample = [message(42, "谢谢你 PRIVATE_BODY"), message(48, "PRIVATE_BODY_2")]
        sample[0]["original"] = {"name": "PRIVATE_FIELD"}
        saved = copy.deepcopy(sample)
        with mock.patch("socket.socket", side_effect=AssertionError("offline only")):
            result = analyze_sentiment(sample, PEOPLE)
        self.assertEqual(sample, saved)
        self.assertEqual(result["bySender"]["P2"]["total"], 0)
        self.assertEqual(result["evidenceIds"]["positive"], ["m42"])
        output = json.dumps(result, ensure_ascii=False)
        for secret in ("PRIVATE", "alias-one", "alias-two", "08:08:08", "m48"):
            self.assertNotIn(secret, output)
        self.assertTrue(result["method"])
        self.assertTrue(result["limitations"])

    def test_large_stream_is_bounded_and_preserves_evidence_from_both_senders(self):
        def messages():
            yield message(1, "“" * 60_000 + "难过")
            for i in range(2, 20_002):
                yield message(i, "很开心👍", "P2" if i == 15_000 else "P1")
            yield message(20_002, "静" * 80_000 + "失落，但我很开心")

        result = analyze_sentiment(messages(), PEOPLE)
        self.assertEqual(result["counts"], {"positive": 20_000, "negative": 1, "mixed": 1, "unmarked": 0})
        self.assertEqual(result["evidenceIds"]["positive"], ["m2", "m15000", "m20001"])
        self.assertEqual(result["evidenceIds"]["mixed"], ["m20002"])
        self.assertLess(len(json.dumps(result, ensure_ascii=False)), 5000)

    def test_cancellation_stops_a_stream_before_it_is_exhausted(self):
        check = mock.Mock(side_effect=(None, InterruptedError("stop")))
        with self.assertRaises(InterruptedError):
            analyze_sentiment((message(i, "谢谢") for i in range(1, 500)), PEOPLE, check_cancel=check)
        self.assertEqual(check.call_count, 2)
