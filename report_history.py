"""Local report bookmarks. Never cache the conversation or the report body."""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import threading

from relationship_roles import RELATIONSHIPS, selected_self_role


_LOCK = threading.RLock()
_PUBLIC = ("id", "label", "generatedAt", "mode", "messageCount", "activeDays", "start", "end")
_CATEGORIES = ("positive", "negative", "mixed", "unmarked")
_UNAVAILABLE = "报告文件已移走、损坏或发生变化，请重新生成报告。"
_BAD_INDEX = "历史索引无法验证，请清空索引后重试。报告文件不会被删除。"
_BAD_MONTH = "月度统计不完整或不一致，无法可靠对比。"


def _count(value):
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError
    return value


def _metadata(report):
    """Rebuild labels from application-owned roles, never from display names."""
    try:
        relationship = report["relationship"]
        if relationship == "group":
            label = "群聊"
        else:
            role = selected_self_role(relationship, report.get("selfRole", ""))
            label = RELATIONSHIPS[relationship] + (" · 我是" + role.label if role else "")
        mode = report["mode"]
        if mode not in ("ai", "local", "local_fallback"):
            raise ValueError
        if report.get("aiStatus", {}).get("state") == "failed":
            mode = "local_fallback"
        stats = report["stats"]
        dates = stats["dateRange"]
        return {
            "label": label, "mode": mode,
            "generatedAt": dt.datetime.fromisoformat(report["generatedAt"]).isoformat(),
            "messageCount": _count(stats["messageCount"]), "activeDays": _count(stats["activeDays"]),
            **{key: dt.datetime.fromisoformat(dates[key]).date().isoformat() if dates.get(key) else None
               for key in ("start", "end")},
        }
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        raise ValueError("无法识别报告的关系或统计信息。") from None


def _monthly(report):
    """Omit calendar padding. Distinguish zero texts from unknown text data."""
    def by_month(rows):
        result = {}
        for row in rows:
            month = row["month"]
            if month in result or dt.date.fromisoformat(month + "-01").isoformat()[:7] != month:
                raise ValueError
            result[month] = row
        return result

    try:
        stats = report["stats"]
        volume = by_month(stats.get("monthlyCounts", []))
        sentiment = by_month(report.get("sentiment", {}).get("monthly", []))
        rows = []
        for month in sorted(volume):
            amount = _count(volume[month]["count"])
            total = counts = None
            if month in sentiment:
                source = sentiment[month]
                total = _count(source["total"])
                counts = {key: _count(source["counts"][key]) for key in _CATEGORIES}
                if sum(counts.values()) != total or total > amount:
                    raise ValueError
            if amount:
                rows.append({"month": month, "messageCount": amount, "textCount": total, "counts": counts})
        if sum(row["messageCount"] for row in rows) > stats["messageCount"]:
            raise ValueError
        return rows
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        raise ValueError(_BAD_MONTH) from None


def _files(folder):
    # These are the only two paths the publisher creates. Check every lookup:
    # a formerly legitimate folder or one of its parents may now be a link.
    if (not folder.is_absolute() or folder.parent.name != "relationship-reports"
            or not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[a-f0-9]{6}", folder.name)
            or folder.resolve(strict=True) != folder):
        raise ValueError
    paths = (folder / "report.html", folder / "report-data.json")
    for path in paths:
        if path.is_symlink() or not path.is_file():
            raise ValueError
    return paths


def _available(folder):
    # Listing performs no bulk reads. Verify both digests before actual use.
    try:
        _files(folder)
        return True
    except (OSError, RuntimeError, ValueError):
        return False


def _artifacts(folder, expected=None):
    try:
        fingerprints, files = [], []
        for index, path in enumerate(_files(folder)):
            # Bound each read to its original size and verify precisely the
            # bytes we will return, without reopening the path for serving.
            with path.open("rb") as stream:
                raw = stream.read(expected[index][0] + 1 if expected else -1)
            fingerprint = [len(raw), hashlib.sha256(raw).hexdigest()]
            if not raw or (expected and fingerprint != expected[index]):
                raise ValueError
            fingerprints.append(fingerprint)
            files.append(raw)
        return fingerprints, files[0], files[1]
    except (OSError, RuntimeError, ValueError):
        raise ValueError(_UNAVAILABLE) from None


def _atomic_write(path, data):
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(stream.name, path)
    finally:
        Path(stream.name).unlink(missing_ok=True)


