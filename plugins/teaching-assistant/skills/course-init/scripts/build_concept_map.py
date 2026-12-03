#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""概念图谱生成器：从 kb/knowledge-base.md **确定性派生** concept-map.md + concept-map.html。

为什么要有它（v1.5.74）：图谱此前由 Agent 手写，与知识库是两份手抄本，改一处不同步即漂移；
且 mermaid 在学生端/离线环境无渲染器（全包无 mermaid 依赖），图谱等于一段不可读代码。
本脚本让「知识库 → 图谱」成为单向派生，并输出自包含 HTML 可视化（零外部依赖、离线可开）。

用法:
  python3 build_concept_map.py <course_dir>              # 校验通过后生成 md + html（三视图）
  python3 build_concept_map.py <course_dir> --check      # 只校验，不写文件（rc=0 通过 / rc=1 阻断）
  python3 build_concept_map.py <course_dir> --md-only    # 只生成 concept-map.md
  python3 build_concept_map.py <course_dir> --view tree  # html 只含指定视图（network|tree|cluster；默认 all）

`--check` 输出可直接作为建课 Step 6 的凭据：知识点数 / 依赖边数 / 层数 / 入口数 / 树形引用数。

四条断言（--check 与生成前均执行，任一不过即不写文件）:
  ① 知识点名全库唯一（去空格比对）——重名会让学习端匹配到错误条目
  ② 前置依赖只引用库内已出现的知识点全称（引用不存在 = 按名查不到、静默失效）
  ③ 前置依赖必须前向（同章前文 或 前面章节）——保证可拓扑、学生按序可学
  ④ 无环（冗余但独立断言：前向已蕴含无环，避免判据改错时静默放行）

