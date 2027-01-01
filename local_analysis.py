"""Descriptive statistics and relationship-specific observations without a provider."""
from __future__ import annotations

from collections import Counter, defaultdict
import datetime as dt
import math
import re
import statistics
from typing import NamedTuple

from analysis_input import limited_history
from message_context import UNRESOLVED, clauses
from relationship_roles import selected_self_role


# A role selects what to look for. It never assigns either speaker a rank,
# an occupation or a family position. Each rule describes words, not events.
class _Cue(NamedTuple):
    label: str
    pattern: re.Pattern
    question: str
    alternative: str
    action: str


def _cue(label, pattern, question, alternative, action):
    return _Cue(label, re.compile(pattern, re.IGNORECASE), question, alternative, action)


_SOOTHE = (r"(?:不要|(?<!特)别|不用|不必|无需|没必要)(?:再|太|那么|这么|一直)?"
           r"(?:[为替].{1,6})?(?:担心|难过|伤心|着急|害怕|紧张|焦虑)")
_CARE = _cue("关怀词句", _SOOTHE + r"|注意安全|早点休息|辛苦了|还好吗|照顾好|记得吃饭|好好吃饭|多喝水",
             "当时更需要提醒还是倾听？", "问候也可能是日常习惯。", "询问对方希望得到哪种关心。")
_NEEDS = _cue("需求与请求词句", r"我需要|我希望|希望你|能不能|可以帮|想让你|请你",
              "请求具体到什么程度？", "询问可能只是试探可行性。", "说明想请对方做什么，并留出婉拒的空间。")
_PLANS = _cue("共同活动与安排词句", r"一起|周末|明天|下周|见面|到时候|安排",
              "计划是否已经确认？", "提到日期也可能只是在对照日程。", "确认共同活动的时间和备选安排。")
_THANKS = _cue("感谢与回应词句", r"谢谢|我理解|理解你|听你说|我在呢|陪你|没关系",
               "回应是否符合当时的需要？", "简短致谢也可能是出于礼貌。", "询问当时的回应是否有帮助。")
_BOUNDARIES = _cue("边界与暂缓词句", r"不方便|不想|暂时不|需要空间|先别|不要|别再|晚点回复",
                   "暂缓的是哪件事？", "表达可能只针对当时的日程。", "确认哪些事情需要先暂停。")
_REPAIR = _cue("道歉与澄清词句", r"抱歉|对不起|我说重了|误会|重新说|冷静一下",
               "之后是否澄清了原意？", "致歉也可能只是礼貌用语。", "回顾双方希望怎样澄清误会。")

# A refusal or discomfort alone may concern a purchase, the weather or a
# shift. Look for the object of the wording in the same unquoted clause.
_CONSENT_END = r"[了吧啊呢吗呀]?(?=$|[\s，,。.!！?？；;…])"
_CONSENT_TOUCH = (
    r"(?:牵(?:[你我]的?)?手|拥抱|亲吻|接吻|(?:有(?:任何)?)?(?:肢体|身体|亲密)接触|"
    r"(?:被你?(?:触?碰|摸|抱|亲)|(?:触?碰|摸|抱抱?|亲)(?:一下)?[你我](?:的?(?:手|脸|腰|肩膀))?)"
    rf"(?:一下)?(?=让我|{_CONSENT_END}))"
)
_CONSENT_DISTANCE = r"(?:靠(?:我|得)?(?:太|这么|那么)近|靠近我(?!的))"
_CONSENT = _cue(
    "意愿与拒绝",
    r"(?:[你我]愿(?:不愿)?意|不太?愿意|不想|不方便|没准备好|不接受|拒绝了?|别|不要)"
    r"(?:再|继续|接受|参加)?(?:(?:和|跟|让)[你我])?(?:单独|这次)?"
    rf"(?:见面(?!试)|见个面|见一面|(?:见|联系)[你我]{_CONSENT_END}|约会(?!议)|约[你我]|赴约|交往|这段关系|"
    rf"(?:[你我]的)?(?:这次|这个)?(?:约会邀请|邀请|邀约)|(?:一起|出来)(?:吃饭|看电影|喝咖啡)|{_CONSENT_TOUCH})"
    rf"|(?:可以|能不能|不想你|不喜欢你){_CONSENT_TOUCH}"
    rf"|(?:你(?:这样|的行为)?|这段关系|{_CONSENT_TOUCH}|{_CONSENT_DISTANCE})让我不舒服"
    r"|尊重[你我]的(?:边界|界限|意愿)|(?:和|跟)我保持距离|先征得我的同意"
    rf"|(?:别|不要)再?{_CONSENT_DISTANCE}"
    r"|(?:不想继续(?:联系|接触)|(?:我们俩?|我和你|你和我|这段关系)(?:在一起)?(?:还是|也)?不太?合适|"
    rf"(?:^|[\s，,。！？；：])(?:我还?没准备好|(?:我会?)?尊重你的选择|我不勉强你)){_CONSENT_END}",
    "原话是否明确提到邀约、接触或相处边界？", "对一件事的回应不能代替对其他事的选择。",
    "遇到拒绝或犹豫时先停下，尊重对方当下的选择和之后改变想法的权利。",
)

