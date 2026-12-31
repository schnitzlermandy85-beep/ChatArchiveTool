"""User-selected perspectives for two-person archives.

Keys are stable across the UI, the analysis job and saved reports. Priorities
are an editorial order for asking questions, never measurements of either
participant. Theory and dimension keys resolve in psychology_frameworks.
"""
from __future__ import annotations


def _role(key: str, label: str, group: str, icon: str, hint: str, *,
          lens: str, question: str, boundary: str, primary: str,
          auxiliary: tuple[str, ...], priority: tuple[str, ...]) -> dict:
    return {
        "id": key, "label": label, "group": group, "icon": icon, "hint": hint,
        "lens": lens, "question": question, "boundary": boundary,
        "primary": primary, "auxiliary": auxiliary, "priorityDimensions": priority,
    }


# Keep the original four first for older clients and saved selections.
_ROLES = (
    _role(
        "friend", "朋友", "亲友", "友", "日常联系、共同活动与互相帮助",
        lens="关注联系节奏、共同活动、倾听与互助，以及双方表达的边界。",
        question="邀请或求助后，有没有接受、婉拒、另约或实际跟进？另约也可能出于日程冲突。区分礼貌回应和持续互助。",
        boundary="朋友视角需较长时间互助、双方期待、需要及能力背景。社会交换不等于人人只为利益。关怀性关系按需要支持，区别于明确交换约定，不要求即时偿还或逐笔对账。表露的个人化程度须结合接收方理解关怀，不能视为信任分数。",
        primary="social_exchange_theory",
        auxiliary=("social_penetration_theory", "reciprocity_norm", "communal_exchange_distinction"),
        priority=("reciprocity", "shared_activities", "self_disclosure", "emotional_support",
                  "boundaries_agreements", "proximity_responsiveness", "future_commitment", "roles_expectations"),
    ),
    _role(
        "family", "亲人", "亲友", "亲", "日常关怀、家庭分工与个人边界",
        lens="关注日常关怀、事务协调、需求表达、边界及代际沟通。不要假定亲属称谓或角色。",
        question="把提醒、分工和明说的情绪分开。对方有表达接受、压力或希望改变的地方吗？相同提醒可能源于临时事务。",
        boundary="家庭视角需重复互动、明确角色与其他成员背景。双人材料不能推断全家结构、代际传递、分化高低或Bowen三角（涉及至少三人）。一般职责与边界观察不全归Bowen。",
        primary="family_systems",
        auxiliary=("role_theory", "attachment_theory"),
        priority=("roles_expectations", "boundaries_agreements", "emotional_support", "proximity_responsiveness",
                  "reciprocity", "shared_activities", "self_disclosure", "future_commitment"),
    ),
    _role(
        "partner", "恋人", "亲密", "恋", "亲近需求、共同计划与分歧修复",
        lens="关注情感回应、需求表达、共同计划，以及有证据支持的冲突后修复。不要推断忠诚或分手意图。",
        question="亲近或空间请求得到了怎样的回应？如有分歧，分别查找澄清、道歉和接收方后续反馈。道歉本身无法确认修复。",
        boundary="伴侣视角需压力情境、请求与回应。依恋研究也涉及亲人及挚友，不能由聊天定安全／焦虑／回避型。Sternberg的亲密、激情、决定／承诺是不同构念，不打分。Gottman修复须看完整冲突与后续回应，不预测分手。",
        primary="attachment_theory",
        auxiliary=("triangular_theory_of_love", "interdependence_theory", "gottman_couple_interaction"),
        priority=("proximity_responsiveness", "emotional_support", "boundaries_agreements", "future_commitment",
                  "self_disclosure", "reciprocity", "shared_activities", "roles_expectations"),
    ),
    _role(
        "best_friend", "闺蜜／亲密朋友", "亲友", "密", "倾诉时的回应、支持和隐私边界",
        lens="关注倾诉与回应、共同记忆、互相支持及边界协商。不预设性别和亲密程度。",
        question="倾诉时明确想要倾听、建议还是帮助了吗？对照回应与后续反馈。转移话题也可能出于隐私偏好或时间限制。",
        boundary="亲密朋友视角须把个人分享与接收者的理解关怀回应连起来。共同反刍仅在反复同一问题、持续猜测、负面情绪聚焦共同出现时谨慎讨论候选模式。考虑问题解决、新信息和当事人感受。不预设性别，不从反复倾诉断共同反刍或一定致焦虑。",
        primary="social_penetration_theory",
        auxiliary=("self_disclosure", "social_support", "co_rumination"),
        priority=("self_disclosure", "emotional_support", "boundaries_agreements", "reciprocity",
                  "shared_activities", "proximity_responsiveness", "future_commitment", "roles_expectations"),
    ),
    _role(
        "colleague", "同事", "工作", "协", "任务分工、进度同步与协作边界",
        lens="关注任务由谁提出、谁确认接手、何时交接，以及工作时间外的联系约定。",
        question="任务变动后，双方是否再次确认负责人、时间与依赖条件？区分收到通知、明确接手和交付反馈，查找延期说明。",
        boundary="不预设上下级或汇报关系。群内同步和线下会议可能缺失，不凭催办、回复速度或下班后沉默评定绩效、服从性或合作意愿。",
        primary="role_theory",
        auxiliary=("interdependence_theory", "social_exchange_theory"),
        priority=("roles_expectations", "shared_activities", "future_commitment", "boundaries_agreements",
                  "reciprocity", "emotional_support", "self_disclosure", "proximity_responsiveness"),
    ),
    _role(
        "classmate", "同学", "学习", "学", "答疑互助、资料分享和小组协作",
        lens="关注学习求助、资料分享、共同复习与小组分工中的反馈。",
        question="提问后出现讲解、补充材料、追问或核对理解吗？小组任务中哪些安排得到了双方确认，哪些仍停留在提议？",
        boundary="不凭提问次数评判能力、成绩或是否用功。课程安排、考试周和线下合作会改变联系频率，分享资料不能证明不当协作。",
        primary="social_exchange_theory",
        auxiliary=("social_support", "reciprocity_norm"),
        priority=("shared_activities", "reciprocity", "roles_expectations", "emotional_support",
                  "future_commitment", "boundaries_agreements", "self_disclosure", "proximity_responsiveness"),
    ),
    _role(
        "mentor", "师生", "学习", "教", "学习目标、指导反馈和后续修订",
        lens="关注目标是否具体、反馈能否转化为下一步行动，以及答疑时间与联系渠道。",
        question="指导意见指向了哪项任务或标准？接收方有没有复述、追问、提交修订或提出困难？检查后续是否有具体反馈。",
        boundary="未明确说明时，不指定哪方为教师或学生，不推断年龄。尊重指导关系中的权力差与专业边界，不把礼貌视为同意，不评价学业潜力或师德。",
        primary="role_theory",
        auxiliary=("social_support", "social_exchange_theory"),
        priority=("roles_expectations", "future_commitment", "shared_activities", "boundaries_agreements",
                  "emotional_support", "reciprocity", "self_disclosure", "proximity_responsiveness"),
    ),
    _role(
        "roommate", "室友", "生活", "住", "公共空间、作息协商和家务分担",
        lens="关注空间使用、安静时段、家务轮换和共同开支的具体协商。",
        question="一方提出作息或公共空间需求后，另一方如何回应？区分临时通融和长期约定，检查双方是否讨论过调整效果。",
        boundary="共同居住不能证明亲密程度或固定照护责任。未出现的家务和线下沟通仍可能存在，不从单次提醒、账单或沉默推断品行和欠款。",
        primary="interdependence_theory",
        auxiliary=("role_theory", "communal_exchange_distinction"),
        priority=("boundaries_agreements", "roles_expectations", "reciprocity", "shared_activities",
                  "future_commitment", "emotional_support", "proximity_responsiveness", "self_disclosure"),
    ),
    _role(
        "client", "客户与服务方", "工作", "客", "需求澄清、交付范围与验收反馈",
        lens="关注需求、可交付范围、变更确认和验收反馈，区分咨询与已确认约定。",
        question="需求变化时，是否重新说明范围、费用或期限并获得明确确认？区分询价、报价、接受与实际验收，保留还未答复的问题。",
        boundary="不预设哪方为客户或服务方。报价、礼貌致谢或已读不代表双方同意，不作合同效力、违约责任或客户满意度判断。",
        primary="role_theory",
        auxiliary=("social_exchange_theory", "communal_exchange_distinction"),
        priority=("boundaries_agreements", "future_commitment", "roles_expectations", "shared_activities",
                  "reciprocity", "emotional_support", "self_disclosure", "proximity_responsiveness"),
    ),
    _role(
        "dating", "约会／了解中", "亲密", "约", "邀约回应、相处节奏和意愿表达",
        lens="关注双方如何提出邀约、沟通偏好和调整相处节奏，尊重拒绝与暂缓。",
        question="邀约后有没有明确答复、另约或提出边界？当一方拒绝或希望放慢节奏，另一方是否尊重并调整了后续联系？",
        boundary="不预设恋爱关系或排他承诺。沉默、玩笑、接受一次邀约或过去同意，均不能替代对后续安排的明确同意。不猜测好感或成功概率。",
        primary="social_penetration_theory",
        auxiliary=("self_disclosure", "interdependence_theory"),
        priority=("boundaries_agreements", "self_disclosure", "shared_activities", "proximity_responsiveness",
                  "emotional_support", "future_commitment", "reciprocity", "roles_expectations"),
    ),
    _role(
        "spouse", "夫妻", "亲密", "婚", "共同决策、家庭分担与分歧处理",
        lens="关注家庭日常安排、共同决策、长期分工和冲突后的调整。",
        question="共同决策中，各自的顾虑和现实条件如何进入方案？分歧后是否提出具体调整，双方后来怎样评价实际变化？",
        boundary="不按性别预设收入、家务或照护责任，不假设有子女。道歉和短期让步不能证明问题已解决，不预测婚姻稳定性或离婚风险。",
        primary="interdependence_theory",
        auxiliary=("role_theory", "gottman_couple_interaction", "triangular_theory_of_love"),
        priority=("shared_activities", "roles_expectations", "future_commitment", "emotional_support",
                  "boundaries_agreements", "reciprocity", "proximity_responsiveness", "self_disclosure"),
    ),
    _role(
        "parent_child", "亲子", "亲友", "家", "关心与提醒、自主选择和协商",
        lens="关注照护或建议的提出方式、选择空间和对不同意见的回应。",
        question="提出帮助或限制时有没有说明缘由？另一方能否表达偏好或困难？区分询问意愿、代为决定和双方协商后的安排。",
        boundary="不预设哪方是家长、子女是否成年或谁承担照护义务。留意年龄和权力差未知，不由一次拒绝或提醒判断孝顺、控制欲或教养优劣。",
        primary="family_systems",
        auxiliary=("role_theory", "social_support", "attachment_theory"),
        priority=("emotional_support", "boundaries_agreements", "roles_expectations", "proximity_responsiveness",
                  "self_disclosure", "shared_activities", "reciprocity", "future_commitment"),
    ),
)

ROLE_PROFILES = {role["id"]: role for role in _ROLES}
RELATIONSHIPS = {key: role["label"] for key, role in ROLE_PROFILES.items()}
RELATIONSHIP_LENSES = {key: role["lens"] for key, role in ROLE_PROFILES.items()}


def public_roles() -> list[dict]:
    """Return detached display fields only, suitable for the local config API."""
    return [{key: role[key] for key in ("id", "label", "group", "hint", "icon")} for role in _ROLES]
