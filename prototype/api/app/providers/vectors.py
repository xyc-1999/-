"""Milvus 只存向量与筛选字段，原文以 MySQL 为准。"""
import hashlib
import json
import math
import os
from functools import lru_cache
from urllib.parse import urlparse

import httpx
from pymilvus import DataType, MilvusClient

DEFAULT_OPENAI_BASE_URL = "https://api.siliconflow.cn/v1"


def _is_valid_http_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)

env = os.environ
collection = env["MILVUS_COLLECTION"]
space = env["EMBEDDING_SPACE_VERSION"]
rule = env["KB_CHUNKING_VERSION"]
dim = int(env["EMBEDDING_DIMENSION"])
batch = int(env["EMBEDDING_BATCH_SIZE"])
timeout = int(env["MILVUS_REQUEST_TIMEOUT_SECONDS"])
top = int(env["TOP_K_VECTOR_RETRIEVAL"])
fields = "chunk_id knowledge_base_id document_id document_version subject_id grade edition embedding_version chunking_version content_hash".split()


def digest(value):
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


build = digest(json.dumps([collection, space, rule, dim, env["EMBEDDING_MODEL"],
                           env["KB_CHUNK_SIZE"], env["KB_CHUNK_OVERLAP"], env["VECTOR_METRIC"]]))


@lru_cache
def connect(write=False):
    token = (env.get("MILVUS_WRITE_TOKEN") if write else None) or env.get("MILVUS_TOKEN", "")
    db = env["MILVUS_DATABASE"]
    args = dict(uri=env["MILVUS_URI"], token=token, timeout=timeout)
    if write:
        root = MilvusClient(**args)
        try:
            if db not in root.list_databases():
                root.create_database(db)
        finally:
            root.close()
    client = MilvusClient(db_name=db, **args)
    if write and not client.has_collection(collection):
        schema = client.create_schema(auto_id=False, enable_dynamic_field=False, description=build)
        for name in fields:
            schema.add_field(name, DataType.VARCHAR, max_length=512, is_primary=name == "chunk_id")
        schema.add_field("embedding", DataType.FLOAT_VECTOR, dim=dim)
        index = client.prepare_index_params()
        index.add_index("embedding", index_type="HNSW", metric_type="COSINE",
                        params={"M": int(env["VECTOR_HNSW_M"]),
                                "efConstruction": int(env["VECTOR_HNSW_EF_CONSTRUCTION"])})
        client.create_collection(collection, schema=schema, index_params=index, consistency_level="Strong")
    info = client.describe_collection(collection)
    if info["description"] != build or env["VECTOR_METRIC"] != "COSINE" or env["VECTOR_INDEX_TYPE"] != "HNSW":
        raise RuntimeError("INDEX_BUILD_MISMATCH")
    if write:
        client.load_collection(collection, timeout=60)
    return client


def ready():
    connect().query(collection, filter="", limit=1, output_fields=["chunk_id"], timeout=timeout)


async def embed(texts):
    key = (env.get("EMBEDDING_API_KEY") or env.get("SILICONFLOW_API_KEY") or env.get("MODEL_API_KEY") or "").strip()
    raw_url = env["EMBEDDING_BASE_URL"] if "EMBEDDING_BASE_URL" in env else DEFAULT_OPENAI_BASE_URL
    url = (raw_url or "").strip().rstrip("/")
    if not key or not _is_valid_http_url(url) or not 0 < len(texts) <= batch:
        raise ValueError("EMBEDDING_CONFIG")
    async with httpx.AsyncClient(timeout=float(env["EMBEDDING_REQUEST_TIMEOUT_SECONDS"])) as client:
        r = await client.post(url + "/embeddings", headers={"Authorization": "Bearer " + key},
                              json={"model": env["EMBEDDING_MODEL"], "dimensions": dim, "input": texts})
        r.raise_for_status()
    data = sorted(r.json()["data"], key=lambda x: x["index"])
    if [x["index"] for x in data] != list(range(len(texts))):
        raise ValueError("EMBEDDING_COUNT")
    vectors = [x["embedding"] for x in data]
    if any(len(v) != dim or not all(map(math.isfinite, v)) or not any(v) for v in vectors):
        raise ValueError("EMBEDDING_DIMENSION")
    return vectors


def search(vector, versions, scope, limit=top):
    predicate = (f'document_version in {json.dumps(versions)} and subject_id in {json.dumps(list(scope))}'
                 f' and embedding_version == {json.dumps(space)} and chunking_version == {json.dumps(rule)}'
                 ' and knowledge_base_id == "course"')
    return connect().search(collection, data=[vector], filter=predicate, limit=limit,
                            output_fields=["content_hash", "document_version"], timeout=timeout,
                            consistency_level="Strong", search_params={"metric_type": "COSINE",
                            "params": {"ef": max(limit, int(env["VECTOR_HNSW_EF_SEARCH"]))}})[0]


def upsert(job, parts, vectors):
    client = connect(True)
    data = [dict(chunk_id=p["chunk_id"], knowledge_base_id="course", document_id=job["document_id"],
                 document_version=job["id"], subject_id=job["subject_id"], grade=job["grade"],
                 edition=job["edition"], embedding_version=space, chunking_version=rule,
                 content_hash=p["content_hash"], embedding=v) for p, v in zip(parts, vectors, strict=True)]
    client.upsert(collection, data=data, timeout=timeout)
    expected = {p["chunk_id"]: p["content_hash"] for p in parts}
    found = client.get(collection, ids=list(expected), output_fields=["chunk_id","content_hash"],
                       consistency_level="Strong", timeout=timeout)
    if {p["chunk_id"]: p["content_hash"] for p in found} != expected:
        raise ValueError("INDEX_INCOMPLETE")