# A handoff topic can include a question or a refusal. Only concrete task
# verbs with a clear subject qualify for the narrower, separately cited counts.
_TASK_VERB = r"(?:核对|复核|确认|汇总|整理|跟进|对接|处理|审核|提交|推进|协调|检查|交接|修改|交付|接手)"
_SELF_TASK = re.compile(
    r"(?:这件事|这项任务|这块|这部分|这个项目)(?:由)?我负责|"
    r"(?:由我(?:来|负责)?|我(?:今天|明天|今晚|稍后|马上|先)?(?:会负责|来负责|来|负责|会|愿意))" + _TASK_VERB
)
_DISPATCH = re.compile(
    r"(?:(?:让|请|叫|安排|要求|(?<!需)要|派|交给|指派|分配|分派|分给)(?:给|由)?[我你您]|"
    r"请(?:你|您)?帮我|我被(?:安排|分配|分派|要求|指派|派)|[你您](?=来|负责))"
    r"(?:来|去|负责)?" + _TASK_VERB
)
_NONCOMMITTAL = re.compile(
    r"要不|是否|可能|也许|应该|原本|原先|之前|曾经|建议|希望|考虑|需要我|不|没(?!问题)|未必|谁|为何|为什么|怎么"
)
_HANDOFF = _cue("任务分工与交接",
                r"交接|接手|任务分配|分工|谁来跟进|负责人|[你我谁]负责|对接人|" + _SELF_TASK.pattern + "|" + _DISPATCH.pattern,
                "谁提出了分工，谁明确回应了接手范围？", "分派或请求本身不能证明接收方已经同意。",
                "把下一次交接的负责人、所需资料和接手时间写在同一条消息里。")
_SOOTHING = re.compile(_SOOTHE)


def _task_form(part):
    if part.indirect or part.conditional or part.question or _NONCOMMITTAL.search(part.text):
        return None
    # “安排我来核对” contains “我来核对”. Check the outer request first.
    if _DISPATCH.search(part.text):
        return "assigned"
    if _SELF_TASK.search(part.text):
        return "offer"
    return None


