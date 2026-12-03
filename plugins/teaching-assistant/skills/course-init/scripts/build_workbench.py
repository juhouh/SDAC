#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""课程教学工作台 · 模板实例化脚本（course-init Step 8 调用）

模板 = `templates/课程教学管理工作台.html`（占位符版：6 个表 ID + `{{COURSE_NAME}}` + `{{WORKBENCH_VERSION}}`）
       + `templates/workbench-tables.json`（6 表结构）
实例 = `course/<course_id>/workbench/<课程名>-教学管理工作台.html`（每课独立一份）

四个子命令
  name      目录唯一名：给定基准名与空间已有标题集合，返回 `名` 或 `名-2`、`名-3`…
  schemas   输出 6 张表的建表 schema（Agent 逐个调 library 的 create_database.py，拿 database_id）；
            带 `--parent-id` 时每项附 parent_id，**建表直接落入资料库目录**
  build     用建表回执的 6 个 database_id 生成实例页面（文件名与 <title> 用唯一名）
  config    写课程级配置 course/<course_id>/.console-tables.json（供 publish Step 3.6 同步表用）
  set-folder（v1.5.79）**只改资料库目录两字段**（`_meta.folder_name` / `_meta.folder_node_id`），
            其余键**原样保留** —— 供 `publish` Step 3.5 在目录 id 缺失时回写修复。
            为什么不用 `config`：`config` 要求 6 表 ID 全齐（缺则报错）且**全量重写**，
            漏传 `--tables-filed` 会把「已确认在目录内」静默擦成 None（比原缺陷更隐蔽）。

约定
  · 课程名一律**去空格**（"Python 程序设计" → "Python程序设计"，用于文件名与表名前缀）
  · **唯一名**（--folder-name）缺省 = 课程名去空格；同名课程由 `name` 子命令加 `-2`/`-3` 区分
  · 文件名按项目铁律安全化（/ \\ : * ? " < > |、控制字符 → `-`）
  · 退出码：成功 0 / 失败 1——**失败由调用方决定是否阻断初始化，但不允许静默当作成功**
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TPL_DIR = os.path.normpath(os.path.join(HERE, "..", "templates"))
PAGE_TPL = os.path.join(TPL_DIR, "课程教学管理工作台.html")
TABLES_META = os.path.join(TPL_DIR, "workbench-tables.json")

UNSAFE = re.compile(r'[/\\:*?"<>|\x00-\x1f]')
KEYS = ["course", "unit", "report", "user", "apply", "notice"]


def norm_course_name(name):
    """课程名去空格（含全角空格），用于文件名与表名前缀"""
    return re.sub(r"[\s\u3000]+", "", str(name or "")).strip()


def safe_name(s):
    """文件名安全化（项目铁律）"""
    s = UNSAFE.sub("-", str(s or ""))
    return s.strip().strip("-")


def load_meta():
    if not os.path.isfile(TABLES_META):
        return None, f"表结构定义不存在：{TABLES_META}"
    try:
        return json.load(open(TABLES_META, encoding="utf-8")), None
    except Exception as e:
        return None, f"表结构定义解析失败：{e}"


def load_page_tpl():
    if not os.path.isfile(PAGE_TPL):
        return None, f"页面模板不存在：{PAGE_TPL}"
    try:
        return open(PAGE_TPL, encoding="utf-8").read(), None
    except Exception as e:
        return None, f"页面模板读取失败：{e}"


def unique_name(base, taken):
    """同名课程的唯一名：base 未占用则用 base，否则 base-2、base-3…（语义＝同名第 n 门课）"""
    base = norm_course_name(base)
    used = {norm_course_name(t) for t in (taken or []) if t}
    if base not in used:
        return base
    n = 2
    while f"{base}-{n}" in used:
        n += 1
    return f"{base}-{n}"


def cmd_name(a):
    base = norm_course_name(a.base or a.course_name)
    if not base:
        return {"ok": False, "error": "缺少基准名（--base，或退用 --course-name）"}
    try:
        taken = json.loads(a.taken) if a.taken else []
    except Exception as e:
        return {"ok": False, "error": f"--taken 不是合法 JSON 数组：{e}"}
    if not isinstance(taken, list):
        return {"ok": False, "error": "--taken 必须是 JSON 数组（空间已有标题）"}
    nm = unique_name(base, taken)
    return {"ok": True, "cmd": "name", "base": base, "name": nm,
            "suffixed": nm != base, "taken_count": len(taken)}


