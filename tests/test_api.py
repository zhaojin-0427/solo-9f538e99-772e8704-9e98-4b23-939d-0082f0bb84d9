"""端到端 API 测试：出题 -> 作答 -> 改写/分类/编辑/失效/重判 -> 交卷汇总。

可用 pytest 运行，也可直接 python tests/test_api.py。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app  # noqa: E402


def make_client(path=None):
    path = path or os.path.join(tempfile.mkdtemp(), "test.db")
    app = create_app(path)
    app.config["TESTING"] = True
    return app.test_client(), path


def create_problem(c, p="(x-1)(x-2)", q="(x-2)(x+3)", title="测试题"):
    r = c.post("/api/problems", json={"title": title, "p": p, "q": q})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["id"]


def create_attempt(c, pid, student="小明"):
    r = c.post("/api/attempts", json={"problem_id": pid, "student": student})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["id"]


def tree(c, aid):
    r = c.get(f"/api/attempts/{aid}/tree")
    assert r.status_code == 200
    return r.get_json()


def flat(node, out=None):
    out = [] if out is None else out
    out.append(node)
    for k in node["children"]:
        flat(k, out)
    return out


def rewrite(c, aid, nid, p, q):
    return c.post(f"/api/nodes/{nid}/rewrite",
                  json={"attempt_id": aid, "p": p, "q": q}).get_json()


def answer(c, aid, nid, type_, values=""):
    return c.post(f"/api/nodes/{nid}/answer",
                  json={"attempt_id": aid, "type": type_, "values": values}).get_json()


# ------------------------------------------------------------ 题目校验

def test_problem_validation():
    c, _ = make_client()
    r = c.post("/api/problems", json={"title": "坏题", "p": "(x-1)", "q": "0"})
    assert r.status_code == 400 and "恒为零" in r.get_json()["error"]
    r = c.post("/api/problems", json={"title": "坏题", "p": "x*x*x*x*x", "q": "1"})
    assert r.status_code == 400 and "最多" in r.get_json()["error"]
    r = c.post("/api/problems", json={"title": "坏题", "p": "x+1", "q": "1"})
    assert r.status_code == 400
    assert create_problem(c) > 0


# ------------------------------------------------------------ 基本流程：改写 -> 答案 -> 交卷

def test_basic_flow():
    c, _ = make_client()
    pid = create_problem(c)
    aid = create_attempt(c, pid)
    t = tree(c, aid)
    root = t["root"]
    assert root["step_status"] == "valid" and root["is_leaf"]
    assert t["problem"]["domain_text"] == "x ≠ -3、2"

    # 增根改写：x=-1 是具体反例
    r = rewrite(c, aid, root["id"], "(x-1)(x+1)", "1")
    assert r["valid"] is False and "增根" in r["message"] and "x = -1" in r["message"]
    bad_id = flat(tree(c, aid)["root"])[1]["id"]

    # 就地编辑成正确变形（两边同乘分母）
    r = c.post(f"/api/nodes/{bad_id}/edit",
               json={"attempt_id": aid, "p": "(x-1)(x-2)", "q": "1"}).get_json()
    assert r["valid"] is True

    # 继续约分
    r = rewrite(c, aid, bad_id, "(x-1)", "1")
    assert r["valid"] is True
    leaf = flat(tree(c, aid)["root"])[-1]
    assert leaf["is_leaf"]

    # 末支答案：先错后对
    r = answer(c, aid, leaf["id"], "finite", "1, 2")
    assert r["correct"] is False and "多了 x = 2" in r["message"]
    r = answer(c, aid, leaf["id"], "finite", "1")
    assert r["correct"] is True

    # 交卷并汇总
    r = c.post(f"/api/attempts/{aid}/submit").get_json()
    assert r["ok"] and r["final_text"] == "{ 1 }" and r["consistent"] is True
    # 已交卷不可再改
    r = rewrite(c, aid, leaf["id"], "(x-1)", "1")
    assert "error" in r


def test_submit_blocked_until_all_correct():
    c, _ = make_client()
    pid = create_problem(c)
    aid = create_attempt(c, pid)
    root_id = tree(c, aid)["root"]["id"]
    r = c.post(f"/api/attempts/{aid}/submit").get_json()
    assert "error" in r and "还不能交卷" in r["error"]
    rewrite(c, aid, root_id, "(x-1)", "1")
    r = c.post(f"/api/attempts/{aid}/submit").get_json()
    assert "error" in r  # 还没填末支答案


# ------------------------------------------------------------ 分类讨论

def test_split_flow():
    c, _ = make_client()
    pid = create_problem(c)
    aid = create_attempt(c, pid)
    root_id = tree(c, aid)["root"]["id"]

    r = c.post(f"/api/nodes/{root_id}/split",
               json={"attempt_id": aid, "value": "2"}).get_json()
    assert r["ok"]
    t = tree(c, aid)
    nodes = flat(t["root"])
    eq_node = next(n for n in nodes if n["cond_text"] == "x = 2")
    neq_node = next(n for n in nodes if n["cond_text"] == "x ≠ 2")
    # x=2 不在原题定义域内 -> 空域支路：收起、免答
    assert eq_node["domain_empty"] is True
    assert eq_node["kids_visible"] is False
    assert eq_node["children"] == []
    assert "空域" in eq_node["step_message"]
    # 空域支路写操作被拒绝（免答）
    r = answer(c, aid, eq_node["id"], "empty")
    assert "error" in r and "空域" in r["error"]
    r = rewrite(c, aid, eq_node["id"], "(x-1)", "1")
    assert "error" in r and "空域" in r["error"]
    # 进度统计略过空域支路：只剩 neq 支需要作答，空域支不阻塞交卷
    assert t["progress"]["void_branches"] == 1
    assert t["progress"]["leaves_total"] == 1

    # x≠2 支：正常求解
    r = rewrite(c, aid, neq_node["id"], "(x-1)", "1")
    assert r["valid"] is True
    leaf = [n for n in flat(tree(c, aid)["root"]) if n["is_leaf"]
            and n["id"] != eq_node["id"]][0]
    r = answer(c, aid, leaf["id"], "finite", "1")
    assert r["correct"] is True
    # 空域支免答：只完成非空域支即可交卷
    r = c.post(f"/api/attempts/{aid}/submit").get_json()
    assert r["ok"] and r["final_text"] == "{ 1 }"
    assert r["void_branches_skipped"] == 1


def test_void_branch_lazy_load_keeps_draft():
    """空域支收起后，点开懒加载仍能看到历史演算与答案（SQLite 草稿照用）。"""
    c, path = make_client()
    pid = create_problem(c)
    aid = create_attempt(c, pid)
    root_id = tree(c, aid)["root"]["id"]
    # 先在 x=1（非空域）支做演算并作答
    c.post(f"/api/nodes/{root_id}/split", json={"attempt_id": aid, "value": "1"})
    nodes = flat(tree(c, aid)["root"])
    eq1 = next(n for n in nodes if n["cond_text"] == "x = 1")
    rewrite(c, aid, eq1["id"], "(x-1)", "1")
    eq_leaf = next(n for n in flat(tree(c, aid)["root"])
                   if n["parent_id"] == eq1["id"])
    assert answer(c, aid, eq_leaf["id"], "finite", "1")["correct"] is True
    # 改分界值 1 -> 2：x=2 支变为空域，原演算与答案被收起但不删除
    r = c.post(f"/api/nodes/{root_id}/edit_split",
               json={"attempt_id": aid, "value": "2"}).get_json()
    assert r["ok"]
    t = tree(c, aid)
    eq2 = next(n for n in flat(t["root"]) if n["cond_text"] == "x = 2")
    assert eq2["domain_empty"] is True and eq2["children"] == []
    assert eq2["hidden_descendants"] == 1
    # 懒加载接口返回完整子树（force_full），历史演算与答案仍在
    r = c.get(f"/api/attempts/{aid}/node/{eq2['id']}/subtree").get_json()
    full = r["node"]
    assert full["domain_empty"] is True and len(full["children"]) == 1
    child = full["children"][0]
    assert child["step_status"] == "stale"          # 旧判定标记失效但保留
    assert child["leaf_answer"]["type"] == "finite"
    assert child["leaf_answer"]["values"] == ["1"]
    # 只读页（教师视角）同样可以懒加载
    r2 = c.get(f"/api/attempts/{aid}/node/{eq2['id']}/subtree")
    assert r2.status_code == 200
    # 草稿恢复：换一个 app 实例打开同一 SQLite 文件，数据仍在且仍为空域收起状态
    c2, _ = make_client(path)
    t2 = tree(c2, aid)
    eq2b = next(n for n in flat(t2["root"]) if n["cond_text"] == "x = 2")
    assert eq2b["domain_empty"] is True and eq2b["children"] == []
    r3 = c2.get(f"/api/attempts/{aid}/node/{eq2b['id']}/subtree").get_json()
    assert r3["node"]["children"][0]["leaf_answer"]["values"] == ["1"]


def test_nested_split_void_branch_collapses_only_that_branch():
    """嵌套分类：空域出现在深层时，只收起该空域子支，父支与兄弟支照常。"""
    c, _ = make_client()
    pid = create_problem(c, p="(x-1)", q="(x-2)(x+3)")  # 定义域 x≠2,-3
    aid = create_attempt(c, pid)
    root_id = tree(c, aid)["root"]["id"]
    c.post(f"/api/nodes/{root_id}/split", json={"attempt_id": aid, "value": "0"})
    neq0 = next(n for n in flat(tree(c, aid)["root"]) if n["cond_text"] == "x ≠ 0")
    # 在 x≠0 支内再按 2 分类：x=2 子支空域（2 在原题定义域外）
    c.post(f"/api/nodes/{neq0['id']}/split", json={"attempt_id": aid, "value": "2"})
    t = tree(c, aid)
    alln = flat(t["root"])
    deep_void = next(n for n in alln if n["cond_text"] == "x = 2")
    parent = next(n for n in alln if n["cond_text"] == "x ≠ 0")
    assert deep_void["domain_empty"] is True
    assert deep_void["kids_visible"] is False and deep_void["children"] == []
    # 父支非空域，仍展开并保留两个子节点（空域支的占位 + 兄弟支）
    assert parent["domain_empty"] is False and len(parent["children"]) == 2
    # 进度只统计非空域叶（x=0 支叶 与 x≠2 支叶），空域支计 1 个略过
    assert t["progress"]["void_branches"] == 1
    assert t["progress"]["leaves_total"] == 2
    nonvoid_leaves = [n for n in alln if n["is_leaf"] and not n["domain_empty"]]
    assert {n["cond_text"] for n in nonvoid_leaves} == {"x = 0", "x ≠ 2"}
    assert t["progress"]["can_submit"] is False
    # 深层空域支懒加载可访问
    r = c.get(f"/api/attempts/{aid}/node/{deep_void['id']}/subtree").get_json()
    assert r["node"]["domain_empty"] is True
    # 深层空域支写操作被拒
    r = c.post(f"/api/nodes/{deep_void['id']}/answer",
               json={"attempt_id": aid, "type": "empty"}).get_json()
    assert "error" in r and "空域" in r["error"]


def test_split_value_must_be_rational():
    c, _ = make_client()
    pid = create_problem(c)
    aid = create_attempt(c, pid)
    root_id = tree(c, aid)["root"]["id"]
    r = c.post(f"/api/nodes/{root_id}/split",
               json={"attempt_id": aid, "value": "abc"})
    assert r.status_code == 400 and "有理数" in r.get_json()["error"]


# ------------------------------------------------------------ 上游修改 -> 失效 -> 就地重判

def test_edit_upstream_stales_child_and_revalidate():
    c, _ = make_client()
    pid = create_problem(c)
    aid = create_attempt(c, pid)
    root_id = tree(c, aid)["root"]["id"]
    rewrite(c, aid, root_id, "(x-1)(x-2)", "1")
    n1 = flat(tree(c, aid)["root"])[1]
    rewrite(c, aid, n1["id"], "(x-1)", "1")
    n2 = flat(tree(c, aid)["root"])[2]
    r = answer(c, aid, n2["id"], "finite", "1")
    assert r["correct"] is True

    # 修改上游等式（仍正确，但下游旧判定应失效）
    r = c.post(f"/api/nodes/{n1['id']}/edit",
               json={"attempt_id": aid, "p": "(x-1)(x-2)(x+3)", "q": "1"}).get_json()
    assert r["valid"] is True
    nodes = flat(tree(c, aid)["root"])
    n2_after = next(n for n in nodes if n["id"] == n2["id"])
    assert n2_after["step_status"] == "stale"
    # 末支答案不依赖上游等式，不受影响
    assert n2_after["leaf_status"] == "correct"
    # 失效时不能交卷
    r = c.post(f"/api/attempts/{aid}/submit").get_json()
    assert "error" in r
    # 就地重判后恢复
    r = c.post(f"/api/nodes/{n2['id']}/revalidate", json={"attempt_id": aid}).get_json()
    assert r["ok"]
    r = c.post(f"/api/attempts/{aid}/submit").get_json()
    assert r["ok"] and r["final_text"] == "{ 1 }"


def test_edit_split_value_stales_subtree():
    c, _ = make_client()
    pid = create_problem(c)
    aid = create_attempt(c, pid)
    root_id = tree(c, aid)["root"]["id"]
    c.post(f"/api/nodes/{root_id}/split", json={"attempt_id": aid, "value": "1"})
    nodes = flat(tree(c, aid)["root"])
    eq_node = next(n for n in nodes if n["cond_text"] == "x = 1")
    neq_node = next(n for n in nodes if n["cond_text"] == "x ≠ 1")
    # x=1 支：改写并答 {1}
    rewrite(c, aid, eq_node["id"], "(x-1)", "1")
    eq_leaf = flat(tree(c, aid)["root"])[-2]  # eq 支的改写叶
    r = answer(c, aid, eq_leaf["id"], "finite", "1")
    assert r["correct"] is True
    # x≠1 支：改写并答 空集
    rewrite(c, aid, neq_node["id"], "(x-1)(x-2)", "1")
    neq_leaf = [n for n in flat(tree(c, aid)["root"]) if n["is_leaf"]
                and n["id"] != eq_leaf["id"]][0]
    r = answer(c, aid, neq_leaf["id"], "empty")
    assert r["correct"] is True

    # 修改分界值 1 -> 2：x=2 支成为空域被收起（不计 stale、不阻塞）；
    # x≠2 支定义域非空，子树旧判定全部失效（1 个改写步骤 + 1 个末支答案）
    r = c.post(f"/api/nodes/{root_id}/edit_split",
               json={"attempt_id": aid, "value": "2"}).get_json()
    assert r["ok"]
    t = tree(c, aid)
    visible = flat(t["root"])
    eq_void = next(n for n in visible if n["cond_text"] == "x = 2")
    assert eq_void["domain_empty"] is True and eq_void["children"] == []
    stale_nodes = [n for n in visible if n["step_status"] == "stale"]
    assert len(stale_nodes) == 1  # 只有 neq 支的改写步骤可见且失效
    stale_leaves = [n for n in visible if n["is_leaf"] and n["leaf_status"] == "stale"]
    assert len(stale_leaves) == 1
    # 空域支整体略过：进度只统计 neq 支
    assert t["progress"]["void_branches"] == 1
    assert t["progress"]["can_submit"] is False

    # 一键重判：空域支里被收起的 stale 节点按规则跳过；neq 支变形仍正确，
    # 但旧答案在新定义域下错了
    r = c.post(f"/api/attempts/{aid}/revalidate_all").get_json()
    assert r["revalidated"] == 1
    assert r["void_skipped"] == 1  # 空域支收起的 stale 节点被跳过
    visible = flat(tree(c, aid)["root"])
    assert all(n["step_status"] == "valid" for n in visible)
    neq_leaf2 = next(n for n in visible if n["id"] == neq_leaf["id"])
    assert neq_leaf2["leaf_status"] == "incorrect"  # x≠2 支真实解集为 {1}

    # 修正 neq 支答案；空域支免答，此时即可交卷
    r = answer(c, aid, neq_leaf["id"], "finite", "1")
    assert r["correct"] is True
    r = c.post(f"/api/attempts/{aid}/submit").get_json()
    assert r["ok"] and r["final_text"] == "{ 1 }"
    assert r["void_branches_skipped"] == 1


def test_edit_split_recovers_void_branch_with_old_work():
    """改上游分界后，重新有定义域的支恢复原演算与答案，标记待重判，
    按新条件核对通过后才可交卷；仍为空域的子支继续略过。"""
    c, _ = make_client()
    pid = create_problem(c)
    aid = create_attempt(c, pid)
    root_id = tree(c, aid)["root"]["id"]
    c.post(f"/api/nodes/{root_id}/split", json={"attempt_id": aid, "value": "2"})
    nodes = flat(tree(c, aid)["root"])
    eq_void = next(n for n in nodes if n["cond_text"] == "x = 2")
    neq_node = next(n for n in nodes if n["cond_text"] == "x ≠ 2")
    # x=2 是空域；在收起前先给它补上演算与答案（模拟旧草稿/通过懒加载历史数据）
    # 直接走 API 会被空域拦截，因此先改分界到非空域值 1，做演算，再改回 2
    c.post(f"/api/nodes/{root_id}/edit_split",
           json={"attempt_id": aid, "value": "1"})
    nodes = flat(tree(c, aid)["root"])
    eq1 = next(n for n in nodes if n["cond_text"] == "x = 1")
    rewrite(c, aid, eq1["id"], "(x-1)", "1")
    eq_leaf = next(n for n in flat(tree(c, aid)["root"])
                   if n["parent_id"] == eq1["id"])
    assert answer(c, aid, eq_leaf["id"], "finite", "1")["correct"] is True
    # neq 支也答好，先交一份完整作业
    rewrite(c, aid, neq_node["id"], "(x-1)", "1")
    neq_leaf = next(n for n in flat(tree(c, aid)["root"])
                    if n["parent_id"] == neq_node["id"])
    assert answer(c, aid, neq_leaf["id"], "empty")["correct"] is True

    # 分界 1 -> 2：eq 支变空域被收起（草稿保留），neq 支失效待重判
    c.post(f"/api/nodes/{root_id}/edit_split",
           json={"attempt_id": aid, "value": "2"})
    t = tree(c, aid)
    eq2 = next(n for n in flat(t["root"]) if n["cond_text"] == "x = 2")
    assert eq2["domain_empty"] is True and eq2["children"] == []
    # 懒加载确认旧演算与答案仍在，且标记 stale
    full = c.get(f"/api/attempts/{aid}/node/{eq2['id']}/subtree").get_json()["node"]
    assert full["children"][0]["leaf_answer"]["values"] == ["1"]
    assert full["children"][0]["leaf_status"] == "stale"

    # 分界 2 -> -3（-3 也在原题定义域排除点 x≠2,-3 中）：仍为空域，继续略过
    c.post(f"/api/nodes/{root_id}/edit_split",
           json={"attempt_id": aid, "value": "-3"})
    t = tree(c, aid)
    eq3 = next(n for n in flat(t["root"]) if n["cond_text"] == "x = -3")
    assert eq3["domain_empty"] is True and eq3["children"] == []

    # 分界 -3 -> 1：eq 支恢复非空，原演算与答案重新显示但为 stale，必须重判
    c.post(f"/api/nodes/{root_id}/edit_split",
           json={"attempt_id": aid, "value": "1"})
    t = tree(c, aid)
    nodes = flat(t["root"])
    eq1b = next(n for n in nodes if n["cond_text"] == "x = 1")
    assert eq1b["domain_empty"] is False
    recovered_leaf = next(n for n in nodes if n["id"] == eq_leaf["id"])
    assert recovered_leaf["step_status"] == "stale"
    assert recovered_leaf["leaf_status"] == "stale"
    assert recovered_leaf["leaf_answer"]["values"] == ["1"]  # 原答案保留
    # 未重判不能交卷
    r = c.post(f"/api/attempts/{aid}/submit").get_json()
    assert "error" in r and "还不能交卷" in r["error"]
    # 就地重判恢复的支：变形与答案在新条件（仍是 x=1）下均正确
    r = c.post(f"/api/nodes/{recovered_leaf['id']}/revalidate",
               json={"attempt_id": aid}).get_json()
    assert r["ok"]
    # neq 支同样重判（其答案 empty 在 x≠1 下仍正确）
    r = c.post(f"/api/nodes/{neq_leaf['id']}/revalidate",
               json={"attempt_id": aid}).get_json()
    assert r["ok"]
    r = c.post(f"/api/attempts/{aid}/submit").get_json()
    assert r["ok"] and r["final_text"] == "{ 1 }" and r["void_branches_skipped"] == 0


def test_nonempty_domain_no_solution_branch_still_answered():
    """定义域非空但方程无解的支不属空域，必须照常作答，不能免答。"""
    c, _ = make_client()
    # 方程 (x-1)/1 = 0，定义域为全体实数；x=2 支非空域，但方程在 x=2 下无解
    pid = create_problem(c, p="(x-1)", q="1")
    aid = create_attempt(c, pid)
    root_id = tree(c, aid)["root"]["id"]
    c.post(f"/api/nodes/{root_id}/split", json={"attempt_id": aid, "value": "2"})
    t = tree(c, aid)
    eq_node = next(n for n in flat(t["root"]) if n["cond_text"] == "x = 2")
    assert eq_node["domain_empty"] is False       # 定义域 = {2}，非空
    assert t["progress"]["void_branches"] == 0
    # 未作答不能交卷
    r = c.post(f"/api/attempts/{aid}/submit").get_json()
    assert "error" in r
    # 该支方程无解，答空集才正确
    r = answer(c, aid, eq_node["id"], "empty")
    assert r["correct"] is True
    neq_node = next(n for n in flat(tree(c, aid)["root"])
                    if n["cond_text"] == "x ≠ 2")
    rewrite(c, aid, neq_node["id"], "(x-1)", "1")
    neq_leaf = next(n for n in flat(tree(c, aid)["root"])
                    if n["parent_id"] == neq_node["id"])
    assert answer(c, aid, neq_leaf["id"], "finite", "1")["correct"] is True
    r = c.post(f"/api/attempts/{aid}/submit").get_json()
    assert r["ok"] and r["final_text"] == "{ 1 }"


def test_independent_branch_unaffected():
    """修改一支不影响另一支。"""
    c, _ = make_client()
    pid = create_problem(c)
    aid = create_attempt(c, pid)
    root_id = tree(c, aid)["root"]["id"]
    c.post(f"/api/nodes/{root_id}/split", json={"attempt_id": aid, "value": "0"})
    nodes = flat(tree(c, aid)["root"])
    eq_node = next(n for n in nodes if n["cond_text"] == "x = 0")
    neq_node = next(n for n in nodes if n["cond_text"] == "x ≠ 0")
    # 两支各改写一步
    rewrite(c, aid, eq_node["id"], "(x-1)(x-2)", "1")
    rewrite(c, aid, neq_node["id"], "(x-1)(x-2)", "1")
    nodes = flat(tree(c, aid)["root"])
    eq_child = next(n for n in nodes if n["parent_id"] == eq_node["id"])
    neq_child = next(n for n in nodes if n["parent_id"] == neq_node["id"])
    # 修改 eq 支的改写 -> neq 支不受影响
    c.post(f"/api/nodes/{eq_child['id']}/edit",
           json={"attempt_id": aid, "p": "(x-1)(x-2)(x+3)", "q": "1"})
    nodes = flat(tree(c, aid)["root"])
    neq_child_after = next(n for n in nodes if n["id"] == neq_child["id"])
    assert neq_child_after["step_status"] == "valid"


# ------------------------------------------------------------ 删除与草稿恢复

def test_delete_and_draft_recovery():
    c, path = make_client()
    pid = create_problem(c)
    aid = create_attempt(c, pid)
    root_id = tree(c, aid)["root"]["id"]
    rewrite(c, aid, root_id, "(x-1)(x-2)", "1")
    n1 = flat(tree(c, aid)["root"])[1]
    rewrite(c, aid, n1["id"], "(x-1)", "1")
    # 删除最后一步
    n2 = flat(tree(c, aid)["root"])[2]
    r = c.post(f"/api/nodes/{n2['id']}/delete", json={"attempt_id": aid}).get_json()
    assert r["ok"]
    assert len(flat(tree(c, aid)["root"])) == 2
    # 撤销（删除子树）
    r = c.post(f"/api/nodes/{root_id}/delete_children",
               json={"attempt_id": aid}).get_json()
    assert r["ok"]
    assert len(flat(tree(c, aid)["root"])) == 1

    # 草稿恢复：同一数据库文件重新打开，演算仍在
    rewrite(c, aid, root_id, "(x-1)", "1")
    c2, _ = make_client(path)
    t = tree(c2, aid)
    assert len(flat(t["root"])) == 2
    assert t["attempt"]["student"] == "小明"


def test_pages_render():
    c, _ = make_client()
    pid = create_problem(c)
    aid = create_attempt(c, pid)
    for url in ["/", "/teacher", f"/attempt/{aid}", f"/attempt/{aid}?readonly=1"]:
        r = c.get(url)
        assert r.status_code == 200, url


# ------------------------------------------------------------ 直接运行

if __name__ == "__main__":
    import traceback
    fns = [(k, v) for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    failed = 0
    for name, fn in fns:
        try:
            fn()
            print(f"PASS {name}")
        except Exception:
            failed += 1
            print(f"FAIL {name}")
            traceback.print_exc()
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    raise SystemExit(1 if failed else 0)
