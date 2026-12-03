#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""学习日历工具：基于知识库知识点生成学习任务单元草案 + 清单一致性校验。

用法:
  learning-calendar.py plan  --kb <knowledge-base.md> --weeks N [--buffer M] [--out <learning-tasks.md>]
  learning-calendar.py check --file <learning-tasks.md> --kb <knowledge-base.md> --weeks N [--buffer M]

plan  : 按学习量点数（初级 1 / 中级 2 / 高级 3 点；每 2 点 ≈ 1 周，向上取整）依前置依赖序
        累计切分学习任务单元，**每个任务单元 = 整数周（默认 1 周，知识点密集时 2 周）**，
        绝不出现 0.5/1.5 周。默认任务单元个数 ≈ 有效周数（每单元 1 周）；教师可合并为少于周数。
        输出草案 Markdown 表（任务ID/任务名/周次/知识点/估计周数）。机动/复习周（buffer）不分配。
check : 一致性校验，分「阻断 / 报告级 / 提示」三级：
        ① 周次完整（并集=全部有效教学周，无空周/重叠/超界）【阻断】
        ② 知识点唯一归属全覆盖【阻断】
        ③ 依赖顺序（被依赖者所在单元不晚于依赖者，**允许同单元**）【阻断】
        ④ 周量平衡（每单元分配周数 ≥ 估计周数，不超载）【提示】
        ⑤ 单元周数上限（每单元 1~2 周）【阻断；STATE 已登记「合并单元」裁定则降为报告级】
        ⑥ 单元点数密度（点数 ≤ 2 × 周数，仅草案含知识点列时）【报告级】
        ⑦ 可行性 ⌈P/4⌉ ≤ 有效周数 ≤ 2P（P=知识库总点数）【报告级】
        ⑧ 同单元内知识点按拓扑序排列（仅草案含知识点列时）【阻断】
        `--buffer` **缺省**时从清单的机动/复习周声明反推（v1.5.41 · F13），显式传入则以传入值为准。
        `--state` 缺省时自动探测清单所在目录的上一级 STATE.md，用于识别「合并单元」裁定。
