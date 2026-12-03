#!/usr/bin/env python3
"""cc-design 呈现层静态检查（15 条机械判据，三态 PASS / FAIL / SKIP）。

文本   P1 角色≥2类   P2 <p>≤200字   P12 单句≤60字   P13 连续<p>兄弟≤3段
图形   P3 图注齐全且图号连续   P4 正文引用「图 N」   P5 plot 轴含「量/单位」
       P9 图内文字 ≥12px   P14 <svg> 有 role=img 与可读名称
       P15 data-figure 取值在六类内（不带该属性者不判，动画 figure 属例外）
公式   P10 三件齐（量纲 / 适用条件 / 编号），按公式块整体范围判定
术语   P11 <dfn data-term> 与术语表 双向无差集
动画   P6 有说明槽与重置
结构   P7 data-primary ≤1     P8 含 prefers-reduced-motion

**空集记 SKIP，不记 PASS**：页面上没有该对象时，本脚本没有判过它，
不能把「无事可判」报成合格。SKIP 是待人工确认，不是通过。

语义项（角色标得对不对、图注是否真的给出结论、图示类型选得对不对）
不在此列——脚本不假装判过。

--carrier 载体模式（中性参数）
--------------------------------------------------------
仅供「教学载体」这类**多阶段单页、逐字搬移讲解正文**的产物使用。
它**不引入任何教学规则**，只做三件形态适配：
  M1 文本角色改认 `data-role`（载体契约的属性名），同时兼容 `data-text`；
  M2 `P7 data-primary` 在载体形态下**不适用**，记 SKIP（载体无「主模块」概念）；
  M3 输出首行加 `mode=carrier`，SKIP 文案缀「载体模式」，便于调用方汇报时区分
     「判不出」与「真缺」。
判据阈值（60 / 200 / 3 / 12px）在两个模式下**完全相同**，不因载体模式放宽。

用法: python3 check_presentation.py <page.html>
      python3 check_presentation.py --carrier <carrier.html>
      python3 check_presentation.py --selftest
"""
import re
import sys
from html.parser import HTMLParser

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "param", "source", "track", "wbr"}
ROLES = {"definition", "proposition", "derivation", "note"}
FIG_TYPES = {"flow", "structure", "plot", "graph", "matrix", "schematic"}
MIN_FIG_FONT = 12.0
MAX_SENTENCE = 60
MAX_PARA = 200
MAX_PARA_RUN = 3


class Node:
    def __init__(self, tag, attrs, parent=None):
        self.tag, self.attrs, self.children, self.text, self.parent = tag, attrs, [], "", parent

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def find(self, pred):
        return [n for n in self.walk() if pred(n)]


class Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {})
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        n = Node(tag, dict(attrs), self.cur)
        self.cur.children.append(n)
        if tag not in VOID:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        self.cur.children.append(Node(tag, dict(attrs), self.cur))

    def handle_endtag(self, tag):
        n = self.cur
        while n is not self.root and n.tag != tag:
            n = n.parent or self.root
        if n is not self.root:
            self.cur = n.parent or self.root

    def handle_data(self, data):
        self.cur.text += data


def text_of(n):
    return "".join([n.text] + [text_of(c) for c in n.children])


def has(node, attr):
    return any(attr in n.attrs for n in node.walk())


def attr_val(node, name):
    """取公式块范围内（自身或后代）第一个非空属性值。三件同按「块内」口径判定。"""
    for n in node.walk():
        if name in n.attrs:
            v = squash(n.attrs[name])
            if v:
                return v
    return ""


def squash(s):
    return re.sub(r"\s+", "", s or "")


def _ancestors(n):
    out, p = [], n.parent
    while p is not None:
        out.append(p)
        p = p.parent
    return out


def in_svg(n):
    return any(a.tag == "svg" for a in _ancestors(n))


