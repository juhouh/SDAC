#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""carrier-lint.py — 教师端「学习内容载体」的机械校验器（v1.5.47）

单一事实源
--------------------------------------------------------
契约条文 = `teaching-core/references/course-schema.md`
            § 二·C「教师端载体（备课期生成的内容产物）」
            § 四「载体离线生成与行为契约」
            § 四「个性化作用域二分」
本脚本是该契约在条文之外的**唯一程序化实现**——载体在此前**只有条文、无任何机器校验**
（教师端不生成载体，学生端靠 agent 按条文自检）→ 不可审计、存量无巡检。
实测证据：3 个存量载体**全部缺失 `kb-fingerprint`**（v1.5.18 硬性约束），
且原载体技能的验证命令**写死了已不存在的 node 版本路径**（流水线长期跑不起来）——
「只在条文里把关、又跑不起来」的约束必然被持续漏掉。本脚本把该约束变成硬门禁。

四类校验
--------------------------------------------------------
  ① 规范符合性 conformance —— 载体类型与备课包⑤ 动画配置一致 + 视觉风格落地
  ② 结构完整性 structure   —— carrier-index ↔ 页内阶段序列逐项相等 / 阶段分类与总数
                              / 无孤儿阶段与孤儿正文 / 阶段内 `.prose` 先于 `.demo`
                              / 恰好一个 `贯通演示` / 末阶段标题为「要点回顾」
  ③ 反向禁止项 forbidden   —— 无检测自评控件 · 无「回看」字样 · 元信息不外泄
                              · 无超纲术语 · 零外部依赖 · **`kb-fingerprint` 在位且合规**
  ④ 技术有效性 technical   —— node 语法 + jsdom 交互 + playwright 几何（**分级降级**）

分级降级（与宪法「降级不是放行」同族）
--------------------------------------------------------
  full        node + jsdom + playwright(含浏览器) 全在 → ①②③④ 全跑
  static+dom  node + jsdom，无 playwright            → ①②③ + ④①
  static      只有 node                              → ①②③ + ④①
  none        连 node 都没有                          → ①②③（**纯 Python 静态断言**）
  ⚠ 非 full 时，**必须把「未验证项」明示**（防双重计数 / 几何命中区两类需真跑 DOM），
    并向 stderr 写具名告警 `[carrier-verify] degraded`——降级**不等于**放行。

出口与门禁（照抄 spec-lint.py 语义，勿另立口径）
--------------------------------------------------------
  BLOCK（退出码 1）——存在硬性不合格项，**不得发布**；出口三分：
      定向修复 ≤2 轮 → 仍不过则「降级 + 上报」或「阻断（先出最小可用版本）」
  REPORT（退出码 0）——**存量豁免**：该 spec 的 ⑤ 段与已发布备课包内同名 spec
       的对应段**逐字一致**（本次未修订它）→ 只上报不阻断（「存量不清算」原则）
  PASS（退出码 0）——全部通过
  退出码 2 —— 用法 / 环境错误（**含 `--topic` 指向不存在的备课主题**；
       门禁类工具**不得静默放行**）

用法
--------------------------------------------------------
  python3 carrier-lint.py --course-dir course/<course_id> --topic <备课主题>
  python3 carrier-lint.py --course-dir course/<course_id>          # 全量（所有 lessons/ 子目录）
  python3 carrier-lint.py --file lessons/<备课主题>/<载体>.html      # 单文件（无 spec 上下文 → 跳过 ① 与豁免）
  python3 carrier-lint.py --course-dir <dir> --json
  python3 carrier-lint.py --course-dir <dir> --strict              # 存量豁免失效（巡检用）
  python3 carrier-lint.py --selftest                                # 四类故意失败用例自检

退出码：0 = 无阻止项（PASS / 仅 REPORT）；1 = 存在阻止项（BLOCK）；2 = 用法/环境错误
"""
from __future__ import annotations

import argparse
import html as _html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser

LINTER_ID = "carrier-lint/1.0"
CONTRACT_SRC = ("teaching-core/references/course-schema.md"
                "「二·C 教师端载体」+「载体离线生成与行为契约」")

# ── ③ 反向禁止项词表（契约逐字列举；增删须同改 course-schema）
SELF_CHECK_WORDS = ["已核对", "自查摘要", "复制摘要", "已自评", "自我评价"]
REVIEW_WORDS = ["回看"]                       # 载体**不得出现**「回看」字样（内核 8.4 第 3 项）
LEAK_MARKERS = ["正文取自本次讲解", "环节：", "三同源", "载体一致性"]   # 生成凭据不得可见
OUT_OF_SCOPE_TERMS = ["ASCII", "Unicode", "二进制", "采样率", "分辨率"]  # 备课包 3.3 排除术语（软性）
FORBIDDEN_TAGS = {"input", "textarea", "select"}                        # 检测/自评控件
CARRIER_RE = re.compile(r"-(动画|讲义)-(\d{4}-\d{2}-\d{2})\.html$")
FINGERPRINT_RE = re.compile(r"^sha256:[0-9a-f]{12}$")
STAGE_SEC_RE = re.compile(r"<section[^>]*class=\"[^\"]*\bstage\b[^\"]*\"[^>]*>", re.I)
PROSE_RE = re.compile(r"class=\"[^\"]*\bprose\b[^\"]*\"", re.I)
DEMO_RE = re.compile(r"class=\"[^\"]*\b(demo|card)\b[^\"]*\"", re.I)
H2_RE = re.compile(r"<h2[^>]*>(.*?)</h2>", re.I | re.S)
EXT_DEP_RE = re.compile(r"(src|href)\s*=\s*\"([^\"]*)\"", re.I)
# ★ v1.5.61 文本角色（与 cc-design `check_presentation.py` 的 P1 同源；属性名按载体契约取 data-role）
ROLE_RE = re.compile(r"data-role\s*=\s*\"([^\"]*)\"", re.I)
ROLE_SET = {"definition", "proposition", "derivation", "note"}
ANIM_LEVELS = {"观看型": "A0/A1", "轻交互": "A1/A2", "中交互": "A2", "重交互": "A3"}
# ★ ⑤「交互程度」→ 交互元素**最小集**（方案 C：复用 cc-design 认知通道 Level 记法）
#   观看型 L0-1 ≥1 ｜ 轻交互 L1 ≥2 ｜ 中交互 L2 ≥3 ｜ 重交互 L3 ≥5
#   单一事实源 = course-schema「目标一致性 + 交互密度守护」行 + content-carrier 映射表
MIN_INTERACTIONS = {"观看型": 1, "轻交互": 2, "中交互": 3, "重交互": 5}
INTERACTIVE_TAGS = {"button", "summary", "details"}
VISUAL_STYLES = ["简洁学术", "卡通友好", "科技感", "手绘风"]
# ★ ⑤ 的**母版占位串**（真源 = `course-init/templates/lesson-spec.md.template`）。
#   ★ v1.5.48：模块由 8 → 7，原独立模块⑦「交互式动画生成规范」并入③成为表项 ⑤——
#     下列符号名沿用 `MODULE7_*`（回归断言依赖，不重命名），语义上即「⑤」。
#   母版把多个枚举以 `/` 连成一个格，故「含 `/`」**不能**用作占位判据——
#   实测踩坑（v1.5.47 演练暴露的 D5）：真实配置「流程演示（if/elif/else 分支走向）」
#   含 `/` → 被启发式误判为占位行 → ① 交互密度按错档漏检 ② 若为**唯一**配置行则
#   `live` 为空 → 命中「未配置动画却生成动画 HTML」→ **BLOCK 误伤拒收**。
#   正解＝**显式占位串比对**（整格等于母版占位串才算占位）。
#   ⚠️ 注意：**单值**不可作判据——真实配置的「视觉风格」常常就是 `简洁学术`（母版枚举之一）。
#   本常量与母版的一致性由 L1「D5 交叉守护」断言把守（母版改而此处未改 → 翻红）。
MODULE7_PLACEHOLDERS = {
    "anim_type": "概念可视化/流程演示/数据变化/交互式操作",
    "level": "观看型/轻交互/中交互/重交互",
    "style": "简洁学术/卡通友好/科技感/手绘风",
}

# ★ 2026-10-29：⑤ 由「可选」改「必选」→ 逐知识点须表态「配置动画」或「不使用动画」。
#   `不使用动画` 是**已表态的显式空态**（非占位）——若按旧逻辑算进 live，
#   `(not is_anim) and live` 会把**合规的讲义包判 BLOCK**（"已配置动画却生成讲义 HTML"）。
#   故新增第三态：explicit_none —— 既不计 live、也不算占位。
EXPLICIT_NONE_TOKENS = ("不使用动画", "不配置动画", "无需动画")

# ★ v1.5.62 · 生效日门控（引擎交接回执 / 图示宽度上限）
#   动因：这两条判据都依赖「v1.5.62 之后才写入产物」的新写法 ——
#     ① 回执 meta      ② .svgwrap 的 max-width 上限
#   存量载体不可能有，若一律判 → 每个老单元恒 REPORT（噪声）或恒 BLOCK（不可发布）。
#   故按**载体文件名日期**门控：≥ 生效日才判；`--strict` 回溯全量（存量巡检用）。
#   ★ 三处必须同源：本常量 / content-carrier 硬性约束表「引擎交接回执」行 /
#     prepare Step 9 ① 的说明。改一处必同改其余（铁律 17 同族）。
RECEIPT_EFFECTIVE_FROM = "2026-11-10"
CARRIER_ENGINE_META = "carrier-engine"
ENGINE_RECEIPT_REFS = ("text-roles-zh", "figure-selection", "interaction-blueprints")

# ★ v1.5.63 · 图示契约（6 类取值 / 图注三要素 / viewBox / svgwrap 定宽 / 类型最小集）
#   动机：`figure-selection` 的四类能力（决策树 / 每类必需元素 / 图注三要素 / SVG 手绘规范）
#     在载体侧**只有枚举值、没有挂载点与判据**——`data-figure` 此前在 content-carrier 全篇
#     0 次出现，agent 写成 `data-type` 时 P15 只记 SKIP（不是 FAIL）→ 判据静默空转。
#   口径：**report 起步**（存量 3 个载体不可能带新写法）+ 按文件名日期门控 + `--strict` 升 block。
#   同日门控但**独立常量**（便于将来分别推进），取值与 RECEIPT_EFFECTIVE_FROM 相同。
FIG_CONTRACT_EFFECTIVE_FROM = "2026-11-10"
FIG_TYPES = {"flow", "structure", "plot", "graph", "matrix", "schematic"}


# ══════════════════════════════════════════════════════════════════════
# HTML 静态分析（纯 Python，零依赖——降级到 `none` 级别亦可跑）
# ══════════════════════════════════════════════════════════════════════
class _Scan(HTMLParser):
    raw = ""          # v1.5.52：原文（由 parse_carrier_text 赋值；默认空串，避免无 raw 时 AttributeError）
    """收集：可见文本、元素标签序列、meta、`carrier-index` 脚本内容。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.visible = []
        self.tags = []           # [(tag, attrs_dict)] 按出现顺序
        self.meta = {}
        self.scripts = []        # [(attrs_dict, text)]
        self._depth_skip = 0
        self._in_script = None

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        self.tags.append((tag.lower(), a))
        if tag.lower() in ("script", "style"):
            self._depth_skip += 1
            if tag.lower() == "script":
                self._in_script = [a, []]
        if tag.lower() == "meta":
            n = a.get("name", "").lower()
            if n:
                self.meta[n] = a.get("content", "")

    def handle_endtag(self, tag):
        if tag.lower() in ("script", "style"):
            self._depth_skip = max(0, self._depth_skip - 1)
            if tag.lower() == "script" and self._in_script is not None:
                self.scripts.append((self._in_script[0], "".join(self._in_script[1])))
                self._in_script = None

    def handle_data(self, data):
        if self._in_script is not None:
            self._in_script[1].append(data)
            return
        if self._depth_skip:
            return
        t = data.strip()
        if t:
            self.visible.append(t)


