"""仅记录运行元数据，任务结束后批量提交。"""
import asyncio
import json
import logging
from time import monotonic


class Trace:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.events = []

    def add(self, name, start, status, reason="", **details):
        if self.enabled:
            self.events.append(dict(node=name, status=status, reason=reason or None,
                ms=int((monotonic()-start)*1000), attempt=1+sum(e["node"]==name for e in self.events),
                info=json.dumps(details, ensure_ascii=False)))

    def wrap(self, name, func):
        async def call(state):
            start = monotonic()
            try:
                out = await func(state)
            except BaseException as exc:
                self.add(name, start, "failed", type(exc).__name__)
                raise
            details = {k: out[k] for k in ("strategy", "verdict", "verified", "attempts", "review_action") if k in out}
            if "decision" in out:
                d = out["decision"]
                details.update(relation=d.relation, intent=d.intent, kind=d.question_type, dependency=d.knowledge_dependency,
                               independent=d.can_answer_independently, suggested=d.suggested_action)
                if d.standalone_question:
                    details["standalone"] = d.standalone_question[:120]
            if "evidence" in out:
                details["chunks"] = [e.chunk_id for e in out["evidence"]]
            if "result" in out:
                details["answer"] = out["result"].answer_kind or out["result"].status
            self.add(name, start, "ok", out.get("reason"), **details)
            return out
        return call

    async def save(self, ctx):
        if not self.events:
            return
        from ..storage import engine
        from sqlalchemy import text
        try:
            async with asyncio.timeout(4), engine.begin() as c:
                await c.execute(text("""INSERT INTO agent_execution_logs
                    (generation_id,session_id,node_name,attempt,status,reason_code,duration_ms,details)
                    VALUES(:g,:s,:node,:attempt,:status,:reason,:ms,:info)"""),
                    [dict(e,g=ctx.generation_id,s=ctx.session_id) for e in self.events])
        except Exception as exc:
            logging.warning("agent trace write failed %s", type(exc).__name__)
