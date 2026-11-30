"""差异化断言：新契约 script_json（按角色剧情线）。"""
import json, urllib.request

url = "http://localhost:8000/api/lessons/9411b920e5c24f018f363a6c6752a600/script"
d = json.load(urllib.request.urlopen(url, timeout=10))
sc = d["script"]
chars = sc["characters"]
acts = sc["acts"]
endings = sc["endings"]
branches = sc.get("branches") or {}
char_ids = [c["id"] for c in chars]
names = {c["id"]: c.get("name", c["id"]) for c in chars}

fails = []

# 1. 4 个角色各有 ≥3 幕专属剧情线
lines = {cid: sorted([a for a in acts if a.get("character_id") == cid], key=lambda a: a.get("no") or 0) for cid in char_ids}
for cid in char_ids:
    n = len(lines[cid])
    ok = n >= 3
    print(f"[{'PASS' if ok else 'FAIL'}] 角色 {names[cid]}（{cid}）剧情线 {n} 幕（≥3）")
    if not ok: fails.append(cid)

# 2. 任两角色幕景/选项集合不完全相同
sigs = {}
for cid, alist in lines.items():
    sigs[cid] = "|".join(a.get("scene", "") + "".join(o.get("label", "") for o in a.get("choices", [])) for a in alist)
pairs = [(a, b) for i, a in enumerate(char_ids) for b in char_ids[i+1:]]
same = [(a, b) for a, b in pairs if sigs[a] == sigs[b]]
print(f"[{'PASS' if not same else 'FAIL'}] 任两角色剧情线（幕景+选项）互不相同：对比 {len(pairs)} 对，相同 {len(same)} 对")
for a, b in same: fails.append(f"{a}=={b}")

# 3. endings 按角色分组、每角色恰 1 real、4 角色 real 命运互不相同
eg = {cid: [e for e in endings if e.get("character_id") == cid] for cid in char_ids}
for cid in char_ids:
    es = eg[cid]; reals = [e for e in es if e.get("real")]
    ok = 3 <= len(es) <= 4 and len(reals) == 1
    print(f"[{'PASS' if ok else 'FAIL'}] 角色 {names[cid]} 结局 {len(es)} 个（3-4）、real {len(reals)} 个（恰 1）")
    if not ok: fails.append(cid)
real_titles = {cid: next((e.get("title") for e in eg[cid] if e.get("real")), None) for cid in char_ids}
uniq = len(set(real_titles.values())) == len(char_ids)
print(f"[{'PASS' if uniq else 'FAIL'}] 4 角色 real 命运互不相同：{real_titles}")
if not uniq: fails.append("real-dup")

# 4. acts 全部带合法 character_id
bad = [a.get("no") for a in acts if a.get("character_id") not in char_ids]
print(f"[{'PASS' if not bad else 'FAIL'}] 全部 {len(acts)} 幕带合法 character_id（非法: {bad or '无'}）")
if bad: fails.append("char-id")

# 附加：branches 覆盖（键 cX:幕:选项）
missing = 0
for a in acts:
    for i in range(len(a.get("choices", []))):
        if not str(branches.get(f"{a['character_id']}:{a['no']}:{i}") or "").strip(): missing += 1
print(f"[{'PASS' if missing == 0 else 'FAIL'}] branches 全覆盖（缺 {missing}）")
if missing: fails.append("branches")

print("\n== 差异化抽样（每角色首幕幕景前 30 字）==")
for cid in char_ids:
    a = lines[cid][0]
    print(f"  {names[cid]} 第{a['no']}幕《{a.get('title')}》: {a.get('scene','')[:30]}…")

print("\nRESULT:", "ALL PASS" if not fails else f"FAIL: {fails}")
