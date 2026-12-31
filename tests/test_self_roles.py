"""A declared speaking role guides review without changing message evidence."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from analysis_prompts import analysis_system
from psychology_frameworks import get_framework_profile
from relationship import IdentityRequired, analyze_prepared, prepare_analysis
from relationship_report import render_report, write_report
from relationship_roles import public_roles, selected_self_role, validate_self_role
from report_public import public_report
from test_core import test_directory as archive_directory


class SelfRoleTests(unittest.TestCase):
    def setUp(self):
        folder = archive_directory()
        self.path = Path(folder.__enter__()) / "messages.jsonl"
        self.addCleanup(folder.__exit__, None, None, None)
        self.messages = [
            {"id": f"raw{i}", "time": f"2026-12-15T19:0{i}:00+08:00",
             "sender": {"uid": f"user{i}", "name": f"PRIVATE_NAME_{i}", "isSelf": i == 2},
             "text": text}
            for i, text in enumerate(("初稿和分工需要重新确认吗？", "谢谢，我来跟进。"), 1)
        ]
        self.save()

    def save(self):
        self.path.write_text("\n".join(map(json.dumps, self.messages)), encoding="utf-8")

    def local(self, relationship, **options):
        job = prepare_analysis(self.path, relationship, {"mode": "local", **options})
        return analyze_prepared(job, log=lambda _: None)

    def test_registered_pairs_and_detached_picker(self):
        expected = {
            "colleague": ["manager", "report", "peer"], "client": ["client", "provider"],
            "classmate": ["leader", "member", "peer"], "parent_child": ["parent", "child"],
            "mentor": ["teacher", "student", "mentor", "mentee"], "roommate": ["payer", "sharer", "peer"],
        }
        for role in public_roles():
            key = role["id"]
            self.assertEqual([s["id"] for s in role["selfRoles"]], expected.get(key, []))
            self.assertEqual(validate_self_role(key, ""), "")
            for option in role["selfRoles"]:
                self.assertEqual(set(option), {"id", "label", "otherLabel", "hint"})
                self.assertTrue(all(option.values()))
                self.assertEqual(validate_self_role(key, option["id"]), option["id"])
                option["hint"] = "MUTATED"
        self.assertNotIn("MUTATED", str(public_roles()))

    def test_stale_or_untrusted_directions_fail_before_loading(self):
        for key, direction in (("mentor", "manager"), ("client", "peer"), ("dating", "teacher"),
                               ("mentor", "teacher\nSTALE"), ("mentor", None), ("mentor", {}),
                               ("mentor", []), ("mentor", False), ("", ""), ([], "")):
            with self.subTest(key=key, direction=direction):
                with self.assertRaises(ValueError):
                    validate_self_role(key, direction)
                with self.assertRaises(ValueError):
                    prepare_analysis("missing.jsonl", key, {"selfRole": direction})

    def test_all_directions_leave_counts_findings_and_evidence_intact(self):
        actions = set()
        for role in public_roles():
            key = role["id"]
            baseline = self.local(key)
            self.assertNotIn("selfRoleLabel", baseline)
            self.assertNotIn("selfRole", baseline["frameworkProfile"])
            self.assertEqual(self.local(key, selfRole="")["suggestions"], baseline["suggestions"])
            for option in role["selfRoles"]:
                with self.subTest(key=key, direction=option["id"]):
                    result = self.local(key, selfRole=option["id"])
                    for field in ("participants", "stats", "sentiment", "findings", "portraits", "evidence"):
                        self.assertEqual(result[field], baseline[field])
                    self.assertEqual(result["selfRoleLabel"], option["label"])
                    self.assertEqual(result["otherRoleLabel"], option["otherLabel"])
                    self.assertNotIn(result["suggestions"][0], baseline["suggestions"])
                    actions.add(result["suggestions"][0])
                    self.assertIn(f'本人为{option["label"]}，对方为{option["otherLabel"]}', render_report(result))
        self.assertEqual(len(actions), 17)

    def test_ambiguous_self_requires_identity_even_if_first_sender_is_available(self):
        for message in self.messages:
            del message["sender"]["isSelf"]
        self.save()
        with self.assertRaises(IdentityRequired) as context:
            self.local("mentor", selfRole="teacher")
        self_id = context.exception.people[1]["id"]
        preview = prepare_analysis(self.path, "mentor", {"selfRole": "teacher", "selfId": self_id})["preview"]
        self.assertEqual(preview["sample"][0]["participantId"], "P2")
        self.assertEqual(preview["sample"][1]["participantId"], "P1")
        self.assertIn("P1（本人）为教师，P2（对方）为学生", preview["systemPrompt"])

    def test_all_prompt_phases_use_only_registered_role_context(self):
        for role in public_roles():
            for option in role["selfRoles"]:
                key, direction = role["id"], option["id"]
                choice = selected_self_role(key, direction)
                profile = get_framework_profile(key, direction)
                profile.update(selfRoleLabel="BAD_LABEL", otherRoleLabel="BAD_LABEL")
                for partial in (False, True):
                    for synthesis in (False, True):
                        prompt = analysis_system("", partial, synthesis, profile)
                        self.assertIn(choice.question, prompt)
                        self.assertIn(f"P1（本人）为{choice.label}，P2（对方）为{choice.other_label}", prompt)
                        self.assertNotIn("BAD_LABEL", prompt)
                        self.assertLess(len(prompt), 3200)

    def test_batched_preview_and_local_fallback_retain_direction(self):
        self.messages[0]["text"] *= 280
        self.messages[1]["text"] *= 320
        self.save()
        job = prepare_analysis(self.path, "colleague", {"selfRole": "report", "batchChars": 8000})
        preview = job["preview"]
        self.assertGreater(len(preview["batches"]), 1)
        for text in [b["payloadText"] for b in preview["batches"]] + [preview["synthesis"]["payloadTemplate"]]:
            payload = json.loads(text)
            self.assertEqual(payload["selfRole"], "report")
            self.assertEqual(payload["selfRoleLabel"], "下属")
            self.assertEqual(payload["otherRoleLabel"], "上级")
            self.assertNotIn("PRIVATE_NAME", text)
        config = {"endpoint": "http://localhost:9137", "model": "test", "apiKey": ""}
        with patch("relationship._request_json", side_effect=ValueError("invalid")):
            report = analyze_prepared(job, config, log=lambda _: None)
        self.assertEqual(report["aiStatus"]["state"], "failed")
        self.assertEqual(report["selfRoleLabel"], "下属")
        self.assertEqual(report["suggestions"], self.local("colleague", selfRole="report")["suggestions"])

    def test_ai_output_cannot_swap_declared_roles(self):
        job = prepare_analysis(self.path, "mentor", {"selfRole": "mentee", "selfRoleLabel": "FORGED"})
        output = {
            "selfRole": "mentor", "selfRoleLabel": "FORGED", "otherRoleLabel": "FORGED",
            "summary": "双方讨论了一项安排。", "findings": [], "suggestions": [],
            "portraits": [{"participantId": person, "description": "参与了讨论。",
                           "strengths": [], "communicationNeeds": [], "evidenceIds": [mid]}
                          for person, mid in (("P1", "m2"), ("P2", "m1"))],
        }
        config = {"endpoint": "http://localhost:9137", "model": "test", "apiKey": ""}
        with patch("relationship._request_json", return_value=output) as request:
            result = analyze_prepared(job, config, log=lambda _: None)
        self.assertEqual(result["mode"], "ai")
        self.assertEqual(request.call_args.args[:2], (job["preview"]["systemPrompt"], job["preview"]["payloadText"]))
        self.assertEqual(result["selfRole"], "mentee")
        self.assertNotIn("FORGED", str(result))
        self.assertIn("本人为学员，对方为导师", render_report(result))

    def test_report_whitelist_reconstructs_labels_from_valid_pair_only(self):
        result = self.local("client", selfRole="provider")
        result.update(selfRoleLabel="PRIVATE_LABEL", otherRoleLabel="PRIVATE_LABEL")
        result["frameworkProfile"].update(selfRole="BAD", selfRoleLabel="PRIVATE_LABEL")
        result["selfRoles"] = [{"id": "PRIVATE_LABEL"}]
        path = Path(write_report(result, self.path.parent))
        saved = (path.parent / "report-data.json").read_text(encoding="utf-8")
        self.assertEqual(json.loads(saved)["selfRoleLabel"], "服务方")
        self.assertIn("本人为服务方，对方为客户", path.read_text(encoding="utf-8"))
        for forbidden in ("PRIVATE_LABEL", "PRIVATE_NAME", "evidenceIds", "谢谢，我来跟进"):
            self.assertNotIn(forbidden, saved)
        for invalid in ("teacher", "PRIVATE_ROLE", ["provider"], None):
            result["selfRole"] = invalid
            public = public_report(result)
            for obj in (public, public["frameworkProfile"]):
                self.assertTrue({"selfRole", "selfRoleLabel", "otherRoleLabel"}.isdisjoint(obj))