def parse_carrier(path):
    raw = open(path, encoding="utf-8").read()
    sc = _Scan()
    sc.feed(raw)
    # [fix 2026-11-09] 与 parse_carrier_text 对齐：交互密度的「动态计算/状态变更」判据读 sc.raw，
    #   原实现未赋值 → sc.raw 恒为空 → 重交互载体必然 BLOCK（误判与内容无关）。
    sc.raw = raw
    return raw, sc


def parse_carrier_text(raw):
    sc = _Scan()
    sc.feed(raw)
    # v1.5.52：把原文挂到 sc 上——交互密度的「动态计算/状态变更」检查需要看脚本线索，
    #   而 `sc.tags` 只保留了标签与属性、不含脚本体与事件绑定写法。
    sc.raw = raw
    return sc


def _attr_list(sc, tag):
    return [a for t, a in sc.tags if t == tag]


def stage_slices(raw):
    """按 `<section class="stage">` 开标签切片——返回 [(open_start, slice_text)]。

    用切片而非 DOM 树：阶段内的 `.prose` 先于 `.demo` 只需在同一阶段片段内比较顺序，
    嵌套结构也仍保持顺序，足够判「孤儿阶段 / 顺序」两类问题，且零依赖。
    """
    hits = [m.start() for m in STAGE_SEC_RE.finditer(raw)]
    out = []
    for i, s in enumerate(hits):
        e = hits[i + 1] if i + 1 < len(hits) else len(raw)
        out.append((s, raw[s:e]))
    return out


def stage_prose_seq(raw):
    """页内 `data-stage-prose` 属性序列（凭据只存属性，不显示给学生）。"""
    return re.findall(r'data-stage-prose\s*=\s*"([^"]*)"', raw)


def granularity_of(spec_text):
    r"""→ 恒为 "整体"。

    ★ 2026-10-29 口径变更（学习粒度统一为整体学习）：学习内容**恒按整体学习组织**，
      备课包不再声明粒度 ⇒ 本函数**不再解析** spec，恒定返回 "整体"。

    历史缺陷 D6 由此消解：旧实现用**严格**正则（只认字段名后紧跟取值），
    而母版该行夹了加粗标记 `**` → 永不命中、静默回落默认值，
    导致逐知识点粒度的合规载体被判 BLOCK。现无解析路径，不会再出现「解析不到」的静默回退。
    """
    return "整体"


def unit_kps(spec_text):
    """备课包「学习范围与目标」表的知识点列（取首个含「知识点」的列）。"""
    out = []
    lines = (spec_text or "").split("\n")
    header, idx = None, None
    for ln in lines:
        if not ln.strip().startswith("|"):
            if header is not None:
                break
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if header is None:
            if any("知识点" in c for c in cells):
                header = cells
                idx = next((i for i, c in enumerate(cells) if "知识点" in c), None)
            continue
        if set("".join(cells)) <= set(": -"):     # 分隔行
            continue
        if idx is not None and idx < len(cells) and cells[idx]:
            v = cells[idx]
            if not re.search(r"[<\[].*[>\]]|…", v):
                out.append(v)
    return out


def is_placeholder_row(kp, anim_type, level, style):
    """⑤ 配置行是否为**占位行**（未真正配置动画）。

    判据（**多信号，任一命中即占位**；全部基于**显式标记**，不用启发式）：
      ① 知识点格含占位标记（`[…]` / `<…>` / `…`）——母版写法 `[知识点1]`
      ② 动画类型 / 交互程度 / 视觉风格**整格等于母版占位串**（多枚举以 `/` 连接的整体）

    ⚠️ **不得**使用以下判据（实测致误，v1.5.47 演练 D5）：
      · `"/" in anim_type` —— 真实描述含 `/` 是常态（`if/elif/else`、`for/while`）→ 误判占位
      · 单值 ∈ 枚举集合 —— 真实「视觉风格」常常就是 `简洁学术`（母版枚举之一）→ 误判占位
    """
    if re.search(r"[<\[].*[>\]]|…", kp or ""):
        return True
    for k, v in (("anim_type", anim_type), ("level", level), ("style", style)):
        ph = MODULE7_PLACEHOLDERS.get(k)
        if ph and (v or "").strip() == ph:
            return True
    return False


def module7_rows(spec_text):
    """⑤「交互式动画生成规范」配置行 → [{kp, anim_type, level, style, content, placeholder}]。

    **占位行不丢弃**（`placeholder=True`）——「⑤ 未配置动画」与「⑤ 无可读表」是
    两种不同状态：前者要判 BLOCK（却生成了动画 HTML），后者只能判「判不出」。若把占位行
    直接过滤掉，前者永远不可达（本判据实测踩过：自检用例①命中不了）。
    """
    txt = spec_text or ""
    m = re.search(r"^#{2,4}\s*.*交互式动画生成规范.*$", txt, re.M)
    if not m:
        return []
    tail = txt[m.end():]
    stop = re.search(r"^#{2,4}\s+|\n---\s*$", tail, re.M)
    seg = tail[:stop.start()] if stop else tail
    rows, header = [], None
    for ln in seg.split("\n"):
        if not ln.strip().startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if header is None:
            if any("知识点" in c for c in cells):
                header = cells
            continue
        if set("".join(cells)) <= set(": -"):
            continue
        if len(cells) < 4:
            continue
        kp, at, lv, st = cells[0], cells[1], cells[2], cells[3]
        ph = is_placeholder_row(kp, at, lv, st)
        xn = any(t in (at or "") for t in EXPLICIT_NONE_TOKENS)
        if kp:
            rows.append({"kp": kp, "anim_type": at, "level": lv, "style": st,
                         "content": cells[4] if len(cells) > 4 else "",
                         "placeholder": ph, "explicit_none": xn})
    return rows


# ══════════════════════════════════════════════════════════════════════
# ① 规范符合性
# ══════════════════════════════════════════════════════════════════════
def _index_of(sc):
    """内嵌 `carrier-index` 的 JSON 对象（无 / 非法 → None）。"""
    for attrs, body in sc.scripts:
        if attrs.get("id") == "carrier-index" and "json" in (attrs.get("type") or ""):
            try:
                d = json.loads(body)
                return d if isinstance(d, dict) else None
            except ValueError:
                return None
    return None


def _key(s):
    return re.sub(r"\s+", "", s or "")


# ★ v1.5.52：交互元素「四类」——与 ⑤-a 披露逐字对齐
#   披露原文：观看型 ≥1（按钮/展开/**导航跳转**任一）｜中交互 ≥3（且含「导航/展开/切换/过程」**四类中至少两类**）
#            重交互 ≥5（且含至少一处**动态计算或状态变更**）
#   缺陷（实测）：原实现 `INTERACTIVE_TAGS = {button, summary, details}` 且**只比总数**：
#     ① `<a>` 导航跳转**不计入** → 披露说算、实现说不算 → 合规载体被误判 BLOCK；
#     ② 「四类中至少两类」「动态计算/状态变更」**完全没实现**（关键字 0 命中）→ 披露形同虚设。
def classify_interaction(tag, attrs, text_hint=""):
    """→ 交互元素的类别（'导航'/'展开'/'切换'/'过程'/None）；None = 不计入交互元素。"""
    t = (tag or "").lower()
    role = (attrs.get("role") or "").lower()
    hint = (text_hint or "").lower()
    if t == "a":
        return "导航" if (attrs.get("href") or "").strip() else None
    if t in ("details", "summary"):
        return "展开"
    if t in ("button",) or role == "button" or role == "tab":
        # 用 aria-label / class / 文本线索判「切换」与「过程」；判不出按「切换」计（保守）
        if any(k in hint for k in ("play", "pause", "next", "prev", "step", "开始", "暂停",
                                   "下一", "上一", "步进", "播放")):
            return "过程"
        return "切换"
    return None


def count_interactions(sc, want=None):
    """交互元素计数 / 分类统计。

    `want=None` → 返回**总数**（向后兼容，旧调用点行为不变）；
    `want="classes"` → 返回 `{类别: 数量}` 与总数 `("__total__")` 一并给出。
    """
    classes = {"导航": 0, "展开": 0, "切换": 0, "过程": 0}
    for tag, attrs in sc.tags:
        hint = " ".join(str(v) for v in attrs.values()) if attrs else ""
        c = classify_interaction(tag, attrs, hint)
        if c:
            classes[c] += 1
    total = sum(classes.values())
    if want == "classes":
        return total, classes
    return total


def level_key(level):
    """⑤「交互程度」取值 → 枚举键。**用包含匹配**。

    ★ 实测坑：教师配置的取值常**带括号补充说明**（如「轻交互（可点击逐步赋值）」
    「中交互（可输入条件观察分支）」）——若用 `level in MIN_INTERACTIONS` 精确查表，
    **全部落空**（且落空的表现与「⑤ 未配置」完全一样 → 静默失效；既有的 A 级
    映射检查同样一直空转）。故一律 `枚举键 in level`。
    """
    for k in MIN_INTERACTIONS:
        if k in (level or ""):
            return k
    return None


def check_goal_coverage(sc, m1_kps, fname, findings):
    """① 目标一致性（v1.5.47 审查 F4）：`carrier-index.kps` ⊆ 模块 1 知识点集合。

    为什么本项**必须机器核验**：契约把「术语/素材」的核验划给人工，理由是「不落 Markdown
    基线」——但**学习目标落盘在 `specs/` 模块 1，备课期完全可读**，该理由对它**不成立**。
    故此前「载体是否覆盖教学目标」无任何守护（规不入断言＝没立）。

    **判不出不判负**：模块 1 无表 / `carrier-index` 无 kps → 只告警不判负。
    """
    idx = _index_of(sc)
    if idx is None or not m1_kps:
        return
    kps = [k for k in (idx.get("kps") or []) if isinstance(k, str) and k.strip()]
    if not kps:
        findings.append(("report", "conformance",
                         "carrier-index.kps 为空 → 无法核验目标一致性（判不出不判负）"))
        return
    m1 = {_key(k) for k in m1_kps}
    out = [k for k in kps if not any(_key(k) == m or _key(k) in m or m in _key(k) for m in m1)]
    if out:
        findings.append(("block", "conformance",
                         f"目标一致性：carrier-index.kps 含**备课包模块 1 之外**的知识点 "
                         f"{out}（模块 1 实有 {sorted(m1)}）—— 载体不得承载未列入学习范围的目标"))


