#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""spec-lint.py — 备课包「教学目标」写作契约的**机械核验器**（教师端 · v1.5.42 · F7）

单一事实源
--------------------------------------------------------
契约条文 = `teaching-core/references/course-schema.md`「「教学目标」写作契约」。
本脚本是该契约在条文之外的**唯一程序化实现**——v1.5.42 之前该契约只有条文
（prepare 第 4 组「学习目标一致性检查」第 1 条），**不可审计、存量无巡检**（F7）。

判据（照抄契约，勿在此处另立口径）
--------------------------------------------------------
  R1 可观察性：教学目标每条（**判定单位 = 分句**）必须含**可观察行为动词**；
     分句**含状态词且不含任何行为动词** = 纯状态词 = 不合格（error）。
  R1b（v1.5.66 · 收紧）：分句**含状态词且有行为动词**时，须满足「行为动词 ≥2 个」且
     「状态词不居于分句开头」——否则 **warn/提示**（状态词承担了主要动作，动作不够具体、难以测量）。
     例：「理解X，能声明Y」→ R1b 提示（旧口径合格）；「能正确声明X并完成赋值；能判断…成因」→ 通过。
  R2 类型一致性：知识点表「类型」列（记忆/步骤/概念/设计）须与该行动词推断一致；
     留空 = 不合格；动词判不出 → **沉默/提示**（判不出不判负，契约「回退概念」）。

判定单位（F7 立规 · 消歧）
--------------------------------------------------------
  「条」= 以 `；` `;` `。` 切分的**分句**；**逗号 `，,`、顿号 `、` 视为同级连接、不切分**
  —— 「理解X，能声明Y」是一个分句（含行为动词）→ 合格；
       「理解X；掌握Y；理解Z」是三个分句 → 逐句判定，Z 为纯状态词即不合格。
  修复前契约以「条」为判定单位而教学目标惯用分号串联多分句 → **判定单位本身有歧义**。

静默规则（不得制造假阳性）
--------------------------------------------------------
  · 引号内内容（"" “” 「」 『』 ''）**不参与动词扫描**——引文里的动词是**内容**
    而非学生的动作（实例：`理解"…如何判断与分支"这一层衔接关系` 的「判断」在引号内）。
  · 母版占位（`<…>` / `[…]` / `…` / 留空）的行与分句**跳过**，不判定。
  · 既不出现状态词、也不出现行为动词的分句 → **沉默**（契约只把「纯状态词」判为不合格）。

出口与门禁（与内核「出口三分」及「存量豁免」原则对齐）
--------------------------------------------------------
  阻止（BLOCK）条件 —— **只有在「本次修订涉及本 lint 所辖内容」时**才阻止发布/备课：
    · 该 spec 的「学习范围与目标」段与**已发布备课包**内同名 spec 的对应段**逐字不一致**
      （= 本次确实改过它），或
    · 该主题**从未发布过**（新单元）。
  上报（REPORT）条件 —— 段与已发布版本**逐字一致**（本次未改它）→ 存量豁免：
    仍然报告，但**不阻止**（与「命名存量豁免 / 粒度不追溯」同族的「存量不清算」原则）。

  这样既让契约**可审计**（含存量巡检），又不会让一条新规则**追溯性地卡死**已发布、
  未修订的历史资产。

用法
--------------------------------------------------------
  python3 spec-lint.py --course-dir course/<course_id>          # 全量巡检（默认）
  python3 spec-lint.py --course-dir <dir> --topic <备课主题>     # 单主题（发布门禁用）
  python3 spec-lint.py --file specs/<主题>.md                   # 单文件（无发布上下文 → 严格）
  python3 spec-lint.py --course-dir <dir> --json                # 机器可读
  python3 spec-lint.py --course-dir <dir> --strict              # 存量豁免失效（巡检用）

退出码：0 = 无阻止项（通过 / 仅上报）；1 = 存在阻止项；2 = 用法/环境错误
        （**含「--topic 指向不存在的备课主题」**——门禁类工具不得静默放行）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import zipfile

LINTER_ID = "spec-lint/1.0"
CONTRACT_SRC = ("teaching-core/references/course-schema.md"
                "「「教学目标」写作契约」")