读侧契约见 course-schema「知识库列契约」：按**列名**定位，5 列旧表（无「一句话说明」）与 6 列新表同解析。
"""
import json
import os
import re
import sys

KB_REL = os.path.join("kb", "knowledge-base.md")
CM_REL = os.path.join("kb", "concept-map.md")
HTML_REL = os.path.join("kb", "concept-map.html")
FENCE = "`" * 3

LEVELS = ("初级", "中级", "高级")


# ---------- 解析（与 learning-calendar.py / 三处读侧逐字同源） ----------

def read(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return default


def split_cells(line):
    return [c.strip() for c in line.strip("|").split("|")]


def is_sep_row(cells):
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells)


def is_header_row(cells, nxt_line):
    """表头判据：含「知识点」列名 **且** 下一行为分隔行。数据行永不判表头。"""
    if not any("知识点" in c for c in cells):
        return False
    return nxt_line is not None and is_sep_row(split_cells(nxt_line))


def parse_kb(kb_md):
    """知识库 → (课程名, [{order,name,summary,level,deps,related,video,chapter}])"""
    course = ""
    for line in kb_md.splitlines():
        if line.startswith("# "):
            course = re.sub(r"\s*知识库\s*$", "", line[2:].strip())
            break

    kps, header, chapter = [], None, ""
    lines = kb_md.splitlines()
    for idx, line in enumerate(lines):
        if line.startswith("## "):
            m = re.match(r"##\s*知识域\s*[：:]\s*(.+)$", line)
            chapter = m.group(1).strip() if m else ""
            header = None
            continue
        if not chapter or not line.startswith("|"):
            continue
        cells = split_cells(line)
        nxt = lines[idx + 1] if idx + 1 < len(lines) else None
        if is_header_row(cells, nxt):
            header = cells
            continue
        if is_sep_row(cells) or not header:
            continue

        def col(*names):
            for i, h in enumerate(header):
                if any(n in h for n in names):
                    return cells[i].strip() if i < len(cells) else ""
            return ""

        name = col("知识点")
        if not name or name.startswith("-"):
            continue
        level = col("难度") or "初级"
        if level not in LEVELS:
            level = "初级"
        raw_deps = col("前置依赖")
        deps = [] if raw_deps in ("—", "-", "") else [d.strip() for d in re.split(r"[、,，]", raw_deps) if d.strip()]
        kps.append({
            "order": len(kps),
            "name": name,
            "summary": col("一句话说明", "说明"),
            "level": level,
            "deps": deps,
            "related": col("关联", "易混"),
            "video": col("视频链接", "视频"),
            "chapter": chapter,
        })
    return course, kps


# ---------- 校验 ----------

def validate(kps):
    """四条断言 → (errors, warnings)"""
    errors, warnings = [], []
    seen = {}
    for k in kps:
        key = k["name"].replace(" ", "")
        if key in seen:
            errors.append("① 知识点重名：「%s」（第 %d 与第 %d 条）——重名会让学习端匹配到错误条目"
                          % (k["name"], seen[key]["order"] + 1, k["order"] + 1))
        # 保留首个（与学习端「取首个」口径一致）
        seen.setdefault(key, k)
    for k in kps:
        for d in k["deps"]:
            key = d.replace(" ", "")
            if key not in seen:
                errors.append("② 前置引用不存在：「%s」← 「%s」——学生端按名查不到，静默失效" % (k["name"], d))
            elif seen[key]["order"] >= k["order"]:
                errors.append("③ 前置非前向：「%s」← 「%s」——必须引用同章前文或前面章节" % (k["name"], d))
    # ④ 环检测：仅在 ①②③ 均无问题时才有意义（重名/断链会让拓扑长度天然不符，避免误报成「有环」）
    if not errors and topo_len(kps) != len(kps):
        errors.append("④ 前置依赖存在环，无法拓扑排序（图谱与学习日历均不可用）")
    if not kps:
        errors.append("知识库未解析到任何知识点（确认小节标题为「## 知识域：<章名>」且表头含「知识点」列）")
    for k in kps:
        if not k["summary"]:
            warnings.append("「%s」缺「一句话说明」（可选列，建议补：首次引入概念时无权威短定义可引）" % k["name"])
    return errors, warnings


def topo_len(kps):
    """Kahn 拓扑（用于环检测，不依赖前向假设）"""
    id2k = {k["name"].replace(" ", ""): k for k in kps}
    indeg = {n: 0 for n in id2k}
    out = {n: [] for n in id2k}
    for k in kps:
        n = k["name"].replace(" ", "")
        for d in k["deps"]:
            dk = d.replace(" ", "")
            if dk in id2k:
                out[dk].append(n)
                indeg[n] += 1
    queue = [n for n, v in indeg.items() if v == 0]
    done = 0
    while queue:
        n = queue.pop()
        done += 1
        for m in out[n]:
            indeg[m] -= 1
            if indeg[m] == 0:
                queue.append(m)
    return done


def layers_of(kps):
    """最长路径分层：L1 = 无前置；L(n) = 1 + max(前置层)。文档序 + 前向 → 一遍即可"""
    level = {}
    for k in kps:
        level[k["name"]] = 1 + max([level.get(d, 0) for d in k["deps"]], default=0)
    return level


def rel_type(k, indeg, outdeg):
    if indeg.get(k["name"], 0) == 0:
        return "根概念"
    if indeg.get(k["name"], 0) >= 2:
        return "汇聚依赖"
    if outdeg.get(k["name"], 0) == 0:
        return "终点概念"
    return "顺序依赖"


def build_graph(kps):
    """→ 图模型（nodes 带 level/入度/出度/preds/succs，edges 去重）"""
    level = layers_of(kps)
    name2kp = {k["name"]: k for k in kps}
    indeg = {k["name"]: 0 for k in kps}
    outdeg = {k["name"]: 0 for k in kps}
    succs = {k["name"]: [] for k in kps}
    preds = {k["name"]: [] for k in kps}
    edges = []
    for k in kps:
        for d in k["deps"]:
            if d in name2kp and d not in preds[k["name"]]:
                preds[k["name"]].append(d)
                succs[d].append(k["name"])
                indeg[k["name"]] += 1
                outdeg[d] += 1
                edges.append((d, k["name"]))
    nodes = []
    for k in kps:
        nodes.append({
            "name": k["name"],
            "summary": k["summary"],
            "level": level[k["name"]],
            "chapter": k["chapter"],
            "difficulty": k["level"],
            "indeg": indeg[k["name"]],
            "outdeg": outdeg[k["name"]],
            "preds": preds[k["name"]],
            "succs": succs[k["name"]],
            "related": k["related"],
            "video": k["video"],
            "rel": rel_type(k, indeg, outdeg),
        })
    return nodes, edges, level


# ---------- Markdown ----------

def render_md(course, nodes, edges, level):
    n_layer = max(level.values()) if level else 0
    entries = [n["name"] for n in nodes if n["indeg"] == 0]
    order = topo_order(nodes)
    out = []
    out.append("# %s 概念图谱" % (course or "课程"))
    out.append("")
    out.append("> 本文件由 `build_concept_map.py` 从 `kb/knowledge-base.md` **确定性派生**——**勿手工编辑**，改知识库后重跑脚本。")
    out.append("> 可视化版：同目录 `concept-map.html`（自包含、离线可开、点击节点高亮前置/后续）。")
    out.append("> 用途：explain 展示概念位置、复习推荐关联、报告推导下一步学习（`## 学习路径建议` 的排序行被报告脚本直接解析，勿改格式）。")
    out.append("")
    out.append("## 图谱总览")
    out.append("")
    out.append("- **节点**：%d 个 ｜ **依赖边**：%d 条 ｜ **层级**：%d 层 ｜ **入口知识点**：%d 个"
               % (len(nodes), len(edges), n_layer, len(entries)))
    out.append("")
    out.append("| 层级 | 知识点 | 一句话说明 | 难度 | 入度 | 出度 | 关系类型 |")
    out.append("|---|---|---|---|---|---|---|")
    for n in sorted(nodes, key=lambda x: (x["level"], x["name"])):
        out.append("| L%d | %s | %s | %s | %d | %d | %s |" % (
            n["level"], n["name"], n["summary"] or "—", n["difficulty"],
            n["indeg"], n["outdeg"], n["rel"]))
    out.append("")
    out.append("## 依赖网络")
    out.append("")
    out.append(FENCE + "mermaid")
    out.append("graph TD")
    name2node = {n["name"]: n for n in nodes}
    for i, n in enumerate(nodes, 1):
        out.append('  K%d["%s"]' % (i, n["name"].replace('"', "#quot;")))
    for i, n in enumerate(nodes, 1):
        for s in n["succs"]:
            j = [x["name"] for x in nodes].index(s) + 1
            out.append("  K%d --> K%d" % (i, j))
    out.append(FENCE)
    out.append("")
    out.append("> 节点 ID 按知识库出现顺序编号；节点文本用双引号包裹（名称含空格/斜杠时必须，否则 mermaid 解析失败）。")
    out.append("")
    out.append("## 学习路径建议")
    out.append("")
    out.append("- **入口知识点**（无前置依赖，可先学）：%s" % ("、".join(entries) if entries else "—"))
    out.append("- **推荐顺序**：%s" % " → ".join(order))
    out.append("")
    out.append("## 节点详情")
    out.append("")
    out.append("| 知识点 | 所属章 | 前置 | 后续 | 易混 |")
    out.append("|---|---|---|---|---|")
    for n in nodes:
        out.append("| %s | %s | %s | %s | %s |" % (
            n["name"], n["chapter"] or "—",
            "、".join(n["preds"]) or "—",
            "、".join(n["succs"]) or "—",
            n["related"] or "—"))
    out.append("")
    return "\n".join(out)


def topo_order(nodes):
    """按前置依赖拓扑序给出推荐学习顺序（同层保持知识库原序）"""
    done, order = set(), []
    remain = list(nodes)
    while remain:
        progressed = False
        for n in list(remain):
            if all(p in done for p in n["preds"]):
                order.append(n["name"])
                done.add(n["name"])
                remain.remove(n)
                progressed = True
        if not progressed:  # 环保护（validate 已阻断，此处仅兜底不挂死）
            order.extend(n["name"] for n in remain)
            break
    return order


# ---------- HTML ----------

NODE_W, NODE_H, GAP_X, GAP_Y = 176, 56, 56, 34
PAD_X, PAD_Y = 78, 72
LAYER_LABEL_X = 66   # 左侧层标尺列（右对齐），与节点行垂直居中，避免与卡片重叠
PER_ROW = 999    # 同层**不折行**：折行会让跨层连线穿过中间行节点（实测视觉歧义远大于横向滚动）
FIT_MAX = 1200   # 内容宽 ≤ 此值 → 按容器等比适应；超过 → 默认适应宽度 + 可切 1:1 原尺寸横滑


def vlen(s):
    """视觉宽度：中文/全角按 1，其余按 0.55"""
    return sum(1.0 if ord(ch) > 0x2E80 else 0.55 for ch in s or "")


def wrap(name, limit):
    """超长名称折两行（不在 SVG 里用省略号——名称必须完整可读）"""
    if vlen(name) <= limit:
        return [name]
    out, buf, w = [], "", 0.0
    for ch in name:
        cw = 1.0 if ord(ch) > 0x2E80 else 0.55
        if w + cw > limit:
            out.append(buf)
            buf, w = ch, cw
        else:
            buf += ch
            w += cw
    if buf:
        out.append(buf)
    return out[:3]


def layout(nodes, level):
    """纵向分层（层自上而下逐层加深依赖），同层超过 PER_ROW 个则折行并整行居中。"""
    order = [n["name"] for n in nodes]
    cols = {}
    for n in nodes:
        cols.setdefault(n["level"], []).append(n)
    for L in cols:
        cols[L].sort(key=lambda x: order.index(x["name"]))
    rows_by_layer = {}
    for L, v in cols.items():
        rows_by_layer[L] = [v[i:i + PER_ROW] for i in range(0, len(v), PER_ROW)]
    max_row = max((len(r) for rows in rows_by_layer.values() for r in rows), default=1)
    content_w = max_row * NODE_W + (max_row - 1) * GAP_X
    width = PAD_X * 2 + content_w
    pos, layer_top, y = {}, {}, PAD_Y
    for L in sorted(rows_by_layer):
        layer_top[L] = y
        for row in rows_by_layer[L]:
            row_w = len(row) * NODE_W + (len(row) - 1) * GAP_X
            x0 = PAD_X + (content_w - row_w) / 2.0
            for i, n in enumerate(row):
                pos[n["name"]] = (x0 + i * (NODE_W + GAP_X), y)
            y += NODE_H + GAP_Y
    height = y - GAP_Y + PAD_Y
    return pos, width, height, rows_by_layer, layer_top


FILL = {"根概念": ("#FAECE7", "#B23A2F", "#7A2A20"),
        "汇聚依赖": ("#EAF3DE", "#3B6D11", "#27500A"),
        "顺序依赖": ("#E6F1FB", "#185FA5", "#0C447C"),
        "终点概念": ("#F1EFE8", "#5F5E5A", "#2C2C2A")}


def render_svg(nodes, edges, level):
    pos, width, height, rows_by_layer, layer_top = layout(nodes, level)
    style = "width:100%%;height:auto;max-width:%dpx" % width
    p = []
    p.append('<svg id="graph" viewBox="0 0 %d %d" style="%s" role="img" '
             'aria-label="概念依赖图谱：%d 个知识点、%d 条依赖关系" '
             'xmlns="http://www.w3.org/2000/svg">' % (width, height, style, len(nodes), len(edges)))
    p.append('<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
             'orient="auto-start-reverse"><path d="M1 1L8 5L1 9" fill="none" stroke="#8A8A82" '
             'stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></marker></defs>')
    # 层标尺（左侧独立列，与节点行垂直居中）
    for L in sorted(rows_by_layer):
        cnt = sum(len(r) for r in rows_by_layer[L])
        p.append('<text class="layer" x="%d" y="%.0f" text-anchor="end">L%d · %d</text>'
                 % (LAYER_LABEL_X, layer_top[L] + NODE_H / 2.0, L, cnt))
    # 边（纵向：由前置底边中点到后续顶边中点；跨 ≥3 层用虚线，避免远距离依赖抢视觉）
    for a, b in edges:
        x1, y1 = pos[a]
        x2, y2 = pos[b]
        sx, sy = x1 + NODE_W / 2.0, y1 + NODE_H
        ex, ey = x2 + NODE_W / 2.0, y2
        my = (sy + ey) / 2.0
        span = (level[b] - level[a]) if (a in level and b in level) else 1
        dash = ' stroke-dasharray="5 4" stroke="#CFCCC2"' if span >= 3 else ' stroke="#B9B6AC"'
        p.append('<path class="edge" data-a="%s" data-b="%s" d="M%.1f %.1f C%.1f %.1f %.1f %.1f %.1f %.1f" '
                 'fill="none"%s stroke-width="1.2" marker-end="url(#ah)"/>'
                 % (esc(a), esc(b), sx, sy, sx, my, ex, my, ex, ey - 3, dash))
    # 节点
    for n in nodes:
        x, y = pos[n["name"]]
        fill, stroke, ink = FILL[n["rel"]]
        lines = wrap(n["name"], 12)
        p.append('<g class="node" data-id="%s" tabindex="0" role="button" aria-label="%s">' % (esc(n["name"]), esc(n["name"])))
        p.append('<rect x="%.0f" y="%.0f" width="%d" height="%d" rx="9" fill="%s" stroke="%s" stroke-width="0.9"/>'
                 % (x, y, NODE_W, NODE_H, fill, stroke))
        if len(lines) == 1:
            p.append('<text class="nm" x="%.0f" y="%.0f" fill="%s">%s</text>'
                     % (x + NODE_W / 2, y + NODE_H / 2, ink, esc(lines[0])))
        else:
            for i, ln in enumerate(lines):
                p.append('<text class="nm sm" x="%.0f" y="%.0f" fill="%s">%s</text>'
                         % (x + NODE_W / 2, y + 20 + i * 15, ink, esc(ln)))
        p.append("</g>")
    p.append("</svg>")
    return "".join(p), width, height


def esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")



def _json_for_script(obj):
    """JSON 内嵌到 <script> 时转义 `</`，避免提前闭合标签"""
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


VIEW_LABEL = {"network": "网络图", "tree": "树形图", "cluster": "分类视图"}


def render_html(course, nodes, edges, level, views=("network", "tree", "cluster")):
    """三视图单文件：网络图（SVG，Python 排版）/ 树形图 / 分类视图（JS 惰性构建）"""
    svg, w, h = render_svg(nodes, edges, level)
    entries = sum(1 for n in nodes if n["indeg"] == 0)

    data = {
        "order": [n["name"] for n in nodes],
        "n": [{
            "i": n["name"],
            "m": n["summary"] or "",
            "c": n["chapter"] or "",
            "l": n["level"],
            "d": n["difficulty"],
            "k": n["rel"],
            "p": n["preds"],
            "s": n["succs"],
            "r": n["related"] or "",
            "x": n["indeg"],
            "y": n["outdeg"],
        } for n in nodes],
    }

    rows = []
    for n in sorted(nodes, key=lambda x: (x["level"], x["name"])):
        rows.append(
            "<tr><td>L%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                n["level"], esc(n["name"]), esc(n["summary"] or "—"), esc(n["chapter"] or "—"),
                esc("、".join(n["preds"]) or "—"), esc("、".join(n["succs"]) or "—")))

    first = views[0]
    tabs = "".join(
        '<button class="tab" role="tab" type="button" data-view="%s" aria-selected="%s">%s</button>'
        % (v, "true" if v == first else "false", VIEW_LABEL[v]) for v in views)

    sec = {}
    if "network" in views:
        sec["network"] = ("""
