"""管理工作台的答疑执行记录与 Token 成本观察接口。"""
import json
from fastapi import APIRouter, Depends, Query
from sqlalchemy import bindparam, text

from .admin import administrator
from ..services.token_observer import PRICING_NOTE, summarize_generation_logs
from ..storage import decode, engine, env, rows

router = APIRouter(prefix="/admin/agent-logs", dependencies=[Depends(administrator)])


@router.get("")
async def recent(generation_id: str = Query("", max_length=32),
                 session_id: str = Query("", max_length=32),
                 before: int | None = Query(None, gt=0)):
    async with engine.connect() as c:
        items = await rows(c, """SELECT l.generation_id,MAX(l.id) cursor_id,
            MAX(l.created_at) created_at,g.status,g.reason_code, l.session_id
            FROM agent_execution_logs l JOIN generations g ON g.id=l.generation_id
            WHERE (:g='' OR l.generation_id=:g) AND (:s='' OR l.session_id=:s)
            GROUP BY l.generation_id,l.session_id,g.status,g.reason_code
            HAVING (:b IS NULL OR MAX(l.id)<:b)
            ORDER BY cursor_id DESC LIMIT 21""", g=generation_id,s=session_id,b=before)
    return {"items":items[:20],"next":items[19]["cursor_id"] if len(items)>20 else None}


@router.get("/outcomes/summary")
async def outcomes():
    async with engine.connect() as c:
        items = await rows(c, """SELECT status,reason_code,COUNT(*) AS total FROM generations
            WHERE status IN ('handed_off','failed') GROUP BY status,reason_code
            ORDER BY status,total DESC""")
    return {"items": items}


