"""应用层判定学科问题、资料依赖及回答路径。"""
import re

from .state import AgentDecision

MATERIAL = re.compile(
    r"课本|教材|课文|原文|原句|第[零〇一二三四五六七八九十百千万两\d]+[页章节课题]|"
    r"人教版|苏教版|上图|如图|附件|这篇|这本|上传|文档|材料|讲义|试卷|任务单|图中|文中|本题|例题?\d"
)
PRIVATE = re.compile(
    r"本校|我校|我们班|我们学校|课表|校规|成绩单|考试安排|放假|通知|"
    r"今天|明天|本周|下周|最新|实时|我的|我班|班主任|学号|住址|电话|个人信息|排名"
)
PATTERNS = (
    ("comparison", r"区别|区分|异同"),
    ("translation", r"[a-zA-Z].*翻译|翻译.*[a-zA-Z]"),
    ("grammar", r"语法|时态|过去时|完成时"),
    ("equation", r"解方程.+="),
    ("calculation", r"^(?:计算)?\d+[-+×÷*/]\d+"),
    ("formula", r".+公式|化学式"),
    ("definition", r"什么是.+|.+(?:定义|概念)|.+是什么"),
    ("explanation", r".+(?:原理|意义)|为什么会.+"),
)
GENERAL = {name for name, _ in PATTERNS}


def dependency(ctx):
    q = re.sub(r"\s+", "", ctx.question)
    follow = ctx.clarification_count or re.match(r"那|它|这|上面|刚才|继续|为什么呢|下一|上述|前面|其", q)
    if follow:
        q = "".join(ctx.history[-2:]) + q
    return re.sub(r"\s+", "", q)


def concept_request(ctx):
    """题意明确的定义题不需要额外调用分类模型。"""
    if MATERIAL.search(dependency(ctx)) or PRIVATE.search(dependency(ctx)):
        return None
    q = ctx.question.strip().rstrip("？?。")
    match = re.fullmatch(r"(?:请问|请|帮我)?(?:解释一下|解释|介绍|简述)?([\u4e00-\u9fffA-Za-z]{2,24})的(定义|概念|几何意义)(?:是什么)?", q)
    if not match or re.search(r"老师|教师|人工|学校|班级|成绩|上面|上述|刚才|这道|这题|我们|他的|她的", q):
        return None
    topic, aspect = match.groups()
    return AgentDecision(intent="course", question_type="definition", knowledge_dependency="preferred",
                         query=f"{topic} {aspect}", alternate_query=f"{topic} 原理 步骤 适用条件")


def classify(ctx, d: AgentDecision):
    q = re.sub(r"\s+", "", ctx.question)
    if d.question_type in ("teacher_request", "school"):
        return d.model_copy(update={"intent": "teacher" if d.question_type == "teacher_request" else "unable"})
    if d.missing_conditions or d.question_type == "incomplete":
        return d.model_copy(update={"intent": "clarify"})
    if MATERIAL.search(dependency(ctx)) or PRIVATE.search(dependency(ctx)):
        return d.model_copy(update={"knowledge_dependency": "required"})
    if d.knowledge_dependency == "required" or d.question_type in ("document", "textbook"):
        return d
    kind = next((k for k, pattern in PATTERNS if re.search(pattern, q)), None)
    if kind == "comparison" and d.intent == "clarify" and re.search(r".{2,}(?:和|与).{2,}", q):
        d = d.model_copy(update={"intent": "course"})
    if kind and d.intent == "course" and d.question_type in ("unknown", *GENERAL):
        return d.model_copy(update={"question_type": kind, "knowledge_dependency": "preferred"})
    return d


def decide_answer_strategy(ctx, decision, verdict, enabled):
    if verdict == "pass":
        return "textbook"
    if verdict not in ("insufficient_evidence", "no_matching_knowledge", "irrelevant"):
        return "handoff"
    if not enabled or not ctx.subject_scope or decision.intent != "course":
        return "handoff"
    if decision.knowledge_dependency == "required" or decision.question_type in (
        "document", "textbook", "school", "teacher_request", "incomplete"
    ):
        return "handoff"
    if decision.missing_conditions or MATERIAL.search(dependency(ctx)) or PRIVATE.search(dependency(ctx)):
        return "handoff"
    if decision.question_type in GENERAL or (decision.general and decision.question_type == "unknown"):
        return "general"
    if decision.question_type == "proof" and decision.knowledge_dependency == "independent":
        return "general"
    return "clarify" if decision.knowledge_dependency == "unknown" else "handoff"
