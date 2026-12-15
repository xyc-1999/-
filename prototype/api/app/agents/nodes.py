"""答疑节点及分支判断。"""
import re

from pydantic import ValidationError

from ..providers.retrieval import RetrievalProvider
from .policy import classify, decide_answer_strategy
from .verifier import can_publish
from .state import AgentDecision, AgentState, AnswerDraft, GeneralDraft, PublicResult
from .tools import (
    DomainActions, ModelProvider, ProviderUnavailable,
    create_teacher_handoff, search_course_knowledge,
)


def pure_greeting(question: str) -> bool:
    return question.strip().rstrip("！!。 .").lower() in {"你好", "您好", "嗨", "hello", "hi"}


UNSUPPORTED = re.compile(
    r"教材|课本|第[一二三四五六七八九十百\d]+页|参考来源|来源[:：]|https?://|"
    r"转交|转接|老师会|教师会|承诺|一定会|我保证|不确定|无法回答|无法确定"
)


class AgentNodes:
    def __init__(self, model: ModelProvider, retrieval: RetrievalProvider, actions: DomainActions,
                 max_retrieval_attempts: int = 2, max_clarification_rounds: int = 2, general_enabled=True, corrections=1):
        self.general_enabled = general_enabled
        self.corrections = corrections
        self.model = model
        self.retrieval = retrieval
        self.actions = actions
        self.max_attempts = max_retrieval_attempts
        self.max_clarifications = max_clarification_rounds

    async def understand(self, state: AgentState):
        ctx = state["context"]
        q = re.sub(r"\s+", "", ctx.question)
        declined = re.search(r"不想|不要|不必|不用|别转|无需|不需要", q)
        if pure_greeting(q):
            return {"decision": AgentDecision(intent="greeting")}
        if not declined and re.fullmatch(r"(?:请|麻烦|能否|可以|帮我|我要|我想|直接)*(?:转(?:接|交|给|到)?(?:人工|老师|教师)|找老师|人工答疑)(?:答疑|解答|回复|吗|吧|谢谢|[。！？!?])*", q):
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
        return {"decision": decision}

    async def classify_policy(self, state: AgentState):
        if state.get("reason"):
            return {"strategy": "handoff"}
        ctx = state["context"]
        decision = classify(ctx, state["decision"])
        if decision.question_type == "school" or re.search(r"我的.*(分数|成绩|排名|考号)", ctx.question):
            return {"reason": "school_information"}
        declined = re.search(r"不想|不要|不必|不用|别转|无需|不需要", ctx.question)
        if decision.intent == "teacher":
            if not declined:
                return {"reason": "student_requested"}
            decision = AgentDecision(intent="clarify")
        if decision.intent == "unable":
            return {"decision": decision, "reason": "model_unable_to_answer"}
        if decision.intent == "clarify" and ctx.clarification_count >= self.max_clarifications:
            return {"decision": decision, "reason": "clarification_exhausted"}
        return {"decision": decision}

    def after_classify(self, state: AgentState):
        if state.get("reason"):
            return "handoff"
        if state["decision"].intent == "clarify":
            return "clarify"
        if state["decision"].intent == "greeting" and pure_greeting(state["context"].question):
            return "publish"
        return "retrieve"

    async def clarify(self, state: AgentState):
        prompt = "请补充题干和已知条件。如需按教材讲解，请附上相关原文。"
        if state.get("strategy") == "clarify":
            prompt = "请说明你想了解的知识点，或补充需要参考的资料。"
        return {"result": PublicResult("completed", prompt, answer_kind="clarify"),
                "clarification_count": state["context"].clarification_count + 1}

    async def retrieve(self, state: AgentState):
        decision = state["decision"]
        ctx = state["context"]
        query = state["rewrite"] if state["attempts"] else decision.query
        approved = await search_course_knowledge(
            self.retrieval, query.strip() or ctx.question, ctx.subject_scope,
        )
        # 两轮交替选取高排名资料，去重后限制审核上下文。
        previous = state.get("evidence", ())
        ranked = {}
        for rank in range(5):
            for group in (approved, previous):
                if rank < len(group):
                    item = group[rank]
                    ranked.setdefault((item.version, item.chunk_id), item)
        return {"attempts": state["attempts"] + 1, "evidence": tuple(ranked.values())[:5]}

    async def assess_evidence(self, state: AgentState):
        evidence = state["evidence"]
        verdict = await self.retrieval.assess(state["context"], evidence) if evidence else "no_matching_knowledge"
        if verdict not in {"pass", "no_matching_knowledge", "insufficient_evidence", "irrelevant", "conflicting_evidence"}:
            raise ProviderUnavailable()
        return {"verdict": verdict, "reason": "" if verdict == "pass" else verdict}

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
            return {"result": PublicResult("completed", draft.text, answer_kind="general"), "reason": ""}
        return {"reason": "answer_verification_failed", "issues": getattr(review, "issues", []) or ["请检查来源、承诺和答案正确性"]}

    def after_general(self, state: AgentState):
        if "result" in state:
            return "publish"
        return "draft_general" if state["drafts"] <= self.corrections else "handoff"

    async def draft_answer(self, state: AgentState):
        try:
            draft = AnswerDraft.model_validate(await self.model.draft(state["context"], state["evidence"]))
        except ValidationError:
            return {"reason": "answer_verification_failed"}
        return {"draft": draft}

    async def verify_answer(self, state: AgentState):
        if "draft" not in state:
            return {"verified": False, "reason": "answer_verification_failed"}
        draft, evidence = state["draft"], state["evidence"]
        approved = {e.chunk_id for e in evidence}
        valid = all(claim.strip() and ids and set(ids) <= approved for claim, ids in draft.claims.items())
        verified = bool(valid and await self.model.verify(draft, evidence) is True)
        return {"verified": verified, "reason": "" if verified else "answer_verification_failed"}

    async def publish(self, state: AgentState):
        ctx = state["context"]
        if state.get("verified"):
            ids = {i for group in state["draft"].claims.values() for i in group}
            result = PublicResult("completed", state["draft"].text,
                                  tuple(e for e in state["evidence"] if e.chunk_id in ids), answer_kind="textbook")
        elif "result" in state:
            result = state["result"]
        else:
            result = PublicResult("completed", "你好，请问你想了解哪道题？", answer_kind="greeting")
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
