"""MySQL outbox + Redis Streams，任务租约过期后重新派送。"""
import asyncio
import logging

from redis.exceptions import ResponseError

from ..storage import engine, env, execute, one, redis, rows, uid
from ..providers import vectors as v
from ..services.textbook import InvalidDocument, chunks, parse

stream = env["REDIS_KEY_PREFIX"] + ":stream:kb"
group = env["KB_STREAM_GROUP"]
lease = int(env["TASK_LEASE_SECONDS"])
tries = int(env["JOB_MAX_ATTEMPTS"])
log = logging.getLogger(__name__)


async def dispatch():
    while True:
        try:
            async with engine.begin() as c:
                expired = await rows(c, """SELECT id,attempt FROM knowledge_ingest_jobs
                    WHERE status='running' AND lease_until<UTC_TIMESTAMP(6) FOR UPDATE SKIP LOCKED""")
                for j in expired:
                    status = "failed" if j["attempt"] >= tries else "queued"
                    await execute(c, """UPDATE knowledge_ingest_jobs SET status=:s,token=NULL,
                        last_error_code='LEASE_EXPIRED' WHERE id=:j""", s=status, j=j["id"])
                    if status == "queued":
                        await execute(c, "REPLACE INTO kb_outbox(job_id,epoch,available_at) VALUES(:id,:a,UTC_TIMESTAMP(6))",
                                      id=j["id"], a=j["attempt"] + 1)
                due = await rows(c, """SELECT * FROM kb_outbox WHERE available_at<=UTC_TIMESTAMP(6)
                    LIMIT 20 FOR UPDATE SKIP LOCKED""")
                for item in due:
                    await execute(c, """UPDATE kb_outbox SET available_at=TIMESTAMPADD(SECOND,20,UTC_TIMESTAMP(6))
                        WHERE job_id=:job_id""", job_id=item["job_id"])
            for item in due:
                await redis.xadd(stream, {"job": item["job_id"], "epoch": item["epoch"]})
        except Exception as e:
            log.warning("KB dispatch %s", type(e).__name__)
        await asyncio.sleep(1)


async def renew(jid, token):
    while True:
        await asyncio.sleep(lease / 3)
        async with engine.begin() as c:
            r = await execute(c, """UPDATE knowledge_ingest_jobs SET lease_until=TIMESTAMPADD(SECOND,:l,UTC_TIMESTAMP(6))
                WHERE id=:j AND token=:t AND status='running' AND lease_until>UTC_TIMESTAMP(6)""",
                              j=jid, t=token, l=lease)
            if not r.rowcount:
                return


