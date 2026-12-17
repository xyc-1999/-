import unittest
from unittest.mock import AsyncMock, patch
import test_course_agent as base
from app.agents.state import AgentDecision, GeneralDraft
from app.agents.verifier import VerificationResult
from app.agents.tools import ProviderUnavailable, InvalidProviderResponse
from app.providers.retrieval import SAMPLE


def review(action):
    ok = action == "PASS"
    return VerificationResult(action=action, passed=ok, correct=ok, complete=ok, relevant=True,
                              has_fabricated_source=False, has_unsupported_promise=False,
                              issues=[] if ok else ["核对推导"])


class Routing(unittest.IsolatedAsyncioTestCase):
    ask = base.AgentTests.ask

    def setUp(self):
        self.actions = base.Actions()
        self.model = base.MockModel()
        self.model.understand = AsyncMock(return_value=AgentDecision(
            intent="course", knowledge_dependency="independent", question_type="calculation"))
        self.model.draft_general = AsyncMock(return_value=GeneralDraft(text="4"))
        self.model.verify_general = AsyncMock(return_value=review("PASS"))

    async def test_false_teacher_request(self):
        self.model.understand.return_value = AgentDecision(intent="teacher", question_type="teacher_request")
        for q in ("老师，什么是导数？", "不想转接老师，2+2是什么？", "翻译 teacher"):
            self.assertEqual((await self.ask(q, self.model)).answer_kind, "general")
        self.assertFalse(self.actions.requests)

    async def test_material_limit(self):
        for count in (0, 1, 2):
            result = await self.ask("课本第32页例题", self.model, clarification_count=count)
            if count < 2:
                self.assertEqual(result.answer_kind, "clarify")
        self.assertEqual(self.actions.requests, [("clarification_exhausted", 2)])
        self.model.draft_general.assert_not_called()

    async def test_review_missing_and_terminal(self):
        self.model.verify_general.side_effect = [review("CLARIFY"), review("CLARIFY"), review("HANDOFF")]
        self.assertEqual((await self.ask("2+2", self.model)).answer_kind, "clarify")
        await self.ask("2+2", self.model, clarification_count=2)
        await self.ask("2+2", self.model)
        self.assertEqual(self.actions.requests, [("clarification_exhausted", 2), ("answer_verification_failed", 2)])

    async def test_citation_revision(self):
        self.model.verify = AsyncMock(side_effect=[review("REVISE"), review("PASS")])
        self.model.draft = AsyncMock(wraps=self.model.draft)
        result = await self.ask(base.QUESTION, self.model)
        self.assertEqual(result.evidence, (SAMPLE,))
        self.assertIn("核对推导", self.model.draft.await_args.args[-1])
        self.assertEqual(len(self.actions.published), 1)

    async def test_invalid_model(self):
        self.model.verify_general.side_effect = InvalidProviderResponse()
        self.assertEqual((await self.ask("2+2", self.model)).status, "failed")
        self.assertFalse(self.actions.requests or self.actions.published)

    async def test_retrieval_outage(self):
        source = base.MockRetrieval()
        source.search = AsyncMock(side_effect=ProviderUnavailable())
        self.assertEqual((await self.ask("2+2", self.model, source)).answer_kind, "general")
        self.assertEqual((await self.ask("课本第3页", self.model, source)).status, "failed")
        self.assertFalse(self.actions.requests)

    async def test_wrong_page_is_not_evidence(self):
        from dataclasses import replace
        source = base.MockRetrieval()
        source.search = AsyncMock(return_value=[replace(SAMPLE, page=31)])
        source.assess = AsyncMock(return_value="pass")
        result = await self.ask("请解释教材第32页的例题", self.model, source)
        self.assertEqual(result.answer_kind, "clarify")
        source.assess.assert_not_called()

    async def test_worker_timeout(self):
        from app.workers import runner
        job = dict(session_id="s", revision=1, generation_id="g", assistant_message_id="m", id="j", attempt=0)
        with patch.object(runner, "execute", AsyncMock()), patch.object(runner, "transfer", AsyncMock()) as transfer, \
                patch.object(runner, "event", AsyncMock()) as event:
            await runner.fail_job(None, job, dict(owner_id="u", id="s"), "task_timeout")
            transfer.assert_not_awaited()
            self.assertEqual(event.await_args.args[2], "generation.failed")

    async def test_contextual_examples(self):
        from app.providers.llm_model import SiliconFlowModel
        model = SiliconFlowModel({"MODEL_API_KEY":"test","LLM_CHAT_MODEL":"test",
                                  "MODEL_BASE_URL":"https://api.siliconflow.cn/v1"})
        model.ask = AsyncMock(side_effect=[GeneralDraft(text="比喻和拟人举例"),review("PASS")])
        source = base.MockRetrieval()
        source.search = AsyncMock(return_value=[])
        turns = (("user","怎样区分比喻和拟人？"),("assistant","拟人赋予事物人的特征。"))
        result = await self.ask("能举个例子吗？",model,source,history=(turns[0][1],),conversation=turns)
        self.assertEqual(result.answer_kind,"general")
        self.assertIn("比喻和拟人",source.search.await_args_list[0].args[0])
        for call in model.ask.await_args_list:
            self.assertIn("比喻和拟人",call.args[2]["question"])
            self.assertEqual(call.args[2]["history"][-1],dict(role="assistant",content=turns[-1][1]))
        self.assertEqual((await self.ask("能举个例子吗？", model)).answer_kind,"clarify")

    async def test_method_or_missing_problem(self):
        from app.agents.policy import concept_request
        from types import SimpleNamespace
        ctx = SimpleNamespace(question="如何求解一元二次不等式",history=(),clarification_count=0)
        self.assertEqual(concept_request(ctx).question_type,"explanation")
        ctx.question = "如何求解这道不等式"
        self.assertIsNone(concept_request(ctx))

    async def test_history_budget(self):
        from app.workers import runner
        with patch.object(runner, "rows", AsyncMock(return_value=[
            dict(role="teacher", content="上一轮回复"),dict(role="user",content="问题")])):
            result = await runner.load_conversation(None,dict(user_message_id="u",session_id="s",revision=2))
        self.assertEqual(result,(("user","问题"),("teacher","上一轮回复")))

    async def test_broken_formula_is_not_published(self):
        self.model.draft_general.side_effect = [GeneralDraft(text="y=\frac{8}{2}"), GeneralDraft(text="4")]
        result = await self.ask("8/2", self.model)
        self.assertEqual(result.message, "4")
        self.assertEqual(len(self.actions.published), 1)

    async def test_complete_equation_after_clarification(self):
        from app.providers.llm_model import SiliconFlowModel
        model = SiliconFlowModel({"MODEL_API_KEY": "test", "LLM_CHAT_MODEL": "test",
                                  "MODEL_BASE_URL": "https://api.siliconflow.cn/v1"})
        source = base.MockRetrieval()
        source.search = AsyncMock(return_value=[])
        model.ask = AsyncMock(side_effect=[GeneralDraft(text="2x=4，x=2，代入得 2×2+1=5。"), review("PASS")])
        result = await self.ask("2x+1=5 x等于多少", model, source, clarification_count=2,
                                history=("教材第32页", "能给一道例题加以证明你的回答吗？"))
        self.assertEqual(result.answer_kind, "general")
        self.assertIn("x=2", result.message)
        for call in model.ask.await_args_list:
            payload = call.args[2]
            self.assertIn("2x+1=5", payload["question"])
            self.assertEqual((payload["history"], payload["clarification_count"]), ([], 0))
        self.assertFalse(self.actions.requests)

    def test_linear_boundaries(self):
        from app.agents.policy import linear_equation, follow_up, topic
        for question in ("3y − 2 ＝ 7，求y的值", "x+3=2x-5", "2x+1=5 x等于多少"):
            self.assertTrue(linear_equation(question))
        for question in ("2x+1=", "2x+y=5", "2x+1=5 y等于多少", "按教材解2x+1=5", "x=2 3", "x=2且x>3"):
            self.assertIsNone(linear_equation(question))
        follow = "能给一道例题加以证明你的回答吗？"
        self.assertTrue(follow_up(follow))
        self.assertEqual(topic(("如何理解一元二次方程的判别式？", follow)), "如何理解一元二次方程的判别式？")

    def live_adapter(self):
        from app.providers.llm_model import SiliconFlowModel
        model = SiliconFlowModel({"MODEL_API_KEY": "test", "LLM_CHAT_MODEL": "test",
                                  "MODEL_BASE_URL": "https://api.siliconflow.cn/v1"})
        model.ask = AsyncMock(side_effect=AssertionError("禁止外部调用"))
        model.draft_general = AsyncMock(return_value=GeneralDraft(text="模拟讲解"))
        model.verify_general = AsyncMock(return_value=review("PASS"))
        return model

    async def test_switch_subject_after_two_clarifications(self):
        for subject, q in [
            ("english", "一般过去时怎么用？"), ("english", "改错：He go to school."),
            ("chinese", "怎样区分比喻和拟人？"), ("math", "如何求解一元二次不等式"),
            ("chemistry", "配平化学方程式：Fe + O2 → Fe3O4"), ("biology", "光合作用的过程是什么？"),
            ("physics", "解释浮力的原理"), ("history", "工业革命的影响是什么？"),
            ("geography", "季风的成因是什么？")]:
            with self.subTest(q=q):
                model = self.live_adapter()
                result = await self.ask(q, model, history=("教材第32页",), clarification_count=2,
                                        subject_scope=(subject,))
                self.assertEqual(result.answer_kind, "general")
                ctx = model.verify_general.await_args.args[0]
                self.assertEqual((ctx.history, ctx.clarification_count), ((), 0))
        self.assertFalse(self.actions.requests)

    async def test_thanks_does_not_become_topic(self):
        model = self.live_adapter()
        source = base.MockRetrieval()
        source.search = AsyncMock(return_value=[])
        await self.ask("能举个例子吗？", model, source, history=("什么是导数", "谢谢"))
        self.assertIn("导数", source.search.await_args_list[0].args[0])

    async def test_semantic_switch_and_supplement(self):
        model = self.live_adapter()
        model.ask.side_effect = [
            AgentDecision(intent="course", relation="supplement", question_type="grammar", query="改为否定句"),
            AgentDecision(intent="course", relation="new", question_type="explanation", query="时区")]
        await self.ask("She likes apples.", model, history=("改为否定句",), clarification_count=1)
        self.assertEqual(model.draft_general.await_args.args[0].history, ("改为否定句",))
        await self.ask("伦敦和北京为什么有时差？", model, history=("教材第32页",), clarification_count=2)
        self.assertEqual(model.draft_general.await_args.args[0].history, ())

    async def test_page_before_cap(self):
        from dataclasses import replace
        source = base.MockRetrieval()
        source.search = AsyncMock(return_value=[replace(SAMPLE, page=i, chunk_id=str(i)) for i in range(27,33)])
        source.assess = AsyncMock(return_value="insufficient_evidence")
        await self.ask("教材第32页的例题", self.model, source)
        self.assertEqual([x.page for x in source.assess.await_args.args[1]], [32])

    async def test_material_followup_cannot_become_general(self):
        model = self.live_adapter()
        model.ask.side_effect = [AgentDecision(intent="course", relation="new", question_type="explanation")]
        result = await self.ask("能举个例子吗？", model, history=("请按教材第32页讲解", "谢谢"), clarification_count=1)
        self.assertEqual(result.answer_kind, "clarify")
        model.draft_general.assert_not_awaited()
