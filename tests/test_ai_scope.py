"""Selection boundaries and timestamp precision must survive every AI phase."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import relationship as rel


class AnalysisScopeTests(unittest.TestCase):
    def setUp(self):
        no_network = patch("urllib.request.build_opener", side_effect=AssertionError("no network"))
        no_network.start()
        self.addCleanup(no_network.stop)

    def prepare(self, scope="selected_messages_only", *, minute=True, padding=0):
        meta = {"platform": "QQ", "historyCompleteness": scope}
        if scope == "visible_messages_only":
            meta.update(analysisEligible=True, timestampPrecision="second")
        times = ["10:00:59", "10:00" if minute else "10:01:01", "10:01:12", "10:02:38"]
        rows = [{"id": f"row{i}", "time": f"2026-05-07T{stamp}+08:00",
                 "sender": {"uid": f"test{i % 2}", "name": f"合成{i % 2}", "isSelf": i % 2 == 0},
                 "text": text + "例" * padding}
                for i, (stamp, text) in enumerate(zip(times, ["周末见面吗？", "周末可以。", "那就周六？", "周六见。"]))]
        with patch.object(rel, "iter_analysis_input", return_value=(Path("synthetic"), rows, meta)):
            return rel.prepare_analysis("synthetic", "friend", {"mode": "ai", "batchChars": 8000})

    def result(self, summary="选段中双方讨论见面安排。"):
        return {"summary": summary, "findings": [], "suggestions": [],
                "portraits": [{"participantId": f"P{i}", "description": "提到见面安排。",
                               "strengths": [], "communicationNeeds": [], "evidenceIds": [f"m{i}"]}
                              for i in (1, 2)]}

    def test_restricted_scope_uses_descriptive_counts_in_batch_and_merge(self):
        for scope in ("partial", "screenshots_only", "visible_messages_only", "selected_messages_only"):
            for minute in (False, True):
                with self.subTest(scope=scope, minute=minute):
                    preview = self.prepare(scope, minute=minute)["preview"]
                    self.assertEqual(preview["coverage"]["mode"], "full")
                    self.assertEqual(json.loads(preview["payloadText"])["messages"], preview["sample"])
                    for text in (preview["payloadText"], preview["synthesis"]["payloadTemplate"]):
                        payload = json.loads(text)
                        self.assertTrue(payload["limitedHistory"])
                        self.assertIn("未覆盖完整历史", payload["context"])
                        stats = payload["statistics"]
                        self.assertNotIn("responseDelays", stats)
                        self.assertNotIn("sessions", stats)
                        self.assertEqual(stats["segments"]["firstRowsBySender"], {"P1": 1, "P2": 0})
                        self.assertEqual(stats["speakerChanges"], {"P1": 1, "P2": 2})
                        if minute:
                            self.assertEqual(payload["timestampPrecision"], "minute")
                            self.assertIn("占位", payload["context"])
                            self.assertNotIn("10:00:59", text)
                        else:
                            self.assertIn("10:00:59", text)

    def test_unknown_or_complete_keeps_existing_second_statistics_only_at_real_precision(self):
        for scope in ("unknown", "complete", "unverified"):
            with self.subTest(scope=scope):
                exact = self.prepare(scope, minute=False)["preview"]
                payload = json.loads(exact["payloadText"])
                self.assertNotIn("limitedHistory", payload)
                for key in ("sessions", "responseDelays"):
                    self.assertEqual(payload["statistics"][key], exact["stats"][key])
                mixed = self.prepare(scope)["preview"]
                # Local reporting still uses its original schema. This median
                # comes from minute labels 0 and 1, not a measured 30 s delay.
                self.assertEqual(mixed["stats"]["responseDelays"]["P2"]["medianSeconds"], 30)
                for text in (mixed["payloadText"], mixed["synthesis"]["payloadTemplate"]):
                    self.assertEqual(json.loads(text)["timestampPrecision"], "minute")
                    for field in ("p90Seconds", "medianSeconds", "initiations"):
                        self.assertNotIn(field, text)

    def test_rejects_unsupported_statements_and_preserves_explicit_caution(self):
        job = self.prepare()
        for text in ("本人发起对话，对方 0 秒回复。本人更主动。", "P1 发起了本次对话。",
                     "这是双方完整的聊天历史。", "第一次换人就是明确回复。",
                     "本人是会话发起者。", "P1 的主动性最强。", "换人说明对方作出了回复。",
                     "选段不代表完整历史，但 P1 更主动。", "对方 0 秒回复。", "间隔中位数约为30秒。",
                     "P2 秒回。", "P2 于 10:00:15 回答。"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "AI_UNSUPPORTED_SCOPE"):
                rel._validate_ai(self.result(text), job)
        for text in ("无法确认谁更主动，换人不等于明确回复。", "本选段未覆盖完整历史。",
                     "不能据此认定对方 0 秒回复。", "同一分钟不代表秒回。", "本人主动提议见面。",
                     "下次可以更主动。", "这不是完整聊天记录。", "不应要求对方秒回。",
                     "对方回复了一段 30 秒的视频。"):
            with self.subTest(text=text):
                self.assertEqual(rel._validate_ai(self.result(text), job)["summary"], text)
        exact = self.prepare("partial", minute=False)
        rel._validate_ai(self.result("档案中首条消息时间为10:00:59。"), exact)
        with self.assertRaisesRegex(ValueError, "AI_UNSUPPORTED_SCOPE"):
            rel._validate_ai(self.result("P1更主动。"), exact)
        mixed = self.prepare("unknown")
        with self.assertRaisesRegex(ValueError, "AI_UNSUPPORTED_SCOPE"):
            rel._validate_ai(self.result("回复中位数是30秒。"), mixed)

    def test_reply_observation_must_cite_both_speakers(self):
        job = self.prepare()
        result = self.result()
        finding = {"title": "商量时间", "observation": "P1 询问时间，P2 明确回复了 P1。",
                   "interpretation": "双方可能在协商日期。", "alternatives": ["也可能是在确认之前的约定。"]}
        result["findings"].append(finding)
        for ids in (["m1"], ["m1", "m3"]):
            finding["evidenceIds"] = ids
            with self.subTest(ids=ids), self.assertRaisesRegex(ValueError, "AI_INVALID_EVIDENCE"):
                rel._validate_ai(result, job)
        finding["evidenceIds"] = ["m1", "m2"]
        self.assertEqual(rel._validate_ai(result, job), result)
        finding.update(evidenceIds=["m1"], observation="仅凭提问不能确认对方作出回应。")
        self.assertEqual(rel._validate_ai(result, job), result)
        finding.update(observation="P1 希望对方回应。", interpretation="可能还需要确认时间。")
        self.assertEqual(rel._validate_ai(result, job), result)
        finding["interpretation"] = "对方直接回复了 P1。"
        with self.assertRaisesRegex(ValueError, "AI_INVALID_EVIDENCE"):
            rel._validate_ai(result, job)

    def test_exact_batch_preview_and_synthesis_scope_with_local_fallback_on_invalid_merge(self):
        job = self.prepare(padding=1200)
        preview = job["preview"]
        self.assertGreater(len(preview["batches"]), 1)
        for system in [b["systemPrompt"] for b in preview["batches"]] + [
                preview["synthesis"]["systemPrompt"], preview["synthesis"]["intermediateSystemPrompt"]]:
            for phrase in ("段首不等于发起对话", "换人不等于明确回复", "不代表完整历史", "只精确到分钟"):
                self.assertIn(phrase, system)
        calls = []

        def simulate(system, text, *_):
            calls.append((system, text))
            payload = json.loads(text)
            response = self.result()
            if payload["phase"] == "synthesis":
                response["portraits"][0]["description"] = "本人更主动。"
                return response
            own = {row["participantId"]: row["id"] for row in payload["messages"]}
            response["portraits"] = [{**person, "evidenceIds": [own[person["participantId"]]]}
                                     for person in response["portraits"] if person["participantId"] in own]
            return response

        config = {"endpoint": "https://synthetic.invalid", "model": "test", "apiKey": "test-key"}
        with patch.object(rel, "_request_json", side_effect=simulate):
            report = rel.analyze_prepared(job, config, log=lambda _: None)
        self.assertEqual(calls[:-1], [(b["systemPrompt"], b["payloadText"]) for b in preview["batches"]])
        self.assertTrue(all(len(system) + len(text) <= 8000 for system, text in calls[:-1]))
        self.assertEqual(calls[-1][0], preview["synthesis"]["systemPrompt"])
        merged = json.loads(calls[-1][1])
        template = json.loads(preview["synthesis"]["payloadTemplate"])
        for key in ("context", "statistics", "timestampPrecision", "limitedHistory", "limitations"):
            self.assertEqual(merged[key], template[key])
        self.assertEqual(report["mode"], "local")
        self.assertIn("覆盖范围或时间精度", report["aiStatus"]["error"])
        self.assertNotIn("本人更主动", json.dumps(report, ensure_ascii=False))