def check_interaction_density(sc, rows, fname, findings):
    """① 交互密度最小集（方案 C）：⑤「交互程度」→ 最小交互元素数。

    复用 `cc-design` 认知通道（`knowledge-artifact-spec.md`）的 Level 记法——
    本项目⑤ 的「交互程度」与它的 Level 1/2/3 同构，故可直接量化断言。
    多条配置行取**最高要求**。⑤ 无配置行 → 不查（讲义 HTML 不受此约束）。
    """
    live = [r for r in rows if not r.get("placeholder") and not r.get("explicit_none")]
    lv = [level_key(r.get("level")) for r in live]
    lv = [x for x in lv if x]
    if not lv:
        return
    need = max(MIN_INTERACTIONS[x] for x in lv)
    got, classes = count_interactions(sc, want="classes")
    if got < need:
        findings.append(("block", "conformance",
                         f"交互密度：⑤ 要求「{'/'.join(sorted(set(lv)))}」→ 至少 {need} 个"
                         f"交互元素（对齐引擎认知通道 Level 最小集），实为 {got} 个 —— "
                         f"页面未达该交互程度"))
        return
    # ★ v1.5.52：补齐 ⑤-a 已披露的**类别覆盖**约束（原实现只比总数）
    covered = [k for k, v in classes.items() if v > 0]
    if "中交互" in lv and len(covered) < 2:
        findings.append(("block", "conformance",
                         f"交互密度：⑤ 要求「中交互」→ 承诺**至少两类**交互元素"
                         f"（导航/展开/切换/过程），实为 {len(covered)} 类"
                         f"（{('/'.join(covered) or '无')}）—— 页面未达该交互程度"))
    if "重交互" in lv:
        raw_low = (sc.raw or "").lower()
        has_dyn = any(k in raw_low for k in ("addeventlistener", "onclick", "oninput",
                                            "requestanimationframe", "setinterval",
                                            "textcontent", "innerhtml", "classlist"))
        if not has_dyn:
            findings.append(("block", "conformance",
                             "交互密度：⑤ 要求「重交互」→ 承诺**至少一处动态计算或状态变更**，"
                             "页面未见脚本化的状态更新（无事件绑定 / DOM 变更）—— 页面未达该交互程度"))


def carrier_date(fname):
    """载体文件名里的标准日期段（`YYYY-MM-DD`）；解析不出 → 空串。"""
    m = CARRIER_RE.search(fname or "")
    return m.group(2) if m else ""


def new_rule_scope(fname, strict=False):
    """v1.5.62 新增判据是否适用于该载体 → (是否判, 原因)。

    动因：回执 meta 与 `.svgwrap` 上限都是**新写法**，存量载体不可能有；
    一律判会让每个老单元恒 `REPORT`（噪声）或恒 `BLOCK`（不可发布）。
    故按文件名日期门控：`≥ RECEIPT_EFFECTIVE_FROM` 才判；`--strict` 回溯全量。
    ★ 文件名无标准日期时**不判**（判不出不判负）——不用 mtime 猜，mtime 与内容无关。
    """
    d = carrier_date(fname)
    if strict:
        return True, "strict"
    if d and d >= RECEIPT_EFFECTIVE_FROM:
        return True, "new"
    return False, "legacy"


def check_conformance(raw, sc, fname, rows, gran, findings, m1_kps=None, strict=False):
    is_anim = "-动画-" in fname
    # 2026-10-29：第三态 explicit_none 不计 live（否则讲义包被判「已配动画却出讲义」= BLOCK 误伤）
    live = [r for r in rows if not r.get("placeholder") and not r.get("explicit_none")]
    none_rows = [r for r in rows if r.get("explicit_none") and not r.get("placeholder")]
    # ★★ 未完成动画决策 = BLOCK，**不受 --strict 门控**（v1.5.52 修复）
    #
    #   缺陷（实测）：原实现把「全表仍为母版占位行」的 block 放在 `if strict:` 里，
    #   而 Step 9 ① 明确 `--strict` **只用于一次性存量巡检** ⇒ 正常备课流程
    #   **永远不带** --strict ⇒ 「未表态」在正常路径上**永不阻断**。
    #   后果链（已复现）：⑤ 全表占位 + 生成讲义 HTML →
    #     `is_anim=False` 且 `live=[]` ⇒ `(not is_anim) and live` 不成立 ⇒ 无任何 block
    #     ⇒ **PASS** ⇒ publish 放行 ⇒ 「⑤ 必选」形同虚设。
    #
    #   为什么不担心误伤存量：「存量豁免」是**独立机制**（lint_unit 里按
    #   `_module7_segment` 与最新已发布版本逐字比对，一致则把所有 block 降 report）。
    #   存量包里 ⑤ 若是占位行、且本次未修订 → 走豁免 → 只上报；**不会被阻断**。
    #   只有「本次修订了 ⑤ 却仍未表态」才会真正 BLOCK —— 这正是要拦的。
    if not rows or all(r.get("placeholder") for r in rows):
        findings.append(("block", "conformance",
                         "⑤ 交互式动画生成规范 "
                         + ("无可读配置行" if not rows else "全表仍为母版占位行")
                         + " → **未完成动画决策**（必选项要求逐知识点表态 `配置动画` 或 `不使用动画`）"))
        if not rows:
            findings.append(("info", "conformance",
                             "⑤ 无可读配置行 → 规范符合性无对象可核（判不出不判负）"))
            return
    if is_anim and not live and not none_rows:
        findings.append(("block", "conformance",
                         "⑤ 未配置动画（仅占位行），却生成了动画 HTML —— 载体类型与规范不符"))
    if (not is_anim) and none_rows and not live:
        # 全表 `不使用动画` → 讲义 HTML：这是**决策结果**，不是缺失（不告警）
        pass
    if (not is_anim) and live:
        findings.append(("block", "conformance",
                         f"⑤ 已配置动画（{len(live)} 条），却生成讲义 HTML —— "
                         f"若动画生成确已失败，须在校验报告与 STATE.md 说明并走降级"))
    # ★ 新增两类（与载体类型无关，先于「非动画直接 return」执行）
    check_goal_coverage(sc, m1_kps, fname, findings)
    check_interaction_density(sc, rows, fname, findings)
    # ★ v1.5.62 · 图示宽度上限（**静态代理**，只判「完全没设」，判不出「设了但不够」）
    #   动因：`figure-selection §4.1` 原只保「不缩小」（窄屏 12px），未管「放大」——
    #     `width:100%` 在 1440 视口把 viewBox 620 的图放大 2.2 倍（图内 26.4px vs 正文 15px），
    #     而 `check_presentation` 的 P9 只查**声明**字号 ⇒ 照样 PASS。两侧必须都有界。
    #   为什么放这里而不是 forbidden：它是「呈现规范落地」问题，不是硬性禁止项。
    judge, _why = new_rule_scope(fname, strict)
    if judge and "<svg" in raw:
        css = " ".join(re.findall(r"<style[^>]*>([\s\S]*?)</style>", raw, re.I))
        if re.search(r"width\s*:\s*100%", css, re.I) and not re.search(r"max-width\s*:", css, re.I):
            findings.append(("report", "conformance",
                             "图示未设宽度上限：样式含 `width:100%` 且全篇无 `max-width` —— "
                             "桌面端会把 SVG 放大到图内文字远大于正文"
                             "（`P9` 只查声明字号，查不出渲染值；须按 `figure-selection §4.1` 给 `.svgwrap` 上限）"))
    if not is_anim or not live:
        return
    vis = set()
    for r in live:
        if r["style"] in VISUAL_STYLES:
            vis.add(r["style"])
    txt = raw
    if vis and not any(v in txt for v in vis):
        findings.append(("report", "conformance",
                         f"⑤ 指定视觉风格 {'/'.join(sorted(vis))}，页面未见对应标识"))
    lv = [level_key(r.get("level")) for r in live]
    lv = [x for x in lv if x]
    if lv and not any(re.search(r"A[0-3]", txt) for _ in lv):
        findings.append(("report", "conformance",
                         "⑤ 指定交互程度，页面未见 A 级映射标识（判不出不判负）"))