def _signature(key, items):
    raw = json.dumps(items, sort_keys=True, separators=(",", ":")).encode()
    return hmac.digest(key, b"report-history-v1\n" + raw, "sha256").hex()


def _public(item, available=True):
    return {**{key: item[key] for key in _PUBLIC}, "available": available}


class ReportHistory:
    def __init__(self, root):
        self._index = Path(root) / "report-history.local.json"
        self._key = Path(root) / "report-history.local.key"

    def _load(self):
        # Authenticate the entire index before touching any path inside it.
        # The independent, installation-local key is unrelated to AI accounts.
        try:
            if self._index.is_symlink() or self._key.is_symlink():
                raise ValueError
            if not self._index.exists():
                return []
            saved = json.loads(self._index.read_bytes())
            items = saved["items"]
            key = self._key.read_bytes()
            if len(key) != 32 or not hmac.compare_digest(_signature(key, items), saved["signature"]):
                raise ValueError
            return items
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            raise ValueError(_BAD_INDEX) from None

    def _save(self, items):
        if not items:
            self.clear()
            return
        try:
            self._index.parent.mkdir(parents=True, exist_ok=True)
            if not self._index.exists():
                _atomic_write(self._key, secrets.token_bytes(32))
            saved = {"items": items, "signature": _signature(self._key.read_bytes(), items)}
            _atomic_write(self._index, json.dumps(saved, ensure_ascii=False).encode())
        except OSError:
            raise ValueError("无法保存历史索引，请检查本机存储权限和可用空间。") from None

    def record(self, folder, report):
        folder = Path(folder).absolute()
        fingerprints, _, raw = _artifacts(folder)
        metadata = _metadata(report)
        try:
            if _metadata(json.loads(raw)) != metadata:
                raise ValueError
        except (ValueError, RecursionError):
            raise ValueError(_UNAVAILABLE) from None
        with _LOCK:
            items = self._load()
            item = {**metadata, "id": secrets.token_hex(16), "folder": str(folder), "files": fingerprints}
            self._save([item] + [old for old in items if old["folder"] != str(folder)])
            return _public(item)

    def entries(self):
        with _LOCK:
            items = self._load()
        items.sort(key=lambda item: dt.datetime.fromisoformat(item["generatedAt"]).timestamp(), reverse=True)
        return [_public(item, _available(Path(item["folder"]))) for item in items]

    @staticmethod
    def _find(items, identifier):
        for item in items:
            if item["id"] == identifier:
                return item
        raise ValueError("未找到这条历史报告。")

    def _verified(self, id):
        with _LOCK:
            item = self._find(self._load(), id)
        folder = Path(item["folder"])
        _, html, _ = _artifacts(folder, item["files"])
        return folder, html

    def resolve(self, id):
        return self._verified(id)[0]

    def read_html(self, id):
        return self._verified(id)[1]

    def forget(self, id):
        with _LOCK:
            items = self._load()
            items.remove(self._find(items, id))
            self._save(items)

    def clear(self):
        with _LOCK:
            try:
                self._index.unlink(missing_ok=True)
                self._key.unlink(missing_ok=True)
            except OSError:
                raise ValueError("无法清空历史索引，请检查本机存储权限。") from None

    def compare(self, id, other_id=None):
        ids = [id] if other_id is None else [id, other_id]
        with _LOCK:
            items = self._load()
            selected = [self._find(items, key) for key in ids]
        series = []
        for item in selected:
            _, _, raw = _artifacts(Path(item["folder"]), item["files"])
            series.append({**_public(item), "monthly": _monthly(json.loads(raw))})
        limitations = [
            "仅列出档案中有消息的自然月。首尾月可能不完整，缺失月份不补值，也不能证明没有联系。",
            "情感构成以当月有效文字为分母。未标记不等于中性，词句线索不能判断真实情绪或关系好坏。",
        ]
        if any(item["label"] == "群聊" for item in series):
            limitations.append("群聊只比较消息量，不计算成员情感构成。")
        if any(sum(row["messageCount"] for row in item["monthly"]) < item["messageCount"] for item in series):
            limitations.append("部分消息无法归入月份，月度合计小于报告总量。")
        if len(series) > 1:
            limitations.append("不同报告的成员、覆盖时间和样本可能不同或重叠。未核对身份，不合并计数。")
        return {"series": series, "limitations": limitations}