@router.get("/tokens/dashboard")
async def token_dashboard(limit: int = Query(30, ge=1, le=100),
                          session_id: str = Query("", max_length=32)):
    default_chat = (env.get("LLM_CHAT_MODEL") or "mock").strip()
    default_verifier = (env.get("LLM_VERIFIER_MODEL") or default_chat).strip()

    async with engine.connect() as c:
        gen_rows = await rows(c, """
            SELECT g.id AS generation_id, g.session_id, g.revision, g.status, g.reason_code, g.subjects,
                   s.title AS session_title,
                   q.seq AS question_seq, q.content AS question, q.created_at AS created_at,
                   m.content AS answer, m.citations AS citations,
                   ak.kind AS answer_kind
            FROM generations g
            JOIN sessions s ON s.id = g.session_id
            JOIN messages q ON q.id = g.user_message_id
            JOIN messages m ON m.id = g.assistant_message_id
            LEFT JOIN answer_kinds ak ON ak.message_id = m.id
            WHERE (:s = '' OR g.session_id = :s)
            ORDER BY q.created_at DESC, q.seq DESC
            LIMIT :lim
        """, s=session_id.strip(), lim=limit)

        recent_sessions = await rows(c, """
            SELECT s.id AS session_id, s.title, s.updated_at, COUNT(g.id) AS generation_count
            FROM sessions s
            JOIN generations g ON g.session_id = s.id
            GROUP BY s.id, s.title, s.updated_at
            ORDER BY s.updated_at DESC
            LIMIT 12
        """)

        logs_by_gen: dict[str, list[dict]] = {}
        if gen_rows:
            gids = [g["generation_id"] for g in gen_rows]
            sql = text("""
                SELECT id, generation_id, node_name, attempt, status, reason_code, duration_ms, details
                FROM agent_execution_logs
                WHERE generation_id IN :gids
                ORDER BY id
            """).bindparams(bindparam("gids", expanding=True))
            raw_logs = (await c.execute(sql, {"gids": gids})).mappings()
            for r in raw_logs:
                item = decode(r)
                if isinstance(item.get("details"), str):
                    try:
                        item["details"] = json.loads(item["details"])
                    except ValueError:
                        item["details"] = {}
                logs_by_gen.setdefault(item["generation_id"], []).append(item)

    items = []
    model_agg: dict[str, dict] = {}
    stage_agg: dict[str, dict] = {}
    route_agg: dict[str, dict] = {}

    total_prompt = 0
    total_answer = 0
    total_tokens = 0
    retry_wasted = 0
    cached_tokens = 0
    reasoning_tokens = 0
    model_usage_calls = 0
    local_estimate_calls = 0
    input_cost = 0.0
    output_cost = 0.0
    llm_call_count = 0

    # 计算同一会话内的轮次序号（正序 1..N）
    by_session_ordered: dict[str, list[str]] = {}
    for g in reversed(gen_rows):
        by_session_ordered.setdefault(g["session_id"], []).append(g["generation_id"])
    turn_lookup = {
        gid: idx + 1
        for gids in by_session_ordered.values()
        for idx, gid in enumerate(gids)
    }

    for g in gen_rows:
        gid = g["generation_id"]
        summary = summarize_generation_logs(
            generation=g,
            logs=logs_by_gen.get(gid, []),
            default_chat_model=default_chat,
            default_verifier_model=default_verifier,
            env=env,
        )
        cs = summary["cost_summary"]
        calls = summary["calls"]

        total_prompt += cs["prompt_tokens"]
        total_answer += cs["answer_tokens"]
        total_tokens += cs["total_tokens"]
        retry_wasted += cs["retry_wasted_tokens"]
        cached_tokens += int(cs["usage_details"].get("cached_tokens", 0)) + int(cs["usage_details"].get("prompt_cache_hit_tokens", 0))
        reasoning_tokens += int(cs["usage_details"].get("reasoning_tokens", 0))
        input_cost += cs["estimated_input_cost_cny"]
        output_cost += cs["estimated_output_cost_cny"]
        llm_call_count += len(calls)

        rkey = cs["route_path"]
        rb = route_agg.setdefault(rkey, {"route_path": rkey, "count": 0, "prompt_tokens": 0, "answer_tokens": 0, "total_tokens": 0})
        rb["count"] += 1
        rb["prompt_tokens"] += cs["prompt_tokens"]
        rb["answer_tokens"] += cs["answer_tokens"]
        rb["total_tokens"] += cs["total_tokens"]

        for call in calls:
            if call["token_source"] == "model_usage":
                model_usage_calls += 1
            else:
                local_estimate_calls += 1

            mkey = call["model"]
            mb = model_agg.setdefault(mkey, {
                "model": mkey, "calls": 0, "prompt_tokens": 0, "answer_tokens": 0,
                "total_tokens": 0, "estimated_cost_cny": 0.0,
            })
            mb["calls"] += 1
            mb["prompt_tokens"] += call["prompt_tokens"]
            mb["answer_tokens"] += call["answer_tokens"]
            mb["total_tokens"] += call["total_tokens"]
            mb["estimated_cost_cny"] = round(mb["estimated_cost_cny"] + call["estimated_total_cost_cny"], 6)

            skey = call["node_name"]
            sb = stage_agg.setdefault(skey, {
                "stage": skey, "label": call["label"], "calls": 0,
                "prompt_tokens": 0, "answer_tokens": 0, "total_tokens": 0, "duration_ms": 0,
            })
            sb["calls"] += 1
            sb["prompt_tokens"] += call["prompt_tokens"]
            sb["answer_tokens"] += call["answer_tokens"]
            sb["total_tokens"] += call["total_tokens"]
            sb["duration_ms"] += call["duration_ms"]

        q_clean = (g["question"] or "").strip().replace("\n", " ")
        items.append({
            "generation_id": gid,
            "session_id": g["session_id"],
            "session_title": g["session_title"],
            "turn_index": turn_lookup.get(gid, 1),
            "created_at": g["created_at"],
            "status": g["status"],
            "answer_kind": g["answer_kind"],
            "reason_code": g["reason_code"],
            "subjects": g["subjects"] or [],
            "question_preview": q_clean[:72] + ("…" if len(q_clean) > 72 else ""),
            "cost_summary": cs,
            "calls": calls,
        })

    gen_count = len(items)
    by_route = [
        {
            "route_path": r["route_path"],
            "count": r["count"],
            "avg_prompt_tokens": round(r["prompt_tokens"] / r["count"]) if r["count"] else 0,
            "avg_answer_tokens": round(r["answer_tokens"] / r["count"]) if r["count"] else 0,
            "avg_total_tokens": round(r["total_tokens"] / r["count"]) if r["count"] else 0,
            "total_tokens": r["total_tokens"],
        }
        for r in sorted(route_agg.values(), key=lambda x: x["total_tokens"], reverse=True)
    ]
    by_stage = [
        {
            **s,
            "avg_duration_ms": round(s["duration_ms"] / s["calls"]) if s["calls"] else 0,
        }
        for s in sorted(stage_agg.values(), key=lambda x: x["total_tokens"], reverse=True)
    ]
    by_model = sorted(model_agg.values(), key=lambda x: x["total_tokens"], reverse=True)

    return {
        "overview": {
            "generation_count": gen_count,
            "llm_call_count": llm_call_count,
            "total_prompt_tokens": total_prompt,
            "total_answer_tokens": total_answer,
            "total_tokens": total_tokens,
            "avg_tokens_per_generation": round(total_tokens / gen_count) if gen_count else 0,
            "max_tokens_per_generation": max((x["cost_summary"]["total_tokens"] for x in items), default=0),
            "retry_wasted_tokens": retry_wasted,
            "cached_tokens": cached_tokens,
            "reasoning_tokens": reasoning_tokens,
            "model_usage_calls": model_usage_calls,
            "local_estimate_calls": local_estimate_calls,
            "estimated_input_cost_cny": round(input_cost, 6),
            "estimated_output_cost_cny": round(output_cost, 6),
            "estimated_total_cost_cny": round(input_cost + output_cost, 6),
            "configured_chat_model": default_chat,
            "configured_verifier_model": default_verifier,
            "pricing_note": PRICING_NOTE,
        },
        "by_model": by_model,
        "by_stage": by_stage,
        "by_route": by_route,
        "sessions": recent_sessions,
        "items": items,
    }


@router.get("/{generation_id}")
async def detail(generation_id: str):
    async with engine.connect() as c:
        items = await rows(c, """SELECT id,node_name,attempt,status,reason_code,duration_ms,details
            FROM agent_execution_logs WHERE generation_id=:g ORDER BY id""",g=generation_id)
    for item in items:
        if isinstance(item["details"], str):
            item["details"] = json.loads(item["details"])
    return {"items":items}
