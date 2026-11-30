"""剧本杀测试共用夹具：合法 script_json 生成器（按角色专属剧情线结构，各测试按需破坏字段构造拒绝路径）。"""


def make_timeline(years=("755", "756", "757", "758")):
    return [{"no": i + 1, "year": y, "event": f"事件{y}", "source_idx": [0]} for i, y in enumerate(years)]


def make_script(n_chars=4, acts_per_char=3, choices_per_act=2, timeline=None):
    timeline = timeline or make_timeline()
    years = [t["year"] for t in timeline]
    chars = [{"id": f"c{i}", "name": f"小人物{i}", "identity": "小吏", "status": "小人物",
              "situation": "城将被围", "knows": "只知道斥候回报",
              "real_choice": "史料记载的实际选择", "source_idx": [0]} for i in range(n_chars)]
    acts = []
    no = 0
    for ci in range(n_chars):  # 每角色一条专属剧情线，no 全剧递增
        for k in range(acts_per_char):
            no += 1
            choices = [{"label": "守城待援", "seal": "守", "plausible": False, "outcome_hint": "史实路径",
                        "source_idx": [0], "deltas": {"fate": -5}}]
            for j in range(1, choices_per_act):
                choices.append({"label": f"推演选项{j}", "seal": "走", "plausible": True,
                                "outcome_hint": "合理推演", "deltas": {"fate": 10 * j}})
            acts.append({"character_id": f"c{ci}", "no": no, "anchor_year": years[k % len(years)],
                         "title": f"角色{ci}第{k+1}幕", "scene": f"角色{ci}的处境展开", "choices": choices})
    branches = {f"{a['character_id']}:{a['no']}:{oi}": "情势演变一句"
                for a in acts for oi in range(len(a["choices"]))}
    endings = []
    for ci in range(n_chars):  # 按角色分组：每角色 3 个，恰好 1 real
        endings += [
            {"id": f"e{ci}1", "character_id": f"c{ci}", "title": "力挽狂澜", "sub": "推演",
             "real": False, "rule": "fate>=60", "tone": "bright"},
            {"id": f"e{ci}2", "character_id": f"c{ci}", "title": f"史实结局{ci}", "sub": "殉城",
             "real": True, "rule": "fate>=30&&fate<60", "tone": "somber"},
            {"id": f"e{ci}3", "character_id": f"c{ci}", "title": "流亡", "sub": "推演",
             "real": False, "rule": "always", "tone": "dark"},
        ]
    return {"meta": {"title": "测试剧本", "era_note": "", "intro": ""}, "timeline": timeline,
            "characters": chars, "acts": acts, "branches": branches, "endings": endings}