"""
import argparse
import os
import re
import sys
from collections import deque

# 学习量点数：初级 1 点 / 中级 2 点 / 高级 3 点；每 2 点 ≈ 1 周（单元周数 = ceil(点数/2)，整数）
WEEK_WEIGHT = {"初级": 1, "中级": 2, "高级": 3}
UNIT_MAX = 4  # 每任务单元点数上限（2 周容量）
UNIT_MAX_WEEKS = 2  # 每任务单元周数上限（D1：超限须有 STATE「合并单元」裁定，否则阻断）
POINT_HOURS = (1.5, 2.5)  # 每点建议学习时长区间（小时；D4 点数制，不依赖学分字段）


def read(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return default


def split_cells(line):
    """表格行 → 单元格列表（去首尾竖线、逐格 strip）。三处读侧脚本逐字一致，勿单改一侧。"""
    return [c.strip() for c in line.strip("|").split("|")]


def is_sep_row(cells):
    """Markdown 表分隔行判据：全部单元格为 `---` / `:--:` 形态。"""
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells)


def is_header_row(cells, nxt_line):
    """知识库表头判据（单一事实源 = course-schema「知识库列契约」）。

    **必须同时满足**：① 本行含「知识点」列名 ② **紧随下一行为表分隔行**。
    不得只判 `any("知识点" in c)`——v1.5.74 实测缺陷：「一句话说明」列写了「该知识点…」时，
    该**数据行会被误判为表头并整行跳过 → 知识点静默丢失**（不报错、进度变 0/N、日历漏知识点）。
    """
    if not any("知识点" in c for c in cells):
        return False
    return nxt_line is not None and is_sep_row(split_cells(nxt_line))


def parse_kb(kb_md):
    """知识库知识点表（按列名定位表头，仅限「知识域」小节）→ [{name, level, deps}]"""
    kps, header, in_domain = [], None, False
    lines = kb_md.splitlines()
    for idx, line in enumerate(lines):
        if line.startswith("## "):
            in_domain = "知识域" in line
            header = None if in_domain else header
            continue
        if not in_domain:
            continue
        if not line.startswith("|"):
            continue
        cells = split_cells(line)
        # 表头行：含「知识点」列名 **且** 下一行为分隔行（知识域内 ###/#### 子节的独立表头同样识别）
        if is_header_row(cells, lines[idx + 1] if idx + 1 < len(lines) else None):
            header = cells
            continue
        if is_sep_row(cells):
            continue

        def col(*names):
            for i, h in enumerate(header):
                if any(n in h for n in names):
                    return cells[i] if i < len(cells) else ""
            return None

        name = col("知识点")
        if not name or name.startswith("-"):
            continue
        level = (col("难度") or "初级").strip()
        if level not in WEEK_WEIGHT:
            level = "初级"
        deps = (col("前置依赖") or "—").strip()
        deps = [] if deps in ("—", "-", "") else [d.strip() for d in re.split(r"[、,，]", deps) if d.strip()]
        kps.append({"name": name, "level": level, "deps": deps})
    return kps


def topo_sort(kps):
    """拓扑排序（被依赖者在前）；检测环"""
    names = {k["name"] for k in kps}
    indeg = {k["name"]: 0 for k in kps}
    adj = {k["name"]: [] for k in kps}
    for k in kps:
        for d in k["deps"]:
            if d in names and d != k["name"]:
                adj[d].append(k["name"])
                indeg[k["name"]] += 1
    q = deque([n for n in indeg if indeg[n] == 0])
    order = []
    while q:
        n = q.popleft()
        order.append(n)
        for m in adj[n]:
            indeg[m] -= 1
            if indeg[m] == 0:
                q.append(m)
    if len(order) != len(kps):
        return None
    return order


def split_units(order, kps_by_name):
    """按依赖序累计点数切分 → [(知识点列表, 点数)]，每单元默认 1 周（≤2 点），
    知识点密集时 2 周（3~4 点）；单元周数 = ceil(点数/2)，**整数、无 0.5 周**"""
    units, cur, acc = [], [], 0
    for n in order:
        w = WEEK_WEIGHT[kps_by_name[n]["level"]]
        if cur and acc + w > UNIT_MAX:
            units.append((cur, acc))
            cur, acc = [], 0
        cur.append(n)
        acc += w
        if acc >= 2:  # ≥1 周切分（保持 1~2 周单元）
            units.append((cur, acc))
            cur, acc = [], 0
    if cur:
        units.append((cur, acc))
    return units


def est_weeks(acc):
    """点数 → 整数周（每 2 点 ≈ 1 周，向上取整；最少 1 周）"""
    return max(1, -(-acc // 2))


def assign_weeks(units, effective):
    """把有效教学周分配给各任务单元（整数周：est = ceil(点数/2)）→ (assigned, spare)

    富余吸收（D2 阈值化）：**仅当富余恰为 1 周且末单元未满 2 周**时补给末单元；
    富余 ≥2 周属知识内容量不足，**不静默撑大单元**，保留富余交教师三选一
    （拆细为更多 1 周单元 / 补充知识点 / 声明为机动周）。
    修复前为「每单元各 +1 周」，可把 4 点单元的 2 周撑到 3 周，违反每单元 ≤2 周上限。"""
    week_counts = [est_weeks(acc) for _, acc in units]
    diff = effective - sum(week_counts)
    if diff == 1 and week_counts and week_counts[-1] < UNIT_MAX_WEEKS:
        week_counts[-1] += 1
        diff -= 1
    out, pos = [], 1
    for (names, acc), cnt in zip(units, week_counts):
        out.append({"names": names, "acc": acc, "est": est_weeks(acc),
                    "start": pos, "end": pos + cnt - 1, "cnt": cnt})
        pos += cnt
    return out, diff


def plan(kb_path, weeks, buffer):
    kb_md = read(kb_path)
    if not kb_md:
        print("❌ 知识库文件为空或不存在，无法划分学习任务单元")
        return 1
    kps = parse_kb(kb_md)
    if not kps:
        print("❌ 知识库未解析到知识点（请确认含「知识点」列表头）")
        return 1
    order = topo_sort(kps)
    if order is None:
        print("❌ 知识库前置依赖存在环，无法划分学习任务单元")
        return 1
    kps_by_name = {k["name"]: k for k in kps}
    effective = weeks - buffer
    if effective <= 0:
        print(f"❌ 有效教学周 = {weeks} - {buffer} = {effective} ≤ 0，请调整授课周数与机动周")
        return 1
    units = split_units(order, kps_by_name)
    assigned, spare = assign_weeks(units, effective)

    # 周量平衡预警：分配周数 < 估计周数（整数）
    overload = [(a["names"][0], a["est"], a["cnt"]) for a in assigned if a["cnt"] < a["est"]]

    lines = ["# 学习任务清单（学习日历）草案",
             "",
             f"> 由知识库知识点按授课周数 {weeks}（机动/复习周 {buffer}）与难度估计自动划分，"
             "请教师审阅修改后确认。",
             "",
             "| 任务ID | 任务名 | 周次 | 知识点 | 估计周数 |",
             "|:---|:---|:---|:---|:---|"]
    for i, a in enumerate(assigned, 1):
        names = "、".join(a["names"])
        weeks_txt = f"第{a['start']}-{a['end']}周" if a["cnt"] > 1 else f"第{a['start']}周"
        lines.append(f"| LT{i} | 学习任务 {i}（{a['names'][0]}） | {weeks_txt} | {names} | {a['est']} |")
    if buffer:
        buf_weeks = f"第{effective + 1}-{weeks}周" if buffer > 1 else f"第{effective + 1}周"
        lines.append(f"| 机动/复习 | 机动/复习周 | {buf_weeks} | — | — |")
    lines.append("")
    total_est = sum(a["est"] for a in assigned)
    lines.append(f"> 任务单元数：{len(assigned)} ｜ 总估计周数：{total_est} ｜ "
                 f"有效教学周：{effective}（分配 {sum(a['cnt'] for a in assigned)} 周）")

    # D4：按点数折算建议学习时长（每点 1.5–2.5 h），逐单元列出 + 合计
    hours = [f"LT{i} {a['acc'] * POINT_HOURS[0]:.1f}-{a['acc'] * POINT_HOURS[1]:.1f} h"
             for i, a in enumerate(assigned, 1)]
    lo = sum(a["acc"] for a in assigned) * POINT_HOURS[0]
    hi = sum(a["acc"] for a in assigned) * POINT_HOURS[1]
    lines.append(f"> 建议学习时长：{' ｜ '.join(hours)}（合计 {lo:.1f}-{hi:.1f} h，"
                 f"按每点 {POINT_HOURS[0]}-{POINT_HOURS[1]} h 折算）")

    if spare > 1:
        lines.append("")
        third = ("③ 声明为机动/复习周（机动周上限 2 周，当前富余 %d 周，不可行，须走 ①②）" % spare
                 if spare > 2 else "③ 声明为机动/复习周（上限 2 周，可行）")
        lines.append(f"> ℹ️ 富余教学周：{spare} 周未分配给任务单元（内容量不足，非排周问题）——三选一："
                     f"① 拆细为更多 1 周单元（受依赖链约束）② 补充知识点后重新划分 {third}")
    elif spare == 1:
        lines.append("")
        lines.append("> ℹ️ 富余教学周：1 周未分配（末单元已满 2 周，无法自动吸收）——"
                     "建议补充 1 个知识点，或声明为机动/复习周")
    if overload:
        lines.append("")
        lines.append("> ⚠️ 超载预警：以下任务单元分配周数不足估计周数，需调整周次或拆分：")
        for name, est, cnt in overload:
            lines.append(f">   - {name}：估计 {est} 周，分配 {cnt} 周")
    draft = "\n".join(lines)
    print(draft)
    return 0


WEEK_RE = re.compile(r"第\s*(\d+)\s*(?:[-~至]\s*(\d+)\s*)?周")


def merge_ruled(state_path):
    """STATE.md 是否已显式登记「合并单元」裁定（D1 唯一的豁免通道）。

    命中条件：某行同时含「合并」与（「单元」或「周」）。命中只把「单元周数超限」
    由阻断降为报告级，**永不升为通过**——误命中的代价仅是一次少阻断，不会静默放行。"""
    if not state_path:
        return False, None
    for line in read(state_path).splitlines():
        if "合并" in line and ("单元" in line or "周" in line):
            return True, line.strip()[:100]
    return False, None


def parse_weeks_txt(txt):
    m = WEEK_RE.search(txt or "")
    if not m:
        return None
    s, e = int(m.group(1)), int(m.group(2) or m.group(1))
    return s, e


def check(file_path, kb_path, weeks, buffer, state_path=None):
    errors, warns, reports = [], [], []
    kb_md = read(kb_path)
    kb_list = parse_kb(kb_md) if kb_md else []
    kb_kps = {k["name"] for k in kb_list}
    content = read(file_path)
    if not content:
        print("❌ 学习任务清单不存在或为空")
        return 1

    # 解析清单（含机动/复习行；按表头列名定位「知识点」列——草案含知识点列可完整校验，
    # 正式清单含「关联备课包」列则知识点检查跳过[知识点从备课包推导]）
    tasks = []
    buffer_weeks = []
    header = kp_i = None
    for line in content.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if header is None and "任务ID" in cells and "任务名" in cells:
            header = cells
            kp_i = next((j for j, c in enumerate(cells) if "知识点" in c), None)
            continue
        if header is None or len(cells) < 4 or cells[0].startswith((":", "-")):
            continue
        if "机动" in cells[0] or "机动" in cells[min(1, len(cells) - 1)]:
            wr = parse_weeks_txt(cells[2])
            if wr:
                buffer_weeks.extend(range(wr[0], wr[1] + 1))
            continue
        wr = parse_weeks_txt(cells[2])
        if not wr:
            errors.append(f"行「{cells[1]}」周次无法解析：{cells[2]}")
            continue
        kp_col = cells[kp_i] if kp_i is not None and kp_i < len(cells) else ""
        spec = cells[3] if len(cells) >= 4 else ""
        tasks.append({"id": cells[0], "name": cells[1], "weeks": set(range(wr[0], wr[1] + 1)),
                      "start": wr[0], "end": wr[1], "spec": spec, "kp_col": kp_col})

    if not tasks:
        print("❌ 清单未解析到学习任务单元")
        return 1

    # v1.5.41（F13）：`--buffer` **未显式指定**时，从清单的机动/复习周声明**反推**
    # （只计落在 1~weeks 范围内的声明周，避免「--weeks 4」这类小范围校验被超范围的机动周扰动）。
    # 修复前该参数默认 0，与清单实际声明必然不符 → 每次 check 都打
    # 「机动/复习周声明 0 周，实际 N 周」的**必然误报**（退出码不受影响，但噪音掩盖真信号）。
    if buffer is None:
        buffer = len({w for w in buffer_weeks if 1 <= w <= weeks})
    effective = weeks - buffer

    # STATE「合并单元」裁定（D1）：缺省自动探测清单所在目录的上一级 STATE.md
    if state_path is None:
        cand = os.path.join(os.path.dirname(os.path.abspath(file_path)), "..", "STATE.md")
        state_path = os.path.abspath(cand) if os.path.exists(cand) else None
    merged, merged_line = merge_ruled(state_path)

    # ① 周次完整性
    covered = set()
    for t in tasks:
        ov = covered & t["weeks"]
        if ov:
            errors.append(f"任务 {t['id']}（{t['name']}）周次与已有任务重叠：第 {sorted(ov)} 周")
        covered |= t["weeks"]
        if t["start"] < 1 or t["end"] > effective:
            errors.append(f"任务 {t['id']}（{t['name']}）周次越界：第 {t['start']}-{t['end']} 周"
                          f"（有效教学周 1~{effective}）")
    expect = set(range(1, effective + 1))
    miss = expect - covered - set(buffer_weeks)
    if miss:
        errors.append(f"存在未归属教学周：第 {sorted(miss)} 周（有效周 1~{effective}，"
                      f"机动周 {sorted(set(buffer_weeks)) if buffer_weeks else '无'}）")
    if set(buffer_weeks) & covered:
        errors.append("机动/复习周与任务单元周次重叠")
    if len(set(buffer_weeks)) != buffer:
        warns.append(f"机动/复习周声明 {buffer} 周，实际 {len(set(buffer_weeks))} 周")

    # ② 知识点唯一归属全覆盖（按「知识点」列；无知识点列的正式清单跳过——知识点由备课包推导）
    if any(t["kp_col"] and t["kp_col"] != "—" for t in tasks):
        seen, dup = set(), []
        for t in tasks:
            for kp in re.split(r"[、,，]", t["kp_col"]):
                kp = kp.strip()
                if not kp or kp == "—":
                    continue
                if kp in seen:
                    dup.append(kp)
                seen.add(kp)
        if dup:
            errors.append(f"知识点重复归属多个任务单元：{dup}")
        if kb_kps:
            miss_kp = kb_kps - seen
            if miss_kp:
                errors.append(f"知识库知识点未覆盖：{sorted(miss_kp)}")

    # ③ 依赖顺序（按任务单元周次范围比较：被依赖者所在单元不得晚于依赖者）
    for k in kb_list:
        if not k["deps"]:
            continue
        for d in k["deps"]:
            tu = next((t for t in tasks if d in (t["kp_col"] or "")), None)
            tv = next((t for t in tasks if k["name"] in (t["kp_col"] or "")), None)
            if tu and tv and tu["start"] > tv["start"]:
                errors.append(f"依赖顺序违反：「{k['name']}」（{tv['id']} 第{tv['start']}周）"
                              f"依赖「{d}」（{tu['id']} 第{tu['start']}周）")

    # ④ 周量平衡（有知识点列时按整数周估计核对：est = ceil(总点数/2)，每单元至少 1 周）
    if any(t["kp_col"] and t["kp_col"] != "—" for t in tasks):
        for t in tasks:
            pts = sum(WEEK_WEIGHT.get(k["level"], 1) for k in kb_list
                      if k["name"] in re.split(r"[、,，]", t["kp_col"]))
            est = max(1, -(-pts // 2))
            if est > len(t["weeks"]):
                warns.append(f"任务 {t['id']}（{t['name']}）估计 {est} 周 > 分配 {len(t['weeks'])} 周（超载）")

    # ⑤ 单元周数上限（D1：每单元 1~2 周；超限须有 STATE「合并单元」裁定，否则阻断）
    for t in tasks:
        n = len(t["weeks"])
        if n > UNIT_MAX_WEEKS:
            msg = f"任务 {t['id']}（{t['name']}）分配 {n} 周 > 上限 {UNIT_MAX_WEEKS} 周"
            if merged:
                reports.append(msg + "——STATE 已登记合并裁定，降为报告级")
            else:
                errors.append(msg + "——请拆到 ≤2 周，或在 STATE.md 登记「合并单元」裁定")

    # ⑥ 单元点数密度 + ⑧ 同单元拓扑序（仅草案含知识点列时；正式清单的知识点由备课包推导）
    if any(t["kp_col"] and t["kp_col"] != "—" for t in tasks):
        lvl = {k["name"]: k["level"] for k in kb_list}
        order = topo_sort(kb_list) or []
        order_idx = {n: i for i, n in enumerate(order)}
        for t in tasks:
            kps = [x.strip() for x in re.split(r"[、,，]", t["kp_col"]) if x.strip() and x.strip() != "—"]
            pts = sum(WEEK_WEIGHT.get(lvl.get(k, "初级"), 1) for k in kps)
            if pts > 2 * len(t["weeks"]):
                reports.append(f"任务 {t['id']}（{t['name']}）{pts} 点 > {len(t['weeks'])} 周 × 2 点/周"
                               "（知识点密度超载，建议延长周数或拆分单元）")
            idxs = [order_idx[k] for k in kps if k in order_idx]
            if idxs != sorted(idxs):
                errors.append(f"任务 {t['id']}（{t['name']}）单元内知识点未按前置依赖拓扑序排列：{t['kp_col']}")

    # ⑦ 可行性（D2 前置判据）：⌈P/4⌉ ≤ 有效周数 ≤ 2P，P=知识库总点数
    if kb_list:
        p_total = sum(WEEK_WEIGHT.get(k["level"], 1) for k in kb_list)
        lo_w = -(-p_total // UNIT_MAX)
        hi_w = 2 * p_total
        if not (lo_w <= effective <= hi_w):
            reports.append(f"知识库规模与授课周数不匹配：P={p_total} 点，可行有效周区间 [{lo_w}, {hi_w}]，"
                           f"当前 {effective} 周——需补充知识点或调整授课周数（重排周次无法解决）")

    if merged and merged_line:
        print(f"📌 已登记合并裁定：{merged_line}")
    for r in reports:
        print(f"🔎 {r}")
    for w in warns:
        print(f"⚠️ {w}")
    if errors:
        for e in errors:
            print(f"❌ {e}")
        print(f"\n校验未通过：{len(errors)} 处错误。请修改学习任务清单后重新校验。")
        return 1
    print(f"✅ 校验通过：{len(tasks)} 个任务单元覆盖第 1~{effective} 周"
          f"{f'（机动 {sorted(set(buffer_weeks))}）' if buffer_weeks else ''}"
          f"，知识点唯一覆盖，依赖顺序正确，周量平衡。")
    if reports:
        print(f"🔎 另有 {len(reports)} 项报告级提示（不阻断），建议处理后发布。")
    return 0


def main():
    ap = argparse.ArgumentParser(description="学习日历工具（草案生成 / 一致性校验）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_plan = sub.add_parser("plan", help="生成学习任务单元草案")
    p_plan.add_argument("--kb", required=True, help="知识库文件路径")
    p_plan.add_argument("--weeks", type=int, required=True, help="授课周数")
    p_plan.add_argument("--buffer", type=int, default=0, help="机动/复习周数")
    p_check = sub.add_parser("check", help="校验学习任务清单一致性")
    p_check.add_argument("--file", required=True, help="学习任务清单文件路径")
    p_check.add_argument("--kb", required=True, help="知识库文件路径")
    p_check.add_argument("--weeks", type=int, required=True, help="授课周数")
    p_check.add_argument("--buffer", type=int, default=None,
                         help="机动/复习周数（缺省＝从清单的机动/复习周声明反推，v1.5.41）")
    p_check.add_argument("--state", default=None,
                         help="课程 STATE.md 路径（缺省＝清单所在目录的上一级 STATE.md；用于识别「合并单元」裁定）")
    args = ap.parse_args()
    if args.cmd == "plan":
        return plan(args.kb, args.weeks, args.buffer)
    return check(args.file, args.kb, args.weeks, args.buffer, args.state)


if __name__ == "__main__":
    sys.exit(main())
