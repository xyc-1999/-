"""原型用确定性模拟模型。"""
from ..agents.nodes import pure_greeting
from ..agents.state import AgentDecision, AnswerDraft
from .retrieval import QUESTION, SAMPLE, question_key


class MockModel:
    async def understand(self, context):
        question = question_key(context.question)
        if pure_greeting(context.question):
            return AgentDecision(intent="greeting")
        if question in {"这道题该怎么做", "这题怎么做", "怎么做"}:
            if not context.history or question_key(context.history[-1]) != QUESTION:
                return AgentDecision(intent="clarify")
            question = QUESTION
        return AgentDecision(intent="course", knowledge_dependency="required", query=question, alternate_query=question + " 示例资料")

    async def draft(self, context, evidence, previous=""):
        return AnswerDraft(text=SAMPLE.text, claims={SAMPLE.text: [SAMPLE.chunk_id]})

    async def verify(self, draft, evidence, *, context):
        return SAMPLE in evidence and draft.text == SAMPLE.text and draft.claims == {SAMPLE.text: [SAMPLE.chunk_id]}

    async def draft_general(self, context, previous):
        raise NotImplementedError("模拟模型不主动选择通用答疑")

    async def verify_general(self, context, draft):
        return False

    async def cancel(self, generation_id):
        pass
