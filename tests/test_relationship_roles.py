"""The public picker, AI phases and paper must use the same explicit role."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from analysis_prompts import analysis_system
from psychology_frameworks import DIMENSION_REGISTRY, THEORY_REGISTRY, build_psychology_prompt, get_framework_profile
from psychology_references import REFERENCES
from relationship import RELATIONSHIPS, RELATIONSHIP_LENSES, analyze_prepared, prepare_analysis
from relationship_report import render_report
from relationship_roles import ROLE_PROFILES, public_roles
from test_core import test_directory as archive_directory


class RoleTests(unittest.TestCase):
    def test_public_picker_contains_only_display_fields_and_is_detached(self):
        roles = public_roles()
        self.assertEqual([r["id"] for r in roles], [
            "friend", "family", "partner", "best_friend", "colleague", "classmate", "mentor",
            "roommate", "client", "dating", "spouse", "parent_child",
        ])
        self.assertEqual({r["group"] for r in roles}, {"亲友", "亲密", "学习", "工作", "生活"})
        self.assertEqual(RELATIONSHIPS, {r["id"]: r["label"] for r in roles})
        for role in roles:
            self.assertEqual(set(role), {"id", "label", "group", "hint", "icon", "selfRoles"})
            self.assertRegex(role["icon"], r"^[\u4e00-\u9fff]$")
            self.assertTrue(10 <= len(role["hint"]) <= 18)
        roles[0]["label"] = "MUTATED"
        self.assertEqual(public_roles()[0]["label"], "朋友")

    def test_each_role_has_distinct_questions_boundaries_and_dimension_order(self):
        for field in ("question", "boundary", "priorityDimensions", "lens"):
            self.assertEqual(len({role[field] for role in ROLE_PROFILES.values()}), 12)
        for key, role in ROLE_PROFILES.items():
            with self.subTest(key=key):
                profile = get_framework_profile(key)
                self.assertEqual(profile["relationshipLabel"], role["label"])
                self.assertEqual(profile["evidenceQuestion"], role["question"])
                self.assertEqual(profile["roleBoundary"], role["boundary"])
                self.assertEqual(profile["priorityDimensions"], list(role["priorityDimensions"]))
                self.assertCountEqual(profile["priorityDimensions"], DIMENSION_REGISTRY.keys())
                theories = [role["primary"], *role["auxiliary"]]
                self.assertEqual(len(theories), len(set(theories)))
                self.assertLessEqual(set(theories), set(THEORY_REGISTRY))
                self.assertIn("？", role["question"])
                self.assertLessEqual(len(build_psychology_prompt(profile)), 2000)
                # An untrusted copy must not insert instructions into any phase.
                profile.update(evidenceQuestion="INJECTED", roleBoundary="INJECTED")
                for partial in (False, True):
                    for synthesis in (False, True):
                        prompt = analysis_system("", partial, synthesis, profile)
                        self.assertNotIn("INJECTED", prompt)
                        self.assertIn(role["question"], prompt)
                        self.assertIn(role["boundary"], prompt)
                        if role["group"] in ("工作", "学习", "生活"):
                            self.assertIn("不把礼貌、配合或私下联系解读为恋爱意图", prompt)
                        self.assertLess(len(prompt), 3200)

    def test_asymmetric_roles_do_not_assign_a_side(self):
        for role, boundary in (("parent_child", "不预设哪方是家长"), ("mentor", "不指定哪方为教师或学生"),
                               ("client", "不预设哪方为客户或服务方"), ("colleague", "不预设上下级")):
            prompt = analysis_system("", framework_profile=get_framework_profile(role))
            self.assertIn(boundary, prompt)
            self.assertIn("P1、P2 只表示参与者", prompt)

    def test_all_roles_reach_validated_ai_and_report_with_only_registered_sources(self):
        messages = [
            {"id": str(i), "time": f"2026-10-02T18:0{i}:00+08:00",
             "sender": {"uid": f"person{i}", "name": f"PRIVATE_NAME_{i}", "isSelf": i == 1},
             "text": text}
            for i, text in enumerate(("明天一起讨论一下安排好吗？", "好，下午可以。"), 1)
        ]
        config = {"endpoint": "http://localhost:9137", "model": "test", "apiKey": ""}
        with archive_directory() as folder:
            path = Path(folder) / "messages.jsonl"
            path.write_text("\n".join(map(json.dumps, messages)), encoding="utf-8")
            for key, role in ROLE_PROFILES.items():
                with self.subTest(role=key):
                    job = prepare_analysis(path, key, {"mode": "ai", "batchChars": 8000})
                    preview = job["preview"]
                    self.assertEqual(len(preview["batches"]), 1)
                    self.assertLessEqual(preview["batches"][0]["sentChars"], 8000)
                    payload = json.loads(preview["payloadText"])
                    self.assertEqual(payload["relationship"], key)
                    self.assertEqual(payload["relationshipLabel"], role["label"])
                    self.assertEqual(payload["focus"], RELATIONSHIP_LENSES[key])
                    self.assertEqual(payload["psychologyFramework"]["priorityDimensions"],
                                     list(role["priorityDimensions"]))
                    output = {
                        "summary": "双方讨论了明天的安排。",
                        "findings": [{
                            "title": "协商时间", "observation": "一方提问，另一方给出时间。",
                            "interpretation": "双方可能在协调日程。", "alternatives": ["也可能只是初步提议。"],
                            "evidenceIds": ["m1", "m2"], "theoryId": role["primary"],
                            "dimensionId": role["priorityDimensions"][0], "supportLevel": "tentative",
                        }],
                        "portraits": [
                            {"participantId": f"P{i}", "description": "讨论了时间安排。",
                             "strengths": [], "communicationNeeds": [], "evidenceIds": [f"m{i}"]}
                            for i in (1, 2)
                        ],
                        "suggestions": [],
                    }
                    with patch("relationship._request_json", return_value=output) as request:
                        report = analyze_prepared(job, config, log=lambda _: None)
                    self.assertEqual(report["mode"], "ai")
                    self.assertEqual(request.call_args.args[:2], (preview["systemPrompt"], preview["payloadText"]))
                    del report["relationshipLabel"]  # Saved records may omit the redundant display label.
                    html = render_report(report)
                    self.assertIn(role["label"] + "视角", html)
                    self.assertIn(role["hint"], html)
                    self.assertNotIn("PRIVATE_NAME", html)
                    sources = [ref for ref in REFERENCES if ref["theoryId"] in (role["primary"], *role["auxiliary"])]
                    self.assertTrue(sources)
                    self.assertEqual(report["frameworkProfile"]["references"], sources)
                    for i, ref in enumerate(sources, start=1):
                        self.assertIn(f'href="#ref-{i}"', html)
                        self.assertIn(f'id="ref-{i}"', html)
                        self.assertIn(ref["url"], html)
                    for ref in REFERENCES:
                        if ref not in sources:
                            self.assertNotIn(ref["url"], html)

    def test_unregistered_and_malformed_roles_are_rejected_before_loading_a_chat(self):
        for role in ("boss", "", "unknown", None, [], {}):
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, "请选择"):
                prepare_analysis("not-loaded.json", role)