def font_size_of(n):
    """取元素显式字号：font-size 属性 > style 内 font-size。取不到返回 None。"""
    v = n.attrs.get("font-size")
    if v is None:
        m = re.search(r"font-size\s*:\s*([\d.]+)", n.attrs.get("style") or "")
        v = m.group(1) if m else None
    if v is None:
        return None
    m = re.search(r"[\d.]+", v)
    return float(m.group(0)) if m else None


def check(html, carrier=False):
    b = Builder()
    b.feed(html)
    nodes = list(b.root.walk())
    res = []

    def add(code, state, msg):
        if carrier and state == "SKIP":
            msg = msg + "（载体模式）"
        res.append((code, state, msg))

    def judge(code, empty, bad, ok_msg, bad_msg, empty_msg):
        if empty:
            add(code, "SKIP", empty_msg)
        elif bad:
            add(code, "FAIL", bad_msg)
        else:
            add(code, "PASS", ok_msg)

    # ── 文本 ─────────────────────────────────────────────
    role_attrs = ("data-role", "data-text") if carrier else ("data-text",)
    roles = set()
    for n in nodes:
        for a in role_attrs:
            v = (n.attrs.get(a) or "").strip().lower()
            if v in ROLES:
                roles.add(v)
    add("P1", "PASS" if len(roles) >= 2 else "FAIL", f"文本角色 {sorted(roles)}（需 ≥2 类）")

    paras = [n for n in nodes if n.tag == "p" and "explain" not in (n.attrs.get("class") or "")]
    longs = [len(squash(text_of(n))) for n in paras if len(squash(text_of(n))) > MAX_PARA]
    add("P2", "PASS" if not longs else "FAIL",
        f"超长段落 {longs}（>{MAX_PARA} 字）" if longs else f"所有 <p> ≤{MAX_PARA} 字")

    sents = []
    for n in nodes:
        if n.tag not in ("p", "li", "td", "figcaption") or in_svg(n):
            continue
        for part in re.split(r"[。；！？]", squash(text_of(n))):
            if part:
                sents.append(part)
    over = [s for s in sents if len(s) > MAX_SENTENCE]
    if not sents:
        add("P12", "SKIP", "未找到可判句（p/li/td/figcaption）")
    elif over:
        add("P12", "FAIL", f"{len(over)} 句 >{MAX_SENTENCE} 字，最长 {max(len(s) for s in over)} 字：{over[0][:34]}…")
    else:
        add("P12", "PASS", f"{len(sents)} 句全部 ≤{MAX_SENTENCE} 字")

    worst, worst_at = 0, ""
    for n in nodes:
        run = 0
        for c in n.children:
            if c.tag == "p":
                run += 1
                if run > worst:
                    worst, worst_at = run, squash(text_of(c))[:18]
            else:
                run = 0
    if not paras:
        add("P13", "SKIP", "无 <p>，不判连续段落")
    elif worst > MAX_PARA_RUN:
        add("P13", "FAIL", f"连续 <p> {worst} 段（>{MAX_PARA_RUN}），末段「{worst_at}…」")
    else:
        add("P13", "PASS", f"连续 <p> 最多 {worst} 段（≤{MAX_PARA_RUN}）")

    # ── 图形 ─────────────────────────────────────────────
    figs = [n for n in nodes if n.tag == "figure"]
    if not figs:
        add("P3", "SKIP", "页面无 <figure>，图注/图号未判")
    else:
        nocap = [i for i, f in enumerate(figs) if not f.find(lambda x: x.tag == "figcaption")]
        nums = []
        for f in figs:
            cap = f.find(lambda x: x.tag == "figcaption")
            m = re.search(r"图\s*(\d+)", text_of(cap[0])) if cap else None
            if m:
                nums.append(int(m.group(1)))
        seq = nums == list(range(1, len(nums) + 1)) and len(nums) == len(figs)
        add("P3", "PASS" if (not nocap and seq) else "FAIL",
            f"figure {len(figs)} 个，图号 {nums}，缺图注 {len(nocap)} 个")

    if not figs:
        add("P4", "SKIP", "页面无 <figure>，正文引图未判")
    else:
        body = "".join(text_of(n) for n in nodes if n.tag in ("p", "li") and not in_svg(n))
        cited = bool(re.search(r"图\s*\d+", body))
        add("P4", "PASS" if cited else "FAIL",
            "正文出现「图 N」引用" if cited else "正文未引用任何图号")

    typed = [(i + 1, (n.attrs.get("data-figure") or "").strip())
             for i, n in enumerate(figs) if "data-figure" in n.attrs]
    bad_type = [(i, v) for i, v in typed if v not in FIG_TYPES]
    judge("P15", not typed, bad_type,
          f"{len(typed)} 个 data-figure 取值均在六类内",
          f"data-figure 取值不在六类内 {bad_type}",
          "页面无 data-figure，图示类型取值未判")

    plots = [n for n in nodes if n.attrs.get("data-figure") == "plot"]
    bad_axis, no_axis = [], []
    for i, n in enumerate(plots):
        dx = squash(n.attrs.get("data-x") or "")
        dy = squash(n.attrs.get("data-y") or "")
        if dx or dy:
            # 显式声明优先：声明了却缺「量 / 单位」→ 直接不合格（不走回落，否则声明形同虚设）
            if "/" not in dx or "/" not in dy:
                bad_axis.append((dx, dy))
            continue
        # v2.0.4 修隐藏契约：原实现**只认** `data-x/data-y` 属性，而 `figure-selection §3`
        #   只要求"轴标签写量 + 单位"（写在图内 `<text>` 里），全文从未要求挂 `data-*`
        #   → 按规范写出来的合规 plot 会被判 FAIL（假判负，非真缺陷）。
        #   现回落读图内轴标签：找到 ≥2 个含 "/" 的 `<text>` 即视为轴标签在位。
        labels = [squash(text_of(t)) for t in n.walk() if t.tag == "text"]
        axis = [s for s in labels if "/" in s]
        if len(axis) < 2:
            no_axis.append((i + 1, labels[:3]))
    judge("P5", not plots, (bad_axis or no_axis),
          f"{len(plots)} 个 plot 轴标签均含「量 / 单位」",
          (f"plot 轴标签缺单位（显式声明）{bad_axis}" if bad_axis else
           f"plot 图内未找到两个含「量 / 单位」的轴标签：{no_axis}"),
          "页面无 data-figure=plot，轴标签未判")

    texts = [t for s in nodes if s.tag == "svg" for t in s.walk() if t.tag == "text"]
    small, undeclared = [], 0
    for t in texts:
        fs = font_size_of(t)
        if fs is None:
            undeclared += 1
        elif fs < MIN_FIG_FONT:
            small.append((squash(text_of(t))[:12] or "(空)", fs))
    note = f"，另有 {undeclared} 个 text 未显式声明字号（未判）" if undeclared else ""
    judge("P9", not texts, small,
          f"{len(texts)} 个图内文字均 ≥{MIN_FIG_FONT:g}px{note}",
          f"图内文字小于 {MIN_FIG_FONT:g}px {len(small)} 处：{small[:4]}{note}",
          "页面无 <svg><text>，图内字号未判")

    svgs = [n for n in nodes if n.tag == "svg"]
    noa11y = []
    for i, s in enumerate(svgs):
        label = squash(s.attrs.get("aria-label") or "")
        titled = any(squash(text_of(t)) for t in s.children if t.tag == "title")
        if s.attrs.get("role") != "img" or not (label or titled):
            noa11y.append(i + 1)
    judge("P14", not svgs, noa11y,
          f"{len(svgs)} 个 <svg> 均有 role=img 与可读名称",
          f"<svg> 缺 role=img 或可读名称：第 {noa11y} 个",
          "页面无 <svg>，无障碍标记未判")

    # ── 公式 ─────────────────────────────────────────────
    eqs = [n for n in nodes if "data-formula" in n.attrs]
    bad_eq = []
    for e in eqs:
        dim = attr_val(e, "data-dimension")
        cond = attr_val(e, "data-condition")
        numbered = bool(re.search(r"式\s*[\(（]?\s*\d+", squash(text_of(e)))) or has(e, "eq-no")
        missing = [k for k, v in (("量纲", dim), ("条件", cond), ("编号", numbered)) if not v]
        if missing:
            bad_eq.append(missing)
    judge("P10", not eqs, bad_eq,
          f"{len(eqs)} 个公式块三件齐（量纲 / 条件 / 编号）",
          f"公式三件缺失 {len(bad_eq)} 处：{bad_eq[:4]}",
          "页面无 data-formula，公式三件未判")

    # ── 术语 ─────────────────────────────────────────────
    dfns = {squash(n.attrs.get("data-term")) for n in nodes
            if n.tag == "dfn" and n.attrs.get("data-term")}
    if not dfns:
        add("P11", "SKIP", "页面无 <dfn data-term>，术语链路未判")
    else:
        tables = [n for n in nodes if n.tag == "table"]
        glossary = [t for t in tables if "data-glossary" in t.attrs]
        if not glossary:
            glossary = [t for t in tables if dfns & {
                squash(text_of(c)) for tr in t.walk() if tr.tag == "tr"
                for c in tr.children if c.tag in ("td", "th")}]
        if not glossary:
            add("P11", "FAIL", f"{len(dfns)} 个 dfn 但页面未收录术语表（可加 data-glossary）")
        else:
            terms = set()
            for t in glossary:
                for tr in t.walk():
                    if tr.tag != "tr" or any(a.tag == "thead" for a in _ancestors(tr)):
                        continue
                    cells = [c for c in tr.children if c.tag == "td"]
                    if cells:
                        terms.add(squash(text_of(cells[0])))
            only_dfn, only_tab = sorted(dfns - terms), sorted(terms - dfns)
            if only_dfn or only_tab:
                add("P11", "FAIL", f"术语双向差集：仅 dfn {only_dfn}，仅术语表 {only_tab}")
            else:
                add("P11", "PASS", f"{len(dfns)} 个术语 dfn ↔ 术语表 双向无差集")

    # ── 动画 / 结构 ──────────────────────────────────────
    anims = [n for n in nodes if "data-anim" in n.attrs]
    noexp = [a.attrs.get("data-anim") for a in anims if not has(a, "data-anim-explain")]
    noreset = [a.attrs.get("data-anim") for a in anims if not has(a, "data-reset")]
    judge("P6", not anims, (noexp or noreset),
          f"{len(anims)} 个动画模块均有说明槽与重置",
          f"缺说明槽 {noexp}，缺重置 {noreset}",
          "页面无 data-anim，动画控制未判")

    prim = [n for n in nodes if "data-primary" in n.attrs]
    if carrier:
        # N/A 与 SKIP 的区别：SKIP = 本页恰好没这个对象（换一页可能有）；
        # N/A = 该类产物**没有这个概念**（载体不存在「主模块」）。二者都不可报成 PASS。
        add("P7", "N/A", "载体形态无「主模块」概念，data-primary 不适用")
    else:
        add("P7", "PASS" if len(prim) <= 1 else "FAIL", f"data-primary 数量 {len(prim)}（应 ≤1）")

    rm = "prefers-reduced-motion" in html
    add("P8", "PASS" if rm else "FAIL", "含 prefers-reduced-motion" if rm else "缺 prefers-reduced-motion")
    return res