def cmd_schemas(a):
    meta, err = load_meta()
    if err:
        return {"ok": False, "error": err}
    cn = norm_course_name(a.folder_name) or norm_course_name(a.course_name)
    parent = (a.parent_id or "").strip()
    out = []
    for t in meta["tables"]:
        item = {
            "key": t["key"],
            "title": t["title"].replace("{{COURSE_NAME}}", cn),
            "properties": t["properties"],
        }
        if parent:
            item["parent_id"] = parent          # 透传 create_database，表直接建进目录
        out.append(item)
    return {"ok": True, "cmd": "schemas", "course_name": cn,
            "folder_name": cn, "parent_id": parent,
            "table_count": len(out), "tables": out}


def cmd_build(a):
    meta, err = load_meta()
    if err:
        return {"ok": False, "error": err}
    tpl, err = load_page_tpl()
    if err:
        return {"ok": False, "error": err}
    try:
        ids = json.loads(a.tables)
    except Exception as e:
        return {"ok": False, "error": f"--tables 不是合法 JSON：{e}"}
    miss = [k for k in KEYS if not (ids.get(k) or "").strip()]
    if miss:
        return {"ok": False, "error": f"--tables 缺表 ID：{miss}"}

    cn = norm_course_name(a.folder_name) or norm_course_name(a.course_name)
    if not cn:
        return {"ok": False, "error": "缺少课程名（--course-name）"}
    s = tpl
    for k in KEYS:
        ph = "{{TABLE_%s}}" % k.upper()
        if s.count(ph) != 1:
            return {"ok": False, "error": f"模板占位符异常：{ph} 命中 {s.count(ph)} 次"}
        s = s.replace(ph, ids[k].strip(), 1)
    if s.count("{{COURSE_NAME}}") != 1:
        return {"ok": False, "error": "模板占位符异常：{{COURSE_NAME}}"}
    s = s.replace("{{COURSE_NAME}}", safe_name(cn), 1)      # 页面标题 = 文件名基名 = 唯一名
    ver = meta.get("template_version", "—")
    if s.count("{{WORKBENCH_VERSION}}") != 1:
        return {"ok": False, "error": "模板占位符异常：{{WORKBENCH_VERSION}}"}
    s = s.replace("{{WORKBENCH_VERSION}}", ver, 1)
    if "{{" in s:
        return {"ok": False, "error": "模板仍有未替换占位符（含 `{{`）"}

    course_dir = os.path.abspath(a.course_dir)
    outdir = os.path.join(course_dir, "workbench")
    os.makedirs(outdir, exist_ok=True)
    fname = f"{safe_name(cn)}-教学管理工作台.html"
    out = os.path.join(outdir, fname)
    open(out, "w", encoding="utf-8").write(s)
    return {"ok": True, "cmd": "build", "course_name": cn, "folder_name": cn,
            "page_name": fname, "path": out, "bytes": len(s), "template_version": ver}


