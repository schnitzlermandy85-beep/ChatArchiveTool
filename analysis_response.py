"""Validate structured analysis before it can enter a merge or a report."""
from __future__ import annotations

import json
import re

from analysis_input import limited_history
from analysis_prompts import output_limits


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("AI_INVALID_JSON")
    return obj


def _reject_constant(_value):
    raise ValueError("AI_INVALID_JSON")


def parse_completion(raw):
    """Never accept ambiguous fields, non-JSON constants or explicitly truncated replies."""
    def decode(value):
        return json.loads(value, object_pairs_hook=_unique_object, parse_constant=_reject_constant)

    try:
        choice = decode(raw.decode("utf-8"))["choices"][0]
        if not isinstance(choice, dict) or choice.get("finish_reason") in ("length", "content_filter", "tool_calls"):
            raise ValueError()
        content = choice["message"]["content"]
        if not isinstance(content, str):
            raise TypeError()
        return decode(content)
    except (UnicodeError, ValueError, TypeError, KeyError, IndexError, RecursionError):
        raise ValueError("AI_INVALID_JSON") from None


_PROHIBITED = re.compile(
    r"(?:属于|就是|患有|具有|表现出|展现出|典型的|判断为|诊断为|(?:对方|你|他|她|P[12])(?:是|为))"
    r"[^，。；！？\n]{0,8}(?:NPD|自恋型人格|回避型人格|(?:焦虑|回避|安全|恐惧|混乱)型依恋|抑郁症|精神疾病)"
    r"|(?P<score>(?:(?:关系|匹配|亲密|忠诚|爱意|情感|感情)(?:度|分数|评分|指数|强度)|依恋(?:强度|焦虑|回避)|信任程度|爱情|爱意|自我分化)"
    r"[度值分数评分指数为是约达到了：:\s]{0,8}\d)", re.I)
_NEGATED_JUDGEMENT = re.compile(
    r"(?:(?:不能|无法|不足以|不应|不宜|不要)(?:据此|仅凭聊天|由此)?"
    r"(?:判断|断定|认定|诊断|确定|认为|证明|说)?|不代表|不等于|并非)[^，。；！？\n]{0,10}$")
_INVALID_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")


def _unsupported_psychology(value):
    # A guard for common output violations, not a semantic validity test.
    # Keep explicit uncertainty statements; a contrasting clause is checked
    # independently so a preceding disclaimer cannot excuse a later label.
    for clause in re.split(r"[\n。；！？;!?]|但是|然而|不过|但|却", value):
        for match in _PROHIBITED.finditer(clause):
            negation = _NEGATED_JUDGEMENT.search(clause[:match.start()])
            if (match.lastgroup == "score" or not negation
                    or re.search(r"排除|否认", negation.group())):
                return True
    return False


_WHOLE_HISTORY = re.compile(r"(?:完整|全部|所有)的?(?:聊天|对话|交流|沟通)?历史|(?:完整|全部|所有)的?(?:聊天|对话)记录")
_PRECISE_CLOCK = re.compile(r"(?<!\d)\d{1,2}[:：]\d\d[:：]\d\d(?!\d)|\d{1,2}[时点]\d{1,2}分\d{1,2}秒")
_SECONDS = r"(?:\d{1,6}(?:\.\d+)?|[零一二两三四五六七八九十百半几]{1,6})毫?秒钟?"
_REPLY = r"(?:回[复应]|回消息|回了|答复|回答|作答)"
_UNSUPPORTED_SEQUENCE = re.compile(
    r"(?:发起|开启)(?:了|过)?(?:这段|这次|本次|本段|新的|[\d一二两三四五六七八九十多]+次)?(?:聊天|对话|会话|交谈|联系)"
    r"|(?:对话|聊天|会话|实际|真正)的?发起[人者方]|(?:经常|总是|往往|通常)主动联系"
    r"|(?:更|较|最)(?:加|为)?主动(?=$|[的些了]|联系|沟通)|主动性(?:更|较|最)?[高强]"
    r"|(?:换人|相邻|发送者切换)(?:发言|消息|的消息|本身)?(?:就|足以)?(?:是|即|说明|证明|代表|意味着|等于)"
    rf"(?:是|为|了|一次|明确的?|对方|本人|P[12]|作出){{0,4}}{_REPLY}"
    rf"|秒回|(?:即时|立即|马上|立刻|迅速)(?:就)?{_REPLY}"
    rf"|(?:{_REPLY}|间隔|时差|相隔|相距)[的共仅只用了耗时长速度平均中位数值延迟间隔大约为是不到在需达:：]{{0,12}}{_SECONDS}"
    rf"|{_SECONDS}(?:之?[内后]|左右)?(?:对方|本人|P[12])?(?:就|便|才|给出|作出|相继)?{_REPLY}"
)
_DIRECT_REPLY = re.compile(
    rf"(?:P[12]|本人|对方|另一方|明确|直接|作出|给出)了?{_REPLY}"
    rf"|{_REPLY}了?(?:P[12]|本人|对方|另一方|问题|提问)"
)
_SCOPE_CAUTION = re.compile(
    r"(?:无法|不能|难以|不宜|不足以|不代表|不意味|不等于|不可|并非|不是|未覆盖|未提供|未必|是否"
    r"|不应|不必|无需|不用|不要求|避免|不要|缺少|缺乏|没有证据|并没有|下次|希望|期待).{0,14}$")


