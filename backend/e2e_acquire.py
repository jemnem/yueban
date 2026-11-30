"""采集 E2E：对已有 draft 课题跑一次真实智能采集并输出裁决结果。"""
import json, sys, time
import httpx

LID = "06fa9253f9e346dc8468eb924549d341"
BASE = "http://localhost:8000"

r = httpx.post(f"{BASE}/api/lessons/{LID}/acquire", json={"model": "fast"}, timeout=30)
print("POST acquire:", r.status_code, r.json())
if r.status_code != 202:
    sys.exit(1)

for i in range(60):
    time.sleep(5)
    d = httpx.get(f"{BASE}/api/lessons/{LID}/acquire", timeout=30).json()
    stages = " ".join(f"{s['stage']}:{s['status']}" for s in d.get("stages", []))
    print(f"[{i}] {stages}")
    if any(s["status"] == "failed" for s in d.get("stages", [])):
        print("FAILED:", json.dumps(d.get("stages"), ensure_ascii=False)[:500])
        sys.exit(1)
    cov = d.get("coverage") or []
    if cov and all(s["status"] == "done" for s in d.get("stages", [])):
        print("candidates:", d.get("candidates_count"))
        print("coverage:", [(c["id"], c["verdict"]) for c in cov])
        print("unverified refs:", len(d.get("refs_unverified", [])))
        print("degraded:", d.get("degraded"), "| dims_basic_missing:", d.get("dims_basic_missing"))
        sys.exit(0)
print("TIMEOUT")
