from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from ..auth.session import identity, role
from ..services.domain import fail
from ..storage import engine, execute, one, rows, uid


async def administrator(*, actor: Annotated[dict, Depends(identity)]):
    role(actor, "admin")
    return actor["id"]


router = APIRouter(prefix="/admin", dependencies=[Depends(administrator)])


class Subject(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    enabled: bool = True
    sort_order: int = 0


class SubjectEdit(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=128)
    enabled: bool | None = None
    sort_order: int | None = None


@router.post("/subjects", status_code=201)
async def create(body: Subject):
    async with engine.begin() as c:
        await execute(
            c,
            "INSERT INTO subjects(id,code,name,enabled,sort_order) VALUES(:code,:code,:name,:enabled,:sort_order)",
            **body.model_dump(),
        )
        return dict(id=body.code, **body.model_dump())


@router.patch("/subjects/{id}")
async def edit(
    *, id: str, body: SubjectEdit, user: Annotated[str, Depends(administrator)]
):
    async with engine.begin() as c:
        if not await one(c, "SELECT id FROM subjects WHERE id=:id FOR UPDATE", id=id):
            fail(404, "SUBJECT_NOT_FOUND")
        await execute(
            c,
            "UPDATE subjects SET name=COALESCE(:name,name),enabled=COALESCE(:enabled,enabled),sort_order=COALESCE(:sort_order,sort_order) WHERE id=:id",
            id=id,
            **body.model_dump(),
        )
        await execute(
            c,
            "INSERT INTO audit_log(actor,action,object_id) VALUES(:u,'subject.update',:s)",
            u=user,
            s=id,
        )
        return dict(await one(c, "SELECT * FROM subjects WHERE id=:id", id=id))


@router.get("/metrics")
async def metrics():
    async with engine.connect() as c:
        return {
            name: await rows(
                c, f"SELECT status,COUNT(*) AS count FROM {name} GROUP BY status"
            )
            for name in ("generations", "handoffs")
        }


@router.post("/log-exports", status_code=201)
async def export(*, user: Annotated[str, Depends(administrator)]):
    async with engine.begin() as c:
        eid = uid()
        await execute(
            c, "INSERT INTO export_jobs(id,actor) VALUES(:id,:u)", id=eid, u=user
        )
        from ..storage import env

        data = await rows(
            c,
            "SELECT action,COUNT(*) AS count FROM audit_log GROUP BY action ORDER BY action",
        )
        csv = "action,count\n" + "".join(f"{r['action']},{r['count']}\n" for r in data)
        await execute(
            c,
            "INSERT INTO export_files VALUES(:id,:body,TIMESTAMPADD(MINUTE,:ttl,UTC_TIMESTAMP()))",
            id=eid,
            body=csv,
            ttl=int(env.get("EXPORT_EXPIRY_MINUTES", 15)),
        )
        return {"id": eid, "status": "completed"}


@router.get("/log-exports/{id}")
async def exported(
    *, id: str, download: bool = False, user: Annotated[str, Depends(administrator)]
):
    async with engine.connect() as c:
        job = await one(
            c,
            "SELECT f.body FROM export_jobs j JOIN export_files f ON f.id=j.id WHERE j.id=:id AND actor=:u AND expires_at>UTC_TIMESTAMP()",
            id=id,
            u=user,
        )
        if not job:
            fail(404, "EXPORT_NOT_FOUND")
        if download:
            return PlainTextResponse(
                job["body"],
                media_type="text/csv",
                headers={"Content-Disposition": "attachment; filename=events.csv"},
            )
        return {
            "id": id,
            "status": "completed",
            "download_url": f"/api/v1/admin/log-exports/{id}?download=true",
        }



from fastapi import File, Form, UploadFile
from pathlib import Path
from ..storage import env
from ..providers import vectors as v


@router.post("/knowledge/documents", status_code=202)
async def document(file: UploadFile = File(), title: str = Form(max_length=200),
                   subject_id: str = Form(max_length=64), grade: str = Form(max_length=64),
                   edition: str = Form(max_length=100), document_id: str | None = Form(None)):
    suffix = Path(file.filename or "").suffix.lower()
    import json
    if env.get("RETRIEVAL_PROVIDER") != "milvus":
        fail(409, "MILVUS_DISABLED")
    if suffix not in {".txt", ".md", ".pdf"} or suffix not in json.loads(env["KB_ALLOWED_EXTENSIONS"]):
        fail(415, "UNSUPPORTED_FORMAT")
    limit = int(env["KB_MAX_UPLOAD_MB"]) * 1024**2
    data = await file.read(limit+1)
    if len(data) > limit:
        fail(413, "FILE_TOO_LARGE")
    if not data or not all(x.strip() for x in (title, grade, edition)) or (suffix == ".pdf") != data.startswith(b"%PDF-"):
        fail(422, "INVALID_DOCUMENT")
    doc, job = document_id or uid(), uid()
    async with engine.begin() as c:
        if not await one(c, "SELECT id FROM subjects WHERE id=:s AND enabled=1 FOR UPDATE", s=subject_id):
            fail(422, "UNKNOWN_SUBJECT")
        duplicate = await one(c, """SELECT j.id FROM knowledge_ingest_jobs j JOIN kb_books b ON j.document_id=b.id
            WHERE b.subject_id=:s AND j.file_hash=:h AND j.index_build_id=:build AND j.grade=:g
            AND j.edition=:e AND j.status IN ('queued','running','published','index_ready')
            AND (b.active=j.id OR b.latest=j.id) LIMIT 1""",s=subject_id,h=v.digest(data),build=v.build,
            g=grade.strip(),e=edition.strip())
        if duplicate:
            fail(409, "DUPLICATE_DOCUMENT")
        if document_id:
            if not await one(c, "SELECT id FROM kb_books WHERE id=:d AND subject_id=:s FOR UPDATE", d=doc, s=subject_id):
                fail(404, "DOCUMENT_NOT_FOUND")
        else:
            await execute(c, "INSERT INTO kb_books(id,subject_id) VALUES(:d,:s)", d=doc, s=subject_id)
        await execute(c, "UPDATE kb_books SET latest=:j WHERE id=:d", d=doc, j=job)
        await execute(c, """INSERT INTO knowledge_ingest_jobs
            (id,document_id,title,grade,edition,suffix,file_hash,index_build_id,status)
            VALUES(:j,:d,:t,:g,:e,:x,:h,:b,'queued')""", j=job,d=doc,t=title.strip(),g=grade.strip(),
                      e=edition.strip(),x=suffix,h=v.digest(data),b=v.build)
        await execute(c, "INSERT INTO kb_originals VALUES(:j,UNHEX(:data))", j=job,data=data.hex())
        await execute(c, "INSERT INTO kb_outbox(job_id,available_at) VALUES(:j,UTC_TIMESTAMP(6))", j=job)
    return dict(document_id=doc,job_id=job,status="queued",mode="milvus")


SUMMARY = """SELECT j.id job_id,j.document_id,j.title,j.grade,j.edition,j.suffix,j.status,
    j.created_at,j.parser,j.progress,j.last_error_code,b.subject_id,b.latest,b.active,b.revision,
    (SELECT COUNT(*) FROM kb_chunks WHERE job_id=j.id) chunk_count,'milvus' mode
    FROM knowledge_ingest_jobs j JOIN kb_books b ON b.id=j.document_id"""


@router.get("/knowledge/documents")
async def catalog(offset: int = 0):
    async with engine.connect() as c:
        return {"items": await rows(c, SUMMARY+" ORDER BY j.created_at DESC LIMIT 30 OFFSET :o",o=max(offset,0))}


@router.get("/knowledge/jobs/{id}")
async def knowledge_job(id: str, offset: int = 0):
    async with engine.connect() as c:
        job = await one(c, SUMMARY+" WHERE j.id=:j",j=id)
        if not job:
            fail(404, "JOB_NOT_FOUND")
        job["chunks"] = await rows(c, """SELECT * FROM kb_chunks WHERE job_id=:j
            ORDER BY ordinal LIMIT 10 OFFSET :o""", j=id,o=max(0,offset))
        return job


async def update_document(doc, job, actor, publish, rollback_revision=None):
    async with engine.begin() as c:
        book = await one(c, "SELECT * FROM kb_books WHERE id=:d FOR UPDATE",d=doc)
        if rollback_revision is not None:
            if not book or book["revision"] != rollback_revision or not await one(c,
                "SELECT job_id FROM kb_publications WHERE document_id=:d AND job_id=:j AND action='published'",
                d=doc,j=job):
                fail(409,"VERSION_CHANGED")
        elif not book or book["latest" if publish else "active"] != job:
            fail(409,"VERSION_CHANGED")
        if publish:
            if not await one(c, """SELECT j.id FROM knowledge_ingest_jobs j JOIN subjects s ON s.id=:s
                WHERE j.id=:j AND j.status IN ('index_ready','unpublished') AND j.index_build_id=:b
                AND s.enabled=1 FOR UPDATE""",j=job,s=book["subject_id"],b=v.build):
                fail(409, "INDEX_NOT_READY")
        if book["active"]:
            await execute(c,"UPDATE knowledge_ingest_jobs SET status='unpublished' WHERE id=:a",a=book["active"])
        if publish:
            await execute(c,"UPDATE knowledge_ingest_jobs SET status='published' WHERE id=:j",j=job)
        await execute(c,"UPDATE kb_books SET active=:a,revision=revision+1 WHERE id=:d",a=job if publish else None,d=doc)
        status = "published" if publish else "unpublished"
        await execute(c,"""INSERT INTO kb_publications(document_id,revision,job_id,actor,action)
            VALUES(:d,:r,:j,:a,:s)""",d=doc,r=book["revision"]+1,j=job,a=actor,s=status)
        return dict(document_id=doc,job_id=job,status=status,mode="milvus")


@router.post("/knowledge/documents/{id}/publish")
async def publish(id: str, job_id: str, actor: str = Depends(administrator)):
    return await update_document(id,job_id,actor,True)


@router.post("/knowledge/documents/{id}/unpublish")
async def unpublish(id: str, job_id: str, actor: str = Depends(administrator)):
    return await update_document(id,job_id,actor,False)

@router.post("/knowledge/documents/{id}/rollback")
async def rollback(id: str, job_id: str, revision: int, actor: str = Depends(administrator)):
    return await update_document(id,job_id,actor,True,revision)