<section class="view" id="view-network" role="tabpanel">
<ul class="legend">
<li><i class="r"></i>根概念（无前置）</li>
<li><i class="h"></i>汇聚依赖（前置 ≥2）</li>
<li><i class="s"></i>顺序依赖</li>
<li><i class="e"></i>终点概念（无后续）</li>
<li><i class="dash"></i>跨 ≥3 层依赖（虚线）</li>
</ul>
<div class="panel">
<div class="toolbar">
<button id="zoom" type="button" aria-pressed="false">原始尺寸 1:1</button>
<span id="zhint"></span>
</div>
__SVG__
</div>
<div class="hint">自上而下逐层加深依赖（L1 = 入口层），同层并列、不折行；箭头由前置指向后续。图谱比屏幕宽时点「原始尺寸」可读清文字并横向查看。</div>
</section>
""")
    if "tree" in views:
        sec["tree"] = ("""
<section class="view" id="view-tree" role="tabpanel" hidden>
<div class="toolbar">
<button class="btn" id="expandAll" type="button">全部展开</button>
<button class="btn" id="collapseAll" type="button">折叠到 3 层</button>
<span class="hint inline">按主前置逐层展开；某概念另有其它前置时，在那些父节点下显示为 <b>↪ 引用</b>（不重复展开），点击可跳回其真实位置。</span>
</div>
<div class="panel" id="tree-root"></div>
</section>
""")
    if "cluster" in views:
        sec["cluster"] = ("""
