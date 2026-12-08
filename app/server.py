"""Flask 应用：分式方程批阅网页。

页面：
  /            学生首页（选题、开始/继续作答）
  /teacher     教师页（出题、查看作答）
  /attempt/<id>  作答/演算页（已交卷或 ?readonly=1 时只读）

API：见各路由。所有演算草稿实时写入 SQLite，可随时恢复。
"""
from __future__ import annotations

import functools
import json
import os
from fractions import Fraction

from flask import Flask, abort, jsonify, render_template, request

from .db import DB, dumps_poly, loads
from . import mathcore as mc


def create_app(db_path=None):
    db_path = db_path or os.environ.get("DB_PATH") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "app.db")
    app = Flask(__name__)
    db = DB(db_path)
    app.config["DB"] = db

    # ------------------------------------------------------------ 工具

    def api(view):
        """统一异常处理：ParseError/用户输入问题 -> 400 JSON。"""
        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            try:
                return view(*args, **kwargs)
            except mc.ParseError as e:
                return jsonify({"error": str(e)}), 400
            except ValueError as e:
                return jsonify({"error": str(e)}), 400
        return wrapper

    def kind_of(node):
        if node["parent_id"] is None:
            return "root"
        return "split" if node["cond_type"] else "rewrite"

    def polys_of(node):
        return (mc.poly_from_json(loads(node["p_json"])),
                mc.poly_from_json(loads(node["q_json"])))

    def children_map(nodes):
        ch = {}
        for n in nodes.values():
            ch.setdefault(n["parent_id"], []).append(n["id"])
        for ids in ch.values():
            ids.sort()
        return ch

    def subtree_ids(ch, nid):
        out, stack = [], [nid]
        while stack:
            cur = stack.pop()
            out.append(cur)
            stack.extend(ch.get(cur, []))
        return out

    def path_conds(nodes, nid):
        conds = []
        cur = nodes[nid]
        while cur["parent_id"] is not None:
            if cur["cond_type"]:
                conds.append((cur["cond_type"], Fraction(cur["cond_value"])))
            cur = nodes[cur["parent_id"]]
        conds.reverse()
        return conds

    def load_attempt(aid):
        attempt = db.get_attempt(aid)
        if not attempt:
            abort(404)
        problem = db.get_problem(attempt["problem_id"])
        nodes = db.get_nodes(aid)
        return attempt, problem, nodes

    def require_editable(attempt):
        if attempt["submitted"]:
            raise ValueError("该作答已交卷，不能再修改")

    def get_node(nodes, nid):
        if nid not in nodes:
            abort(404)
        return nodes[nid]

    # ------------------------------------------------- 失效级联与重判

    def after_equation_change(nodes, ch, nid):
        """节点 nid 的等式刚被修改（或被上游镜像）：让受影响的旧判定失效。

        - 直接改写子节点：其「与父节点一致」的判定失效 -> stale；
        - 两个分类子节点：等式随父节点镜像更新，并递归处理其子树；
        - 其余更深节点的判定不依赖 nid 的等式，不受影响。
        """
        kids = ch.get(nid, [])
        if len(kids) == 1:
            db.update_node(kids[0], step_status="stale")
            nodes[kids[0]]["step_status"] = "stale"
        elif len(kids) == 2:
            src = nodes[nid]
            for kid in kids:
                db.update_node(kid, p_json=src["p_json"], q_json=src["q_json"])
                nodes[kid]["p_json"] = src["p_json"]
                nodes[kid]["q_json"] = src["q_json"]
                if not ch.get(kid) and nodes[kid]["leaf_status"]:
                    db.update_node(kid, leaf_status="stale")
                    nodes[kid]["leaf_status"] = "stale"
                after_equation_change(nodes, ch, kid)

    def stale_whole_subtree(nodes, ch, nid):
        """分界值改变后，子树内所有改写判定与末支答案全部失效。"""
        for did in subtree_ids(ch, nid):
            n = nodes[did]
            if kind_of(n) == "rewrite" and n["step_status"] != "stale":
                db.update_node(did, step_status="stale")
                n["step_status"] = "stale"
            if not ch.get(did) and n["leaf_status"]:
                db.update_node(did, leaf_status="stale")
                n["leaf_status"] = "stale"

    def revalidate_node(nodes, ch, q_orig, nid):
        """就地重判一个节点（失效的改写判定和/或末支答案）。"""
        n = nodes[nid]
        done = []
        if kind_of(n) == "rewrite" and n["step_status"] == "stale":
            parent = nodes[n["parent_id"]]
            if kind_of(parent) == "rewrite" and parent["step_status"] != "valid":
                raise ValueError("请先重判并修正更上游的步骤")
            conds = path_conds(nodes, nid)
            ok, msg = mc.check_step(q_orig, conds, *polys_of(parent), *polys_of(n))
            db.update_node(nid, step_status="valid" if ok else "invalid",
                           step_message=msg)
            n["step_status"] = "valid" if ok else "invalid"
            n["step_message"] = msg
            done.append("本步变形")
        if not ch.get(nid) and n["leaf_status"] == "stale":
            if n["step_status"] != "valid":
                raise ValueError("请先使本步变形判定通过，再重判答案")
            ans = loads(n["leaf_answer_json"])
            conds = path_conds(nodes, nid)
            ok, msg = mc.check_leaf_answer(
                q_orig, conds, *polys_of(n), ans["type"],
                [Fraction(v) for v in ans["values"]])
            db.update_node(nid, leaf_status="correct" if ok else "incorrect",
                           leaf_message=msg)
            n["leaf_status"] = "correct" if ok else "incorrect"
            n["leaf_message"] = msg
            done.append("末支答案")
        if not done:
            raise ValueError("该节点没有需要重判的内容")
        return "、".join(done) + "已重判"

    # ------------------------------------------------- 树视图

    def node_view(nodes, ch, q_orig, nid):
        n = nodes[nid]
        p, q = polys_of(n)
        conds = path_conds(nodes, nid)
        domain = mc.comparison_domain(q_orig, conds)
        kids = ch.get(nid, [])
        cond_text = None
        if n["cond_type"]:
            sign = "=" if n["cond_type"] == "eq" else "≠"
            cond_text = f"x {sign} {mc.fmt_frac(Fraction(n['cond_value']))}"
        split_value = None
        if len(kids) == 2 and nodes[kids[0]]["cond_value"] is not None:
            split_value = mc.fmt_frac(Fraction(nodes[kids[0]]["cond_value"]))
        return {
            "id": nid,
            "parent_id": n["parent_id"],
            "kind": kind_of(n),
            "cond_text": cond_text,
            "split_value": split_value,
            "eq_html": mc.fmt_equation_html(p, q),
            "p_text": mc.fmt_poly(p),
            "q_text": mc.fmt_poly(q),
            "step_status": n["step_status"],
            "step_message": n["step_message"],
            "is_leaf": not kids,
            "leaf_answer": loads(n["leaf_answer_json"]) if n["leaf_answer_json"] else None,
            "leaf_status": n["leaf_status"],
            "leaf_message": n["leaf_message"],
            "conds_text": [("x = " if t == "eq" else "x ≠ ") + mc.fmt_frac(v)
                           for t, v in conds],
            "domain_text": mc.describe_domain(domain),
            "children": [node_view(nodes, ch, q_orig, k) for k in kids],
        }

    def progress(nodes, ch):
        steps = [n for n in nodes.values() if kind_of(n) != "root"]
        leaves = [n for n in nodes.values() if not ch.get(n["id"])]
        steps_bad = [n for n in steps if n["step_status"] != "valid"]
        leaves_bad = [n for n in leaves if n["leaf_status"] != "correct"]
        return {
            "steps_total": len(steps),
            "steps_valid": len(steps) - len(steps_bad),
            "steps_bad": len(steps_bad),
            "leaves_total": len(leaves),
            "leaves_correct": len(leaves) - len(leaves_bad),
            "leaves_bad": len(leaves_bad),
            "can_submit": not steps_bad and not leaves_bad,
        }

    def tree_payload(aid):
        attempt, problem, nodes = load_attempt(aid)
        ch = children_map(nodes)
        root_id = next(n["id"] for n in nodes.values() if n["parent_id"] is None)
        q_orig = mc.poly_from_json(loads(problem["q_json"]))
        p_orig = mc.poly_from_json(loads(problem["p_json"]))
        return {
            "attempt": attempt,
            "problem": {
                "id": problem["id"],
                "title": problem["title"],
                "eq_html": mc.fmt_equation_html(p_orig, q_orig),
                "domain_text": mc.describe_domain(mc.comparison_domain(q_orig, [])),
            },
            "root": node_view(nodes, ch, q_orig, root_id),
            "progress": progress(nodes, ch),
        }

    # ------------------------------------------------------------ 页面

    @app.route("/")
    def index():
        return render_template("index.html",
                               problems=db.list_problems(),
                               attempts=db.list_attempts())

    @app.route("/teacher")
    def teacher():
        return render_template("teacher.html",
                               problems=db.list_problems(),
                               attempts=db.list_attempts())

    @app.route("/attempt/<int:aid>")
    def work(aid):
        attempt = db.get_attempt(aid)
        if not attempt:
            abort(404)
        readonly = bool(attempt["submitted"]) or request.args.get("readonly") == "1"
        return render_template("work.html", aid=aid, readonly=readonly)

    # ------------------------------------------------------------ API：题目与作答

    @app.post("/api/problems")
    @api
    def api_create_problem():
        data = request.get_json(force=True)
        title = (data.get("title") or "").strip() or "未命名题目"
        p = mc.parse_poly(data.get("p", ""))
        q = mc.parse_poly(data.get("q", ""))
        if mc.is_zero(q):
            raise mc.ParseError("分母 Q 不能恒为零")
        pid = db.create_problem(title, dumps_poly(mc.poly_to_json(p)),
                                dumps_poly(mc.poly_to_json(q)))
        return jsonify({"ok": True, "id": pid})

    @app.post("/api/attempts")
    @api
    def api_create_attempt():
        data = request.get_json(force=True)
        problem = db.get_problem(int(data.get("problem_id", 0)))
        if not problem:
            raise ValueError("题目不存在")
        student = (data.get("student") or "").strip() or "匿名"
        aid = db.create_attempt(problem["id"], student)
        db.add_node(aid, None, problem["p_json"], problem["q_json"],
                    step_status="valid", step_message="原题")
        return jsonify({"ok": True, "id": aid})

    @app.get("/api/attempts/<int:aid>/tree")
    @api
    def api_tree(aid):
        return jsonify(tree_payload(aid))

    # ------------------------------------------------------------ API：演算操作

    @app.post("/api/nodes/<int:nid>/rewrite")
    @api
    def api_rewrite(nid):
        data = request.get_json(force=True)
        aid = int(data["attempt_id"])
        attempt, problem, nodes = load_attempt(aid)
        require_editable(attempt)
        node = get_node(nodes, nid)
        ch = children_map(nodes)
        if ch.get(nid):
            raise ValueError("该步骤已有后续，请先删除后续或在其分支上继续")
        p = mc.parse_poly(data.get("p", ""))
        q = mc.parse_poly(data.get("q", ""))
        if mc.is_zero(q):
            raise mc.ParseError("分母 Q 不能恒为零")
        q_orig = mc.poly_from_json(loads(problem["q_json"]))
        conds = path_conds(nodes, nid)
        ok, msg = mc.check_step(q_orig, conds, *polys_of(node), p, q)
        db.add_node(aid, nid, dumps_poly(mc.poly_to_json(p)),
                    dumps_poly(mc.poly_to_json(q)),
                    step_status="valid" if ok else "invalid", step_message=msg)
        return jsonify({"ok": True, "valid": ok, "message": msg})

    @app.post("/api/nodes/<int:nid>/split")
    @api
    def api_split(nid):
        data = request.get_json(force=True)
        aid = int(data["attempt_id"])
        attempt, problem, nodes = load_attempt(aid)
        require_editable(attempt)
        node = get_node(nodes, nid)
        ch = children_map(nodes)
        if ch.get(nid):
            raise ValueError("该步骤已有后续，请先删除后续")
        a = mc.parse_rational(data.get("value", ""))
        q_orig = mc.poly_from_json(loads(problem["q_json"]))
        conds = path_conds(nodes, nid)
        d_eq = mc.comparison_domain(q_orig, conds + [("eq", a)])
        a_txt = mc.fmt_frac(a)
        msg_eq = f"分类讨论：x = {a_txt}"
        if d_eq.is_empty():
            msg_eq += "；注意：该值不在原题定义域内或与本支已有条件矛盾，本支定义域为空"
        msg_neq = f"分类讨论：x ≠ {a_txt}"
        db.add_node(aid, nid, node["p_json"], node["q_json"],
                    cond_type="eq", cond_value=str(a),
                    step_status="valid", step_message=msg_eq)
        db.add_node(aid, nid, node["p_json"], node["q_json"],
                    cond_type="neq", cond_value=str(a),
                    step_status="valid", step_message=msg_neq)
        return jsonify({"ok": True})

    @app.post("/api/nodes/<int:nid>/edit")
    @api
    def api_edit(nid):
        """修改某一步的等式：本步立即重判，受影响的下游旧判定失效。"""
        data = request.get_json(force=True)
        aid = int(data["attempt_id"])
        attempt, problem, nodes = load_attempt(aid)
        require_editable(attempt)
        node = get_node(nodes, nid)
        if kind_of(node) != "rewrite":
            raise ValueError("只能修改改写步骤的等式（分类分支的等式随其父步骤）")
        p = mc.parse_poly(data.get("p", ""))
        q = mc.parse_poly(data.get("q", ""))
        if mc.is_zero(q):
            raise mc.ParseError("分母 Q 不能恒为零")
        q_orig = mc.poly_from_json(loads(problem["q_json"]))
        parent = nodes[node["parent_id"]]
        conds = path_conds(nodes, nid)
        ok, msg = mc.check_step(q_orig, conds, *polys_of(parent), p, q)
        db.update_node(nid,
                       p_json=dumps_poly(mc.poly_to_json(p)),
                       q_json=dumps_poly(mc.poly_to_json(q)),
                       step_status="valid" if ok else "invalid",
                       step_message=msg)
        node["p_json"] = dumps_poly(mc.poly_to_json(p))
        node["q_json"] = dumps_poly(mc.poly_to_json(q))
        node["step_status"] = "valid" if ok else "invalid"
        node["step_message"] = msg
        ch = children_map(nodes)
        if not ch.get(nid) and node["leaf_status"]:
            db.update_node(nid, leaf_status="stale")
            node["leaf_status"] = "stale"
        after_equation_change(nodes, ch, nid)
        return jsonify({"ok": True, "valid": ok, "message": msg})

    @app.post("/api/nodes/<int:nid>/edit_split")
    @api
    def api_edit_split(nid):
        """修改分类讨论的分界值：两个分支子树内的旧判定全部失效。"""
        data = request.get_json(force=True)
        aid = int(data["attempt_id"])
        attempt, problem, nodes = load_attempt(aid)
        require_editable(attempt)
        node = get_node(nodes, nid)
        ch = children_map(nodes)
        kids = ch.get(nid, [])
        if len(kids) != 2 or not all(nodes[k]["cond_type"] for k in kids):
            raise ValueError("该步骤没有分类讨论分支")
        a = mc.parse_rational(data.get("value", ""))
        for k in kids:
            db.update_node(k, cond_value=str(a))
            nodes[k]["cond_value"] = str(a)
            stale_whole_subtree(nodes, ch, k)
        return jsonify({"ok": True})

    @app.post("/api/nodes/<int:nid>/delete")
    @api
    def api_delete(nid):
        data = request.get_json(force=True)
        aid = int(data["attempt_id"])
        attempt, problem, nodes = load_attempt(aid)
        require_editable(attempt)
        node = get_node(nodes, nid)
        if kind_of(node) != "rewrite":
            raise ValueError("只能删除改写步骤（分类分支请用「撤销分类讨论」）")
        ch = children_map(nodes)
        db.delete_nodes(subtree_ids(ch, nid))
        return jsonify({"ok": True})

    @app.post("/api/nodes/<int:nid>/delete_children")
    @api
    def api_delete_children(nid):
        data = request.get_json(force=True)
        aid = int(data["attempt_id"])
        attempt, problem, nodes = load_attempt(aid)
        require_editable(attempt)
        get_node(nodes, nid)
        ch = children_map(nodes)
        ids = []
        for kid in ch.get(nid, []):
            ids.extend(subtree_ids(ch, kid))
        db.delete_nodes(ids)
        return jsonify({"ok": True})

    @app.post("/api/nodes/<int:nid>/revalidate")
    @api
    def api_revalidate(nid):
        data = request.get_json(force=True)
        aid = int(data["attempt_id"])
        attempt, problem, nodes = load_attempt(aid)
        require_editable(attempt)
        get_node(nodes, nid)
        ch = children_map(nodes)
        q_orig = mc.poly_from_json(loads(problem["q_json"]))
        msg = revalidate_node(nodes, ch, q_orig, nid)
        return jsonify({"ok": True, "message": msg})

    @app.post("/api/attempts/<int:aid>/revalidate_all")
    @api
    def api_revalidate_all(aid):
        attempt, problem, nodes = load_attempt(aid)
        require_editable(attempt)
        ch = children_map(nodes)
        q_orig = mc.poly_from_json(loads(problem["q_json"]))
        done, failed = 0, 0
        for nid in sorted(nodes):
            n = nodes[nid]
            need_step = kind_of(n) == "rewrite" and n["step_status"] == "stale"
            need_leaf = not ch.get(nid) and n["leaf_status"] == "stale"
            if not (need_step or need_leaf):
                continue
            try:
                revalidate_node(nodes, ch, q_orig, nid)
                done += 1
            except ValueError:
                failed += 1
        return jsonify({"ok": True, "revalidated": done, "skipped": failed})

    @app.post("/api/nodes/<int:nid>/answer")
    @api
    def api_answer(nid):
        data = request.get_json(force=True)
        aid = int(data["attempt_id"])
        attempt, problem, nodes = load_attempt(aid)
        require_editable(attempt)
        node = get_node(nodes, nid)
        ch = children_map(nodes)
        if ch.get(nid):
            raise ValueError("该步骤不是末支")
        if node["step_status"] != "valid":
            raise ValueError("请先使本步变形判定通过，再填写末支解集")
        ans_type = data.get("type")
        if ans_type not in ("empty", "finite", "identity", "cofinite"):
            raise ValueError("未知的答案类型")
        values = mc.parse_value_list(data.get("values", "")) \
            if ans_type in ("finite", "cofinite") else []
        q_orig = mc.poly_from_json(loads(problem["q_json"]))
        conds = path_conds(nodes, nid)
        ok, msg = mc.check_leaf_answer(q_orig, conds, *polys_of(node),
                                       ans_type, values)
        ans_json = json.dumps({"type": ans_type,
                               "values": [str(v) for v in values]},
                              ensure_ascii=False)
        db.update_node(nid, leaf_answer_json=ans_json,
                       leaf_status="correct" if ok else "incorrect",
                       leaf_message=msg)
        return jsonify({"ok": True, "correct": ok, "message": msg})

    @app.post("/api/attempts/<int:aid>/submit")
    @api
    def api_submit(aid):
        attempt, problem, nodes = load_attempt(aid)
        require_editable(attempt)
        ch = children_map(nodes)
        prog = progress(nodes, ch)
        if not prog["can_submit"]:
            raise ValueError(
                f"还不能交卷：{prog['steps_bad']} 个变形步骤未通过或失效，"
                f"{prog['leaves_bad']} 个末支答案未通过")
        q_orig = mc.poly_from_json(loads(problem["q_json"]))
        p_orig = mc.poly_from_json(loads(problem["p_json"]))
        total = mc.SSet.finite()
        for n in nodes.values():
            if ch.get(n["id"]):
                continue
            conds = path_conds(nodes, n["id"])
            domain = mc.comparison_domain(q_orig, conds)
            total = total.union(mc.equation_solutions(*polys_of(n), domain))
        d0 = mc.comparison_domain(q_orig, [])
        direct = mc.equation_solutions(p_orig, q_orig, d0)
        final_text = mc.describe_sset(total, d0)
        consistent = total.equal(direct)
        db.mark_submitted(aid, final_text)
        return jsonify({"ok": True, "final_text": final_text,
                        "consistent": consistent})

    return app


def seed_demo(db):
    """首次启动时放入示例题目。"""
    if db.list_problems():
        return
    demos = [
        ("示例 1：约分与增根", "(x-1)(x-2)", "(x-2)(x+3)"),
        ("示例 2：需要分类讨论", "2(x-1)(x+2)", "(x-1)(x-4)"),
    ]
    for title, p, q in demos:
        pid = db.create_problem(title, dumps_poly(mc.poly_to_json(mc.parse_poly(p))),
                                dumps_poly(mc.poly_to_json(mc.parse_poly(q))))
        _ = pid
