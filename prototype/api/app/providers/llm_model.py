"""硅基流动 Chat Completions，模型只能返回结构化数据。"""
from contextlib import nullcontext
from dataclasses import replace
from time import monotonic
import json
import logging
import re
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..agents.verifier import VerificationResult
from ..services.model_retry import RetryBudget, RequestFailure
from ..agents.policy import independent_task, concept_request, follow_up, linear_equation, topic
from ..agents.prompts import ROLE, CLASSIFY, ASSESS, TEXTBOOK, GENERAL, REVIEW, MATH_GUIDANCE
from ..agents.nodes import pure_greeting
from ..agents.state import AgentDecision, AnswerDraft, GeneralDraft
from ..agents.tools import (
    InvalidProviderResponse, ProviderTimeout, ProviderUnavailable, RateLimited,
)
from .retrieval import question_key

logger = logging.getLogger(__name__)


class Answer(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)
    answer: str = Field(min_length=1, max_length=8000)
    sources: list[int]


class TeachingParts(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)
    steps: list[str] = Field(default_factory=list, max_length=6)
    example: str = ""

    def render(self, conclusion):
        if not isinstance(conclusion, str) or not conclusion.strip():
            raise ValueError("缺少结论")
        blocks = ["**结论** " + conclusion.strip()]
        steps = [step.strip() for step in self.steps if step.strip()]
        if steps:
            blocks.append("**讲解**\n\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)))
        if self.example:
            blocks.append("**示例或验算** " + self.example)
        return "\n\n".join(blocks)


def parse_output(content, schema):
    if not isinstance(content, str):
        raise ValueError("缺少模型正文")
    fence = re.fullmatch(r"\s*```(?:json)?[ \t]*\r?\n(.*?)\r?\n```\s*", content, re.S | re.I)
    payload = json.loads(fence[1] if fence else content)
    if not isinstance(payload, dict):
        raise ValueError("需要单个对象")
    if schema in (Answer, GeneralDraft):
        key = "answer" if schema is Answer else "text"
        if schema is GeneralDraft and "answer" in payload and key not in payload:
            payload[key] = payload.pop("answer")
        if not isinstance(payload.get(key), str) or not payload[key].strip():
            raise ValueError("回答为空")
        if "steps" in payload or "example" in payload:
            parts = TeachingParts.model_validate({k: payload.pop(k) for k in ("steps", "example") if k in payload})
            payload[key] = parts.render(payload.get(key))
    return schema.model_validate(payload)


class Assessment(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    verdict: Literal["pass","insufficient_evidence","irrelevant","conflicting_evidence"]


def inputs(ctx, **extra):
    messages = ctx.conversation or tuple(("user", text) for text in ctx.history)
    question = ctx.question
    equation = linear_equation(question)
    if equation:
        question = f"独立新题：解方程 {equation}，列出步骤并代入验算。"
        messages = ()
    elif follow_up(question) and topic(ctx.history):
        question = f"围绕上一问题「{topic(ctx.history)}」，结合上次回答，{question}"
    return dict(question=question, history=[dict(role=r, content=t) for r,t in messages],
                subject_scope=ctx.subject_scope,
                clarification_count=0 if equation else ctx.clarification_count, **extra)


def materials(evidence):
    return [dict(index=i, title=e.title, edition=e.edition, grade=e.grade, chapter=e.chapter,
                 page=e.page, end_page=e.end_page, text=e.text) for i,e in enumerate(evidence, 1)]


def create_model(env):
    if env.get("RETRIEVAL_PROVIDER", "mock") not in ("mock","milvus"):
        raise RuntimeError("未知 RETRIEVAL_PROVIDER")
    mode = env.get("MODEL_PROVIDER", "mock")
    if env.get("RETRIEVAL_PROVIDER") == "milvus" and (mode != "openai_compatible" or env.get("EMBEDDING_PROVIDER") != "openai_compatible"):
        raise RuntimeError("请配置真实聊天与嵌入模型")
    if mode == "mock":
        from .mock_model import MockModel
        return MockModel()
    if mode != "openai_compatible":
        raise RuntimeError("未知 MODEL_PROVIDER")
    return SiliconFlowModel(env)


class SiliconFlowModel:
    def __init__(self, env):
        self.key = (env.get("MODEL_API_KEY") or env.get("SILICONFLOW_API_KEY") or "").strip()
        self.base = env.get("MODEL_BASE_URL", "").rstrip("/")
        self.chat = env.get("LLM_CHAT_MODEL", "").strip()
        self.verifier = env.get("LLM_VERIFIER_MODEL") or self.chat
        if not self.key or not self.chat or self.base != "https://api.siliconflow.cn/v1":
            raise RuntimeError("请检查硅基流动密钥、模型名和 API 地址")
        if env.get("MODEL_API_STYLE", "chat_completions") != "chat_completions":
            raise RuntimeError("需要 chat_completions 协议")
        self.timeout = httpx.Timeout(float(env.get("MODEL_REQUEST_TIMEOUT_SECONDS", 20)),
                                     connect=float(env.get("MODEL_CONNECT_TIMEOUT_SECONDS", 5)))
        self.temperature = float(env.get("LLM_TEMPERATURE", 0.1))
        self.client = None
        self.retry = RetryBudget(env)
        self.limit = int(env.get("LLM_MAX_TOKENS", 4096))
        self.draft_timeout = float(env.get("MODEL_DRAFT_TIMEOUT_SECONDS", 38))

    async def ask(self, model, instruction, data, schema):
        calls = 0

        async def request():
            nonlocal calls
            calls += 1
            prompt = instruction
            if calls > 1:
                prompt += "\n请简明作答，严格使用指定 JSON 字段和枚举，不加代码围栏。"
            return await self._request(model, prompt, data, schema)

        return await self.retry.call(schema.__name__, request)

    async def _request(self, model, instruction, data, schema):
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": ROLE + instruction},
                {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
            ],
            "temperature": self.temperature if schema in (Answer, GeneralDraft) else 0,
            "response_format": {"type": "json_object"},
            "max_tokens": self.limit if schema in (Answer, GeneralDraft) else min(self.limit, 512),
        }
        try:
            timeout = self.timeout
            if schema in (Answer, GeneralDraft):
                # 正文生成可使用更长的读取时间，仍受整个任务的截止时间限制。
                timeout = httpx.Timeout(max(self.timeout.read, self.draft_timeout), connect=self.timeout.connect)
                payload["max_tokens"] = min(self.limit, 1200)
            async with (nullcontext(self.client) if self.client is not None else httpx.AsyncClient()) as client:
                response = await client.post(
                    self.base + "/chat/completions", json=payload, timeout=timeout,
                    headers={"Authorization": "Bearer " + self.key},
                )
            logger.info("SiliconFlow %s HTTP %s", schema.__name__, response.status_code)
            if response.status_code == 429:
                raise RateLimited()
            response.raise_for_status()
            choice = response.json()["choices"][0]
            if choice["finish_reason"] != "stop":
                raise InvalidProviderResponse()
            return parse_output(choice["message"]["content"], schema)
        except httpx.TimeoutException:
            raise ProviderTimeout() from None
        except httpx.HTTPStatusError as error:
            code = error.response.status_code
            raise RequestFailure(f"http_{code}", code in (408, 500, 502, 503, 504)) from None
        except httpx.TransportError as error:
            raise RequestFailure(type(error).__name__, True) from None
        except httpx.HTTPError:
            logger.warning("SiliconFlow 请求失败 %s", schema.__name__)
            raise ProviderUnavailable() from None
        except ValidationError as error:
            logger.warning("%s validation: %s", schema.__name__, [
                (item["loc"][0] if item["loc"] and item["loc"][0] in schema.model_fields else "response",
                 item["type"]) for item in error.errors(include_input=False)])
            raise InvalidProviderResponse() from None
        except (KeyError, IndexError, TypeError, ValueError):
            logger.warning("SiliconFlow 输出格式无效 %s", schema.__name__)
            raise InvalidProviderResponse() from None

    async def understand(self, context):
        text = context.question.strip()
        equation = linear_equation(text)
        if equation:
            return AgentDecision(intent="course", relation="new", question_type="equation", knowledge_dependency="independent",
                                 can_answer_independently=True, query=equation, alternate_query="一元一次方程 解法 " + equation)
        if follow_up(text):
            anchor = topic(context.history)
            if not anchor:
                return AgentDecision(intent="clarify")
            if context.clarification_count:
                return await self.classify(context)
            return AgentDecision(intent="course", relation="follow_up", question_type="explanation", knowledge_dependency="preferred",
                                 query=anchor + " " + text, alternate_query=anchor + " 示例 讲解")
        english = r"""[A-Za-z][A-Za-z ,.'’!?-]{0,180}"""
        translation = re.fullmatch(
            rf"(?:[“「\"]?({english})[”」\"]?\s*(?:怎么翻译|如何翻译|是什么意思|翻译成中文)|"
            rf"(?:请|帮我|请帮我)?翻译(?:一下)?[：: ]*[“「\"]?({english})[”」\"]?)[？?。]*", text,
        )
        if translation:
            phrase = (translation[1] or translation[2]).strip()
            return AgentDecision(intent="course", question_type="translation", relation="new", knowledge_dependency="independent", query=phrase, alternate_query=text)
        fresh = replace(context, history=(), conversation=(), clarification_count=0)
        if context.clarification_count and context.history and re.search(
                r"^(?:[A-Za-z]|[0-9]|补充|已知|原句|题目|条件|是|为|用|第|这|那|它|上面|根据|按照)", text):
            return await self.classify(context)
        task = independent_task(text)
        if task:
            return task
        if not re.search(r"这|它|上述|刚才|上面|那|该题|前面|其中|此题", text):
            concept = concept_request(fresh)
            if concept:
                return concept.model_copy(update={"relation": "new"})
        return await self.classify(context)

    async def classify(self, context):
        try:
            decision = await self.ask(self.chat, CLASSIFY, inputs(context), AgentDecision)
        except (InvalidProviderResponse, ProviderTimeout) as error:
            from ..agents.fallback import classify_known
            decision = classify_known(context)
            if not decision:
                raise
            if self.retry.trace:
                self.retry.trace.add("local_classify", monotonic(), "ok", type(error).__name__)
        query = question_key(context.question)
        if query in {"这道题该怎么做", "这题怎么做", "怎么做"} and context.history:
            query = question_key(context.history[-1])
        return decision.model_copy(update={
            "intent": "greeting" if pure_greeting(context.question) else decision.intent,
            "query": decision.query.strip() or query,
            "alternate_query": decision.alternate_query.strip() or query,
        })

    async def draft_general(self, context, previous):
        prompt = GENERAL
        if re.search(r"导数|二次不等式", context.question):
            prompt += MATH_GUIDANCE
        try:
            return await self.ask(self.chat, prompt, inputs(context, rejected=previous), GeneralDraft)
        except (InvalidProviderResponse, ProviderTimeout) as error:
            from ..agents.fallback import local_candidate
            candidate = local_candidate(context.question)
            if previous or not candidate:
                raise
            if self.retry.trace:
                self.retry.trace.add("local_draft", monotonic(), "ok", type(error).__name__)
            return GeneralDraft(text=candidate)

    async def verify_general(self, context, draft):
        return await self.ask(self.verifier, REVIEW, inputs(context, mode="通用", answer=draft.text),
                              VerificationResult)

    async def assess(self, context, evidence):
        result = await self.ask(self.verifier, ASSESS, inputs(context, materials=materials(evidence)), Assessment)
        return result.verdict

    async def draft(self, context, evidence, previous=""):
        result = await self.ask(self.chat, TEXTBOOK,
                                inputs(context, materials=materials(evidence), rejected=previous), Answer)
        ids = [evidence[i-1].chunk_id for i in result.sources] if all(
            1 <= i <= len(evidence) for i in result.sources) else []
        return AnswerDraft(text=result.answer, claims={result.answer: ids})

    async def verify(self, draft, evidence, *, context):
        cited = [e for e in evidence if e.chunk_id in draft.claims[draft.text]]
        return await self.ask(self.verifier, REVIEW, inputs(context, mode="教材", answer=draft.text,
                              materials=materials(cited)), VerificationResult)

    async def cancel(self, generation_id):
        # 请求由图所在协程直接 await，取消会退出客户端上下文并关闭连接。
        pass
