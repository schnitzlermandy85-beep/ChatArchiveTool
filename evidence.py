"""Short-lived, local-only excerpts for the most recently published analysis.

Build directly from the already redacted, date-filtered messages. Do not keep
the source archive, the preparation object or the report alive, and do not
add excerpts to any data destined for the report writer.
"""
from __future__ import annotations

from copy import deepcopy
import datetime as dt
import re


_ZONE = dt.timezone(dt.timedelta(hours=8))
_SESSION_GAP = dt.timedelta(minutes=30)
_RADIUS = 2
_MAX_PER_GROUP = 4
_MAX_CHARS = 360
_ID = re.compile(r"m[1-9][0-9]{0,5}")
_UNSAFE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
_SPEAKERS = {"P1": "本人", "P2": "对方"}


def _scrubber(people):
    # The preparation step may have used custom aliases. Use only anonymous
    # labels in this view, including when an alias occurs inside a message.
    aliases = {p["name"]: _SPEAKERS[p["id"]] for p in people
               if p.get("id") in _SPEAKERS and p.get("name") not in ("我", "本人", "对方", "你", "")}
    names = sorted(aliases, key=len, reverse=True)
    pattern = re.compile("|".join(map(re.escape, names))) if names else None

    def scrub(text, limit):
        # Account for an alias spanning the cut. No work proportional to the
        # length of a very long attachment transcript is needed here.
        excerpt = _UNSAFE.sub("", text[:limit + 16])
        if pattern:
            excerpt = pattern.sub(lambda match: aliases[match[0]], excerpt)
        return excerpt[:limit], len(excerpt) > limit or len(text) > limit + 16

    return scrub


def _valid_record(record):
    return (record.get("participantId") in _SPEAKERS
            and isinstance(record.get("when"), dt.datetime)
            and isinstance(record.get("text"), str))


def _citations(item, records, owner=None):
    # prepare_analysis assigns m1..mN *after* sorting and date filtering,
    # including media-only rows. Validate the lookup instead of building
    # a second, archive-sized dictionary or falling back to private source IDs.
    ids = item.get("evidenceIds")
    if not isinstance(ids, list):
        return []
    positions = set()
    for mid in ids[:16]:
        if not isinstance(mid, str) or not _ID.fullmatch(mid):
            continue
        pos = int(mid[1:]) - 1
        if pos >= len(records):
            continue
        row = records[pos]
        if (row.get("id") == mid and _valid_record(row) and row["text"].strip()
                and (owner is None or row["participantId"] == owner)):
            positions.add(pos)
    return sorted(positions)


def _edge(records, pos, step):
    """Stop at a session boundary, even if the next calendar day is nearby."""
    for _ in range(_RADIUS):
        other = pos + step
        if not 0 <= other < len(records) or not _valid_record(records[other]):
            break
        gap = (records[other]["when"] - records[pos]["when"]) * step
        if not dt.timedelta() <= gap <= _SESSION_GAP:
            break
        pos = other
    return pos


def _build(prepared, report):
    preview = prepared["preview"]
    people = preview["participants"]
    quality = preview.get("quality", {})
    if (preview["redaction"].get("enabled") is not True or quality.get("isGroup")
            or len(people) != 2 or {p["id"] for p in people} != set(_SPEAKERS)):
        return None
    records = prepared["_records"]
    scrub = _scrubber(people)
    minute = quality.get("timestampPrecision") == "minute"
    groups, positions = [], set()
    for key, limit in (("findings", 6), ("portraits", 2)):
        for number, item in enumerate(report.get(key, [])[:limit], 1):
            if not isinstance(item, dict):
                continue
            if key == "portraits":
                owner = item.get("participantId")
                if owner not in _SPEAKERS:
                    continue
                title, section = _SPEAKERS[owner] + "的表达", "4." + owner[1]
            else:
                owner = None
                title, section = scrub(item.get("title") or "互动观察", 120)[0], f"3.{number}"
            cited = _citations(item, records, owner)
            if not cited:
                continue
            anchors = []
            for pos in cited[:_MAX_PER_GROUP]:
                start, end = _edge(records, pos, -1), _edge(records, pos, 1)
                positions.update(range(start, end + 1))
                anchors.append({"at": pos, "start": start, "end": end})
            groups.append({"kind": "portrait" if owner else "finding", "number": section, "title": title,
                           "anchors": anchors, "total": len(cited)})
    if not groups:
        return None

    # A row cited by several findings is stored only once. Convert archive
    # positions to offsets within this compact selection before exposing it.
    offsets, messages = {}, []
    for pos in sorted(positions):
        row = records[pos]
        offsets[pos] = len(messages)
        text, clipped = scrub(row["text"], _MAX_CHARS)
        when = row["when"].astimezone(_ZONE)
        messages.append({"speaker": _SPEAKERS[row["participantId"]],
                         "time": when.strftime("%Y-%m-%d %H:%M" if minute else "%Y-%m-%d %H:%M:%S"),
                         "text": text, "clipped": clipped, "mediaOnly": not bool(row["text"])})
    for group in groups:
        for anchor in group["anchors"]:
            for key in anchor:
                anchor[key] = offsets[anchor[key]]
    return {"groups": groups, "messages": messages, "minutePrecision": minute,
            "ai": report.get("mode") == "ai"}


class EvidenceIndex:
    """An optional in-memory view. Failure must never cancel report creation."""
    __slots__ = ("_selection",)

    def __init__(self, prepared, report):
        try:
            self._selection = _build(prepared, report)
        except Exception:
            # Fail closed. An arbitrary exception may contain private fields.
            self._selection = None

    @property
    def available(self):
        return self._selection is not None

    def read(self):
        return deepcopy(self._selection) if self.available else {}
