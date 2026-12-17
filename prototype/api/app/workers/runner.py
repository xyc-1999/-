"""Redis 派送任务；MySQL 行锁、租约和版本号裁决执行权。"""

import asyncio
import json
import logging
import random
import sys
from dataclasses import asdict

from redis.exceptions import ResponseError

from ..agents.graph import CourseAgent
from ..agents.state import DialogueContext
from ..providers.llm_model import create_model
from ..providers.retrieval import MockRetrieval, MilvusRetrieval
from ..services.domain import event, parsed, transfer
from ..storage import engine, env, execute, one, redis, rows, stream, uid

group = env.get("AI_STREAM_GROUP", "ai-workers")
consumer = uid()
lease = int(env.get("TASK_LEASE_SECONDS", 30))
max_attempts = int(env.get("JOB_MAX_ATTEMPTS", 3))
JOB = """SELECT j.*,g.session_id,g.revision,g.assistant_message_id,g.subjects,g.user_message_id,
    j.lease_until>UTC_TIMESTAMP(6) AS leased,q.content AS question,TIMESTAMPDIFF(MICROSECOND,UTC_TIMESTAMP(6),g.deadline)/1000000 AS remaining,
    g.queue_deadline<UTC_TIMESTAMP(6) AS overdue FROM task_jobs j JOIN generations g ON j.generation_id=g.id
    JOIN messages q ON q.id=g.user_message_id WHERE j.id=:j"""


async def locked(c, jid):
    j = await one(c, JOB, j=jid)
    if not j:
        return None, None
    s = await one(c, "SELECT * FROM sessions WHERE id=:s FOR UPDATE", s=j["session_id"])
    j = await one(c, JOB + " FOR UPDATE", j=jid)
    if (
        s["active_generation_id"] != j["generation_id"]
        or s["revision"] != j["revision"]
    ):
        return None, None
    return j, s


async def finish(c, j, s, status, reason=None, hid=None):
    await execute(
        c,
        "UPDATE generations SET status=:st,reason_code=:r,handoff_id=:h WHERE id=:g",
        st=status,
        r=reason,
        h=hid,
        g=j["generation_id"],
    )
    await execute(
        c,
        "UPDATE task_jobs SET state=:st,token=NULL WHERE id=:id",
        st=status,
        id=j["id"],
    )
    await execute(
        c, "UPDATE sessions SET active_generation_id=NULL WHERE id=:s", s=s["id"]
    )
    await execute(
        c,
        "UPDATE messages SET status=:st WHERE id=:m",
        st=status,
        m=j["assistant_message_id"],
    )


def ids(j):
    return {
        "session_id": j["session_id"],
        "revision": j["revision"],
        "generation_id": j["generation_id"],
        "message_id": j["assistant_message_id"],
    }