_CUE_FOCUS = {
    "friend": (_PLANS, _THANKS, _NEEDS),
    "family": (_CARE, _NEEDS, _BOUNDARIES),
    "partner": (_NEEDS, _REPAIR, _CARE),
    "best_friend": (_THANKS, _CARE, _BOUNDARIES),
    "colleague": (
        _HANDOFF,
        _cue("进度与交付节点", r"项目进度|同步进度|排期|里程碑|工期|截止时间|延期|上线时间|时间节点|交付日期",
             "提到的是预估时间还是已约定的期限？", "时间变化也可能来自外部依赖。",
             "同步进度时列明已完成的部分、尚缺的条件和下次更新时间。"),
        _cue("工作时段与紧急联系", r"下班后|休假期间|工作时间|不用秒回|不用马上回|明早再回|紧急联系|明天上班|值班电话|加班",
             "哪些事项确实需要在工作时段外处理？", "值班制度和时差都可能影响回复。",
             "区分需要立即处理的事项和可以等到上班再回的消息，约定紧急联系渠道。"),
    ),
    "classmate": (
        _cue("作业与解题思路", r"这道题|这题|解题思路|(?<!小组)作业|习题|公式推导|错题|题解|怎么解|题目要求",
             "讨论的是题意、推导步骤还是结果？", "转发的题目也可能来自课堂通知。",
             "先各自写出卡住的步骤，再交换思路，最后独立完成需要个人提交的部分。"),
        _cue("复习与资料共享", r"课件|课堂笔记|复习资料|考点|模拟题|备考|复习|自习|期[中末]考试|考试范围",
             "资料对应哪门课和哪次考试？", "分享资料不一定意味着约好共同复习。",
             "分享笔记时标明课程、章节和仍有疑问的地方，方便对照教材。"),
        _cue("小组协作与课堂展示", r"小组作业|小组展示|小组项目|课程报告|小组报告|组队|小组分工|课堂汇报|组员|课程设计",
             "谁准备材料、汇报和提交？", "讨论可能涉及未出现在双人记录中的组员。",
             "和全组核对各自负责的内容、署名方式及最终提交人。"),
    ),
    "mentor": (
        _cue("指导与修改反馈", r"批注|批改|修改意见|反馈意见|修改建议|老师建议|请教|指导意见|请您指导|论文修改|初稿",
             "反馈指向哪一版材料和哪一处内容？", "批注可能来自其他评阅人。",
             "把一条反馈改写成具体修改步骤，再请对方确认理解是否准确。"),
        _cue("评阅与考核标准", r"评分标准|评价标准|考核要求|考核标准|评分细则|给分标准|扣分点|评阅标准|考核方式|作业要求|课程要求|答辩要求",
             "哪些要求写进了正式的课程说明？", "提到的标准可能只是往年示例。",
             "对照公开的评分细则，把仍有歧义的地方整理成一两个问题。"),
        _cue("答疑与约见", r"答疑|办公室时间|组会|见老师|约个时间讨论|下次指导|导师见面|汇报进度|面谈时间",
             "是否谈妥了讨论时间和要准备的材料？", "这也可能是面向全班的统一安排。",
             "预约答疑时附上已尝试的方法和最想解决的问题，商定合适的时长。"),
    ),
    "roommate": (
        _cue("作息与噪声", r"熄灯|静音|小点声|小声点|关灯|作息|安静一点|外放|戴耳机|吵醒|噪[音声]",
             "具体在哪个时段、哪个空间需要安静？", "提醒可能只针对一次临时安排。",
             "一起划定安静时段，并商量临时通话或晚归时如何减少打扰。"),
        _cue("公共卫生与轮值", r"值日|倒垃圾|拖地|扫地|打扫|公共区域|公共卫生|垃圾袋|清洁轮值|卫生间",
             "清洁范围和轮换时间是否都明确？", "事项可能由多位室友共同承担。",
             "把公共区域分成具体清洁任务，约定轮换日期和临时换班的方式。"),
        _cue("住宿费用分摊", r"水电费|电费|房租|网费|寝室费|押金|均摊|平摊|分摊|宿舍费|宿舍公费|AA制|代垫|垫付",
             "账单周期和分摊人数是否一致？", "讨论金额可能只是核对账单。",
             "分摊费用前核对账单周期、计费项目、参与人数和已经垫付的部分。"),
    ),
    "client": (
        _cue("需求与报价范围", r"报价|需求清单|需求变更|服务范围|需求范围|方案确认|预算单|增项|改需求|定制需求|服务内容|需求确认",
             "哪些内容已包含在报价里？", "询价和讨论改动可能仍处于比较方案阶段。",
             "把已包含的项目与新增需求分开列出，说明变更对费用和时间的影响。"),
        _cue("交付与验收", r"验收|交付|交稿|签收|定稿|收货|返工|修改次数|校样|成品确认",
             "交付版本、验收条件和反馈期限是否一致？", "收到文件只说明可能完成了传递。",
             "提交成果时注明版本、可核对的验收条件和反馈期限。"),
        _cue("售后与问题跟进", UNRESOLVED + r"|售后|退款|退货|换货|工单|回访|保修|补发|客诉|投诉|响应时效",
             "问题当前处于受理、处理中还是已确认解决？", "进度通知可能由系统自动发出。",
             "跟进售后时给出当前处理状态、下一步安排和预计更新时间。"),
    ),
    "dating": (
        _cue("邀约与改期", r"约会|(?<!不)想见你|见个面|出来吃饭|一起喝咖啡|改天再约|下次见面|周末见|见一面|一起看电影|有空见面|约你",
             "邀约是否得到明确回应？", "改期可能只是行程冲突。",
             "核对具体邀约的回应，若对方没有明确答应，就先暂停安排。"),
        _cue("了解彼此的节奏", r"慢慢来|再了解|多了解|了解彼此|还不熟|进展太快|先做朋友|关系定位|确认关系|进一步了解|不着急确定",
             "双方是否各自说过希望怎样继续了解？", "讨论关系也可能是在谈别人的经历。",
             "分别说说希望怎样继续了解彼此，允许双方暂时没有一致答案。"),
        _CONSENT,
    ),
    "spouse": (
        _cue("家务与照料分工", r"家务|接送孩子|接孩子|送孩子|带娃|哄睡|做饭|买菜|洗碗|照顾老人|辅导作业|轮流照顾",
             "谁负责安排、执行和临时替补？", "线下完成的照料不一定留下消息。",
             "挑一项重复的家务，把提前安排、实际执行和临时替补一起列入分工。"),
        _cue("家庭预算与开支", r"房贷|车贷|家庭开支|家庭预算|共同账户|生活费|家庭账本|家庭支出|每月开销|还贷|共同储蓄",
             "哪些属于固定支出，哪些需要共同讨论？", "讨论可能只涉及某一笔临时费用。",
             "核对一项近期的家庭开支，约定哪些变动需要提前商量。"),
        _cue("共同决策与分歧", r"一起决定|共同决定|商量一下|商量商量|一起商量|意见不一致|分歧|各退一步|先冷静|和好|再谈谈|重新商量",
             "双方各自最想保留的条件是什么？", "暂缓讨论也可能是为了补充信息。",
             "讨论具体选择时，各自列出最看重的条件，再约一个复核决定的时间。"),
    ),
    "parent_child": (
        _cue("日常照料与报平安", r"到家说一声|到家了吗|到学校|报平安|记得吃饭|多穿点|早点睡|放学了|接你放学|吃饭了吗|注意安全|按时吃饭|早点休息",
             "当时需要的是确认安全、实际帮助还是倾听？", "相似的提醒也可能来自不同家庭成员。",
             "商量在哪些情况下需要报平安，以及什么时间和方式对双方都方便。"),
        _cue("学习安排与期待", r"作业写|写作业|考试成绩|成绩单|复习计划|学习计划|学习安排|选专业|兴趣班|家长会|补习班|作业做|学习目标",
             "学习目标是谁提出的，遇到困难时希望得到什么帮助？", "消息可能只是在转达学校的时间表。",
             "讨论学习安排时，先听当事人讲目标和困难，再询问是否需要协助。"),
        _cue("自主选择与协商", r"自己决定|自己选|听听你的想法|听听你怎么想|让我自己来|我想自己|别替我|尊重我的选择|征求意见|自己试试|先问问我|我可以自己|自主选择|我自己来|给我一点空间",
             "哪些事情可以自己尝试，哪些需要共同商量？", "一次想独立尝试不表示以后都不需要协助。",
             "挑一件具体的事，说清可以自己决定的部分，以及何时希望家人帮忙。"),
    ),
}

