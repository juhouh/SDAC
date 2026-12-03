#!/usr/bin/env bash
# ============================================================
# SDAC 安装器（面向使用者）
#
# 按角色安装：专家包 + 该角色所需的共享 Skill 子集。
# 角色 → 安装目标的映射唯一事实源 = install/roles.json（本脚本只读取，不另写一份）。
#
# 用法：
#   ./install/install.sh --role teacher            安装 MTT智能助教（含 cc-design）
#   ./install/install.sh --role student            安装 MTT智能学伴（不含 cc-design）
#   ./install/install.sh --role teacher --dry-run  只打印将做什么
#   ./install/install.sh --role teacher --zip      额外产出专家包 zip（供 GUI 导入）
#   ./install/install.sh --role teacher --force    已安装时强制覆盖
#   ./install/install.sh --list                    列出角色与对应命令
#
# 退出码：0 成功/已安装；1 安装失败；2 用法错误
# ============================================================
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WB="$HOME/.workbuddy"
ROLES="$ROOT/install/roles.json"
MODE="install"; DRY=0; FORCE=0; ZIP=0; ROLE=""

die()  { echo "❌ $*" >&2; exit 1; }
usage(){ sed -n '2,20p' "$0"; exit 2; }

while [ $# -gt 0 ]; do
  case "$1" in
    --role) ROLE="${2:-}"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --force) FORCE=1; shift ;;
    --zip) ZIP=1; shift ;;
    --list) MODE="list"; shift ;;
    -h|--help) usage ;;
    *) echo "❌ 未知参数：$1" >&2; usage ;;
  esac
done

[ -f "$ROLES" ] || die "缺少角色映射文件：${ROLES}（仓库不完整，请重新 clone）"

# ---------- 角色映射（读 roles.json，不硬编码） ----------
role_field() {  # role_field <role> <field>  → 空格分隔列表 / 单值
  python3 - "$ROLES" "$1" "$2" <<'PY'
import json, sys
roles, role, field = json.load(open(sys.argv[1], encoding="utf-8")), sys.argv[2], sys.argv[3]
r = (roles.get("roles") or {}).get(role)
if not r:
    sys.exit(3)
v = r.get(field)
print(" ".join(v) if isinstance(v, list) else (v or ""))
PY
}

if [ "$MODE" = "list" ]; then
  echo "SDAC 可用角色："
  python3 - "$ROLES" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
for k, r in d["roles"].items():
    print(f"  --role {k:<8} {r['displayName']}（{r['profession']}）")
    print(f"      指令：{' / '.join(r['commands'])}")
    print(f"      共享 Skill：{', '.join(r['skills'])}")
PY
  exit 0
fi

[ -n "$ROLE" ] || { echo "❌ 必须指定 --role（可先用 --list 查看）" >&2; usage; }
PKG="$(role_field "$ROLE" package)"
if [ -z "$PKG" ]; then
  echo "❌ 未知角色：${ROLE}" >&2
  echo "   可选：teacher（安装智能助教）/ student（安装智能学伴）；用 --list 查看" >&2
  exit 2
fi
NAME="$(role_field "$ROLE" displayName)"
PROF="$(role_field "$ROLE" profession)"
HINT="$(role_field "$ROLE" activateHint)"
SKILLS="$(role_field "$ROLE" skills)"
[ -n "$PKG" ] && [ -n "$SKILLS" ] || die "roles.json 中 $ROLE 配置不完整"

echo "======================================"
echo "SDAC 安装 ｜ 角色=$ROLE ｜ $NAME"
echo "======================================"
echo "  专家包：$PKG"
echo "  共享 Skill：$SKILLS"

# ---------- 源解析：仓库模式 / 发布包模式（两种来源，一套安装逻辑） ----------
TMP_SRC=""
cleanup_src() { [ -n "$TMP_SRC" ] && rm -rf "$TMP_SRC" || true; }
trap cleanup_src EXIT

if [ -d "$ROOT/plugins/$PKG" ] && [ -d "$ROOT/shared-skills" ]; then
  SRC_MODE="仓库"
  PKG_DIR="$ROOT/plugins/$PKG"
  SKILLS_ROOT="$ROOT/shared-skills"
else
  PKG_ZIP="$(ls "$ROOT/$PKG"-v*.zip 2>/dev/null | head -1 || true)"
  SK_ZIP="$(ls "$ROOT"/shared-skills-*.zip 2>/dev/null | head -1 || true)"
  if [ -z "$PKG_ZIP" ] || [ -z "$SK_ZIP" ]; then
    echo "❌ 当前目录既不是 SDAC 仓库，也不是发布包目录" >&2
    echo "   仓库模式需要：plugins/${PKG}/ 与 shared-skills/" >&2
    echo "   发布包模式需要：${PKG}-v*.zip 与 shared-skills-*.zip（解压发布包后应位于同一层）" >&2
    exit 1
  fi
  SRC_MODE="发布包"
  TMP_SRC="$(mktemp -d)"
  unzip -q "$PKG_ZIP" -d "$TMP_SRC/pkg" || { echo "❌ 解压失败：$PKG_ZIP" >&2; exit 1; }
  unzip -q "$SK_ZIP" -d "$TMP_SRC/sk" || { echo "❌ 解压失败：$SK_ZIP" >&2; exit 1; }
  PKG_DIR="$TMP_SRC/pkg/$PKG"
  SKILLS_ROOT="$TMP_SRC/sk/shared-skills"
