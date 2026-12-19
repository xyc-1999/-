"""知识库导入脚本：将 knowledge_docs/ 下的三科教材上传并发布。

使用方式（服务就绪后，在项目根目录用 edu_rag 环境运行）：
    python knowledge_docs/import_knowledge.py            # 上传+发布全部
    python knowledge_docs/import_knowledge.py math_01    # 只处理文件名含该关键字的文档

账号说明：
- 密码优先读环境变量 QA_PASSWORD_ADMIN；
- 若首次部署（账号未改密），读取 ~/.edu_rag/initial-accounts.json 的初始密码登录，
  并改密为 QA_NEW_ADMIN_PASSWORD（或自动生成后写入 ~/.edu_rag/qa-admin.json）。
"""
import json
import os
import sys
import time
import uuid
from pathlib import Path

import httpx

BASE = os.getenv("QA_TEST_URL", "http://127.0.0.1:8901/api/v1")
DOCS = Path(__file__).resolve().parent

# (文件, 学科, 书名, 年级, 版本)
CATALOG = [
    ("math_01_数与式.md", "math", "初中数学核心知识·数与式", "七至九年级", "人教版"),
    ("math_02_方程与不等式.md", "math", "初中数学核心知识·方程与不等式", "七至九年级", "人教版"),
    ("math_03_函数与图象.md", "math", "初中数学核心知识·函数与图象", "八至九年级", "人教版"),
    ("math_04_图形与几何.md", "math", "初中数学核心知识·图形与几何", "七至八年级", "人教版"),
    ("math_05_圆与相似三角函数.md", "math", "初中数学核心知识·圆、相似与锐角三角函数", "九年级", "人教版"),
    ("math_06_统计与概率.md", "math", "初中数学核心知识·统计与概率", "七至九年级", "人教版"),
    ("math_07_高中核心专题.md", "math", "高中数学核心知识专题", "高一至高三", "人教A版"),
    ("chinese_01_积累与运用.md", "chinese", "初中语文·积累与运用", "七至九年级", "统编版"),
    ("chinese_02_文言文阅读.md", "chinese", "初中语文·文言文阅读", "七至九年级", "统编版"),
    ("chinese_03_古诗词鉴赏.md", "chinese", "初中语文·古诗词鉴赏", "七至九年级", "统编版"),
    ("chinese_04_现代文阅读与写作.md", "chinese", "初中语文·现代文阅读与写作", "七至九年级", "统编版"),
    ("english_01_词法.md", "english", "初中英语·词法", "七至九年级", "人教版"),
    ("english_02_时态语态与句法.md", "english", "初中英语·时态、语态与句法", "七至九年级", "人教版"),
    ("english_03_词汇辨析与情景交际.md", "english", "初中英语·词汇辨析与情景交际", "七至九年级", "人教版"),
    ("english_04_高中语法进阶.md", "english", "高中英语·语法进阶", "高一至高三", "人教版"),
]


def admin_password() -> str:
    env = os.getenv("QA_PASSWORD_ADMIN")
    if env:
        return env
    saved = Path.home() / ".edu_rag" / "qa-admin.json"
    if saved.exists():
        return json.loads(saved.read_text(encoding="utf8"))["admin"]
    initial = Path.home() / ".edu_rag" / "initial-accounts.json"
    if initial.exists():
        return json.loads(initial.read_text(encoding="utf8"))["admin"]
    raise SystemExit("缺少管理员密码：设置 QA_PASSWORD_ADMIN 或先运行 bootstrap_accounts.py")


def signin(user: str, password: str) -> tuple[httpx.Client, dict]:
    client = httpx.Client(base_url=BASE, timeout=30, trust_env=False)
    r = client.post("auth/sign-in", json={"username": user, "password": password})
    r.raise_for_status()
    data = r.json()
    client.headers["X-CSRF-Token"] = data["csrf_token"]
    return client, data


def prepare_admin() -> httpx.Client:
    password = admin_password()
    try:
        client, profile = signin("admin", password)
        if profile.get("must_change_password"):
            new = os.getenv("QA_NEW_ADMIN_PASSWORD") or uuid.uuid4().hex
            r = client.post(
                "auth/change-password",
                json={"current_password": password, "new_password": new},
            )
            r.raise_for_status()
            store = Path.home() / ".edu_rag" / "qa-admin.json"
            store.write_text(json.dumps({"admin": new}, indent=2), encoding="utf8")
            print(f"admin 首次改密完成，新密码已写入 {store}")
            client.close()
            client, profile = signin("admin", new)
        return client
    except httpx.HTTPStatusError as e:
        raise SystemExit(f"admin 登录失败：{e.response.status_code} {e.response.text[:300]}")


def upload(client: httpx.Client, filename: str, subject: str, title: str, grade: str, edition: str):
    data = {"title": title, "subject_id": subject, "grade": grade, "edition": edition}
    with open(DOCS / filename, "rb") as f:
        r = client.post(
            "admin/knowledge/documents",
            data=data,
            files={"file": (filename, f, "text/markdown")},
        )
    if r.status_code == 202:
        job = r.json()
        print(f"[上传] {filename} -> job {job['job_id']} doc {job['document_id']}")
        return job
    r.raise_for_status()
    raise RuntimeError(f"上传响应状态异常: {r.status_code}")


def wait_ready(client: httpx.Client, job_id: str, timeout: int = 900):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"admin/knowledge/jobs/{job_id}")
        response.raise_for_status()
        j = response.json()
        if j["status"] not in ("queued", "running"):
            return j
        time.sleep(2)
    raise TimeoutError(f"job {job_id} 超时未就绪")


def publish(client: httpx.Client, doc_id: str, job_id: str):
    r = client.post(
        f"admin/knowledge/documents/{doc_id}/publish", params={"job_id": job_id}
    )
    r.raise_for_status()
    print(f"[发布] {job_id} -> published")


def main():
    keyword = sys.argv[1] if len(sys.argv) > 1 else ""
    client = prepare_admin()
    try:
        for filename, subject, title, grade, edition in CATALOG:
            if keyword and keyword not in filename:
                continue
            job = upload(client, filename, subject, title, grade, edition)
            if not job:
                continue
            j = wait_ready(client, job["job_id"])
            print(
                f"[解析] {filename}: status={j['status']} chunks={j.get('chunk_count')} "
                f"error={j.get('last_error_code')}"
            )
            if j["status"] == "index_ready":
                sample = j.get("chunks") or []
                for c in sample[:2]:
                    print(f"    样例分片: chapter={c.get('chapter')} page={c.get('page')} len={len(c.get('body') or '')}")
                publish(client, job["document_id"], job["job_id"])
            else:
                print(f"[中止] {filename} 未就绪，停止后续发布以便排查")
                return 1
        print("全部完成")
        return 0
    finally:
        client.post("auth/sign-out")
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
