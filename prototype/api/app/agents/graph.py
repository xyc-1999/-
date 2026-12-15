"""编译和执行答疑状态图。"""
import asyncio

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from ..providers.retrieval import RetrievalProvider
from .nodes import AgentNodes
from .state import AgentState, DialogueContext, PublicResult
from .tools import DomainActions, ModelProvider, ProviderUnavailable, RateLimited


class CourseAgent:
    def __init__(self, model: ModelProvider, retrieval: RetrievalProvider, actions: DomainActions,
                 max_retrieval_attempts: int = 2, max_clarification_rounds: int = 2, *, general_enabled=True, corrections=1, trace=None):
        if not 1 <= max_retrieval_attempts <= 2 or not 0 <= max_clarification_rounds <= 2:
            raise ValueError("处理次数超出技术设计上限")
        self.trace = trace
        self.model = model
        self._nodes = AgentNodes(
            model, retrieval, actions, max_retrieval_attempts, max_clarification_rounds, general_enabled, corrections,
        )
        graph = StateGraph(AgentState)
        for name in ("understand", "classify_policy", "rewrite_query", "decide_strategy", "clarify", "retrieve", "assess_evidence", "draft_answer",
                     "verify_answer", "draft_general", "verify_general", "publish", "handoff"):
            func = getattr(self._nodes, name)
            graph.add_node(name, trace.wrap(name, func) if trace else func)
        graph.add_edge(START, "understand")
        graph.add_edge("understand", "classify_policy")
        graph.add_conditional_edges("classify_policy", self._nodes.after_classify)
        graph.add_edge("rewrite_query", "retrieve")
        graph.add_conditional_edges("decide_strategy", self._nodes.after_strategy)
        graph.add_edge("clarify", "publish")
        graph.add_edge("retrieve", "assess_evidence")
        graph.add_conditional_edges("assess_evidence", self._nodes.after_assessment)
        graph.add_edge("draft_answer", "verify_answer")
        graph.add_conditional_edges("verify_answer", lambda s: "publish" if s["verified"] else "handoff")
        graph.add_edge("draft_general", "verify_general")
        graph.add_conditional_edges("verify_general", self._nodes.after_general)
        graph.add_edge("publish", END)
        graph.add_edge("handoff", END)
        self._graph = graph.compile()

    async def run(self, context: DialogueContext, *, retry_budget_remaining: bool = False) -> PublicResult:
        if hasattr(self.model, "retry"):
            self.model.retry.deadline = context.deadline
            self.model.retry.trace = self.trace
        state = AgentState(context=context, attempts=0)
        try:
            async with asyncio.timeout_at(context.deadline):
                await asyncio.sleep(0)
                async for update in self._graph.astream(state, stream_mode="updates"):
                    for fields in update.values():
                        state.update(fields)
            return state["result"]
        except asyncio.CancelledError:
            await self.model.cancel(context.generation_id)
            raise
        except (TimeoutError, ProviderUnavailable, ValidationError) as error:
            if isinstance(error, RateLimited) and retry_budget_remaining:
                raise  # 由 Worker 在同一任务总预算内重排
            if isinstance(error, TimeoutError):
                await self.model.cancel(context.generation_id)
            state["reason"] = "provider_unavailable"
            handoff = self._nodes.handoff
            if self.trace:
                handoff = self.trace.wrap("handoff", handoff)
            return (await handoff(state))["result"]
