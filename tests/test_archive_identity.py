"""Only synthetic, already-exported messages. No reader, login, network or OCR."""
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from analysis_input import iter_analysis_input
from core import bundle
from relationship import IdentityRequired, inspect_archive, prepare_analysis
from screenshot_import import ScreenshotImport
from wechat_adapter import bundle_wechat


def qq_rows():
    return [{"id": str(i), "sender": {"name": name, "uid": uid, "uin": i + 100},
             "time": "2026-10-08T09:01:00+08:00", "content": {"elements": [
                 {"type": "text", "data": {"text": "合成消息"}}]}}
            for i, (name, uid) in enumerate([("我", "alpha"), ("乙", "beta")])]


def wx_rows():
    return [{"local_id": i, "sender": uid, "sender_username": uid, "sender_status": "resolved",
             "timestamp": 1791421200 + i * 60, "content": "合成消息"}
            for i, uid in enumerate(["alpha", "beta"])]


def selected(inspection):
    return [p["id"] for p in inspection["participants"] if p["isSelf"]]


class ArchiveIdentityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "source.json"
        self.dest = self.root / "archive"
        self.media = self.root / "media.zip"
        with zipfile.ZipFile(self.media, "w") as media:
            media.writestr("data/manifest.json", json.dumps({"chunks": [{"file": "data/chunk"}]}))
            media.writestr("data/chunk", '\n'.join(json.dumps({"id": "msg-" + r["id"]}) for r in qq_rows()))

    def qq(self, rows, *, paired=False, group=False, **manifest):
        self.source.write_text(json.dumps({"messages": rows, **manifest}), encoding="utf-8")
        return bundle(self.source, self.media if paired else None, self.dest, log=lambda _: None,
                      transcribe=False, group_chat=group)

    def wechat(self, rows, *, filters=None, **manifest):
        self.source.write_text(json.dumps({"exporter_version": "fixture", "messages": rows, **manifest}),
                               encoding="utf-8")
        return bundle_wechat(self.source, self.dest, log=lambda _: None, transcribe=False, filters=filters)

    def test_qq_top_level_and_nested_hints_reach_raw_and_both_archive_paths(self):
        for metadata in ({"selfUid": "beta"}, {"chatInfo": {"selfUin": "101"}},
                         {"chat": {"type": "private"}, "chatInfo": {"selfUid": "beta"}}):
            for paired in (False, True):
                with self.subTest(metadata=metadata, paired=paired):
                    self.qq(qq_rows(), paired=paired, **metadata)
                    self.assertEqual(selected(inspect_archive(self.source)), ["beta"])
                    self.assertEqual(selected(inspect_archive(self.dest)), ["beta"])
                    job = prepare_analysis(self.dest, "friend", {"mode": "local"}, require_identity=True)
                    self.assertEqual(job["preview"]["sample"][1]["participantId"], "P1")
                    rows = [json.loads(row) for row in (self.dest / "messages.jsonl").read_bytes().splitlines()]
                    self.assertIs(rows[1]["sender"]["isSelf"], True)

    def test_qq_explicit_row_flag_and_numeric_uin(self):
        for paired in (False, True):
            rows = qq_rows()
            rows[1]["isSelf"] = True
            self.qq(rows, paired=paired)
            self.assertEqual(selected(inspect_archive(self.dest)), ["beta"])
            self.qq(qq_rows(), paired=paired, selfUin=101)
            self.assertEqual(selected(inspect_archive(self.dest)), ["beta"])

    def test_paired_qq_jsonl_preserves_adjacent_chat_metadata(self):
        path = self.root / "messages.jsonl"
        path.write_text("\n".join(map(json.dumps, qq_rows())), encoding="utf-8")
        manifest = self.root / "manifest.json"
        manifest.write_text(json.dumps({"selfUid": "beta"}), encoding="utf-8")
        bundle(path, self.media, self.dest, transcribe=False, log=lambda _: None)
        self.assertEqual(selected(inspect_archive(self.dest)), ["beta"])

    def test_explicit_top_level_group_and_unknown_sender_id(self):
        rows = qq_rows()
        self.source.write_text(json.dumps({"messages": rows, "group": True}))
        self.assertTrue(inspect_archive(self.source)["quality"]["isGroup"])
        for unknown in ("0", "-1", "undefined"):
            rows[1]["sender"] = {"uid": unknown}
            self.source.write_text(json.dumps({"messages": rows, "selfUid": "alpha"}))
            self.assertEqual(inspect_archive(self.source)["quality"]["unresolvedSenders"], 1)
            with self.assertRaisesRegex(ValueError, "无法确认发送者"):
                prepare_analysis(self.source, "friend", require_identity=True)

    def test_paired_media_can_disqualify_a_group_but_cannot_establish_self(self):
        with zipfile.ZipFile(self.media, "w") as media:
            media.writestr("data/manifest.json", json.dumps({
                "chatInfo": {"chatType": 2, "selfUid": "beta"}, "chunks": [{"file": "data/chunk"}]}))
            media.writestr("data/chunk", '\n'.join(json.dumps({"id": r["id"]}) for r in qq_rows()))
        summary = self.qq(qq_rows(), paired=True)
        self.assertFalse(summary["analysisEligible"])
        info = inspect_archive(self.dest)
        self.assertTrue(info["quality"]["isGroup"])
        self.assertEqual(selected(info), [])

    def test_no_guess_from_display_name_other_side_or_nonboolean_values(self):
        rows = qq_rows()
        rows[0]["sender"]["isSelf"] = False
        rows[1]["sender"]["isSelf"] = "true"
        self.qq(rows, selfUid=True, selfUin=0)
        result = inspect_archive(self.dest)
        self.assertEqual(selected(result), [])
        self.assertFalse(result["quality"].get("selfConflict"))
        with self.assertRaises(IdentityRequired):
            prepare_analysis(self.dest, "friend", require_identity=True)
        self.assertEqual(prepare_analysis(self.dest, "friend", {"selfId": "beta"})["preview"]["sample"][1]["participantId"], "P1")

    def test_conflicting_hints_are_never_auto_selected_and_allow_manual_choice(self):
        for words in [{"selfUid": "alpha", "chatInfo": {"selfUid": "beta"}},
                      {"selfUid": "alpha", "selfUin": "101"}]:
            for paired in (False, True):
                self.qq(qq_rows(), paired=paired, **words)
                for path in (self.source, self.dest):
                    info = inspect_archive(path)
                    self.assertTrue(info["quality"]["selfConflict"])
                    self.assertEqual(selected(info), [])
                    with self.assertRaises(IdentityRequired):
                        prepare_analysis(path, "friend", require_identity=True)
                self.assertTrue(prepare_analysis(self.dest, "friend", {"selfId": "alpha"}))

    def test_cross_message_conflict_does_not_treat_missing_as_false(self):
        for last, conflict in [(False, True), (None, False)]:
            rows = qq_rows()
            rows[1]["sender"]["isSelf"] = True
            rows.append({**rows[1], "id": "more", "sender": {**rows[1]["sender"], "isSelf": last}})
            self.qq(rows)
            _, iterator, metadata = iter_analysis_input(self.source)
            list(iterator)
            self.assertIs(metadata["selfConflict"], conflict)
            self.assertEqual(selected(inspect_archive(self.dest)), [] if conflict else ["beta"])
        rows = qq_rows()
        rows[1]["sender"]["isSelf"] = False
        self.qq(rows, selfUid="beta")
        self.assertTrue(inspect_archive(self.dest)["quality"]["selfConflict"])
        self.assertEqual(selected(inspect_archive(self.dest)), [])

    def test_group_signals_override_private_labels_with_only_two_speakers(self):
        for metadata in [{"chatInfo": {"type": "private", "chatType": 2}},
                         {"peer": {"chatType": 2}}, {"isGroup": True}, {"group": True},
                         {"chat": {"groupCode": "789"}}, {"chat_type": "group-chat"}]:
            for paired in (False, True):
                with self.subTest(metadata=metadata, paired=paired):
                    result = self.qq(qq_rows(), paired=paired, **metadata)
                    self.assertIs(result["analysisEligible"], False)
                    self.assertTrue(inspect_archive(self.dest)["quality"]["isGroup"])
                    with self.assertRaises(ValueError):
                        prepare_analysis(self.dest, "friend", {"selfId": "beta"})

    def test_group_on_message_or_third_sender_but_not_content_type(self):
        rows = qq_rows()
        rows[0]["type"] = 2
        self.qq(rows)
        self.assertFalse(inspect_archive(self.dest)["quality"]["isGroup"])
        rows[1]["peer"] = {"chatType": 2}
        self.qq(rows)
        self.assertTrue(inspect_archive(self.dest)["quality"]["isGroup"])
        rows = qq_rows()
        rows.append({**rows[0], "id": "third", "sender": {"uid": "third"}})
        self.qq(rows)
        self.assertTrue(inspect_archive(self.dest)["quality"]["isGroup"])

    def test_wechat_explicit_flags_and_unresolved_records(self):
        for key in ("isSelf", "is_self"):
            rows = wx_rows()
            rows[1][key] = True
            self.wechat(rows, chat_type="private")
            self.assertEqual(selected(inspect_archive(self.dest)), ["beta"])
        self.wechat(wx_rows(), selfUid="alpha")
        self.assertEqual(selected(inspect_archive(self.dest)), ["alpha"])
        rows = wx_rows()
        rows[1].update(isSelf=True, is_self=False)
        self.wechat(rows)
        self.assertTrue(inspect_archive(self.dest)["quality"]["selfConflict"])
        self.assertEqual(selected(inspect_archive(self.dest)), [])
        rows[1].update(is_self=True, sender_status="unresolved")
        self.wechat(rows)
        result = inspect_archive(self.dest)
        self.assertEqual(selected(result), [])
        self.assertEqual(result["quality"]["unresolvedSenders"], 1)

    def test_wechat_room_id_and_filtered_group(self):
        self.wechat(wx_rows(), chat_username="synthetic@chatroom", chat_type="private")
        self.assertTrue(inspect_archive(self.dest)["quality"]["isGroup"])
        rows = wx_rows()
        rows.append({**rows[0], "local_id": 4, "timestamp": 1791421320, "sender_username": "gamma"})
        self.wechat(rows, filters={"endTime": 1791421260})
        info = inspect_archive(self.dest)
        self.assertEqual(len(info["participants"]), 2)
        self.assertTrue(info["quality"]["isGroup"])

    def test_reviewed_screenshot_roles_survive_without_relying_on_bubble_positions(self):
        service = ScreenshotImport()
        generation = service.reset()["generation"]
        self.addCleanup(service.temp.cleanup)
        image = self.root / "source.png"
        image.write_bytes(b"synthetic placeholder, no image recognition or crop")
        service.images["page"] = {"original": image, "extension": "png", "width": 100, "height": 100}
        rows = [{"image": "page", "sender": role, "kind": "text", "text": "合成文字",
                 "box": [.1, .2, .3, .1], "time": "2026-10-10T09:31:00+08:00"} for role in ("other", "self")]
        path, _ = service.export({"reviewed": True, "generation": generation, "output": str(self.root),
                                  "order": ["page"], "rows": rows})
        self.assertEqual(selected(inspect_archive(path)), ["screenshot:self"])