<section class="view" id="view-cluster" role="tabpanel" hidden>
<div class="toolbar">
<span class="seg" role="group" aria-label="分组方式">
<button class="on" type="button" data-group="chapter">按章</button>
<button type="button" data-group="level">按层级</button>
</span>
<span class="hint inline">卡片含层级与难度徽标；点击查看详情与前置/后续。</span>
</div>
<div id="cluster-root"></div>
</section>
""")

    tpl = HTML_TPL
    for k, v in {
        "__COURSE__": esc(course or "课程"),
        "__N__": str(len(nodes)),
        "__E__": str(len(edges)),
        "__L__": str(max(level.values()) if level else 0),
        "__ENTRY__": str(entries),
        "__TABS__": tabs,
        "__SEC_NETWORK__": sec.get("network", ""),
        "__SEC_TREE__": sec.get("tree", ""),
        "__SEC_CLUSTER__": sec.get("cluster", ""),
        "__SVG__": svg,
        "__WPX__": str(w),
        "__ROWS__": "".join(rows),
        "__DATA__": _json_for_script(data),
    }.items():
        tpl = tpl.replace(k, v)
    return tpl


HTML_TPL = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__COURSE__ · 概念图谱</title>
<style>
:root{--paper:#F7F5F0;--card:#FFFFFF;--ink:#22221F;--ink2:#5F5E5A;--line:#D9D5CB;
--blue:#1F3A5F;--red:#B23A2F;--green:#2E6B4F;--radius:10px}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);
font-family:"Noto Sans SC","PingFang SC","Hiragino Sans GB","Microsoft YaHei",system-ui,sans-serif;
font-size:14px;line-height:1.65}
header{padding:28px 32px 0}
h1{margin:0 0 6px;font-size:20px;font-weight:500;letter-spacing:.02em;color:var(--blue)}
.sub{color:var(--ink2);font-size:13px}
.stats{display:flex;flex-wrap:wrap;gap:10px;margin:16px 0 0;padding:0;list-style:none}
.stats li{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
padding:8px 14px;font-size:13px;color:var(--ink2)}
.stats b{color:var(--blue);font-weight:500;font-size:16px;margin-right:2px}
.tabs{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:18px 32px 0}
.tab{font:inherit;font-size:13px;padding:7px 16px;border:1px solid var(--line);background:var(--card);
border-radius:9px;color:var(--ink2);cursor:pointer}
.tab:hover{border-color:var(--blue);color:var(--blue)}
.tab[aria-selected="true"]{background:var(--blue);border-color:var(--blue);color:#fff}
.tab:focus-visible{outline:2px solid var(--red);outline-offset:2px}
.grow{flex:1 1 auto}
#q{font:inherit;font-size:13px;padding:7px 12px;border:1px solid var(--line);border-radius:9px;
background:var(--card);min-width:190px;color:var(--ink)}
#q:focus{outline:none;border-color:var(--blue)}
.qhint{font-size:12px;color:var(--red);min-width:64px}
section{padding:20px 32px 0}
.panel{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px 20px;
overflow:auto;max-height:78vh}
.panel > svg{display:block;margin:0 auto}
.toolbar{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:0 0 12px}
.btn,#zoom{font:inherit;font-size:12.5px;color:var(--blue);background:#FBFAF7;border:1px solid var(--line);
border-radius:8px;padding:5px 12px;cursor:pointer}
.btn:hover,#zoom:hover{border-color:var(--blue)}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden;background:#FBFAF7}
.seg button{font:inherit;font-size:12.5px;padding:5px 14px;border:0;background:transparent;
color:var(--ink2);cursor:pointer}
.seg button.on{background:var(--blue);color:#fff}
#zhint{font-size:12px;color:var(--red)}
.panel.actual svg{width:__WPX__px!important;height:auto!important;max-width:none!important}
.legend{display:flex;flex-wrap:wrap;gap:18px;margin:0 0 12px;padding:0;list-style:none;font-size:12px;color:var(--ink2)}
.legend i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:6px;
vertical-align:-1px;border:1px solid}
.legend .r{background:#FAECE7;border-color:#B23A2F}
.legend .h{background:#EAF3DE;border-color:#3B6D11}
.legend .s{background:#E6F1FB;border-color:#185FA5}
.legend .e{background:#F1EFE8;border-color:#5F5E5A}
.legend .dash{background:#fff;border-color:#CFCCC2;border-style:dashed}
.hint{font-size:12px;color:#8A8880;margin:10px 0 0}
.hint.inline{margin:0}
svg text{font-family:inherit}
.layer{font-size:12px;fill:#8A8880;dominant-baseline:central}
.node{cursor:pointer}
.node rect{transition:opacity .15s}
.nm{font-size:13px;text-anchor:middle;dominant-baseline:central;pointer-events:none}
.nm.sm{font-size:12.5px;dominant-baseline:auto}
.node:hover rect{stroke-width:2}
.node:focus{outline:none}
.node:focus rect{stroke-width:2.4}
.dim{opacity:.18}
.hl-pre rect{stroke:#B23A2F;stroke-width:2.4}
.hl-suc rect{stroke:#2E6B4F;stroke-width:2.4}
.hl-self rect{stroke:#1F3A5F;stroke-width:3}
.tree,.tree ul{list-style:none;margin:0}
.tree{padding:2px 0 2px 2px}
.tree ul{padding-left:24px;margin-left:9px;border-left:1px dashed var(--line)}
.tree li{padding:3px 0}
.tnode{display:inline-flex;align-items:center;gap:9px;padding:7px 12px;border:1px solid var(--line);
border-radius:9px;background:var(--card);cursor:pointer;max-width:660px;flex-wrap:wrap}
.tnode:hover{border-color:var(--blue)}
.tnode:focus-visible{outline:2px solid var(--red);outline-offset:2px}
.tnode.root{background:#FAECE7;border-color:#E8C4BB}
.tnode.join{background:#EAF3DE;border-color:#C7DCB0}
.tnode.ref{background:#F7F5F0;border:1px dashed #CFCCC2;cursor:pointer}
.tname{font-weight:500;color:var(--blue);font-size:13.5px}
.tnode.ref .tname{color:var(--ink2);font-weight:400}
.tmeta{font-size:11.5px;color:#8A8880}
.tbadge{font-size:11px;padding:0 7px;border-radius:99px;border:1px solid var(--line);color:var(--ink2);
background:#fff;line-height:1.6}
.twist{width:20px;height:20px;border:1px solid var(--line);border-radius:5px;background:#fff;
cursor:pointer;font-size:11px;line-height:1;color:var(--ink2);padding:0;flex:0 0 auto}
.twist:focus-visible{outline:2px solid var(--red);outline-offset:1px}
li.collapsed > ul{display:none}
li.collapsed > .tnode .twist{color:var(--blue)}
.dimx{opacity:.28}
.tnode.hlp{border-color:#B23A2F;background:#FAECE7}
.tnode.hls{border-color:#2E6B4F;background:#EAF3DE}
.tnode.hlme{outline:2px solid var(--blue);outline-offset:1px}
.grp{margin:0 0 24px}
.grpttl{font-size:14px;font-weight:500;color:var(--blue);margin:0 0 10px;
border-bottom:1px solid var(--line);padding-bottom:6px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(252px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:11px;padding:12px 14px;
cursor:pointer}
.card:hover{border-color:var(--blue)}
.card:focus-visible{outline:2px solid var(--red);outline-offset:2px}
.ct{display:flex;align-items:center;gap:8px;margin-bottom:6px;flex-wrap:wrap}
.cn{font-weight:500;color:var(--blue);font-size:13.5px}
.cs{font-size:12.5px;color:var(--ink2);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;
overflow:hidden}
.cf{font-size:11.5px;color:#8A8880;margin-top:8px}
.card.hit{outline:2px solid var(--red);outline-offset:1px}
.card.hlp{border-color:#B23A2F}
.card.hls{border-color:#2E6B4F}
.card.hlme{outline:2px solid var(--blue);outline-offset:1px}
#drawer{position:fixed;inset:0;background:rgba(34,34,31,.26);display:flex;justify-content:flex-end;z-index:60}
#drawer[hidden]{display:none}
.dpanel{background:var(--card);width:min(430px,94vw);height:100%;overflow:auto;padding:20px 24px;
border-left:1px solid var(--line)}
.dhead{display:flex;align-items:flex-start;gap:12px;margin-bottom:4px}
.dhead h2{margin:0;font-size:16px;font-weight:500;color:var(--blue);flex:1;line-height:1.45}
#dclose{font:inherit;font-size:15px;line-height:1;color:var(--ink2);background:#FBFAF7;
border:1px solid var(--line);border-radius:8px;width:28px;height:28px;cursor:pointer;flex:0 0 auto}
#dclose:hover{border-color:var(--blue);color:var(--blue)}
.dmeta{display:flex;flex-wrap:wrap;gap:7px;margin:10px 0 14px}
.dsum{font-size:13px;color:var(--ink);background:#FBFAF7;border:1px solid var(--line);
border-radius:10px;padding:10px 12px;margin:0 0 16px}
.dsec{margin:0 0 14px}
.dsec h3{margin:0 0 6px;font-size:12.5px;font-weight:500;color:var(--ink2)}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chip{font-size:12px;padding:2px 9px;border:1px solid var(--line);border-radius:99px;
background:#fff;color:var(--blue);cursor:pointer}
.chip:hover{border-color:var(--blue)}
.chip.none{color:#8A8880;cursor:default;border-style:dashed}
table{width:100%;border-collapse:collapse;font-size:13px;background:var(--card)}
caption{text-align:left;font-size:13px;color:var(--ink2);padding:0 0 8px}
th,td{border-bottom:1px solid var(--line);padding:8px 10px;text-align:left;vertical-align:top}
th{font-weight:500;color:var(--ink2);background:#FBFAF7;white-space:nowrap}
footer{padding:18px 32px 32px;font-size:12px;color:#8A8880}
@media (max-width:760px){header,section,footer,.tabs{padding-left:16px;padding-right:16px}
h1{font-size:17px}.panel{max-height:none}#q{min-width:0;flex:1 1 120px}.grow{display:none}}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
@media print{
 .tabs,footer,#drawer,.toolbar,#zhint,.qhint{display:none!important}
 .view[hidden]{display:none!important}
 li.collapsed > ul{display:block!important}
 .panel{max-height:none;border:none;padding:0;overflow:visible}
 .tnode,.card{break-inside:avoid}
 body{background:#fff}
 section{padding:8px 0}
}
</style>
</head>
<body>
<header>
<h1>__COURSE__ · 概念图谱</h1>
<div class="sub">由 <code>kb/knowledge-base.md</code> 确定性派生 · 与知识库逐条一致 · 三种视图共享同一份数据</div>
<ul class="stats">
<li><b>__N__</b>知识点</li>
<li><b>__E__</b>依赖边</li>
<li><b>__L__</b>层级</li>
<li><b>__ENTRY__</b>入口概念</li>
</ul>
</header>

<nav class="tabs" role="tablist" aria-label="图谱视图">
__TABS__
<span class="grow"></span>
<input id="q" type="search" placeholder="搜索知识点 / 说明 / 章…" aria-label="搜索知识点">
<span class="qhint" id="qhint"></span>
</nav>

__SEC_NETWORK__
__SEC_TREE__
__SEC_CLUSTER__

<section>
<table>
<caption>概念清单（与知识库同序同源，可直接核对）</caption>
<thead><tr><th>层级</th><th>知识点</th><th>一句话说明</th><th>所属章</th><th>前置</th><th>后续</th></tr></thead>
<tbody>__ROWS__</tbody>
</table>
</section>

<footer>生成器：<code>course-init/scripts/build_concept_map.py</code> ｜ 本文件为只读快照，随课程包分发；学生端不重建。视图偏好与 <code>#view=</code> 均可直接改地址栏复现。</footer>

<div id="drawer" role="dialog" aria-modal="true" aria-labelledby="dtitle" hidden>
<div class="dpanel">
<div class="dhead"><h2 id="dtitle"></h2><button id="dclose" type="button" aria-label="关闭">×</button></div>
<div class="dmeta" id="dmeta"></div>
<p class="dsum" id="dsum"></p>
<div class="dsec"><h3>前置（学它之前应掌握）</h3><div class="chips" id="dpre"></div></div>
<div class="dsec"><h3>后续（以它为前置）</h3><div class="chips" id="dsuc"></div></div>
<div class="dsec"><h3>关联 / 易混</h3><div class="chips" id="drel"></div></div>
</div>
</div>

<script id="graph-data" type="application/json">__DATA__</script>
<script>
(function () {
  var G = JSON.parse(document.getElementById("graph-data").textContent);
  var byId = {};
  G.order.forEach(function (k) { byId[k] = null; });
  G.n.forEach(function (n) { byId[n.i] = n; });
  var ORDER = G.order;

  var STORE_KEY = "kb-graph-view";
  var curView = null, curGroup = "chapter", activeId = null;
  var treeBuilt = false, clusterBuilt = {};

  function escHtml(s) {
    return (s == null ? "" : String(s)).replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function closure(id, dir) {
    var seen = {}, queue = [id];
    while (queue.length) {
      var cur = queue.shift();
      var n = byId[cur];
      if (!n) { continue; }
      (dir === "up" ? n.p : n.s).forEach(function (x) {
        if (!seen[x]) { seen[x] = 1; queue.push(x); }
      });
    }
    delete seen[id];
    return seen;
  }

  function viewHost(name) { return document.getElementById("view-" + name); }

  function showView(name, mem) {
    var host = viewHost(name);
    if (!host) {
      var first = document.querySelector(".view");
      if (!first) { return; }
      name = first.id.replace("view-", "");
      host = first;
    }
    curView = name;
    ["network", "tree", "cluster"].forEach(function (v) {
      var el = viewHost(v);
      if (el) { el.hidden = (v !== name); }
    });
    Array.prototype.forEach.call(document.querySelectorAll(".tab"), function (b) {
      b.setAttribute("aria-selected", b.getAttribute("data-view") === name ? "true" : "false");
    });
    if (name === "tree") { buildTree(); }
    if (name === "cluster") { buildCluster(curGroup); }
    if (mem !== false) {
      try { localStorage.setItem(STORE_KEY, name); } catch (e) { }
      if (history.replaceState) { history.replaceState(null, "", "#view=" + name); }
    }
    if (name === "network" && typeof hintZoom === "function") { hintZoom(); }
    if (activeId) { highlight(activeId); }
    var q = document.getElementById("q");
    if (q && q.value) { doSearch(q.value); }
  }

  Array.prototype.forEach.call(document.querySelectorAll(".tab"), function (btn) {
    btn.addEventListener("click", function () { showView(btn.getAttribute("data-view")); });
  });
  var tablist = document.querySelector(".tabs");
  if (tablist) {
    tablist.addEventListener("keydown", function (ev) {
      if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") { return; }
      var tabs = Array.prototype.slice.call(document.querySelectorAll(".tab"));
      var i = tabs.findIndex(function (b) { return b.getAttribute("aria-selected") === "true"; });
      if (i < 0) { return; }
      var j = (i + (ev.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length;
      ev.preventDefault();
      showView(tabs[j].getAttribute("data-view"));
      tabs[j].focus();
    });
  }

  var svgNodes = Array.prototype.slice.call(document.querySelectorAll(".node"));
  var svgEdges = Array.prototype.slice.call(document.querySelectorAll(".edge"));

  function clearHighlight() {
    activeId = null;
    svgNodes.forEach(function (g) { g.classList.remove("dim", "hl-pre", "hl-suc", "hl-self"); });
    svgEdges.forEach(function (e) {
      e.classList.remove("dim");
      e.removeAttribute("data-hot");
    });
    Array.prototype.forEach.call(document.querySelectorAll(".tnode,.card"), function (el) {
      el.classList.remove("dimx", "hlp", "hls", "hlme", "hit");
    });
  }

  function highlight(id) {
    var n = byId[id];
    if (!n) { return; }
    clearHighlight();
    activeId = id;
    var up = closure(id, "up"), down = closure(id, "down");
    svgNodes.forEach(function (g) {
      var k = g.getAttribute("data-id");
      g.classList.add("dim");
      if (k === id) { g.classList.remove("dim"); g.classList.add("hl-self"); }
      else if (up[k]) { g.classList.remove("dim"); g.classList.add("hl-pre"); }
      else if (down[k]) { g.classList.remove("dim"); g.classList.add("hl-suc"); }
    });
    svgEdges.forEach(function (e) {
      var a = e.getAttribute("data-a"), b = e.getAttribute("data-b");
      var hot = (a === id || down[a]) && (b === id || down[b]) && (up[a] || a === id);
      if (hot) { e.classList.remove("dim"); e.setAttribute("data-hot", "1"); }
      else { e.classList.add("dim"); e.removeAttribute("data-hot"); }
    });
    Array.prototype.forEach.call(document.querySelectorAll(".tnode[data-id],.card"), function (el) {
      var k = el.getAttribute("data-id");
      if (!k) { return; }
      el.classList.add("dimx");
      if (k === id) { el.classList.remove("dimx"); el.classList.add("hlme"); }
      else if (up[k]) { el.classList.remove("dimx"); el.classList.add("hlp"); }
      else if (down[k]) { el.classList.remove("dimx"); el.classList.add("hls"); }
    });
  }

  var drawer = document.getElementById("drawer");
  var dtitle = document.getElementById("dtitle");
  var dmeta = document.getElementById("dmeta");
  var dsum = document.getElementById("dsum");
  var dpre = document.getElementById("dpre");
  var dsuc = document.getElementById("dsuc");
  var drel = document.getElementById("drel");

  function chip(name) {
    return '<button type="button" class="chip" data-jump="' + escHtml(name) + '">' + escHtml(name) + "</button>";
  }

  function fillChips(host, list) {
    if (!list || !list.length) {
      host.innerHTML = '<span class="chip none">—</span>';
      return;
    }
    host.innerHTML = list.map(chip).join("");
  }

  function openDrawer(id) {
    var n = byId[id];
    if (!n) { return; }
    dtitle.textContent = n.i;
    dmeta.innerHTML = '<span class="tbadge">L' + n.l + "</span>"
      + '<span class="tbadge">' + escHtml(n.d) + "</span>"
      + '<span class="tbadge">' + escHtml(n.k) + "</span>"
      + (n.c ? '<span class="tbadge">' + escHtml(n.c) + "</span>" : "");
    dsum.textContent = n.m || "（该知识点未填写一句话说明）";
    fillChips(dpre, n.p);
    fillChips(dsuc, n.s);
    fillChips(drel, (n.r || "").split(/[、,，]/).map(function (s) { return s.trim(); }).filter(function (s) { return s && s !== "—"; }));
    drawer.hidden = false;
    document.body.style.overflow = "hidden";
    document.getElementById("dclose").focus();
    highlight(id);
  }

  function closeDrawer() {
    drawer.hidden = true;
    document.body.style.overflow = "";
  }

  document.getElementById("dclose").addEventListener("click", closeDrawer);
  drawer.addEventListener("click", function (ev) { if (ev.target === drawer) { closeDrawer(); } });
  drawer.addEventListener("click", function (ev) {
    var c = ev.target.closest ? ev.target.closest("[data-jump]") : null;
    if (c) { openDrawer(c.getAttribute("data-jump")); }
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") {
      if (!drawer.hidden) { closeDrawer(); } else { clearHighlight(); }
    }
  });

  function bindNode(el, id) {
    el.addEventListener("click", function (ev) {
      ev.stopPropagation();
      openDrawer(id);
    });
    el.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); openDrawer(id); }
    });
  }

  svgNodes.forEach(function (g) { bindNode(g, g.getAttribute("data-id")); });
  var graphEl = document.getElementById("graph");
  if (graphEl) { graphEl.addEventListener("click", clearHighlight); }

  var panel = document.querySelector("#view-network .panel");
  var zoomBtn = document.getElementById("zoom");
  var zhint = document.getElementById("zhint");
  var NATIVE_W = __WPX__;

  function hintZoom() {
    if (!panel || !zhint) { return; }
    if (panel.classList.contains("actual")) { zhint.textContent = ""; return; }
    var avail = panel.clientWidth - 34;
    zhint.textContent = NATIVE_W > avail * 1.15
      ? "图谱较宽，已缩放显示；切「原始尺寸」可读清文字（可横向滚动）" : "";
  }
  if (zoomBtn) {
    zoomBtn.addEventListener("click", function () {
      var on = panel.classList.toggle("actual");
      zoomBtn.textContent = on ? "适应宽度" : "原始尺寸 1:1";
      zoomBtn.setAttribute("aria-pressed", on ? "true" : "false");
      hintZoom();
    });
  }
  window.addEventListener("resize", hintZoom);
  hintZoom();

  function treeLi(id, depth) {
    var n = byId[id];
    var kids = n.s.filter(function (k) { return byId[k]; });
    var cls = n.p.length === 0 ? " root" : (n.p.length >= 2 ? " join" : "");
    var collapsed = (depth > 3 && kids.length) ? ' class="collapsed"' : "";
    var out = ["<li" + collapsed + ' data-node="' + escHtml(id) + '">'];
    out.push('<div class="tnode' + cls + '" data-id="' + escHtml(id) + '" tabindex="0">');
    out.push(kids.length
      ? '<button class="twist" type="button" aria-label="展开或折叠">' + (depth > 3 ? "+" : "−") + "</button>"
      : '<span class="twist" style="visibility:hidden"></span>');
    out.push('<span class="tname">' + escHtml(id) + "</span>");
    out.push('<span class="tbadge">L' + n.l + '</span><span class="tbadge">' + escHtml(n.d) + "</span>");
    if (n.c) { out.push('<span class="tmeta">' + escHtml(n.c) + "</span>"); }
    out.push("</div>");
    if (kids.length) {
      out.push('<ul class="tkids">');
      kids.forEach(function (k) {
        var kn = byId[k];
        if (kn.p[0] === id) {
          out.push(treeLi(k, depth + 1));
        } else {
          out.push('<li><div class="tnode ref" data-ref="' + escHtml(k) + '" tabindex="0">'
            + '<span class="tname">↪ ' + escHtml(k) + "</span>"
            + '<span class="tmeta">已在 L' + kn.l + " 展开</span></div></li>");
        }
      });
      out.push("</ul>");
    }
    out.push("</li>");
    return out.join("");
  }

  function buildTree() {
    if (treeBuilt) { return; }
    var host = document.getElementById("tree-root");
    if (!host) { return; }
    var roots = G.n.filter(function (n) { return n.p.length === 0; })
      .concat(G.n.filter(function (n) {
        return n.p.length > 0 && n.p[0] && !byId[n.p[0]];
      }));
    var html = ['<ul class="tree">'];
    roots.forEach(function (r) { html.push(treeLi(r.i, 1)); });
    html.push("</ul>");
    host.innerHTML = html.join("");
    Array.prototype.forEach.call(host.querySelectorAll(".tnode[data-id]"), function (el) {
      bindNode(el, el.getAttribute("data-id"));
    });
    Array.prototype.forEach.call(host.querySelectorAll(".tnode.ref"), function (el) {
      var target = el.getAttribute("data-ref");
      function jump() {
        var box = host.querySelector('[data-node="' + target + '"] > .tnode');
        if (box) {
          box.scrollIntoView({ block: "center" });
          box.classList.add("hit");
          setTimeout(function () { box.classList.remove("hit"); }, 1400);
        }
      }
      el.addEventListener("click", jump);
      el.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); jump(); }
      });
    });
    Array.prototype.forEach.call(host.querySelectorAll(".twist"), function (tw) {
      tw.addEventListener("click", function (ev) {
        ev.stopPropagation();
        var li = tw.closest("li");
        if (!li) { return; }
        li.classList.toggle("collapsed");
        tw.textContent = li.classList.contains("collapsed") ? "+" : "−";
      });
    });
    treeBuilt = true;
  }

  function setAllCollapsed(collapsed) {
    var host = document.getElementById("tree-root");
    if (!host) { return; }
    Array.prototype.forEach.call(host.querySelectorAll("li"), function (li) {
      var hasKids = li.querySelector(":scope > ul");
      if (!hasKids) { return; }
      if (collapsed) {
        var depth = 1, p = li.parentElement;
        while (p && !p.classList.contains("tree")) { if (p.tagName === "UL") { depth++; } p = p.parentElement; }
        li.classList.toggle("collapsed", depth >= 3);
      } else {
        li.classList.remove("collapsed");
      }
      var tw = li.querySelector(":scope > .tnode > .twist");
      if (tw && tw.tagName === "BUTTON") { tw.textContent = li.classList.contains("collapsed") ? "+" : "−"; }
    });
  }
  var exBtn = document.getElementById("expandAll");
  var coBtn = document.getElementById("collapseAll");
  if (exBtn) { exBtn.addEventListener("click", function () { setAllCollapsed(false); }); }
  if (coBtn) { coBtn.addEventListener("click", function () { setAllCollapsed(true); }); }

  function card(n) {
    var foot = n.p.length ? "前置：" + escHtml(n.p.join("、")) : "根概念（无前置）";
    return '<div class="card" data-id="' + escHtml(n.i) + '" tabindex="0">'
      + '<div class="ct"><span class="cn">' + escHtml(n.i) + "</span>"
      + '<span class="tbadge">L' + n.l + '</span><span class="tbadge">' + escHtml(n.d) + "</span></div>"
      + '<div class="cs">' + escHtml(n.m || "（未填写一句话说明）") + "</div>"
      + '<div class="cf">' + foot + (n.c ? " ｜ " + escHtml(n.c) : "") + "</div>"
      + "</div>";
  }

  function buildCluster(group) {
    curGroup = group;
    var host = document.getElementById("cluster-root");
    if (!host) { return; }
    var groups = {}, keys = [];
    G.n.forEach(function (n) {
      var key = group === "level" ? "L" + n.l : (n.c || "未标注章节");
      if (!groups[key]) { groups[key] = []; keys.push(key); }
      groups[key].push(n);
    });
    if (group === "level") {
      keys.sort(function (a, b) { return parseInt(a.slice(1), 10) - parseInt(b.slice(1), 10); });
    }
    host.innerHTML = keys.map(function (k) {
      return '<div class="grp"><h3 class="grpttl">' + escHtml(k) + " （" + groups[k].length + "）</h3>"
        + '<div class="cards">' + groups[k].map(card).join("") + "</div></div>";
    }).join("");
    Array.prototype.forEach.call(host.querySelectorAll(".card"), function (el) {
      bindNode(el, el.getAttribute("data-id"));
    });
    clusterBuilt[group] = true;
  }

  Array.prototype.forEach.call(document.querySelectorAll(".seg button"), function (b) {
    b.addEventListener("click", function () {
      Array.prototype.forEach.call(document.querySelectorAll(".seg button"), function (x) {
        x.classList.remove("on");
      });
      b.classList.add("on");
      buildCluster(b.getAttribute("data-group"));
      if (activeId) { highlight(activeId); }
    });
  });

  var qEl = document.getElementById("q");
  var qhint = document.getElementById("qhint");
  function doSearch(q) {
    q = (q || "").trim().toLowerCase();
    if (!q) {
      clearHighlight();
      if (qhint) { qhint.textContent = ""; }
      return;
    }
    var hits = {};
    G.n.forEach(function (n) {
      var hay = (n.i + " " + n.m + " " + n.c + " " + n.p.join(" ")).toLowerCase();
      if (hay.indexOf(q) >= 0) { hits[n.i] = 1; }
    });
    clearHighlight();
    if (qhint) {
      qhint.textContent = Object.keys(hits).length ? "命中 " + Object.keys(hits).length + " 个" : "无命中";
    }
    svgNodes.forEach(function (g) {
      var k = g.getAttribute("data-id");
      if (hits[k]) { g.classList.add("hl-self"); } else { g.classList.add("dim"); }
    });
    Array.prototype.forEach.call(document.querySelectorAll(".tnode[data-id],.card"), function (el) {
      var k = el.getAttribute("data-id");
      if (hits[k]) { el.classList.add("hit"); } else { el.classList.add("dimx"); }
    });
  }
  if (qEl) { qEl.addEventListener("input", function () { doSearch(qEl.value); }); }

  var hashView = (location.hash || "").replace(/^#view=/, "");
  var saved = null;
  try { saved = localStorage.getItem(STORE_KEY); } catch (e) { }
  var init = viewHost(hashView) ? hashView : (viewHost(saved) ? saved : "network");
  showView(init, false);
  try { localStorage.setItem(STORE_KEY, init); } catch (e) { }
})();
</script>
</body>
</html>
"""