# ── 状态词黑名单（契约「判据」逐字列举，勿增删——增删须同改 course-schema）
STATE_WORDS = ["理解", "了解", "知道", "懂得", "掌握", "熟悉", "体会"]

# ── 类型推断表（契约「缺省推断」逐字照抄；顺序 = 「最需理解」优先级 设计 > 概念 > 步骤 > 记忆）
TYPE_RULES = [
    ("设计", ["设计", "论证", "评价", "规划", "迁移"]),
    ("概念", ["阐述", "说明", "描述", "区分", "概括", "举例", "解释", "辨析"]),
    ("步骤", ["推导", "计算", "实现", "编写", "调试", "运行", "运用", "声明"]),
    ("记忆", ["列举", "说出", "复述", "识别", "记住"]),
]

# ── R1 白名单 = 契约「动词库（按目标范畴）」的**并集**（作用域大于类型推断表，勿合并）
#    「按…步骤完成」是模式而非词（契约「规则方法」）；解决/指出/判断/修正/改写/举出 只在
#    「动词库」出现、不在「缺省推断」表内 → **只参与 R1 可观察性判定，不参与 R2 类型推断**。
OBSERVABLE_EXTRA = ["解决", "指出", "判断", "修正", "改写", "举出"]
OBSERVABLE_PATTERNS = [re.compile(r"按.{0,8}步骤")]
OBSERVABLE = sorted({v for _, vs in TYPE_RULES for v in vs} | set(OBSERVABLE_EXTRA))

# ── 分句切分 / 引号剥离 / 占位识别
CLAUSE_SPLIT_RE = re.compile(r"[；;。]")
QUOTE_RE = re.compile(r'"[^"]*"|“[^”]*”|「[^」]*」|『[^』]*』|\'[^\']*\'')
PLACEHOLDER_RE = re.compile(r"<[^>]*>|\[[^\]]*\]|\.{3,}|…")
# 整段占位（母版未替换的整条目标：以 `[` / `<` 起、以 `]` / `>` 止）——**整条跳过**，
# 否则按分句切开后每片都不再自成占位，可能被判出无意义的结论（母版即此形）。
WHOLE_PLACEHOLDER_RE = re.compile(r"^[\[<][\s\S]*[\]>]$")

# ── 「学习范围与目标」段的节起始/终止判据（**与学生端两脚本逐字一致**，
#    generate_workspace.parse_spec_kps / generate_report.parse_spec_kps；勿单改一处）
SCOPE_HEADING_RE = re.compile(r"^#{2,4}\s+.*学习范围与目标")
TYPE_VALUES = ("记忆", "步骤", "概念", "设计")


def scope_start_gate(spec):
    """→ (判定函数, 是否回落旧判据)。与 learning-buddy 两脚本逐字一致。"""
    if any(SCOPE_HEADING_RE.match(l.strip()) for l in spec.splitlines()):
        return (lambda line: bool(SCOPE_HEADING_RE.match((line or "").strip()))), False
    return (lambda line: "学习范围与目标" in (line or "")), True


def scope_segment(spec):
    """取「学习范围与目标」段（含节内全部行，不含标题行）。用于存量比对与解析。"""
    gate, _ = scope_start_gate(spec)
    out, inside = [], False
    for line in spec.splitlines():
        s = line.strip()
        if inside and (s.startswith("---") or s.startswith("## ")):
            break
        if gate(line):
            inside = True
            continue
        if inside:
            out.append(line)
    return "\n".join(out)


# ══════════════════════════════════════════════════════════════════
# 判定
# ══════════════════════════════════════════════════════════════════
def scan_clauses(text):
    """一条目标 → [(原文分句, 剥离引号后的扫码文本)]；占位分句与空分句剔除。"""
    out = []
    for raw in CLAUSE_SPLIT_RE.split(text or ""):
        raw = raw.strip()
        if not raw or PLACEHOLDER_RE.search(raw):
            continue
        out.append((raw, QUOTE_RE.sub("", raw)))
    return out


def clause_verdict(scanned):
    """→ (状态词命中, 行为动词命中)"""
    states = [w for w in STATE_WORDS if w in scanned]
    verbs = [v for v in OBSERVABLE if v in scanned]
    verbs += ["按…步骤" for p in OBSERVABLE_PATTERNS if p.search(scanned)]
    return states, verbs


