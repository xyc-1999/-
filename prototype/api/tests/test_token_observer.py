"""Token 与成本观察模块单元测试。"""
import unittest
from unittest.mock import AsyncMock

from app.agents.tools import InvalidProviderResponse
from app.providers.llm_model import GeneralDraft, SiliconFlowModel
from app.services.agent_trace import Trace
from app.services.token_observer import (
    build_call_cost_summary,
    estimate_tokens,
    parse_model_usage,
    summarize_generation_logs,
)


class TokenObserverTests(unittest.IsolatedAsyncioTestCase):
    def test_parse_model_usage_and_details(self):
        payload = {
            "usage": {
                "prompt_tokens": 320,
                "completion_tokens": 180,
                "total_tokens": 500,
                "prompt_tokens_details": {"cached_tokens": 64},
                "completion_tokens_details": {"reasoning_tokens": 40},
            }
        }
        usage = parse_model_usage(payload)
        self.assertIsNotNone(usage)
        self.assertEqual((usage.prompt_tokens, usage.answer_tokens, usage.total_tokens), (320, 180, 500))
        self.assertEqual(usage.details, {"cached_tokens": 64, "reasoning_tokens": 40})

    def test_cost_summary_prefers_model_usage_and_falls_back(self):
        msgs = [{"role": "system", "content": "规则说明"}, {"role": "user", "content": "什么是判别式？"}]
        real = build_call_cost_summary(
            model="deepseek-ai/DeepSeek-V3",
            messages=msgs,
            output_text='{"text":"Δ=b²-4ac"}',
            payload={"usage": {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500}},
            env={},
        )
        self.assertEqual(real["token_source"], "model_usage")
        self.assertEqual(real["total_tokens"], 1500)
        # DeepSeek-V3: 1000 * 0.002/1k + 500 * 0.008/1k = 0.002 + 0.004 = 0.006
        self.assertAlmostEqual(real["estimated_total_cost_cny"], 0.006, places=6)

        fallback = build_call_cost_summary(
            model="Qwen/Qwen2.5-32B-Instruct",
            messages=msgs,
            output_text='{"text":"Δ=b²-4ac"}',
            payload={},
            env={"TOKEN_INPUT_CNY_PER_1K": "0.001", "TOKEN_OUTPUT_CNY_PER_1K": "0.002"},
        )
        self.assertEqual(fallback["token_source"], "local_estimate")
        self.assertGreater(fallback["prompt_tokens"], 0)
        self.assertGreater(fallback["answer_tokens"], 0)
        self.assertEqual(fallback["total_tokens"], fallback["prompt_tokens"] + fallback["answer_tokens"])

    async def test_llm_request_records_usage_on_ok_and_invalid_output(self):
        model = SiliconFlowModel({
            "MODEL_API_KEY": "test",
            "LLM_CHAT_MODEL": "Qwen/Qwen2.5-32B-Instruct",
            "MODEL_BASE_URL": "https://api.siliconflow.cn/v1",
            "MODEL_RETRY_BASE_SECONDS": "0",
            "MODEL_MAX_RETRIES": "1",
        })
        trace = Trace(True)
        model.retry.trace = trace

        class FakeResp:
            def __init__(self, status_code, body):
                self.status_code = status_code
                self._body = body

            def raise_for_status(self):
                pass

            def json(self):
                return self._body

        bad_body = {
            "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
            "usage": {"prompt_tokens": 200, "completion_tokens": 50, "total_tokens": 250},
        }
        good_body = {
            "choices": [{"finish_reason": "stop", "message": {"content": '{"text":"正确解答"}'}}],
            "usage": {"prompt_tokens": 220, "completion_tokens": 80, "total_tokens": 300},
        }
        fake_client = AsyncMock()
        fake_client.post = AsyncMock(side_effect=[FakeResp(200, bad_body), FakeResp(200, good_body)])
        model.client = fake_client

        draft = await model.ask(model.chat, "提示词", {"question": "测试"}, GeneralDraft)
        self.assertEqual(draft.text, "正确解答")
        self.assertEqual(len(trace.events), 2)

        import json
        first = json.loads(trace.events[0]["info"])
        second = json.loads(trace.events[1]["info"])
        self.assertEqual(trace.events[0]["status"], "retry")
        self.assertEqual(first["total_tokens"], 250)
        self.assertEqual(trace.events[1]["status"], "ok")
        self.assertEqual(second["total_tokens"], 300)

    def test_summarize_generation_logs_aggregates_and_backfills_history(self):
        gen = {
            "status": "completed",
            "answer_kind": "textbook",
            "question": "如何理解一元二次方程的判别式？",
            "answer": "判别式 Δ=b²-4ac 决定方程实根情况。",
            "citations": [{"chunk_id": "c1", "text": "教材片段正文"}],
        }
        logs = [
            {"node_name": "retrieve", "attempt": 1, "status": "ok", "duration_ms": 300, "details": {"attempts": 1, "chunks": ["c1"]}},
            {"node_name": "Answer", "attempt": 1, "status": "ok", "duration_ms": 2100, "details": {
                "model": "Qwen/Qwen2.5-32B-Instruct",
                "prompt_tokens": 410,
                "answer_tokens": 90,
                "total_tokens": 500,
                "token_source": "model_usage",
                "context_chars": 820,
                "estimated_input_cost_cny": 0.000517,
                "estimated_output_cost_cny": 0.000113,
                "estimated_total_cost_cny": 0.00063,
            }},
            # 模拟一条没有 token 字段的历史复核记录，应自动走 local_estimate 兜底
            {"node_name": "VerificationResult", "attempt": 1, "status": "retry", "duration_ms": 1500, "details": {}},
        ]
        res = summarize_generation_logs(
            generation=gen,
            logs=logs,
            default_chat_model="Qwen/Qwen2.5-32B-Instruct",
            default_verifier_model="deepseek-ai/DeepSeek-V3",
        )
        cs = res["cost_summary"]
        self.assertEqual(cs["route_path"], "textbook")
        self.assertEqual(cs["llm_calls"], 2)
        self.assertEqual(cs["retrieval_attempts"], 1)
        self.assertEqual(cs["rag_hits"], 1)
        self.assertFalse(cs["hitl_needed"])
        self.assertEqual(cs["token_source"], "mixed")
        self.assertGreater(cs["total_tokens"], 500)
        self.assertGreater(cs["retry_wasted_tokens"], 0)
        self.assertGreater(estimate_tokens("测试文本"), 0)
