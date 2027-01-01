"""One opt-in local bookmark for a paused export, never an analysis request."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import threading

from analysis_input import MAX_ARCHIVE_BYTES, MAX_MANIFEST_BYTES, group_signal
from archive_delivery import archive_family
from file_intake import _source_path
from relationship import IdentityRequired, TZ, prepare_analysis
from relationship_roles import RELATIONSHIPS, selected_self_role
from report_flow import ExportReport, _stamp
from report_history import _atomic_write


_LOCK = threading.RLock()
_FIELDS = {"folder", "relationship", "selfRole", "messageCount", "savedAt", "fingerprint"}
_CURRENT_FIELDS = _FIELDS | {"revision"}
_SUMMARY = ("format", "platform", "messageCount", "media", "voiceTranscription", "warnings",
            "historyCompleteness", "mediaProvided", "analysisEligible")
_INVALID = "待办记录已过期或不可用，请重新选择已保存的档案。"
_CHANGED = "档案已移动、修改或不完整，请重新读取档案并核对本人身份。"
_ERRORS = (OSError, RuntimeError, ValueError, TypeError, AttributeError, KeyError, OverflowError)


def _identifier(item):
    # A freshness/integrity check, not an authentication secret. The local
    # API authenticates the client; the server supplies all bookmark fields.
    payload = json.dumps(item, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(b"pending-report-v1\n" + payload).hexdigest()


def _public(item):
    role = selected_self_role(item["relationship"], item["selfRole"])
    return {"id": _identifier(item), "relationshipLabel": RELATIONSHIPS[item["relationship"]],
            "selfRoleLabel": role.label if role else "", "messageCount": item["messageCount"],
            "savedAt": item["savedAt"]}


def _valid_count(count):
    return type(count) is int and 2 <= count <= 500_000


def _archive(folder):
    """Verify the fixed files created by save_archive, never manifest-supplied paths."""
    if (archive_family(folder) is None or not folder.is_absolute()
            or _source_path(folder) != folder or not folder.is_dir()):
        raise ValueError
    stamp = _stamp(folder)
    fingerprint = hashlib.sha256()

    def check(name, limit=None):
        path = folder / name
        if path.resolve(strict=True) != path or path.is_symlink() or not path.is_file():
            raise ValueError
        with path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            if not stat.st_size or (limit and stat.st_size > limit):
                raise ValueError
            fingerprint.update(json.dumps([name, stat.st_dev, stat.st_ino,
                                           stat.st_size, stat.st_mtime_ns]).encode())
            if name == "manifest.json":
                raw = stream.read(MAX_MANIFEST_BYTES + 1)
                fingerprint.update(raw)
                return json.loads(raw.decode("utf-8-sig"))
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                fingerprint.update(block)

    summary = check("manifest.json", MAX_MANIFEST_BYTES)
    count = summary["messageCount"]
    if (summary.get("format") != "chatarchive/1" or summary.get("platform") not in ("QQ", "WeChat")
            or not _valid_count(count) or group_signal(summary) or summary.get("analysisEligible") is False):
        raise ValueError
    check("messages.jsonl", MAX_ARCHIVE_BYTES)
    for name in ("index.html", "media-manifest.json", "analysis.txt"):
        check(name)
    for i in range((count + 999) // 1000):
        check(f"data/messages-{i:05d}.js")
    if _stamp(folder) != stamp:
        raise ValueError
    return {key: summary[key] for key in _SUMMARY if key in summary}, fingerprint.hexdigest(), stamp


class PendingReport:
    """The sole writer is the explicit save action on the live identity step."""

    def __init__(self, root):
        self._path = Path(root) / "pending-report.local.json"

    def _read(self):
        try:
            path = self._path
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
                return None
            item = json.loads(path.read_bytes())
            identifier = item.pop("id")
            # Accept older bookmarks without a revision, but reject unknown fields.
            if (set(item) not in (_FIELDS, _CURRENT_FIELDS) or _identifier(item) != identifier
                    or ("revision" in item and not re.fullmatch(r"[0-9a-f]{24}", item["revision"]))
                    or not _valid_count(item["messageCount"]) or not isinstance(item["folder"], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", item["fingerprint"])
                    or dt.datetime.fromisoformat(item["savedAt"]).isoformat() != item["savedAt"]):
                return None
            selected_self_role(item["relationship"], item["selfRole"])
            return item
        except _ERRORS:
            return None

    def _match(self, identifier):
        item = self._read()
        if not item or _identifier(item) != identifier:
            raise ValueError(_INVALID)
        return item

    def info(self):
        """A startup lookup must not read the archive or recover identities."""
        with _LOCK:
            item = self._read()
        return _public(item) if item else None

    def save(self, flow, target):
        if (not isinstance(flow, ExportReport) or flow.phase != "identity" or flow.origin != "export"
                or flow.is_group or len(flow._people) != 2 or flow._path != target):
            raise ValueError("只有等待选择本人的已归档双人任务可以保存。")
        try:
            flow.check_archive()
            summary, fingerprint, _ = _archive(Path(target))
            flow.check_archive()
            # Two saves can share a clock tick on Windows. Every replacement
            # must invalidate older restore/clear buttons, even after a restart.
            item = {"folder": str(target), "relationship": flow.relationship, "selfRole": flow.self_role,
                    "revision": secrets.token_hex(12),
                    "messageCount": summary["messageCount"], "fingerprint": fingerprint,
                    "savedAt": dt.datetime.now(TZ).isoformat()}
            public = _public(item)
        except _ERRORS:
            raise ValueError(_CHANGED) from None
        with _LOCK:
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                _atomic_write(self._path, json.dumps({**item, "id": public["id"]}).encode())
            except OSError:
                raise ValueError("无法保存待办，请检查本机数据目录的写入权限和可用空间。") from None
        return public

    def restore(self, id):
        """Rebuild candidates only. Never call run(), resume() or a report writer."""
        with _LOCK:
            item = self._match(id)
        try:
            target = Path(item["folder"])
            summary, fingerprint, stamp = _archive(target)
            if fingerprint != item["fingerprint"] or summary["messageCount"] != item["messageCount"]:
                raise ValueError
            flow = ExportReport(item["relationship"], "export", item["selfRole"])
            flow._path, flow._stamp = target, stamp
            flow.check_archive()
            try:
                prepare_analysis(target, flow.relationship, {"mode": "local", "selfRole": flow.self_role},
                                 require_identity=True)
            except IdentityRequired as question:
                flow._people = tuple(question.people)
                flow.update("identity", str(question))
            else:
                raise ValueError  # This is no longer an identity question.
            flow.check_archive()
        except _ERRORS:
            raise ValueError(_CHANGED) from None
        with _LOCK:
            self._match(id)  # A concurrent removal or replacement wins.
        return flow, target, summary

    def clear(self, id=None):
        with _LOCK:
            if id is not None:
                self._match(id)
            try:
                self._path.unlink(missing_ok=True)
            except OSError:
                raise ValueError("无法移除待办，请检查本机数据目录的写入权限。") from None