class Actions:
    def __init__(self, jid):
        self.jid = jid

    async def current(self, c, ctx):
        j, s = await locked(c, self.jid)
        if (
            not j
            or j["token"] != ctx.execution_token
            or j["state"] != "running"
            or not j["leased"]
        ):
            raise StaleJob()
        return j, s

    async def publish(self, ctx, result, clarification_count):
        async with engine.begin() as c:
            j, s = await self.current(c, ctx)
            for e in result.evidence:
                if e.document_id:
                    if not await one(c, """SELECT b.id FROM kb_books b JOIN subjects s ON s.id=b.subject_id
                        JOIN kb_chunks k ON k.job_id=b.active WHERE b.id=:d AND b.active=:v AND b.revision=:r
                        AND s.enabled=1 AND b.subject_id=:sub AND k.chunk_id=:k AND k.body=:body FOR SHARE""",
                        d=e.document_id,v=e.version,r=e.publication_revision,sub=e.subject_id,k=e.chunk_id,body=e.text):
                        await divert(c,j,s,"insufficient_evidence")
                        return
                    continue
                if not await one(
                    c,
                    "SELECT d.id FROM knowledge_documents d JOIN subjects s ON d.subject_id=s.id WHERE s.id=:id AND s.enabled=1 AND d.id=:chunk AND d.status='published' FOR SHARE",
                    id=e.subject_id,
                    chunk=e.chunk_id,
                ):
                    await divert(c, j, s, "insufficient_evidence")
                    return
            if j["remaining"] <= 0:
                await fail_job(c, j, s, "task_timeout")
                return
            await finish(c, j, s, "completed")
            await execute(
                c,
                "UPDATE sessions SET clarifications=:n WHERE id=:s",
                s=s["id"],
                n=clarification_count,
            )
            await execute(
                c,
                "UPDATE messages SET content=:t,citations=:e WHERE id=:m",
                t=result.message,
                e=json.dumps([asdict(e) for e in result.evidence]),
                m=j["assistant_message_id"],
            )
            await execute(
                c, "INSERT INTO answer_kinds(message_id,kind) VALUES(:m,:kind)",
                m=j["assistant_message_id"], kind=result.answer_kind,
            )
            for offset in range(0, len(result.message), 32):
                await event(
                    c,
                    s["owner_id"],
                    "message.delta",
                    dict(
                        **ids(j),
                        seq=offset // 32 + 1,
                        answer_kind=result.answer_kind,
                        delta=result.message[offset : offset + 32],
                    ),
                )
            await event(
                c,
                s["owner_id"],
                "message.completed",
                dict(**ids(j), status="completed", finish_reason="stop"),
            )

    async def create_teacher_handoff(self, ctx, reason, attempts, evidence):
        async with engine.begin() as c:
            j, s = await self.current(c, ctx)
            h = await divert(c, j, s, reason, attempts, evidence)
            return h["id"], h["status"]


class StaleJob(Exception):
    pass


async def divert(c, j, s, reason, attempts=0, evidence=()):
    h = await transfer(c, s, parsed(j["subjects"]), reason, attempts, evidence)
    await finish(c, j, s, "handed_off", reason, h["id"])
    await event(
        c,
        s["owner_id"],
        "generation.handed_off",
        dict(
            **ids(j), reason_code=reason, handoff_id=h["id"], handoff_status=h["status"]
        ),
    )
    return h


async def fail_job(c, j, s, reason):
    await finish(c, j, s, "failed", reason)
    notice = "答疑服务暂时不可用，请重新尝试或主动转接教师。"
    if reason == "handoff_failed":
        notice = "转接未确认，请刷新后查看状态。"
    await execute(c, "UPDATE messages SET content=:t WHERE id=:m",
                  t=notice, m=j["assistant_message_id"])
    await event(c, s["owner_id"], "generation.failed", dict(**ids(j), reason_code=reason))
    await execute(c, "INSERT IGNORE INTO dead_jobs(job_id,reason,attempt) VALUES(:j,:r,:n)",
                  j=j["id"], r=reason, n=j["attempt"])


async def load_conversation(c, job):
    # 重试时以原问题为界，不能引用其后才出现的消息。
    recent = await rows(c, """
        SELECT m.role,m.content FROM messages m JOIN messages q ON q.id=:question
        WHERE m.session_id=:session AND m.revision=:revision AND m.seq<q.seq
          AND m.status='completed' AND m.role IN ('user','assistant','teacher')
          AND m.content<>'' ORDER BY m.seq DESC LIMIT :window_size""",
        question=job["user_message_id"], session=job["session_id"], revision=job["revision"],
        window_size=max(0, min(40, int(env.get("MEMORY_WINDOW_MESSAGES", 20)))))
    budget = max(500, int(env.get("MEMORY_MAX_CHARS", 8000)))
    per_message = max(200, int(env.get("MEMORY_PER_MESSAGE_CHARS", 2000)))
    remaining = budget
    result = []
    for row in recent:
        text = row["content"]
        if len(text) > per_message:
            # 单条超长消息保留首尾，避免理科解答的最终结论和验算被截断。
            head = per_message * 3 // 5
            tail = per_message - head - 3
            text = text[:head].rstrip() + "\n…\n" + text[-tail:].lstrip()
        if len(text) > remaining:
            if not result:
                head = remaining * 3 // 5
                tail = remaining - head - 3
                text = text[:head].rstrip() + "\n…\n" + text[-tail:].lstrip() if tail > 20 else text[-remaining:]
                result.append((row["role"], text))
            break
        result.append((row["role"], text))
        remaining -= len(text)
    return tuple(reversed(result))


