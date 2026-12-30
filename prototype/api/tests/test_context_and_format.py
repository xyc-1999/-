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
            "它和完全归纳法有什么区别？",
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

    def test_contradictory_clarification_decision(self):
        from app.agents.policy import classify
        from app.agents.state import DialogueContext

        context = DialogueContext("s", 1, "g", "它和完全归纳法有什么区别？", ("math",), 100, "t",
                                  history=("数学归纳法的一般步骤是什么？",))
        decision = AgentDecision(intent="clarify", relation="follow_up", question_type="definition",
                                 can_answer_independently=True, suggested_action="general_answer",
                                 knowledge_dependency="preferred")
        self.assertEqual(classify(context, decision).intent, "course")
        missing = decision.model_copy(update={"missing_conditions": ["原句"]})
        self.assertEqual(classify(context, missing).intent, "clarify")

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

    async def test_complete_question_not_blocked_by_false_clarify(self):
        # 模型把完整问题误判成 clarify 且无 missing_conditions 时，应放行检索并可走通用解答
        self.model.understand = AsyncMock(return_value=AgentDecision(
            intent="clarify", question_type="explanation", suggested_action="clarify",
            knowledge_dependency="unknown", can_answer_independently=None,
        ))
        self.model.draft_general = AsyncMock(return_value=GeneralDraft(
            text="贝尔不等式实验通常由纠缠光子源、偏振分析器和符合计数器组成。"
        ))
        self.model.verify_general = AsyncMock(return_value=review("PASS"))
        source = base.MockRetrieval()
        source.search = AsyncMock(return_value=[])
        result = await self.ask("请详细讲解量子纠缠的贝尔不等式实验装置。", self.model, source)
        self.assertEqual(result.answer_kind, "general")
        self.assertEqual(source.search.await_count, 2)

    async def test_independent_general_skips_retrieval(self):
        # 模型明确判定 independent + general_answer 时，可直接跳过检索
        self.model.understand = AsyncMock(return_value=AgentDecision(
            intent="course", question_type="explanation",
            suggested_action="general_answer", knowledge_dependency="independent",
            can_answer_independently=True,
        ))
        self.model.draft_general = AsyncMock(return_value=GeneralDraft(
            text="贝尔不等式用于检验量子力学与局域隐变量理论的差异。"
        ))
        self.model.verify_general = AsyncMock(return_value=review("PASS"))
        source = base.MockRetrieval()
        source.search = AsyncMock(return_value=[])
        result = await self.ask("请详细讲解量子纠缠的贝尔不等式实验装置。", self.model, source)
        self.assertEqual(result.answer_kind, "general")
        source.search.assert_not_awaited()

    def test_verifier_messages_isolated_and_payload_defaults(self):
        from app.providers.llm_model import Assessment
        # Assessment / VerificationResult 不回放多轮对话角色，防止评审模型误续聊
        msgs = self.model._build_messages("评审指令", {
            "question": "q", "history": [{"role": "user", "content": "hi"}], "answer": "ans",
        }, VerificationResult)
        self.assertEqual([m["role"] for m in msgs], ["system", "user"])
        self.assertEqual(msgs[0]["content"], "评审指令")
        # 嵌套包裹与仅给 action+issues 的精简审核对象可安全解析
        vr = parse_output('{"review":{"action":"PASS","issues":[]}}', VerificationResult)
        self.assertTrue(can_publish(vr))
        vr2 = parse_output('{"verdict":"REVISE","issues":["漏了验算"]}', VerificationResult)
        self.assertFalse(can_publish(vr2))
        self.assertEqual(vr2.action, "REVISE")
        self.assertEqual(vr2.issues, ["漏了验算"])
        # Assessment 也使用独立评审消息结构
        amsgs = self.model._build_messages("证据判断", {"question": "q", "history": [{"role": "user", "content": "hi"}]}, Assessment)
        self.assertEqual([m["role"] for m in amsgs], ["system", "user"])

    async def test_dynamic_clarify_lists_missing_conditions(self):
        self.model.understand = AsyncMock(return_value=AgentDecision(
            intent="clarify", question_type="calculation", missing_conditions=["圆的半径", "圆心角"],
        ))
        result = await self.ask("求这个扇形的面积", self.model)
        self.assertEqual(result.answer_kind, "clarify")
        self.assertIn("圆的半径", result.message)
        self.assertIn("圆心角", result.message)


    def test_material_anchor_does_not_misjudge_general_usage(self):
        from app.agents.policy import MATERIAL
        # 「文言文中」「诗文中」等通用用法不应触发资料依赖
        for q in ("文言文中之的用法有哪些", "古诗词中的常见意象", "英语中现在完成时的用法"):
            with self.subTest(general=q):
                self.assertIsNone(MATERIAL.search(q))
        # 真正指向具体文本/段落的词仍应触发资料依赖
        for q in ("课文中作者表达了什么", "原文中的句子", "本文的中心思想", "这段的作用"):
            with self.subTest(anchor=q):
                self.assertIsNotNone(MATERIAL.search(q))

    async def test_old_session_history_does_not_force_clarify_on_independent_question(self):
        history = ("请结合课本例题讲解一下",)
        conversation = (
            ("user", "请结合课本例题讲解一下"),
            ("assistant", "请补充题干和已知条件。如需按教材讲解，请附上相关原文。"),
        )
        cases = (
            (
                "required_with_explanation",
                AgentDecision(
                    intent="course",
                    relation="new",
                    question_type="explanation",
                    knowledge_dependency="required",
                    can_answer_independently=False,
                    suggested_action="retrieve",
                    query="贝尔不等式 实验装置",
                ),
                0,
            ),
            (
                "unknown_relation_with_textbook",
                AgentDecision(
                    intent="course",
                    relation="unknown",
                    question_type="textbook",
                    knowledge_dependency="required",
                    can_answer_independently=False,
                    suggested_action="retrieve",
                    query="贝尔不等式 实验装置",
                ),
                1,
            ),
        )
        for name, decision, clarify_count in cases:
            with self.subTest(case=name):
                self.actions = base.Actions()
                self.model.understand = AsyncMock(return_value=decision)
                self.model.draft_general = AsyncMock(return_value=GeneralDraft(
                    text="贝尔不等式实验通常由纠缠光子源、偏振分析器和符合计数器组成。"
                ))
                self.model.verify_general = AsyncMock(return_value=review("PASS"))
                source = base.MockRetrieval()
                source.search = AsyncMock(return_value=[])
                result = await self.ask(
                    "请详细讲解量子纠缠的贝尔不等式实验装置。",
                    self.model,
                    source,
                    subject_scope=("english",),
                    history=history,
                    conversation=conversation,
                    clarification_count=clarify_count,
                )
                self.assertEqual(result.answer_kind, "general")
                self.assertEqual(self.actions.requests, [])

    def test_decide_answer_strategy_only_locks_clarify_with_material_anchor(self):
        from app.agents.policy import decide_answer_strategy
        from app.agents.state import DialogueContext

        old_history = ("请结合课本例题讲解一下",)
        ctx = DialogueContext(
            "s", 1, "g",
            "请详细讲解量子纠缠的贝尔不等式实验装置。",
            ("english",), 100, "t",
            history=old_history,
        )
        for qtype in ("explanation", "textbook", "unknown"):
            with self.subTest(polluted_qtype=qtype):
                decision = AgentDecision(
                    intent="course",
                    relation="unknown",
                    question_type=qtype,
                    knowledge_dependency="required",
                    can_answer_independently=False,
                    suggested_action="retrieve",
                )
                self.assertEqual(
                    decide_answer_strategy(ctx, decision, "no_matching_knowledge", True),
                    "general",
                )

        # 安全边界：真正命中材料锚点、追问继承、澄清补充、缺失条件或裸残缺短句必须仍返回 clarify
        boundary_cases = (
            (
                "current_material",
                DialogueContext("s", 1, "g", "请按课本第32页讲解贝尔不等式", ("math",), 100, "t"),
                AgentDecision(intent="course", question_type="explanation", knowledge_dependency="preferred"),
            ),
            (
                "followup_inherits_material",
                DialogueContext("s", 1, "g", "那下一题呢", ("math",), 100, "t", history=("课本第3页",)),
                AgentDecision(intent="course", relation="follow_up", question_type="explanation", knowledge_dependency="preferred"),
            ),
            (
                "clarify_supplement_inherits_material",
                DialogueContext(
                    "s", 1, "g", "人教版必修一", ("math",), 100, "t",
                    history=("课本第32页例题",), clarification_count=1,
                ),
                AgentDecision(intent="course", relation="supplement", question_type="explanation", knowledge_dependency="preferred"),
            ),
            (
                "missing_conditions",
                DialogueContext("s", 1, "g", "求这个扇形的面积是多少", ("math",), 100, "t"),
                AgentDecision(intent="course", question_type="calculation", missing_conditions=["圆的半径"]),
            ),
            (
                "bare_incomplete",
                DialogueContext("s", 1, "g", "这题怎么做", ("math",), 100, "t"),
                AgentDecision(intent="course", question_type="explanation", knowledge_dependency="required", can_answer_independently=False),
            ),
        )
        for name, bctx, bdec in boundary_cases:
            with self.subTest(boundary=name):
                self.assertEqual(
                    decide_answer_strategy(bctx, bdec, "no_matching_knowledge", True),
                    "clarify",
                )
