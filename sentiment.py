"""Local, descriptive Chinese sentiment cues for redacted, time-sorted messages.

Only message counts and bounded public evidence IDs leave this module. A cue
is a property of the wording, never a label for either person or a score.
"""
import re

from message_context import UNRESOLVED, clauses


_LABELS = ("positive", "negative", "mixed", "unmarked")
_RULES = ("negation", "intensified", "softened", "contrast", "emoji", "uncertain")

# Original, small phrase lists. Ignore ambiguous standalone 好, 行, 爱 and 笑.
_POSITIVE = """
开心 高兴 快乐 愉快 幸福 喜悦 欣喜 兴奋 激动 惊喜 满足 满意 期待 喜欢 喜爱
感激 感谢 谢谢 谢啦 感动 感恩 暖心 温暖 安心 放心 踏实 轻松 舒心 舒服
真棒 好棒 太棒 很棒 棒极了 棒棒哒 太好了 真好 好耶 超赞 心情很好
好笑 哈哈 爱你 爱你们 抱抱 美好 美满 幸好 庆幸 欣慰 欣赏 太赞了
開心 高興 快樂 喜歡 滿意 感謝 謝謝 感動 溫暖 輕鬆
""".split()
_NEGATIVE = """
难过 难受 伤心 失落 失望 低落 难熬 痛苦 心碎 心酸 委屈 沮丧 郁闷 气愤
愤怒 生气 火大 恼火 烦躁 心烦 烦恼 讨厌 嫌弃 难堪 无奈 无助 孤独 孤单
焦虑 紧张 担心 着急 害怕 恐惧 担忧 不安 慌张 崩溃 糟糕 太糟 后悔 遗憾 心累
疲惫 疲倦 难以接受 放心不下 伤透了 伤感 想哭 憋屈 绝望 痛心 烦死 累死
心情不好 心情很差 心情差 心情好差 压力好大 压力很大 糟心 糟透 真糟 受够了 不爽
難過 難受 傷心 生氣 煩惱 討厭 焦慮 擔心 緊張 遺憾
""".split()
_EMOJI_POS = "😊 😄 😁 😃 🥰 😍 😘 🤗 🤩 🥳 ❤️ ❤ 💕 💖 🫶 👍 [爱心] [拥抱] [愉快] [鼓掌] [玫瑰] [爱你]".split()
_EMOJI_NEG = "😢 😭 😞 😔 😣 😖 😡 😠 🤬 😥 😩 😫 💔 [难过] [流泪] [大哭] [心碎] [抓狂] [发怒] [委屈]".split()
_EMOJI = frozenset(_EMOJI_POS + _EMOJI_NEG)
_POS = frozenset(_POSITIVE + _EMOJI_POS)
_WORDS = _POS.union(_NEGATIVE, _EMOJI_NEG)
# Match longer phrases first (放心不下 before 放心). Single-character 烦 and 累
# require additional context to avoid e.g. 麻烦你, 不厌其烦, 累计.
_CUE = re.compile(UNRESOLVED + "|" + "|".join(map(re.escape, sorted(_WORDS, key=lambda s: (-len(s), s))))
                  + r"|(?:(?<![麻耐其])烦|累)(?=$|[了死坏透啊呀得]|[^\w]|但|却|可是|不过)")
_UNCERTAIN = re.compile(r"不一定|不见得|说不准|不确定|没说|不是说|并非说|不能说|是否")
_COMFORT = re.compile(
    r"(?:(?:不要|(?<!特)别|不用|无需|不必|没必要|不需要)(?:再|总是|一直|那么|这么)?"
    r"(?:让(?:我|你|自己)|[为替].{1,6})?|不想让?你|不要让你|不希望你|"
    r"(?:知道|理解|明白|懂得|能懂|担心|希望|祝|愿)你(?:的|也|会|能|可以|别|不要|不再|早点)?|"
    r"(?:他|她|对方|你)(?:可能|应该|一定|也|会|看起来|好像))$"
)
_OTHER_STATE = re.compile(r"(?<![替为让使令])(?:他|她|你|您|对方)(?:现在|今天|刚才|其实|已经|还|的)?$")
_STATES = frozenset(
    "开心 高兴 难过 伤心 生气 委屈 紧张 害怕 焦虑 难受 失望 担心 疲惫 着急 累 烦 "
    "失落 痛苦 低落 难熬 感动 激动 满意 疲倦 愤怒 心碎 轻松 沮丧 孤独".split()
)
_SUPERLATIVE = re.compile(r"(?:从来?|以前|之前)(?:都)?(?:没有?|未)(?:[这那]么|如此)$")
_NEGATE = re.compile(
    r"(?:(?:没有?|沒有?|并非|不是|不再|不会|不能|不够|不算|不|未)(?:觉得|感到|感覺|感觉)?|"
    r"谈不上|说不上|称不上|算不上|不至于)$"
)
_STRONG = re.compile(r"(?:特别|非常|十分|格外|超级|真的|一点也|一点都|好|太|很|超|真|挺)$")
_MILD = re.compile(r"(?:有一点|有点儿?|有些|稍微|稍稍|一点点|一点|不太|不怎么|没有?[那这]么)$")