def _sub1(old, new):
    def f(s):
        if old not in s:
            raise AssertionError(f"变异锚点不存在：{old[:40]}")
        return s.replace(old, new, 1)
    return f


MUTANTS = [
    ("P1", lambda s: re.sub(r'\s*data-text="[^"]*"', "", s)),
    ("P2", _sub1("<p>更新式来自一阶近似，分三步。</p>",
                 "<p>" + "这一段被替换成超长段落用于验证长度判据是否真的生效，反复陈述同一件事。" * 12 + "</p>")),
    ("P3", lambda s: re.sub(r"<figcaption>图 1[\s\S]*?</figcaption>", "", s)),
    ("P4", lambda s: _sub1("图 2 给出三种取值下的损失曲线", "下图给出三种取值下的损失曲线")(
        _sub1("完整的迭代流程如图 1 所示", "完整的迭代流程如下图所示")(s))),
    ("P5", _sub1('data-x="轮次 / 轮"', 'data-x="轮次"')),
    ("P6", _sub1('<p class="explain" data-anim-explain aria-live="polite"></p>', "")),
    ("P7", _sub1('<figure data-figure="plot"', '<figure data-primary data-figure="plot"')),
    ("P8", _sub1("@media (prefers-reduced-motion: reduce)", "@media (min-width: 1px)")),
    ("P9", _sub1('<text x="320" y="114" font-size="12"', '<text x="320" y="114" font-size="11"')),
    ("P10", lambda s: re.sub(r'\s*data-dimension="[^"]*"', "", s, count=1)),
    ("P11", _sub1("<tr><td>步长</td>", "<tr><td>步幅</td>")),
    ("P12", _sub1("<p>更新式来自一阶近似，分三步。</p>",
                  "<p>" + "这句被替换为一个刻意超过六十字上限而不触发段落上限的长句" * 3 + "。</p>")),
    ("P13", _sub1("<p data-text=\"note\">",
                  "<p>甲段。</p><p>乙段。</p><p>丙段。</p><p data-text=\"note\">")),
    ("P14", _sub1('<svg viewBox="0 0 480 150" role="img"', '<svg viewBox="0 0 480 150"')),
    ("P15", _sub1('data-figure="flow"', 'data-figure="示意图"')),
]

