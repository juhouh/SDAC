#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""载体安装 · course-import Step 3.5 的可执行实现（v1.5.48）

把教师端**备课期生成**的载体（`lessons/<备课主题>/*.html`）安装到学生目录**顶层**，
并写**安装清单** `students/<学号>/.carrier-manifest.json`。

★ 为什么必须有「安装清单」
--------------------------------------------------
`carrier_ok`（「该学习单元是否有**教师载体**就位」）此前靠**扫文件名前缀**判定
（`generate_workspace.carrier_present`）。v1.5.47 端到端测验登记了两类失真：

  **D1 口径不同源**：写入端 `safe_name` 把 `/ \\ : * ? " < > |` 替换为 `-`，
    而读取端只折叠空白 → 知识点名含 `/` 时（如 `循环 for/while` →
    文件 `循环 for-while-…html`）前缀错配 → **有载体却判 false**，
    任务页空态与材料区**同页自相矛盾**。

  **D2 语义混淆**：仅按文件名前缀匹配 → **无法区分「教师载体」与「学生端旧产物」**
    → 存量课程 `carrier_ok` 误判 true，**掩盖「本单元未重新备课」**，
    并把学生引向缺 `kb-fingerprint` 的旧产物。

**改用安装清单**后：判据**只认本步真实装过的文件**（来源可信），
与文件名归一化彻底解耦（消解 D1），且天然区分教师载体与学生旧产物（消解 D2）。

用法
--------------------------------------------------
  python3 install-carriers.py --course-dir course/python-programming \\
          --student 20260001 --unit 变量与分支 [--source lessons] [--json]

退出码：0 成功或零命中（零命中写 stderr 具名告警，**不阻断导入**——
        「不拒收、只告警」是 course-import 的既定口径）；2 参数错。
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys

MANIFEST_NAME = ".carrier-manifest.json"
SCHEMA_VERSION = "1.0"
WARN_TAG = "[carrier]"
_INDEX_RE = re.compile(
    r'<script[^>]*id="carrier-index"[^>]*>(.*?)</script>', re.S | re.I)


def _warn(msg):
    print(f"{WARN_TAG} {msg}", file=sys.stderr)


def read_index(html):
    """从载体 HTML 内嵌 `<script id="carrier-index">` 取索引（granularity / kps）。"""
    m = _INDEX_RE.search(html or "")
    if not m:
        return {}
    try:
        d = json.loads(m.group(1))
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def load_manifest(sdir):
    """读现有清单；无 / 损坏 → 空骨架（不因旧清单损坏而中断安装）。"""
    p = os.path.join(sdir, MANIFEST_NAME)
    skeleton = {"schema_version": SCHEMA_VERSION, "updated_at": "", "carriers": []}
    if not os.path.isfile(p):
        return skeleton
    try:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict) and isinstance(d.get("carriers"), list):
            skeleton["carriers"] = [c for c in d["carriers"] if isinstance(c, dict)]
            skeleton["schema_version"] = d.get("schema_version") or SCHEMA_VERSION
    except (OSError, ValueError):
        _warn(f"{MANIFEST_NAME} 不可读或损坏 —— 按空清单重建（旧安装记录丢失）")
    return skeleton


def install(course_dir, student, unit, source="lessons"):
    """安装并写清单。返回 (installed:list, manifest:dict)。"""
    sdir = os.path.join(course_dir, "students", student)
    os.makedirs(sdir, exist_ok=True)
    srcdir = os.path.join(course_dir, source, unit)
    installed = []
    if os.path.isdir(srcdir):
        for f in sorted(os.listdir(srcdir)):
            if f.startswith(".") or not f.endswith(".html"):
                continue                      # 契约：只装 .html
            src, dst = os.path.join(srcdir, f), os.path.join(sdir, f)
            with open(src, "rb") as fi, open(dst, "wb") as fo:
                fo.write(fi.read())           # 文件名**保持不变**（改名会让扫描取不到）
            idx = read_index(open(src, encoding="utf-8", errors="replace").read()[:20000])
            installed.append({
                "fname": f,
                "unit": unit,
                "granularity": idx.get("granularity") or "",
                "kps": [k for k in (idx.get("kps") or []) if isinstance(k, str)],
                "installed_at": datetime.datetime.now().astimezone()
                                .replace(microsecond=0).isoformat(),
            })
    man = load_manifest(sdir)
    # 合并：**同单元旧条目替换**（重发布覆盖），其他单元条目**保留**（增量、不删除）
    keep = [c for c in man["carriers"] if (c.get("unit") or "") != unit]
    man["carriers"] = keep + installed
    man["schema_version"] = SCHEMA_VERSION
    man["updated_at"] = datetime.datetime.now().astimezone().replace(
        microsecond=0).isoformat()
    with open(os.path.join(sdir, MANIFEST_NAME), "w", encoding="utf-8") as fh:
        json.dump(man, fh, ensure_ascii=False, indent=2)
    if not installed:
        _warn(f"单元「{unit}」未在 {source}/{unit}/ 下发现载体 —— 学生端该单元将无学习内容，"
              f"请确认教师端已跑 prepare Step 8（**不得静默**）")
    return installed, man


def main(argv=None):
    ap = argparse.ArgumentParser(description="载体安装 + 写安装清单（course-import Step 3.5）")
    ap.add_argument("--course-dir", required=True)
    ap.add_argument("--student", required=True)
    ap.add_argument("--unit", required=True, help="备课主题（= lessons/ 下目录名）")
    ap.add_argument("--source", default="lessons", help="载体来源目录（相对课程目录，默认 lessons）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if not os.path.isdir(a.course_dir):
        print(f"❌ 课程目录不存在：{a.course_dir}", file=sys.stderr)
        return 2

    installed, man = install(a.course_dir, a.student, a.unit, a.source)
    if a.json:
        print(json.dumps({"unit": a.unit, "student": a.student,
                          "installed": installed, "manifest": man},
                         ensure_ascii=False, indent=2))
    else:
        if installed:
            print(f"✅ 载体安装完成 · 单元「{a.unit}」× {len(installed)} 个 → "
                  f"students/{a.student}/ 顶层")
            for e in installed:
                print(f"   📄 {e['fname']}（{e['granularity'] or '—'}）")
            print(f"   清单：students/{a.student}/{MANIFEST_NAME}"
                  f"（共 {len(man['carriers'])} 条）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