async def ingest(jid, epoch):
    token = uid()
    async with engine.begin() as c:
        job = await one(c, """SELECT j.*,b.subject_id FROM knowledge_ingest_jobs j
            JOIN kb_books b ON b.id=j.document_id WHERE j.id=:j AND j.status='queued'
            AND j.attempt+1=:a FOR UPDATE""", j=jid, a=epoch)
        if not job:
            return
        await execute(c, """UPDATE knowledge_ingest_jobs SET status='running',progress=5,
            last_error_code=NULL,token=:t,attempt=:a,lease_until=TIMESTAMPADD(SECOND,:l,UTC_TIMESTAMP(6))
            WHERE id=:j""", t=token, a=epoch, j=jid, l=lease)
        await execute(c, "DELETE FROM kb_outbox WHERE job_id=:j", j=jid)
        raw = await one(c, "SELECT body FROM kb_originals WHERE job_id=:j", j=jid)

    async def owned(c):
        if not await one(c, """SELECT id FROM knowledge_ingest_jobs WHERE id=:j AND token=:t
            AND lease_until>UTC_TIMESTAMP(6) FOR UPDATE""", j=jid, t=token):
            raise RuntimeError("STALE")

    heartbeat = asyncio.create_task(renew(jid, token))
    stage = "PARSE_FAILED"
    try:
        if job["index_build_id"] != v.build or v.digest(raw["body"]) != job["file_hash"]:
            raise InvalidDocument("BUILD_OR_FILE_CHANGED")
        parser, lines = await asyncio.to_thread(parse, raw["body"], job["suffix"])
        parts = list(chunks(lines, job["title"], int(env["KB_CHUNK_SIZE"]), int(env["KB_CHUNK_OVERLAP"])))
        if not parts:
            raise InvalidDocument("NO_CONTENT")
        for i, p in enumerate(parts):
            h = v.digest(p["body"])
            p.update(chunk_id=v.digest(f"{jid}:{v.rule}:{i}:{h}"), ordinal=i, content_hash=h, job_id=jid)
        async with engine.begin() as c:
            await owned(c)
            old = await rows(c, "SELECT chunk_id FROM kb_chunks WHERE job_id=:j ORDER BY ordinal", j=jid)
            if old and [x["chunk_id"] for x in old] != [p["chunk_id"] for p in parts]:
                raise InvalidDocument("MANIFEST_CHANGED")
            if not old:
                from sqlalchemy import text
                await c.execute(text("""INSERT INTO kb_chunks VALUES(:chunk_id,:job_id,:ordinal,:chapter,
                    :page,:end_page,:first_block,:last_block,:content_hash,:body)"""), parts)
            await execute(c, "UPDATE knowledge_ingest_jobs SET parser=:p,progress=15 WHERE id=:j", p=parser, j=jid)
        for i in range(0, len(parts), v.batch):
            stage = "EMBEDDING_FAILED"
            batch = parts[i:i+v.batch]
            vectors = await v.embed([p["chapter"] + "\n" + p["body"] for p in batch])
            stage = "INDEX_FAILED"
            await asyncio.to_thread(v.upsert, job, batch, vectors)
            async with engine.begin() as c:
                await owned(c)
                await execute(c, "UPDATE knowledge_ingest_jobs SET progress=:p WHERE id=:j",
                              j=jid, p=15+80*(i+len(batch))//len(parts))
        if not await asyncio.to_thread(v.search, vectors[-1], [jid], [job["subject_id"]], 1):
            raise ValueError("NOT_VISIBLE")
        async with engine.begin() as c:
            await owned(c)
            await execute(c, """UPDATE knowledge_ingest_jobs SET status='index_ready',progress=100,
                token=NULL WHERE id=:j""", j=jid)
    except Exception as e:
        code = str(e) if isinstance(e, InvalidDocument) else stage
        log.warning("KB %s %s %s", jid, code, type(e).__name__)
        retry = epoch < tries and stage != "PARSE_FAILED" and not isinstance(e, InvalidDocument)
        async with engine.begin() as c:
            await owned(c)
            await execute(c, """UPDATE knowledge_ingest_jobs SET status=:s,last_error_code=:code,
                token=NULL WHERE id=:j""", j=jid, s="queued" if retry else "failed", code=code)
            if retry:
                await execute(c, "INSERT INTO kb_outbox VALUES(:j,:a,TIMESTAMPADD(SECOND,5,UTC_TIMESTAMP(6)))", j=jid, a=epoch+1)
    finally:
        heartbeat.cancel()
        await asyncio.gather(heartbeat, return_exceptions=True)


async def consume():
    name = uid()
    while True:
        try:
            try:
                await redis.xgroup_create(stream, group, id="0", mkstream=True)
            except ResponseError as e:
                if "BUSYGROUP" not in str(e):
                    raise
            pending = await redis.xautoclaim(stream, group, name, int(env["STREAM_RECLAIM_IDLE_MS"]), "0-0", count=1)
            items = pending[1]
            if not items:
                result = await redis.xreadgroup(group, name, {stream: ">"}, count=1, block=2000)
                items = result[0][1] if result else []
            for mid, msg in items:
                await ingest(msg["job"], int(msg["epoch"]))
                await redis.xack(stream, group, mid)
                await redis.xdel(stream, mid)
        except Exception as e:
            log.warning("KB consume %s", type(e).__name__)
            await asyncio.sleep(2)


async def main():
    await asyncio.to_thread(v.connect, True)
    await asyncio.gather(dispatch(), *(consume() for _ in range(int(env["KB_WORKER_CONCURRENCY"]))))


if __name__ == "__main__":
    asyncio.run(main())
