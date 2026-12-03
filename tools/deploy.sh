#!/usr/bin/env bash
# ============================================================
# SDAC 部署脚本：仓库（唯一源）→ WorkBuddy 运行环境
#
# 部署四处落点：
#   1) ~/.workbuddy/skills/<内核实名>/            用户级技能（直接生效，无版本）
#   2) ~/.workbuddy/plugins/marketplaces/<市场>/plugins/<包>/   专家包源码
#   3) ~/.workbuddy/plugins/cache/<市场>/<包>/<版本>/          生效副本（agent 实际加载）
#   4) ~/.workbuddy/plugins/installed_plugins.json            注册表（installPath 指向 3）
#
# 用法：
#   ./tools/deploy.sh                 # 热更新：覆盖「当前版本」的 cache（自用迭代）
#   ./tools/deploy.sh --release       # 正式发布：目标版本目录已存在则拒绝（须先升版本号）
#   ./tools/deploy.sh --dry-run       # 只打印将执行的动作，不写入
#   ./tools/deploy.sh --skills-only   # 只部署共享内核
#   ./tools/deploy.sh --no-verify     # 跳过部署后自检
#
# 环境变量：
#   SDAC_MARKETPLACE  市场目录名（默认 my-experts）
#   SDAC_BACKUP_DIR   备份根目录（默认 ~/.sdac-backups）
# ============================================================
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WB="$HOME/.workbuddy"
MARKETPLACE="${SDAC_MARKETPLACE:-my-experts}"
BACKUP_ROOT="${SDAC_BACKUP_DIR:-$HOME/.sdac-backups}"
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP="$BACKUP_ROOT/$STAMP"

MODE="hot"; DRY=0; SKILLS_ONLY=0; DO_VERIFY=1
for a in "$@"; do
  case "$a" in
    --release) MODE="release" ;;
    --hot) MODE="hot" ;;
    --dry-run) DRY=1 ;;
    --skills-only) SKILLS_ONLY=1 ;;
    --no-verify) DO_VERIFY=0 ;;
    -h|--help) sed -n '2,24p' "$0"; exit 0 ;;
    *) echo "❌ 未知参数：$a"; exit 2 ;;
  esac
done

run() { if [ "$DRY" = 1 ]; then echo "  [dry-run] $*"; else eval "$@"; fi; }
die() { echo "❌ $*" >&2; exit 1; }

# ---------- 0. 前置校验 ----------
[ -d "$WB" ] || die "未找到 WorkBuddy 配置目录：$WB"
[ -d "$ROOT/shared-skills" ] || die "仓库缺少 shared-skills/"
SKILLS=(teaching-core learning-activities cc-design)
for s in "${SKILLS[@]}"; do [ -d "$ROOT/shared-skills/$s" ] || die "缺少 shared-skills/$s"; done

PKGS=()
if [ "$SKILLS_ONLY" = 0 ]; then
  for d in "$ROOT"/plugins/*/; do
    [ -f "$d/.codebuddy-plugin/plugin.json" ] && PKGS+=("$(basename "$d")")
  done
  [ ${#PKGS[@]} -gt 0 ] || die "仓库缺少 plugins/*/.codebuddy-plugin/plugin.json"
fi

# ---------- 0.5 预检（按包独立判定：无改动→跳过；已发布且内容有变→拒绝）----------
EX='--exclude=.DS_Store --exclude=__pycache__ --exclude=*.pyc --exclude=.orphaned_at'
SKIP=""
CONFLICT=""
if [ "$SKILLS_ONLY" = 0 ]; then
  for p in ${PKGS[@]+"${PKGS[@]}"}; do
    v="$(python3 -c "import json;print(json.load(open('$ROOT/plugins/$p/.codebuddy-plugin/plugin.json',encoding='utf-8'))['version'])")"
    c="$WB/plugins/cache/$MARKETPLACE/$p/$v"
    [ -d "$c" ] || continue
    # 已存在该版本目录：比对内容，无差异则本批该包无改动
    # 用 diff 判差异（rsync -q 在 macOS 2.6.9 上会连 itemize 一起抑制，不可用于计数）
    # diff 有差异时返回 1，pipefail 会把它传染给整条管道 → 必须 || true 兜住
    n="$({ diff -r -x '.DS_Store' -x '__pycache__' -x '*.pyc' -x '.orphaned_at' "$ROOT/plugins/$p" "$c" 2>/dev/null || true; } | wc -l | tr -d ' ')"
    if [ "$n" = "0" ]; then
      SKIP="$SKIP $p"
    elif [ "$MODE" = "release" ]; then
      CONFLICT="$CONFLICT\n  - $p v${v}（已发布且内容有变化，须递增 version）"
    fi
  done
fi
if [ -n "$CONFLICT" ]; then
  printf "❌ 以下包已发布且内容有变化（本次未做任何写入）：%b\n" "$CONFLICT" >&2
  exit 1
fi
[ -n "$SKIP" ] && echo "ℹ️  本批无改动、将跳过：${SKIP# }（版本目录已存在且内容一致）"

