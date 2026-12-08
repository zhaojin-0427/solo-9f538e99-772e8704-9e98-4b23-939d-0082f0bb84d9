"""mathcore 单元测试：解析、解集运算、逐步判定、末支答案判定。

可用 pytest 运行，也可直接 python tests/test_mathcore.py。
"""
from fractions import Fraction as F

from app import mathcore as mc


# ------------------------------------------------------------ 解析

def test_parse_basic():
    assert mc.parse_poly("3") == (3, ())
    assert mc.parse_poly("-5") == (-5, ())
    assert mc.parse_poly("2*(x-1)*(2x+3)") == (2, ((1, -1), (2, 3)))
    assert mc.parse_poly("(x-1)(x+1)") == (1, ((1, -1), (1, 1)))       # 省略乘号
    assert mc.parse_poly("2x") == (2, ((1, 0),))
    assert mc.parse_poly("-(x-1)") == (-1, ((1, -1),))
    assert mc.parse_poly("(x-1)*2") == (2, ((1, -1),))
    assert mc.parse_poly("(-x+2)(3x)") == (1, ((-1, 2), (3, 0)))
    assert mc.parse_poly("(2)(x-1)") == (2, ((1, -1),))                 # 常数因式并入


def test_parse_zero():
    assert mc.is_zero(mc.parse_poly("0"))
    assert mc.is_zero(mc.parse_poly("0(x-1)"))
    assert mc.is_zero(mc.parse_poly("(0)(x-1)"))


def test_parse_errors():
    for bad in ["", "x+1", "(x-1)+2", "(x-1", "x*(", "2*(x-1))", "x/2"]:
        try:
            mc.parse_poly(bad)
        except mc.ParseError:
            pass
        else:
            raise AssertionError(f"应当拒绝: {bad!r}")


def test_parse_factor_limit():
    assert len(mc.parse_poly("x*x*x*x")[1]) == 4
    try:
        mc.parse_poly("x*x*x*x*x")
    except mc.ParseError:
        pass
    else:
        raise AssertionError("超过 4 个一次因式应当拒绝")


def test_parse_rational():
    assert mc.parse_rational("3/2") == F(3, 2)
    assert mc.parse_rational("-2") == F(-2)
    assert mc.parse_rational("1.5") == F(3, 2)
    assert mc.parse_value_list("x=1, x=-3/2") == [F(1), F(-3, 2)]


# ------------------------------------------------------------ 解集运算

def test_sset_ops():
    a = mc.SSet.finite({F(1), F(2)})
    b = mc.SSet.finite({F(2), F(3)})
    assert a.intersect(b).elems == frozenset({F(2)})
    assert a.union(b).elems == frozenset({F(1), F(2), F(3)})
    c = mc.SSet.cofinite_excl({F(5)})
    assert c.contains(F(1)) and not c.contains(F(5))
    assert a.intersect(c).elems == frozenset({F(1), F(2)})
    assert c.intersect(mc.SSet.cofinite_excl({F(7)})).elems == frozenset({F(5), F(7)})
    assert c.union(a).elems == frozenset({F(5)})  # R\{5} ∪ {1,2} = R\{5}
    assert c.union(mc.SSet.finite({F(5)})).elems == frozenset()  # 补回 5 -> R
    assert a.difference_example(b) == F(1)
    assert b.difference_example(a) == F(3)
    assert b.difference_example(b) is None
    # 余有限 \ 有限：能给出具体反例
    ex = c.difference_example(mc.SSet.finite({F(0), F(1), F(-1)}))
    assert ex is not None and ex not in {F(0), F(1), F(-1), F(5)}


# ------------------------------------------------------------ 定义域

def problem():
    """示例题：(x-1)(x-2)/((x-2)(x+3)) = 0，定义域 x≠2,-3，解集 {1}。"""
    p = mc.parse_poly("(x-1)(x-2)")
    q = mc.parse_poly("(x-2)(x+3)")
    return p, q


def test_domain():
    _, q = problem()
    d = mc.comparison_domain(q, [])
    assert d.cofinite and d.elems == frozenset({F(2), F(-3)})
    d = mc.comparison_domain(q, [("neq", F(1))])
    assert d.elems == frozenset({F(2), F(-3), F(1)})
    d = mc.comparison_domain(q, [("eq", F(1))])
    assert (not d.cofinite) and d.elems == frozenset({F(1)})
    # x=a 与原题定义域冲突 -> 空
    d = mc.comparison_domain(q, [("eq", F(2))])
    assert d.is_empty()
    # x=a 与本支 neq 冲突 -> 空
    d = mc.comparison_domain(q, [("neq", F(1)), ("eq", F(1))])
    assert d.is_empty()
    # 两个不同的 eq -> 空
    d = mc.comparison_domain(q, [("eq", F(1)), ("eq", F(2))])
    assert d.is_empty()


# ------------------------------------------------------------ 逐步判定

def test_step_multiply_by_denominator_ok():
    p, q = problem()
    ok, msg = mc.check_step(q, [], p, q, mc.parse_poly("(x-1)(x-2)"), mc.parse_poly("1"))
    assert ok, msg


def test_step_cancel_ok():
    p, q = problem()
    ok, msg = mc.check_step(q, [], p, q, mc.parse_poly("(x-1)"), mc.parse_poly("1"))
    assert ok, msg


