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
            self.assertEqual(result.answer_kind, "clarify")
        self.assertFalse(self.actions.requests)

    async def test_unrelated_evidence(self):
        class Similar(MockRetrieval):
            async def search(self, query, scope):
                return await super().search(QUESTION, scope)
        await self.ask("另一道题", retrieval=Similar())
        self.assertEqual(self.actions.published[-1][0].answer_kind, "clarify")

    async def test_fabricated_citation_and_promise(self):
        class Faulty(MockModel):
            async def draft(self, context, evidence, previous=""):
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
        result = await self.ask("转老师")
        self.assertEqual(result.status, "handoff_failed")
        self.assertIsNone(result.handoff_id)

    async def test_expired(self):
        result = await self.ask(deadline=asyncio.get_running_loop().time()-1)
        self.assertEqual(result.status, "failed")
        self.assertFalse(self.actions.requests)

    async def test_cancel_during_draft(self):
        entered = asyncio.Event()
        class Slow(MockModel):
            async def draft(self, context, evidence, previous=""):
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

    async def test_rate_limited_returns_failed_cleanly(self):
        import inspect
        from app.agents.tools import RateLimited

        self.assertNotIn("retry_budget_remaining", inspect.signature(CourseAgent.run).parameters)

        class Limited(MockModel):
            async def understand(self, context):
                raise RateLimited()

        result = await self.ask(model=Limited())
        self.assertEqual(result.status, "failed")
        self.assertFalse(self.actions.requests or self.actions.published)

    async def test_custom_openai_compatible_base_urls(self):
        import os
        from unittest.mock import AsyncMock, MagicMock, patch
        import httpx
        from app.providers.llm_model import DEFAULT_OPENAI_BASE_URL, SiliconFlowModel

        default_model = SiliconFlowModel({"MODEL_API_KEY": "k", "LLM_CHAT_MODEL": "m"})
        self.assertEqual(default_model.base, DEFAULT_OPENAI_BASE_URL)
        for custom, expected in (
            ("http://127.0.0.1:8000/v1/", "http://127.0.0.1:8000/v1"),
            ("https://api.openai.com/v1", "https://api.openai.com/v1"),
        ):
            m = SiliconFlowModel({"MODEL_API_KEY": "k", "LLM_CHAT_MODEL": "m", "MODEL_BASE_URL": custom})
            self.assertEqual(m.base, expected)
        for bad in ("", "ftp://example.com/v1", "not-a-url"):
            with self.assertRaises(RuntimeError):
                SiliconFlowModel({"MODEL_API_KEY": "k", "LLM_CHAT_MODEL": "m", "MODEL_BASE_URL": bad})

        env_defaults = {
            "MILVUS_COLLECTION": "c",
            "EMBEDDING_SPACE_VERSION": "s",
            "KB_CHUNKING_VERSION": "r",
            "EMBEDDING_DIMENSION": "4",
            "EMBEDDING_BATCH_SIZE": "16",
            "MILVUS_REQUEST_TIMEOUT_SECONDS": "5",
            "TOP_K_VECTOR_RETRIEVAL": "5",
            "EMBEDDING_MODEL": "m",
            "KB_CHUNK_SIZE": "500",
            "KB_CHUNK_OVERLAP": "50",
            "VECTOR_METRIC": "COSINE",
            "EMBEDDING_REQUEST_TIMEOUT_SECONDS": "5",
            "EMBEDDING_API_KEY": "k",
            "EMBEDDING_BASE_URL": "http://127.0.0.1:8001/v1/",
        }
        with patch.dict(os.environ, env_defaults):
            from app.providers import vectors

            fake_resp = MagicMock()
            fake_resp.raise_for_status = MagicMock()
            fake_resp.json.return_value = {"data": [{"index": 0, "embedding": [0.1] * vectors.dim}]}
            fake_client = MagicMock()
            fake_client.post = AsyncMock(return_value=fake_resp)
            fake_client.__aenter__ = AsyncMock(return_value=fake_client)
            fake_client.__aexit__ = AsyncMock(return_value=False)

            with patch.dict(vectors.env, {"EMBEDDING_API_KEY": "k", "EMBEDDING_BASE_URL": "http://127.0.0.1:8001/v1/"}), \
                    patch.object(httpx, "AsyncClient", return_value=fake_client):
                result = await vectors.embed(["hi"])
            self.assertEqual(len(result), 1)
            self.assertEqual(len(result[0]), vectors.dim)
            self.assertEqual(fake_client.post.await_args.args[0], "http://127.0.0.1:8001/v1/embeddings")

            with patch.dict(vectors.env, {"EMBEDDING_API_KEY": "k", "EMBEDDING_BASE_URL": "ftp://bad"}):
                with self.assertRaisesRegex(ValueError, "EMBEDDING_CONFIG"):
                    await vectors.embed(["hi"])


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

    def test_subject_ids_supports_nine_subjects(self):
        from app.protocol import MAX_SUBJECT_IDS
        from app.routes.sessions import Settings

        nine = ["math", "chinese", "english", "physics", "chemistry", "biology", "history", "geography", "politics"]
        q = Question(message="综合题", response_mode="normal", expected_revision=1, subject_ids=nine)
        self.assertEqual(len(q.subject_ids), 9)
        s = Settings(subject_ids=nine)
        self.assertEqual(len(s.subject_ids), 9)

        too_many = [f"s{i}" for i in range(MAX_SUBJECT_IDS + 1)]
        with self.assertRaises(ValidationError):
            Question(message="综合题", response_mode="normal", expected_revision=1, subject_ids=too_many)
        with self.assertRaises(ValidationError):
            Settings(subject_ids=too_many)
