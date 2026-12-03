#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""publish 后同步「课程教学管理工作台」的表（v1.5.28 / 教师端）

发布课程包或备课包后，把包在资料库的稳定链接与版本写进工作台的两张表：
  · 课程包 → 「课程信息」表（课程包链接 / 课程包版本 / 更新时间）
  · 备课包 → 「学习单元」表（备课包链接 / 备课包版本 / 发布时间，按 LT 单元行）

设计要点
- **不阻断发布**：任何失败（未配置表 / 资料库不可用 / 写表失败）只警告，退出码 0
- **幂等**：先按匹配键查已有记录，再决定 update / add —— 重复调用不产生重复行
- **不用空值覆盖**：链接为空时不动原有链接字段（避免把已发布链接擦掉）
- **★ 表配置只认本课程级（v1.5.42 · 工作空间隔离 D3）**：只读 `course/<course_id>/.console-tables.json`；
  已移除「向上逐级找工作区 `.workbuddy/console-tables.json`」的**跨课程兜底**——原兜底会在本课未建
  工作台时拿**别的课程**的表配置，把本课链接写进其他课程的工作台。缺配置 → 跳过同步（不阻断）。

用法
  python3 sync_console.py --course-dir <课程目录> --kind course  [--link URL]
  python3 sync_console.py --course-dir <课程目录> --kind lesson --topic 变量与分支 [--link URL]
可选
  --version v1.0.0    显式指定版本（默认按包类型读 manifest）
  --lt LT1            显式指定单元号（默认查 tasks 日历的「关联备课包」列）
  --tables <json>     显式指定表配置（默认只取本课程级 course/<course_id>/.console-tables.json）
  --dry-run           只打印计划，不写表

输出：单行 JSON 摘要到 stdout（供 Agent 读取与断言）
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime

# 资料库内置 skill 目录（提供 database/*.py 的读写能力）
DEFAULT_LIB = ("/Applications/WorkBuddy.app/Contents/Resources/app.asar.unpacked/"
               "resources/plugins/workbuddy-builtin/skills/library")
LIB = os.environ.get("LIBRARY_SKILL_DIR") or DEFAULT_LIB
PY = sys.executable

# ---------- 关联备课包取值归一化（单一事实源 = course-schema「关联备课包列取值契约」） ----------
# v1.5.43（F14）：本函数在 generate_workspace.py / generate_report.py / sync_console.py 中
# **逐字一致**（由 L1 断言守护），单改一侧即为缺陷。
_SPEC_MARK_RE = re.compile(r"[`‘’“”「」]")
_SPEC_BAKED_RE = re.compile(r"^[（(]|回填")
_SPEC_DASHES = ("-", "—", "－", "–")


def norm_spec_value(v):
    """「关联备课包」单元格取值 → 备课主题名（返回空串 = 未回填）

    契约（course-schema「关联备课包列取值契约」）：写侧一律写**纯文本** `specs/<主题>.md`；
    读侧必须容错两类历史与转换问题——否则知识点恒空、进度 0/0、会话不挂载，且**三重静默无报错**：
      ① 剥 Markdown 行内代码标记与引号——条文示范曾用反引号包裹该值，agent 照抄即中招；
      ② 识别「括号回填示例串」（以括号开头或含「回填」）→ 视为未回填 —— 母版
         `learning-tasks.md.template` 表内示例即此形态，照抄同样静默失效；
      ③ 剥 `specs/` 前缀与 `.md` 后缀（正斜杠 / 反斜杠 / 全角斜杠皆认）；**不按斜杠分段**——
         备课主题本身可能含 `/`（如「循环 for/while」），分段会把主题名截断成「while」。
    """
    if not v:
        return ""
    s = _SPEC_MARK_RE.sub("", v.strip())
    s = re.sub(r"\s+", " ", s).strip()
    if not s or s in _SPEC_DASHES or _SPEC_BAKED_RE.search(s):
        return ""
    s = re.sub(r"^specs\s*[\\/／]\s*", "", s)
    s = re.sub(r"\.md$", "", s, flags=re.I)
    return "" if s in _SPEC_DASHES else s




