"""分式方程核心：解析、定义域、解集比较、逐步判定。

P(x)、Q(x) 均为「整常数 × 至多 4 个整系数一次因式」，内部表示为
    (const:int, factors:tuple[tuple[int,int], ...])
即 const * Π(a_i*x + b_i)。规范化后所有因式满足 a_i != 0；
零多项式（恒等于 0）统一表示为 (0, ())。

解集用 SSet 表示：有限集或余有限集（全体实数去掉有限个点），
从而可以精确处理恒等式（解集为定义域的情形）并给出具体反例。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction

MAX_FACTORS = 4


class ParseError(ValueError):
    """表达式无法解析或不符合题目形式要求。"""


# ---------------------------------------------------------------- 多项式

def normalize(const, factors):
    """把 (const, [(a,b)...]) 规范化：常数因式并入 const，零因式使整体为 0。"""
    c = int(const)
    fs = []
    for a, b in factors:
        a, b = int(a), int(b)
        if a == 0:
            c *= b
        else:
            fs.append((a, b))
    if c == 0:
        return (0, ())
    return (c, tuple(fs))


def is_zero(poly):
    return poly[0] == 0


def is_const(poly):
    return len(poly[1]) == 0


def roots(poly):
    """非零多项式的全部根（有理数集合）。"""
    _, fs = poly
    return {Fraction(-b, a) for a, b in fs}


def poly_zero_at(poly, x):
    c, fs = poly
    if c == 0:
        return True
    return any(a * x + b == 0 for a, b in fs)


def poly_to_json(poly):
    c, fs = poly
    return [c, [list(f) for f in fs]]


def poly_from_json(data):
    c, fs = data
    return (int(c), tuple((int(a), int(b)) for a, b in fs))


# ---------------------------------------------------------------- 解析

def _tokenize(s):
    toks = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch.isspace():
            i += 1
        elif ch.isdigit():
            j = i
            while j < len(s) and s[j].isdigit():
                j += 1
            toks.append(("num", int(s[i:j])))
            i = j
        elif ch in "xX":
            toks.append(("x", None))
            i += 1
        elif ch in "+-*()":
            toks.append((ch, None))
            i += 1
        elif ch in "·×*":
            toks.append(("*", None))
            i += 1
        else:
            raise ParseError(f"无法识别的字符：{ch!r}")
    return toks


class _Parser:
    def __init__(self, toks):
        self.toks = toks
        self.i = 0

    def peek(self):
        return self.toks[self.i][0] if self.i < len(self.toks) else None

    def next(self):
        tok = self.toks[self.i]
        self.i += 1
        return tok


def _mul(p1, p2):
    return (p1[0] * p2[0], p1[1] + p2[1])


def _parse_atom(p):
    pk = p.peek()
    if pk == "num":
        return (p.next()[1], ())
    if pk == "x":
        p.next()
        return (1, ((1, 0),))
    if pk == "(":
        p.next()
        lin = _parse_linear(p)
        if p.peek() != ")":
            raise ParseError("缺少右括号 )")
        p.next()
        return (1, (lin,))
    raise ParseError("此处应为整数、x 或 (一次因式)")


def _parse_linear(p):
    """括号内的一次式：如 x-1、2x+3、-x、5。返回 (a, b) 表示 ax+b。"""
    a = b = 0
    sign = 1
    nterms = 0
    while True:
        pk = p.peek()
        if pk in ("+", "-"):
            sign = 1 if p.next()[0] == "+" else -1
        elif pk == "num":
            coef = p.next()[1]
            if p.peek() == "x":
                p.next()
                a += sign * coef
            else:
                b += sign * coef
            sign = 1
            nterms += 1
        elif pk == "x":
            p.next()
            a += sign
            sign = 1
            nterms += 1
        else:
            break
    if nterms == 0:
        raise ParseError("括号内应为一次式，如 (x-1) 或 (2x+3)")
    return (a, b)


def parse_poly(text):
    """解析「整常数 × 至多 4 个整系数一次因式」。

    接受形如  2*(x-1)*(2x+3)、(x-1)(x+1)、3、2x、-(x-1) 的写法。
    """
    if text is None or not str(text).strip():
        raise ParseError("表达式为空")
    toks = _tokenize(str(text))
    if not toks:
        raise ParseError("表达式为空")
    p = _Parser(toks)
    sign = 1
    if p.peek() in ("+", "-"):
        if p.next()[0] == "-":
            sign = -1
    val = _parse_atom(p)
    if sign == -1:
        val = (-val[0], val[1])
    while True:
        pk = p.peek()
        if pk == "*":
            p.next()
        elif pk in ("num", "x", "("):
            pass  # 允许省略乘号，如 (x-1)(x+1)、2(x-1)
        else:
            break
        val = _mul(val, _parse_atom(p))
    if p.peek() is not None:
        raise ParseError(
            "表达式应为整常数或一次因式的乘积，如 2*(x-1)*(2x+3)；"
            "因式之间只能相乘，不能相加减"
        )
    val = normalize(*val)
    if len(val[1]) > MAX_FACTORS:
        raise ParseError(f"一次因式最多 {MAX_FACTORS} 个")
    return val


def parse_rational(text):
    """解析有理数：整数、分数 a/b 或有限小数。"""
    t = str(text).strip()
    if not t:
        raise ParseError("数值为空")
    try:
        return Fraction(t)
    except (ValueError, ZeroDivisionError):
        raise ParseError(f"无法解析为有理数：{text!r}（应为整数、分数如 3/2 或小数）")


def parse_value_list(text):
    """解析逗号/空格分隔的若干有理数，允许写成 x=1, x=3/2。"""
    if not str(text).strip():
        return []
    vals = []
    for part in re.split(r"[,，、;；\s]+", str(text).strip()):
        if not part:
            continue
        if part[:2].lower() == "x=":
            part = part[2:]
        vals.append(parse_rational(part))
    return vals


# ---------------------------------------------------------------- 解集

@dataclass(frozen=True)
class SSet:
    """实数集：有限集（cofinite=False，elems 为元素）或
    余有限集（cofinite=True，elems 为被排除的点，即 R \\ elems）。"""
    cofinite: bool
    elems: frozenset

    @staticmethod
    def finite(s=()):
        return SSet(False, frozenset(s))

    @staticmethod
    def cofinite_excl(s=()):
        return SSet(True, frozenset(s))

    def contains(self, x):
        return (x not in self.elems) if self.cofinite else (x in self.elems)

    def is_empty(self):
        return (not self.cofinite) and not self.elems

    def equal(self, other):
        return self.cofinite == other.cofinite and self.elems == other.elems

    def intersect(self, other):
        if not self.cofinite and not other.cofinite:
            return SSet.finite(self.elems & other.elems)
        if self.cofinite and other.cofinite:
            return SSet.cofinite_excl(self.elems | other.elems)
        f, c = (self, other) if not self.cofinite else (other, self)
        return SSet.finite({x for x in f.elems if x not in c.elems})

    def union(self, other):
        if not self.cofinite and not other.cofinite:
            return SSet.finite(self.elems | other.elems)
        if self.cofinite and other.cofinite:
            return SSet.cofinite_excl(self.elems & other.elems)
        c, f = (self, other) if self.cofinite else (other, self)
        return SSet.cofinite_excl(c.elems - f.elems)

    def difference_example(self, other):
        """找一个属于 self 但不属于 other 的具体有理数；没有则返回 None。"""
        if not self.cofinite:
            for x in sorted(self.elems, key=lambda f: (f.denominator, f)):
                if not other.contains(x):
                    return x
            return None
        if other.cofinite:
            # self = R\A, other = R\B，取 B 中不在 A 的点
            for x in sorted(other.elems, key=lambda f: (f.denominator, f)):
                if x not in self.elems:
                    return x
            return None
        # self 余有限、other 有限：任取一个不在两边排除集里的整数
        excl = self.elems | other.elems
        k = 0
        while True:
            for cand in ((Fraction(k),) if k == 0 else (Fraction(k), Fraction(-k))):
                if cand not in excl:
                    return cand
            k += 1


# ---------------------------------------------------------------- 定义域与解集计算

def comparison_domain(q_orig, conds):
    """比较用定义域 = 原题定义域（Q_orig(x)≠0）∩ 本支沿途条件。

    conds: [("eq", a), ("neq", b), ...]（eq: x=a；neq: x≠a）
    """
    excl = set(roots(q_orig))
    eq_vals = {v for t, v in conds if t == "eq"}
    neq_vals = {v for t, v in conds if t == "neq"}
    if len(eq_vals) >= 2:
        return SSet.finite()
    if eq_vals:
        a = next(iter(eq_vals))
        if a in excl or a in neq_vals:
            return SSet.finite()
        return SSet.finite({a})
    return SSet.cofinite_excl(excl | neq_vals)


def equation_solutions(p, q, domain):
    """方程 P/Q=0 在给定定义域内的解集：P(x)=0 且 Q(x)≠0 且 x∈domain。"""
    if is_zero(p):
        raw = SSet.cofinite_excl(roots(q))          # 恒等式：定义域内处处成立
    elif is_const(p):
        raw = SSet.finite()                          # 常数非零：无解
    else:
        raw = SSet.finite(roots(p) - roots(q))
    return raw.intersect(domain)


# ---------------------------------------------------------------- 判定

def check_step(q_orig, conds, old_p, old_q, new_p, new_q):
    """核对一步改写：比较前后两方程在「原题定义域 ∩ 本支条件」下的解集。

    返回 (ok, message)。增根/漏根均给出具体反例；恒等式会被指出。
    """
    domain = comparison_domain(q_orig, conds)
    s_old = equation_solutions(old_p, old_q, domain)
    s_new = equation_solutions(new_p, new_q, domain)
    notes = []
    if is_zero(new_p):
        notes.append("新方程是恒等式（在其定义域内处处成立）")
    extra = s_new.difference_example(s_old)
    miss = s_old.difference_example(s_new)
    ok = extra is None and miss is None
    if ok:
        notes.append("解集相同，变形正确")
    else:
        if extra is not None:
            notes.append(
                f"增根反例：x = {fmt_frac(extra)} 满足新方程，但不满足上一步方程"
                f"（均在原题定义域与本支条件下考察）"
            )
        if miss is not None:
            notes.append(
                f"漏根反例：x = {fmt_frac(miss)} 满足上一步方程，但不满足新方程"
                f"（均在原题定义域与本支条件下考察）"
            )
    return ok, "；".join(notes)


def check_leaf_answer(q_orig, conds, p, q, ans_type, values):
    """核对末支解集答案。

    ans_type: "empty"（无解）/ "finite"（列举个解）/
              "identity"（解集=定义域，恒等）/ "cofinite"（定义域内除去若干点）
    四种写法统一视为一个集合与真实解集比较，错误时给出具体反例。
    返回 (ok, message)。
    """
    domain = comparison_domain(q_orig, conds)
    truth = equation_solutions(p, q, domain)
    values = frozenset(values)
    if ans_type == "empty":
        claimed = SSet.finite()
    elif ans_type == "finite":
        claimed = SSet.finite(values)
    elif ans_type == "identity":
        claimed = domain
    elif ans_type == "cofinite":
        if not domain.cofinite:
            return False, "本支定义域是有限集，答案不应写成「除去若干点」的形式"
        claimed = SSet.cofinite_excl(domain.elems | values)
    else:
        raise ParseError("未知的答案类型")
    if claimed.equal(truth):
        return True, "答案正确"
    extra = claimed.difference_example(truth)
    miss = truth.difference_example(claimed)
    notes = []
    if extra is not None:
        notes.append(f"答案中多了 x = {fmt_frac(extra)}（反例：它不是本支方程的解）")
    if miss is not None:
        notes.append(f"答案漏了 x = {fmt_frac(miss)}（反例：它是本支方程的解）")
    return False, "；".join(notes)


# ---------------------------------------------------------------- 格式化

def fmt_frac(fr):
    fr = Fraction(fr)
    if fr.denominator == 1:
        return str(fr.numerator)
    return f"{fr.numerator}/{fr.denominator}"


def fmt_linear(a, b):
    if a == 0:
        return str(b)
    if a == 1:
        s = "x"
    elif a == -1:
        s = "-x"
    else:
        s = f"{a}x"
    if b == 0:
        return s
    return f"{s}+{b}" if b > 0 else f"{s}-{abs(b)}"


def fmt_poly(poly):
    c, fs = poly
    if not fs:
        return str(c)
    body = "".join(f"({fmt_linear(a, b)})" for a, b in fs)
    if c == 1:
        return body
    if c == -1:
        return "-" + body
    return f"{c}{body}"


def fmt_equation_html(p, q):
    return (
        '<span class="frac"><span class="fn">' + fmt_poly(p) +
        '</span><span class="fd">' + fmt_poly(q) + "</span></span> = 0"
    )


def describe_sset(s, domain=None):
    """用中文描述解集。"""
    if s.cofinite:
        if domain is not None and domain.cofinite and s.elems == domain.elems:
            return "定义域内所有 x（恒等式）"
        if not s.elems:
            return "全体实数"
        excl = "、".join(fmt_frac(x) for x in sorted(s.elems))
        return f"除 x = {excl} 外的所有实数"
    if not s.elems:
        return "∅（无解）"
    vals = "、".join(fmt_frac(x) for x in sorted(s.elems))
    return "{ " + vals + " }"


def describe_domain(d):
    if d.cofinite:
        if not d.elems:
            return "全体实数"
        return "x ≠ " + "、".join(fmt_frac(x) for x in sorted(d.elems))
    if not d.elems:
        return "空集（本支没有满足条件的定义域）"
    return "x = " + "、".join(fmt_frac(x) for x in sorted(d.elems))
