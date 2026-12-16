import unittest
from unittest.mock import AsyncMock
import test_course_agent as base
from app.agents.state import AgentDecision, GeneralDraft
from app.agents.verifier import VerificationResult, can_publish
from app.services.model_retry import RetryBudget, RequestFailure
from app.agents.tools import InvalidProviderResponse
from app.services.textbook import clean_table
from app.providers.retrieval import SAMPLE


class Regression(unittest.IsolatedAsyncioTestCase):
    ask = base.AgentTests.ask

    def setUp(self):
        self.actions = base.Actions()
        self.model = base.MockModel()
        self.model.understand = AsyncMock(return_value=AgentDecision(intent="course", general=False))
        self.model.draft_general = AsyncMock(return_value=GeneralDraft(text="归纳基础和归纳步骤"))
        self.model.verify_general = AsyncMock(return_value=True)

    async def test_clear_comparison(self):
        self.model.understand.return_value = AgentDecision(intent="clarify",question_type="comparison")
        self.assertEqual((await self.ask("如何区分比喻和拟人？",self.model)).answer_kind,"general")

    async def test_concept_without_classifier(self):
        from app.agents.policy import concept_request
        from types import SimpleNamespace
        ctx=SimpleNamespace(question="解释数学归纳法的定义",history=(),clarification_count=0)
        self.assertEqual(concept_request(ctx).query,"数学归纳法 定义")
        ctx.question="解释教材第35页的定义"
        self.assertIsNone(concept_request(ctx))

    async def test_definition(self):
        for q in ("解释数学归纳法的定义", "导数的几何意义是什么？", "怎样区分比喻和拟人？"):
            result = await self.ask(q, self.model)
            self.assertEqual(result.answer_kind, "general")

    async def test_specific_overrides_pattern(self):
        for q in ("教材第35页的定义是什么", "我校最新通知是什么", "我的考试成绩是什么"):
            await self.ask(q, self.model)
        self.model.draft_general.assert_not_called()

    async def test_merge(self):
        retrieval = base.MockRetrieval()
        retrieval.search = AsyncMock(side_effect=[[SAMPLE], []])
        retrieval.assess = AsyncMock(return_value="insufficient_evidence")
        result = await self.ask("解释数学归纳法的定义", self.model, retrieval)
        self.assertEqual(result.answer_kind, "general")
        self.assertNotEqual(*[x.args[0] for x in retrieval.search.await_args_list])
        self.assertEqual(retrieval.assess.await_args.args[1], (SAMPLE,))
        self.assertFalse(result.evidence)

    async def test_issues(self):
        bad = VerificationResult(action="PASS", passed=True, correct=True, complete=False, relevant=True,
            has_fabricated_source=False, has_unsupported_promise=False, issues=["缺少归纳基础"])
        self.assertFalse(can_publish(bad))
        self.model.verify_general.side_effect=[bad, True]
        await self.ask("解释数学归纳法的定义", self.model)
        self.assertIn("缺少归纳基础", self.model.draft_general.await_args.args[1])

    async def test_retry(self):
        budget = RetryBudget({"MODEL_RETRY_BASE_SECONDS":0})
        request = AsyncMock(side_effect=[RequestFailure("http_503", True),1,2,InvalidProviderResponse(),3])
        for value in (1,2,3):
            self.assertEqual(await budget.call("review",request),value)
        self.assertEqual(budget.left,0)
        with self.assertRaises(RequestFailure):
            await budget.call("review",AsyncMock(side_effect=RequestFailure("http_503",True)))

    async def test_permanent(self):
        budget = RetryBudget({})
        with self.assertRaises(RequestFailure):
            await budget.call("review",AsyncMock(side_effect=RequestFailure("http_403",False)))
        self.assertEqual(budget.left,2)

    def test_table(self):
        text = clean_table("<table><tr><td>公式</td><td>x<sup>2</sup> &lt; 4</td></tr></table>")
        self.assertEqual(text,"公式 | x^{2} < 4")
