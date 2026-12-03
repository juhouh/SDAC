#!/usr/bin/env bash
# SDAC 提交前守卫：拦截运行数据、二进制与凭据
# 安装：cp tools/pre-commit.sh .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit
set -euo pipefail

bad=0
while IFS= read -r f; do
  [ -z "$f" ] && continue
  case "$f" in
    course/*|share/*|releases/*)
      echo "❌ 禁止提交运行数据/发布物：$f"; bad=1 ;;
    *.zip|*.lesson)
      echo "❌ 禁止提交二进制包：$f"; bad=1 ;;
    *.pyc|*.pyo|*/__pycache__/*|.DS_Store|*/.orphaned_at)
      echo "❌ 禁止提交缓存/系统文件：$f"; bad=1 ;;
    *.env|*.key|*.pem|*id_rsa*|*token*)
      echo "❌ 疑似凭据文件：$f"; bad=1 ;;
  esac
done < <(git diff --cached --name-only --diff-filter=ACMR)

# 学生数据兜底：任何路径含 students/ 一律拦截
if git diff --cached --name-only --diff-filter=ACMR | grep -q "students/"; then
  echo "❌ 禁止提交学生数据（路径含 students/）"; bad=1
fi

if [ "$bad" = 1 ]; then
  echo ""
  echo "已阻止提交。确属误报时用：git commit --no-verify"
  exit 1
fi
exit 0
