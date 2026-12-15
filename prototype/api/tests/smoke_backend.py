"""运行前启动演示部署。每次创建独立会话，结束时逻辑删除。"""

import os
import uuid

import httpx

BASE = os.getenv("QA_TEST_URL", "http://127.0.0.1:8901/api/v1")


def signin(user):
    c = httpx.Client(base_url=BASE, timeout=16, trust_env=False)
    response = c.post("auth/sign-in", json={"username": user, "password": os.environ["QA_PASSWORD_"+user.upper()]})
    response.raise_for_status()
    c.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return c


def check(r, expected=200):
    assert r.status_code == expected, (r.request.url.path, r.status_code, r.text[:500])
    return r.json() if r.content else None


def run():
    student, other, teacher, admin = map(
        signin, ("student", "student2", "teacher", "admin")
    )
    sid = check(student.post("sessions"), 201)["id"]
    path = f"sessions/{sid}"
    try:
        check(other.get(path + "/messages"), 404)
        check(student.get("admin/metrics"), 403)
        check(student.get("subjects"))
        check(admin.get("admin/metrics"))

        def ask(question):
            body = {
                "message": question,
                "expected_revision": 1,
                "response_mode": "normal",
                "subject_ids": ["math"],
            }
            headers = {"Idempotency-Key": uuid.uuid4().hex}
            result = check(
                student.post(path + "/generations", json=body, headers=headers)
            )
            replay = check(
                student.post(path + "/generations", json=body, headers=headers)
            )
            assert result["generation_id"] == replay["generation_id"]
            return result

        answer = ask("如何理解一元二次方程的判别式？")
        assert answer["status"] == "completed" and "判别式" in answer["answer"]
        check(
            student.put(
                f"messages/{answer['assistant_message_id']}/feedback",
                json={"rating": "up"},
            )
        )
        unresolved = ask("请转接老师")
        assert unresolved["status"] == "handed_off" and unresolved["answer"] is None
        h = f"handoffs/{unresolved['handoff_id']}"
        check(other.get(h), 404)
        check(teacher.post(h + "/claim"))
        check(teacher.post(h + "/release"))
        check(teacher.post(h + "/claim"))
        check(
            student.post(
                path + "/messages",
                json={"content": "请老师说明", "expected_revision": 1},
            ),
            201,
        )
        check(
            teacher.post(
                h + "/replies",
                json={"content": "请补充完整题干。", "expected_revision": 1},
                headers={"Idempotency-Key": uuid.uuid4().hex},
            ),
            201,
        )
        check(teacher.post(h + "/resolve"))
        assert any(
            m["role"] == "teacher"
            for m in check(student.get(path + "/messages"))["items"]
        )
        assert check(student.post(path + "/clear"))["revision"] == 2
        assert not check(student.get(path + "/messages"))["items"]
        print(
            "PASS: verified answer, replay, teacher workflow, access control, feedback and revision isolation"
        )
    finally:
        check(student.delete(path), 204)
        for c in (student, other, teacher, admin):
            check(c.post("auth/sign-out"))
            c.close()


if __name__ == "__main__":
    run()