MINIMAL = ("<html><body><p data-text=\"definition\">甲。</p><p data-text=\"note\">乙。</p>"
           "<style>@media (prefers-reduced-motion: reduce){}</style></body></html>")
EMPTY_SKIP = ["P3", "P4", "P5", "P6", "P9", "P10", "P11", "P14", "P15"]

# 载体模式夹具：只用 data-role（不带 data-text），用于验证 M1 形态适配真的生效
CARRIER_MIN = ("<html><body><section class=\"stage\">"
               "<p data-role=\"definition\">甲。</p><p data-role=\"note\">乙。</p>"
               "</section><style>@media (prefers-reduced-motion: reduce){}</style></body></html>")
# 载体模式阈值夹具：单句 81 字（>60 且 <200），只应触发 P12
CARRIER_LONG = ("<html><body><p data-role=\"definition\">"
                + "这句被刻意写成一个远超过六十字上限从而必须被检出的长句" * 3 + "。</p>"
                "<p data-role=\"note\">乙。</p>"
                "<style>@media (prefers-reduced-motion: reduce){}</style></body></html>")


def selftest():
    import pathlib
    base = (pathlib.Path(__file__).parent / "fixtures" / "presentation-sample.html").read_text(encoding="utf-8")
    rc = 0

    bad = [f"{c}:{s}" for c, s, _ in check(base) if s == "FAIL"]
    if bad:
        print(f"✗ 合规基线不应 FAIL：{bad}")
        rc = 1
    else:
        skips = [c for c, s, _ in check(base) if s == "SKIP"]
        print(f"✓ 合规基线 0 FAIL（SKIP: {skips or '无'}）")

    print("\n-- 空集语义：无图/无公式/无术语页应记 SKIP 而非 PASS --")
    got = {c: (s, m) for c, s, m in check(MINIMAL)}
    wrong = [(c, got.get(c, ("?", ""))[0]) for c in EMPTY_SKIP if got.get(c, ("?",))[0] != "SKIP"]
    if wrong:
        print(f"✗ 空集未记 SKIP：{wrong}")
        rc = 1
    else:
        print(f"✓ {len(EMPTY_SKIP)} 条空集判据均记 SKIP")

    print("\n-- 变异：每条判据都须能由 PASS/SKIP 翻成 FAIL --")
    ok = 0
    for code, mut in MUTANTS:
        try:
            mutated = mut(base)
        except AssertionError as e:
            print(f"✗ {code} 变异构造失败：{e}")
            continue
        if mutated == base:
            print(f"✗ {code} 变异空转（文本未改变）")
            continue
        got = {c: s for c, s, _ in check(mutated)}
        if got.get(code) == "FAIL":
            ok += 1
            print(f"✓ 变异检出 {code}")
        else:
            print(f"✗ 变异漏检 {code}（该判据仍为 {got.get(code)}）")
    print(f"\n{ok}/{len(MUTANTS)} 变异检出")
    rc = 0 if (ok == len(MUTANTS) and rc == 0) else 1

    print("\n-- 载体模式：只做形态适配，不放宽阈值 --")
    gc = {c: (s, m) for c, s, m in check(CARRIER_MIN, carrier=True)}
    gd = {c: (s, m) for c, s, m in check(CARRIER_MIN)}
    cases = [
        ("M1 认 data-role", gc.get("P1", ("", ""))[0] == "PASS"),
        ("M1 默认模式不认 data-role（证明适配真生效）", gd.get("P1", ("", ""))[0] == "FAIL"),
        ("M2 载体形态 P7 记 N/A（非 SKIP：该类产物无此概念）", gc.get("P7", ("", ""))[0] == "N/A"),
        ("M3 SKIP 文案带载体标记", "载体模式" in gc.get("P3", ("", ""))[1]),
        ("阈值不放宽：81 字句仍判 P12 FAIL",
         "P12" in {c for c, s, _ in check(CARRIER_LONG, carrier=True) if s == "FAIL"}),
    ]
    for name, good in cases:
        print(("✓ " if good else "✗ ") + name)
        if not good:
            rc = 1

    print("\n-- v2.0.4：plot 轴标签回落（data-x/y 非必需，图内 <text> 亦可）--")
    no_attr = base.replace(
        '<figure data-figure="plot" data-x="轮次 / 轮" data-y="损失 / 无量纲">',
        '<figure data-figure="plot">')
    no_attr_nolabel = (no_attr
                       .replace('>损失 / 无量纲<', '>损失<')
                       .replace('>轮次 / 轮<', '>轮次<'))
    g1 = {c: s for c, s, _ in check(no_attr)}
    g2 = {c: s for c, s, _ in check(no_attr_nolabel)}
    cases2 = [
        ("未声明 data-x/y 但图内有「量 / 单位」轴标签 → PASS（旧版会误判 FAIL）",
         g1.get("P5") == "PASS"),
        ("未声明 data-x/y 且图内也无单位轴标签 → FAIL（回落不等于放行）",
         g2.get("P5") == "FAIL"),
        ("显式声明缺单位仍 FAIL（声明优先，不走回落）",
         {c: s for c, s, _ in check(MUTANTS[4][1](base))}.get("P5") == "FAIL"),
    ]
    for name, good in cases2:
        print(("✓ " if good else "✗ ") + name)
        if not good:
            rc = 1
    return rc


def main(argv):
    flags = [a for a in argv[1:] if a.startswith("--")]
    args = [a for a in argv[1:] if not a.startswith("--")]
    if "--selftest" in flags:
        return selftest()
    carrier = "--carrier" in flags
    if len(args) != 1 or set(flags) - {"--carrier"}:
        print(__doc__)
        return 2
    res = check(open(args[0], encoding="utf-8").read(), carrier=carrier)
    if carrier:
        print("mode=carrier")
    for code, st, msg in res:
        print(f"{st:4} {code}  {msg}")
    tally = {s: sum(1 for _, x, _ in res if x == s) for s in ("PASS", "FAIL", "SKIP", "N/A")}
    print(f"\n{tally['PASS']} PASS / {tally['FAIL']} FAIL / {tally['SKIP']} SKIP"
          + (f" / {tally['N/A']} N/A" if tally["N/A"] else ""))
    return 0 if tally["FAIL"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