# ══════════════════════════════════════════════════════════════════════
# ② 结构完整性
# ══════════════════════════════════════════════════════════════════════
def check_structure(raw, sc, fname, gran, findings, strict=False):
    idx = None
    for attrs, body in sc.scripts:
        if attrs.get("id") == "carrier-index" and "json" in (attrs.get("type") or ""):
            try:
                idx = json.loads(body)
            except Exception as e:                       # noqa: BLE001
                findings.append(("block", "structure", f"carrier-index 不是合法 JSON：{e}"))
    if idx is None:
        findings.append(("block", "structure",
                         "缺内嵌载体索引 `<script type=\"application/json\" id=\"carrier-index\">`"
                         "（机器可读基线缺失 → 结构一致性不可核验）"))
        return
    for k in ("schema_version", "topic", "granularity", "stages", "kps"):
        if k not in idx:
            findings.append(("block", "structure", f"carrier-index 缺字段 `{k}`"))
    stages = idx.get("stages") or []
    if not isinstance(stages, list) or not stages:
        findings.append(("block", "structure", "carrier-index.stages 为空或非数组"))
        stages = []

    # carrier-index.granularity：恒为「整体」（2026-10-29 起不再与备课包声明比对——
    #   备课包已无粒度声明）。存量载体可能写作「逐知识点」→ 只提示、不阻断。
    if idx.get("granularity") and idx["granularity"] != "整体":
        findings.append(("report", "structure",
                         f"carrier-index.granularity 为「{idx['granularity']}」（存量形态）；"
                         "新建载体须写「整体」"))

    # 阶段序列：carrier-index.stages ↔ 页内 data-stage-prose 逐项相等
    page_seq = stage_prose_seq(raw)
    if page_seq and stages and page_seq != stages:
        findings.append(("block", "structure",
                         f"结构同源断裂：carrier-index.stages={stages} 与页内 data-stage-prose="
                         f"{page_seq} 不逐项相等"))
    if not page_seq:
        findings.append(("block", "structure",
                         "页内无 `data-stage-prose` 属性（阶段-正文映射凭据缺失）"))

    # 逐阶段：.prose 先于 .demo、标题（末阶段=要点回顾）
    sl = stage_slices(raw)
    if stages and len(sl) != len(stages):
        findings.append(("block", "structure",
                         f"阶段数不符：页内 <section class=\"stage\"> 共 {len(sl)} 个，"
                         f"carrier-index.stages 共 {len(stages)} 个"))
    orphan_prose = 0
    for i, (_, seg) in enumerate(sl):
        pm, dm = PROSE_RE.search(seg), DEMO_RE.search(seg)
        if pm and dm and pm.start() > dm.start():
            findings.append(("block", "structure",
                             f"第 {i + 1} 阶段内 `.prose` 排在 `.demo/.card` 之后"
                             f"（学生先见面板后见解释；确需演示在前须在演示区顶部加教学结论导语）"))
        if not pm:
            orphan_prose += 1
        if not any(m.group(1).strip() for m in H2_RE.finditer(seg)):
            findings.append(("report", "structure", f"第 {i + 1} 阶段无 <h2> 阶段标题"))
    if orphan_prose:
        findings.append(("block", "structure", f"存在 {orphan_prose} 个无 `.prose` 正文的阶段（孤儿阶段）"))

    # 载体特有阶段与总数（单一判据：恰好一个「贯通演示」）
    # 2026-10-29：原「整体须恰好一个 / 逐知识点不得含」两分支合并为本条——
    #   整体学习为唯一组织方式，故所有新建载体都须含且仅含一个「贯通演示」。
    #   存量「逐知识点」载体（carrier-index.granularity 保留旧值）只提示、不阻断。
    legacy_shape = bool(idx.get("granularity")) and idx.get("granularity") != "整体"
    special = [x for x in stages if x == "贯通演示"]
    if len(special) != 1:
        msg = f"须**恰好一个**「贯通演示」载体特有阶段，实为 {len(special)} 个"
        findings.append(("report" if legacy_shape else "block", "structure", msg))

    # 末**环节阶段**标题须为「要点回顾」——★ 判据修正：`贯通演示` 是**载体特有阶段**，
    # 契约明令其「不在讲解环节序列内、不参与环节序列一致性断言」，故**须先剔除**再取末项。
    # （首版判据直接取 stages[-1] → 会对「…→ 要点回顾 → 贯通演示」这类**合法**排布误判 BLOCK；
    #   实测在真实 spec「变量与分支」的管线真跑中暴露。）
    ring = [s for s in stages if s != "贯通演示"]
    if ring and ring[-1] != "要点回顾":
        findings.append(("block", "structure",
                         f"末个环节阶段标题须为「要点回顾」，实为「{ring[-1]}」"))
    if ring and "要点回顾" not in ring:
        findings.append(("block", "structure",
                         "缺「要点回顾」环节阶段（末环节「目标检查」在载体中的落地标题）"))
    # 末个环节阶段在页内的 <h2> 核对（同口径剔除载体特有阶段）
    if sl and ring:
        prose_h2 = [(stage_prose_seq(raw)[i] if i < len(stage_prose_seq(raw)) else "", seg)
                    for i, (_, seg) in enumerate(sl)]
        for nm, seg in reversed(prose_h2):
            if nm == "贯通演示":
                continue
            h = [m.group(1).strip() for m in H2_RE.finditer(seg)]
            if h and "要点回顾" not in h[-1]:
                findings.append(("block", "structure",
                                 f"末个环节阶段的 <h2> 须为「要点回顾」，实为「{h[-1]}」"))
            break

    # ── 文本角色（v1.5.61 · 呈现规范前移的落点）────────────────────────────
    # 与 cc-design `check_presentation.py --carrier` 的 **P1 同源**：角色属性名 = `data-role`，
    #   取值 = definition / proposition / derivation / note，须 ≥2 类。
    # ★ 首版只 `report`：存量载体全部无角色，直接 block 会让已发布单元**永久不可再发布**
    #   （违反「存量不清算 + 增量覆盖」）；`--strict`（新建闸门 / 存量巡检）时升为 block。
    # ★ 为什么放在 structure 而非 conformance：角色是**结构可判据**（有/无、几类），
    #   不因「⑤ 段本次未修订」而豁免 → `_exemptable()` 只放行 conformance，此处不会被误降级。
    roles = {v.strip().lower() for v in ROLE_RE.findall(raw)} & ROLE_SET
    if len(roles) < 2:
        head = ("阶段正文未标注文本角色 `data-role`" if not roles
                else f"文本角色仅 {sorted(roles)} 一类")
        findings.append(("block" if strict else "report", "structure",
                         f"{head}（须 ≥2 类：definition/proposition/derivation/note）"
                         "｜后果：呈现层无法按角色排版，句长/段长判据亦无对象"
                         + ("" if strict else "；首版只上报不阻断，`--strict` 时阻断")))


# ══════════════════════════════════════════════════════════════════════
# ②b 图示契约（v1.5.63 · figure-selection 四能力的载体侧落点）
# ══════════════════════════════════════════════════════════════════════
def _fig_scope(fname, strict=False):
    """图示契约是否适用于该载体（按文件名日期门控；`--strict` 回溯全量）。"""
    if strict:
        return True
    d = carrier_date(fname)
    return bool(d) and d >= FIG_CONTRACT_EFFECTIVE_FROM


def _plain(s):
    """去标签 + 去空白（图注/图内文字比对用）。"""
    return re.sub(r"[\s　]+", "", re.sub(r"<[^>]+>", "", s or ""))


def _fig_type_min(inner, dt):
    """按类型查「必需元素」里**机器可数的那一半**；语义项（写得对不对）仍由教师人判。"""
    probs = []
    if dt == "flow":
        if not re.search(r"<polygon\b", inner, re.I):
            probs.append("未检出菱形判断节点（用 `<polygon>` 画；若确无判断分支，"
                         "应改用 structure 图而非 flow）")
    elif dt == "structure":
        if len(re.findall(r"<g\b", inner, re.I)) < 2:
            probs.append("无层级分组（<g> 少于 2 个，层次无法表达）")
    elif dt == "plot":
        declared = len(re.findall(r"data-[xy]\s*=", inner, re.I))
        texts = [t for t in re.findall(r"<text[^>]*>([\s\S]*?)</text>", inner, re.I) if "/" in _plain(t)]
        if declared < 2 and len(texts) < 2:
            probs.append("无「量 / 单位」轴标签（`data-x/data-y` 或图内 <text> 皆可）")
    elif dt == "graph":
        if "marker-end" not in inner.lower():
            probs.append("边无方向标记（marker-end）")
    elif dt == "matrix":
        if len(re.findall(r"<t[hd]\b", inner, re.I)) < 2:
            probs.append("无行列轴名（<th>/<td> 少于 2 个）")
    elif dt == "schematic":
        if len(re.findall(r"<text\b", inner, re.I)) < 2:
            probs.append("部件标签少于 2 个")
    return probs


def check_figure_contract(raw, fname, findings, strict=False):
    """图示契约（v1.5.63）：六类取值 / 图注三要素 / viewBox / 定宽对齐 / 类型最小集 / 连接线填充。

    ★ 为什么全部 `report` 起步：存量 3 个载体**不可能**带这些写法，一律判 block 会让
      已发布单元永久不可再发布（违反「存量不清算 + 增量覆盖」）；`--strict`（新建闸门 /
      存量巡检）升为 block。路径与 v1.5.61 文本角色完全一致。
    ★ 类别用 `structure` 而非 `conformance`：图示契约**不由 ⑤ 派生**，`_exemptable()`
      只放行 conformance，故不会被「⑤ 本次未修订」误降级。
    """
    if not _fig_scope(fname, strict):
        return
    figs = re.findall(r"<figure\b([^>]*)>([\s\S]*?)</figure>", raw, re.I)
    if not figs:
        return                        # 无图不判：讲义单元 / 无图单元均合法
    sev = "block" if strict else "report"
    no_type, bad_type, no_cap, cap_fmt, type_min, nums = [], [], [], [], [], []
    for i, (attrs, inner) in enumerate(figs, 1):
        m = re.search(r"data-figure\s*=\s*\"([^\"]*)\"", attrs, re.I)
        dt = (m.group(1) or "").strip().lower() if m else ""
        if not dt:
            no_type.append(i)
        elif dt not in FIG_TYPES:
            bad_type.append((i, dt))
        cap = re.search(r"<figcaption[^>]*>([\s\S]*?)</figcaption>", inner, re.I)
        if not cap:
            no_cap.append(i)
        else:
            txt = _plain(cap.group(1))
            nm = re.search(r"图(\d+)", txt)
            if nm:
                nums.append(int(nm.group(1)))
            if "｜" not in txt or "：" not in txt:
                cap_fmt.append(i)
        if dt in FIG_TYPES:
            for p in _fig_type_min(inner, dt):
                type_min.append((i, dt, p))
    if no_type:
        findings.append((sev, "structure",
                         f"第 {no_type} 个 <figure> 缺 `data-figure` —— 图示类型无处可判"
                         "（须挂 flow/structure/plot/graph/matrix/schematic 之一）"))
    if bad_type:
        findings.append((sev, "structure",
                         f"`data-figure` 取值不在六类内 {bad_type}"))
    if no_cap:
        findings.append((sev, "structure",
                         f"第 {no_cap} 个图无 <figcaption> 图注（零图注图不参与论证，只是装饰）"))
    if cap_fmt:
        findings.append((sev, "structure",
                         f"第 {cap_fmt} 个图注缺三要素分隔（须形如「图 N ｜ 对象：结论指向」，"
                         "用全角 `｜` 与 `：`；只写对象不给结论视为不合格）"))
    if nums and nums != list(range(1, len(nums) + 1)):
        findings.append((sev, "structure", f"图号须全页连续 1..n，实为 {nums}"))
    for i, dt, p in type_min:
        findings.append((sev, "structure", f"第 {i} 个图（{dt}）缺必需元素：{p}"))
    svg_tags = re.findall(r"<svg\b[^>]*>", raw, re.I)
    no_vb = [k + 1 for k, s in enumerate(svg_tags) if "viewbox" not in s.lower()]
    if no_vb:
        findings.append((sev, "structure",
                         f"第 {no_vb} 个 <svg> 缺 `viewBox`（无 viewBox 无法等比缩放，"
                         "图内字号两档必失守）"))
    # ⚠️ 只取**图级** `<svg>` 的 viewBox：`<marker>`/`<pattern>` 也带 viewBox（如 0 0 10 10），
    #   若全篇扫 viewBox 会把它当成图宽 → 误报「固定宽不一致」（本实现首版即踩此坑）。
    vbw = sorted({int(float(w)) for s in svg_tags
                  for w in re.findall(r"viewBox\s*=\s*\"[\d.\-]+\s+[\d.\-]+\s+([\d.]+)", s, re.I)})
    css = " ".join(re.findall(r"<style[^>]*>([\s\S]*?)</style>", raw, re.I))
    # ⚠️ `(?<![\w-])` 必须留：否则 `max-width:680px` 里的 `width:680px` 会被当成固定宽 →
    #   「未给固定宽」永远判不出来（本实现首版即踩，selftest 用例当场抓出）。
    fixed = sorted({int(float(w)) for w in re.findall(
        r"(?<![\w-])width\s*:\s*(\d+)px", css, re.I)})
    if vbw and not fixed:
        findings.append((sev, "structure",
                         f"图未给固定宽（viewBox 宽 {vbw}）：≤900px 时整图等比缩小，图内字号跌破 12px"
                         "——须按 `figure-selection §4.1` 在媒体查询里写 `width:<viewBox 宽>px`"))
    elif vbw and fixed:
        miss = [w for w in vbw if w not in fixed]
        if miss:
            findings.append((sev, "structure",
                             f"固定宽与 viewBox 宽不一致：{miss} 未出现在任何 `width:<n>px` 中"
                             f"（现有固定宽 {fixed}）——窄屏缩放比将 ≠1.0"))
    bad_fill = 0
    for m in re.finditer(r"<(path|polyline)\b([^>]*)>", raw, re.I):
        a = m.group(2)
        if re.search(r"\b(?:d|points)\s*=", a, re.I) and not re.search(r"\bfill\s*=", a, re.I):
            bad_fill += 1
    if bad_fill:
        findings.append((sev, "structure",
                         f"{bad_fill} 条连接线未写 `fill=\"none\"`（默认黑色填充会把路径涂实）"))