fi
echo "  来源：$SRC_MODE"

# ---------- 前置：环境与仓库完整性 ----------
echo "--- 1. 环境检查 ---"
if [ ! -d "$WB" ]; then
  echo "❌ 未找到 WorkBuddy 配置目录：$WB" >&2
  echo "   请先安装并至少启动一次 WorkBuddy，再重试。" >&2
  exit 1
fi
echo "  ✅ WorkBuddy 目录：$WB"

MISSING=""
for s in $SKILLS; do [ -d "$SKILLS_ROOT/$s" ] || MISSING="$MISSING $s"; done
[ -d "$PKG_DIR" ] || MISSING="$MISSING $PKG"
if [ -n "$MISSING" ]; then
  echo "❌ 内容不完整（${SRC_MODE}模式），缺少：${MISSING}" >&2
  echo "   仓库模式：clone 可能中断，请重新 git clone" >&2
  echo "   发布包模式：请确认解压后 ${PKG}-*.zip 与 shared-skills-*.zip 与 install/ 在同一层" >&2
  exit 1
fi
echo "  ✅ 内容完整（专家包 + 所需共享 Skill，来源：${SRC_MODE}）"

VER="$(python3 -c "import json;print(json.load(open('$PKG_DIR/.codebuddy-plugin/plugin.json',encoding='utf-8'))['version'])")"
MK="$(python3 -c "import json;print(json.load(open('$ROLES',encoding='utf-8'))['marketplace'])")"
MP="$WB/plugins/marketplaces/$MK/plugins/$PKG"
CACHE="$WB/plugins/cache/$MK/$PKG/$VER"
REG="$WB/plugins/installed_plugins.json"
echo "  版本：v$VER"

# ---------- 重复安装检测 ----------
echo "--- 2. 检查是否已安装 ---"
ALREADY=0
if [ -d "$CACHE" ]; then
  DIFF="$(diff -r -x '.DS_Store' -x '__pycache__' -x '*.pyc' -x '.orphaned_at' "$PKG_DIR" "$CACHE" 2>/dev/null || true)"
  if [ -z "$DIFF" ]; then
    ALREADY=1
    echo "  ℹ️  $NAME v$VER 已安装且内容一致"
  else
    echo "  ⚠  已存在 v$VER 但内容与当前仓库不同（可能是旧部署）"
  fi
fi

if [ "$ALREADY" = 1 ] && [ "$FORCE" = 0 ]; then
  echo ""
  echo "✅ 无需重复安装"
  echo "   ${NAME}（v${VER}）已就绪：$CACHE"
  echo "   共享 Skill 检查："
  for s in $SKILLS; do
    if [ -d "$WB/skills/$s" ]; then echo "     ✅ $s"; else echo "     ❌ $s 缺失（请加 --force 重新安装）"; fi
  done
  echo ""
  echo "   如需覆盖安装：./install/install.sh --role $ROLE --force"
  echo "   如需重新生成可供 GUI 导入的 zip：--zip"
  echo ""
  echo "   $HINT"
  exit 0
fi

if [ "$DRY" = 1 ]; then
  echo ""
  echo "--- 预演（未写入任何文件）---"
  echo "  将复制共享 Skill → $WB/skills/ ：$SKILLS"
  echo "  将安装专家包 → $CACHE"
  echo "  将更新注册表 → $REG"
  [ "$ZIP" = 1 ] && echo "  将产出 zip → $ROOT/releases/"
  exit 0
fi

# ---------- 备份 ----------
echo "--- 3. 备份现有内容 ---"
BK="$HOME/.sdac-backups/install-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BK/skills" "$BK/plugins" 2>/dev/null || true
for s in $SKILLS; do [ -d "$WB/skills/$s" ] && cp -R "$WB/skills/$s" "$BK/skills/" 2>/dev/null || true; done
[ -d "$MP" ] && cp -R "$MP" "$BK/plugins/" 2>/dev/null || true
[ -f "$REG" ] && cp "$REG" "$BK/installed_plugins.json" 2>/dev/null || true
echo "  ✅ $BK"