async def process(entry):
    jid = entry["job"]
    async with engine.begin() as c:
        j, s = await locked(c, jid)
        if not j or j["version"] != int(entry["version"]) or j["state"] != "ready":
            return
        if j["remaining"] <= 0 or j["overdue"] and not j["attempt"]:
            await fail_job(c, j, s, "task_timeout")
            return
        token = uid()
        await execute(
            c,
            "UPDATE task_jobs SET state='running',attempt=attempt+1,token=:t,lease_until=TIMESTAMPADD(SECOND,:l,UTC_TIMESTAMP()) WHERE id=:j",
            j=jid,
            t=token,
            l=lease,
        )
        await execute(
            c,
            "UPDATE generations SET status='running' WHERE id=:g",
            g=j["generation_id"],
        )
        for kind in ("generation.started", "agent.status"):
            await event(c, s["owner_id"], kind, dict(**ids(j), stage="understand"))
        conversation = await load_conversation(c, j)
        ctx = DialogueContext(
            s["id"],
            s["revision"],
            j["generation_id"],
            j["question"],
            tuple(parsed(j["subjects"])),
            asyncio.get_running_loop().time()
            + min(
                float(j["remaining"]), int(env.get("GENERATION_TIMEOUT_SECONDS", 60))
            ),
            token,
            history=tuple(text for role, text in conversation if role == "user"),
            conversation=conversation,
            clarification_count=s["clarifications"],
        )

    async def renew():
        while True:
            await asyncio.sleep(max(1, lease / 3))
            async with engine.begin() as conn:
                updated = await execute(
                    conn,
                    "UPDATE task_jobs j JOIN generations g ON g.id=j.generation_id SET j.lease_until=TIMESTAMPADD(SECOND,:l,UTC_TIMESTAMP(6)) WHERE j.id=:j AND j.token=:t AND j.state='running' AND j.lease_until>UTC_TIMESTAMP(6) AND g.deadline>UTC_TIMESTAMP(6)",
                    l=lease,
                    j=jid,
                    t=token,
                )
                if not updated.rowcount:
                    return

    from ..services.agent_trace import Trace
    trace = Trace(env.get("AGENT_TRACE_ENABLED", "true").lower() == "true")
    import httpx
    heartbeat = asyncio.create_task(renew())
    client = None
    try:
        model = create_model(env)
        if hasattr(model, "client"):
            client = model.client = httpx.AsyncClient()
        actions = Actions(jid)
        result = await CourseAgent(
            model,
            MilvusRetrieval(model) if env.get("RETRIEVAL_PROVIDER") == "milvus" else MockRetrieval(),
            actions,
            int(env.get("MAX_RETRIEVAL_ATTEMPTS", 2)),
            int(env.get("MAX_CLARIFICATION_ROUNDS", 2)),
            general_enabled=env.get("AGENT_GENERAL_ANSWER_ENABLED", "true").lower() == "true",
            corrections=max(0,min(1,int(env.get("AGENT_MAX_CORRECTION_ATTEMPTS", 1)))),
            trace=trace,
        ).run(ctx)
        if result.status in ("failed", "handoff_failed"):
            async with engine.begin() as c:
                j, s = await actions.current(c, ctx)
                await fail_job(c, j, s, "provider_unavailable" if result.status == "failed" else result.status)
    except StaleJob:
        pass
    finally:
        heartbeat.cancel()
        await asyncio.gather(heartbeat, return_exceptions=True)
        if client is not None:
            await client.aclose()
        await trace.save(ctx)


