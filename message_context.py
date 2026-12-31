"""Shared, deterministic scope boundaries for local Chinese wording cues.

These are reasons to withhold an attribution, never predictions of the
speaker's state. Callers decide whether a question is relevant to their task.
"""
from __future__ import annotations

import re
from typing import NamedTuple


class Clause(NamedTuple):
    text: str
    contrast: bool
    question: bool
    indirect: bool
    conditional: bool


# Exclude both delimiters in each pair. A run of unmatched opening marks
# must not cause repeated scans of the whole remainder of the message.
_QUOTE = re.compile(
    r'^[ \t]*>[^\n]*|“[^“”]*”|「[^「」]*」|『[^『』]*』|‘[^‘’]*’|"[^"]*"|《[^《》]*》'
    r"|(?<![A-Za-z])'[^'\n]*'(?![A-Za-z])",
    re.M,
)
_SENTENCE = re.compile(r"[^。.!！?？；;\r\n]+[。.!！?？；;\r\n]*")
_BOUNDARY = re.compile(r"[，,：:…]+|(?P<contrast>(?<!不)但是?|然而|可是|不过|却)|$")
_REPORT = re.compile(
    r"听说|听[他她你]说|据说|據說|转述|原话|原消息|引用|转发消息|"
    r"(?:[他她你您谁]们?|对方|同事|老师|经理|朋友|客户|主管|有人|同学|老板|家人)"
    r"(?:刚才|刚刚|刚|之前|昨天|跟我|和我|对我|曾经)?(?:说|說|表示|称|告诉我|提到|反馈|回复)|"
    r"说(?:他|她|我来|我负责|自己|让我|要我|由我)|(?:说|表示|转告我|告诉我)$"
)
_LEAD = re.compile(r"(?:说|說|表示|转述|原话|原消息|引用|转告我|告诉我|转发消息)$")
_CONDITION = re.compile(r"假如|如果|(?<![主重只])要是|万一")
_TAG_QUESTION = re.compile(r"[，,]\s*(?:好吗|好不好|行吗|行不行|是否可以|可以吗|行不|可以不|对吗|是不是|怎么样|如何)$")
_QUESTION = re.compile(
    r"(?:吗|嗎|么|嘛|呢)$|是不是|会不会|有没有|能不能|可不可以|是.{1,12}还是|"
    r"开不开心|喜不喜欢|高不高兴|满不满意|难不难过|生不生气|愿不愿意"
)
_IRONY = re.compile(
    r"呵呵|你可真|真有你的|才怪|个鬼|个屁|个锤子|我可?真谢谢|我谢谢你啊|"
    r"反讽|阴阳怪气|🙃|\[(?:狗头|doge)\]", re.I,
)
_PRAISE = re.compile(r"真好|太好了|真棒|好棒|太棒|真开心|开心死了|真是谢谢|谢谢你[啊哦]|好极了")
_SETBACK = re.compile(r"(?:又|居然|竟然|还得).{0,8}(?:加班|迟到|失约|放鸽子|搞砸|忘了|出错|错过|延期|背锅|失联)")
UNRESOLVED = (r"(?<![没无])问题(?:还|仍然?|依然|一直|暂时|并)?"
              r"(?:(?:没(?:有|能)?|未能?)(?:被|得到)?(?:解决|处理好|修好)|解决不了)|"
              r"(?:没能|未能)解决(?:这个|该)?问题")


def clauses(text, on_quote=None):
    """Yield unquoted clauses, preserving local speech and question scope."""
    def omit(match):
        if on_quote:
            on_quote(match[0])
        # A quoted passage must not join fragments on either side of it or
        # make an earlier reporting verb govern the next independent clause.
        return "\ufffc"

    text = _QUOTE.sub(omit, text)
    lead = False
    for sentence in _SENTENCE.finditer(text):
        body = sentence[0].rstrip("。.!！?？；;\r\n")
        ending = sentence[0][len(body):]
        ironic = bool(_IRONY.search(body) or (_PRAISE.search(body) and _SETBACK.search(body)))
        question_tag = _TAG_QUESTION.search(body)
        start = 0
        contrast = conditional = False
        for separator in _BOUNDARY.finditer(body):
            value = body[start:separator.start()].strip()
            start = separator.end()
            contrast = contrast or bool(separator["contrast"])
            if not value:
                continue
            listening = value in ("听你说", "我听你说", "我愿意听你说", "我想听你说") and not separator[0]
            indirect = lead or ironic or (not listening and bool(_REPORT.search(value)))
            # A reporting verb before a colon or comma scopes the following
            # clause. A later independent first-person clause remains usable.
            lead = bool(not listening and _LEAD.search(value) and (separator[0] or ending.startswith(("\r", "\n"))))
            question = bool(_QUESTION.search(value) or (question_tag and separator.start() == question_tag.start())
                            or (not separator[0] and re.search(r"[?？]", ending)))
            condition = bool(_CONDITION.search(value))
            yield Clause(value, contrast, question, indirect, conditional or condition)
            conditional = condition
            contrast = False