def lint_objective(text, where):
    """R1：逐**分句**判定可观察性 → [finding]。整段占位（母版未替换）→ 不判定。"""
    t = (text or "").strip()
    if not t or WHOLE_PLACEHOLDER_RE.match(t):
        return []
    out = []
    for raw, scanned in scan_clauses(text):
        states, verbs = clause_verdict(scanned)
        if states and not verbs:
            out.append({
                "level": "error", "rule": "R1", "where": where,
                "text": raw,
                "reason": f"含状态词「{states[0]}」且无任何可观察行为动词（纯状态词）",
            })
            continue
        if states:
            lead_state = any(scanned.strip().startswith(w) for w in STATE_WORDS)
            if len(verbs) < 2 or lead_state:
                why = ("状态词居于分句开头（承担了主要动作）" if lead_state
                       else f"仅 {len(verbs)} 个可观察行为动词（少于 2 个）")
                out.append({
                    "level": "warn", "rule": "R1b", "where": where,
                    "text": raw,
                    "reason": f"含状态词「{states[0]}」：{why}——动作不够具体、难以测量",
                })
    return out


def infer_type(scanned):
    """契约「缺省推断」：按动词取「最需理解」一档；判不出 → None（**不判负**）。"""
    for ty, vs in TYPE_RULES:
        if any(v in scanned for v in vs):
            return ty
    for p in OBSERVABLE_PATTERNS:          # 「按…步骤」∈ 步骤档
        if p.search(scanned):
            return "步骤"
    return None


def lint_type(declared, objective, where):
    """R2：类型列与教学目标动词一致（留空/矛盾 = 不合格；判不出 = 提示）。"""
    dec = (declared or "").strip()
    if not dec or dec not in TYPE_VALUES:
        if PLACEHOLDER_RE.search(dec) or "/" in dec:
            return []                       # 母版占位（记忆/步骤/概念/设计）→ 跳过
        return [{"level": "error", "rule": "R2", "where": where, "text": dec or "（空）",
                 "reason": "「类型」列留空 → 掌握判定门由学习端自动推断、不可审计（回 Step 1 补标）"}]
    scanned = QUOTE_RE.sub("", objective or "")
    got = infer_type(scanned)
    if got is None:
        return [{"level": "warn", "rule": "R2", "where": where, "text": dec,
                 "reason": f"类型「{dec}」无法由教学目标动词核验（动词不在契约词表内；判不出不判负，仅供复核）"}]
    if got != dec:
        return [{"level": "error", "rule": "R2", "where": where, "text": dec,
                 "reason": f"类型「{dec}」与教学目标动词推断「{got}」矛盾（评价效度错误）"}]
    return []


def parse_spec(spec):
    """→ {"granularity","overall","rows":[{kp, objective, type}]}
    行/列解析口径与学生端 parse_spec_kp_meta 一致（按列名映射、取首个含「知识点」的列）。

    ★ 2026-10-29 口径变更（学习粒度统一为整体学习）：
      · `granularity` 恒为 "整体"、`overall` 恒为 ""——**不再解析**备课包里任何粒度声明
        或单元级目标字段（该字段已废止，目标唯一承载列 = 知识点表「教学目标」）。
      · 两键**保留在返回结构中**仅供既有读取方兼容（--json 输出与 info 字段），
        避免下游 KeyError；**不得**再据此改变任何判定。
      · 存量备课包若仍带旧字段行 → **静默忽略**（不解析、不报错、不再校验其写法）。
    """
    seg = scope_segment(spec)
    gran, overall = "整体", ""
    rows, kp_i, obj_i, ty_i = [], None, None, None
    for line in seg.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if any("知识点" in c for c in cells) and any(c in ("序号", "#", "编号", "No.", "No") for c in cells):
            kp_i = next((j for j, c in enumerate(cells) if "知识点" in c), None)
            obj_i = next((j for j, c in enumerate(cells) if "教学目标" in c), None)
            ty_i = next((j for j, c in enumerate(cells) if c == "类型"), None)
            continue
        if kp_i is not None and cells and cells[0].isdigit() and kp_i < len(cells) and cells[kp_i].strip():
            kp = cells[kp_i].strip()
            rows.append({
                "kp": kp,
                "objective": cells[obj_i].strip() if (obj_i is not None and obj_i < len(cells)) else "",
                "type": cells[ty_i].strip() if (ty_i is not None and ty_i < len(cells)) else "",
            })
    return {"granularity": gran, "overall": overall, "rows": rows}