def _asserts(pattern, value):
    """Guard common positive claims, allowing explicit uncertainty in the same clause."""
    for clause in re.split(r"[\n，,。；！？;!?]|但是|然而|不过|但|却", re.sub(r"[ \t]+", "", value)):
        for match in pattern.finditer(clause):
            if (_SCOPE_CAUTION.search(clause[:match.start()])
                    or re.match(r"(?:仍|尚)?(?:未知|不明|无法判断|无法确认|不得而知)", clause[match.end():])):
                continue
            return True
    return False


def _passages(text, size=24):
    for i in range(len(text) - size + 1):
        yield text[i:i + size]


def _interpretation(finding, evidence, framework, sources):
    """Only inherit theory-specific evidence. A merge may lower confidence."""
    keys = ("dimensionId", "theoryId", "supportLevel")
    if not any(key in finding for key in keys):
        if not finding.get("alternatives"):
            raise ValueError("AI_INVALID_SCHEMA")
        return {}
    dimensions = {item["id"] for item in framework.get("dimensionDefinitions", [])}
    theories = {item["id"] for item in framework.get("auxiliaryTheories", [])}
    if framework.get("primaryTheory"):
        theories.add(framework["primaryTheory"]["id"])
    if (not all(isinstance(finding.get(key), str) for key in keys)
            or finding["dimensionId"] not in dimensions
            or finding["theoryId"] not in theories
            or finding["supportLevel"] not in ("tentative", "contextual")
            or not finding.get("alternatives")
            or (finding["supportLevel"] == "contextual" and len(evidence) < 2)):
        raise ValueError("AI_INVALID_PSYCHOLOGY")
    metadata = {key: finding[key] for key in keys}
    if sources is not None:
        related = [item for report in sources for item in report["findings"]
                   if item.get("dimensionId") == finding["dimensionId"]
                   and item.get("theoryId") == finding["theoryId"]]
        inherited = {mid for item in related for mid in item["evidenceIds"]}
        if not set(evidence).issubset(inherited):
            raise ValueError("AI_INVALID_PSYCHOLOGY")
        contextual = {mid for item in related if item["supportLevel"] == "contextual"
                      for mid in item["evidenceIds"]}
        if len(contextual.intersection(evidence)) < 2:
            metadata["supportLevel"] = "tentative"
    return metadata


