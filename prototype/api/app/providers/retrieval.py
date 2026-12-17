"""检索接口及示例检索。"""
import re
from typing import Literal, Protocol

from ..agents.state import DialogueContext, Evidence


class RetrievalProvider(Protocol):
    async def search(self, query: str, scope: tuple[str, ...]) -> list[Evidence]: ...
    async def assess(self, context: DialogueContext, evidence: tuple[Evidence, ...]) -> Literal["pass", "insufficient_evidence", "irrelevant", "conflicting_evidence"]: ...


QUESTION = "如何理解一元二次方程的判别式"
SAMPLE = Evidence("demo-math-discriminant", "demo-v1", "math", "示例资料", "一元二次方程",
                  "对于实系数一元二次方程 ax²+bx+c=0（a≠0），判别式是 Δ=b²−4ac。"
                  "Δ>0 时有两个不同实根，Δ=0 时有两个相等实根，Δ<0 时没有实根。")


def question_key(text):
    return re.sub(r"^(你好|您好)[，,！! ]*", "", text.strip()).rstrip("？?。！!")


class MockRetrieval:
    async def search(self, query, scope):
        return [SAMPLE] if "math" in scope and "一元二次方程" in query and "判别式" in query else []

    async def assess(self, context, evidence):
        key = question_key(context.question)
        if key in {"这道题该怎么做", "这题怎么做", "怎么做"} and context.history:
            key = question_key(context.history[-1])
        return "pass" if key == QUESTION and SAMPLE in evidence else "insufficient_evidence"

class MilvusRetrieval:
    def __init__(self, model):
        self.model = model

    async def search(self, query, scope):
        import asyncio
        import logging
        from ..storage import engine, rows
        from ..agents.tools import ProviderUnavailable
        from . import vectors as v

        if not scope:
            return []
        try:
            async with engine.connect() as c:
                books = await rows(c, """SELECT b.active,b.subject_id,j.index_build_id FROM kb_books b
                    JOIN knowledge_ingest_jobs j ON j.id=b.active JOIN subjects s ON s.id=b.subject_id
                    WHERE s.enabled=1 AND j.status='published'""")
            books = [b for b in books if b["subject_id"] in scope]
            if not books:
                return []
            if any(b["index_build_id"] != v.build for b in books):
                raise ProviderUnavailable()
            vector, = await v.embed([query])
            limit = max(v.top, 20) if re.search(r"第\s*\d+\s*页", query) else v.top
            hits = await asyncio.to_thread(v.search, vector, [b["active"] for b in books], scope, limit)
            if not hits:
                return []
            from sqlalchemy import bindparam, text
            sql = text("""SELECT k.*,b.revision,b.id document_id,b.subject_id,j.title,j.grade,j.edition
                FROM kb_chunks k JOIN kb_books b ON b.active=k.job_id
                JOIN knowledge_ingest_jobs j ON j.id=b.active JOIN subjects s ON s.id=b.subject_id
                WHERE k.chunk_id IN :ids AND b.subject_id IN :scope AND j.status='published'
                AND j.index_build_id=:build AND s.enabled=1""").bindparams(
                    bindparam("ids", expanding=True), bindparam("scope", expanding=True))
            async with engine.connect() as c:
                data = (await c.execute(sql,dict(ids=[x["chunk_id"] for x in hits],scope=scope,build=v.build))).mappings()
                parts = {p["chunk_id"]:p for p in data}
            result = []
            for hit in hits:
                p = parts.get(hit["chunk_id"])
                meta = hit["entity"]
                if (p and p["job_id"] == meta["document_version"]
                        and meta["content_hash"] == p["content_hash"] == v.digest(p["body"])):
                    result.append(Evidence(p["chunk_id"],p["job_id"],p["subject_id"],p["title"],
                        p["chapter"],p["body"],p["page"],p["end_page"],p["document_id"],
                        p["revision"],p["grade"],p["edition"]))
            return result
        except Exception as exc:
            logging.warning("Milvus retrieval %s",type(exc).__name__)
            raise ProviderUnavailable() from None

    async def assess(self, context, evidence):
        return await self.model.assess(context,evidence)
