"""Verify opt-in bookmarks using actual local QQ archives and identity pauses."""
import datetime as dt
import json
import os
from pathlib import Path
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_core import test_directory
from test_qq_messages import records
from core import bundle
from pending_report import PendingReport, _identifier
from report_flow import ExportReport


class PendingReportTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(test_directory()))
        self.target = self.root / "chat-0123456789ab"
        self.data = self.root / "settings"
        self.pending = PendingReport(self.data)
        self.source = self.root / "input.json"
        self.source.write_text(json.dumps({"messages": records(), "chatInfo": {"type": "private"}}),
                               encoding="utf-8")
        for name in ("relationship._call_api", "relationship._plan_batches"):
            forbidden = self.enterContext(patch(name, side_effect=AssertionError("offline only")))
            self.addCleanup(forbidden.assert_not_called)
        self.summary = bundle(self.source, None, self.target, log=lambda _: None)
        self.controller = SimpleNamespace(lock=threading.RLock(), stop=threading.Event(), state={},
                                          generate_report=Mock(), log=Mock())
        self.flow = ExportReport("colleague", "export", "report", include_groups=True)
        self.flow.run(self.controller, self.target, self.summary)
        self.assertEqual(self.flow.phase, "identity")

    def test_restart_rebuilds_only_candidates_and_fresh_local_task(self):
        self.assertIsNone(self.pending.info())
        self.assertFalse(self.data.exists())
        self.flow.apiKey = "private-key"
        self.flow.authorization = "private-approval"
        info = self.pending.save(self.flow, self.target)
        self.assertEqual(set(info), {"id", "relationshipLabel", "selfRoleLabel", "messageCount", "savedAt"})
        self.assertEqual((info["relationshipLabel"], info["selfRoleLabel"], info["messageCount"]),
                         ("同事", "下属", 3))
        bookmark, = self.data.iterdir()
        stored = json.loads(bookmark.read_bytes())
        self.assertEqual(set(stored), {"id", "folder", "relationship", "selfRole", "savedAt",
                                       "fingerprint", "messageCount", "revision"})
        self.assertRegex(stored["revision"], r"^[0-9a-f]{24}$")
        self.assertNotIn(self.root.name, str(info))
        for phrase in ("示例甲", "示例乙", "你好", "谢谢你", "private-key", "private-approval", self.flow.id):
            self.assertNotIn(phrase, str(stored))
        self.source.unlink()
        after = PendingReport(self.data)
        with patch("pending_report._archive", side_effect=AssertionError("startup should not read chats")):
            self.assertEqual(after.info(), info)
        with patch.object(ExportReport, "run", side_effect=AssertionError("must stop at identity")):
            flow, target, summary = after.restore(info["id"])
        self.assertEqual(target, self.target)
        self.assertEqual(summary["messageCount"], 3)
        self.assertNotIn("chat", summary)
        self.assertEqual(flow.phase, "identity")
        self.assertNotEqual(flow.id, self.flow.id)
        self.assertEqual(flow.public()["participants"], self.flow.public()["participants"])
        self.assertEqual(flow.public()["selfRole"], "report")
        self.assertFalse(flow.include_groups)
        self.assertFalse(hasattr(flow, "apiKey"))
        self.controller.generate_report.assert_not_called()
        with self.assertRaises(ValueError):
            flow.resume({"id": self.flow.id, "index": 0}, target)
        self.assertTrue(flow.resume({"id": flow.id, "index": 0}, target))
        after.clear(info["id"])
        self.assertIsNone(self.pending.info())
        self.assertTrue((target / "messages.jsonl").is_file())
        self.assertFalse((target / "relationship-reports").exists())

    def test_only_current_identity_task_can_be_saved(self):
        with self.assertRaises(ValueError):
            self.pending.save(self.flow, self.root)
        self.flow.resume({"id": self.flow.id, "index": 1}, self.target)
        with self.assertRaises(ValueError):
            self.pending.save(self.flow, self.target)
        self.assertFalse(self.data.exists())

    def test_replacement_refuses_stale_actions_and_caller_paths(self):
        instant = dt.datetime.now(dt.timezone.utc)
        with patch("pending_report.dt.datetime", wraps=dt.datetime) as clock:
            clock.now.return_value = instant
            old = self.pending.save(self.flow, self.target)
            new = PendingReport(self.data).save(self.flow, self.target)
        self.assertEqual(old["savedAt"], new["savedAt"])
        self.assertNotEqual(old["id"], new["id"])
        for invalid in (old["id"], self.flow.id, str(self.target), {"path": str(self.target)}, None):
            with self.assertRaises(ValueError):
                self.pending.restore(invalid)
        with self.assertRaises(ValueError):
            self.pending.clear(old["id"])
        self.assertEqual(self.pending.info(), new)
        self.pending.clear()
        self.pending.clear()
        self.assertIsNone(self.pending.info())

    def test_legacy_bookmarks_restore_and_are_upgraded_by_the_next_save(self):
        self.pending.save(self.flow, self.target)
        bookmark, = self.data.iterdir()
        stored = json.loads(bookmark.read_bytes())
        stored.pop("revision")
        stored.pop("id")
        legacy = _identifier(stored)
        bookmark.write_text(json.dumps({**stored, "id": legacy}), encoding="utf-8")
        self.assertEqual(self.pending.info()["id"], legacy)
        _, target, _ = self.pending.restore(legacy)
        self.assertEqual(target, self.target)
        newer = self.pending.save(self.flow, self.target)
        self.assertNotEqual(newer["id"], legacy)
        with self.assertRaises(ValueError):
            self.pending.clear(legacy)

    def test_a_reexported_archive_resumes_the_right_copy(self):
        from archive_delivery import publish_archive

        target, summary = publish_archive(
            self.target, lambda staged: bundle(self.source, None, staged, log=lambda _: None),
            stop=threading.Event(),
        )
        self.assertNotEqual(target, self.target)
        flow = ExportReport("colleague", "export", "report", include_groups=True)
        flow.run(self.controller, target, summary)
        info = self.pending.save(flow, target)
        restored, actual, _ = PendingReport(self.data).restore(info["id"])
        self.assertEqual(actual, target)
        self.assertEqual(restored.phase, "identity")
        self.assertTrue((self.target / "messages.jsonl").is_file())

    def test_same_size_same_time_edits_do_not_pass_restore(self):
        info = self.pending.save(self.flow, self.target)
        messages = self.target / "messages.jsonl"
        original = messages.read_text(encoding="utf-8")
        before = messages.stat()
        messages.write_text(original.replace("示例甲", "示例丙"), encoding="utf-8")
        os.utime(messages, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.flow.check_archive()  # File stamps alone do not detect this edit.
        with self.assertRaisesRegex(ValueError, "档案") as error:
            self.pending.restore(info["id"])
        self.assertNotIn(self.root.name, str(error.exception))
        self.assertEqual(self.pending.info(), info)

    def test_incomplete_archive_and_missing_folder_are_rejected(self):
        info = self.pending.save(self.flow, self.target)
        for name in ("manifest.json", "index.html", "data/messages-00000.js", "messages.jsonl"):
            path = self.target / name
            moved = path.rename(self.root / path.name)
            with self.assertRaises(ValueError):
                self.pending.restore(info["id"])
            with self.assertRaises(ValueError):
                self.pending.save(self.flow, self.target)
            moved.rename(path)
        self.target.rename(self.root / "moved")
        with self.assertRaises(ValueError):
            self.pending.restore(info["id"])
        self.pending.clear(info["id"])
        self.assertTrue((self.root / "moved" / "index.html").exists())

    def test_modified_bookmark_fails_before_reading_its_folder(self):
        info = self.pending.save(self.flow, self.target)
        bookmark, = self.data.iterdir()
        payload = json.loads(bookmark.read_bytes())
        payload["folder"] = str(self.root / "chat-abcdef012345")
        bookmark.write_text(json.dumps(payload), encoding="utf-8")
        with patch("pending_report._archive", side_effect=AssertionError("do not open an injected path")):
            self.assertIsNone(self.pending.info())
            with self.assertRaises(ValueError):
                self.pending.restore(info["id"])
        self.pending.clear()
        self.assertFalse(bookmark.exists())

    def test_concurrent_removal_wins_and_recovery_cannot_skip_identity(self):
        info = self.pending.save(self.flow, self.target)
        with patch("pending_report.prepare_analysis", return_value={}):
            with self.assertRaises(ValueError):
                self.pending.restore(info["id"])
        from relationship import prepare_analysis

        def removed(*args, **kwargs):
            self.pending.clear(info["id"])
            return prepare_analysis(*args, **kwargs)

        with patch("pending_report.prepare_analysis", side_effect=removed):
            with self.assertRaises(ValueError):
                self.pending.restore(info["id"])
        self.assertIsNone(self.pending.info())

    def test_linked_archive_data_does_not_restore(self):
        info = self.pending.save(self.flow, self.target)
        path = self.target / "data"
        moved = path.rename(self.root / "data")
        try:
            path.symlink_to(moved, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Creating symlinks requires Developer Mode on Windows")
            raise
        with self.assertRaises(ValueError):
            self.pending.restore(info["id"])
        with self.assertRaises(ValueError):
            self.pending.save(self.flow, self.target)

    def test_write_failure_preserves_last_bookmark(self):
        info = self.pending.save(self.flow, self.target)
        with patch("pending_report._atomic_write", side_effect=OSError(str(self.root))):
            with self.assertRaisesRegex(ValueError, "保存") as error:
                self.pending.save(self.flow, self.target)
        self.assertNotIn(self.root.name, str(error.exception))
        self.assertEqual(self.pending.info(), info)