def cmd_config(a):
    try:
        ids = json.loads(a.tables)
    except Exception as e:
        return {"ok": False, "error": f"--tables 不是合法 JSON：{e}"}
    miss = [k for k in KEYS if not (ids.get(k) or "").strip()]
    if miss:
        return {"ok": False, "error": f"--tables 缺表 ID：{miss}"}
    course_dir = os.path.abspath(a.course_dir)
    cfg = {k: ids[k].strip() for k in KEYS}
    folder = norm_course_name(a.folder_name) or norm_course_name(a.course_name)
    cfg["_meta"] = {
        "course_name": folder,                                   # 键名沿用（= 唯一名，用于文件名/表前缀）
        "display_name": (a.display_name or a.course_name or "").strip() or folder,   # 保留真实显示名（可含空格）
        "folder_name": folder,                                   # 资料库目录名（同名课程带 -2/-3）
        "folder_node_id": (a.folder_node_id or "").strip(),      # 目录节点：重跑幂等的唯一依据
        "tables_filed": {"yes": True, "no": False}.get(a.tables_filed, None),   # 6 表是否确认在目录内
        "page_name": f"{safe_name(folder)}-教学管理工作台",
        "page_node_id": (a.page_node_id or "").strip(),
        "publish_url": (a.publish_url or "").strip(),
        "tables_config_of": "course",       # 课程级配置（publish Step 3.6 优先读本文件）
    }
    p = os.path.join(course_dir, ".console-tables.json")
    json.dump(cfg, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return {"ok": True, "cmd": "config", "path": p, "folder_name": folder,
            "folder_node_id": cfg["_meta"]["folder_node_id"],
            "page_node_id": cfg["_meta"]["page_node_id"],
            "publish_url": cfg["_meta"]["publish_url"]}


def cmd_set_folder(a):
    """只回写资料库目录两字段，其余键**原样保留**（v1.5.79 · publish Step 3.5 用）。

    幂等：同值重复调用无副作用。缺文件 → 报错（不静默造一份残缺配置）。
    """
    course_dir = os.path.abspath(a.course_dir) if a.course_dir else ""
    if not course_dir:
        return {"ok": False, "error": "set-folder 需 --course-dir"}
    p = os.path.join(course_dir, ".console-tables.json")
    if not os.path.isfile(p):
        return {"ok": False, "error": f"未找到 {p} —— 本课尚未建工作台，须先跑 course-init Step 8"}
    try:
        cfg = json.load(open(p, encoding="utf-8"))
    except Exception as e:
        return {"ok": False, "error": f".console-tables.json 不是合法 JSON：{e}"}
    if not isinstance(cfg.get("_meta"), dict):
        cfg["_meta"] = {}
    folder = (a.folder_name or "").strip() or cfg["_meta"].get("folder_name", "")
    node_id = (a.folder_node_id or "").strip()
    if not node_id:
        return {"ok": False, "error": "set-folder 需 --folder-node-id（空值不写，避免擦掉已有目录）"}
    before = {"folder_name": cfg["_meta"].get("folder_name", ""),
              "folder_node_id": cfg["_meta"].get("folder_node_id", "")}
    if folder:
        cfg["_meta"]["folder_name"] = folder
    cfg["_meta"]["folder_node_id"] = node_id
    json.dump(cfg, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return {"ok": True, "cmd": "set-folder", "path": p, "before": before,
            "folder_name": cfg["_meta"].get("folder_name", ""), "folder_node_id": node_id,
            "changed": before["folder_node_id"] != node_id or before["folder_name"] != cfg["_meta"].get("folder_name", "")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["name", "schemas", "build", "config", "set-folder"])
    ap.add_argument("--course-name", default="", help="真实课程名（如「Python 程序设计」），可含空格")
    ap.add_argument("--folder-name", default="", help="资料库目录唯一名（缺省＝课程名去空格；同名课带 -2/-3）")
    ap.add_argument("--display-name", default="", help="config：界面显示用真实课程名（缺省同 --course-name）")
    ap.add_argument("--parent-id", default="", help="schemas：目标目录节点 ID（建表直接落入该目录）")
    ap.add_argument("--folder-node-id", default="", help="config：资料库目录节点 ID")
    ap.add_argument("--tables-filed", choices=["yes", "no", "unknown"], default="unknown",
                    help="config：6 表是否已确认落在目录内")
    ap.add_argument("--base", default="", help="name：唯一名基准（缺省取 --course-name）")
    ap.add_argument("--taken", default="", help="name：空间已有标题的 JSON 数组")
    ap.add_argument("--course-dir", default="")
    ap.add_argument("--tables", default="")
    ap.add_argument("--page-node-id", default="")
    ap.add_argument("--publish-url", default="")
    a = ap.parse_args()
    try:
        fn = {"name": cmd_name, "schemas": cmd_schemas, "build": cmd_build,
              "config": cmd_config, "set-folder": cmd_set_folder}[a.cmd]
        out = fn(a)
    except Exception as e:
        out = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    out["templates_dir"] = TPL_DIR
    print(json.dumps(out, ensure_ascii=False))
    # 失败必须非 0：调用方据此显式上报，而不是把失败当成功继续
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
