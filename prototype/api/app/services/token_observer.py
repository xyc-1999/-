"""Token 与成本观察层（参考 lesson-07-token-cost-observation 设计并扩展至多节点 LangGraph）。

职责边界：
1. 优先解析模型平台返回的 `usage`（`model_usage`），保留 reasoning / cache 明细；
2. 平台未返回 `usage`（如模拟模式、本地兜底或历史旧记录）时，使用 `estimate_tokens` 本地估算趋势（`local_estimate`）；
3. 按模型区分输入/输出每千 Token 单价计算趋势估算费用（不替代平台真实账单）。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Literal

TokenSource = Literal["model_usage", "local_estimate", "mixed"]

DEFAULT_INPUT_CNY_PER_1K = 0.001
DEFAULT_OUTPUT_CNY_PER_1K = 0.002

# 硅基流动常用模型公开目录参考单价（人民币 / 1K Tokens，仅用于趋势观察）
MODEL_PRICING_CNY_PER_1K: dict[str, tuple[float, float]] = {
    "Qwen/Qwen2.5-32B-Instruct": (0.00126, 0.00126),
    "Qwen/Qwen2.5-72B-Instruct": (0.00413, 0.00413),
    "Qwen/Qwen2.5-14B-Instruct": (0.00070, 0.00070),
    "Qwen/Qwen2.5-7B-Instruct": (0.00035, 0.00035),
    "Qwen/Qwen3-32B": (0.00126, 0.00126),
    "Qwen/Qwen3-14B": (0.00070, 0.00070),
    "Qwen/Qwen3-8B": (0.00035, 0.00035),
    "deepseek-ai/DeepSeek-V3": (0.00200, 0.00800),
    "deepseek-ai/DeepSeek-R1": (0.00400, 0.01600),
}

PRICING_NOTE = (
    "优先使用模型平台返回的 usage 真实计量，缺失时使用本地 estimate_tokens 兜底；"
    "金额按输入/输出分档单价做请求级趋势观察，不替代模型服务商真实账单。"
)

LLM_CALL_NODES = {
    "AgentDecision": "意图与路由分类",
    "Assessment": "教材证据评估",
    "Answer": "教材答案生成",
    "GeneralDraft": "通用答案生成",
    "VerificationResult": "独立质量复核",
    "local_classify": "本地规则分类兜底",
    "local_draft": "本地答案候选兜底",
}


@dataclass(frozen=True)
class TokenUsage:
    prompt_tokens: int
    answer_tokens: int
    total_tokens: int
    details: dict[str, int] = field(default_factory=dict)


def estimate_tokens(text: str) -> int:
    """模型平台未返回 usage 时，用本地字符启发式估算兜底观察趋势。"""
    if not text:
        return 0
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    non_ascii_chars = len(text) - ascii_chars
    return max(1, ascii_chars // 4 + int(non_ascii_chars * 0.6))


def estimate_messages_tokens(messages: list[dict[str, Any]]) -> tuple[int, int]:
    """估算整组 messages 的 token 数，并返回原始字符总长度。"""
    if not messages:
        return 0, 0
    text = "\n".join(f"{m.get('role', 'user')}:{m.get('content', '')}" for m in messages)
    return estimate_tokens(text), len(text)


def _read_usage_int(usage: dict[str, Any] | None, *names: str) -> int | None:
    if not isinstance(usage, dict):
        return None
    for name in names:
        raw = usage.get(name)
        if raw is None or isinstance(raw, bool):
            continue
        try:
            return max(0, int(raw))
        except (TypeError, ValueError):
            continue
    return None


def parse_model_usage(payload: dict[str, Any] | None) -> TokenUsage | None:
    """把 OpenAI-compatible 响应中的 usage 标准化为统一的 TokenUsage。"""
    if not isinstance(payload, dict):
        return None
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return None

    prompt_tokens = _read_usage_int(usage, "prompt_tokens", "input_tokens")
    answer_tokens = _read_usage_int(usage, "completion_tokens", "output_tokens", "answer_tokens")
    total_tokens = _read_usage_int(usage, "total_tokens")

    if answer_tokens is None and prompt_tokens is not None and total_tokens is not None:
        answer_tokens = max(0, total_tokens - prompt_tokens)
    if prompt_tokens is None and answer_tokens is not None and total_tokens is not None:
        prompt_tokens = max(0, total_tokens - answer_tokens)
    if prompt_tokens is None or answer_tokens is None:
        return None
    if total_tokens is None:
        total_tokens = prompt_tokens + answer_tokens

    completion_details = usage.get("completion_tokens_details")
    prompt_details = usage.get("prompt_tokens_details")
    raw_details = {
        "reasoning_tokens": _read_usage_int(completion_details, "reasoning_tokens"),
        "cached_tokens": _read_usage_int(prompt_details, "cached_tokens"),
        "prompt_cache_hit_tokens": _read_usage_int(usage, "prompt_cache_hit_tokens"),
        "prompt_cache_miss_tokens": _read_usage_int(usage, "prompt_cache_miss_tokens"),
    }
    return TokenUsage(
        prompt_tokens=prompt_tokens,
        answer_tokens=answer_tokens,
        total_tokens=total_tokens,
        details={k: v for k, v in raw_details.items() if v is not None},
    )


def resolve_model_prices(model: str | None, env: MappingLike | None = None) -> tuple[float, float]:
    """解析输入/输出每千 Token 单价；支持环境变量全局覆盖或按模型表匹配。"""
    cfg = env if env is not None else os.environ
    in_override = cfg.get("TOKEN_INPUT_CNY_PER_1K")
    out_override = cfg.get("TOKEN_OUTPUT_CNY_PER_1K")

    base_in, base_out = MODEL_PRICING_CNY_PER_1K.get(
        (model or "").strip(),
        (DEFAULT_INPUT_CNY_PER_1K, DEFAULT_OUTPUT_CNY_PER_1K),
    )
    try:
        input_price = float(in_override) if in_override not in (None, "") else base_in
    except ValueError:
        input_price = base_in
    try:
        output_price = float(out_override) if out_override not in (None, "") else base_out
    except ValueError:
        output_price = base_out
    return max(0.0, input_price), max(0.0, output_price)


MappingLike = Any


def build_call_cost_summary(
    *,
    model: str | None,
    messages: list[dict[str, Any]],
    output_text: str,
    payload: dict[str, Any] | None = None,
    env: MappingLike | None = None,
) -> dict[str, Any]:
    """为单次 LLM 请求生成可落库到 agent_execution_logs.details 的成本观察字典。"""
    usage = parse_model_usage(payload)
    est_prompt, context_chars = estimate_messages_tokens(messages)
    if usage is not None:
        prompt_tokens = usage.prompt_tokens
        answer_tokens = usage.answer_tokens
        total_tokens = usage.total_tokens
        token_source = "model_usage"
        usage_details = usage.details
    else:
        prompt_tokens = est_prompt
        answer_tokens = estimate_tokens(output_text)
        total_tokens = prompt_tokens + answer_tokens
        token_source = "local_estimate"
        usage_details = {}

    input_price, output_price = resolve_model_prices(model, env)
    input_cost = prompt_tokens / 1000.0 * input_price
    output_cost = answer_tokens / 1000.0 * output_price
    result: dict[str, Any] = {
        "model": (model or "mock").strip() or "mock",
        "prompt_tokens": prompt_tokens,
        "answer_tokens": answer_tokens,
        "total_tokens": total_tokens,
        "token_source": token_source,
        "context_chars": context_chars,
        "estimated_input_cost_cny": round(input_cost, 6),
        "estimated_output_cost_cny": round(output_cost, 6),
        "estimated_total_cost_cny": round(input_cost + output_cost, 6),
    }
    if usage_details:
        result["usage_details"] = usage_details
    return result


def summarize_generation_logs(
    *,
    generation: dict[str, Any],
    logs: list[dict[str, Any]],
    default_chat_model: str = "",
    default_verifier_model: str = "",
    env: MappingLike | None = None,
) -> dict[str, Any]:
    """聚合单次问答任务（含多节点调用）的 Token 与成本摘要；对无 usage 的旧记录自动本地估算兜底。"""
    calls: list[dict[str, Any]] = []
    retrieval_attempts = 0
    rag_hits = 0

    citations = generation.get("citations") or []
    if isinstance(citations, list):
        rag_hits = len(citations)

    for log in logs:
        node = log.get("node_name") or ""
        details = log.get("details") or {}
        if node == "retrieve":
            retrieval_attempts = max(retrieval_attempts, int(details.get("attempts") or log.get("attempt") or 0))
            if not rag_hits and isinstance(details.get("chunks"), list):
                rag_hits = max(rag_hits, 0)
        if node not in LLM_CALL_NODES and "total_tokens" not in details:
            continue

        if "total_tokens" in details:
            model_name = details.get("model") or (
                default_verifier_model if node in ("Assessment", "VerificationResult") else default_chat_model
            ) or "unknown"
            p_tok = int(details.get("prompt_tokens") or 0)
            a_tok = int(details.get("answer_tokens") or 0)
            t_tok = int(details.get("total_tokens") or (p_tok + a_tok))
            src = details.get("token_source") or "model_usage"
            in_cost = float(details.get("estimated_input_cost_cny") or 0.0)
            out_cost = float(details.get("estimated_output_cost_cny") or 0.0)
            tot_cost = float(details.get("estimated_total_cost_cny") or round(in_cost + out_cost, 6))
            ctx_chars = int(details.get("context_chars") or 0)
            u_details = details.get("usage_details") if isinstance(details.get("usage_details"), dict) else {}
        else:
            # 历史旧日志未记录 token 字段时，按节点角色做保守趋势估算并显式标记 local_estimate
            model_name = (
                default_verifier_model if node in ("Assessment", "VerificationResult") else default_chat_model
            ) or "historical-estimate"
            q_text = generation.get("question") or ""
            a_text = generation.get("answer") or ""
            cit_text = "".join((c.get("text") or "") for c in citations if isinstance(c, dict))
            if node == "AgentDecision":
                in_text, out_text = q_text + (" " * 420), " " * 140
            elif node == "Assessment":
                in_text, out_text = q_text + cit_text[:1500] + (" " * 260), " " * 32
            elif node in ("Answer", "GeneralDraft"):
                in_text = q_text + (cit_text[:1800] if node == "Answer" else "") + (" " * 480)
                out_text = a_text or (" " * 180)
            elif node == "VerificationResult":
                in_text, out_text = q_text + a_text + cit_text[:1200] + (" " * 380), " " * 96
            else:
                in_text, out_text = q_text, a_text
            ctx_chars = len(in_text)
            p_tok = estimate_tokens(in_text)
            a_tok = estimate_tokens(out_text)
            t_tok = p_tok + a_tok
            src = "local_estimate"
            in_price, out_price = resolve_model_prices(model_name, env)
            in_cost = round(p_tok / 1000.0 * in_price, 6)
            out_cost = round(a_tok / 1000.0 * out_price, 6)
            tot_cost = round(in_cost + out_cost, 6)
            u_details = {}

        calls.append({
            "node_name": node,
            "label": LLM_CALL_NODES.get(node, node),
            "model": model_name,
            "attempt": int(log.get("attempt") or 1),
            "status": log.get("status") or "ok",
            "reason_code": log.get("reason_code"),
            "duration_ms": int(log.get("duration_ms") or 0),
            "prompt_tokens": p_tok,
            "answer_tokens": a_tok,
            "total_tokens": t_tok,
            "token_source": src,
            "context_chars": ctx_chars,
            "usage_details": u_details,
            "estimated_input_cost_cny": in_cost,
            "estimated_output_cost_cny": out_cost,
            "estimated_total_cost_cny": tot_cost,
        })

    # Mock 模式或极短规则直返（如纯问候/空问句澄清）可能没有 LLM 调用节点
    prompt_tokens = sum(c["prompt_tokens"] for c in calls)
    answer_tokens = sum(c["answer_tokens"] for c in calls)
    total_tokens = sum(c["total_tokens"] for c in calls)
    input_cost = round(sum(c["estimated_input_cost_cny"] for c in calls), 6)
    output_cost = round(sum(c["estimated_output_cost_cny"] for c in calls), 6)
    total_cost = round(input_cost + output_cost, 6)
    retry_wasted_tokens = sum(c["total_tokens"] for c in calls if c["status"] != "ok")
    max_context_chars = max((c["context_chars"] for c in calls), default=len(generation.get("question") or ""))

    sources = {c["token_source"] for c in calls}
    if not sources:
        token_source: str = "none"
    elif sources == {"model_usage"}:
        token_source = "model_usage"
    elif sources == {"local_estimate"}:
        token_source = "local_estimate"
    else:
        token_source = "mixed"

    merged_details: dict[str, int] = {}
    for c in calls:
        for k, v in (c.get("usage_details") or {}).items():
            merged_details[k] = merged_details.get(k, 0) + int(v)

    status = generation.get("status") or "unknown"
    answer_kind = generation.get("answer_kind")
    route_path = answer_kind or ("handed_off" if status == "handed_off" else status)

    return {
        "cost_summary": {
            "route_path": route_path,
            "llm_calls": len(calls),
            "retrieval_attempts": retrieval_attempts,
            "rag_hits": rag_hits,
            "hitl_needed": status == "handed_off",
            "prompt_tokens": prompt_tokens,
            "answer_tokens": answer_tokens,
            "total_tokens": total_tokens,
            "retry_wasted_tokens": retry_wasted_tokens,
            "token_source": token_source,
            "usage_details": merged_details,
            "context_chars": max_context_chars,
            "estimated_input_cost_cny": input_cost,
            "estimated_output_cost_cny": output_cost,
            "estimated_total_cost_cny": total_cost,
            "pricing_note": PRICING_NOTE,
        },
        "calls": calls,
    }
