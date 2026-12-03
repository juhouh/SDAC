#!/usr/bin/env bash
# ============================================================
# SDAC 一键发版：预检 → 部署 → 打包 → 生成 Release Notes → 打 tag（不 push）
#
# 用法：
#   ./tools/release.sh                 # 正式执行
#   ./tools/release.sh --dry-run       # 只预检 + 打印将执行的动作
#   ./tools/release.sh --no-tag        # 不打 git tag
#   ./tools/release.sh --no-package    # 只部署，不打包（内部调试用）
#   ./tools/release.sh --allow-unchanged  # 内容与已发布版一致时仍打包并打 tag（补建 Release 用）
#   ./tools/release.sh --no-release       # 只打 tag，不创建 GitHub Release
#   ./tools/release.sh --release-only     # tag 已在时，仅用最近一批产物补建 GitHub Release
#
# 前置：改好 plugins/<包>/.codebuddy-plugin/plugin.json 的 version，
#       并更新 tools/dist-template/changelog.md。
# ============================================================
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
DRY=0; TAG=1; PKG=1; ALLOW_UNCHANGED=0; RELEASE=1; ONLY_RELEASE=0
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    --no-tag) TAG=0 ;;
    --no-package) PKG=0 ;;
    --allow-unchanged) ALLOW_UNCHANGED=1 ;;
    --no-release) RELEASE=0 ;;
    --release-only) ONLY_RELEASE=1 ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "❌ 未知参数：$a"; exit 2 ;;
  esac
done
die() { echo "❌ $*" >&2; exit 1; }

# ---------- 仅补建 Release（tag 已存在时用） ----------
if [ "$ONLY_RELEASE" = 1 ]; then
  HAVE_GH=0
  if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then HAVE_GH=1; fi
  HAVE_TOKEN=0
  if [ -n "${GITHUB_TOKEN:-}${GH_TOKEN:-}" ] || [ -f "$HOME/.config/sdac/token" ]; then HAVE_TOKEN=1; fi
  if [ "$HAVE_GH" = 0 ] && [ "$HAVE_TOKEN" = 0 ]; then
    die "既无 gh（或未登录）也无 token —— 任选其一：
    A) brew install gh && gh auth login
    B) 写 token 到 ~/.config/sdac/token（chmod 600，fine-grained，Contents: Read and write）"
  fi
  LAST_TAG="$(git describe --tags --abbrev=0 2>/dev/null || true)"
  [ -n "$LAST_TAG" ] || die "仓库内没有任何 tag"
  NOTES="$ROOT/releases/RELEASE-NOTES-${LAST_TAG}.md"
  [ -f "$NOTES" ] || die "缺少 $NOTES —— 请先正常发版一次生成正文"
  REL_DIR="$(ls -1dt "$ROOT/releases"/SDAC-* 2>/dev/null | grep -v '\.zip$' | head -1 || true)"
  [ -n "$REL_DIR" ] || die "releases/ 下没有发布批次目录 —— 请先 ./tools/package.sh releases"
  echo "仅建 Release：tag=$LAST_TAG ｜ 批次=$(basename "$REL_DIR")"
  if [ "$DRY" = 1 ]; then
    echo "将执行：gh release create $LAST_TAG --title \"SDAC $LAST_TAG\" --notes-file $NOTES <5 个附件>"
    exit 0
  fi
  if [ "$HAVE_GH" = 1 ]; then
    set -- "${REL_DIR}.zip" \
      "$REL_DIR"/teaching-assistant-*.zip "$REL_DIR"/learning-buddy-*.zip \
      "$REL_DIR"/shared-skills-*.zip "$REL_DIR"/SHA256SUMS.txt
    if gh release create "$LAST_TAG" --title "SDAC ${LAST_TAG}" --notes-file "$NOTES" "$@"; then
      echo "✅ Release 已创建"
    else
      echo "❌ Release 创建失败（若该 tag 已有 Release，请到网页修改）" >&2
      exit 1
    fi
  else
    echo "（使用 API token 路径）"
    "$ROOT/tools/create-release.sh" || exit 1
  fi
  exit 0
fi

echo "======================================"
echo "SDAC 发版 ｜ $([ "$DRY" = 1 ] && echo 预检模式 || echo 正式执行)"
echo "仓库：$ROOT"
echo "======================================"

# ---------- 1. 预检 ----------
echo "--- 1. 预检 ---"
[ -d .git ] || die "不是 git 仓库"
BR="$(git branch --show-current)"
[ "$BR" = "main" ] || die "当前分支为 ${BR}，发版应在 main 上"
if [ -n "$(git status --porcelain)" ]; then
  echo "  未提交的改动："; git status --short | head -5
  die "工作区不干净——发版内容必须已提交，否则 tag 与产物不一致"
fi
echo "  ✅ 分支 main，工作区干净"

