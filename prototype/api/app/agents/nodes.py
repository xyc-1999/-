"""答疑节点及分支判断。"""
import logging
import re
from dataclasses import replace

from ..providers.retrieval import RetrievalProvider
from .policy import follow_up, has_followup_cue, classify, decide_answer_strategy, requests_teacher, MATERIAL, dependency
from .verifier import can_publish
from .state import AgentDecision, AgentState, AnswerDraft, GeneralDraft, PublicResult
from .tools import (
    DomainActions, ModelProvider, ProviderUnavailable,
    create_teacher_handoff, search_course_knowledge,
)

logger = logging.getLogger(__name__)


class _LocalReview:
    """本地校验失败时的轻量审核结果，复用 rejected() 的 issue 分发逻辑。"""

    def __init__(self, issues=None):
        self.action = "REVISE"
        self.issues = list(issues or [])
        self.has_fabricated_source = False
        self.has_unsupported_promise = False
        self.complete = True


def pure_greeting(question: str) -> bool:
    return question.strip().rstrip("！!。 .").lower() in {"你好", "您好", "嗨", "hello", "hi", "谢谢", "谢谢老师", "感谢"}


UNSUPPORTED = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f]|(?:教材|课本)第|(?:根据|参考|按照|参见|详见|来自|出自)(?:教材|课本|课文)|"
    r"第[一二三四五六七八九十百\d]+页|参考来源|来源[:：]|https?://|"
    r"转交|转接|老师会|教师会|承诺|一定会|我保证|(?<!的)不确定(?!事件|性|因素|现象)|无法回答|无法确定|"
    r"依据与讲解|讲解或解题步骤"
)

_PLACEHOLDER_ECHO = re.compile(r"依据与讲解|讲解或解题步骤|直接结论|直接答案")


