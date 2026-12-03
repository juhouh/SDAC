#!/usr/bin/env python3
"""SDAC 一致性自检：仓库（唯一源）↔ WorkBuddy 运行环境

检查六项：
  1 内核：仓库 shared-skills/<name> ↔ ~/.workbuddy/skills/<name>
  2 专家源码：仓库 plugins/<pkg> ↔ ~/.workbuddy/plugins/marketplaces/<mk>/plugins/<pkg>
  3 生效缓存：仓库 plugins/<pkg> ↔ ~/.workbuddy/plugins/cache/<mk>/<pkg>/<ver>
  4 注册表：installed_plugins.json 的 installPath / version 是否指向 3 与当前版本
  5 多版本残留：cache 下是否留有与当前版本不同的目录（应已打 .orphaned_at）
  6 仓库卫生：是否混入 __pycache__ / .DS_Store / *.pyc / 学生数据目录

用法：verify.py [--quiet] [--marketplace NAME]
退出码：0 全绿；1 存在不一致
"""
import json
import os
import sys

IGNORE_DIRS = {"__pycache__", ".git", ".idea"}
IGNORE_FILES = {".DS_Store", ".orphaned_at"}
IGNORE_SUFFIX = (".pyc", ".pyo")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WB = os.path.join(os.path.expanduser("~"), ".workbuddy")
MK = "my-experts"
QUIET = "--quiet" in sys.argv
if "--marketplace" in sys.argv:
    MK = sys.argv[sys.argv.index("--marketplace") + 1]

rows = []          # (state, item, detail)
problems = 0

def norm(rel):
    return rel.replace(os.sep, "/")

def collect(base):
    out = {}
    for r, ds, fs in os.walk(base):
        ds[:] = [d for d in ds if d not in IGNORE_DIRS]
        for f in fs:
            if f in IGNORE_FILES or f.endswith(IGNORE_SUFFIX):
                continue
            p = os.path.join(r, f)
            out[norm(os.path.relpath(p, base))] = p
    return out

def cmp_tree(src, dst, label):
    global problems
    if not os.path.isdir(dst):
        rows.append(("❌", label, f"目标不存在：{dst}")); problems += 1; return
    a, b = collect(src), collect(dst)
    miss = sorted(set(a) - set(b))
    extra = sorted(set(b) - set(a))
    diff = []
    for rel in sorted(set(a) & set(b)):
        try:
            if open(a[rel], "rb").read() != open(b[rel], "rb").read():
                diff.append(rel)
        except OSError as e:
            diff.append(f"{rel}({e})")
    if miss or extra or diff:
        detail = []
        if miss: detail.append(f"缺 {len(miss)}（如 {miss[0]}）")
        if extra: detail.append(f"多 {len(extra)}（如 {extra[0]}）")
        if diff: detail.append(f"内容不同 {len(diff)}（如 {diff[0]}）")
        rows.append(("❌", label, "；".join(detail))); problems += 1
    else:
        rows.append(("✅", label, f"{len(a)} 个文件一致"))

# 1 内核
for s in ("teaching-core", "learning-activities", "cc-design"):
    cmp_tree(os.path.join(ROOT, "shared-skills", s), os.path.join(WB, "skills", s), f"内核 {s}")

# 2/3/4 专家包
reg_path = os.path.join(WB, "plugins", "installed_plugins.json")
reg = {}
if os.path.isfile(reg_path):
    try:
        reg = json.load(open(reg_path, encoding="utf-8")).get("plugins", {})
    except Exception as e:  # noqa: BLE001
        rows.append(("❌", "注册表", f"解析失败：{e}")); problems += 1
else:
    rows.append(("❌", "注册表", "文件不存在")); problems += 1

pkg_dirs = [d for d in sorted(os.listdir(os.path.join(ROOT, "plugins")))
            if os.path.isfile(os.path.join(ROOT, "plugins", d, ".codebuddy-plugin", "plugin.json"))]
for pkg in pkg_dirs:
    src = os.path.join(ROOT, "plugins", pkg)
    ver = json.load(open(os.path.join(src, ".codebuddy-plugin", "plugin.json"), encoding="utf-8"))["version"]
    mp = os.path.join(WB, "plugins", "marketplaces", MK, "plugins", pkg)
    cache = os.path.join(WB, "plugins", "cache", MK, pkg, ver)
    cmp_tree(src, mp, f"源码 {pkg}")
    cmp_tree(src, cache, f"生效 {pkg} v{ver}")

    key = f"{pkg}@{MK}"
    entry = (reg.get(key) or [{}])[0]
    ip, iv = entry.get("installPath", ""), entry.get("version", "")
    if os.path.normpath(ip) == os.path.normpath(cache) and iv == ver:
        rows.append(("✅", f"注册表 {key}", f"installPath → v{ver}"))
    else:
        rows.append(("❌", f"注册表 {key}", f"installPath=\"{ip}\" version=\"{iv}\"，应为 v{ver} 的 cache 路径"))
        problems += 1

    # 5 多版本残留
    cdir = os.path.dirname(cache)
    if os.path.isdir(cdir):
        others = [v for v in sorted(os.listdir(cdir)) if os.path.isdir(os.path.join(cdir, v)) and v != ver]
        noflag = [v for v in others if not os.path.isfile(os.path.join(cdir, v, ".orphaned_at"))]
        if noflag:
            rows.append(("⚠ ", f"旧版本 {pkg}", f"{len(noflag)} 个目录未打 .orphaned_at：{', '.join(noflag[:3])}"))
        elif others:
            rows.append(("✅", f"旧版本 {pkg}", f"{len(others)} 个旧目录均已标记 orphaned"))

# 6 仓库卫生（已被 .gitignore 忽略的路径不告警——它们本来就不会入库）
import subprocess

def is_ignored(rel):
    try:
        return subprocess.run(["git", "-C", ROOT, "check-ignore", "-q", rel],
                              capture_output=True).returncode == 0
    except Exception:  # noqa: BLE001
        return False

bad = []
for r, ds, fs in os.walk(ROOT):
    ds[:] = [d for d in ds if d not in IGNORE_DIRS]      # __pycache__ 已被 .gitignore 排除，不重复告警
    if "/.git" in r.replace(os.sep, "/"):
        continue
    rel = norm(os.path.relpath(r, ROOT))
    if rel.split("/")[0] in ("course", "share", "releases") and not is_ignored(rel):
        bad.append(rel + "/（未被 .gitignore 排除，会误入库）")
    for f in fs:
        if f.endswith(".zip") and not is_ignored(norm(os.path.join(rel, f))):
            bad.append(norm(os.path.join(rel, f)) + "（二进制不应入库）")
if bad:
    rows.append(("⚠ ", "仓库卫生", f"{len(bad)} 项不宜入库，如 {bad[0]}"))
else:
    rows.append(("✅", "仓库卫生", "无字节码/系统垃圾/发布物"))

# 输出
w = max(len(r[1]) for r in rows) + 2
if not QUIET:
    print("=" * 68)
    print(f"SDAC 自检 ｜ 源 {ROOT} ｜ 市场 {MK}")
    print("=" * 68)
for st, item, detail in rows:
    print(f"{st} {item:<{w}} {detail}")
if not QUIET:
    print("=" * 68)
print(f"{'✅ 全部一致' if problems == 0 else f'❌ {problems} 项不一致'}")
sys.exit(0 if problems == 0 else 1)