def lint_spec_text(spec, granularity_override=None):
    """→ findings[]（不含存量/门禁分级）

    校验对象 = **逐个知识点的「教学目标」**（唯一目标源）。单元级目标字段已废止，
    不再作为校验对象；故本函数的覆盖面不受"粒度"影响。"""
    parsed = parse_spec(spec)
    findings = []
    for i, r in enumerate(parsed["rows"], 1):
        where = f"知识点「{r['kp']}」教学目标"
        findings += lint_objective(r["objective"], where)
        findings += lint_type(r["type"], r["objective"], f"知识点「{r['kp']}」类型")
    return parsed, findings


# ══════════════════════════════════════════════════════════════════
# 发布上下文（存量判定）
# ══════════════════════════════════════════════════════════════════
def latest_published_spec(course_dir, topic):
    """→ 该主题**最新已发布备课包**内的 specs/<主题>.md 文本；无 → None。
    选取依据 = (版本元组, 时间戳) 最大；版本元组由文件名 `-v<a.b.c>-<YYYYMMDD-HHMMSS>.zip` 解析。"""
    d = os.path.join(course_dir, "publish", "lesson-package")
    if not os.path.isdir(d):
        return None
    best = None
    for f in os.listdir(d):
        m = re.match(rf"^{re.escape(topic)}-v([0-9][0-9.]*)-([0-9]{{8}}-[0-9]{{6}})\.zip$", f)
        if not m:
            continue
        ver = tuple(int(x) for x in re.findall(r"\d+", m.group(1))[:3])
        key = (ver, m.group(2))
        if best is None or key > best[0]:
            best = (key, os.path.join(d, f))
    if not best:
        return None
    try:
        with zipfile.ZipFile(best[1]) as z:
            try:
                raw = z.read(f"specs/{topic}.md")
            except KeyError:
                return None
    except (OSError, zipfile.BadZipFile):
        return None
    return raw.decode("utf-8", "replace")


def scope_state(course_dir, topic, spec_text):
    """→ (状态, 说明)
    new                未发布过该主题           → 阻断
    existing-identical 段与已发布版本逐字一致   → 存量豁免（上报不阻断）
    revised            段与已发布版本不一致     → 阻断
    no-context         无课程目录（单文件模式） → 按严格处理"""
    if not course_dir:
        return "no-context", "单文件模式：无发布上下文，按严格处理"
    pub = latest_published_spec(course_dir, topic)
    if pub is None:
        return "new", "该主题尚无已发布备课包（新单元）"
    if scope_segment(pub) == scope_segment(spec_text):
        return "existing-identical", "「学习范围与目标」段与已发布版本逐字一致（本次未修订 → 存量豁免）"
    return "revised", "「学习范围与目标」段与已发布版本不一致（本次已修订）"


def spec_files(course_dir, topic=None):
    d = os.path.join(course_dir, "specs")
    if not os.path.isdir(d):
        return []
    names = sorted(f for f in os.listdir(d) if f.endswith(".md"))
    if topic:
        names = [f for f in names if os.path.splitext(f)[0] == topic]
    return [os.path.join(d, f) for f in names]


