"""应用层判定学科问题、资料依赖及回答路径。"""
import re

from .state import AgentDecision

MATERIAL = re.compile(
    r"课本|教材|课文|原文|原句|第[零〇一二三四五六七八九十百千万两\d]+[页章节课题]|"
    r"人教版|苏教版|上图|如图|附件|这篇|这本|上传|文档|材料|讲义|试卷|任务单|图中|文中|本题|例题?\d"
)
PRIVATE = re.compile(
    r"本校|我校|我们班|我们学校|课表|校规|成绩单|考试安排|放假|通知|"
    r"最新|实时|我的(?:成绩|考试|作业)|我班|班主任|学号|住址|电话|个人信息|排名"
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


FOLLOW_UP = re.compile(
    r"^(?:请|能否|能不能|可以|能|再|还|帮我|给我|那|你|麻烦|换|多|具体|简单|分别|各)*"
    r"(?:举|给|来|换|说|列)(?:出|我|一些|[一两几]|个|道|具体的|简单的|不同的){0,5}"
    r"(?:示例|例子|例句|例题|例)(?:来|加以)?(?:说明|解释|证明|验证|佐证|看看)?(?:一下)?(?:你(?:刚才)?的回答|上述结论|这一点)?(?:吗|呢|吧|可以吗)?$"
    r"|^(?:为什么呢?|能换一种方法吗|换个例子|再举一例|改成否定句|改成一般疑问句|为什么要变号|再解释一下|继续讲|展开说说|说得简单点|换个说法|再详细一点|再讲一遍)$"
)


def follow_up(text):
    return bool(FOLLOW_UP.fullmatch(re.sub(r"[\s，,？?！!。]", "", text)))


def topic(history):
    for q in reversed(history):
        if not follow_up(q) and not re.fullmatch(
                r"(?:谢谢(?:你|老师)?|感谢|你好|您好|嗨|hello|hi|好的?|明白了|懂了|知道了|嗯+|再见)[。！!？? ]*",
                q.strip(), re.I):
            return q
    return ""


_COMPOUND = r"[0-9]*[A-Z][A-Za-z0-9₀-₉()]*"
_REACTION_SIDE = rf"{_COMPOUND}(?:\s*\+\s*{_COMPOUND})*"


def independent_task(text):
    """仅覆盖题意自足的课堂任务，依赖资料或含指代时交给语义分类。"""
    q = text.strip().rstrip("？?。！!")
    if MATERIAL.search(q) or PRIVATE.search(q) or re.search(r"这|那|上述|刚才|它|上面|老师|教师|人工|其中|下列|以下|前面|该题|此题", q):
        return None
    patterns = (
        ("comparison", r"(?:请问|请)?(?:如何|怎样|怎么)?(?:区分|区别|辨析).{1,18}(?:和|与|及).{1,18}"),
        ("grammar", r"(?:一般过去|一般现在|现在进行|现在完成|过去完成|一般将来)时(?:怎么用|如何使用|的用法)"),
        ("grammar", r"(?:请)?(?:改错|纠错|修改病句|改为否定句|改为一般疑问句)[：: ]+[A-Za-z][A-Za-z ,.'’!?-]{3,180}"),
        ("equation", rf"(?:请)?配平(?:化学方程式)?[：: ]*{_REACTION_SIDE}\s*(?:→|->|=)\s*{_REACTION_SIDE}"),
        ("explanation", r"(?:请)?(?:解释|简述|说明)?[\u4e00-\u9fff]{2,18}的(?:成因|原因|影响|作用|过程|意义|原理)(?:是什么)?"),
    )
    for kind, pattern in patterns:
        if re.fullmatch(pattern, q):
            return AgentDecision(intent="course", question_type=kind, relation="new",
                                 knowledge_dependency="independent", query=q, alternate_query=q+" 示例")
    return None


# 只匹配整句为一元一次式的情况，避免把题号、附加条件或多元方程截掉。
_NUMBER = r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"
_TERM = rf"(?:{_NUMBER}[×*]?[a-z]|[a-z]|{_NUMBER})"
_SIDE = rf"[+-]?{_TERM}(?:[+-]{_TERM})*"
_LINEAR = re.compile(
    rf"(?:请问|请|帮我)?(?:解方程|求解|解)?[:：]?({_SIDE}={_SIDE})"
    r"(?:[，,。；;]?(?:请问|求解|求)?(?:([a-z])(?:的值|是多少|等于多少|等于几|是几|为多少|=[?？])|怎么解|怎么做|求解))?[？?。！!]*"
)


def linear_equation(text):
    if re.search(r"\d\s+\d", text):
        return None
    compact = re.sub(r"\s+", "", text).lower().replace("＝", "=").replace("−", "-")
    match = _LINEAR.fullmatch(compact)
    if match:
        variables = set(re.findall("[a-z]", match[1]))
        if len(variables) == 1 and (not match[2] or match[2] in variables):
            return match[1]
    return None


def dependency(ctx):
    q = re.sub(r"\s+", "", ctx.question)
    if linear_equation(ctx.question):
        return q
    if ctx.clarification_count and re.match(r"(?:老师[，,]?)?(?:什么是|如何理解|解释|翻译|请翻译|解方程|计算)", q):
        return q
    if follow_up(q):
        return topic(ctx.history) + q
    follow = ctx.clarification_count or re.match(r"那|它|这|上面|刚才|继续|为什么呢|下一|上述|前面|其", q)
    if follow:
        q = "".join(ctx.history[-2:]) + q
    return re.sub(r"\s+", "", q)


def concept_request(ctx):
    """题意明确的定义题不需要额外调用分类模型。"""
    if MATERIAL.search(dependency(ctx)) or PRIVATE.search(dependency(ctx)):
        return None
    q = ctx.question.strip().rstrip("？?。")
    q = re.sub(r"^(?:老师|教师)[，, ]*", "", q)
    method = re.fullmatch(r"(?:请问)?(?:如何|怎样|怎么)(?:求解|解|求)([\u4e00-\u9fff]{2,25}(?:不等式|方程组?|函数|导数|极限))", q)
    if method and not re.search(r"这|该|下面|下列|以下|上面|这个|下图", method[1]):
        name = method[1]
        return AgentDecision(intent="course", question_type="explanation", knowledge_dependency="independent",
                             query=name+" 解法", alternate_query=name+" 求解步骤 示例")
    prefix = re.fullmatch(r"(?:请问)?(?:什么是|如何理解|怎么理解)([\u4e00-\u9fffA-Za-z]{2,24})", q)
    if prefix:
        q = prefix[1] + "的定义"
    match = re.fullmatch(r"(?:请问|请|帮我)?(?:解释一下|解释|介绍|简述)?([\u4e00-\u9fffA-Za-z]{2,24})的(定义|概念|几何意义)(?:是什么)?", q)
    if not match or re.search(r"老师|教师|人工|学校|班级|成绩|上面|上述|刚才|这道|这题|我们|他的|她的", q):
        return None
    topic, aspect = match.groups()
    return AgentDecision(intent="course", question_type="definition", knowledge_dependency="preferred",
                         query=f"{topic} {aspect}", alternate_query=f"{topic} 原理 步骤 适用条件")


def requests_teacher(text):
    q = re.sub(r"\s+", "", text)
    if re.search(r"不想|不要|不必|不用|别转|无需|不需要|翻译|怎么说|什么意思|造句|[“”「」\"']", q):
        return False
    return bool(re.search(
        r"(?:转(?:接|交|给|到)?|找|联系)(?:一下|给|一位|个)?(?:数学|英语|语文|物理|化学|生物|历史|政治|地理)?"
        r"(?:真人|人工|老师|教师)|人工答疑|真人答疑", q))


def classify(ctx, d: AgentDecision):
    q = re.sub(r"\s+", "", ctx.question)
    if d.intent == "teacher" or d.question_type == "teacher_request":
        if requests_teacher(q):
            return d.model_copy(update={"intent": "teacher"})
        d = d.model_copy(update={"intent": "course", "question_type": "unknown"})
    if d.intent == "greeting":
        return d
    if d.intent == "unable" or (d.suggested_action == "clarify" and d.intent == "course"):
        d = d.model_copy(update={"intent": "clarify"})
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
        return d.model_copy(update={"question_type": kind, "knowledge_dependency": "independent" if d.knowledge_dependency == "independent" else "preferred"})
    return d


def decide_answer_strategy(ctx, decision, verdict, enabled):
    if verdict == "pass":
        return "textbook"
    if verdict not in ("insufficient_evidence", "no_matching_knowledge", "irrelevant"):
        return "handoff"
    if (decision.knowledge_dependency == "required" or decision.missing_conditions
            or decision.question_type in ("document", "textbook", "incomplete")
            or MATERIAL.search(dependency(ctx)) or PRIVATE.search(dependency(ctx))):
        return "clarify"
    if not enabled or not ctx.subject_scope or decision.intent != "course":
        return "handoff"
    if decision.can_answer_independently is False:
        return "clarify"
    if decision.question_type in GENERAL or (
        decision.question_type == "unknown" and (decision.general or decision.can_answer_independently)
    ):
        return "general"
    if decision.question_type == "proof" and decision.knowledge_dependency == "independent":
        return "general"
    return "clarify"
