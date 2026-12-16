"""在已启动的本机 Compose 演示环境运行，暂时停止 Worker 和 Redis 并恢复。"""
import json
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from smoke_backend import check, signin

def compose(*args):
    subprocess.run(["wsl","-d","Ubuntu-24.04","-u","root","--","docker","compose",*args],
                   cwd=Path(__file__).resolve().parents[3],check=True)

def run():
    s=signin("student")
    teachers=[signin("teacher"),signin("teacher2")]
    sid=check(s.post("sessions"),201)["id"]
    path=f"sessions/{sid}"
    def ask():
        return check(s.post(path+"/generations",headers={"Idempotency-Key":uuid.uuid4().hex},
                    json={"message":"如何理解一元二次方程的判别式？","response_mode":"stream","expected_revision":1}),202)
    try:
        compose("stop","worker")
        g=ask()
        endpoint="generations/"+g["generation_id"]
        assert check(s.post(endpoint+"/cancel"))["status"]=="cancelled"
        retry=check(s.post(endpoint+"/retry",headers={"Idempotency-Key":uuid.uuid4().hex}),202)
        assert retry["generation_id"]!=g["generation_id"] and retry["user_message_id"]==g["user_message_id"]
        compose("start","worker")
        with s.stream("GET","events",params={"after":retry["events_after"]}) as response:
            response.raise_for_status()
            kind=""
            chunks=[]
            for line in response.iter_lines():
                if line.startswith("event: "): kind=line[7:]
                if line.startswith("data: "):
                    data=json.loads(line[6:])
                    if data.get("generation_id")!=retry["generation_id"]: continue
                    if kind=="message.delta": chunks.append(data["delta"])
                    if kind=="message.completed": break
        assert "判别式" in "".join(chunks)
        compose("stop","redis")
        pending=ask()
        for _ in range(80):
            current=check(s.get("generations/"+pending["generation_id"]))
            if current["status"]=="failed": break
            time.sleep(.6)
        assert current["status"]=="failed"
        assert not current["handoff_id"]
        compose("start","redis")
        manual=check(s.post(path+"/handoffs",headers={"Idempotency-Key":uuid.uuid4().hex}))
        h="handoffs/"+manual["id"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses=list(pool.map(lambda t:t.post(h+"/claim"),teachers))
        assert sorted(r.status_code for r in responses) in ([200,404],[200,409])
        check(s.post(h+"/cancel"))
        print("PASS: cancellation, retry without duplicate question, SSE replay, Redis outage and concurrent claim")
    finally:
        compose("start","redis","worker")
        check(s.delete(path),204)
        for c in [s,*teachers]:
            check(c.post("auth/sign-out"))
            c.close()

if __name__=="__main__": run()