# ---------- 入口 ----------

def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    course_dir = argv[1]
    check_only = "--check" in argv
    md_only = "--md-only" in argv
    views = list(VIEW_LABEL.keys())
    for i, a in enumerate(argv):
        if a == "--view" and i + 1 < len(argv):
            v = argv[i + 1]
            if v in VIEW_LABEL:
                views = [v]
            elif v != "all":
                print("❌ --view 取值须为 %s 或 all" % " / ".join(VIEW_LABEL))
                return 2

    kb_path = os.path.join(course_dir, KB_REL)
    kb_md = read(kb_path, "")
    if not kb_md:
        print("❌ 未找到 %s" % kb_path)
        return 1

    course, kps = parse_kb(kb_md)
    errors, warnings = validate(kps)
    nodes, edges, level = build_graph(kps)

    for w in warnings:
        print("⚠️  %s" % w)
    if errors:
        print("❌ 概念图谱校验未通过（%d 项）：" % len(errors))
        for e in errors:
            print("   - %s" % e)
        return 1

    if check_only:
        refs = sum(max(0, len(n["preds"]) - 1) for n in nodes)
        multi = sum(1 for n in nodes if n["indeg"] >= 2)
        print("✅ 图谱一致：%d 个知识点 / %d 条依赖边 / %d 层 / %d 个入口概念 ｜ 树形引用 %d 个（多前置 %d 个）"
              % (len(nodes), len(edges), max(level.values()) if level else 0,
                 sum(1 for n in nodes if n["indeg"] == 0), refs, multi))
        return 0

    md = render_md(course, nodes, edges, level)
    with open(os.path.join(course_dir, CM_REL), "w", encoding="utf-8") as f:
        f.write(md)
    print("✅ 已生成 kb/concept-map.md（%d 知识点 / %d 边）" % (len(nodes), len(edges)))
    if not md_only:
        html = render_html(course, nodes, edges, level, views=tuple(views))
        with open(os.path.join(course_dir, HTML_REL), "w", encoding="utf-8") as f:
            f.write(html)
        print("✅ 已生成 kb/concept-map.html（%s · 自包含、离线可开）" % " / ".join(VIEW_LABEL[v] for v in views))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
