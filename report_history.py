"""Local report bookmarks. Never cache the conversation or the report body."""
from __future__ import annotations

import calendar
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
import unicodedata

from relationship_roles import RELATIONSHIPS, selected_self_role


_LOCK = threading.RLock()
_PUBLIC = ("id", "label", "generatedAt", "mode", "messageCount", "activeDays", "start", "end")
_CATEGORIES = ("positive", "negative", "mixed", "unmarked")
_SCOPES = ("selected_messages_only", "screenshots_only", "visible_messages_only",
           "partial", "unverified", "unknown", "complete")
_UNAVAILABLE = "报告文件已移走、损坏或发生变化，请重新生成报告。"
_BAD_INDEX = "历史索引无法验证，请清空索引后重试。报告文件不会被删除。"
_BAD_MONTH = "月度统计不完整或不一致，无法可靠对比。"


def _count(value):
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError
    return value


def _alias(value):
    # Names are local annotations, never replacements for participant names.
    # Allow joined emoji while excluding control characters and bidi overrides.
    if not isinstance(value, str) or any(
            not ch.isprintable() and ch not in "\u200c\u200d" for ch in value):
        raise ValueError("别名只能包含单行可见文字。")
    value = unicodedata.normalize("NFC", value.strip())
    if len(value) > 40 or (value and not value.strip("\u200c\u200d ")):
        raise ValueError("别名请使用 1 至 40 个可见字符。")
    return value


def _overlap(first, second):
    """Intersect inclusive sample date ranges, not messages or active days."""
    reports = (first, second)
    result = {"status": "unknown", "start": None, "end": None, "days": None}
    if any(not s["start"] or not s["end"] or s["start"] > s["end"] for s in reports):
        return result
    start = max(s["start"] for s in reports)
    end = min(s["end"] for s in reports)
    if start > end:
        return {**result, "status": "disjoint", "days": 0}
    days = (dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days + 1
    return {"status": "overlap", "start": start, "end": end, "days": days}


def _origin(report):
    # Keep metadata from older reports useful without reflecting arbitrary
    # source labels, filenames, participant names or embedded comments.
    quality = report.get("quality") or {}
    if not isinstance(quality, dict):
        quality = {}
    scope = quality.get("historyCompleteness") or quality.get("scope")
    platform = quality.get("platform")
    return {"historyCompleteness": scope if scope in _SCOPES else "unknown",
            "platform": platform if platform in ("QQ", "WeChat") else "unknown"}


def _daily_totals(stats):
    """Old pair reports carry daily counts. Use only complete, unique days."""
    totals = {}
    seen = set()
    for row in stats.get("dailyCounts") or []:
        day = row["date"]
        if day in seen or dt.date.fromisoformat(day).isoformat() != day:
            raise ValueError
        seen.add(day)
        amount = _count(row["count"])
        messages, days = totals.get(day[:7], (0, 0))
        totals[day[:7]] = (messages + amount, days + int(amount > 0))
    return totals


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
        daily = _daily_totals(stats)
        sentiment = by_month(report.get("sentiment", {}).get("monthly", []))
        rows = []
        for month in sorted(volume):
            amount = _count(volume[month]["count"])
            messages, active = daily.get(month, (None, None))
            if messages != amount:
                active = None
            if volume[month].get("activeDays") is not None:
                declared = _count(volume[month]["activeDays"])
                last_day = calendar.monthrange(int(month[:4]), int(month[5:]))[1]
                if (declared > min(last_day, amount) or bool(declared) != bool(amount)
                        or (active is not None and active != declared)):
                    raise ValueError
                active = declared
            total = counts = None
            if month in sentiment:
                source = sentiment[month]
                total = _count(source["total"])
                counts = {key: _count(source["counts"][key]) for key in _CATEGORIES}
                if sum(counts.values()) != total or total > amount:
                    raise ValueError
            if amount:
                rows.append({"month": month, "messageCount": amount, "activeDays": active,
                             "textCount": total, "counts": counts})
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
    result = {**{key: item[key] for key in _PUBLIC}, "available": available}
    if item.get("platform") in ("QQ", "WeChat"):
        result["platform"] = item["platform"]
    if item.get("alias"):
        result["alias"] = item["alias"]
    return result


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
            published = json.loads(raw)
            if _metadata(published) != metadata:
                raise ValueError
        except (ValueError, RecursionError):
            raise ValueError(_UNAVAILABLE) from None
        # Index only a known platform from the file we verified. Older bookmarks
        # stay valid and never require opening every report just to search.
        platform = _origin(published)["platform"]
        if platform != "unknown":
            metadata["platform"] = platform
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

    def rename(self, id, alias):
        """Update only the signed local bookmark. Empty text clears its alias."""
        value = _alias(alias)
        with _LOCK:
            items = self._load()
            item = self._find(items, id)
            if value:
                item["alias"] = value
            else:
                item.pop("alias", None)
            self._save(items)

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
            report = json.loads(raw)
            series.append({**_public(item), **_origin(report), "monthly": _monthly(report)})
        limitations = [
            "仅列出档案中有消息的自然月。首尾月可能不完整，缺失月份不补值，也不能证明没有联系。",
            "活跃天数按当月至少有一条消息的日期计数。来源完整性沿用原档案标记。",
        ]
        if any(item["label"] != "群聊" for item in series):
            limitations.append("情感构成以当月有效文字为分母。未标记不等于中性，词句线索不能判断真实情绪或关系好坏。")
        if any(item["label"] == "群聊" for item in series):
            limitations.append("群聊只比较消息量与活跃天数，不计算成员情感构成。")
        if any(sum(row["messageCount"] for row in item["monthly"]) < item["messageCount"] for item in series):
            limitations.append("部分消息无法归入月份，月度合计小于报告总量。")
        result = {"series": series, "limitations": limitations}
        if len(series) > 1:
            result["overlap"] = _overlap(*series)
            limitations.append("日期重叠仅指两份样本首尾日期的交集。未核对成员身份或重复消息，不合并计数。")
        return result