# Keep relationship-specific prompts useful even when no wording matches.
_ROLE_ADVICE = {
    "friend": ("挑选一段彼此愿意回顾的聊天，确认共同活动和互助方式是否仍合适。", "直接讨论联系频率，避免把消息条数理解为友情价值。"),
    "family": ("把关心、事务安排和个人需求分别说清楚，确认双方期待的回应。", "若某段交流有压力，可从具体原话出发讨论边界，避免给亲人贴标签。"),
    "partner": ("选择一段需求表达，分别说明当时希望得到倾听、建议还是实际帮助。", "共同确认联系与回复预期，并讨论忙碌时如何告知对方。"),
    "best_friend": ("确认倾诉时更希望获得倾听还是建议，让支持方式更贴近彼此需要。", "回顾共同记忆，并明确各自愿意分享及暂时保留的话题边界。"),
    "colleague": ("以最近一次协作为例，核对目标、分工和沟通渠道。", "评价工作完成情况时，以约定成果和实际进度为依据。"),
    "classmate": ("选择最近一项课程任务，确认哪些环节允许协作。", "交流学习资料前，先核对课程要求和分享范围。"),
    "mentor": ("选择一个具体学习目标，商量怎样获得有用的反馈。", "明确哪些要求来自正式课程规定，为提问或提出不同理解留出空间。"),
    "roommate": ("选一件影响共同生活的小事，讨论各自希望怎样安排。", "涉及公共空间的约定应让所有受影响的室友都能表达意见。"),
    "client": ("核对这次服务希望解决的问题与双方认可的成果。", "通过约定的确认渠道记录变更，避免将已读或沉默视作接受。"),
    "dating": ("如果彼此都愿意继续了解，可以询问对方偏好的联系节奏。", "亲密接触需要当下明确、自愿的同意，沉默或过去的同意都不能代替。"),
    "spouse": ("选一件近期需要共同决定的家庭事务，轮流说明自己的考虑。", "谈具体承担的事项，避免按性别或家庭称谓预设责任。"),
    "parent_child": ("请双方各讲一件希望自己做主、以及希望家人协助的事。", "先询问是否愿意继续讨论，给彼此保留隐私和暂停的空间。"),
}