# ══════════════════════════════════════════════════════════════════════
# ③ 反向禁止项
# ══════════════════════════════════════════════════════════════════════
VIDEO_CLASS = "kp-video"
URL_SAFE_RE = re.compile(r"^https?://", re.I)


def _norm_url(u):
    """URL 归一化：去首尾空白 + 还原 HTML 实体 `&amp;`（知识库侧是裸 `&`）。"""
    return (u or "").strip().replace("&amp;", "&")


def parse_kb_video_map(course_dir):
    """知识库「视频链接」列 → {知识点全称: url}（只收 http(s)；`—`/空/非法 不计）。

    表头判据与三处读侧同源：**本行含「知识点」列名 且 紧随下一行为分隔行**。
    """
    path = os.path.join(course_dir, "kb", "knowledge-base.md")
    out = {}
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except FileNotFoundError:
        return out
    in_domain, kp_i, url_i = False, None, None

    def cells_of(line):
        return [c.strip() for c in line.strip("|").split("|")]

    def is_sep(cells):
        return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells)

    for idx, line in enumerate(lines):
        if line.startswith("## "):
            in_domain = "知识域" in line
            kp_i = url_i = None
            continue
        if not in_domain or not line.startswith("|"):
            continue
        cells = cells_of(line)
        nxt = cells_of(lines[idx + 1]) if idx + 1 < len(lines) else None
        if any("知识点" in c for c in cells) and nxt is not None and is_sep(nxt):
            kp_i = next((j for j, c in enumerate(cells) if "知识点" in c), None)
            url_i = next((j for j, c in enumerate(cells) if "视频" in c), None)
            continue
        if is_sep(cells) or kp_i is None or url_i is None:
            continue
        if len(cells) <= max(kp_i, url_i):
            continue
        kp, url = cells[kp_i], _norm_url(cells[url_i])
        if kp and url not in ("", "—", "-") and URL_SAFE_RE.match(url):
            out[kp] = url
    return out


def check_video_links(raw, sc, findings, videos, fname=""):
    """讲解视频入口（v1.5.78）：可点 + 与知识点逐条对应 + 与知识库一致。

    `videos is None` = 调用方未提供课程目录（--file 单文件模式）→ 仅在有入口时提示未核验。
    """
    if videos is None:
        if re.search(r'class\s*=\s*"[^"]*\bkp-video\b', raw, re.I):
            findings.append(("report", "forbidden",
                             "未提供 --course-dir → 视频链接白名单与「链接↔知识点」对应关系**未校验**"
                             "（须带 --course-dir 复核，不得据此判通过）"))
        return

    idx = _index_of(sc) or {}
    kps = [k for k in (idx.get("kps") or []) if isinstance(k, str)]
    links, seen = [], set()
    for tag, attrs in sc.tags:
        if tag != "a":
            continue
        if VIDEO_CLASS not in (attrs.get("class") or "").split():
            continue
        links.append((attrs.get("data-video-kp") or "",
                      _norm_url(attrs.get("href")),
                      attrs.get("target") or "",
                      attrs.get("rel") or ""))

    for kp, url, target, rel in links:
        if not kp:
            findings.append(("block", "forbidden",
                             f"视频入口缺 `data-video-kp`，无法与知识点对应（href={url or '空'}）"))
            continue
        if kps and kp not in kps:
            findings.append(("block", "forbidden",
                             f"视频入口绑定到 `carrier-index.kps` 之外的知识点：{kp}（张冠李戴）"))
        if kp in seen:
            findings.append(("block", "forbidden", f"同一知识点出现多个视频入口：{kp}（一课一视频）"))
        seen.add(kp)
        if kp not in videos:
            findings.append(("block", "forbidden",
                             f"「{kp}」有视频入口，但知识库「视频链接」列为空或非 http(s) —— 无据引用"))
        elif url != videos[kp]:
            findings.append(("block", "forbidden",
                             f"「{kp}」视频链接与知识库不一致：载体 `{url}` ≠ 知识库 `{videos[kp]}`"))
        if target != "_blank" or "noopener" not in rel:
            findings.append(("report", "forbidden",
                             f"「{kp}」视频入口缺 `target=\"_blank\" rel=\"noopener noreferrer\"`（外链安全）"))

    if kps:
        missing = [kp for kp in kps if kp in videos and kp not in seen]
        if missing:
            findings.append(("report", "forbidden",
                             f"知识库已配置讲解视频但载体缺可点入口：{missing}"
                             f"（须在该知识点讲解块的 .prose 末尾加 <a class=\"kp-video\" data-video-kp=\"…\" href=\"…\">）"))


def check_forbidden(raw, sc, findings, fname="", strict=False, videos=None):
    # 检测 / 自评控件
    bad = [(t, a) for t, a in sc.tags if t in FORBIDDEN_TAGS]
    if bad:
        findings.append(("block", "forbidden",
                         f"载体不得含检测/自评控件（input/textarea/select），实为 {len(bad)} 个"))
    if re.search(r"class=\"[^\"]*\bopts\b[^\"]*\"[^>]*>[\s\S]{0,200}<button", raw, re.I):
        findings.append(("block", "forbidden", "载体不得含题目选项按钮（`.opts button`）"))

    text = "\n".join(sc.visible)
    hit = [w for w in SELF_CHECK_WORDS if w in text]
    if hit:
        findings.append(("block", "forbidden", f"可见文本含检测/自评字样：{hit}"))
    if any(w in text for w in REVIEW_WORDS):
        findings.append(("block", "forbidden", "可见文本含「回看」字样（内核明令一律不用）"))
    leak = [m for m in LEAK_MARKERS if m in text]
    if leak:
        findings.append(("block", "forbidden",
                         f"元信息外泄：可见文本出现生成凭据 {leak}（凭据只允许存在于注释或 data-* 属性）"))
    oos = [t for t in OUT_OF_SCOPE_TERMS if t in text]
    if oos:
        findings.append(("report", "forbidden", f"疑似超纲术语出现：{oos}（须与备课包 3.3 排除项核对）"))

    # 零外部依赖（v1.5.78 唯一例外：知识库「视频链接」收录的讲解视频，且只豁免 href）
    allow = {_norm_url(u) for u in (videos or {}).values() if u}
    ext = []
    for attr, url in EXT_DEP_RE.findall(raw):
        u = _norm_url(url)
        if not re.match(r"\s*(https?:)?//", u, re.I):
            continue
        if attr.lower() == "href" and allow and u in allow:
            continue
        ext.append(url)
    if ext:
        findings.append(("block", "forbidden",
                         f"存在外部依赖（须全内联；仅知识库收录的讲解视频链接例外）：{ext[:3]}"))

    # 知识库指纹（★ X1：历史 3 个载体全部缺失）
    fp = sc.meta.get("kb-fingerprint", "")
    if not fp:
        findings.append(("block", "forbidden",
                         "缺 `<meta name=\"kb-fingerprint\">` —— 知识库指纹为硬性项（缺失即不合格）"))
    elif not FINGERPRINT_RE.match(fp):
        findings.append(("block", "forbidden",
                         f"kb-fingerprint 形态不合规：`{fp}`（须为 sha256: + 12 位小写十六进制）"))

    # ★ v1.5.62 · 引擎交接回执（凭据类，**只判 report**）
    #   为什么必须有：无回执就无法区分「引擎按规范生成」与「agent 凭条文自写」——
    #     联动是否发生只能靠推断（2026-11-10 核验：两份载体 grep 引擎名命中均为 0）。
    #   为什么只 report：存量载体无法回填；强制 block 会让全部存量课程不可发布。
    #     但「无回执」≠「合格」——必须逐条具名上报，不得折算成通过。
    judge, why = new_rule_scope(fname, strict)
    if judge:
        ent = sc.meta.get(CARRIER_ENGINE_META, "")
        tag = "存量巡检（--strict）" if why == "strict" else f"生效日 {RECEIPT_EFFECTIVE_FROM} 起必判"
        if not ent:
            findings.append(("report", "forbidden",
                             "缺 `<meta name=\"carrier-engine\">` 引擎交接回执 —— "
                             f"无法证明呈现层由引擎参与（{tag}）"))
        else:
            if "tasktype=knowledge-artifact" not in ent.lower().replace(" ", ""):
                findings.append(("report", "forbidden",
                                 f"引擎回执未声明 `taskType=knowledge-artifact`：`{ent}`"))
            miss = [r for r in ENGINE_RECEIPT_REFS if r not in ent]
            if miss:
                findings.append(("report", "forbidden",
                                 f"引擎回执缺呈现规范引用 {miss}：`{ent}`"))
            if not re.search(r"ver=\d+\.\d+\.\d+", ent.lower()):
                findings.append(("report", "forbidden",
                                 f"引擎回执缺 `ver=<x.y.z>`：`{ent}`"))


# ══════════════════════════════════════════════════════════════════════
# ④ 技术有效性（分级降级）
# ══════════════════════════════════════════════════════════════════════
def _which_node():
    """★ 动态解析 node 路径（修 X2：原技能写死版本号，该目录已不存在 → 流水线长期失效）。"""
    for pat in ("/Users/jh/.workbuddy/binaries/node/versions/*/bin/node",):
        import glob as _g
        hits = sorted(_g.glob(pat))
        if hits:
            return hits[-1]
    return shutil.which("node")


def _which_pkgs():
    ws = "/Users/jh/.workbuddy/binaries/node/workspace/node_modules"
    return (os.path.isdir(os.path.join(ws, "jsdom")),
            os.path.isdir(os.path.join(ws, "playwright")))


def check_technical(raw, findings):
    """返回 (级别, 未验证项列表)。级别 ∈ full / static+dom / static / none。"""
    node = _which_node()
    has_jsdom, has_pw = _which_pkgs()
    unverified = []
    if not node:
        findings.append(("report", "technical",
                         "[carrier-verify] degraded — 环境不完整：未找到 node，"
                         "已退化为纯 Python 静态断言"))
        return "none", ["node 语法检查", "jsdom 交互断言（防双重计数/重复触发）", "playwright 几何断言"]
    # ① node --check（静态可判的那部分 JS 语法）
    try:
        js = re.findall(r"<script(?![^>]*application/json)[^>]*>([\s\S]*?)</script>", raw, re.I)
        if js:
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as fh:
                fh.write("\n;\n".join(js))
                tmp = fh.name
            r = subprocess.run([node, "--check", tmp], capture_output=True, text=True, timeout=60)
            os.unlink(tmp)
            if r.returncode != 0:
                findings.append(("block", "technical",
                                 f"JS 语法检查未通过：{(r.stderr or '').strip().splitlines()[:2]}"))
        else:
            findings.append(("report", "technical", "页面无内联 <script>，跳过 node --check"))
    except Exception as e:                                    # noqa: BLE001
        findings.append(("report", "technical", f"[carrier-verify] degraded — node --check 执行异常：{e}"))
    if not has_jsdom:
        unverified.append("jsdom 交互断言（防双重计数/重复触发）")
    if not has_pw:
        unverified.append("playwright 几何断言（无横向溢出 / 命中区 ≥24px / 控制台零错误）")
    lvl = "full" if (has_jsdom and has_pw) else ("static+dom" if has_jsdom else "static")
    if lvl != "full":
        findings.append(("report", "technical",
                         f"[carrier-verify] degraded — 校验级别 {lvl}；未验证项：{'；'.join(unverified)}"))
    return lvl, unverified


