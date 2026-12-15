"""运行：从 prototype/api 执行 python -m unittest discover -s tests。"""
import asyncio
import unittest

from app.agents.state import AnswerDraft, DialogueContext
from app.agents.tools import ProviderUnavailable
from app.agents.graph import CourseAgent
from app.providers.mock_model import MockModel
from app.providers.retrieval import MockRetrieval, QUESTION
from app.protocol import Question, TeacherReply
from pydantic import ValidationError


class Actions:
    def __init__(self):
        self.published = []
        self.requests = []

    async def publish(self, context, result, clarification_count):
        self.published.append((result, clarification_count))

    async def create_teacher_handoff(self, context, reason, attempts, evidence):
        self.requests.append((reason, attempts))
        return "demo-handoff", "pending"


class AgentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.actions = Actions()

    async def ask(self, question=QUESTION, model=None, retrieval=None, **changes):
        values = dict(session_id="s", revision=1, generation_id="g", question=question,
                      subject_scope=("math",), deadline=asyncio.get_running_loop().time()+5,
                      execution_token="lease")
        ctx = DialogueContext(**(values | changes))
        agent = CourseAgent(model or MockModel(), retrieval or MockRetrieval(), self.actions)
        return await agent.run(ctx)

    async def test_mixed_greeting_requires_sources(self):
        result = await self.ask("你好，" + QUESTION)
        self.assertTrue(result.evidence)
        self.assertEqual(self.actions.published[0][0], result)

    async def test_greeting_and_clarification(self):
        self.assertFalse((await self.ask("你好")).evidence)
        await self.ask("这题怎么做")
        self.assertEqual(self.actions.published[-1][1], 1)
        await self.ask("这题怎么做", clarification_count=2)
        self.assertEqual(self.actions.requests, [("clarification_exhausted", 0)])

    async def test_no_match_or_wrong_subject(self):
        for args in [dict(question="未知题"), dict(subject_scope=("physics",))]:
            result = await self.ask(**args)
            self.assertEqual(result.handoff_id, "demo-handoff")
        self.assertEqual(self.actions.requests, [("no_matching_knowledge", 2)]*2)
        self.assertFalse(self.actions.published)

    async def test_unrelated_evidence(self):
        class Similar(MockRetrieval):
            async def search(self, query, scope):
                return await super().search(QUESTION, scope)
        await self.ask("另一道题", retrieval=Similar())
        self.assertEqual(self.actions.requests, [("insufficient_evidence", 2)])

    async def test_fabricated_citation_and_promise(self):
        class Faulty(MockModel):
            async def draft(self, context, evidence):
                return AnswerDraft(text="老师马上回复", claims={"承诺": [self.citation]})
        model = Faulty()
        for model.citation in ("invented", "demo-math-discriminant"):
            await self.ask(model=model)
        self.assertEqual(self.actions.requests, [("answer_verification_failed", 1)]*2)
        self.assertFalse(self.actions.published)

    async def test_transfer_failure(self):
        async def fail(*args):
            raise ProviderUnavailable()
        self.actions.create_teacher_handoff = fail
        result = await self.ask("未知题")
        self.assertEqual(result.status, "handoff_failed")
        self.assertIsNone(result.handoff_id)

    async def test_expired(self):
        await self.ask(deadline=asyncio.get_running_loop().time()-1)
        self.assertEqual(self.actions.requests, [("provider_unavailable", 0)])

    async def test_cancel_during_draft(self):
        entered = asyncio.Event()
        class Slow(MockModel):
            async def draft(self, context, evidence):
                entered.set()
                await asyncio.Event().wait()
            async def cancel(self, generation_id):
                self.cancelled = generation_id
        model = Slow()
        task = asyncio.create_task(self.ask(model=model))
        await asyncio.wait_for(entered.wait(), 3)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(model.cancelled, "g")
        self.assertFalse(self.actions.requests or self.actions.published)


class ProtocolTests(unittest.TestCase):
    def test_question_only_accepts_documented_response_modes(self):
        for mode in ("normal", "stream"):
            Question(message="题目", response_mode=mode, expected_revision=1)
        with self.assertRaises(ValidationError):
            Question(message="题目", response_mode="sync", expected_revision=1)
        with self.assertRaises(ValidationError):
            Question(message="题目", response_mode="normal", expected_revision=0)

    def test_teacher_reply_contract_bounds_input(self):
        TeacherReply(content="请补充题目", expected_revision=1)
        for content in ("   ", "x" * 8001):
            with self.assertRaises(ValidationError):
                TeacherReply(content=content, expected_revision=1)