def date_range(records):
    return {"start": records[0]["when"].isoformat() if records else None,
            "end": records[-1]["when"].isoformat() if records else None}


def _percentile(values, quantile):
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(len(ordered) * quantile) - 1)], 1)


def interaction_statistics(records, people):
    daily, months, sender_counts = {}, Counter(), Counter()
    hours, weekdays, kinds = [0] * 24, [0] * 7, Counter()
    weekday_hours = [[0] * 24 for _ in range(7)]
    initiations, delays = Counter(), defaultdict(list)
    session_count, last = 0, None
    for message in records:
        stamp, sender = message["when"], message["participantId"]
        day = stamp.date().isoformat()
        item = daily.setdefault(day, {"date": day, "count": 0, "bySender": {person["id"]: 0 for person in people}})
        item["count"] += 1
        item["bySender"][sender] += 1
        sender_counts[sender] += 1
        months[stamp.strftime("%Y-%m")] += 1
        hours[stamp.hour] += 1
        weekdays[stamp.weekday()] += 1
        weekday_hours[stamp.weekday()][stamp.hour] += 1
        # Type counts are mutually exclusive per message, for meaningful pies.
        media_kinds = [kind for kind in message["kinds"] if kind in ("audio", "image", "video", "sticker", "file")]
        category = media_kinds[0] if media_kinds else "text" if message["text"] else "other"
        kinds[category] += 1
        gap = (stamp - last["when"]).total_seconds() if last else None
        if last is None or gap > 30 * 60:
            session_count += 1
            initiations[sender] += 1
        elif sender != last["participantId"]:
            delays[sender].append(gap)
        last = message
    # Preserve calendar spacing in trend charts. A zero means no messages in
    # this archive for that month, not proof that the people did not interact.
    monthly_counts = []
    if records:
        month_cursor = records[0]["when"].date().replace(day=1)
        last_month = records[-1]["when"].date().replace(day=1)
        while month_cursor <= last_month:
            month_key = month_cursor.strftime("%Y-%m")
            monthly_counts.append({"month": month_key, "count": months[month_key]})
            if month_cursor == last_month:
                break
            month_cursor = dt.date(month_cursor.year + (month_cursor.month == 12),
                                   1 if month_cursor.month == 12 else month_cursor.month + 1, 1)
    return {"messageCount": len(records), "textMessageCount": sum(bool(message["text"]) for message in records),
            "activeDays": len(daily), "dateRange": date_range(records),
            "senderCounts": {person["id"]: sender_counts[person["id"]] for person in people},
            "dailyCounts": list(daily.values()),
            "monthlyCounts": monthly_counts,
            "hourCounts": hours, "weekdayCounts": weekdays, "weekdayHourCounts": weekday_hours,
            "typeCounts": {kind: kinds[kind] for kind in ("text", "audio", "image", "video", "sticker", "file", "other")},
            "sessions": {"count": session_count, "initiations": {person["id"]: initiations[person["id"]] for person in people}, "thresholdMinutes": 30},
            "responseDelays": {person["id"]: {"count": len(delays[person["id"]]),
                    "medianSeconds": round(statistics.median(delays[person["id"]]), 1) if delays[person["id"]] else None,
                    "p90Seconds": _percentile(delays[person["id"]], .9)} for person in people}}