def _polarity(prefix, cue, suffix, rules):
    """Match adjacent modifiers within a short window, never across clauses."""
    positive = cue in _POS
    if cue in _EMOJI:
        rules.add("emoji")
    negations = int(suffix.startswith(("不起来", "不起來", "不了")))
    if negations:
        rules.add("negation")
    for _ in range(4):
        if _SUPERLATIVE.search(prefix):
            rules.add("intensified")
            break
        if _COMFORT.search(prefix):
            rules.add("uncertain")
            return None
        mild = _MILD.search(prefix)
        strong = _STRONG.search(prefix)
        negative = _NEGATE.search(prefix)
        modifier = mild or strong or negative
        if not modifier:
            break
        if mild:
            rules.add("softened")
            if mild[0].startswith(("不", "没")):
                negations += 1
                rules.add("negation")
        elif strong:
            rules.add("intensified")
        else:
            negations += 1
            rules.add("negation")
        prefix = prefix[:modifier.start()].rstrip()
    # Denial of distress doesn't establish joy. Also abstain on a double
    # negative, where an automatic inversion could overstate commitment.
    if negations > 1 or (negations and not positive) or (cue in _STATES and _OTHER_STATE.search(prefix)):
        rules.add("uncertain")
        return None
    return "positive" if positive and not negations else "negative"


def _classify(text):
    if not _CUE.search(text):
        return "unmarked", ()
    rules, labels = set(), set()

    def omit_quote(quoted):
        if _CUE.search(quoted):
            rules.add("uncertain")

    for part in clauses(text, omit_quote):
        clause = part.text
        if part.contrast:
            rules.add("contrast")
        ambiguous = part.question or part.indirect or part.conditional or _UNCERTAIN.search(clause)
        for match in _CUE.finditer(clause):
            if ambiguous:
                rules.add("uncertain")
                break
            prefix = clause[max(0, match.start() - 12):match.start()].rstrip()
            polarity = _polarity(prefix, match[0], clause[match.end():match.end() + 3], rules)
            if polarity:
                labels.add(polarity)
    return ("mixed" if len(labels) == 2 else next(iter(labels), "unmarked")), rules


def _bucket():
    return {"total": 0, "counts": dict.fromkeys(_LABELS, 0)}


def _calendar(months):
    """Preserve gaps so two distant months don't appear consecutive."""
    if not months:
        return []
    result = []
    for index in range(min(months), max(months) + 1):
        year, month = divmod(index, 12)
        result.append({"month": f"{year:04d}-{month + 1:02d}", **(months.get(index) or _bucket())})
    return result


def analyze_sentiment(sample, people, *, check_cancel=None):
    """Aggregate public messages from prepare_analysis, already in local time.

    One pass over the input. Memory beyond the current message is bounded
    by the number of calendar months and participants, not the archive size.
    """
    overall = _bucket()
    by_sender = {person["id"]: _bucket() for person in people}
    months = {}
    rules = dict.fromkeys(_RULES, 0)
    # First occurrence per sender plus the most recent example of each kind.
    examples = {label: {} for label in _LABELS[:3]}
    last = {}
    for index, message in enumerate(sample):
        if check_cancel and index % 200 == 0:
            check_cancel()
        text = message["text"]
        if not text or not text.strip():
            continue
        sender, timestamp = message["participantId"], message["time"]
        month = int(timestamp[:4]) * 12 + int(timestamp[5:7]) - 1
        if month not in months:
            months[month] = _bucket()
        label, features = _classify(text)
        for group in (overall, by_sender[sender], months[month]):
            group["total"] += 1
            group["counts"][label] += 1
        for feature in features:
            rules[feature] += 1
        if label in examples:
            examples[label].setdefault(sender, message["id"])
            last[label] = message["id"]

    evidence = {}
    for label, first in examples.items():
        ids = list(first.values())
        if label in last and last[label] not in ids:
            ids.append(last[label])
        evidence[label] = ids[:3]
    return {
        **overall, "bySender": by_sender, "monthly": _calendar(months),
        "evidenceIds": evidence, "ruleCounts": rules, "version": "zh-rules-2",
        "method": "对脱敏文字分句，识别中文词组、表情和相邻否定。疑问、转述、安慰或反讽语境中的可疑线索暂不定向。"
                  "正负线索并存计为混合。负向线索也可能描述事情进展，不能据此判断人的情绪。",
        "limitations": [
            "未标记包括没有命中和语境不确定的消息，不能视作情绪中性。",
            "疑问、引用及部分否定表达会被保留为不确定线索。反讽、方言、表情歧义和转写错误仍可能造成误判。",
            "计数描述文字线索，无法确定当事人的真实感受、表达对象或关系质量。",
        ],
    }