async def dispatch():
    owner = uid()
    async with engine.begin() as c:
        items = await rows(
            c,
            """SELECT o.job_id,o.version FROM outbox_events o LEFT JOIN job_schedule js ON js.job_id=o.job_id WHERE o.sent=0 AND (js.next_run_at IS NULL OR js.next_run_at<=UTC_TIMESTAMP(6)) AND NOT EXISTS
            (SELECT 1 FROM dispatch_leases l WHERE l.job_id=o.job_id AND l.version=o.version AND l.lease_until>UTC_TIMESTAMP(6))
            LIMIT 32 FOR UPDATE SKIP LOCKED""",
        )
        for item in items:
            await execute(
                c,
                "REPLACE INTO dispatch_leases VALUES(:job_id,:version,:t,TIMESTAMPADD(SECOND,30,UTC_TIMESTAMP(6)))",
                **item,
                t=owner,
            )
    for item in items:
        await redis.xadd(stream, {"job": item["job_id"], "version": item["version"]})
        async with engine.begin() as c:
            await execute(
                c,
                "UPDATE outbox_events o JOIN dispatch_leases l USING(job_id,version) SET o.sent=1 WHERE o.job_id=:job_id AND o.version=:version AND l.owner_token=:t",
                **item,
                t=owner,
            )
    async with engine.connect() as c:
        dead = await rows(
            c, "SELECT job_id,reason,attempt FROM dead_jobs WHERE sent=0 LIMIT 10"
        )
    for item in dead:
        await redis.xadd(stream.rsplit(":", 1)[0] + ":dead", item)
        async with engine.begin() as c:
            await execute(
                c, "UPDATE dead_jobs SET sent=1 WHERE job_id=:j", j=item["job_id"]
            )
    await asyncio.sleep(0.2)