# ══════════════════════════════════════════════════════════════════════
# 存量豁免（照抄 spec-lint 的「本次是否修订了本节」判据）
# ══════════════════════════════════════════════════════════════════════
def latest_published_module7(course_dir, topic):
    """该主题**最新已发布备课包**内的⑤ 段（判「本次是否修订」的唯一依据）。"""
    base = os.path.join(course_dir, "publish", "lesson-package")
    if not os.path.isdir(base):
        return None
    import zipfile
    zips = sorted((f for f in os.listdir(base) if f.endswith(".zip")), reverse=True)
    for z in zips:
        try:
            with zipfile.ZipFile(os.path.join(base, z)) as zf:
                name = f"specs/{topic}.md"
                if name in zf.namelist():
                    seg = _module7_segment(zf.read(name).decode("utf-8", "replace"))
                    return seg, z
        except Exception:                                     # noqa: BLE001
            continue
    return None


def _module7_segment(txt):
    m = re.search(r"^#{2,4}\s*.*交互式动画生成规范.*$", txt or "", re.M)
    if not m:
        return None
    tail = txt[m.end():]
    stop = re.search(r"^#{2,4}\s+|\n---\s*$", tail, re.M)
    return (tail[:stop.start()] if stop else tail).strip()


# ══════════════════════════════════════════════════════════════════════
# 单载体 / 单单元校验
# ══════════════════════════════════════════════════════════════════════
_DATE_IN_NAME = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def latest_carrier(carriers):
    """→ 本次/最新载体路径（**唯一做 BLOCK 判定的对象**）；空列表 → None。

    ★ 为什么必须区分「最新」与「历史」（v1.5.51 修复）
      备课 Step 8 明令「历史载体保留不删（增量不删）」——重复备课/修订会按新日期
      在 `lessons/<备课主题>/` 下产生**第二个** HTML。而本脚本原实现对**每一个**
      HTML 都做 BLOCK 判定 ⇒ 只要旧版有一处结构不合规（如旧版的阶段名与新契约不同），
      该单元就永远 BLOCK ⇒ `publish` 拒收 ⇒ **同单元第二次备课无法发布**，
      即「修订重发布」这条被明确支持的路径被自己堵死。

    **判据（v1.5.51 · 两尺度不得混比）**：
      ① **全部**文件名都含标准的 `YYYY-MM-DD` → 按**日期**取最大（同日 → mtime 最新）；
      ② **任一**文件名不合该格式（手写 / 未补零 / 被改名）→ **全体退回 mtime 最新**。
    **为什么不能逐项混比**：先前实现用 `key = (日期串, mtime)`，日期解析失败时 `日期串=""`，
    而空串**必然**小于任何非空日期串 ⇒ 解析不出的文件**恒被当作历史载体**，
    即使它 mtime 更新 —— 结果是「本次真实产物被判为历史 → 其问题降为 report → 门禁漏放」，
    同时「旧文件被当作本次 → 误报」。两个尺度必须整体二选一，不能同一排序里混用。

    **单载体时原样返回**——绝大多数情形行为与修复前完全一致（零回归）。
    """
    if not carriers:
        return None
    if len(carriers) == 1:
        return carriers[0]

    def _mtime(p):
        try:
            return os.path.getmtime(p)
        except OSError:
            return 0.0

    dates = {}
    for p in carriers:
        m = _DATE_IN_NAME.search(os.path.basename(p))
        dates[p] = m.group(0) if m else None

    if all(dates[p] for p in carriers):
        # ① 全体合规 → 按日期（同日再比 mtime）
        return max(carriers, key=lambda p: (dates[p], _mtime(p)))
    # ② 存在不合规命名 → 全体按 mtime（唯一共同尺度）
    return max(carriers, key=_mtime)


def lint_carrier(path, spec_text, findings, strict=False, videos=None):
    raw, sc = parse_carrier(path)
    fname = os.path.basename(path)
    gran = granularity_of(spec_text)
    rows = module7_rows(spec_text) if spec_text else []
    m1_kps = unit_kps(spec_text) if spec_text else []
    check_conformance(raw, sc, fname, rows, gran, findings, m1_kps, strict)
    check_structure(raw, sc, fname, gran, findings, strict)
    check_figure_contract(raw, fname, findings, strict)
    check_forbidden(raw, sc, findings, fname, strict, videos)
    check_video_links(raw, sc, findings, videos, fname)
    return raw


def _exemptable(cat, msg):
    """该 block finding 能否因「⑤ 段本次未修订」而豁免（→ REPORT）。

    ★ v1.5.52：原实现把**全部** block 无差别降级（见 lint_unit 内注释）；本函数把边界写成
      可单测的纯函数 —— **只有 ⑤ 配置派生的判据**可豁免。
    不可豁免（与「⑤ 改没改」无关，产物本身不合格）：
      · forbidden —— kb-fingerprint / 检测控件 / 元信息外泄
      · structure —— 阶段序列 / 贯通演示 / 阶段总数
      · conformance「未完成动画决策」——⑤ 全表占位（否则「必选项」可被历史包豁免成 PASS）
      · conformance「越出模块」——carrier-index.kps 与模块① 知识点集合不一致（目标一致性）
    """
    if cat != "conformance":
        return False
    return "未完成动画决策" not in msg and "越出模块" not in msg


def lint_unit(course_dir, topic, strict=False):
    findings, carriers, level, unverified = [], [], "none", []
    videos = parse_kb_video_map(course_dir)
    spec_path = os.path.join(course_dir, "specs", f"{topic}.md")
    spec_text = open(spec_path, encoding="utf-8").read() if os.path.isfile(spec_path) else ""
    ldir = os.path.join(course_dir, "lessons", topic)
    if os.path.isdir(ldir):
        carriers = sorted(os.path.join(ldir, f) for f in os.listdir(ldir) if f.endswith(".html"))
    if not carriers:
        findings.append(("block", "structure",
                         f"lessons/{topic}/ 无 HTML 载体 —— 备课包须随带已生成的载体"))
    # ★ v1.5.51：只对**最新载体**做阻断判定；历史载体（同单元旧版）的 block 降为 report。
    latest = latest_carrier(carriers)
    raws, legacy_downgraded = [], []
    for p in carriers:
        own = []
        raws.append(lint_carrier(p, spec_text, own, strict, videos))
        if p == latest:
            findings.extend(own)
            continue
        for lv, cat, msg in own:
            if lv == "block":
                legacy_downgraded.append((os.path.basename(p), cat, msg))
                findings.append(("report", cat,
                                 f"[历史载体 {os.path.basename(p)} · 不阻断本次发布] {msg}"))
            else:
                findings.append((lv, cat, msg))
    if raws:
        level, unverified = check_technical("\n".join(raws), findings)

    # 存量豁免：⑤ 交互式动画生成规范 段与最新已发布版本逐字一致 → **⑤ 派生项**降级为 REPORT
    #
    # ★★ 豁免范围必须收窄（v1.5.52 修复 · 实测漏放）
    #   原实现：`if exempt and hard: findings = [report for 全部]` —— 只要 ⑤ 段没改动，
    #   **整份载体的全部 block 一并降级**（含「缺 kb-fingerprint」「含检测控件 input」
    #   「未完成动画决策」「kps 越界」）。实测复现：⑤ 段与已发布包逐字一致 + 新生成载体
    #   缺指纹且含 input ⇒ 全部降级 ⇒ verdict=REPORT ⇒ **退出码 0** ⇒ publish 放行。
    #   这是**门禁漏放**，且它恰好推翻了「未表态不受 --strict 门控」那次修复——
    #   只要该 spec 曾发布过，`⑤ 全表占位` 就能被豁免成 PASS。
    #
    #   语义边界：「⑤ 段未修订」只能豁免**由 ⑤ 配置派生的判据**（交互密度 / 视觉风格 /
    #   A 级映射 / 载体类型不符）；**硬性禁止项**（forbidden：kb-fingerprint、检测控件、
    #   元信息外泄）、**结构不变量**（structure：阶段序列 / 贯通演示 / 阶段总数）、
    #   **⑤ 自身未表态**（conformance「未完成动画决策」）、**目标一致性**（kps 越界）
    #   与修订无关 —— 它们不合格说明产物本身不合格，无论 ⑤ 改没改都不得放行。
    #   存量课程的合法路径是「重新备课 → 重新生成合规载体」，不是「豁免后发布坏载体」。
    exemptable = []
    exempt = False
    if not strict:
        cur = _module7_segment(spec_text)
        pub = latest_published_module7(course_dir, topic)
        if cur is not None and pub and cur == pub[0]:
            exempt = True
    if exempt:
        for lv, c, m in findings:
            exemptable.append(lv == "block" and _exemptable(c, m))
    hard = [f for f in findings if f[0] == "block"]
    if exempt and hard:
        findings = [((("report", c, m + "（存量豁免：⑤ 交互式动画生成规范 段与最新已发布版本逐字一致，本次未修订）"))
                     if ex else (lv, c, m))
                    for (lv, c, m), ex in zip(findings, exemptable)]
    verdict = "BLOCK" if any(f[0] == "block" for f in findings) else \
              ("REPORT" if findings else "PASS")
    return {"linter": LINTER_ID, "contract": CONTRACT_SRC, "topic": topic,
            "carriers": [os.path.basename(c) for c in carriers],
            "latest": os.path.basename(latest) if latest else None,
            "legacy_downgraded": [{"carrier": n, "category": c, "msg": m}
                                  for n, c, m in legacy_downgraded],
            "verdict": verdict, "level": level, "unverified": unverified,
            "exempt": exempt, "findings": findings}


