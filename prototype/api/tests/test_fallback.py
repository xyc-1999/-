import unittest
from unittest.mock import AsyncMock

import test_course_agent as base
from test_routing import review
from app.agents.state import GeneralDraft
from app.agents.tools import InvalidProviderResponse, ProviderTimeout
from app.agents.verifier import VerificationResult
from app.providers.llm_model import Answer, SiliconFlowModel, parse_output
from app.agents.fallback import local_candidate


class FallbackTests(unittest.IsolatedAsyncioTestCase):
    ask = base.AgentTests.ask

    def setUp(self):
        self.actions = base.Actions()
        self.model = SiliconFlowModel(dict(MODEL_API_KEY="test", LLM_CHAT_MODEL="test",
                                          MODEL_BASE_URL="https://api.siliconflow.cn/v1"))

    def test_render(self):
        result = parse_output('```json\n{"answer":"解释","steps":["依据"],"example":"举例","sources":[1]}\n```', Answer)
        self.assertEqual(result.sources, [1])
        self.assertIn("1. 依据", result.answer)
        self.assertIn("举例", result.answer)
        self.assertEqual(parse_output('{"text":"简答"}', GeneralDraft).text, "简答")

    def test_bad_payload(self):
        for schema, raw in [(Answer, '{"answer":"解释"}'), (GeneralDraft, '{"text":" "}'),
                            (GeneralDraft, '{"text":"答案","steps":"错误类型"}'),
                            (VerificationResult, '{"passed":true}'), (GeneralDraft, '[]')]:
            with self.assertRaises(ValueError):
                parse_output(raw, schema)

    async def test_review_local_answer(self):
        self.model.ask = AsyncMock(side_effect=[InvalidProviderResponse(), review("PASS")])
        result = await self.ask("2x+1=5 x等于多少", self.model)
        self.assertIn("x = 2", result.message)
        self.assertEqual(self.model.ask.await_args.args[2]["answer"], result.message)

    async def test_no_review_no_publish(self):
        self.model.ask = AsyncMock(side_effect=[InvalidProviderResponse(), ProviderTimeout()])
        result = await self.ask("一般过去时怎么用？", self.model)
        self.assertEqual(result.status, "failed")
        self.assertFalse(self.actions.published or self.actions.requests)

    async def test_classification_failure(self):
        self.model.ask = AsyncMock(side_effect=InvalidProviderResponse())
        result = await self.ask("请翻译", self.model)
        self.assertEqual(result.answer_kind, "clarify")
        result = await self.ask("介绍教材第32页", self.model)
        self.assertEqual(result.status, "failed")

    def test_scope(self):
        for q in ("按教材区分比喻和拟人", "0x=4", "配平 Fe+O2=FeO"):
            self.assertIsNone(local_candidate(q))
        self.assertIn("3Fe", local_candidate("配平 Fe+O2=Fe3O4"))
        self.assertIn("拟人", local_candidate("怎样区分比喻和拟人？"))