def lint_all(course_dir=None, file_path=None, topic=None, strict=False):
    items = []
    if file_path:
        pairs = [(os.path.splitext(os.path.basename(file_path))[0], file_path)]
    else:
        pairs = [(os.path.splitext(os.path.basename(p))[0], p) for p in spec_files(course_dir, topic)]
    for t, p in pairs:
        try:
            spec = open(p, encoding="utf-8").read()
        except OSError as e:
            items.append({"topic": t, "path": p, "findings": [],
                          "scope_state": "read-error", "scope_note": str(e),
                          "verdict": "BLOCK"})
            continue
        parsed, findings = lint_spec_text(spec)
        state, note = scope_state(course_dir, t, spec)
        errors = [f for f in findings if f["level"] == "error"]
        if not errors:
            verdict = "PASS"
        elif strict or state in ("new", "revised", "no-context", "read-error"):
            verdict = "BLOCK"
        else:
            verdict = "REPORT"
        items.append({"topic": t, "path": p, "granularity": parsed["granularity"],
                      "findings": findings, "scope_state": state, "scope_note": note,
                      "verdict": verdict})
    blocked = [i for i in items if i["verdict"] == "BLOCK"]
    reported = [i for i in items if i["verdict"] == "REPORT"]
    return {
        "linter": LINTER_ID, "source": CONTRACT_SRC,
        "course_dir": course_dir or "", "strict": bool(strict),
        "items": items,
        "summary": {
            "files": len(items),
            "pass": sum(1 for i in items if i["verdict"] == "PASS"),
            "report": len(reported),
            "block": len(blocked),
            "errors": sum(1 for i in items for f in i["findings"] if f["level"] == "error"),
            "warns": sum(1 for i in items for f in i["findings"] if f["level"] == "warn"),
        },
        "verdict": "BLOCK" if blocked else ("REPORT" if reported else "PASS"),
    }


def render(res):
    out = [f"spec-lint · 教学目标写作契约机械核验（{LINTER_ID}）",
           f"契约单一事实源：{CONTRACT_SRC}"]
    if res["course_dir"]:
        out.append(f"课程目录：{res['course_dir']}" + ("（--strict：存量豁免失效）" if res["strict"] else ""))
    out.append("")
    mark = {"PASS": "✅", "REPORT": "⚠", "BLOCK": "✗"}
    for it in res["items"]:
        out.append(f"{mark[it['verdict']]} {it['path']}"
                   f" ［{it['verdict']}｜{it.get('scope_state', '')}］")
        if it.get("scope_note"):
            out.append(f"    · {it['scope_note']}")
        for f in it["findings"]:
            tag = "不合格" if f["level"] == "error" else "提示"
            out.append(f"    [{tag} {f['rule']}] {f['where']}：{f['reason']}")
            out.append(f"        目标原文分句：{f['text']}")
    s = res["summary"]
    out += ["", f"汇总：备课包 {s['files']} 个（通过 {s['pass']} / 上报 {s['report']} / 阻止 {s['block']}）"
                f"｜不合格条目 {s['errors']} ｜提示 {s['warns']}",
            f"出口：{res['verdict']}"
            + ("（存在不合格条目 → 按 prepare 第 4 组「学习目标一致性检查」回 Step 1 修订）"
               if res["verdict"] == "BLOCK" else
               ("（存量豁免：不阻止，但须向教师上报）" if res["verdict"] == "REPORT" else ""))]
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="备课包教学目标写作契约机械核验（spec-lint）")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--course-dir", help="课程目录 course/<course_id>（全量巡检）")
    g.add_argument("--file", help="单个 specs/<主题>.md（无发布上下文 → 严格）")
    ap.add_argument("--topic", help="只检该备课主题（发布门禁用）")
    ap.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    ap.add_argument("--strict", action="store_true", help="存量豁免失效（一次性存量巡检用）")
    a = ap.parse_args(argv)
    if a.course_dir and not os.path.isdir(a.course_dir):
        print(f"❌ 课程目录不存在：{a.course_dir}", file=sys.stderr)
        return 2
    if a.file and not os.path.isfile(a.file):
        print(f"❌ 文件不存在：{a.file}", file=sys.stderr)
        return 2
    # ★ 防「静默通过」：`--topic` 写错（或该主题尚无 specs 文件）时，文件集为空 → 若无此检查会
    #   直接返回 PASS，发布门禁形同虚设（门禁类工具的静默放行是最危险的失败形态）。
    if a.topic and not a.file and not spec_files(a.course_dir, a.topic):
        print(f"❌ 未找到备课主题「{a.topic}」对应的 specs/{a.topic}.md —— "
              f"主题名须与 `specs/` 下文件名逐字一致（**不得静默通过**）", file=sys.stderr)
        return 2
    res = lint_all(course_dir=a.course_dir, file_path=a.file, topic=a.topic, strict=a.strict)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(render(res))
    return 1 if res["verdict"] == "BLOCK" else 0


if __name__ == "__main__":
    sys.exit(main())
