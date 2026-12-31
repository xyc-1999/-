"""硅基流动 Chat Completions，模型只能返回结构化数据。"""
from contextlib import nullcontext
from dataclasses import replace
from time import monotonic
from urllib.parse import urlparse
import json
import logging
import re
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..agents.verifier import VerificationResult
from ..services.model_retry import RetryBudget, RequestFailure
from ..services.token_observer import build_call_cost_summary
from ..agents.policy import independent_task, concept_request, follow_up, has_followup_cue, linear_equation, topic
from ..agents.prompts import ROLE, CLASSIFY, ASSESS, TEXTBOOK, GENERAL, REVIEW, MATH_GUIDANCE
from ..agents.nodes import pure_greeting
from ..agents.state import AgentDecision, AnswerDraft, GeneralDraft
from ..agents.tools import (
    InvalidProviderResponse, ProviderTimeout, ProviderUnavailable, RateLimited,
)
from .retrieval import question_key

logger = logging.getLogger(__name__)
DEFAULT_OPENAI_BASE_URL = "https://api.siliconflow.cn/v1"


def _is_valid_http_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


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
        steps = [step.strip() for step in self.steps if step.strip()]
        if not steps and not self.example:
            return conclusion.strip()
        blocks = ["**结论** " + conclusion.strip()]
        if steps:
            blocks.append("**讲解**\n\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)))
        if self.example:
            blocks.append("**示例或验算** " + self.example)
        return "\n\n".join(blocks)


def _extract_json_object(content: str) -> dict:
    """从模型输出中提取首个合法 JSON 对象，容忍前后说明文字、代码围栏与非法 LaTeX 单反斜杠。"""
    text = content.strip()
    fence = re.search(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", text, re.S | re.I)
    if fence:
        text = fence.group(1).strip()
    if not text.startswith("{"):
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        # 仅在解析失败时修复非法单反斜杠（如 \alpha、\leq、\times），保留合法 JSON 转义。
        repaired = re.sub(r'(?<!\\)\\(?!["\\/bfnrtu])', r"\\\\", text)
        payload = json.loads(repaired)
    if not isinstance(payload, dict):
        raise ValueError("需要单个对象")
    return payload


def _normalize_payload(payload: dict, schema) -> dict:
    """对小模型常见轻微格式偏差做安全归一化，同时保留核心字段必填与严格类型底线。"""
    data = dict(payload)
    if schema is AgentDecision:
        for key in ("intent", "relation", "question_type", "knowledge_dependency", "suggested_action"):
            if isinstance(data.get(key), str):
                data[key] = data[key].strip().lower()
        # 枚举白名单：非法值降级到安全默认，避免 question_type 等偶发拼写偏差导致整次请求作废重试。
        _enums = {
            "intent": ("course", "greeting", "clarify", "unable", "teacher", "course"),
            "relation": ("new", "follow_up", "supplement", "unknown", "unknown"),
            "question_type": ("definition", "explanation", "formula", "calculation", "equation",
                              "proof", "translation", "grammar", "comparison", "textbook", "document",
                              "school", "incomplete", "teacher_request", "unknown", "unknown"),
            "knowledge_dependency": ("independent", "preferred", "required", "unknown", "unknown"),
            "suggested_action": ("retrieve", "general_answer", "clarify", "handoff", "greeting", "general_answer"),
        }
        for key, values in _enums.items():
            if key in data and data[key] not in values[:-1]:
                logger.warning("AgentDecision %s 非法枚举值 %r，降级为 %r", key, data[key], values[-1])
                data[key] = values[-1]
        if data.get("missing_conditions") is None:
            data["missing_conditions"] = []
        elif isinstance(data.get("missing_conditions"), list):
            data["missing_conditions"] = [x.strip() for x in data["missing_conditions"] if isinstance(x, str) and x.strip()][:10]
        if data.get("standalone_question") is None:
            data["standalone_question"] = ""
    elif schema is VerificationResult:
        if len(data) == 1:
            only_val = next(iter(data.values()))
            if isinstance(only_val, dict):
                data = dict(only_val)
        if "action" not in data and isinstance(data.get("verdict"), str):
            data["action"] = data.pop("verdict")
        if isinstance(data.get("action"), str):
            data["action"] = data["action"].strip().upper()
        if "issues" in data and data["issues"] is None:
            data["issues"] = []
        elif isinstance(data.get("issues"), list):
            data["issues"] = [x.strip() for x in data["issues"] if isinstance(x, str) and x.strip()][:8]
        # 当模型已输出合法 action 但省略部分冗余布尔位时，按 action 补全默认值，减少无效重试。
        if data.get("action") in ("PASS", "REVISE", "CLARIFY", "HANDOFF"):
            is_pass = data["action"] == "PASS"
            data.setdefault("passed", is_pass)
            data.setdefault("correct", is_pass)
            data.setdefault("complete", is_pass)
            data.setdefault("relevant", True)
            data.setdefault("has_fabricated_source", False)
            data.setdefault("has_unsupported_promise", False)
            data.setdefault("issues", [])
    elif schema is Assessment:
        if isinstance(data.get("verdict"), str):
            data["verdict"] = data["verdict"].strip().lower()
    elif schema is Answer:
        if "text" in data and "answer" not in data:
            data["answer"] = data.pop("text")
        if "sources" in data and data["sources"] is None:
            data["sources"] = []
        elif isinstance(data.get("sources"), list):
            data["sources"] = [int(x) if isinstance(x, str) and x.strip().isdigit() else x for x in data["sources"]]
    elif schema is GeneralDraft:
        if "answer" in data and "text" not in data:
            data["text"] = data.pop("answer")
    if schema in (Answer, GeneralDraft):
        if "steps" in data and data["steps"] is None:
            data["steps"] = []
        if "example" in data and data["example"] is None:
            data["example"] = ""
        allowed = set(schema.model_fields) | {"steps", "example"}
    else:
        allowed = set(schema.model_fields)
    # 忽略模型偶发附带的冗余解释键，避免 extra="forbid" 导致整次请求作废。
    return {k: v for k, v in data.items() if k in allowed}


def parse_output(content, schema):
    if not isinstance(content, str):
        raise ValueError("缺少模型正文")
    payload = _normalize_payload(_extract_json_object(content), schema)
    if schema in (Answer, GeneralDraft):
        key = "answer" if schema is Answer else "text"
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
    payload = dict(question=question, history=[dict(role=r, content=t) for r, t in messages],
                   subject_scope=ctx.subject_scope,
                   clarification_count=0 if equation else ctx.clarification_count, **extra)
    if getattr(ctx, "standalone_question", "") and not equation:
        payload["standalone_question"] = ctx.standalone_question
    return payload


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
        self.env = env
        self.key = (env.get("MODEL_API_KEY") or env.get("SILICONFLOW_API_KEY") or "").strip()
        raw_base = env["MODEL_BASE_URL"] if "MODEL_BASE_URL" in env else DEFAULT_OPENAI_BASE_URL
        self.base = (raw_base or "").strip().rstrip("/")
        self.chat = env.get("LLM_CHAT_MODEL", "").strip()
        self.verifier = env.get("LLM_VERIFIER_MODEL") or self.chat
        if not self.key or not self.chat or not _is_valid_http_url(self.base):
            raise RuntimeError("请检查模型密钥、模型名和 API 地址")
        if env.get("MODEL_API_STYLE", "chat_completions") != "chat_completions":
            raise RuntimeError("需要 chat_completions 协议")
        self.timeout = httpx.Timeout(float(env.get("MODEL_REQUEST_TIMEOUT_SECONDS", 20)),
                                     connect=float(env.get("MODEL_CONNECT_TIMEOUT_SECONDS", 5)))
        self.temperature = float(env.get("LLM_TEMPERATURE", 0.1))
        self.client = None
        self.retry = RetryBudget(env)
        self.limit = int(env.get("LLM_MAX_TOKENS", 4096))
        self.draft_limit = min(self.limit, max(1200, int(env.get("LLM_DRAFT_MAX_TOKENS", 2400))))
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

    def _build_messages(self, instruction, data, schema=None):
        """对话节点使用原生多轮 messages；评审/证据判定节点使用独立系统指令与单条 JSON，防止模型误把评审当续聊。"""
        if schema in (Assessment, VerificationResult):
            return [
                {"role": "system", "content": instruction},
                {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
            ]
        messages = [{"role": "system", "content": ROLE + instruction}]
        body = dict(data)
        history = body.pop("history", None) or []
        for turn in history:
            role = turn.get("role")
            content = (turn.get("content") or "").strip()
            if not content:
                continue
            if role == "teacher":
                messages.append({"role": "assistant", "content": f"【教师回复】{content}"})
            elif role in ("user", "assistant"):
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": json.dumps(body, ensure_ascii=False)})
        return messages

    async def _request(self, model, instruction, data, schema):
        payload = {
            "model": model,
            "messages": self._build_messages(instruction, data, schema),
            "temperature": self.temperature if schema in (Answer, GeneralDraft) else 0,
            "response_format": {"type": "json_object"},
            "max_tokens": self.limit if schema in (Answer, GeneralDraft) else min(self.limit, 640),
        }
        try:
            timeout = self.timeout
            if schema in (Answer, GeneralDraft):
                # 正文生成可使用更长的读取时间，仍受整个任务的截止时间限制。
                timeout = httpx.Timeout(max(self.timeout.read, self.draft_timeout), connect=self.timeout.connect)
                payload["max_tokens"] = self.draft_limit
            async with (nullcontext(self.client) if self.client is not None else httpx.AsyncClient()) as client:
                response = await client.post(
                    self.base + "/chat/completions", json=payload, timeout=timeout,
                    headers={"Authorization": "Bearer " + self.key},
                )
            logger.info("SiliconFlow %s HTTP %s", schema.__name__, response.status_code)
            if response.status_code == 429:
                raise RateLimited()
            response.raise_for_status()
            body = response.json()
            choice = body["choices"][0]
            finish_reason = choice.get("finish_reason")
            content = choice.get("message", {}).get("content")
            self.retry.last_usage = build_call_cost_summary(
                model=model,
                messages=payload["messages"],
                output_text=content if isinstance(content, str) else "",
                payload=body,
                env=self.env,
            )
            if finish_reason != "stop":
                # 区分截断 / 内容过滤 / 其它非正常结束，记录足够字段以便定位。
                logger.warning(
                    "SiliconFlow %s 非正常结束 finish_reason=%r content_len=%d content_head=%r",
                    schema.__name__, finish_reason, len(content or ""), (content or "")[:160],
                )
                raise InvalidProviderResponse()
            return parse_output(content, schema)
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
            detail = [
                (item["loc"][0] if item["loc"] and item["loc"][0] in schema.model_fields else "response",
                 item["type"], item.get("msg", "")[:120]) for item in error.errors(include_input=False)
            ]
            logger.warning("%s validation: %s", schema.__name__, detail)
            raise InvalidProviderResponse() from None
        except json.JSONDecodeError as error:
            # 正文 JSON 解析失败（非法单反斜杠已尽力修复仍失败），记录原始片段定位。
            logger.warning("SiliconFlow %s JSON 解析失败: %s", schema.__name__, str(error)[:200])
            raise InvalidProviderResponse() from None
        except (KeyError, IndexError, TypeError, ValueError) as error:
            logger.warning("SiliconFlow %s 输出格式无效: %s %r", schema.__name__, type(error).__name__, str(error)[:200])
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
            standalone = f"围绕「{anchor}」，{text}"
            return AgentDecision(intent="course", relation="follow_up", question_type="explanation", knowledge_dependency="preferred",
                                 standalone_question=standalone, query=anchor + " " + text, alternate_query=anchor + " 示例 讲解")
        if has_followup_cue(text) and (context.history or context.conversation):
            return await self.classify(context)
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
        resolved = decision.standalone_question.strip()
        return decision.model_copy(update={
            "intent": "greeting" if pure_greeting(context.question) else decision.intent,
            "query": decision.query.strip() or resolved or query,
            "alternate_query": decision.alternate_query.strip() or resolved or query,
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