class _Speaker:
    """Count redacted text once and keep at most two example IDs per cue."""

    def __init__(self):
        self.count = self.characters = self.questions = 0
        self.hits = Counter()
        self.examples = defaultdict(list)
        self.task_forms = Counter()
        self.task_examples = {}
        self.fallback = []

    def observe(self, message, cues):
        text, mid = message["text"], message["id"]
        self.count += 1
        self.characters += len(text)
        self.questions += int("?" in text or "？" in text)
        if len(self.fallback) < 4:
            self.fallback.append(mid)
        candidates = [cue for cue in cues if cue.pattern.search(text)]
        if not candidates:
            return
        matched, forms = set(), set()
        for part in clauses(text):
            if part.indirect:
                continue
            for cue in candidates:
                value = _SOOTHING.sub("", part.text) if cue is _BOUNDARIES else part.text
                if cue.pattern.search(value):
                    matched.add(cue.label)
                    if cue is _HANDOFF:
                        form = _task_form(part)
                        if form:
                            forms.add(form)
        for cue in candidates:
            if cue.label in matched:
                self.hits[cue.label] += 1
                if len(self.examples[cue.label]) < 2:
                    self.examples[cue.label].append(mid)
        for form in forms:
            self.task_forms[form] += 1
            self.task_examples.setdefault(form, mid)

    def examples_for(self, cue):
        ids = self.examples.get(cue.label, [])
        if cue is _HANDOFF:
            # Show a real example for each form even after many generic mentions.
            ids = list(dict.fromkeys([*self.task_examples.values(), *ids]))
        return ids[:2]

    def evidence(self):
        # Give each matched topic an example before filling spare slots.
        cited = [ids[0] for ids in self.examples.values() if ids]
        return list(dict.fromkeys(cited + self.fallback))[:4]


def _cue_finding(cue, speakers, labels):
    counts = {pid: speaker.hits[cue.label] for pid, speaker in speakers.items()}
    total = sum(counts.values())
    if not total:
        return None
    split = "、".join(f"{labels[pid]} {n:,} 条" for pid, n in counts.items())
    ids = [mid for speaker in speakers.values() for mid in speaker.examples_for(cue)]
    observation = f"共有 {total:,} 条文字含相关词句，其中{split}。同一条消息在此项只计一次。"
    if cue is _HANDOFF:
        forms = []
        for key, name in (("offer", "第一人称接手表述"), ("assigned", "分派或请求表述")):
            count = sum(speaker.task_forms[key] for speaker in speakers.values())
            if count:
                forms.append(f"{name} {count:,} 条")
        if forms:
            observation += "其中" + "、".join(forms) + "。"
            if len(forms) == 2:
                observation += "一条消息可以出现两类表述。"
        else:
            observation += "没有匹配到明确的接手或分派句式。"
    return {
        "title": "可回顾的" + cue.label,
        "observation": observation,
        "interpretation": f"{cue.question}仅凭词句不能判断当事人的意图或事情的结果。",
        "alternatives": [cue.alternative, "提问、否定和未识别的转述也可能触发词组匹配。"],
        "evidenceIds": ids,
    }


def _portrait(pid, speaker, label, stats, sentiment, cues, advice):
    total = stats["senderCounts"][pid]
    share = total / stats["messageCount"]
    count = speaker.count
    description = f"{label}在所选记录中发送了 {total:,} 条消息，占消息条数的 {share:.1%}。"
    matches = [cue for cue in cues if speaker.hits[cue.label]]
    if count:
        average = speaker.characters / count
        description += (f"其中 {count:,} 条含文字，脱敏后平均每条 {average:.1f} 字，"
                        f"{speaker.questions:,} 条带有问号。")
        bucket = sentiment["bySender"].get(pid, {})
        if bucket.get("total") == count:
            marked = count - bucket["counts"]["unmarked"]
            description += (f"其中 {marked:,} 条出现可归类的情感线索，占该发送者有效文字的 {marked / count:.1%}。"
                            if marked else "这些文字没有触发可归类的情感线索。")
        if matches:
            # The compact local report prints the description, not the lists.
            top = max(matches, key=lambda cue: speaker.hits[cue.label])
            description += f"有 {speaker.hits[top.label]:,} 条文字涉及{top.label}，需结合上下文理解。"
        description += "样本中的表达习惯不能用于推断稳定性格。"
    else:
        description += "记录中没有此人的有效文字，无法给出基于聊天语境的形象描述。"
    strengths = [f"{speaker.hits[cue.label]:,} 条文字含{cue.label}相关表达。" for cue in matches]
    if not strengths:
        strengths = ["未匹配到所选视角的词组，无法判断相关行为是否发生。" if count else "当前记录缺少文字，无法判断表达特点。"]
    return {
        "participantId": pid, "description": description, "strengths": strengths,
        "communicationNeeds": [cue.question for cue in matches[:2]] or ([advice[0]] if count else []),
        "evidenceIds": speaker.evidence(),
    }


