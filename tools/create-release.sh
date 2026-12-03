#!/usr/bin/env bash
# ============================================================
# 用 GitHub API 创建 Release 并上传附件（无需 gh CLI）
#
# 凭证来源（按优先级）：
#   1. 环境变量 GITHUB_TOKEN / GH_TOKEN
#   2. 文件 ~/.config/sdac/token（单行，权限建议 600）
#
# 用法：
#   ./tools/create-release.sh            # 用最近 tag + 最近批次产物建 Release
#   ./tools/create-release.sh --dry-run  # 只打印将做什么
#
# 需要的 token 权限（fine-grained）：Contents: Read and write（含 release 资产）
# ============================================================
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
DRY=0
[ "${1:-}" = "--dry-run" ] && DRY=1

die() { echo "❌ $*" >&2; exit 1; }

TOKEN="${GITHUB_TOKEN:-${GH_TOKEN:-}}"
if [ -z "$TOKEN" ] && [ -f "$HOME/.config/sdac/token" ]; then
  TOKEN="$(tr -d '\n\r' < "$HOME/.config/sdac/token")"
fi
[ -n "$TOKEN" ] || die "缺少 token：设置 GITHUB_TOKEN，或写入 ~/.config/sdac/token（chmod 600）"

REMOTE="$(git remote get-url origin 2>/dev/null || true)"
[ -n "$REMOTE" ] || die "未配置 origin"
REPO="$(python3 - "$REMOTE" <<'PY'
import re, sys
u = sys.argv[1]
m = re.search(r"github\.com[:/]+([^/]+)/([^/]+?)(?:\.git)?/?$", u)
print(f"{m.group(1)}/{m.group(2)}" if m else "")
PY
)"
[ -n "$REPO" ] || die "无法从 origin 解析 owner/repo：$REMOTE"

TAG="$(git describe --tags --abbrev=0 2>/dev/null || true)"
[ -n "$TAG" ] || die "仓库内没有 tag（先 ./tools/release.sh）"
NOTES="$ROOT/releases/RELEASE-NOTES-${TAG}.md"
[ -f "$NOTES" ] || die "缺少 $NOTES"
REL_DIR="$(ls -1dt "$ROOT/releases"/SDAC-* 2>/dev/null | grep -v '\.zip$' | head -1 || true)"
[ -n "$REL_DIR" ] || die "releases/ 下无批次目录（先 ./tools/package.sh releases）"

ASSETS=("${REL_DIR}.zip")
for pat in teaching-assistant learning-buddy shared-skills; do
  for f in "$REL_DIR"/$pat-*.zip; do [ -f "$f" ] && ASSETS+=("$f"); done
done
[ -f "$REL_DIR/SHA256SUMS.txt" ] && ASSETS+=("$REL_DIR/SHA256SUMS.txt")

echo "仓库：$REPO ｜ tag：$TAG"
echo "正文：${NOTES#"$ROOT"/}"
echo "附件（${#ASSETS[@]}）："
for a in "${ASSETS[@]}"; do echo "  - $(basename "$a")"; done

if [ "$DRY" = 1 ]; then
  echo "（dry-run：未调用 API）"
  exit 0
fi

BODY_JSON="$(python3 -c "import json,sys;print(json.dumps(open(sys.argv[1],encoding='utf-8').read()))" "$NOTES")"
echo "--- 创建 Release ---"
RESP="$(curl -sS -X POST \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Accept: application/vnd.github+json" \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  "https://api.github.com/repos/${REPO}/releases" \
  -d "{\"tag_name\":\"${TAG}\",\"name\":\"SDAC ${TAG}\",\"body\":${BODY_JSON},\"draft\":false,\"prerelease\":false}")"

REL_ID="$(printf '%s' "$RESP" | python3 -c "import json,sys
try:
    d=json.load(sys.stdin); print(d.get('id',''))
except Exception: print('')")"
if [ -z "$REL_ID" ]; then
  echo "❌ 创建失败，API 返回：" >&2
  printf '%s\n' "$RESP" | head -20 >&2
  die "请检查 token 权限（需 Contents: Read and write）或该 tag 是否已有 Release"
fi
HTML_URL="$(printf '%s' "$RESP" | python3 -c "import json,sys;print(json.load(sys.stdin).get('html_url',''))")"
echo "  ✅ Release 已创建：$HTML_URL"

echo "--- 上传附件 ---"
FAIL=0
for a in "${ASSETS[@]}"; do
  NAME="$(basename "$a")"
  UP="$(curl -sS -X POST \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Accept: application/vnd.github+json" \
    -H "Content-Type: application/octet-stream" \
    --data-binary @"$a" \
    "https://uploads.github.com/repos/${REPO}/releases/${REL_ID}/assets?name=${NAME}")"
  STATE="$(printf '%s' "$UP" | python3 -c "import json,sys
try:
    d=json.load(sys.stdin); print(d.get('state') or d.get('message','?'))
except Exception: print('?')")"
  if [ "$STATE" = "uploaded" ]; then
    echo "  ✅ $NAME"
  else
    echo "  ❌ $NAME → $STATE"; FAIL=1
  fi
done

echo ""
if [ "$FAIL" = 0 ]; then
  echo "✅ 全部完成：$HTML_URL"
else
  echo "⚠ 部分附件上传失败，可重跑本脚本（若 Release 已存在，请先到网页删除后重跑）"
  exit 1
fi