async def consume():
    try:
        await redis.xgroup_create(stream, group, id="0", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise
    reclaimed = await redis.xautoclaim(
        stream,
        group,
        consumer,
        int(env.get("STREAM_RECLAIM_IDLE_MS", 90000)),
        "0-0",
        count=1,
    )
    entries = reclaimed[1]
    if not entries:
        batches = await redis.xreadgroup(
            group, consumer, {stream: ">"}, count=1, block=2000
        )
        entries = batches[0][1] if batches else []
    for eid, data in entries:
        if (
            not isinstance(data.get("job"), str)
            or not str(data.get("version", "")).isdigit()
        ):
            await redis.xadd(
                stream.rsplit(":", 1)[0] + ":dead",
                {"entry_id": eid, "reason": "invalid_delivery"},
            )
            await redis.xack(stream, group, eid)
            continue
        await process(data)
        await redis.xack(stream, group, eid)


async def reconcile():
    async with engine.begin() as c:
        jobs = await rows(
            c,
            """SELECT j.id FROM task_jobs j JOIN generations g ON g.id=j.generation_id WHERE
        (j.state='running' AND j.lease_until<UTC_TIMESTAMP()) OR
        (j.state='ready' AND (g.deadline<UTC_TIMESTAMP() OR (j.attempt=0 AND g.queue_deadline<UTC_TIMESTAMP()))) LIMIT 50""",
        )
        for job in jobs:
            j, s = await locked(c, job["id"])
            if not j:
                continue
            if (
                j["remaining"] <= 0
                or j["state"] == "ready"
                and not j["attempt"]
                and j["overdue"]
                or (j["attempt"] >= max_attempts and not j["leased"])
            ):
                await fail_job(c, j, s, "task_timeout")
            elif j["state"] == "running":
                result = await execute(
                    c,
                    "UPDATE task_jobs SET version=version+1,state='ready',token=NULL WHERE id=:id AND lease_until<UTC_TIMESTAMP()",
                    id=j["id"],
                )
                if result.rowcount:
                    delay = (2 if j["attempt"] == 1 else 8) + random.random()
                    await execute(
                        c,
                        "REPLACE INTO job_schedule VALUES(:j,TIMESTAMPADD(MICROSECOND,:us,UTC_TIMESTAMP(6)))",
                        j=j["id"],
                        us=int(delay * 1000000),
                    )
                    await execute(
                        c,
                        "INSERT INTO outbox_events(job_id,version) VALUES(:j,:v)",
                        j=j["id"],
                        v=j["version"] + 1,
                    )
                    await execute(
                        c,
                        "UPDATE generations SET status='retry_wait' WHERE id=:g",
                        g=j["generation_id"],
                    )
                    await event(c, s["owner_id"], "generation.retry_wait", ids(j))
        lost = await rows(
            c,
            """SELECT j.id FROM task_jobs j JOIN outbox_events o ON o.job_id=j.id AND o.version=j.version
            JOIN dispatch_leases l ON l.job_id=j.id AND l.version=j.version JOIN generations g ON g.id=j.generation_id
            WHERE j.state='ready' AND o.sent=1 AND g.queue_deadline>UTC_TIMESTAMP(6)
            AND l.lease_until<TIMESTAMPADD(SECOND,20,UTC_TIMESTAMP(6)) LIMIT 20""",
        )
        for item in lost:
            j, s = await locked(c, item["id"])
            if j and j["state"] == "ready":
                await execute(
                    c, "UPDATE task_jobs SET version=version+1 WHERE id=:j", j=j["id"]
                )
                await execute(
                    c,
                    "INSERT INTO outbox_events(job_id,version) VALUES(:j,:v)",
                    j=j["id"],
                    v=j["version"] + 1,
                )
        expired = await rows(
            c,
            "SELECT h.id,h.session_id FROM handoffs h JOIN handoff_claims t ON t.handoff_id=h.id WHERE t.expires_at<=UTC_TIMESTAMP(6) LIMIT 20",
        )
        for item in expired:
            s = await one(
                c,
                "SELECT * FROM sessions WHERE id=:id FOR UPDATE",
                id=item["session_id"],
            )
            updated = await execute(
                c,
                "UPDATE handoffs h JOIN handoff_claims t ON t.handoff_id=h.id SET h.status='pending',teacher_id=NULL WHERE h.id=:h AND h.status='assigned' AND t.expires_at<=UTC_TIMESTAMP(6)",
                h=item["id"],
            )
            if updated.rowcount:
                await execute(
                    c,
                    "UPDATE sessions SET state='human_pending' WHERE id=:s",
                    s=s["id"],
                )
                await event(
                    c,
                    s["owner_id"],
                    "handoff.updated",
                    {
                        "session_id": s["id"],
                        "revision": s["revision"],
                        "handoff_id": item["id"],
                        "handoff_status": "pending",
                    },
                )
            await execute(
                c,
                "DELETE FROM handoff_claims WHERE handoff_id=:h AND expires_at<=UTC_TIMESTAMP(6)",
                h=item["id"],
            )
        await execute(
            c, "DELETE FROM export_files WHERE expires_at<=UTC_TIMESTAMP() LIMIT 100"
        )
        await execute(
            c, "DELETE FROM account_sessions WHERE expires_at<=UTC_TIMESTAMP() LIMIT 100"
        )
        await execute(
            c,
            "DELETE FROM events WHERE created_at<TIMESTAMPADD(HOUR,-:hours,UTC_TIMESTAMP()) LIMIT 500",
            hours=int(env.get("EVENT_RETENTION_HOURS", 24)),
        )
    await asyncio.sleep(1)


async def loop(step):
    create_model(env)
    while True:
        try:
            await step()
        except Exception as exc:  # noqa: BLE001 - isolate individual job failures
            logging.getLogger(__name__).error(
                "后台任务暂时失败：%s", type(exc).__name__
            )
            await asyncio.sleep(2)


async def main():
    step = {"dispatcher": dispatch, "worker": consume, "reconciler": reconcile}[
        sys.argv[1]
    ]
    concurrency = int(env.get("AI_WORKER_CONCURRENCY", 2)) if step is consume else 1
    await asyncio.gather(*(loop(step) for _ in range(concurrency)))


if __name__ == "__main__":
    asyncio.run(main())
