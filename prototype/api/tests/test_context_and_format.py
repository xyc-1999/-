"""上下文保持、原生多轮 messages 与 Agent 结构化输出解析测试。"""
import json
import unittest
from unittest.mock import AsyncMock, patch

import test_course_agent as base
from test_routing import review
from app.agents.policy import has_followup_cue
from app.agents.state import AgentDecision, GeneralDraft
from app.agents.verifier import VerificationResult, can_publish
from app.providers.llm_model import Answer, SiliconFlowModel, parse_output
from app.workers import runner


class ContextAndFormatTests(unittest.IsolatedAsyncioTestCase):
    ask = base.AgentTests.ask

    def setUp(self):
        self.actions = base.Actions()
        self.model = SiliconFlowModel({
            "MODEL_API_KEY": "test",
            "LLM_CHAT_MODEL": "test",
            "MODEL_BASE_URL": "https://api.siliconflow.cn/v1",
        })

    def test_followup_cue_boundaries(self):
        for q in (
            "第二步系数 2 怎么来的？",
            "那如果判别式小于 0 呢？",
            "把刚才的题改成减号呢",
            "我算出的是 3，对吗？",
            "没听懂，能再讲一遍吗？",
            "为什么不能直接约分？",
            "再出两道类似的题",
            "你上面写的公式是什么意思",
        ):
            with self.subTest(followup=q):
                self.assertTrue(has_followup_cue(q))
        for q in (
            "一般过去时怎么用？",
            "改错：He go to school.",
            "怎样区分比喻和拟人？",
            "伦敦和北京为什么有时差？",
            "2x+1=5 x等于多少",
            "光合作用的过程是什么？",
            "i am teacher怎么翻译",
        ):
            with self.subTest(standalone=q):
                self.assertFalse(has_followup_cue(q))

    async def test_followup_not_wiped_when_model_says_new(self):
        turns = (
            ("user", "解方程 2x + 4 = 10"),
            ("assistant", "第一步移项得 2x = 6，第二步除以 2 得 x = 3。"),
        )
        self.model.ask = AsyncMock(side_effect=[
            AgentDecision(
                intent="course",
                relation="new",  # 模拟小模型误判为新题
                question_type="explanation",
                knowledge_dependency="independent",
                standalone_question="解方程 2x + 4 = 10 时，第二步为什么除以 2？",
                query="",
            ),
            GeneralDraft(text="因为 x 前面的系数是 2，两边同时除以 2 才能得到 x = 3。"),
            review("PASS"),
        ])
        source = base.MockRetrieval()
        source.search = AsyncMock(return_value=[])
        result = await self.ask(
            "第二步为什么除以2？",
            self.model,
            source,
            history=(turns[0][1],),
            conversation=turns,
        )
        self.assertEqual(result.answer_kind, "general")
        # 确认检索使用了 standalone_question 而非裸追问
        self.assertIn("2x + 4 = 10", source.search.await_args_list[0].args[0])
        # 确认 draft_general 与 verify_general 都保留了完整上下文
        draft_payload = self.model.ask.await_args_list[1].args[2]
        self.assertEqual(len(draft_payload["history"]), 2)
        self.assertEqual(draft_payload["history"][1]["content"], turns[1][1])
        self.assertIn("2x + 4 = 10", draft_payload["standalone_question"])

    def test_build_native_messages_and_teacher_role(self):
        data = {
            "question": "这一步没懂",
            "standalone_question": "勾股定理推导中为什么可以这样平方？",
            "history": [
                {"role": "user", "content": "勾股定理怎么证明？"},
                {"role": "assistant", "content": "可以用面积法。"},
                {"role": "teacher", "content": "注意直角边 a 和 b。"},
                {"role": "user", "content": "   "},
            ],
            "subject_scope": ("math",),
            "clarification_count": 0,
        }
        msgs = self.model._build_messages("分类指令", data)
        self.assertEqual([m["role"] for m in msgs], ["system", "user", "assistant", "assistant", "user"])
        self.assertTrue(msgs[3]["content"].startswith("【教师回复】"))
        final_body = json.loads(msgs[-1]["content"])
        self.assertNotIn("history", final_body)
        self.assertEqual(final_body["question"], "这一步没懂")
        self.assertEqual(final_body["standalone_question"], "勾股定理推导中为什么可以这样平方？")

    async def test_load_conversation_evicts_whole_message_and_keeps_tail(self):
        long_answer = "开头说明" * 400 + "中间冗余" * 400 + "最终结论：x = 42"
        older = "很久以前的问题"
        with patch.object(runner, "rows", AsyncMock(return_value=[
            {"role": "assistant", "content": long_answer},
            {"role": "user", "content": older},
        ])), patch.dict(runner.env, {"MEMORY_MAX_CHARS": "2002", "MEMORY_PER_MESSAGE_CHARS": "2000"}):
            result = await runner.load_conversation(
                None, {"user_message_id": "u", "session_id": "s", "revision": 1}
            )
        # 预算不足以放下整条旧消息，应整条淘汰而非截成碎片段
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][0], "assistant")
        self.assertLessEqual(len(result[0][1]), 2000)
        self.assertTrue(result[0][1].startswith("开头说明"))
        self.assertTrue(result[0][1].endswith("最终结论：x = 42"))

    def test_parse_output_resilience(self):
        # 前后带废话 + 多余字段 + 枚举大小写 + null 列表
        raw = '好的，结果如下：\n{"intent":"COURSE","relation":"Follow_Up","missing_conditions":null,"extra_note":"ignore","standalone_question":"什么是质数？"}\n请查收。'
        decision = parse_output(raw, AgentDecision)
        self.assertEqual(decision.intent, "course")
        self.assertEqual(decision.relation, "follow_up")
        self.assertEqual(decision.missing_conditions, [])
        self.assertEqual(decision.standalone_question, "什么是质数？")

        # 字符串数字 sources + 统一 text/answer 键名 + 空 steps 不强加 **结论**
        ans = parse_output('{"text":"简短回答","steps":[],"example":"","sources":["1"]}', Answer)
        self.assertEqual(ans.answer, "简短回答")
        self.assertEqual(ans.sources, [1])

        # 非法 LaTeX 单反斜杠修复
        draft = parse_output(r'{"text":"当 \alpha = 30^\circ 时"}', GeneralDraft)
        self.assertIn(r"\alpha", draft.text)

        # VerificationResult 大小写与空白 issues 清理
        vr = parse_output(
            '{"action":"pass","passed":true,"correct":true,"complete":true,"relevant":true,'
            '"has_fabricated_source":false,"has_unsupported_promise":false,"issues":["  "],"debug":1}',
            VerificationResult,
        )
        self.assertTrue(can_publish(vr))

    async def test_unsupported_does_not_false_positive_on_probability(self):
        self.model.understand = AsyncMock(return_value=AgentDecision(
            intent="course", question_type="definition", knowledge_dependency="independent",
        ))
        self.model.draft_general = AsyncMock(return_value=GeneralDraft(
            text="掷骰子得到 6 点是一个不确定事件（随机事件）。"
        ))
        self.model.verify_general = AsyncMock(return_value=review("PASS"))
        result = await self.ask("掷骰子是什么事件？", self.model)
        self.assertEqual(result.answer_kind, "general")
        self.assertIn("不确定事件", result.message)