def test_step_extra_roots_outside_domain_ok():
    """乘以含原定义域外零点的式子：增根不在定义域内，不算错。"""
    p, q = problem()
    ok, msg = mc.check_step(q, [], p, q,
                            mc.parse_poly("(x-1)(x-2)(x+3)"), mc.parse_poly("1"))
    assert ok, msg


def test_step_extraneous_root_counterexample():
    p, q = problem()
    ok, msg = mc.check_step(q, [], p, q, mc.parse_poly("(x-1)(x+1)"), mc.parse_poly("1"))
    assert not ok
    assert "增根" in msg and "x = -1" in msg


def test_step_missing_root_counterexample():
    p, q = problem()
    ok, msg = mc.check_step(q, [], p, q, mc.parse_poly("(x-2)"), mc.parse_poly("1"))
    assert not ok
    assert "漏根" in msg and "x = 1" in msg


def test_step_identity_detected():
    p, q = problem()
    ok, msg = mc.check_step(q, [], p, q, mc.parse_poly("0"), mc.parse_poly("(x-2)"))
    assert not ok
    assert "恒等式" in msg and "增根" in msg


def test_step_identity_valid_when_solution_is_domain():
    """原题本身是恒等式时，改写成 0/Q 应判对。"""
    q = mc.parse_poly("(x-1)")
    p0 = mc.parse_poly("0")
    ok, msg = mc.check_step(q, [], p0, q, mc.parse_poly("0"), mc.parse_poly("1"))
    assert ok, msg


def test_step_under_branch_conditions():
    p, q = problem()
    # x≠1 支：解集变空，改成 (x-1)(x-2)/1=0 仍保持空解集
    ok, msg = mc.check_step(q, [("neq", F(1))], p, q,
                            mc.parse_poly("(x-1)(x-2)"), mc.parse_poly("1"))
    assert ok, msg
    # x=1 支：约分后 (x-1)/1=0 在 x=1 下解集 {1}，正确
    ok, msg = mc.check_step(q, [("eq", F(1))], p, q,
                            mc.parse_poly("(x-1)"), mc.parse_poly("1"))
    assert ok, msg
    # x=1 支：改成 (x-2)/1=0 在 x=1 下无解 -> 漏根 x=1
    ok, msg = mc.check_step(q, [("eq", F(1))], p, q,
                            mc.parse_poly("(x-2)"), mc.parse_poly("1"))
    assert not ok and "漏根" in msg and "x = 1" in msg


# ------------------------------------------------------------ 末支答案

def test_leaf_finite():
    p, q = problem()
    ok, _ = mc.check_leaf_answer(q, [], p, q, "finite", [F(1)])
    assert ok
    ok, msg = mc.check_leaf_answer(q, [], p, q, "finite", [F(1), F(2)])
    assert not ok and "多了 x = 2" in msg
    ok, msg = mc.check_leaf_answer(q, [], p, q, "empty", [])
    assert not ok and "漏了 x = 1" in msg


def test_leaf_identity():
    q = mc.parse_poly("(x-1)")
    p0 = mc.parse_poly("0")
    ok, msg = mc.check_leaf_answer(q, [], p0, q, "identity", [])
    assert ok, msg
    ok, msg = mc.check_leaf_answer(q, [], p0, q, "finite", [F(0)])
    assert not ok  # 真实解集是定义域全体，不是有限集


def test_leaf_cofinite():
    """0/((x-1)(x-2))=0 在定义域 x≠1 下解集为全体实数去掉 {1, 2}。"""
    q_orig = mc.parse_poly("(x-1)")
    p0 = mc.parse_poly("0")
    q2 = mc.parse_poly("(x-1)(x-2)")
    ok, msg = mc.check_leaf_answer(q_orig, [], p0, q2, "cofinite", [F(2)])
    assert ok, msg
    ok, msg = mc.check_leaf_answer(q_orig, [], p0, q2, "cofinite", [F(3)])
    assert not ok


def test_leaf_empty_branch():
    """x=2 支（不在原题定义域内）：任何方程解集为空。"""
    p, q = problem()
    ok, msg = mc.check_leaf_answer(q, [("eq", F(2))], p, q, "empty", [])
    assert ok, msg


def test_void_branch_solutions_always_empty():
    """空域（定义域为空）下，无论方程如何，解集恒为空；非空域但无解则仍是普通支。"""
    p, q = problem()
    # 空域：与沿途条件矛盾
    d_void = mc.comparison_domain(q, [("eq", F(2))])
    assert d_void.is_empty()
    assert mc.equation_solutions(p, q, d_void).is_empty()
    # 恒等式方程落在空域，解集依然为空
    assert mc.equation_solutions(mc.parse_poly("0"), q, d_void).is_empty()
    # 非空域、方程无解：定义域本身非空，不能按空域略过
    d_nonempty = mc.comparison_domain(mc.parse_poly("1"), [("eq", F(2))])
    assert not d_nonempty.is_empty()
    no_sol = mc.equation_solutions(mc.parse_poly("(x-1)"), mc.parse_poly("1"), d_nonempty)
    assert no_sol.is_empty()  # 有定义域、无解方程 -> 学生仍需答空集
    # 嵌套条件：先 neq 再 eq 同一点 -> 空域
    d_nested = mc.comparison_domain(q, [("neq", F(1)), ("eq", F(1))])
    assert d_nested.is_empty()
    # 两个不同 eq -> 空域
    assert mc.comparison_domain(q, [("eq", F(1)), ("eq", F(2))]).is_empty()
    # 正常条件非空域
    assert not mc.comparison_domain(q, [("neq", F(1))]).is_empty()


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