def validate_ai(result, prepared, allowed_ids=None, expected_people=None, partial=False, source_results=None):
    """Whitelist and validate output. IDs being valid does not prove interpretation."""
    if not isinstance(result, dict):
        raise ValueError("AI_INVALID_SCHEMA")
    limits = output_limits(partial)
    sample = prepared.get("_messagesById") or {message["id"]: message for message in prepared["preview"]["sample"]}
    allowed_ids = set(sample) if allowed_ids is None else set(allowed_ids)
    people = {person["id"] for person in prepared["preview"]["participants"]} if expected_people is None else set(expected_people)
    redact = prepared["_redact"]
    quality = prepared["preview"].get("quality", {})
    limited = limited_history(quality)
    minute = quality.get("timestampPrecision") == "minute"
    # Index only the bounded response, never all the source messages referred
    # to in a merge. This literal match cannot catch paraphrases or short quotes.
    passages = set()

    def string(value, cap=1500):
        if not isinstance(value, str) or not value.strip() or len(value) > cap or _INVALID_TEXT.search(value):
            raise ValueError("AI_INVALID_SCHEMA")
        if _unsupported_psychology(value):
            raise ValueError("AI_UNSUPPORTED_DIAGNOSIS")
        if ((limited and _asserts(_WHOLE_HISTORY, value))
                or (minute and _asserts(_PRECISE_CLOCK, value))
                or ((limited or minute) and _asserts(_UNSUPPORTED_SEQUENCE, value))):
            raise ValueError("AI_UNSUPPORTED_SCOPE")
        passages.update(_passages(value))
        return redact(value.strip(), False)

    def strings(value):
        if not isinstance(value, list) or len(value) > limits.items:
            raise ValueError("AI_INVALID_SCHEMA")
        return [string(item, 400 if partial else 800) for item in value]

    def citations(value, participant_id=None):
        if (not isinstance(value, list) or not value or len(value) > 16
                or any(not isinstance(mid, str) or mid not in allowed_ids or mid not in sample for mid in value)):
            raise ValueError("AI_INVALID_EVIDENCE")
        if participant_id:
            if any(sample[mid]["participantId"] != participant_id for mid in value):
                raise ValueError("AI_INVALID_EVIDENCE")
            if source_results is not None:
                own = {mid for report in source_results for portrait in report["portraits"]
                       if portrait["participantId"] == participant_id for mid in portrait["evidenceIds"]}
                if not set(value).issubset(own):
                    raise ValueError("AI_INVALID_EVIDENCE")
        return list(dict.fromkeys(value))

    findings = result.get("findings")
    portraits = result.get("portraits")
    if (not isinstance(findings, list) or len(findings) > limits.items
            or not isinstance(portraits, list) or len(portraits) != len(people)):
        raise ValueError("AI_INVALID_SCHEMA")
    validated_findings = []
    framework = prepared.get("_frameworkProfile") or prepared["preview"].get("frameworkProfile") or {}
    max_text = 600 if partial else 1500
    for finding in findings:
        if not isinstance(finding, dict):
            raise ValueError("AI_INVALID_SCHEMA")
        evidence = citations(finding.get("evidenceIds"))
        validated_findings.append({
            "title": string(finding.get("title"), 120),
            "observation": string(finding.get("observation"), max_text),
            "interpretation": string(finding.get("interpretation"), max_text),
            "alternatives": strings(finding.get("alternatives")),
            "evidenceIds": evidence,
            **_interpretation(finding, evidence, framework, source_results),
        })
        if ((limited or minute) and len({sample[mid]["participantId"] for mid in evidence}) < 2
                and any(_asserts(_DIRECT_REPLY, finding[field]) for field in ("observation", "interpretation"))):
            raise ValueError("AI_INVALID_EVIDENCE")
    validated_portraits, seen = [], set()
    for portrait in portraits:
        if not isinstance(portrait, dict):
            raise ValueError("AI_INVALID_SCHEMA")
        person = portrait.get("participantId")
        if not isinstance(person, str) or person not in people or person in seen:
            raise ValueError("AI_INVALID_SCHEMA")
        seen.add(person)
        validated_portraits.append({
            "participantId": person,
            "description": string(portrait.get("description"), max_text),
            "strengths": strings(portrait.get("strengths")),
            "communicationNeeds": strings(portrait.get("communicationNeeds")),
            "evidenceIds": citations(portrait.get("evidenceIds"), person),
        })
    validated = {"summary": string(result.get("summary"), limits.summary), "findings": validated_findings,
                 "portraits": validated_portraits, "suggestions": strings(result.get("suggestions"))}
    if source_results is not None:
        inherited_ids = {mid for report in source_results for mid in cited_ids(report)}
        if not cited_ids(validated).issubset(inherited_ids):
            raise ValueError("AI_INVALID_EVIDENCE")
    if limits.json_chars and len(json.dumps(validated, ensure_ascii=False, separators=(",", ":"))) > limits.json_chars:
        raise ValueError("AI_SUMMARY_TOO_LARGE")
    if passages and any(piece in passages for mid in allowed_ids if mid in sample
                        for piece in _passages(sample[mid]["text"])):
        raise ValueError("AI_VERBATIM_OUTPUT")
    return validated


def cited_ids(result):
    return {mid for section in ("findings", "portraits") for item in result[section] for mid in item["evidenceIds"]}