PKGS=()
for d in "$ROOT"/plugins/*/; do
  [ -f "$d/.codebuddy-plugin/plugin.json" ] && PKGS+=("$(basename "$d")")
done
[ ${#PKGS[@]} -gt 0 ] || die "未找到任何专家包"

TA_VER=""; LB_VER=""; CONFLICT=""; SKIPPED=0
for p in "${PKGS[@]}"; do
  v="$(python3 -c "import json;print(json.load(open('$ROOT/plugins/$p/.codebuddy-plugin/plugin.json',encoding='utf-8'))['version'])")"
  echo "  📌 $p v${v}"
  case "$p" in
    teaching-assistant) TA_VER="$v" ;;
    learning-buddy) LB_VER="$v" ;;
  esac
  C="$HOME/.workbuddy/plugins/cache/my-experts/$p/$v"
  if [ -d "$C" ]; then
    if [ -n "$({ diff -r -x '.DS_Store' -x '__pycache__' -x '*.pyc' -x '.orphaned_at' "$ROOT/plugins/$p" "$C" 2>/dev/null || true; } | head -1)" ]; then
      CONFLICT="$CONFLICT\n  - $p v${v}：该版本已发布且内容有变化，必须先递增 version"
    else
      echo "    ℹ️  与已发布版本内容一致，本批将被跳过"
      SKIPPED=$((SKIPPED + 1))
    fi
  fi
done
[ -n "$CONFLICT" ] && { printf "❌ 版本冲突（未做任何写入）：%b\n" "$CONFLICT" >&2; exit 1; }

if [ "$SKIPPED" -ge "${#PKGS[@]}" ]; then
  if [ "$DRY" = 1 ]; then
    echo "  ℹ️  本批所有包均无改动（预检模式继续展示）"
  elif [ "$ALLOW_UNCHANGED" = 1 ]; then
    echo "  ℹ️  所有包内容与已发布版本一致；--allow-unchanged 已放行（用于补建 Release / 重出同版本包）"
  else
    die "所有包内容与已发布版本一致，无需发版——若只改了文档/脚本，请确认是否漏了版本递增（确需重出请加 --allow-unchanged）"
  fi
fi

[ -s tools/dist-template/changelog.md ] || die "tools/dist-template/changelog.md 为空——请先写本批变更说明"
echo "  ✅ changelog.md 非空"

# marketplace.json 是客户端生成物，版本可能滞后，仅告警
MPJ="$HOME/.workbuddy/plugins/marketplaces/my-experts/.codebuddy-plugin/marketplace.json"
if [ -f "$MPJ" ]; then
  python3 - "$MPJ" "$ROOT" <<'PY'
import json, os, sys
mpj, root = sys.argv[1:3]
try:
    d = json.load(open(mpj, encoding="utf-8"))
    for p in d.get("plugins", []):
        pj = os.path.join(root, "plugins", p.get("name", ""), ".codebuddy-plugin", "plugin.json")
        if os.path.isfile(pj):
            want = json.load(open(pj, encoding="utf-8"))["version"]
            if p.get("version") != want:
                print(f"  ⚠  marketplace.json 中 {p.get('name')} 记为 {p.get('version')}，源为 {want}（客户端自动生成，可在客户端里重新扫描）")
except Exception as e:  # noqa: BLE001
    print(f"  ⚠  读取 marketplace.json 失败：{e}")
PY
fi

TAG_NAME="v${TA_VER}+v${LB_VER}"
[ -n "$TA_VER" ] && [ -n "$LB_VER" ] || die "未能解析两端版本（包名应为 teaching-assistant / learning-buddy）"
git rev-parse -q --verify "refs/tags/$TAG_NAME" >/dev/null && die "tag $TAG_NAME 已存在——不允许重打同一 tag"
echo "  ✅ tag 可用：$TAG_NAME"

if [ "$DRY" = 1 ]; then
  echo ""
  echo "--- 预检通过（预检模式，未写入）---"
  echo "将执行：deploy.sh --release → package.sh releases/ → 生成 RELEASE-NOTES-$TAG_NAME.md → git tag $TAG_NAME"
  if [ "$RELEASE" = 1 ]; then
    if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
      echo "       → gh release create $TAG_NAME（含 5 个附件）"
    else
      echo "       → gh 未安装或未登录：跳过 Release，改为打印手动步骤"
    fi
  else
    echo "       → 跳过 GitHub Release（--no-release）"
  fi
  exit 0
fi

# ---------- 2. 部署 ----------
echo "--- 2. 部署到本机 WorkBuddy ---"
"$ROOT/tools/deploy.sh" --release

# ---------- 3. 打包 ----------
if [ "$PKG" = 1 ]; then
  echo "--- 3. 打包 ---"
  "$ROOT/tools/package.sh" "$ROOT/releases"
else
  echo "--- 3. 打包（已跳过）---"
fi

# ---------- 4. Release Notes ----------
echo "--- 4. 生成 Release Notes ---"
NOTES="$ROOT/releases/RELEASE-NOTES-$TAG_NAME.md"
python3 - "$ROOT" "$TAG_NAME" "$NOTES" <<'PY'
import os, re, sys, glob
root, tag, out = sys.argv[1:4]

chg = open(os.path.join(root, "docs", "CHANGELOG.md"), encoding="utf-8").read()
m = re.search(r"^## (.+?)\n(.*?)(?=^## |\Z)", chg, re.S | re.M)
body = (m.group(2).strip() if m else "（未在 CHANGELOG.md 找到条目）")

# 最新批次目录里的摘要
sums = ""
dirs = sorted(glob.glob(os.path.join(root, "releases", "SDAC-*")), key=os.path.getmtime, reverse=True)
dirs = [d for d in dirs if os.path.isdir(d)]
if dirs:
    p = os.path.join(dirs[0], "SHA256SUMS.txt")
    if os.path.isfile(p):
        sums = open(p, encoding="utf-8").read().strip()

txt = [f"# {tag}", "", body, ""]
if sums:
    txt += ["## 附件校验（SHA-256）", "", "```", sums, "```", ""]
txt += [
    "## 安装 / 升级",
    "",
    "```bash",
    "# 新装：按 README「三、使用者：按角色安装」",
    "# 已装旧版：",
    "git pull && ./tools/deploy.sh",
    "```",
    "",
    "> 专家包会自动切到新版本；共享内核无版本机制，直接覆盖。已开会话需新开会话才会加载新配置。",
]
open(out, "w", encoding="utf-8").write("\n".join(txt) + "\n")
print(f"  ✅ {os.path.relpath(out, root)}")
PY

# ---------- 5. tag ----------
if [ "$TAG" = 1 ]; then
  echo "--- 5. 打 tag ---"
  git tag -a "$TAG_NAME" -F "$NOTES"
  echo "  ✅ ${TAG_NAME}（annotated）"
fi

# ---------- 6. GitHub Release（gh 优先，其次 API token，最后降级手动） ----------
RELEASE_URL=""
if [ "$RELEASE" = 1 ] && [ "$DRY" = 0 ]; then
  echo "--- 6. 创建 GitHub Release ---"
  REL_DIR="$(ls -1dt "$ROOT/releases"/SDAC-* 2>/dev/null | grep -v '\.zip$' | head -1 || true)"
  if [ -z "$REL_DIR" ]; then
    echo "  ⚠  未找到发布批次目录，跳过 Release 创建"
  elif command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
    REL_ZIP="${REL_DIR}.zip"
    set -- "$REL_ZIP" \
      "$REL_DIR"/teaching-assistant-*.zip \
      "$REL_DIR"/learning-buddy-*.zip \
      "$REL_DIR"/shared-skills-*.zip \
      "$REL_DIR"/SHA256SUMS.txt
    if RELEASE_URL="$(gh release create "$TAG_NAME" \
          --title "SDAC ${TAG_NAME}" \
          --notes-file "$NOTES" \
          "$@" 2>&1)"; then
      echo "  ✅ Release 已创建：${RELEASE_URL}"
    else
      echo "  ⚠  Release 创建失败（tag 已推送，产物仍在本地）："
      echo "     ${RELEASE_URL}"
      echo "     多为「该 tag 已有 Release」——可到网页修改，或加 --no-release 重跑"
      RELEASE_URL=""
    fi
  elif [ -n "${GITHUB_TOKEN:-}${GH_TOKEN:-}" ] || [ -f "$HOME/.config/sdac/token" ]; then
    if OUT="$("$ROOT/tools/create-release.sh" 2>&1)"; then
      printf '%s\n' "$OUT" | sed 's/^/  /'
      RELEASE_URL="$(printf '%s' "$OUT" | grep -o 'https://github.com/[^ ]*/releases/tag/[^ ]*' | tail -1)"
    else
      printf '%s\n' "$OUT" | tail -6 | sed 's/^/  /'
      echo "  ⚠  API 创建失败（tag 与产物仍有效）"
    fi
  else
    echo "  ⚠  既无 gh 也无 token —— 跳过自动创建（手动步骤见文末）"
  fi
fi

echo ""
echo "======================================"
echo "✅ 发版完成"
echo "tag：$TAG_NAME"
echo "产物：$ROOT/releases/"
echo "notes：$NOTES"
echo ""
if [ -n "$RELEASE_URL" ]; then
  echo "Release：${RELEASE_URL}"
  echo "下一步：git push origin main --follow-tags"
else
  echo "下一步（手动）："
  echo "  git push origin main --follow-tags"
  echo "  在 GitHub 新建 Release：选 tag ${TAG_NAME}，正文粘贴 $NOTES，附件上传该批次的 4 个 zip + SHA256SUMS.txt"
  command -v gh >/dev/null 2>&1 || echo "  （安装 gh 后可自动完成：brew install gh && gh auth login）"
fi
echo "======================================"