# ---------- 基础设施 ----------

def warn(msg):
    print(f"[warn] {msg}", file=sys.stderr)


def run_lib(script, args, timeout=120):
    """调用资料库内置脚本，返回 (ok, data)。data 为解析后的 JSON 或原始文本"""
    path = os.path.join(LIB, script)
    if not os.path.isfile(path):
        return False, f"资料库脚本不存在：{path}"
    try:
        r = subprocess.run([PY, path] + args, capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        return False, f"调用失败：{e}"
    raw = (r.stdout or "").strip()
    if not raw:
        return False, (r.stderr or "无输出").strip()
    try:
        d = json.loads(raw.splitlines()[-1])
    except Exception:
        return False, raw[:300]
    if isinstance(d, dict) and d.get("error"):
        return False, d["error"]
    return True, d


def find_tables(course_dir, explicit=None):
    """定位工作台表配置：**只认本课程级** `course/<course_id>/.console-tables.json`。

    v1.5.42（工作空间隔离 D3）：**已移除「向上逐级找工作区 `.workbuddy/console-tables.json`」的
    跨课程兜底**。原兜底会在本课未建工作台时把**别的课程**的表配置拿来用，进而把本课的包链接
    写进**其他课程的工作台**（课程名不符时改写别的课程，实测踩过）。
    契约：单一事实源 = 内核 `role-access.md`「五、工作空间隔离」。

    返回 (路径, 来源标记)：来源标记用于调用方给出「为什么跳过」的准确原因。
    """
    if explicit:
        return (explicit, "explicit") if os.path.isfile(explicit) else (None, "missing")
    own = os.path.join(course_dir, ".console-tables.json")
    if os.path.isfile(own):
        return own, "course"
    return None, "missing"


def load_tables(path):
    try:
        cfg = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        return None, f"表配置解析失败：{e}"
    need = ("course", "unit")
    missing = [k for k in need if not cfg.get(k)]
    if missing:
        return None, f"表配置缺字段 {missing}"
    return cfg, None


def now_txt():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------- 课程元数据与日历 ----------

def read_manifest(course_dir):
    p = os.path.join(course_dir, "manifest.json")
    if not os.path.isfile(p):
        return {}
    try:
        return json.loads(open(p, encoding="utf-8").read())
    except Exception:
        return {}


def norm_topic(v):
    """关联备课包列取值 → 备课主题名（v1.5.43 · F14）

    与 `norm_spec_value` **同一实现**（旧实现不剥反引号：`` `specs/变量与分支.md` `` 会返回
    `` 变量与分支.md` `` → 工作台「学习单元」表映射失败）。保留本名以免调用点全部改写。
    """
    return norm_spec_value(v)


def parse_tasks(course_dir):
    """解析 tasks/learning-tasks.md → [{lt, name, week, spec}]（按列名定位，兼容列序变化）"""
    p = os.path.join(course_dir, "tasks", "learning-tasks.md")
    if not os.path.isfile(p):
        return []
    lines = open(p, encoding="utf-8").read().split("\n")
    cols, out = None, []
    for ln in lines:
        if not ln.strip().startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if cols is None:
            if any("任务ID" in c for c in cells):
                cols = cells
            continue
        if set("".join(cells)) <= set(":- "):        # 分隔行
            continue
        row = dict(zip(cols, cells))
        lt = (row.get("任务ID") or "").strip()
        if not lt.startswith("LT"):                  # 只认 LT 前缀行（表头契约）
            continue
        out.append({
            "lt": lt,
            "name": (row.get("任务名") or "").strip(),
            "week": (row.get("周次") or "").strip(),
            "spec": norm_topic(row.get("关联备课包")),
        })
    return out


def lt_for_topic(tasks, topic):
    for t in tasks:
        if t["spec"] == topic or t["name"] == topic:
            return t["lt"], t.get("name") or topic, t.get("week") or ""
    return "", topic, ""


# ---------- 表读写 ----------

def query(db_id):
    ok, d = run_lib("database/query_database_record.py",
                    ["--database-id", db_id, "--page-size", "200"])
    if not ok:
        return None, d
    return (d.get("results") or []), None


def add(db_id, props):
    ok, d = run_lib("database/batch_add_database_records.py",
                    ["--database-id", db_id, "--records",
                     json.dumps([props], ensure_ascii=False)])
    if not ok:
        return None, d
    res = (d.get("results") or [{}])[0]
    return (res.get("id") if res.get("success") else None), None


def update(db_id, record_id, props):
    ok, d = run_lib("database/batch_update_database_records.py",
                    ["--database-id", db_id, "--records",
                     json.dumps([{"record_id": record_id, "properties": props}], ensure_ascii=False)])
    if not ok:
        return False, d
    res = (d.get("results") or [{}])[0]
    return bool(res.get("success")), None


# ---------- 字段取值（读回可能是数组，见 MEMORY「写入格式 ≠ 读回格式」）----------

def txt(rec, key):
    v = rec.get(key)
    if v is None:
        return ""
    if isinstance(v, list):
        for it in v:
            if isinstance(it, dict):
                return (it.get("text") or it.get("link") or "")
            if it:
                return str(it)
        return ""
    if isinstance(v, dict):
        return v.get("text") or v.get("link") or ""
    return str(v)


def url_cell(text, link):
    return {"url": {"text": text or "", "link": link or ""}}


# ---------- 同步主逻辑 ----------

def norm_name(s):
    """归一化：去掉所有空白 + 大小写折叠（用于课程名/单元名的容错匹配）"""
    return re.sub(r"\s+", "", str(s or "")).lower()


def pick_record(rows, keys, fuzzy=False):
    """按 keys 依次匹配（值为非空且相等），返回 (record, matched_key)

    fuzzy=True 时额外允许归一化后相等（"Python 程序设计" ≡ "Python程序设计"）。
    ⚠️ 绝不回退到"表中唯一一条记录"——那会在课程名不匹配时**改写别人的课程**（实测踩过）。
    匹配不到就新增，宁可多一行也不能误改。
    """
    for k in keys:
        want = keys[k]
        if not want:
            continue
        for r in rows:
            got = txt(r, k)
            if not got:
                continue
            if got == want or (fuzzy and norm_name(got) == norm_name(want)):
                return r, k
    return None, ""


def sync_course(cfg, course_dir, m, link, version, dry):
    rows, err = query(cfg["course"])
    if rows is None:
        return {"ok": False, "target": "课程信息", "error": err}
    cname = m.get("course_name") or os.path.basename(course_dir)
    ver = version or ("v" + str(m.get("version", "")).lstrip("v"))
    props = {"课程包版本": {"text": ver}, "更新时间": {"text": now_txt()}}
    if link:
        props["课程包链接"] = url_cell(f"课程包_{cname}_{ver}", link)

    rec, key = pick_record(rows, {"课程名称": cname}, fuzzy=True)
    plan = {"target": "课程信息", "action": "update" if rec else "add",
            "matched_by": key or "-", "course_name": cname,
            "fields": [k for k in props], "link": link or "(未提供，跳过链接字段)"}
    if not rec and rows:
        plan["note"] = f"表内已有 {len(rows)} 门课程，本次按课程名新增一条"
    if dry:
        return {"ok": True, "dry_run": True, **plan}
    if rec:
        ok, e = update(cfg["course"], rec.get("record_id"), props)
        return {"ok": ok, "action": "update", "target": "课程信息", "matched_by": key,
                "record_id": rec.get("record_id"), "version": ver,
                "error": e} if not ok else {"ok": True, **plan, "record_id": rec.get("record_id")}
    props_full = {"课程名称": {"text": cname}, **props}
    rid, e = add(cfg["course"], props_full)
    return {"ok": bool(rid), "action": "add", "target": "课程信息",
            "record_id": rid, "version": ver, "error": e} if not rid else \
        {"ok": True, **plan, "record_id": rid}


def sync_lesson(cfg, course_dir, m, topic, link, version, lt_arg, dry):
    rows, err = query(cfg["unit"])
    if rows is None:
        return {"ok": False, "target": "学习单元", "error": err}
    tasks = parse_tasks(course_dir)
    lt, uname, week = (lt_arg, topic, "") if lt_arg else lt_for_topic(tasks, topic)
    ver = version or ("v" + str((m.get("spec_versions") or {}).get(topic, "")).lstrip("v"))
    if ver == "v":
        ver = ""

    props = {"备课包版本": {"text": ver}, "发布时间": {"text": now_txt()}}
    if link:
        props["备课包链接"] = url_cell(f"备课包_{m.get('course_name', '')}_{topic}_{ver}", link)

    match = {}
    if lt:
        match["单元号"] = lt
    match["单元名称"] = uname
    rec, key = pick_record(rows, match, fuzzy=True)
    plan = {"target": "学习单元", "action": "update" if rec else "add",
            "matched_by": key or "-", "unit": lt or "(未匹配到 LT)", "unit_name": uname,
            "link": link or "(未提供，跳过链接字段)"}
    if dry:
        return {"ok": True, "dry_run": True, **plan}
    if rec:
        ok, e = update(cfg["unit"], rec.get("record_id"), props)
        return {"ok": True, **plan, "record_id": rec.get("record_id"), "version": ver} if ok else \
            {"ok": False, "action": "update", "target": "学习单元", "error": e}
    if not lt and not uname:
        return {"ok": False, "target": "学习单元", "error": "既无单元号也无单元名称，无法新增"}
    nums = []
    for r in rows:
        try:
            nums.append(int(r.get("排序") or 0))
        except Exception:
            pass
    m2 = re.match(r"^LT(\d+)$", lt or "")
    order = int(m2.group(1)) if m2 else (max(nums) + 1 if nums else 1)
    props_full = {"单元号": {"text": lt}, "单元名称": {"text": uname},
                  "周次": {"text": week}, "排序": {"number": order}, **props}
    rid, e = add(cfg["unit"], props_full)
    return {"ok": True, **plan, "record_id": rid, "version": ver} if rid else \
        {"ok": False, "action": "add", "target": "学习单元", "error": e}


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--course-dir", required=True)
    ap.add_argument("--kind", required=True, choices=["course", "lesson"])
    ap.add_argument("--topic", default="")
    ap.add_argument("--link", default="")
    ap.add_argument("--version", default="")
    ap.add_argument("--lt", default="")
    ap.add_argument("--tables", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    course_dir = os.path.abspath(a.course_dir)
    if not os.path.isdir(course_dir):
        print(json.dumps({"ok": False, "error": f"课程目录不存在：{course_dir}"}, ensure_ascii=False))
        return 0                                     # 不阻断发布

    tpath, tsrc = find_tables(course_dir, a.tables or None)
    if not tpath:
        print(json.dumps({"ok": False, "skipped": True,
                          "reason": "未配置本课工作台表（缺 course/<course_id>/.console-tables.json），已跳过同步"
                                    "（v1.5.42 · 工作空间隔离：不再向上找工作区级兜底配置）"},
                         ensure_ascii=False))
        return 0
    cfg, err = load_tables(tpath)
    if not cfg:
        print(json.dumps({"ok": False, "skipped": True, "reason": err}, ensure_ascii=False))
        return 0

    m = read_manifest(course_dir)
    try:
        if a.kind == "course":
            out = sync_course(cfg, course_dir, m, a.link, a.version, a.dry_run)
        else:
            if not a.topic:
                print(json.dumps({"ok": False, "skipped": True,
                                  "reason": "--kind lesson 需要 --topic"}, ensure_ascii=False))
                return 0
            out = sync_lesson(cfg, course_dir, m, a.topic, a.link, a.version, a.lt, a.dry_run)
    except Exception as e:                           # 兜底：同步失败不阻断发布
        out = {"ok": False, "error": f"{type(e).__name__}: {e}"}

    out["tables_config"] = tpath
    print(json.dumps(out, ensure_ascii=False))
    if not out.get("ok"):
        warn("工作台同步未完成（不影响发布）：" + str(out.get("error") or out.get("reason") or ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