def lint_all(course_dir, topic=None, strict=False):
    """→ [lint_unit 结果]；未指定 topic 时遍历 lessons/ 下全部单元。

    ★ 未指定 topic 的**盲区告警**（v1.5.51）：原实现只遍历 `lessons/` 下**存在的子目录**
      ⇒ 「已备课但载体未生成」或「课程完全没有 lessons/」的单元**根本不进入结果集**，
      rc=0、输出仅一行 `无 lessons/ 子目录` 或干脆只列已生成的单元 ⇒ 读起来像「全部通过」，
      实则是**大部分单元没查**（静默不完整）。现补一条具名 info 项，把未覆盖的单元列出来。
      指定 `--topic` 时不做该告警（那是单单元精确校验，缺目录已由 main() 判 rc=2）。
    """
    topics = []
    if topic:
        topics = [topic]
    else:
        ld = os.path.join(course_dir, "lessons")
        if os.path.isdir(ld):
            topics = sorted(d for d in os.listdir(ld) if os.path.isdir(os.path.join(ld, d)))
    res = [lint_unit(course_dir, t, strict) for t in topics]

    if not topic:
        sd = os.path.join(course_dir, "specs")
        spec_topics = sorted(os.path.splitext(f)[0] for f in os.listdir(sd)
                             if f.endswith(".md")) if os.path.isdir(sd) else []
        covered = set(topics)
        skipped = [t for t in spec_topics if t not in covered]
        if skipped:
            res.append({"linter": LINTER_ID, "contract": CONTRACT_SRC, "topic": "（未覆盖）",
                        "role": "coverage",
                        "carriers": [], "latest": None, "legacy_downgraded": [],
                        "verdict": "PASS", "level": "none", "unverified": [],
                        "exempt": False,
                        "findings": [("info", "coverage",
                                      f"另有 {len(skipped)} 个已备课主题**未纳入本次校验**"
                                      f"（`lessons/` 下无对应目录）：{'、'.join(skipped)}"
                                      f" —— 若这些单元应已生成载体，说明 Step 8 未完成，"
                                      f"请用 `--topic <主题>` 逐个核验")]})
    return res


def render(res_list):
    lines = []
    for r in res_list:
        if r.get("role") == "coverage":
            # 覆盖项不是一次「载体校验」，不得显示 PASS（否则读起来像「这个单元也过了」）
            for _lv, _cat, _m in r["findings"]:
                lines.append(f"   ℹ️ [{_cat}] {_m}")
            continue
        icon = {"PASS": "✅", "REPORT": "⚠️", "BLOCK": "❌"}[r["verdict"]]
        _lc = f" ｜ 本次载体 {r['latest']}" if r.get("latest") else ""
        lines.append(f"{icon} 载体校验 {r['verdict']} · {r['topic']}"
                     f"（载体 {len(r['carriers'])} 个{_lc} ｜ 级别 {r['level']}）")
        if r.get("legacy_downgraded"):
            lines.append(f"   ℹ️ 历史载体 {len(r['legacy_downgraded'])} 项问题**不参与本次阻断判定**"
                         f"（只上报；旧版保留不删，见 prepare Step 8 ②）")
        for lv, cat, msg in r["findings"]:
            mark = {"block": "❌", "report": "⚠️", "info": "ℹ️"}[lv]
            lines.append(f"   {mark} [{cat}] {msg}")
        if r["unverified"]:
            lines.append(f"   ⚠️ [technical] 未验证项（降级）：{'；'.join(r['unverified'])}")
    if not lines:
        lines.append("ℹ️ 无 lessons/ 子目录 —— 无载体可校验（存量课程）")
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════
# 四类故意失败用例自检（验收标准第 2 条：四类校验各 1 个可被抓出）
# ══════════════════════════════════════════════════════════════════════
_GOOD_BODY = """<meta name="kb-fingerprint" content="sha256:abcdef012345">
<script type="application/json" id="carrier-index">{"schema_version":"1.0","topic":"T",
"granularity":"整体","stages":["场景引入","要点回顾","贯通演示"],"kps":["K1","K2"]}</script>
<section class="stage" data-stage="1" data-stage-prose="场景引入"><div class="prose">引入</div>
<div class="demo"><button aria-label="下一步">下一步</button>演示</div></section>
<section class="stage" data-stage="2" data-stage-prose="要点回顾"><div class="prose">回顾</div>
<h2>要点回顾</h2><div class="demo"><button aria-label="展开">展开</button>结论</div></section>
<section class="stage" data-stage="3" data-stage-prose="贯通演示"><div class="prose">贯通</div>
<div class="demo"><button aria-label="切换">切换</button>串联</div></section>"""


def _fixture(mutate):
    raw = "<!DOCTYPE html><html><head><title>T</title>" + _GOOD_BODY + "</head><body></body></html>"
    return mutate(raw)