class AgentNodes:
    def __init__(self, model: ModelProvider, retrieval: RetrievalProvider, actions: DomainActions,
                 max_retrieval_attempts: int = 2, max_clarification_rounds: int = 2, general_enabled=True, corrections=1):
        self.general_enabled = general_enabled
        self.corrections = max(0, min(1, corrections))
        self.model = model
        self.retrieval = retrieval
        self.actions = actions
        self.max_attempts = max_retrieval_attempts
        self.max_clarifications = max_clarification_rounds

    async def understand(self, state: AgentState):
        ctx = state["context"]
        q = re.sub(r"\s+", "", ctx.question)
        if pure_greeting(q):
            return {"decision": AgentDecision(intent="greeting")}
        if requests_teacher(q) and re.fullmatch(r"(?:请|麻烦|能否|可以|帮我|我要|我想|直接)*(?:转(?:接|交|给|到)?(?:数学|英语|语文|物理|化学|生物|历史|地理|政治)?(?:人工|老师|教师)|找老师|人工答疑)(?:答疑|解答|回复|吗|吧|谢谢|[。！？!?])*", q):
            return {"reason": "student_requested"}
        if re.search(r"我校|本校|我们学校|我们班|本班|学校|班级", q) and re.search(
            r"放学|课表|开学|放假|调课|停课|校规|考试安排|通知", q
        ) and not re.search(r"翻译|用英语|造句", q):
            return {"reason": "school_information"}
        if (not ctx.history or ctx.clarification_count) and re.fullmatch(
            r"(?:请问)?(?:这道题|这题|这个题)?(?:该|要)?怎么(?:做|解|写)[？?。！!]*", q
        ):
            decision = AgentDecision(intent="clarify")
        else:
            decision = AgentDecision.model_validate(await self.model.understand(ctx))
        if decision.relation == "new":
            if has_followup_cue(ctx.question) and (ctx.history or ctx.conversation):
                # 防止模型把带明显追问/指代线索的话误判为独立新题而误清上下文。
                decision = decision.model_copy(update={"relation": "follow_up"})
            elif not has_followup_cue(ctx.question):
                ctx = replace(ctx, history=(), conversation=(), clarification_count=0)
        standalone = decision.standalone_question.strip()
        if standalone and standalone != ctx.question.strip():
            ctx = replace(ctx, standalone_question=standalone)
        return {"decision": decision, "context": ctx}

    async def classify_policy(self, state: AgentState):
        if state.get("reason"):
            return {"strategy": "handoff"}
        ctx = state["context"]
        decision = classify(ctx, state["decision"])
        if (re.search(r"我的.*(分数|成绩|排名|考号)|我们班的作业", ctx.question)
                or (decision.question_type == "school" and re.search(r"校|班|通知|考试|课表|放假|作业|成绩", ctx.question))
        ) and not re.search(r"翻译|造句|用英语", ctx.question):
            return {"reason": "school_information"}
        if decision.intent == "greeting" and not pure_greeting(ctx.question):
            decision = decision.model_copy(update={"intent": "clarify"})
        if decision.intent == "teacher":
            return {"decision": decision, "reason": "student_requested"}
        if decision.intent == "clarify" and ctx.clarification_count >= self.max_clarifications:
            return {"decision": decision, "reason": "clarification_exhausted"}
        # 模型明确判断为独立通用知识且不依赖教材时，直接跳过检索进入通用解答。
        if (decision.intent == "course"
                and decision.suggested_action == "general_answer"
                and decision.knowledge_dependency == "independent"
                and self.general_enabled
                and ctx.subject_scope
                and decide_answer_strategy(ctx, decision, "no_matching_knowledge", self.general_enabled) == "general"):
            return {"decision": decision, "strategy": "general"}
        return {"decision": decision}

    def after_classify(self, state: AgentState):
        if state.get("reason"):
            return "handoff"
        if state["decision"].intent == "clarify":
            return "clarify"
        if state["decision"].intent == "greeting" and pure_greeting(state["context"].question):
            return "publish"
        if state.get("strategy") == "general":
            return "draft_general"
        return "retrieve"

    async def clarify(self, state: AgentState):
        prompt = "请补充题干和已知条件。如需按教材讲解，请附上相关原文。"
        if state.get("strategy") == "clarify":
            prompt = "请说明你想了解的知识点，或补充需要参考的资料。"
        ctx = state["context"]
        decision = state["decision"]
        if decision.knowledge_dependency == "required" or MATERIAL.search(dependency(ctx, decision)) or decision.question_type in ("textbook", "document"):
            prompt = ("请补充指定教材的书名、版本和页码，或贴出相关原文。" if not ctx.clarification_count
                      else "请贴出要讲解的原文或完整例题，以便核对。")
        elif decision.question_type == "translation":
            prompt = "请提供要翻译的完整句子和目标语言。"
        elif decision.question_type in ("equation", "calculation", "proof"):
            prompt = "请补充完整的式子、已知条件和要求解或证明的内容。"
        elif decision.question_type == "grammar":
            prompt = "请发来需要分析或改写的完整句子。"
        if re.search(r"配平", ctx.question) and not MATERIAL.search(dependency(ctx, decision)):
            prompt = "请写出反应物和生成物的化学式，方便逐项核对原子数。"
        elif re.search(r"赏析|阅读理解|修辞手法", ctx.question) and not MATERIAL.search(dependency(ctx, decision)):
            prompt = "请贴出需要分析的句子或段落。"
        missing = " ".join(decision.missing_conditions + state.get("issues", []))
        if not MATERIAL.search(dependency(ctx, decision)):
            if decision.missing_conditions:
                items = "、".join(x.strip() for x in decision.missing_conditions[:4] if x.strip())
                if items:
                    prompt = f"为了准确解答，请补充以下信息：{items}。"
            else:
                for term in ("半径", "直径", "底边", "速度", "时间", "距离", "图形", "方程", "单位", "目标语言"):
                    if term in missing:
                        prompt = f"请补充题目中的{term}信息。"
                        break
        return {"result": PublicResult("completed", prompt, answer_kind="clarify"),
                "clarification_count": state["context"].clarification_count + 1}

    async def retrieve(self, state: AgentState):
        decision = state["decision"]
        ctx = state["context"]
        query = state["rewrite"] if state["attempts"] else (decision.query.strip() or decision.standalone_question.strip())
        if re.search(r"第\s*\d+\s*页", ctx.question) and not re.search(r"第\s*\d+\s*页", query):
            query = ctx.question + " " + query
        try:
            approved = await search_course_knowledge(
                self.retrieval, query.strip() or ctx.standalone_question or ctx.question, ctx.subject_scope,
            )
        except ProviderUnavailable:
            if not state.get("evidence") and decision.knowledge_dependency == "independent" and (
                decide_answer_strategy(ctx, decision, "no_matching_knowledge", self.general_enabled) == "general"
            ):
                return {"verdict": "retrieval_unavailable", "strategy": "general",
                        "reason": "retrieval_unavailable"}
            raise
        # 两轮交替选取高排名资料，去重后限制审核上下文。
        previous = state.get("evidence", ())
        ranked = {}
        for rank in range(max(len(approved), len(previous))):
            for group in (approved, previous):
                if rank < len(group):
                    item = group[rank]
                    ranked.setdefault((item.version, item.chunk_id), item)
        return {"attempts": state["attempts"] + 1, "evidence": tuple(ranked.values())}

    async def assess_evidence(self, state: AgentState):
        evidence = state["evidence"]
        ctx = state["context"]
        pages = re.findall(r"第\s*(\d{1,5})\s*页", ctx.question)
        if pages:
            evidence = tuple(e for e in evidence if e.page is not None and any(
                e.page <= int(page) <= (e.end_page or e.page) for page in pages))
        evidence = evidence[:5]
        # 本轮问题和上下文固定，仅复用完全相同的有序证据。
        if evidence and evidence == state.get("assessed_evidence"):
            return {"evidence": evidence}
        verdict = await self.retrieval.assess(ctx, evidence) if evidence else "no_matching_knowledge"
        if verdict not in {"pass", "no_matching_knowledge", "insufficient_evidence", "irrelevant", "conflicting_evidence"}:
            raise ProviderUnavailable()
        return {"evidence": evidence, "assessed_evidence": evidence, "verdict": verdict, "reason": "" if verdict == "pass" else verdict}

    def after_assessment(self, state: AgentState):
        if state["verdict"] not in ("pass", "conflicting_evidence") and state["attempts"] < self.max_attempts:
            return "rewrite_query"
        return "decide_strategy"

    async def rewrite_query(self, state: AgentState):
        d = state["decision"]
        first = d.query.strip() or state["context"].question
        alternate = d.alternate_query.strip()
        if not alternate or alternate == first:
            core = re.sub(r"^(请|解释|什么是)|的定义|是什么|[？?。]", "", first).strip()
            alternate = (core or first) + " 原理 适用条件 示例"
        return {"rewrite": alternate}

    async def decide_strategy(self, state: AgentState):
        ctx = state["context"]
        strategy = decide_answer_strategy(ctx, state["decision"], state["verdict"], self.general_enabled)
        if strategy == "clarify" and ctx.clarification_count >= self.max_clarifications:
            return {"strategy": "handoff", "reason": "clarification_exhausted"}
        return {"strategy": strategy, "reason": state["verdict"] if strategy == "handoff" else ""}

    def after_strategy(self, state: AgentState):
        return {"textbook": "draft_answer", "general": "draft_general",
                "clarify": "clarify", "handoff": "handoff"}[state["strategy"]]

    async def draft_general(self, state: AgentState):
        previous = state.get("general_draft")
        draft = await self.model.draft_general(state["context"], previous.text + "\n审核意见：" + "，".join(state["issues"]) if previous else "")
        return {"general_draft": GeneralDraft.model_validate(draft),
                "drafts": state.get("drafts", 0) + 1}

    async def verify_general(self, state: AgentState):
        draft = state["general_draft"]
        review = False if UNSUPPORTED.search(draft.text) else await self.model.verify_general(state["context"], draft)
        if can_publish(review):
            return {"result": PublicResult("completed", draft.text, answer_kind="general"),
                    "review_action": "PASS", "reason": ""}
        return self.rejected(state, review)

    def rejected(self, state, review):
        action = getattr(review, "action", "REVISE")
        if action == "PASS":  # 审核标记与明细矛盾，禁止发布
            action = "REVISE"
        reason = "answer_verification_failed"
        if action == "CLARIFY":
            if state["context"].clarification_count >= self.max_clarifications:
                action, reason = "HANDOFF", "clarification_exhausted"
            else:
                reason = ""
        issues = list(getattr(review, "issues", []) or [])
        if getattr(review, "has_fabricated_source", False) and not any("来源" in x or "引用" in x for x in issues):
            issues.append("存在未证实的教材或来源引用，请删除虚构来源")
        if getattr(review, "has_unsupported_promise", False) and not any("承诺" in x or "转接" in x for x in issues):
            issues.append("不得承诺教师回复或宣称已完成转接")
        if getattr(review, "complete", True) is False and not issues:
            issues.append("解答缺少必要步骤或条件")
        return {"review_action": action, "verified": False, "reason": reason,
                "issues": issues or ["请检查来源、承诺和答案正确性"]}

    def after_review(self, state):
        action = state["review_action"]
        if action == "PASS":
            return "publish"
        if action == "CLARIFY":
            return "clarify"
        if action == "REVISE" and state["drafts"] <= self.corrections:
            return "draft_general" if state["strategy"] == "general" else "draft_answer"
        return "handoff"

    async def draft_answer(self, state: AgentState):
        previous = state.get("draft")
        feedback = previous.text + "\n审核意见：" + "，".join(state["issues"]) if previous else ""
        draft = await self.model.draft(state["context"], state["evidence"], feedback)
        return {"draft": AnswerDraft.model_validate(draft), "drafts": state.get("drafts", 0) + 1}

    async def verify_answer(self, state: AgentState):
        draft, evidence = state["draft"], state["evidence"]
        approved = {e.chunk_id for e in evidence}
        valid = all(claim.strip() and ids and set(ids) <= approved for claim, ids in draft.claims.items())
        # 拆分本地拒绝的具体原因，便于日志与复盘定位（而非笼统转人工）。
        local_issue = None
        if not valid:
            missing = [cid for ids in draft.claims.values() for cid in ids if cid not in approved]
            local_issue = f"本地校验：引用片段非法或不在已批准证据内（缺失/越界 ids={missing[:8]}）"
        elif re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", draft.text):
            local_issue = "本地校验：正文含控制字符（疑似非法转义）"
        elif re.search(r"承诺|保证|一定会|转交|转接|(?:老师|教师)(?:马上|稍后|会为你|将为你)", draft.text):
            local_issue = "本地校验：含承诺/转接类话术"
        elif _PLACEHOLDER_ECHO.search(draft.text):
            local_issue = "本地校验：正文包含提示词占位模板，请输出实际解答内容"
        elif re.search(r"https?://", draft.text):
            local_issue = "本地校验：正文含外链 URL"
        if local_issue:
            logger.warning("verify_answer 本地拒绝: %s", local_issue)
            return self.rejected(state, _LocalReview(issues=[local_issue]))
        review = await self.model.verify(draft, evidence, context=state["context"])
        if can_publish(review):
            return {"verified": True, "review_action": "PASS", "reason": ""}
        return self.rejected(state, review)

    async def publish(self, state: AgentState):
        ctx = state["context"]
        if state.get("verified"):
            ids = {i for group in state["draft"].claims.values() for i in group}
            result = PublicResult("completed", state["draft"].text,
                                  tuple(e for e in state["evidence"] if e.chunk_id in ids), answer_kind="textbook")
        elif "result" in state:
            result = state["result"]
        else:
            reply = "不客气！" if ctx.question.strip().startswith(("谢", "感谢")) else "你好，请问你想了解哪道题？"
            result = PublicResult("completed", reply, answer_kind="greeting")
        await self.actions.publish(ctx, result, state.get("clarification_count", 0))
        return {"result": result}

    async def handoff(self, state: AgentState):
        try:
            task_id, status = await create_teacher_handoff(
                self.actions, state["context"], state["reason"], state["attempts"], state.get("evidence", ()))
        except ProviderUnavailable:
            task_id, status = None, None
        if not task_id or not status:
            return {"result": PublicResult("handoff_failed", "本次转接未能确认成功。")}
        return {"result": PublicResult("handed_off", "问题已转交教师端。", handoff_id=task_id,
                                       handoff_status=status)}