def local_analysis(prepared, sentiment):
    preview = prepared["preview"]
    stats, people, sample = preview["stats"], preview["participants"], preview["sample"]
    role, label = preview["relationship"], preview["relationshipLabel"]
    cues, advice = _CUE_FOCUS[role], _ROLE_ADVICE[role]
    labels = {p["id"]: "本人" if p["isSelf"] else "对方" for p in people}
    speakers = {pid: _Speaker() for pid in labels}
    # This is the same redacted, date-filtered input used for sentiment. Media
    # still count toward interaction statistics but cannot supply text evidence.
    for message in sample:
        speakers[message["participantId"]].observe(message, cues)
    findings = [{
        "title": "互动节奏",
        "observation": (f"所选范围内共有 {stats['messageCount']:,} 条非系统消息，分布在 {stats['activeDays']:,} 个有记录的日期。"
                        f"以超过 30 分钟的间隔切分，共有 {stats['sessions']['count']:,} 个会话段。"),
        "interpretation": "这些数字描述导出记录中的联系节奏。频率高低本身不能判定双方对互动的重视程度。",
        "alternatives": ["工作、作息和线下交流会改变聊天节奏。", "未出现消息的日期也可能存在未记录的交流。"],
        "evidenceIds": list(dict.fromkeys([sample[0]["id"], sample[-1]["id"]])),
    }]
    limited = limited_history(preview.get("quality", {}))
    contributions = "，".join(
        f"{labels[pid]}发送 {stats['senderCounts'][pid]:,} 条，其中 {stats['sessions']['initiations'][pid]:,} 条位于段首"
        for pid in labels
    )
    findings.append({
        "title": "双方表达与段首消息" if limited else "双方表达与开启会话",
        "observation": contributions + "。",
        "interpretation": ("记录可能从对话中段开始。段首只标识选段中的位置，无法据此判断谁更主动。"
                           if limited else "消息条数受拆分习惯和媒体消息影响，开启会话段也可能只是接续旧话题。"),
        "alternatives": ["有人习惯一次发完整段落，有人分成多条。", "通话或面对面交流可能承担了主要沟通。"],
        "evidenceIds": [speaker.fallback[0] for speaker in speakers.values() if speaker.fallback],
    })
    matched = []
    for cue in cues:
        finding = _cue_finding(cue, speakers, labels)
        if finding:
            matched.append(cue)
            findings.append(finding)
    portraits = [_portrait(pid, speaker, labels[pid], stats, sentiment, cues, advice)
                 for pid, speaker in speakers.items()]
    suggestions = list(advice)
    if _CONSENT in matched:
        # Even a single possible refusal takes priority over repeated invitations.
        suggestions = [_CONSENT.action, advice[1]]
    elif matched and role not in ("friend", "family", "partner", "best_friend"):
        ranked = sorted(matched, key=lambda cue: sum(s.hits[cue.label] for s in speakers.values()), reverse=True)
        suggestions = [cue.action for cue in ranked[:2]] + [advice[1]]
    direction = selected_self_role(role, preview.get("selfRole", ""))
    if direction:
        suggestions.insert(0, direction.advice)
    counts = sentiment["counts"]
    tagged = sentiment["total"] - counts["unmarked"]
    summary = (f"本次从“{label}”视角回顾 {stats['activeDays']:,} 个活跃日的 {stats['messageCount']:,} 条消息。"
               f"在 {sentiment['total']:,} 条含文字或转写的消息中，规则识别出 {tagged:,} 条带有情感线索的表达，"
               f"其中正向 {counts['positive']:,} 条、负向 {counts['negative']:,} 条、正负并存 {counts['mixed']:,} 条。"
               f"其余 {counts['unmarked']:,} 条未标记，可能缺少明确用词或需要更多上下文。"
               "这些结果描述文字表达，无法据此判断双方的真实感受。")
    if not matched:
        summary += "所选视角的词组未命中，沟通建议仅供讨论。"
    return {"summary": summary,
            "findings": findings, "portraits": portraits, "suggestions": suggestions}