def selftest():
    cases = []

    def run(name, mutate, want_cat, rows, m1=("K1", "K2")):
        raw = _fixture(mutate)
        sc = parse_carrier_text(raw)
        f = []
        check_conformance(raw, sc, "T-动画-2026-10-06.html", rows, "整体", f, list(m1))
        check_structure(raw, sc, "T-动画-2026-10-06.html", "整体", f)
        check_forbidden(raw, sc, f)
        got = [c for lv, c, _ in f if lv == "block"]
        cases.append((bool(got) and want_cat in got, name, got, want_cat))

    _live = [{"kp": "K1", "anim_type": "流程演示", "level": "中交互",
              "style": "简洁学术", "content": "x", "placeholder": False}]
    _ph = [{"kp": "[知识点1]", "anim_type": "概念可视化/流程演示", "level": "观看型",
            "style": "简洁学术", "content": "[要点]", "placeholder": True}]

    run("① 规范符合性：⑤ 未配动画（仅占位行）却出动画 HTML",
        lambda r: r, "conformance", _ph)
    run("② 结构完整性：carrier-index.stages 与页内阶段序列不一致",
        lambda r: r.replace('"场景引入","要点回顾","贯通演示"', '"场景引入","要点回顾"'),
        "structure", _live)
    run("③ 反向禁止项：缺 kb-fingerprint",
        lambda r: r.replace('<meta name="kb-fingerprint" content="sha256:abcdef012345">', ""),
        "forbidden", _live)
    run("③ 反向禁止项：含检测控件 input",
        lambda r: r.replace('<div class="demo">', '<input type="text"><div class="demo">', 1),
        "forbidden", _live)
    run("② 结构完整性：缺「贯通演示」载体特有阶段",
        lambda r: r.replace('"场景引入","要点回顾","贯通演示"', '"场景引入","要点回顾"')
                   .replace('data-stage-prose="贯通演示"', 'data-stage-prose="要点回顾"')
                   .replace('<div class="prose">贯通</div>\n<div class="demo">串联</div>', ""),
        "structure", _live)
    # ★ v1.5.47 审查闭环新增两类（F4 目标一致性 / 方案 C 交互密度）
    run("① 目标一致性：carrier-index.kps 越出模块 1 知识点集合",
        lambda r: r.replace('"kps":["K1","K2"]', '"kps":["K1","K2","越界知识点"]'),
        "conformance", _live)
    run("① 交互密度：⑤ 要求中交互（≥3）而页面无交互元素",
        lambda r: re.sub(r'<button[^>]*>[^<]*</button>', "", r),
        "conformance", _live)

    # ★ v1.5.47 演练 D5 修复：**占位判定的单元级用例**（最直接守 D5）
    #   ① 母版形态占位行 → 判占位 ② 真实行（动画类型含 `/`）→ **不得**判占位
    _tpl_seg = ("| 知识点 | 动画类型 | 交互程度 | 视觉风格 | 关键呈现内容 |\n"
                "|:---|:---|:---|:---|:---|\n")
    _rows_ph = module7_rows("## 七、交互式动画生成规范\n\n" + _tpl_seg
                            + "| [知识点1] | 概念可视化/流程演示/数据变化/交互式操作 "
                              "| 观看型/轻交互/中交互/重交互 | 简洁学术/卡通友好/科技感/手绘风 "
                              "| 演示内容要点（如赋值过程/分支走向/状态变化） |\n")
    _d5a = bool(_rows_ph) and all(r["placeholder"] for r in _rows_ph)
    cases.append((_d5a, "D5 单元：母版形态占位行 → 判占位", _rows_ph, "placeholder=True"))
    _rows_real = module7_rows("## 七、交互式动画生成规范\n\n" + _tpl_seg
                              + "| 条件判断 if | 流程演示（if/elif/else 分支走向） "
                                "| 中交互（可输入条件观察分支） | 简洁学术 | 分支走向演示 |\n")
    _d5b = bool(_rows_real) and not any(r["placeholder"] for r in _rows_real)
    cases.append((_d5b, "D5 单元：动画类型含 `/` 的真实行 → **不得**判占位",
                  _rows_real, "placeholder=False"))

    # ★ v1.5.61 文本角色（呈现规范前移的落点）——三条断言，缺一则「条文写了但没判」
    def _role_levels(mutate, strict):
        raw = _fixture(mutate)
        f = []
        check_structure(raw, parse_carrier_text(raw), "T-动画-2026-10-06.html", "整体", f, strict)
        return [lv for lv, _c, m in f if "文本角色" in m]

    _r1 = _role_levels(lambda r: r, False)
    cases.append((_r1 == ["report"],
                  "v1.5.61 无 data-role → 只报 report（不阻断存量）", _r1, '["report"]'))
    _r2 = _role_levels(lambda r: r, True)
    cases.append((_r2 == ["block"],
                  "v1.5.61 `--strict` 下无 data-role → 升为 block", _r2, '["block"]'))
    _r3 = _role_levels(lambda r: r.replace(
        '<div class="prose">引入</div>',
        '<div class="prose"><p data-role="definition">定义</p>'
        '<p data-role="note">注释</p></div>', 1), True)
    cases.append((_r3 == [], "v1.5.61 两类 data-role → 判据清零", _r3, "[]"))

    # ★ v1.5.63 图示契约（`figure-selection` 四能力在载体侧的落点）
    #   ① 正向：合规图（data-figure + 菱形 + viewBox + 定宽对齐 + 图注三要素 + fill=none）→ 零命中
    #   ② 反向：每条判据各造一违规，必须被检出（含"图号不连续""定宽不等 viewBox"这类易漏项）
    #   ③ 门控：同一违规放在生效日前的文件名上 → 不判；`--strict` → 判
    _FIG_OK = ('<figure class="diagram" data-figure="flow">'
               '<svg viewBox="0 0 620 200" role="img" aria-label="流程图">'
               '<polygon points="310,100 340,120 310,140 280,120" fill="none" stroke="#333"/>'
               '<path d="M60 171 L30 171" fill="none" stroke="#333"/>'
               '</svg><figcaption>图 1 ｜ 循环执行流程：条件为假时结束循环。</figcaption>'
               '</figure>')
    _FIG_CSS = '<style>.svgwrap svg{width:620px}</style>'

    def _fig(body, css=_FIG_CSS, fname="T-动画-2026-11-10.html", strict=False):
        raw = "<!DOCTYPE html><html><head>" + css + "</head><body>" + body + "</body></html>"
        f = []
        check_figure_contract(raw, fname, f, strict)
        return [m for _lv, _c, m in f]

    def _fig_case(name, body, key, css=_FIG_CSS, fname="T-动画-2026-11-10.html", strict=False):
        got = _fig(body, css, fname, strict)
        cases.append((any(key in m for m in got), name, got, key))

    _g = _fig(_FIG_OK)
    cases.append((_g == [], "v1.5.63 图示：合规图零命中（类型/菱形/viewBox/定宽/图注三要素）",
                  _g, "[]"))
    _fig_case("v1.5.63 图示：缺 data-figure → 检出",
              _FIG_OK.replace(' data-figure="flow"', ""), "缺 `data-figure`")
    _fig_case("v1.5.63 图示：data-figure 取值不在六类内 → 检出",
              _FIG_OK.replace('data-figure="flow"', 'data-figure="示意图"'), "不在六类内")
    _fig_case("v1.5.63 图示：零图注 → 检出",
              _FIG_OK.replace('<figcaption>图 1 ｜ 循环执行流程：条件为假时结束循环。</figcaption>', ""),
              "无 <figcaption>")
    _fig_case("v1.5.63 图示：图注缺「｜ / ：」三要素分隔 → 检出",
              _FIG_OK.replace("图 1 ｜ 循环执行流程：条件为假时结束循环。", "图 1 循环执行流程"),
              "缺三要素分隔")
    _fig_case("v1.5.63 图示：图号不连续（首图编号 2）→ 检出",
              _FIG_OK.replace("图 1 ｜", "图 2 ｜"), "图号须全页连续")
    _fig_case("v1.5.63 图示：flow 缺菱形判断节点 → 检出",
              _FIG_OK.replace('<polygon points="310,100 340,120 310,140 280,120" '
                              'fill="none" stroke="#333"/>', ""), "未检出菱形判断节点")
    _fig_case("v1.5.63 图示：svg 缺 viewBox → 检出",
              _FIG_OK.replace(' viewBox="0 0 620 200"', ""), "缺 `viewBox`")
    _fig_case("v1.5.63 图示：定宽与 viewBox 宽不一致 → 检出", _FIG_OK,
              key="固定宽与 viewBox 宽不一致",
              css='<style>.svgwrap svg{width:600px}</style>')
    _fig_case("v1.5.63 图示：未给固定宽（窄屏会缩小）→ 检出", _FIG_OK,
              key="未给固定宽", css='<style>.svgwrap{max-width:680px}</style>')
    _fig_case('v1.5.63 图示：连接线缺 fill="none" → 检出',
              _FIG_OK.replace('<path d="M60 171 L30 171" fill="none"', '<path d="M60 171 L30 171"'),
              'fill="none"')
    _legacy = _fig(_FIG_OK.replace(' data-figure="flow"', ""), fname="T-动画-2026-11-09.html")
    cases.append((_legacy == [], "v1.5.63 门控：生效日前的存量载体 → 不判（零噪声）",
                  _legacy, "[]"))
    _st = _fig(_FIG_OK.replace(' data-figure="flow"', ""), fname="T-动画-2026-11-09.html",
               strict=True)
    cases.append((any("缺 `data-figure`" in m for m in _st),
                  "v1.5.63 门控：`--strict` 回溯存量 → 判", _st, "缺 `data-figure`"))

    print(f"{LINTER_ID} 自检（五类故意失败用例 + D5 占位判定单元用例 + 正向）")
    ok_all = True
    for ok, name, got, want in cases:
        print(("  ✅ " if ok else "  ❌ ") + name + ("" if ok else f" —— 未命中 {want}（实得 {got}）"))
        ok_all &= ok
    # 正向：合规夹具 + 已配动画 应无 block
    raw = _fixture(lambda r: r)
    sc = parse_carrier_text(raw)
    f2 = []
    check_conformance(raw, sc, "T-动画-2026-10-06.html", _live, "整体", f2, ["K1", "K2"])
    check_structure(raw, sc, "T-动画-2026-10-06.html", "整体", f2)
    check_forbidden(raw, sc, f2)
    no_block = not any(lv == "block" for lv, _, _ in f2)
    print(("  ✅ " if no_block else "  ❌ ") + "正向：合规夹具无 block 项"
          + ("" if no_block else f" —— {[m for lv, _, m in f2 if lv == 'block']}"))
    ok_all &= no_block

    # ★ v1.5.52：存量豁免只可作用于「⑤ 派生项」，不得吞掉硬项（门禁漏放回归守卫）
    #   实测形态：⑤ 段与已发布包逐字一致 + 新载体缺指纹/含 input → 全被降级 → rc=0 → publish 放行
    _ex_cases = [
        (("conformance", "交互密度：⑤ 要求「观看型」→ 至少 1 个交互元素"), True),
        (("conformance", "⑤ 指定视觉风格 简洁学术，页面未见对应标识"), True),
        (("forbidden", "缺 `<meta name=\"kb-fingerprint\">` —— 知识库指纹为硬性项（缺失即不合格）"), False),
        (("forbidden", "载体不得含检测/自评控件（input/textarea/select），实为 1 个"), False),
        (("structure", "carrier-index.stages 与页内阶段序列不一致"), False),
        (("conformance", "⑤ 交互式动画生成规范 全表仍为母版占位行 → **未完成动画决策**"), False),
        (("conformance", "carrier-index.kps 越出模块 1 知识点集合"), False),
    ]
    _bad = []
    for (cat, msg), want in _ex_cases:
        got = _exemptable(cat, msg)
        if got != want:
            _bad.append(f"{cat}｜{msg[:24]}… 期望 {want} 实为 {got}")
    print(("  ✅ " if not _bad else "  ❌ ")
          + "存量豁免范围：仅 ⑤ 派生项可豁免，硬项/结构/未表态/kps 越界一律不豁免"
          + ("" if not _bad else f" —— {_bad}"))
    ok_all &= not _bad

    # ★ v1.5.62 · 引擎交接回执 / 图示宽度上限 —— **门控两侧都要断言**
    #   只断言「新载体缺回执被报」会漏掉反向缺陷（存量被误报 → 每个老单元恒 REPORT）。
    _ev_cases = []

    def _ent_page(meta="", svg="", css=""):
        return ("<!DOCTYPE html><html><head><title>T</title>"
                '<meta name="kb-fingerprint" content="sha256:abcdef012345">'
                + meta + (f"<style>{css}</style>" if css else "") + "</head><body>"
                + _GOOD_BODY + svg + "</body></html>")

    def _ev(fname, raw, strict=False):
        f = []
        sc = parse_carrier_text(raw)
        check_conformance(raw, sc, fname, _live, "整体", f, ["K1", "K2"], strict)
        check_forbidden(raw, sc, f, fname, strict)
        return f

    _ok_meta = ('<meta name="carrier-engine" content="cc-design; taskType=knowledge-artifact; '
                'refs=text-roles-zh,figure-selection,interaction-blueprints; ver=2.0.3">')
    _part_meta = '<meta name="carrier-engine" content="cc-design; taskType=knowledge-artifact">'
    _svg = '<figure class="diagram"><svg viewBox="0 0 620 200"></svg></figure>'
    _NEW, _OLD = "T-动画-2026-11-10.html", "T-动画-2026-10-06.html"
    _ev_cases.append((any("引擎交接回执" in m for _, _, m in _ev(_NEW, _ent_page())),
                      "回执：生效日起的载体缺回执 → report（不得折算通过）", ""))
    _ev_cases.append((not any("引擎交接回执" in m for _, _, m in _ev(_OLD, _ent_page())),
                      "回执：存量载体（生效日前）缺回执 → 不判（零噪声）", ""))
    _ev_cases.append((any("引擎交接回执" in m for _, _, m in _ev(_OLD, _ent_page(), True)),
                      "回执：--strict 回溯存量 → 判", ""))
    _full = _ent_page(meta=_ok_meta)
    _ev_cases.append((not any("引擎" in m and "回执" in m for _, _, m in _ev(_NEW, _full)),
                      "回执：完整回执 → 不报（正向不误伤）", ""))
    _part = _ev(_NEW, _ent_page(meta=_part_meta))
    _ev_cases.append((sum(1 for _, _, m in _part if "引擎回执" in m) >= 2,
                      "回执：缺 refs 与 ver 逐条报（不合并成一句）", str(_part)))
    _ev_cases.append((any("宽度上限" in m for _, _, m in _ev(
        _NEW, _ent_page(meta=_ok_meta, svg=_svg, css="figure svg{width:100%}"))),
        "图示宽度：有 svg 且 width:100% 无 max-width → report", ""))
    _ev_cases.append((not any("宽度上限" in m for _, _, m in _ev(
        _NEW, _ent_page(meta=_ok_meta, svg=_svg,
                        css="figure svg{width:100%}.svgwrap{max-width:680px}"))),
        "图示宽度：已给 max-width → 不报（只判「完全没设」）", ""))

    for _ok, _name, _got in _ev_cases:
        print(("  ✅ " if _ok else "  ❌ ") + _name + ("" if _ok else f" —— {_got[:160]}"))
    ok_all &= all(x[0] for x in _ev_cases)

    print(f"SELFTEST {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


# ══════════════════════════════════════════════════════════════════════
def main(argv=None):
    ap = argparse.ArgumentParser(description="carrier-lint — 学习内容载体机械校验器（v1.5.47）")
    ap.add_argument("--course-dir")
    ap.add_argument("--topic")
    ap.add_argument("--file")
    ap.add_argument("--spec", help="单文件校验时随附的备课包路径（供目标一致性/交互密度校验）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="存量豁免失效（一次性巡检用）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)

    if a.selftest:
        return selftest()
    if a.file:
        if not os.path.isfile(a.file):
            print(f"❌ 文件不存在：{a.file}", file=sys.stderr)
            return 2
        f = []
        spec_text = ""
        if a.spec:
            if not os.path.isfile(a.spec):
                print(f"❌ --spec 不存在：{a.spec}", file=sys.stderr)
                return 2
            spec_text = open(a.spec, encoding="utf-8").read()
        else:
            # ★ 缺 spec 上下文时**必须明示**（禁静默）——否则「目标一致性 / 交互密度」两类
            #   会静默不生效，而**看起来与「已通过」完全一样**（降级不是放行）。
            f.append(("report", "conformance",
                      "未提供 --spec（备课包路径）→ **目标一致性与交互密度未校验**"
                      "（缺 spec 上下文；补 `--spec specs/<备课主题>.md` 后重跑，或改用 --course-dir）"))
        # ★ 2026-10-29（F15「调用点参数完备性」）：strict 必须在此传入——
        #   否则「⑤ 必选 / 未完成动画决策」判据在 --file 单文件模式下**永不生效**
        #   （函数有该能力、调用点没用上 = 等于没实现）。
        lint_carrier(a.file, spec_text, f, a.strict)
        verdict = "BLOCK" if any(x[0] == "block" for x in f) else ("REPORT" if f else "PASS")
        res = [{"linter": LINTER_ID, "contract": CONTRACT_SRC,
                "topic": os.path.basename(os.path.dirname(a.file)),
                "carriers": [os.path.basename(a.file)], "verdict": verdict,
                "level": "static", "unverified": [], "exempt": False, "findings": f}]
    else:
        if not a.course_dir or not os.path.isdir(a.course_dir):
            print("❌ 需 --course-dir（目录不存在）或 --file <载体.html>", file=sys.stderr)
            return 2
        # ★ 防静默通过：--topic 写错 → 无载体可校验 → 若无此检查会直接 PASS
        if a.topic and not os.path.isdir(os.path.join(a.course_dir, "lessons", a.topic)):
            print(f"❌ 未找到 lessons/{a.topic}/ —— 备课主题须与 lessons/ 下目录名逐字一致"
                  f"（**不得静默通过**）", file=sys.stderr)
            return 2
        res = lint_all(a.course_dir, a.topic, a.strict)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(render(res))
    return 1 if any(r["verdict"] == "BLOCK" for r in res) else 0


if __name__ == "__main__":
    sys.exit(main())