echo "======================================"
echo "SDAC 部署 ｜ 模式=$MODE ｜ 市场=$MARKETPLACE"
echo "源：$ROOT"
echo "======================================"

# ---------- 1. 备份 ----------
echo "--- 1. 备份当前运行环境 ---"
if [ "$DRY" = 0 ]; then
  mkdir -p "$BACKUP/skills" "$BACKUP/plugins"
  for s in "${SKILLS[@]}"; do
    [ -d "$WB/skills/$s" ] && cp -R "$WB/skills/$s" "$BACKUP/skills/" 2>/dev/null || true
  done
  for p in ${PKGS[@]+"${PKGS[@]}"}; do
    [ -d "$WB/plugins/marketplaces/$MARKETPLACE/plugins/$p" ] && cp -R "$WB/plugins/marketplaces/$MARKETPLACE/plugins/$p" "$BACKUP/plugins/" 2>/dev/null || true
  done
  cp "$WB/plugins/installed_plugins.json" "$BACKUP/installed_plugins.json" 2>/dev/null || true
  echo "  备份 → $BACKUP"
else
  echo "  [dry-run] 跳过备份"
fi

# ---------- 2. 部署共享内核 ----------
echo "--- 2. 部署共享内核（直接生效，无版本机制）---"
for s in "${SKILLS[@]}"; do
  dst="$WB/skills/$s"
  run "mkdir -p '$dst'"
  run "rsync -a --delete --exclude='.DS_Store' --exclude='__pycache__' --exclude='*.pyc' '$ROOT/shared-skills/$s/' '$dst/'"
  echo "  ✅ $s → $dst"
done

if [ "$SKILLS_ONLY" = 1 ]; then
  echo "--- 仅内核模式，跳过专家包 ---"
  [ "$DO_VERIFY" = 1 ] && [ "$DRY" = 0 ] && { echo "--- 自检 ---"; python3 "$ROOT/tools/verify.py" --quiet || exit 1; }
  exit 0
fi

# ---------- 3. 部署专家包源码 + 生效缓存 + 注册表 ----------
REG="$WB/plugins/installed_plugins.json"
[ -f "$REG" ] || die "未找到注册表：$REG"

for p in ${PKGS[@]+"${PKGS[@]}"}; do
  SRC="$ROOT/plugins/$p"
  VER="$(python3 -c "import json;print(json.load(open('$SRC/.codebuddy-plugin/plugin.json',encoding='utf-8'))['version'])")"
  [ -n "$VER" ] || die "$p 读取版本失败"

  MP="$WB/plugins/marketplaces/$MARKETPLACE/plugins/$p"
  CACHE="$WB/plugins/cache/$MARKETPLACE/$p/$VER"

  case " $SKIP " in
    *" $p "*) echo "--- 3. 跳过 $p v${VER}（内容与已发布版本一致）---"; continue ;;
  esac
  echo "--- 3. 部署 $p v${VER} ---"

  # 3a 生效缓存：release 模式禁止覆盖已存在版本
  run "mkdir -p '$MP'"
  run "rsync -a --delete --exclude='.DS_Store' --exclude='__pycache__' --exclude='*.pyc' --exclude='.orphaned_at' '$SRC/' '$MP/'"
  echo "  ✅ 源码 → $MP"

  run "mkdir -p '$CACHE'"
  run "rsync -a --delete --exclude='.DS_Store' --exclude='__pycache__' --exclude='*.pyc' --exclude='.orphaned_at' '$SRC/' '$CACHE/'"
  echo "  ✅ 生效 → $CACHE"

  # 3b 注册表
  if [ "$DRY" = 0 ]; then
    python3 - "$REG" "$p" "$MARKETPLACE" "$CACHE" "$VER" <<'PY'
import json, sys, os, datetime
reg, pkg, mk, cache, ver = sys.argv[1:6]
d = json.load(open(reg, encoding="utf-8"))
key = f"{pkg}@{mk}"
arr = d.setdefault("plugins", {}).setdefault(key, [{"scope": "user"}])
e = arr[0]
old = e.get("installPath", "")
now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
e["installPath"] = cache
e["version"] = ver
e["lastUpdated"] = now
if old and old != cache and os.path.isdir(old):
    try:
        with open(os.path.join(old, ".orphaned_at"), "w") as f:
            f.write(now + "\n")
        print(f"  🗂  旧版本标记 orphaned：{old}")
    except OSError:
        pass
json.dump(d, open(reg, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
open(reg, "a", encoding="utf-8").write("\n")
print(f"  ✅ 注册表：{key} → v{ver}")
PY
  else
    echo "  [dry-run] 更新注册表 $p → $CACHE"
  fi
done

# ---------- 4. 自检 ----------
if [ "$DO_VERIFY" = 1 ] && [ "$DRY" = 0 ]; then
  echo "--- 4. 自检（源 ↔ 部署 ↔ 注册表）---"
  python3 "$ROOT/tools/verify.py" || die "自检未通过，见上表"
fi

echo ""
echo "======================================"
echo "✅ 部署完成（${MODE}）"
echo "备份：$BACKUP"
echo "⚠  需新开会话才会加载新条文/新描述；已开会话仍用旧配置"
echo "======================================"
