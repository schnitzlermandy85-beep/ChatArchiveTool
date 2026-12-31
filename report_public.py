"""Project the internal analysis onto the public, offline report schema.

The writer and the HTML renderer share this boundary. In particular, adding a
field to a participant, result, or sentiment bucket cannot publish it by default.
"""
from __future__ import annotations

from psychology_frameworks import get_framework_profile
from psychology_references import get_references
from relationship_roles import selected_self_role


def _fields(names: str) -> dict:
    """A None leaf accepts a JSON scalar only, never a nested object."""
    return dict.fromkeys(names.split())


_COUNTS = _fields("positive negative mixed unmarked")
_BUCKET = {"total": None, "counts": _COUNTS}
_SENDERS = _fields("P1 P2")
_DELAYS = _fields("count medianSeconds p90Seconds")
_REPORT = {
    **_fields("schemaVersion relationship relationshipLabel mode generatedAt summary analysisRequirements"),
    "participants": [_fields("id name isSelf count")],
    "stats": {
        **_fields("messageCount textMessageCount activeDays"),
        "dateRange": _fields("start end"),
        "senderCounts": _SENDERS,
        "dailyCounts": [{**_fields("date count"), "bySender": _SENDERS}],
        "monthlyCounts": [_fields("month count")],
        "hourCounts": [None], "weekdayCounts": [None], "weekdayHourCounts": [[None]],
        "typeCounts": _fields("text audio image video sticker file other"),
        "sessions": {**_fields("count thresholdMinutes"), "initiations": _SENDERS},
        "responseDelays": {key: _DELAYS for key in _SENDERS},
    },
    "sentiment": {
        **_BUCKET, **_fields("method version"), "limitations": [None],
        "bySender": {key: _BUCKET for key in _SENDERS},
        "monthly": [{"month": None, **_BUCKET}],
        "ruleCounts": _fields("negation intensified softened contrast emoji uncertain"),
    },
    "quality": _fields("systemMessages unresolvedSenders invalidTimes emptyTextMessages duplicateIds "
                       "voiceTextMessages totalMessages historyCompleteness isGroup sourceFormat platform "
                       "identityFromNames identitySource timestampPrecision mediaProvided "
                       "rangeExcluded validAnalyzedMessages"),
    "coverage": _fields("mode totalMessages validMessageCount validTextMessageCount sentMessageCount "
                        "omittedTextMessages batchCount mediaOnlyMessageCount analyzedTextMessageCount "
                        "attemptedTextMessageCount attemptedBatchCount completedBatchCount synthesisCallCount "
                        "aiSucceeded status"),
    "findings": [{**_fields("title observation interpretation dimensionId theoryId supportLevel"),
                  "alternatives": [None]}],
    "portraits": [{**_fields("participantId description"), "strengths": [None], "communicationNeeds": [None]}],
    "suggestions": [None],
    "aiStatus": _fields("state model"),
}


def _project(value, schema):
    if isinstance(schema, dict):
        if not isinstance(value, dict):
            return {}
        return {key: _project(value[key], child) for key, child in schema.items() if key in value}
    if isinstance(schema, list):
        return [_project(item, schema[0]) for item in value] if isinstance(value, list) else []
    return value if isinstance(value, (int, float, str, bool)) else None


def public_report(data: dict) -> dict:
    result = _project(data, _REPORT)
    quality = result.get("quality", {})
    if quality.get("historyCompleteness") == "visible_messages_only":
        skipped = data["quality"].get("skippedRows")
        if type(skipped) is int and 0 <= skipped < 2**63:
            quality["skippedRows"] = skipped
        if quality.get("timestampPrecision") != "second":
            quality["timestampPrecision"] = "minute"
    # Direction labels from a saved or imported report may contain arbitrary
    # text. Only reconstruct them for a registered relationship/role pair.
    try:
        direction = selected_self_role(result.get("relationship"), data.get("selfRole", ""))
    except ValueError:
        direction = None
    if direction:
        result.update(direction.fields())
    if not result.get("coverage") and isinstance(data.get("preview"), dict):
        coverage = data["preview"].get("coverage")
        if isinstance(coverage, dict):
            result["coverage"] = _project(coverage, _REPORT["coverage"])
    if data.get("frameworkProfile"):
        # Links must only come from our curated registry.
        try:
            profile = get_framework_profile(result.get("relationship"), result.get("selfRole", ""))
        except ValueError:
            pass
        else:
            theories = [profile["primaryTheory"], *profile["auxiliaryTheories"]]
            profile["references"] = get_references(item["id"] for item in theories)
            result["frameworkProfile"] = profile
    return result
