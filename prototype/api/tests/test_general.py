from app.agents.state import AgentDecision, GeneralDraft
from app.providers.retrieval import SAMPLE
from unittest.mock import AsyncMock
import unittest
import test_course_agent as base


class GeneralTests(unittest.IsolatedAsyncioTestCase):
    ask = base.AgentTests.ask

    def setUp(self):
        self.actions = base.Actions()
        self.model = base.MockModel()
        self.model.understand = AsyncMock(return_value=AgentDecision(intent="course", general=True))
        self.model.draft_general = AsyncMock(return_value=GeneralDraft(text="三角形面积等于底乘对应的高除以二。"))
        self.model.verify_general = AsyncMock(return_value=True)

    async def test_general_without_citations(self):
        result = await self.ask("三角形面积公式是什么", self.model)
        self.assertEqual((result.answer_kind, result.evidence), ("general", ()))
        self.assertFalse(self.actions.requests)

    async def test_specific(self):
        for q in ("第 4 页讲什么", "我们班的作业是什么", "课本原文是什么"):
            result = await self.ask(q, self.model)
            if "班" not in q:
                self.assertEqual(result.answer_kind, "clarify")
        result = await self.ask("那下一题呢", self.model, history=("课本第3页",))
        self.assertEqual(result.answer_kind, "clarify")
        self.assertEqual(len(self.actions.requests), 1)
        self.model.draft_general.assert_not_awaited()

    async def test_missing_question(self):
        result = await self.ask("这题怎么做？", self.model)
        self.assertEqual(result.answer_kind, "clarify")
        self.model.understand.assert_not_awaited()

    async def test_school(self):
        await self.ask("我们学校明天几点放学？", self.model)
        self.model.understand.assert_not_awaited()
        self.assertEqual(self.actions.requests, [("school_information", 0)])

    async def test_translation_is_course(self):
        from app.providers.llm_model import SiliconFlowModel
        model = SiliconFlowModel({"MODEL_API_KEY": "test", "MODEL_BASE_URL": "https://api.siliconflow.cn/v1",
                                  "LLM_CHAT_MODEL": "test"})
        model.ask = AsyncMock(side_effect=AssertionError("无需额外的意图分类"))
        model.draft_general = AsyncMock(return_value=GeneralDraft(text="我是老师。规范写法是 I am a teacher."))
        model.verify_general = AsyncMock(return_value=True)
        for q in ("i am teacher怎么翻译", "请翻译 I am a teacher.", "teacher是什么意思？"):
            result = await self.ask(q, model, subject_scope=("english",))
            self.assertEqual(result.answer_kind, "general")
        self.assertFalse(self.actions.requests)

    async def test_manual(self):
        await self.ask("请转接老师", self.model)
        self.model.understand.assert_not_awaited()
        self.assertEqual(self.actions.requests, [("student_requested", 0)])

    async def test_textbook_first(self):
        result = await self.ask(base.QUESTION, self.model)
        self.assertEqual(result.answer_kind, "textbook")
        self.model.draft_general.assert_not_awaited()

    async def test_conflict(self):
        retrieval = base.MockRetrieval()
        retrieval.assess = AsyncMock(return_value="conflicting_evidence")
        await self.ask(base.QUESTION, self.model, retrieval)
        self.assertEqual(self.actions.requests, [("conflicting_evidence", 1)])
        self.model.draft_general.assert_not_awaited()

    async def test_insufficient(self):
        retrieval = base.MockRetrieval()
        retrieval.search = AsyncMock(return_value=[SAMPLE])
        result = await self.ask("三角形面积公式", self.model, retrieval)
        self.assertEqual(retrieval.search.await_count, 2)
        self.assertEqual((result.answer_kind, result.evidence), ("general", ()))

    async def test_correction(self):
        self.model.draft_general.side_effect = [GeneralDraft(text="教材第5页"), GeneralDraft(text="4")]
        result = await self.ask("2+2", self.model)
        self.assertEqual(result.message, "4")
        self.assertEqual(len(self.actions.published), 1)
        self.model.verify_general.assert_awaited_once()

    async def test_stop_after_rejection(self):
        self.model.verify_general.return_value = False
        await self.ask("三角形面积公式", self.model)
        self.assertEqual(self.model.verify_general.await_count, 2)
        self.assertEqual(self.actions.requests, [("answer_verification_failed", 2)])
        self.assertFalse(self.actions.published)