# ---------- 安装共享 Skill（仅该角色所需子集） ----------
echo "--- 4. 安装共享 Skill（$ROLE 所需子集）---"
FAILED=0
for s in $SKILLS; do
  dst="$WB/skills/$s"
  mkdir -p "$dst" 2>/dev/null || { echo "  ❌ ${s}：无法创建目录 $dst"; FAILED=1; continue; }
  if rsync -a --exclude='.DS_Store' --exclude='__pycache__' --exclude='*.pyc' "$SKILLS_ROOT/$s/" "$dst/" 2>/dev/null; then
    echo "  ✅ $s"
  else
    echo "  ❌ ${s}：复制失败（检查磁盘空间与权限）"; FAILED=1
  fi
done
[ "$FAILED" = 1 ] && { echo ""; echo "❌ 安装失败：共享 Skill 未能全部写入 $WB/skills/" >&2; echo "   已备份原内容于 ${BK}，可手动回滚。" >&2; exit 1; }

# ---------- 安装专家包 ----------
echo "--- 5. 安装专家包 $PKG v$VER ---"
mkdir -p "$MP" "$CACHE" 2>/dev/null || die "无法创建目录：${CACHE}（检查权限）"
if ! rsync -a --exclude='.DS_Store' --exclude='__pycache__' --exclude='*.pyc' --exclude='.orphaned_at' "$PKG_DIR/" "$MP/" 2>/dev/null \
   || ! rsync -a --exclude='.DS_Store' --exclude='__pycache__' --exclude='*.pyc' --exclude='.orphaned_at' "$PKG_DIR/" "$CACHE/" 2>/dev/null; then
  echo "❌ 安装失败：专家包复制失败" >&2
  echo "   已备份原内容于 $BK" >&2
  exit 1
fi
echo "  ✅ 源码 → $MP"
echo "  ✅ 生效 → $CACHE"

# 注册表
if [ ! -f "$REG" ]; then
  echo "❌ 安装失败：未找到注册表 $REG" >&2
  echo "   请先启动一次 WorkBuddy 让它生成配置，或手动导入专家包（--zip）。" >&2
  exit 1
fi
if ! python3 - "$REG" "$PKG" "$MK" "$CACHE" "$VER" <<'PY'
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
        open(os.path.join(old, ".orphaned_at"), "w").write(now + "\n")
    except OSError:
        pass
json.dump(d, open(reg, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
open(reg, "a", encoding="utf-8").write("\n")
PY
then
  echo "❌ 安装失败：注册表写入失败（${REG}）" >&2
  echo "   已备份原注册表于 ${BK}，可用 --zip 走 GUI 导入方式。" >&2
  exit 1
fi
echo "  ✅ 注册表：${PKG}@${MK} → v${VER}"

# ---------- 可选：产出 zip 供 GUI 导入 ----------
ZIP_OUT=""
if [ "$ZIP" = 1 ]; then
  echo "--- 6. 产出可导入的专家包 zip ---"
  mkdir -p "$ROOT/releases" 2>/dev/null || true
  ZIP_OUT="$ROOT/releases/$PKG-v$VER.zip"
  python3 - "$PKG_DIR" "$PKG" "$ZIP_OUT" <<'PY'
import os, sys, zipfile
src, pkg, out = sys.argv[1:4]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    z.write(src, pkg + "/")
    for r, ds, fs in os.walk(src):
        ds[:] = [d for d in ds if d not in ("__pycache__",)]
        for f in fs:
            if f in (".DS_Store", ".orphaned_at") or f.endswith((".pyc", ".pyo")):
                continue
            p = os.path.join(r, f)
            z.write(p, pkg + "/" + os.path.relpath(p, src).replace(os.sep, "/"))
PY
  echo "  ✅ $ZIP_OUT"
fi

# ---------- 成功反馈 ----------
echo ""
echo "======================================"
echo "✅ 安装成功：$NAME"
echo "======================================"
echo "  专家包：$PKG v$VER"
echo "  共享 Skill（$ROLE 所需 $(( $(echo $SKILLS | wc -w) )) 个）：$SKILLS"
if [ "$ROLE" = "student" ]; then
  echo "  说明：学生端不安装 cc-design（学生端零生成，不需要动画引擎）"
else
  echo "  说明：教师端含 cc-design（备课期生成学习内容载体所需）"
fi
echo "  备份：$BK"
[ -n "$ZIP_OUT" ] && echo "  可导入 zip：$ZIP_OUT"
echo ""
echo "  下一步：$HINT"
echo "  注意：必须新开会话才会加载；旧会话仍持旧配置。"
echo "  卸载（本脚本不提供 --uninstall，按以下手动执行）："
echo "        1) 删除生效副本：${CACHE}"
echo "        2) 删除源码目录：${MP}"
echo "        3) 从 ${REG} 中移除条目「${PKG}@${MK}」"
echo "        4) 共享 Skill 视另一端是否仍在使用决定是否删除"
echo "======================================"
exit 0
